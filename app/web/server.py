"""FastAPI app for the admin dashboard, embedded in the same process/event
loop as the Discord gateway connection (see app/main.py) so every route has
live access to `client`'s cached guilds/roles/channels without a second
Discord REST client, and every write goes through the exact same storage
functions the bot's own slash commands use -- one writer, no races.
"""

import discord
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.web import auth, routes_guilds, routes_settings
from app.web.discord_permissions import build_invite_url
from app.web.templating import templates


def create_app(client: discord.Client) -> FastAPI:
    """Build the dashboard ASGI app. `client` is the already-running bot
    client -- the dashboard never logs into Discord on its own."""
    app = FastAPI(title="polyglot-relay dashboard", docs_url=None, redoc_url=None)
    app.state.discord_client = client

    app.mount("/static", StaticFiles(directory="app/web/static"), name="static")
    app.include_router(routes_guilds.router)
    app.include_router(routes_settings.router)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok", "discord_ready": client.is_ready()}

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        session = auth.read_session(request)
        client_id = client.application_id
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "user": session,
                "configured": auth.is_configured(),
                "invite_url": build_invite_url(client_id) if client_id else None,
            },
        )

    return app
