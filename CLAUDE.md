# Notes for AI coding agents (Claude Code, Cursor, …)

Telegram bot that splits a group lunch bill. Python 3.12, aiogram 3, asyncpg, PostgreSQL 16, long polling.

Layout:
- `bot/split.py` — the money math, pure functions. Every share is rounded UP to ROUND_TO. Change only with tests.
- `bot/bill_schema.py` — parses the bill JSON (format in `examples/bill.json`, explained in `ui.HELP`).
- `bot/db.py` — `Repo`, the only place with SQL. Migrations in `migrations/*.sql` run on start; add new files, never edit old ones.
- `bot/ui.py` — all texts, keyboards and callback data (≤ 64 bytes). User-facing language: Russian.
- `bot/core.py` — shared actions: recompute a bill, refresh the group message, close a bill, notify.
- `bot/webapp.py` + `bot/static/picker.html` — optional Mini App, ONLY for picking dishes (on when `WEBAPP_URL` is set).
  The group button (`ui.mark_url`) opens it by link with start_param `b<id>`; the page uses `GET /api/bill` and
  `POST /api/picks`, authorised by Telegram initData (`bot/initdata.py`; the user id comes only from validated initData),
  and the result goes to the user's DM; with an exact amount the page also shows the card (copy button), and its main button opens the bot chat. Fallback from the DM: the bill rides in
  the link (`ui.picker_url`), picks come back via `sendData` as `web_app_data` (`bills.from_app`). No money math in JS.
  Never log initData, query strings or request bodies.
  Picking rules shared with the chat buttons live in `core` (`picking_problem`, `read_picks`, `finish_picks`).
- `bot/handlers/` — start (menu, card), bills (JSON → group → picking → close → my bills),
  debts (receipt, paid, postpone, confirm, ping), donations (server/coffee, owner confirms, leaderboard), group.
- `bot/scheduler.py` — every minute: postponed reminders; after a month ends, records what the owner covered.

Flows: bill status draft → open → closed → done (or cancelled); debt pending → reported → confirmed
(rejected goes back to pending); donation pending → confirmed | rejected.

Privacy: card numbers are shown only in private chats, never in groups or logs.

Check before committing: `ruff check bot tests && pytest -q`.
