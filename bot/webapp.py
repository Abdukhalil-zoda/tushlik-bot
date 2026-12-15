"""Serves the Mini App page for picking dishes. Nothing else: there is no API.

The bill travels inside the link (ui.picker_url) and the picks come back through Telegram itself (WebApp.sendData),
as an ordinary update the bot already receives by long polling (handlers.bills.from_app).
The page only needs a public HTTPS address, which is why this tiny server exists.
"""
from __future__ import annotations

import logging
from pathlib import Path

from aiohttp import web

from .core import Ctx

log = logging.getLogger(__name__)

PAGE = Path(__file__).resolve().parent / "static" / "picker.html"


async def page(request: web.Request) -> web.FileResponse:
    return web.FileResponse(PAGE, headers={"Cache-Control": "no-cache"})


def make_app() -> web.Application:
    app = web.Application(client_max_size=1024)  # nothing is ever posted here
    app.router.add_get("/", page)
    return app


async def start(ctx: Ctx) -> web.AppRunner:
    runner = web.AppRunner(make_app(), access_log=None)  # no access log: the link carries the bill's dishes
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", ctx.cfg.webapp_port).start()
    log.info("Mini App page on :%s, public at %s", ctx.cfg.webapp_port, ctx.cfg.webapp_url)
    return runner
