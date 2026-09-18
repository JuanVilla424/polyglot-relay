"""Minimal status page for the Slack adapter -- deliberately thin, because
there is currently no workspace-level setting to administer (translation
config today is entirely per-user, via /polyglot-lang inside Slack itself).
No login: nothing here is sensitive, and there's nothing yet to gate behind
auth. Add "Sign in with Slack" the day there's a real per-workspace setting
to protect -- see the plan file for why this was deferred, not skipped.
"""

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from slack_bolt.async_app import AsyncApp

templates = Jinja2Templates(directory="slack_app/web/templates")


def create_app(bolt_app: AsyncApp) -> FastAPI:
    """The Slack stack's tiny status site: a healthcheck and a connection-state page."""
    app = FastAPI(title="polyglot-relay Slack status", docs_url=None, redoc_url=None)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        try:
            identity = await bolt_app.client.auth_test()
            team_name = identity.get("team")
            connected = True
        except Exception:  # pylint: disable=broad-except
            # The status page must render either way -- "not connected" IS the status.
            team_name = None
            connected = False
        return templates.TemplateResponse(
            "index.html",
            {"request": request, "connected": connected, "team_name": team_name},
        )

    return app
