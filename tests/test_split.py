import json
import math
from pathlib import Path

import pytest

from bot.bill_schema import BillError, parse
from bot.split import Item, bill_total, compute, round_up

PLOV = Item(1, "Плов", 45000, 3)
LAGMAN = Item(2, "Лагман", 38000, 1)
TEA = Item(3, "Чай", 12000, 1, shared=True)
BREAD = Item(4, "Хлеб", 4000, 2, shared=True)
MENU = [PLOV, LAGMAN, TEA, BREAD]
ALI, VALI, SAMI = 1, 2, 3


def test_everyone_pays_own_dishes_plus_equal_shared_and_service():
    s = compute(MENU, {1: {ALI: 1, VALI: 2}, 2: {SAMI: 1}}, set(), 10)
    shared = (12000 + 8000) / 3
    assert s.amounts[ALI] == math.ceil((45000 + shared) * 1.1)  # 56 833.33 -> 56 834: rounding is up
    assert s.amounts[VALI] == math.ceil((90000 + shared) * 1.1)
    assert s.amounts[SAMI] == math.ceil((38000 + shared) * 1.1)
    assert not s.unclaimed
    assert sum(s.exact.values()) == bill_total(MENU, 10)


def test_one_dish_for_three_is_split_proportionally():
    pizza = Item(9, "Пицца", 90000, 1)
    s = compute([pizza], {9: {ALI: 1, VALI: 1, SAMI: 1}}, set())
    assert s.amounts == {ALI: 30000, VALI: 30000, SAMI: 30000}


def test_unpicked_portions_stay_unclaimed():
    s = compute(MENU, {1: {ALI: 1}}, set())
    left = {it.name: n for it, n, _ in s.unclaimed}
    assert left == {"Плов": 2, "Лагман": 1}
    assert s.unclaimed_total == 90000 + 38000


def test_only_shared_participant_pays_part_of_tea():
    s = compute(MENU, {1: {ALI: 3}, 2: {VALI: 1}}, {SAMI})
    assert s.amounts[SAMI] == math.ceil((12000 + 8000) / 3)


def test_shared_without_people_is_unclaimed():
    s = compute([TEA], {}, set())
    assert s.unclaimed and s.unclaimed_total == 12000


def test_rounding_is_up():
    assert round_up(1, 100) == 100
    assert round_up(100, 100) == 100
    assert round_up(101, 1000) == 1000
    s = compute([Item(1, "Суп", 10001)], {1: {ALI: 1}}, set(), 0, 100)
    assert s.amounts[ALI] == 10100


def test_example_file_parses_and_total_matches():
    d = parse(Path(__file__).parent.parent.joinpath("examples/bill.json").read_text())
    items = [Item(i, x.name, x.unit_price, x.qty, x.shared) for i, x in enumerate(d.items)]
    assert bill_total(items, d.service_percent) == d.total


@pytest.mark.parametrize("raw, needle", [
    ("not json", "не JSON"),
    ("[]", "объект"),
    ("{}", "нет ни одного блюда"),
    ('{"items": [{"name": "Плов"}]}', "не число"),
    ('{"items": [{"name": "Плов", "price": -5}]}', "больше нуля"),
    ('{"items": [{"name": "Плов", "price": 5, "qty": 0}]}', "qty"),
    ('{"items": [{"name": "Плов", "price": 5}], "service_percent": 80}', "service_percent"),
])
def test_bad_bills_explain_the_problem(raw, needle):
    with pytest.raises(BillError) as e:
        parse(raw)
    assert any(needle in p for p in e.value.problems)


def test_prices_may_be_strings_or_floats():
    d = parse(json.dumps({"items": [{"name": "Сомса", "price": "7000"}, {"name": "Чай", "price": 3000.4}]}))
    assert [i.unit_price for i in d.items] == [7000, 3000]


def test_payer_own_portions_are_parsed():
    d = parse(json.dumps({"items": [{"name": "Плов", "price": 45000, "qty": 3, "me": 2}, {"name": "Лагман", "price": 1}],
                          "shared": [{"name": "Чай", "price": 9000, "me": 1}]}))
    assert [i.me for i in d.items] == [2, 0, 0]  # "me" on a shared thing is ignored


@pytest.mark.parametrize("me", [4, -1, 1.5, "1", True])
def test_payer_portions_must_fit_the_dish(me):
    with pytest.raises(BillError) as e:
        parse(json.dumps({"items": [{"name": "Плов", "price": 45000, "qty": 3, "me": me}]}))
    assert any("me" in p for p in e.value.problems)


def test_people_count_fixes_shared_share_before_everyone_joins():
    # 3 people ate, only Ali has picked so far: his shared part is already 1/3 and will not change.
    s = compute(MENU, {1: {ALI: 1}}, {ALI}, 0, 1, people_count=3)
    assert s.amounts[ALI] == 45000 + 20000 // 3 + 1  # 51 666.67 rounded up
    left = {it.id: (n, c) for it, n, c in s.unclaimed}
    assert left[0][0] == 2 and math.ceil(left[0][1]) == math.ceil(20000 * 2 / 3)
    later = compute(MENU, {1: {ALI: 1, VALI: 2}, 2: {SAMI: 1}}, {ALI, VALI, SAMI}, 0, 1, people_count=3)
    assert later.amounts[ALI] == s.amounts[ALI]
    assert 0 not in {it.id for it, _, _ in later.unclaimed}


def test_more_people_than_announced_split_among_all():
    s = compute([TEA], {}, {ALI, VALI, SAMI}, 0, 1, people_count=2)
    assert s.amounts == {ALI: 4000, VALI: 4000, SAMI: 4000}
    assert not s.unclaimed


def test_without_people_count_nothing_changes():
    assert compute(MENU, {1: {ALI: 1}}, {ALI}).amounts == compute(MENU, {1: {ALI: 1}}, {ALI}, people_count=None).amounts


def test_people_in_json_is_validated():
    base = '{"items": [{"name": "Плов", "price": 45000}], "people": %s}'
    assert parse(base % 4).people == 4
    assert parse('{"items": [{"name": "Плов", "price": 45000}]}').people is None
    for bad in ("0", "51", "2.5", "true", '"3"'):
        with pytest.raises(BillError):
            parse(base % bad)


def test_no_service_items_skip_the_service_percent():
    from bot.split import Item, bill_total, compute
    items = [Item(1, "Плов", 100_000), Item(2, "Такси", 30_000, shared=True, no_service=True),
             Item(3, "Чай", 10_000, shared=True)]
    s = compute(items, {1: {7: 1}}, {7, 8}, service_percent=10)
    # 7: 100000*1.1 + 30000/2 + 10000*1.1/2 = 130500; 8: 15000 + 5500 = 20500
    assert s.amounts == {7: 130_500, 8: 20_500}
    assert bill_total(items, 10) == 151_000


def test_no_service_unclaimed_and_parse():
    from bot.bill_schema import BillError, parse
    from bot.split import Item, compute
    s = compute([Item(1, "Вода", 5_000, qty=2, no_service=True)], {}, set(), service_percent=15)
    assert s.unclaimed_total == 10_000
    d = parse('{"items":[{"name":"Такси","price":30000,"no_service":true}],"service_percent":10}')
    assert d.items[0].no_service is True
    try:
        parse('{"items":[{"name":"x","price":1,"no_service":"yes"}]}')
    except BillError as e:
        assert "no_service" in str(e)
    else:
        raise AssertionError("no_service must be a boolean")


def test_example_and_prompt_are_valid():
    import json

    from bot import ui
    from bot.bill_schema import parse
    d = parse(ui.EXAMPLE)
    assert any(it.no_service for it in d.items)
    start = ui.AI_PROMPT.index("{")
    json.loads(ui.AI_PROMPT[start:ui.AI_PROMPT.index("\n}", start) + 2])
