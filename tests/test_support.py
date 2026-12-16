import asyncio
from decimal import Decimal
from types import SimpleNamespace

from bot.config import Config
from bot.core import support_text

CFG = Config("t", "db", 1, "", "", "", "сум", 100, Decimal(10), Decimal(12), 12800, None)


class Repo:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    async def leaderboard(self, start, end, limit=10):
        self.calls.append((start, end, limit))
        return self.rows[:limit]


def run(rows):
    repo = Repo(rows)
    return asyncio.run(support_text(SimpleNamespace(repo=repo, cfg=CFG))), repo


def test_top5_all_time_with_medals_and_escaping():
    rows = [{"first_name": f"U{i}", "username": None, "total": 1000 * (10 - i)} for i in range(7)]
    rows[0]["first_name"] = "<Ali>"
    text, repo = run(rows)
    assert repo.calls == [(None, None, 5)]
    assert "Топ-5 донатов за всё время" in text
    assert "🥇 &lt;Ali&gt; — 10 000 сум" in text and "5. U4 — 6 000 сум" in text
    assert "U5" not in text


def test_empty_board_invites_first_donor():
    text, _ = run([])
    assert "поддержать сервер" in text and "стань первым" in text
