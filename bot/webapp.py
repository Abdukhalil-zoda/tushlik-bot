"""The Mini App for picking dishes: the page, plus a tiny JSON API for windows opened from a link.

Two ways in:
- From the group button (a t.me/<bot>?startapp=b<id> link): Telegram gives the page `b<id>` as start_param and signed
  initData. The page loads the bill with GET /api/bill and saves picks with POST /api/picks, both authorised by
  `Authorization: tma <initData>`; the user id comes only from initData that passed the check (initdata.validate).
  The result goes to the user's private chat; if the bot cannot write there, the API returns it for the page to show.
- From the reply-keyboard button in the private chat (fallback, e.g. /start b<id>): the bill rides in the link
  (ui.picker_url) and the picks come back through Telegram (WebApp.sendData) to handlers.bills.from_app.

Nothing here logs initData, query strings, bodies or who did what: there is no access log at all.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from aiohttp import web

from . import ui
from .core import Ctx, dm, finish_picks, picking_problem, read_picks
from .initdata import InitDataError, Launch, validate

log = logging.getLogger(__name__)

PAGE = Path(__file__).resolve().parent / "static" / "picker.html"
MAX_BODY = 4096  # {"b": id, "p": {item: portions}, "j": bool} for a big bill is well under this
CTX = web.AppKey("ctx", Ctx)
BILL_ARG = re.compile(r"b?(\d{1,10})")
NO_STORE = {"Cache-Control": "no-store"}


class ApiError(Exception):
    def __init__(self, status: int, text: str):
        self.status, self.text = status, text


def answer(data: dict, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, headers=NO_STORE,
                             dumps=lambda d: json.dumps(d, ensure_ascii=False, separators=(",", ":")))


@web.middleware
async def errors(request: web.Request, handler):
    """Short Russian messages as JSON for the page; nothing about the request goes to the log."""
    try:
        return await handler(request)
    except ApiError as e:
        return answer({"error": e.text}, e.status)
    except web.HTTPRequestEntityTooLarge:
        return answer({"error": ui.API_TOO_BIG}, 413)
    except web.HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - the page must get JSON; the log gets only the type and the route
        log.error("api %s %s failed: %s", request.method, request.path, type(e).__name__)
        return answer({"error": ui.API_FAILED}, 500)


async def page(request: web.Request) -> web.FileResponse:
    return web.FileResponse(PAGE, headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
                                           "Referrer-Policy": "no-referrer"})


def launch_of(request: web.Request) -> Launch:
    scheme, _, init_data = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "tma" or not init_data:
        raise ApiError(401, ui.API_AUTH)
    try:
        return validate(init_data.strip(), request.app[CTX].cfg.bot_token)
    except InitDataError:
        raise ApiError(401, ui.API_AUTH) from None


async def open_bill(ctx: Ctx, bid: int, uid: int):
    """The same rules as the chat buttons and sendData: open bill, group member (checked now), not locked."""
    bill = await ctx.repo.bill(bid)
    if not bill or bill["status"] == "draft":
        raise ApiError(404, ui.API_NO_BILL)
    problem = await picking_problem(ctx, bill, uid)
    if problem:
        raise ApiError(403 if problem == ui.NOT_MEMBER else 409, problem)
    return bill


async def get_bill(request: web.Request) -> web.Response:
    ctx, who = request.app[CTX], launch_of(request)
    m = BILL_ARG.fullmatch(request.query.get("b", ""))
    if not m:
        raise ApiError(400, ui.API_BAD)
    bid = int(m.group(1))
    bill = await open_bill(ctx, bid, who.user_id)
    items = await ctx.repo.items(bid)
    claims = await ctx.repo.claims(bid)
    mine = {iid: c[who.user_id] for iid, c in claims.items() if who.user_id in c}
    joined = who.user_id in {p["id"] for p in await ctx.repo.participants(bid)}
    return answer(ui.picker_data(bill, items, mine, joined, ctx.cfg) | {"bot": ctx.username})


async def post_picks(request: web.Request) -> web.Response:
    ctx, who = request.app[CTX], launch_of(request)
    if request.content_type != "application/json":
        raise ApiError(415, ui.API_BAD)
    if request.content_length is None:
        raise ApiError(411, ui.API_BAD)
    if request.content_length > MAX_BODY:
        raise ApiError(413, ui.API_TOO_BIG)
    try:
        data = json.loads(await request.read())
        bid = int(data["b"])
    except (ValueError, TypeError, KeyError, UnicodeDecodeError):
        raise ApiError(400, ui.API_BAD) from None
    uid = who.user_id  # never from the body
    bill = await open_bill(ctx, bid, uid)
    try:
        picks, joined = read_picks(data, await ctx.repo.items(bid))
    except ValueError:
        raise ApiError(400, ui.API_BAD) from None
    await ctx.repo.upsert_user(uid, who.username, who.first_name)
    await ctx.repo.set_picks(bid, uid, picks, joined or uid == bill["payer_id"])
    f = await finish_picks(ctx, bid, uid)  # also re-renders the group message
    text = ui.finish_text(f.kind, f.amount, ctx.cfg)
    delivered = await dm(ctx, uid, text) and f.sent  # never anything personal in the group
    out = {"ok": True, "kind": f.kind, "amount": f.amount, "text": text, "dm": delivered, "bot": ctx.username,
           "note": ui.API_IN_DM if delivered else ui.API_NO_DM, "pay": None}
    if f.kind == "final":  # the exact amount is known: show where to pay right in the window (it is private to this user)
        payer = await ctx.repo.user(bill["payer_id"])
        out["pay"] = {"to": payer["first_name"] or payer["username"] or "", "card": payer["card_number"] or "",
                      "holder": payer["card_holder"] or "", "amount": ui.money(f.amount, ctx.cfg)}
    return answer(out)


def make_app(ctx: Ctx | None = None) -> web.Application:
    app = web.Application(client_max_size=MAX_BODY, middlewares=[errors])
    app.router.add_get("/", page)
    if ctx is not None:
        app[CTX] = ctx
        app.router.add_get("/api/bill", get_bill, allow_head=False)
        app.router.add_post("/api/picks", post_picks)
    return app


async def start(ctx: Ctx) -> web.AppRunner:
    runner = web.AppRunner(make_app(ctx), access_log=None)  # no access log: links and headers carry user data
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", ctx.cfg.webapp_port).start()
    log.info("Mini App on :%s, public at %s", ctx.cfg.webapp_port, ctx.cfg.webapp_url)
    return runner
