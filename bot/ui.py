"""Callback data, keyboards and message texts. Change wording here, not in handlers."""
from __future__ import annotations

import base64
import datetime as dt
import json
from html import escape

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

from .config import Config
from .split import Item, Split, bill_total

# --- callback data (max 64 bytes each) ---------------------------------------


class Menu(CallbackData, prefix="m"):
    a: str  # home | help | prompt | bills | card | donate | top | server | about


class Post(CallbackData, prefix="p"):
    bill: int
    chat: int


class Pick(CallbackData, prefix="k"):
    bill: int
    item: int
    op: str  # + | -


class BillA(CallbackData, prefix="b"):
    bill: int
    a: str  # done | shared | close | close_ok | cancel | view | pick


class People(CallbackData, prefix="h"):
    bill: int
    n: int  # how many ate, payer included; 0 = skip


class Kick(CallbackData, prefix="x"):
    bill: int
    user: int
    ok: int = 0  # 0 = ask to confirm, 1 = remove


class DebtA(CallbackData, prefix="d"):
    debt: int
    a: str  # paid | receipt | later | back | l1 | l3 | lt | ok | no | ping


class Don(CallbackData, prefix="n"):
    a: str  # kind | sent | receipt | cancel | ok | no
    kind: str | None = None  # an empty str packs to "" and unpacks as None, so "" would fail to parse
    id: int = 0


class Top(CallbackData, prefix="t"):
    period: str  # all | week | month | prev


# --- formatting --------------------------------------------------------------


def money(n: int | float, cfg: Config) -> str:
    return f"{int(round(n)):,}".replace(",", " ") + f" {cfg.currency}"


def who(uid: int, first_name: str | None, username: str | None = None) -> str:
    """A mention: tags the person in a group."""
    name = escape(first_name or username or str(uid))
    return f'<a href="tg://user?id={uid}">{name}</a>'


def bar(part: int, whole: int, width: int = 10) -> str:
    p = 0 if whole <= 0 else min(1.0, part / whole)
    full = round(p * width)
    return "▓" * full + "░" * (width - full) + f" {round(p * 100)}%"


def card_text(number: str | None, holder: str | None) -> str:
    if not number:
        return "карта не указана"
    return f"<code>{escape(number)}</code>" + (f" ({escape(holder)})" if holder else "")


BILL_CLOSED = "Этот счёт уже закрыт или отменён."
NOT_MEMBER = "Отмечать могут только участники группы, где опубликован счёт."
LOCKED = "Твоя сумма уже отправлена. Если ошибся с блюдами, напиши тому, кто платил."


APP_BROKEN = "Не смог прочитать выбор из приложения. Открой счёт ещё раз кнопкой в группе."

# Mini App API (webapp.py): short answers the page shows as they are (plain text, no HTML).
API_AUTH = "Не получилось проверить, кто ты. Закрой окно и открой счёт ещё раз кнопкой в группе."
API_BAD = "Не понял запрос. Закрой окно и открой счёт ещё раз кнопкой в группе."
API_TOO_BIG = "Слишком большой запрос."
API_NO_BILL = "Такого счёта нет. Открой счёт кнопкой в группе."
API_FAILED = "Что-то сломалось на сервере. Попробуй ещё раз чуть позже."
API_IN_DM = "Подробности я прислал в чат с ботом."
API_NO_DM = "Не могу написать тебе в личку: открой чат с ботом и нажми «Старт», туда придут сумма, карта и напоминания."


def app_text(title: str) -> str:
    return (f"🧾 <b>{escape(title)}</b>\nНажми «🍽 Выбрать блюда» внизу, отметь, что ты ел, и нажми «Готово». "
            "Сумму пришлю сюда.")


def finish_text(kind: str, amount: int, cfg: Config) -> str:
    """What someone sees after pressing "Done" (in the chat or in the Mini App)."""
    if kind == "final":
        return f"✅ Записал. Твоя сумма: {money(amount, cfg)}, она уже не изменится."
    if kind == "estimate":
        return (f"✅ Записал. Твоя доля сейчас {money(amount, cfg)}. Когда платил закроет счёт, "
                "я пришлю точную сумму и карту.")
    return "Ты ничего не отметил. Если передумаешь, нажми кнопку в группе ещё раз."


STATUS = {"pending": "⏳", "reported": "🕓", "confirmed": "✅"}

HELP = """<b>Как разделить счёт</b>

1. Один раз укажи свою карту: /card
2. Пришли мне сюда JSON с чеком (текстом или файлом .json):
<pre>{example}</pre>
• <code>items</code> — блюда; <code>qty</code> — сколько порций (по умолчанию 1), <code>price</code> — цена одной порции.
• <code>me</code> — сколько порций этого блюда ел ты сам (необязательно): отмечу за тобой сразу. Остальные отметят себя сами.
• <code>shared</code> — общее (чай, хлеб): делится поровну на всех участников, включая тебя.
• <code>service_percent</code> — обслуживание в процентах, добавляется к доле каждого.
• <code>no_service</code>: <code>true</code> у позиции — на неё обслуживание не начисляется (такси, доставка, вода из магазина).
• <code>total</code> — итог по чеку, необязательно: я сверю его со своим подсчётом.
• <code>people</code> — сколько всего ело человек, включая тебя, необязательно. Тогда общее сразу делится на это число, \
и каждый, кто отметился, сразу получает сумму и карту, не дожидаясь остальных.
3. Выбери группу — я опубликую счёт там. Или «Без группы»: в любом чате набери @бота, выбери счёт, \
и каждый по кнопке отметит, что ел.
4. Нажми «Закрыть счёт». Каждому придёт сумма и твоя карта. Кто скинул — отметь сам одной кнопкой «оплатил», \
остальных можно пингануть.

Проще всего через ИИ: /menu → «🤖 Промпт для ИИ», скопируй промпт и отправь его в Claude или ChatGPT вместе с фото чека."""

EXAMPLE = """{
  "title": "Обед в Рохат",
  "items": [
    {"name": "Плов", "price": 45000, "qty": 3, "me": 1},
    {"name": "Лагман", "price": 38000}
  ],
  "shared": [
    {"name": "Чай", "price": 12000},
    {"name": "Хлеб", "price": 4000, "qty": 2},
    {"name": "Такси", "price": 30000, "no_service": true}
  ],
  "service_percent": 15,
  "total": 251950,
  "people": 3
}"""


AI_PROMPT = """Ты помогаешь разделить счёт за обед. По фото чека составь JSON строго в таком формате и выведи только JSON, без пояснений:

{
  "title": "Название заведения и дата",
  "items": [{"name": "Блюдо", "price": 45000, "qty": 2, "me": 1}],
  "shared": [{"name": "Чай", "price": 12000}],
  "service_percent": 15,
  "total": 0,
  "people": 0
}

Правила:
- price — цена ОДНОЙ порции целым числом, без пробелов; qty — количество по чеку (если 1, можно не писать).
- items — блюда, которые ели отдельные люди; shared — общее на всех: чай, хлеб, салаты, закуски.
- me — сколько порций этого блюда ел я сам (из моих слов ниже); если не сказано, не пиши.
- service_percent — процент обслуживания из чека (часто 10–15); если его нет, 0.
- Если на позицию обслуживание не начисляется (такси, доставка, вода из магазина), добавь ей "no_service": true.
- total — итог к оплате по чеку; people — сколько человек ело, если я сказал.
- Ничего не придумывай: только то, что есть на фото и в моих словах.

Что ел я и сколько нас было: """


def home_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🧾 Как разделить счёт", callback_data=Menu(a="help"))
    b.button(text="🤖 Промпт для ИИ", callback_data=Menu(a="prompt"))
    b.button(text="📋 Мои счета", callback_data=Menu(a="bills"))
    b.button(text="💳 Моя карта", callback_data=Menu(a="card"))
    b.button(text="💛 Поддержать", callback_data=Menu(a="donate"))
    b.button(text="🏆 Лидерборд", callback_data=Menu(a="top"))
    b.button(text="🖥 Сервер", callback_data=Menu(a="server"))
    b.button(text="ℹ️ Open source", callback_data=Menu(a="about"))
    b.adjust(2, 2, 2, 2)
    return b.as_markup()


def home_text() -> str:
    return ("👋 Я делю общий счёт за обед.\n\n"
            "Один платит, я считаю, кто сколько должен, присылаю каждому сумму и карту и слежу, кто уже скинул.")


# --- bill in the group ---------------------------------------------------------


def bill_text(cfg: Config, bill, payer, items: list[Item], claims: dict[int, dict[int, int]],
              people: dict[int, tuple[str, str | None]], split: Split, debts: list | None = None) -> str:
    """people: user_id -> (first_name, username)."""
    def name(u: int) -> str:
        fn, un = people.get(u, (str(u), None))
        return escape(fn or un or str(u))

    lines = [f"🧾 <b>{escape(bill['title'])}</b>", f"Платил: {who(payer['id'], payer['first_name'], payer['username'])}"]
    svc = bill["service_percent"]
    with_svc = bill_total(items, svc)
    lines.append(f"Сумма: {money(with_svc, cfg)}" + (f" (с обслуживанием {svc:g}%)" if svc else ""))
    dishes = [it for it in items if not it.shared]
    if dishes:
        lines.append("\n<b>Блюда</b>")
        for it in dishes:
            qty = f" × {it.qty}" if it.qty > 1 else ""
            c = claims.get(it.id, {})
            picked = ", ".join(f"{name(u)}" + (f" {n}" if n > 1 or it.qty > 1 else "") for u, n in c.items()) or "никто"
            nosvc = " (без %)" if svc and it.no_service else ""
            lines.append(f"• {escape(it.name)} — {money(it.unit_price, cfg)}{qty}{nosvc} · {picked}")
    shared = [it for it in items if it.shared]
    if shared:
        lines.append("\n<b>Общее</b> (делится на всех)")
        lines.append(", ".join(f"{escape(it.name)} {money(it.cost, cfg)}" + (" (без %)" if svc and it.no_service else "")
                               for it in shared))

    status = bill["status"]
    if status == "open":
        early = {d["user_id"]: d for d in debts or []}  # bills with "people": amounts already sent
        if split.amounts:
            head = (f"(общее делится на {bill['people']} чел., суммы окончательные)" if bill.get("people")
                    else "(предварительно, общее пересчитается)")
            lines.append(f"\n<b>Кто сколько</b> {head}")
            for u, a in split.amounts.items():
                d = early.get(u)
                mark = (STATUS.get(d["status"], "⏳") + " ") if d else "• "
                amount = d["amount"] if d else a
                lines.append(f"{mark}{name(u)} — {money(amount, cfg)}" + (" (платил)" if u == payer["id"] else ""))
        lines.append("\nНажми кнопку ниже и отметь, что ты ел." + (" Сумму и карту пришлю сразу." if bill.get("people") else ""))
    elif debts is not None:
        lines.append("\n<b>Кто сколько</b>")
        for u, a in split.amounts.items():
            if u == payer["id"]:
                lines.append(f"• {name(u)} — {money(a, cfg)} (платил)")
        for d in debts:
            mark = STATUS.get(d["status"], "⏳")
            if d["status"] == "pending" and d["remind_at"]:
                mark = "⏰"
            lines.append(f"{mark} {who(d['user_id'], d['first_name'], d['username'])} — {money(d['amount'], cfg)}")
        if status == "done":
            lines.append("\n🎉 Все рассчитались.")
        else:
            lines.append("\n⏳ ждём · 🕓 ждёт подтверждения · ⏰ отложил · ✅ скинул")
    if split.unclaimed and status != "done":
        un = ", ".join(f"{escape(it.name)}: {n} чел." if it.id == 0 else f"{escape(it.name)} ×{n}" for it, n, _ in split.unclaimed)
        lines.append(f"\nНе выбрано: {un} — {money(split.unclaimed_total, cfg)}")
    return "\n".join(lines)


def mark_url(bill_id: int, bot_username: str, cfg: Config) -> str:
    """The "mark what I ate" link. With the Mini App on, it opens the dish picker right away (Telegram passes `b<id>`
    to the page as start_param); without it, a deep link to the private chat, where the dishes are picked with buttons."""
    if not cfg.webapp_url:
        return f"https://t.me/{bot_username}?start=b{bill_id}"
    if cfg.webapp_short_name:  # an app made with BotFather /newapp
        return f"https://t.me/{bot_username}/{cfg.webapp_short_name}?startapp=b{bill_id}"
    return f"https://t.me/{bot_username}?startapp=b{bill_id}"  # the bot's Main Mini App


def share_kb(bill_id: int, bot_username: str, cfg: Config) -> InlineKeyboardMarkup:
    """For a bill shared outside a group (inline mode, a forwarded message): only the link that opens the picker."""
    b = InlineKeyboardBuilder()
    b.button(text="🍽 Отметить, что я ел", url=mark_url(bill_id, bot_username, cfg))
    return b.as_markup()


def bill_kb(bill, bot_username: str, cfg: Config) -> InlineKeyboardMarkup | None:
    b = InlineKeyboardBuilder()
    if bill["status"] == "open":
        b.button(text="🍽 Отметить, что я ел", url=mark_url(bill["id"], bot_username, cfg))
        b.button(text="✅ Закрыть счёт (для платившего)", callback_data=BillA(bill=bill["id"], a="close"))
        b.adjust(1)
        return b.as_markup()
    return None


def pick_kb(bill_id: int, items: list[Item], mine: dict[int, int]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    rows = []
    for it in items:
        if it.shared:
            continue
        n = mine.get(it.id, 0)
        mark = "✅ " if n else ""
        label = f"{mark}{it.name}" + (f" {n}/{it.qty}" if it.qty > 1 else "")
        b.button(text=label[:40], callback_data=Pick(bill=bill_id, item=it.id, op="+"))
        b.button(text="−", callback_data=Pick(bill=bill_id, item=it.id, op="-"))
        b.button(text="+", callback_data=Pick(bill=bill_id, item=it.id, op="+"))
        rows.append(3)
    b.button(text="🍵 Я ел только общее", callback_data=BillA(bill=bill_id, a="shared"))
    b.button(text="✅ Готово", callback_data=BillA(bill=bill_id, a="done"))
    rows += [1, 1]
    b.adjust(*rows)
    return b.as_markup()


MAX_APP_URL = 4000  # a bigger bill does not fit in the Mini App link: then dishes are picked with the buttons


def picker_data(bill, items: list[Item], mine: dict[int, int], joined: bool, cfg: Config) -> dict:
    """What the dish picker page shows: in the link (picker_url) or from the API (webapp, GET /api/bill)."""
    return {"b": bill["id"], "t": bill["title"], "c": cfg.currency, "s": float(bill["service_percent"]),
            "i": [[it.id, it.name, it.unit_price, it.qty, int(it.shared), int(it.no_service)] for it in items],
            "m": {str(k): v for k, v in mine.items() if v}, "j": int(joined)}


def picker_url(webapp_url: str, bill, items: list[Item], mine: dict[int, int], joined: bool, cfg: Config) -> str | None:
    """The Mini App link with the whole bill inside, so the page needs no server: it reads the dishes from the link
    and answers the bot with Telegram's sendData. None if the bill is too big for a link."""
    raw = json.dumps(picker_data(bill, items, mine, joined, cfg), ensure_ascii=False, separators=(",", ":")).encode()
    url = f"{webapp_url}/?d=" + base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return url if len(url) <= MAX_APP_URL else None


def app_kb(url: str) -> ReplyKeyboardMarkup:
    """Only a keyboard button lets the Mini App answer through Telegram (sendData); inline buttons cannot."""
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="🍽 Выбрать блюда", web_app=WebAppInfo(url=url))]],
                               resize_keyboard=True, one_time_keyboard=True)


def debt_kb(debt_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📎 Отправить чек", callback_data=DebtA(debt=debt_id, a="receipt"))
    b.button(text="✅ Я оплатил", callback_data=DebtA(debt=debt_id, a="paid"))
    b.button(text="⏰ Отложить", callback_data=DebtA(debt=debt_id, a="later"))
    b.adjust(2, 1)
    return b.as_markup()


def later_kb(debt_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="через 1 час", callback_data=DebtA(debt=debt_id, a="l1"))
    b.button(text="через 3 часа", callback_data=DebtA(debt=debt_id, a="l3"))
    b.button(text="завтра в 10:00", callback_data=DebtA(debt=debt_id, a="lt"))
    b.button(text="↩️ Назад (я уже оплатил / передумал)", callback_data=DebtA(debt=debt_id, a="back"))
    b.adjust(3, 1)
    return b.as_markup()


def people_kb(bill_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for n in range(2, 13):
        b.button(text=str(n), callback_data=People(bill=bill_id, n=n))
    b.button(text="Пропустить", callback_data=People(bill=bill_id, n=0))
    b.adjust(6, 5, 1)
    return b.as_markup()


def payer_paid_kb(debt_id: int, bill_id: int | None = None, user_id: int | None = None) -> InlineKeyboardMarkup:
    """For the payer when the debtor has not reported yet: one tap marks the debt as paid (or removes a mistaken join)."""
    b = InlineKeyboardBuilder()
    b.button(text="✅ Оплатил", callback_data=DebtA(debt=debt_id, a="ok"))
    if bill_id and user_id:
        b.button(text="❌ Не ел, убрать", callback_data=Kick(bill=bill_id, user=user_id))
    return b.as_markup()


def payer_check_kb(debt_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Деньги пришли", callback_data=DebtA(debt=debt_id, a="ok"))
    b.button(text="❌ Не пришли", callback_data=DebtA(debt=debt_id, a="no"))
    return b.as_markup()


def later_until(choice: str, tz) -> dt.datetime:
    now = dt.datetime.now(tz)
    if choice == "l1":
        return now + dt.timedelta(hours=1)
    if choice == "l3":
        return now + dt.timedelta(hours=3)
    return (now + dt.timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)


# --- donations -------------------------------------------------------------------

KIND = {"server": "🖥 на сервер", "coffee": "☕ на кофе"}


def donate_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🖥 На сервер", callback_data=Don(a="kind", kind="server"))
    b.button(text="☕ Купить кофе", callback_data=Don(a="kind", kind="coffee"))
    b.button(text="🏆 Лидерборд", callback_data=Menu(a="top"))
    b.adjust(2, 1)
    return b.as_markup()


def donate_send_kb(kind: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Я отправил", callback_data=Don(a="sent", kind=kind))
    b.button(text="📎 Отправить с чеком", callback_data=Don(a="receipt", kind=kind))
    b.button(text="Отмена", callback_data=Don(a="cancel"))
    b.adjust(1)
    return b.as_markup()


def owner_don_kb(don_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Подтвердить", callback_data=Don(a="ok", id=don_id))
    b.button(text="❌ Отменить", callback_data=Don(a="no", id=don_id))
    return b.as_markup()


def top_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="За всё время", callback_data=Top(period="all"))
    b.button(text="Неделя", callback_data=Top(period="week"))
    b.button(text="Этот месяц", callback_data=Top(period="month"))
    b.button(text="Прошлый месяц", callback_data=Top(period="prev"))
    b.adjust(2)
    return b.as_markup()


def donate_nudge_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="💛 Поддержать бота", callback_data=Menu(a="donate"))
    return b.as_markup()
