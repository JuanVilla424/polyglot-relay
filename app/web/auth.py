"""Discord OAuth2 login for the dashboard: authorize/callback + a signed session
cookie. Separate from DISCORD_BOT_TOKEN -- this is the end user's own token,
scoped to `identify guilds`, used only to know who they are and which of
their guilds they can manage; it is never used to act as the bot.

The app's client_id is deliberately NOT read from .env: for a bot-type
Discord application it's always identical to the bot's own user id (and
discord.py exposes it directly as `client.application_id` once connected),
so callers pass it in from the live `client` instead of duplicating a value
that's already sitting right there. DISCORD_CLIENT_SECRET has no such
shortcut -- Discord only ever shows it once, on the OAuth2 page, and there's
no way to derive it from the bot token, so that one genuinely has to live
in .env.
"""

import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import DASHBOARD_BASE_URL, DASHBOARD_SESSION_SECRET, DISCORD_CLIENT_SECRET

AUTHORIZE_URL = "https://discord.com/oauth2/authorize"
TOKEN_URL = "https://discord.com/api/oauth2/token"
API_BASE = "https://discord.com/api"
SCOPES = "identify guilds"

SESSION_COOKIE = "polyglot_dashboard_session"
STATE_COOKIE = "polyglot_dashboard_oauth_state"
SESSION_MAX_AGE_SECONDS = 7 * 24 * 3600  # matches Discord's ~7-day access token lifetime


def is_configured() -> bool:
    """Whether the static half of the dashboard's config is present. The
    other half (client_id) is a runtime fact of the connected bot, checked
    separately wherever a route needs it."""
    return bool(DISCORD_CLIENT_SECRET and DASHBOARD_SESSION_SECRET and DASHBOARD_BASE_URL)


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(DASHBOARD_SESSION_SECRET, salt="polyglot-dashboard-session")


def redirect_uri() -> str:
    """The OAuth2 callback URL Discord sends the user back to, under the public base URL."""
    return f"{DASHBOARD_BASE_URL}/auth/callback"


def build_authorize_url(state: str, client_id: int) -> str:
    """The Discord "Login with Discord" URL, with a CSRF state token attached."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": SCOPES,
        "state": state,
        "prompt": "none",
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def new_state() -> str:
    """A random, unguessable token to protect the OAuth callback from CSRF."""
    return secrets.token_urlsafe(24)


async def exchange_code(code: str, client_id: int) -> dict:
    """Trade an authorization code for the user's own access/refresh token."""
    data = {
        "client_id": client_id,
        "client_secret": DISCORD_CLIENT_SECRET,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri(),
    }
    async with httpx.AsyncClient(timeout=10) as http:
        response = await http.post(TOKEN_URL, data=data)
        response.raise_for_status()
        return response.json()


async def fetch_identity(access_token: str) -> dict:
    """The logged-in user's own profile (id, username, avatar) -- `identify` scope."""
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=10) as http:
        response = await http.get(f"{API_BASE}/users/@me", headers=headers)
        response.raise_for_status()
        return response.json()


async def fetch_manageable_guilds(access_token: str) -> list[dict]:
    """Every guild this user can see, annotated with Discord's own permission
    bitfield -- callers filter to MANAGE_GUILD (owners always have it implicitly
    via `owner`, but Discord's API already folds that into `permissions` too)."""
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=10) as http:
        response = await http.get(f"{API_BASE}/users/@me/guilds", headers=headers)
        response.raise_for_status()
        return response.json()


MANAGE_GUILD_BIT = 0x20


def can_manage(guild: dict) -> bool:
    """Whether the OAuth'd user has Discord's own Manage Server permission on
    this guild -- the same gate every admin slash command already enforces."""
    return bool(int(guild.get("permissions", 0)) & MANAGE_GUILD_BIT)


def create_session_cookie(user: dict, token_response: dict) -> str:
    """Sign a session payload: who the user is, their own OAuth tokens, expiry."""
    payload = {
        "user_id": user["id"],
        "username": user["username"],
        "avatar": user.get("avatar"),
        "access_token": token_response["access_token"],
        "refresh_token": token_response.get("refresh_token"),
        "issued_at": int(time.time()),
    }
    return _serializer().dumps(payload)


def read_session(request: Request) -> dict | None:
    """Decode and verify the session cookie; None if missing, tampered, or expired."""
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    try:
        return _serializer().loads(raw, max_age=SESSION_MAX_AGE_SECONDS)
    except (BadSignature, SignatureExpired):
        return None
