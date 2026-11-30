"""Login, logout, and the server picker -- the carl.gg-style landing page
after login: every server you can manage, split into ones the bot is
already in (click through to settings) and ones it isn't (invite it).
"""

import secrets

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.config import DASHBOARD_BASE_URL
from app.web import auth
from app.web.discord_permissions import build_invite_url
from app.web.templating import templates

router = APIRouter()


def _session_cookie_is_secure() -> bool:
    """Only mark the cookie Secure when actually served over https -- otherwise
    local http testing (see plan verification step 1) would silently drop it."""
    return bool(DASHBOARD_BASE_URL and DASHBOARD_BASE_URL.startswith("https://"))


def _guild_icon_url(guild: dict) -> str | None:
    if not guild.get("icon"):
        return None
    return f"https://cdn.discordapp.com/icons/{guild['id']}/{guild['icon']}.png"


def _client_id(request: Request) -> int | None:
    """The app's client_id, read live off the connected bot rather than .env
    -- see the module docstring in app/web/auth.py for why."""
    return request.app.state.discord_client.application_id


@router.get("/auth/login")
async def login(request: Request):
    """Start the Discord OAuth2 login: set the CSRF state cookie and redirect to Discord."""
    client_id = _client_id(request)
    if not auth.is_configured() or client_id is None:
        return HTMLResponse(
            "Dashboard login isn't ready yet (still connecting to Discord, or not "
            "configured -- ask the bot owner). Try again in a moment.",
            status_code=503,
        )
    state = auth.new_state()
    response = RedirectResponse(auth.build_authorize_url(state, client_id))
    response.set_cookie(auth.STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax")
    return response


@router.get("/auth/callback")
async def callback(request: Request, code: str = "", state: str = ""):
    """Finish the OAuth2 login: verify the state, exchange the code, and set the session cookie."""
    expected_state = request.cookies.get(auth.STATE_COOKIE)
    if (
        not code
        or not state
        or not expected_state
        or not secrets.compare_digest(state, expected_state)
    ):
        return HTMLResponse("Login failed: invalid or expired state, try again.", status_code=400)
    client_id = _client_id(request)
    if client_id is None:
        return HTMLResponse(
            "Bot isn't connected right now, try again in a moment.", status_code=503
        )
    token_response = await auth.exchange_code(code, client_id)
    user = await auth.fetch_identity(token_response["access_token"])
    session_value = auth.create_session_cookie(user, token_response)
    response = RedirectResponse("/guilds", status_code=303)
    response.set_cookie(
        auth.SESSION_COOKIE,
        session_value,
        max_age=auth.SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=_session_cookie_is_secure(),
    )
    response.delete_cookie(auth.STATE_COOKIE)
    return response


@router.get("/auth/logout")
async def logout():
    """Drop the session cookie and go back to the landing page."""
    response = RedirectResponse("/")
    response.delete_cookie(auth.SESSION_COOKIE)
    return response


@router.get("/guilds", response_class=HTMLResponse)
async def guild_picker(request: Request):
    """List the servers this user can manage, split by whether the bot is already in them."""
    session = auth.read_session(request)
    if session is None:
        return RedirectResponse("/auth/login")

    client = request.app.state.discord_client
    bot_guild_ids = {guild.id for guild in client.guilds}

    guilds = await auth.fetch_manageable_guilds(session["access_token"])
    manageable = [g for g in guilds if auth.can_manage(g)]
    for guild in manageable:
        guild["bot_present"] = int(guild["id"]) in bot_guild_ids
        guild["icon_url"] = _guild_icon_url(guild)
    manageable.sort(key=lambda g: (not g["bot_present"], g["name"].lower()))

    client_id = _client_id(request)
    return templates.TemplateResponse(
        "guilds.html",
        {
            "request": request,
            "user": session,
            "guilds": manageable,
            "invite_url": build_invite_url(client_id) if client_id else None,
        },
    )
