from dataclasses import replace
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from bot import ui
from bot.config import Config
from bot.split import Item, compute

CFG = Config("t", "db", 1, "8600 0000 0000 0000", "OWNER", "https://example.com/repo", "сум", 100,
             Decimal(10), Decimal(12), 12800, ZoneInfo("Asia/Tashkent"))
ITEMS = [Item(1, "Плов", 45000, 3), Item(2, "Чай <горячий>", 12000, 1, shared=True)]
PAYER = {"id": 1, "first_name": "Босс", "username": "boss"}
PEOPLE = {1: ("Босс", "boss"), 2: ("Али", None)}


def bill(status):
    return {"id": 7, "title": "Обед & чай", "service_percent": Decimal(10), "status": status}


def test_open_bill_shows_estimates_and_escapes_html():
    claims = {1: {1: 1, 2: 2}}
    s = compute(ITEMS, claims, {1, 2}, 10, 100)
    text = ui.bill_text(CFG, bill("open"), PAYER, ITEMS, claims, PEOPLE, s)
    assert "Обед &amp; чай" in text and "Чай &lt;горячий&gt;" in text
    assert "предварительно" in text and "Не выбрано" not in text
    kb = ui.bill_kb(bill("open"), "tushlik_bot", CFG)
    assert kb.inline_keyboard[0][0].url == "https://t.me/tushlik_bot?start=b7"


def test_closed_bill_tags_debtors_with_status():
    claims = {1: {2: 1}}
    s = compute(ITEMS, claims, {1, 2}, 10, 100)
    debts = [{"user_id": 2, "first_name": "Али", "username": None, "amount": 56200, "status": "reported", "remind_at": None}]
    text = ui.bill_text(CFG, bill("closed"), PAYER, ITEMS, claims, PEOPLE, s, debts)
    assert '🕓 <a href="tg://user?id=2">Али</a> — 56 200 сум' in text
    assert "Не выбрано: Плов ×2" in text
    assert ui.bill_kb(bill("closed"), "x", CFG) is None


@pytest.mark.parametrize("url, short, want", [
    ("", "", "https://t.me/tushlik_bot?start=b7"),            # no Mini App: deep link to the private chat
    ("", "pick", "https://t.me/tushlik_bot?start=b7"),        # a short name alone does not turn the app on
    ("https://app.example", "", "https://t.me/tushlik_bot?startapp=b7"),  # the bot's Main Mini App
    ("https://app.example", "pick", "https://t.me/tushlik_bot/pick?startapp=b7"),  # an app from /newapp
])
def test_group_button_opens_the_mini_app_when_it_is_on(url, short, want):
    cfg = replace(CFG, webapp_url=url, webapp_short_name=short)
    assert ui.mark_url(7, "tushlik_bot", cfg) == want
    assert ui.bill_kb(bill("open"), "tushlik_bot", cfg).inline_keyboard[0][0].url == want
    assert ui.share_kb(7, "tushlik_bot", cfg).inline_keyboard[0][0].url == want


def test_server_goal_and_bar():
    assert CFG.server_goal_usd == Decimal("11.20")
    assert CFG.server_goal == 143360
    assert ui.bar(0, 100) == "░" * 10 + " 0%"
    assert ui.bar(150, 100) == "▓" * 10 + " 100%"


def test_callback_data_fits_telegram_limit():
    for cb in (ui.Pick(bill=2**31 - 1, item=2**31 - 1, op="+"), ui.Post(bill=2**31 - 1, chat=-1009999999999999),
               ui.DebtA(debt=2**31 - 1, a="receipt"), ui.Don(a="receipt", kind="coffee", id=2**31 - 1)):
        assert len(cb.pack().encode()) <= 64


def test_pick_keyboard_has_three_buttons_per_dish():
    kb = ui.pick_kb(7, ITEMS, {1: 2})
    assert [b.text for b in kb.inline_keyboard[0]] == ["✅ Плов 2/3", "−", "+"]
    assert kb.inline_keyboard[-1][0].text == "✅ Готово"


def test_people_keyboard_and_paid_button_fit_telegram_limits():
    from bot import ui
    kb = ui.people_kb(123456)
    labels = [b.text for row in kb.inline_keyboard for b in row]
    assert labels[0] == "2" and labels[-1] == "Пропустить"
    for row in kb.inline_keyboard + ui.payer_paid_kb(987654).inline_keyboard:
        for b in row:
            assert len(b.callback_data.encode()) <= 64


def test_without_debt_keeps_other_rows():
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    from bot import ui
    from bot.handlers.debts import without_debt
    rows = [[InlineKeyboardButton(text=t, callback_data=ui.DebtA(debt=d, a=a).pack())]
            for d, a, t in [(5, "ok", "a"), (5, "ping", "b"), (51, "ok", "c")]]
    left = without_debt(InlineKeyboardMarkup(inline_keyboard=rows), 5)
    assert [r[0].text for r in left.inline_keyboard] == ["c"]
    assert without_debt(None, 5) is None


def test_kick_callback_fits_and_roundtrips():
    from bot import ui
    data = ui.Kick(bill=2147483647, user=9_999_999_999, ok=1).pack()
    assert len(data.encode()) <= 64
    back = ui.Kick.unpack(data)
    assert (back.bill, back.user, back.ok) == (2147483647, 9_999_999_999, 1)
    labels = [b.text for r in ui.payer_paid_kb(5, 7, 8).inline_keyboard for b in r]
    assert labels == ["✅ Оплатил", "❌ Не ел, убрать"]


def test_share_kb_is_only_the_deep_link():
    from bot import ui
    kb = ui.share_kb(42, "EZ_calcbot", CFG)
    buttons = [b for r in kb.inline_keyboard for b in r]
    assert len(buttons) == 1 and buttons[0].url == "https://t.me/EZ_calcbot?start=b42"
    assert len(ui.BillA(bill=2147483647, a="nogroup").pack().encode()) <= 64


def test_owner_donation_buttons_round_trip():
    from bot import ui
    for row in ui.owner_don_kb(3).inline_keyboard:
        for b in row:
            d = ui.Don.unpack(b.callback_data)
            assert d.id == 3 and d.a in {"ok", "no"}
    assert ui.Don.unpack(ui.Don(a="kind", kind="server").pack()).kind == "server"


def test_top_kb_starts_with_all_time_and_has_week():
    from bot import ui
    periods = [ui.Top.unpack(b.callback_data).period for r in ui.top_kb().inline_keyboard for b in r]
    assert periods == ["all", "week", "month", "prev"]
