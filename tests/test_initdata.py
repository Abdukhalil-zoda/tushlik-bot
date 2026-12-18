import json
from urllib.parse import urlencode

import pytest

from bot.initdata import InitDataError, sign, validate

TOKEN = "123456:TEST-token-not-real"
NOW = 1_800_000_000


def make(token=TOKEN, auth_date=NOW, **extra):
    fields = {"auth_date": str(auth_date), "query_id": "AAE-test",
              "user": json.dumps({"id": 42, "first_name": "Али", "username": "ali", "allows_write_to_pm": True},
                                 ensure_ascii=False, separators=(",", ":")),
              "signature": "c2lnbmF0dXJl"} | extra
    return urlencode(fields | {"hash": sign(fields, token)})


def test_good_init_data_gives_the_user():
    launch = validate(make(start_param="b7"), TOKEN, now=NOW + 10)
    assert (launch.user_id, launch.first_name, launch.username) == (42, "Али", "ali")
    assert launch.allows_write_to_pm and launch.start_param == "b7"


def test_tampered_user_is_rejected():
    good = make()
    forged = good.replace("%22id%22%3A42", "%22id%22%3A43")
    assert forged != good
    with pytest.raises(InitDataError):
        validate(forged, TOKEN, now=NOW)


def test_tampered_start_param_is_rejected():
    with pytest.raises(InitDataError):
        validate(make(start_param="b7").replace("b7", "b8"), TOKEN, now=NOW)


def test_wrong_bot_token_is_rejected():
    with pytest.raises(InitDataError):
        validate(make(token="999:other"), TOKEN, now=NOW)


@pytest.mark.parametrize("age", [24 * 3600 + 1, -3600])
def test_expired_or_future_auth_date_is_rejected(age):
    with pytest.raises(InitDataError):
        validate(make(), TOKEN, now=NOW + age)


@pytest.mark.parametrize("raw", ["", "hash=abc", "a=1&a=2", "x" * 5000, "user=%7B%7D&auth_date=1&hash=00"])
def test_garbage_is_rejected(raw):
    with pytest.raises(InitDataError):
        validate(raw, TOKEN, now=NOW)


def test_missing_hash_is_rejected():
    raw = make()
    with pytest.raises(InitDataError):
        validate(raw.rsplit("&hash=", 1)[0], TOKEN, now=NOW)
