"""The Mini App JSON API (bot/webapp.py) against an in-memory repo and a fake bot: no network, no database."""
import asyncio
import json
import time
from dataclasses import replace
from decimal import Decimal
from urllib.parse import urlencode

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiohttp.test_utils import TestClient, TestServer

from bot import ui, webapp
from bot.config import Config
from bot.core import Ctx
from bot.initdata import sign
from bot.split import Item

TOKEN = "123456:TEST-token-not-real"
CFG = replace(Config(TOKEN, "db", 1, "", "", "", "сум", 100, Decimal(10), Decimal(12), 12800, None),
              webapp_url="https://app.example")
GROUP, PAYER, ALI, STRANGER = -100500, 1, 42, 77


class Repo:
    def __init__(self, people=None, status="open"):
        self.bills = {7: {"id": 7, "title": "Обед", "service_percent": Decimal(0), "status": status, "chat_id": GROUP,
                          "group_message_id": 555, "payer_id": PAYER, "people": people}}
        self.item_list = [Item(1, "Плов", 40000, 2), Item(2, "Чай", 10000, 1, shared=True)]
        self.claim = {1: {PAYER: 1}}
        self.parts = {7: {PAYER}}
        self.users = {PAYER: {"id": PAYER, "first_name": "Payer", "username": None,
                              "card_number": "8600 0000 0000 0000", "card_holder": "TEST HOLDER"}}
        self.debt_rows = []

    async def bill(self, bid):
        return self.bills.get(bid)

    async def items(self, bid):
        return list(self.item_list)

    async def claims(self, bid):
        return {i: dict(c) for i, c in self.claim.items() if c}

    async def participants(self, bid):
        return [{"id": u, "first_name": self.users.get(u, {}).get("first_name", ""), "username": None}
                for u in sorted(self.parts.get(bid, ()))]

    async def user(self, uid):
        return self.users.get(uid)

    async def upsert_user(self, uid, username, first_name):
        self.users.setdefault(uid, {"id": uid, "card_number": None, "card_holder": None})
        self.users[uid] |= {"username": username, "first_name": first_name}

    async def set_picks(self, bid, uid, picks, joined):
        for iid, n in picks.items():
            self.claim.setdefault(iid, {})[uid] = n
            if not n:
                del self.claim[iid][uid]
        (self.parts[bid].add if joined else self.parts[bid].discard)(uid)

    async def debt_for(self, bid, uid):
        return next((d for d in self.debt_rows if d["bill_id"] == bid and d["user_id"] == uid), None)

    async def create_debt(self, bid, uid, amount):
        if await self.debt_for(bid, uid):
            return False
        u = self.users[uid]
        self.debt_rows.append({"id": len(self.debt_rows) + 1, "bill_id": bid, "user_id": uid, "amount": amount,
                               "status": "pending", "remind_at": None, "first_name": u["first_name"], "username": None})
        return True

    async def debts(self, bid):
        return [d for d in self.debt_rows if d["bill_id"] == bid]


class Bot:
    def __init__(self, members=(PAYER, ALI), blocked=()):
        self.members, self.blocked = set(members), set(blocked)
        self.sent, self.edited = [], []

    async def get_chat_member(self, chat_id, uid):
        return type("M", (), {"status": "member" if uid in self.members else "left"})()

    async def send_message(self, chat_id, text, **kw):
        if chat_id in self.blocked:
            raise TelegramForbiddenError(None, "Forbidden: bot can't initiate conversation with a user")
        self.sent.append((chat_id, text))

    async def edit_message_text(self, text, chat_id, message_id, **kw):
        self.edited.append((chat_id, message_id, text))


def init_data(uid=ALI, token=TOKEN, start="b7"):
    fields = {"auth_date": str(int(time.time())), "start_param": start,
              "user": json.dumps({"id": uid, "first_name": "Али", "username": "ali", "allows_write_to_pm": True})}
    return urlencode(fields | {"hash": sign(fields, token)})


def auth(**kw):
    return {"Authorization": "tma " + init_data(**kw)}


def call(ctx, method, path, **kw):
    async def go():
        async with TestClient(TestServer(webapp.make_app(ctx))) as client:
            r = await client.request(method, path, **kw)
            return r.status, (await r.json() if r.content_type == "application/json" else await r.text())
    return asyncio.run(go())


def make(repo=None, bot=None):
    return Ctx(CFG, repo or Repo(), bot or Bot(), "tushlik_bot")


# --- GET /api/bill ---------------------------------------------------------------------------------------------


def test_get_bill_returns_dishes_my_picks_and_joined():
    ctx = make()
    ctx.repo.claim[1][ALI] = 1
    ctx.repo.parts[7].add(ALI)
    status, data = call(ctx, "GET", "/api/bill?b=7", headers=auth())
    assert status == 200
    assert data["b"] == 7 and data["t"] == "Обед" and data["m"] == {"1": 1} and data["j"] == 1
    assert data["i"] == [[1, "Плов", 40000, 2, 0, 0], [2, "Чай", 10000, 1, 1, 0]] and data["bot"] == "tushlik_bot"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer x"}, {"Authorization": "tma "},
                                     {"Authorization": "tma hash=00&auth_date=1"}])
def test_get_bill_without_valid_init_data_is_401(headers):
    status, data = call(make(), "GET", "/api/bill?b=7", headers=headers)
    assert status == 401 and data["error"] == ui.API_AUTH


def test_init_data_signed_with_another_token_is_401():
    status, _ = call(make(), "GET", "/api/bill?b=7", headers=auth(token="999:other-bot"))
    assert status == 401


@pytest.mark.parametrize("q, want", [("b=x", 400), ("", 400), ("b=8", 404), ("b=b7", 200)])
def test_get_bill_argument(q, want):
    assert call(make(), "GET", f"/api/bill?{q}", headers=auth())[0] == want


def test_get_bill_for_a_non_member_is_403():
    status, data = call(make(), "GET", "/api/bill?b=7", headers=auth(uid=STRANGER))
    assert status == 403 and data["error"] == ui.NOT_MEMBER


# --- POST /api/picks ---------------------------------------------------------------------------------------------


def post(ctx, body, headers=None, **kw):
    raw = body if isinstance(body, (bytes, str)) else json.dumps(body)
    return call(ctx, "POST", "/api/picks", data=raw,
                headers={"Content-Type": "application/json"} | (auth(**kw) if headers is None else headers))


def test_post_picks_saves_them_answers_in_dm_and_rerenders_the_group():
    ctx = make()
    status, data = post(ctx, {"b": 7, "p": {"1": 1}, "j": False})
    assert status == 200 and data["ok"] and data["dm"] and data["pay"] is None and data["kind"] == "estimate"
    assert ctx.repo.claim[1] == {PAYER: 1, ALI: 1} and ALI in ctx.repo.parts[7]
    assert ctx.bot.sent == [(ALI, ui.finish_text("estimate", data["amount"], CFG))]
    assert [e[:2] for e in ctx.bot.edited] == [(GROUP, 555)]  # the group message is edited, nothing new posted there


def test_user_id_comes_from_init_data_not_from_the_body():
    ctx = make()
    status, _ = post(ctx, {"b": 7, "p": {"1": 1}, "user": PAYER, "uid": PAYER, "u": PAYER})
    assert status == 200 and ctx.repo.claim[1] == {PAYER: 1, ALI: 1}


def test_final_amount_when_dm_is_forbidden_comes_back_with_the_card():
    ctx = make(Repo(people=2), Bot(blocked={ALI}))
    status, data = post(ctx, {"b": 7, "p": {"1": 1}})
    assert status == 200 and data["kind"] == "final" and not data["dm"] and data["note"] == ui.API_NO_DM
    assert data["pay"] == {"to": "Payer", "card": "8600 0000 0000 0000", "holder": "TEST HOLDER",
                           "amount": ui.money(data["amount"], CFG)}
    assert ctx.repo.debt_rows[0]["user_id"] == ALI
    assert all(chat != GROUP for chat, _ in ctx.bot.sent)  # nothing personal in the group
    assert [chat for chat, _ in ctx.bot.sent] == [PAYER]   # only the payer hears about it


def test_final_amount_with_dm_working_also_returns_the_card_for_the_window():
    ctx = make(Repo(people=2))
    status, data = post(ctx, {"b": 7, "p": {"1": 1}})
    assert status == 200 and data["dm"] and data["pay"]["card"] == "8600 0000 0000 0000"
    assert {chat for chat, _ in ctx.bot.sent} == {ALI, PAYER}


def test_locked_picks_are_409():
    ctx = make(Repo(people=2))
    asyncio.run(ctx.repo.upsert_user(ALI, "ali", "Али"))
    asyncio.run(ctx.repo.create_debt(7, ALI, 20000))
    status, data = post(ctx, {"b": 7, "p": {"1": 2}})
    assert status == 409 and data["error"] == ui.LOCKED and ALI not in ctx.repo.claim[1]


@pytest.mark.parametrize("bill_status", ["closed", "done", "cancelled"])
def test_closed_bill_is_409(bill_status):
    ctx = make(Repo(status=bill_status))
    status, data = post(ctx, {"b": 7, "p": {"1": 1}})
    assert status == 409 and data["error"] == ui.BILL_CLOSED and ctx.bot.sent == []


def test_non_member_cannot_post():
    ctx = make()
    status, _ = post(ctx, {"b": 7, "p": {"1": 1}}, uid=STRANGER)
    assert status == 403 and STRANGER not in ctx.repo.claim[1]


def test_oversized_body_is_413():
    status, data = post(make(), {"b": 7, "p": {"1": 1}, "pad": "x" * 5000})
    assert status == 413 and data["error"] == ui.API_TOO_BIG


@pytest.mark.parametrize("body", ["not json", {"p": {"1": 1}}, {"b": 7, "p": []}, {"b": 7, "p": {"1": "2"}}])
def test_bad_body_is_400(body):
    assert post(make(), body)[0] == 400


def test_post_needs_json_and_init_data():
    assert call(make(), "POST", "/api/picks", data="b=7", headers=auth() | {"Content-Type": "text/plain"})[0] == 415
    assert post(make(), {"b": 7, "p": {}}, headers={})[0] == 401


def test_the_page_is_still_served_and_api_methods_are_strict():
    ctx = make()
    status, text = call(ctx, "GET", "/")
    assert status == 200 and "telegram-web-app.js" in text
    assert call(ctx, "POST", "/api/bill", headers=auth())[0] == 405
    assert call(ctx, "GET", "/api/picks", headers=auth())[0] == 405
