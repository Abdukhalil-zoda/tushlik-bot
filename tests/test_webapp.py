import base64
import json
from decimal import Decimal

import pytest

from bot import ui
from bot.config import Config
from bot.core import read_picks
from bot.split import Item

ITEMS = [Item(1, "Плов", 45000, 2), Item(2, "Лагман", 40000, 1, no_service=True), Item(3, "Чай", 12000, 1, shared=True)]
CFG = Config("t", "db", 1, "", "", "", "сум", 100, Decimal(10), Decimal(12), 12800, None)
BILL = {"id": 7, "title": "Обед & <чай>", "service_percent": Decimal("10.00")}


def unpack(url):
    d = url.split("?d=", 1)[1]
    return json.loads(base64.urlsafe_b64decode(d + "=" * (-len(d) % 4)))


def test_picker_url_carries_the_whole_bill():
    url = ui.picker_url("https://app.example", BILL, ITEMS, {1: 2, 2: 0}, True, CFG)
    assert url.startswith("https://app.example/?d=")
    assert unpack(url) == {"b": 7, "t": "Обед & <чай>", "c": "сум", "s": 10.0,
                           "i": [[1, "Плов", 45000, 2, 0, 0], [2, "Лагман", 40000, 1, 0, 1], [3, "Чай", 12000, 1, 1, 0]],
                           "m": {"1": 2}, "j": 1}


def test_picker_url_gives_up_on_a_huge_bill():
    many = [Item(i, f"Очень длинное название блюда номер {i}", 1000) for i in range(1, 200)]
    assert ui.picker_url("https://app.example", BILL, many, {}, False, CFG) is None


def test_app_button_is_a_keyboard_button_so_send_data_works():
    kb = ui.app_kb("https://app.example/?d=x")
    assert kb.keyboard[0][0].web_app.url == "https://app.example/?d=x"


def test_read_picks_clamps_to_qty_and_ignores_shared_and_unknown():
    picks, joined = read_picks({"b": 7, "p": {"1": 5, "2": 0, "3": 1, "99": 1}}, ITEMS)
    assert picks == {1: 2, 2: 0} and joined


def test_read_picks_only_shared_needs_explicit_join():
    assert read_picks({"p": {}, "j": True}, ITEMS) == ({1: 0, 2: 0}, True)
    assert read_picks({"p": {}, "j": "yes"}, ITEMS) == ({1: 0, 2: 0}, False)


@pytest.mark.parametrize("data", [{"p": []}, {"p": {"1": "2"}}, {"p": {"x": 1}}, {"p": {"1": True}}, [], None])
def test_read_picks_rejects_bad_shapes(data):
    with pytest.raises(ValueError):
        read_picks(data, ITEMS)
