"""Shared actions used by several handlers: recompute a bill, refresh its group message, notify people."""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup

from . import ui
from .config import Config
from .db import Repo
from .split import Item, Split, compute

log = logging.getLogger(__name__)


@dataclass
class Ctx:
    cfg: Config
    repo: Repo
    bot: Bot
    username: str  # bot username, for deep links


async def dm(ctx: Ctx, uid: int, text: str, kb: InlineKeyboardMarkup | None = None) -> bool:
    """Private message; False if the person never started the bot or blocked it."""
    try:
        await ctx.bot.send_message(uid, text, reply_markup=kb, disable_web_page_preview=True)
        return True
    except (TelegramForbiddenError, TelegramBadRequest) as e:
        log.info("dm failed: %s", type(e).__name__)  # no user id or text in the log
        return False


MEMBER = {"creator", "administrator", "member", "restricted"}


async def is_member(bot: Bot, chat_id: int, uid: int) -> bool:
    try:
        cm = await bot.get_chat_member(chat_id, uid)
    except TelegramBadRequest:
        return False
    return cm.status in MEMBER


async def locked(ctx: Ctx, bill, uid: int) -> bool:
    """Bills with "people": after someone got their amount early, their picks are frozen (the amount is already sent)."""
    return bool(bill["people"]) and uid != bill["payer_id"] and await ctx.repo.debt_for(bill["id"], uid) is not None


async def picking_problem(ctx: Ctx, bill, uid: int) -> str | None:
    """Why this person cannot mark dishes in this bill right now, or None if they can."""
    if not bill or bill["status"] != "open":
        return ui.BILL_CLOSED
    if bill["chat_id"] and not await is_member(ctx.bot, bill["chat_id"], uid):
        return ui.NOT_MEMBER
    if await locked(ctx, bill, uid):
        return ui.LOCKED
    return None


async def split_of(ctx: Ctx, bid: int):
    bill = await ctx.repo.bill(bid)
    items = await ctx.repo.items(bid)
    claims = await ctx.repo.claims(bid)
    parts = await ctx.repo.participants(bid)
    people = {p["id"]: (p["first_name"], p["username"]) for p in parts}
    s: Split = compute(items, claims, set(people), bill["service_percent"], ctx.cfg.round_to, bill["people"])
    return bill, items, claims, people, s


async def refresh_group(ctx: Ctx, bid: int) -> None:
    bill, items, claims, people, s = await split_of(ctx, bid)
    if not bill["group_message_id"]:
        return
    payer = await ctx.repo.user(bill["payer_id"])
    early = bill["status"] == "open" and bill["people"]  # people may already have their final amount and pay
    debts = await ctx.repo.debts(bid) if bill["status"] in ("closed", "done") or early else None
    text = ui.bill_text(ctx.cfg, bill, payer, items, claims, people, s, debts)
    try:
        await ctx.bot.edit_message_text(text, chat_id=bill["chat_id"], message_id=bill["group_message_id"],
                                        reply_markup=ui.bill_kb(bill, ctx.username, ctx.cfg), disable_web_page_preview=True)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            log.warning("refresh bill %s: %s", bid, e)


def read_picks(data: object, items: list[Item]) -> tuple[dict[int, int], bool]:
    """The Mini App's answer -> every dish of the bill with portions (0..qty), and whether they share the common things.
    `data` is {"p": {item_id: portions}, "j": bool}. Unknown ids are ignored; a wrong shape raises ValueError."""
    raw = data.get("p") if isinstance(data, dict) else None
    if not isinstance(raw, dict) or len(raw) > 500:
        raise ValueError("p must be an object")
    dishes = {it.id: it for it in items if not it.shared}
    picks = dict.fromkeys(dishes, 0)
    for k, v in raw.items():
        if not str(k).isdigit() or type(v) is not int:
            raise ValueError("p: id -> whole number")
        if int(k) in dishes:
            picks[int(k)] = max(0, min(dishes[int(k)].qty, v))
    joined = any(picks.values()) or data.get("j") is True
    return picks, joined


@dataclass
class Finish:
    kind: str  # final: the amount is fixed and sent with the card | estimate: may change until closing | none: picked nothing
    amount: int = 0
    sent: bool = True  # False: the private message with the amount did not reach them (never started the bot)


async def finish_picks(ctx: Ctx, bid: int, uid: int) -> Finish:
    """Someone pressed "Done": update the group message; on a bill with "people" send their final amount right away."""
    bill = await ctx.repo.bill(bid)
    await refresh_group(ctx, bid)
    _, _, _, _, s = await split_of(ctx, bid)
    if bill["people"] and uid != bill["payer_id"] and s.amounts.get(uid, 0) > 0:
        # The bill says how many ate, so this amount will not change: send it now, no need to wait for the rest.
        amount = s.amounts[uid]
        if not await ctx.repo.create_debt(bid, uid, amount):
            return Finish("final", amount)
        d = await ctx.repo.debt_for(bid, uid)
        sent = await send_debt(ctx, d, bill, await ctx.repo.user(bill["payer_id"]))
        u = await ctx.repo.user(uid)
        await dm(ctx, bill["payer_id"],
                 f"🧾 {ui.who(uid, u['first_name'], u['username'])} отметился в «{ui.escape(bill['title'])}»: "
                 f"{ui.money(amount, ctx.cfg)}. Когда деньги придут, нажми кнопку.",
                 ui.payer_paid_kb(d["id"], bid, uid))
        await refresh_group(ctx, bid)
        return Finish("final", amount, sent)
    if uid in s.amounts:
        return Finish("estimate", s.amounts[uid])
    return Finish("none")


async def close_bill(ctx: Ctx, bid: int) -> int:
    """Freeze amounts, create debts, DM every debtor. Returns the number of debtors."""
    bill, items, claims, people, s = await split_of(ctx, bid)
    had = {d["user_id"] for d in await ctx.repo.debts(bid)}  # got their amount early (bill with "people")
    owed = {u: a for u, a in s.amounts.items() if u != bill["payer_id"] and a > 0 and u not in had}
    await ctx.repo.create_debts(bid, owed)
    payer = await ctx.repo.user(bill["payer_id"])
    for d in await ctx.repo.debts(bid):
        if d["user_id"] in owed:
            await send_debt(ctx, d, bill, payer)
    await refresh_group(ctx, bid)
    await maybe_done(ctx, bid)  # nobody owes anything, or the early ones have all paid already
    return len(owed) + len(had)


async def send_debt(ctx: Ctx, debt, bill, payer, prefix: str = "") -> bool:
    text = (f"{prefix}🧾 <b>{ui.escape(bill['title'])}</b>\n"
            f"Ты должен {ui.who(payer['id'], payer['first_name'], payer['username'])}: <b>{ui.money(debt['amount'], ctx.cfg)}</b>\n\n"
            f"Карта: {ui.card_text(payer['card_number'], payer['card_holder'])}\n\n"
            "Переведи и пришли чек (фото или файл) или просто нажми «Я оплатил».")
    return await dm(ctx, debt["user_id"], text, ui.debt_kb(debt["id"]))


async def maybe_done(ctx: Ctx, bid: int) -> None:
    bill = await ctx.repo.bill(bid)
    if bill["status"] != "closed":  # an open bill can have early debts, but it is not finished
        return
    debts = await ctx.repo.debts(bid)
    if not debts:
        await ctx.repo.set_status(bid, "done")
        await refresh_group(ctx, bid)
        return
    if all(d["status"] == "confirmed" for d in debts):
        await ctx.repo.set_status(bid, "done")
        await refresh_group(ctx, bid)
        total = sum(d["amount"] for d in debts)
        await dm(ctx, bill["payer_id"],
                 f"🎉 Все скинули за «{ui.escape(bill['title'])}»: {ui.money(total, ctx.cfg)}.\n\n"
                 + await support_text(ctx), ui.donate_nudge_kb())


async def support_text(ctx: Ctx) -> str:
    """The "support the bot" nudge with the all-time top 5 donors under it."""
    rows = await ctx.repo.leaderboard(None, None, limit=5)
    lines = ["Если бот помог — можно поддержать сервер или купить автору кофе."]
    if rows:
        lines.append("\n🏆 <b>Топ-5 донатов за всё время</b>")
        medals = ["🥇", "🥈", "🥉"]
        for i, r in enumerate(rows):
            name = ui.escape(r["first_name"] or r["username"] or "")
            lines.append(f"{medals[i] if i < 3 else f'{i + 1}.'} {name} — {ui.money(r['total'], ctx.cfg)}")
    else:
        lines.append("\n🏆 В лидерборде пока никого — стань первым.")
    return "\n".join(lines)


def month_bounds(day: dt.date, tz) -> tuple[dt.datetime, dt.datetime]:
    start = dt.datetime(day.year, day.month, 1, tzinfo=tz)
    nxt = dt.datetime(day.year + (day.month == 12), day.month % 12 + 1, 1, tzinfo=tz)
    return start, nxt


async def server_status(ctx: Ctx) -> str:
    today = dt.datetime.now(ctx.cfg.tz).date()
    start, end = month_bounds(today, ctx.cfg.tz)
    got = await ctx.repo.collected("server", start, end)
    goal = ctx.cfg.server_goal
    return (f"🖥 <b>Сервер, {today:%m.%Y}</b>\n{ui.bar(got, goal)}\n"
            f"Собрано {ui.money(got, ctx.cfg)} из {ui.money(goal, ctx.cfg)} "
            f"(${ctx.cfg.server_cost_usd:g} + {ctx.cfg.server_tax_percent:g}% налог = ${ctx.cfg.server_goal_usd}).\n"
            "Если до конца месяца не соберётся, остаток автор платит сам — это видно в лидерборде.")
