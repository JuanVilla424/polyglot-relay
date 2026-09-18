"""Entry point for the Slack adapter: Bolt over Socket Mode.

Socket Mode keeps the Slack connection itself outbound (a websocket to Slack
over 443) -- the same posture as the Discord gateway connection. The process
now also serves a small public status page (slack_app/web), so unlike the
Slack connection it DOES need an inbound port; see docker-compose.slack.yml.
"""

import asyncio
import signal
from pathlib import Path

import uvicorn
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

from slack_app import handlers
from slack_app.config import DASHBOARD_PORT, SLACK_APP_TOKEN, SLACK_BOT_TOKEN
from slack_app.logger import logger
from slack_app.web.server import create_app

HEARTBEAT_PATH = Path("/tmp/healthy")
_HEARTBEAT_SECONDS = 30

app = AsyncApp(token=SLACK_BOT_TOKEN)
handlers.register(app)


async def _heartbeat() -> None:
    """Touch a file the Docker healthcheck watches, proving the loop is alive."""
    while True:
        HEARTBEAT_PATH.touch()
        await asyncio.sleep(_HEARTBEAT_SECONDS)


async def _run() -> None:
    """Run the heartbeat, the socket-mode handler, and the status page's web
    server as tasks on the same loop, with one shared shutdown path so
    `docker stop` (SIGTERM) still works cleanly."""
    heartbeat_task = asyncio.create_task(_heartbeat())
    handler = AsyncSocketModeHandler(app, SLACK_APP_TOKEN)
    handler_task = asyncio.create_task(handler.start_async())

    web_server = uvicorn.Server(
        uvicorn.Config(create_app(app), host="0.0.0.0", port=DASHBOARD_PORT, log_level="warning")
    )
    # Uvicorn installs its own SIGINT/SIGTERM handlers by default; shutdown is
    # driven from the one handler below instead, so nothing fights over them.
    web_server.install_signal_handlers = lambda: None

    async def _shutdown() -> None:
        logger.info("shutting down (signal received)")
        web_server.should_exit = True
        handler_task.cancel()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(_shutdown()))

    logger.info("starting Slack socket-mode handler")
    try:
        results = await asyncio.gather(handler_task, web_server.serve(), return_exceptions=True)
        for result in results:
            # CancelledError (the expected outcome of a signal-driven shutdown)
            # is a BaseException, not an Exception, so it never matches here.
            if isinstance(result, Exception):
                logger.error("a run task exited with an error", exc_info=result)
    finally:
        heartbeat_task.cancel()


def main() -> None:
    """Run the Slack client until the process is stopped."""
    asyncio.run(_run())


if __name__ == "__main__":
    main()
