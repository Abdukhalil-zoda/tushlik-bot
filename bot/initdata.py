"""Checks Telegram Mini App initData, the signed launch data the page sends in `Authorization: tma <initData>`.

Exactly as https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app says:
data-check-string = every received field except `hash`, sorted by key, as `key=value` joined by "\n";
secret = HMAC-SHA256(key="WebAppData", msg=bot_token); valid if HMAC-SHA256(key=secret, msg=data-check-string) == hash.
The user id must only ever come from data that passed this check.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

MAX_AGE = 24 * 3600  # an older launch must be reopened from the button
MAX_LEN = 4096       # real initData is well under 1 KB


class InitDataError(ValueError):
    """initData is missing, malformed, forged or too old. The message is for logs and tests, not for users."""


@dataclass(frozen=True)
class Launch:
    user_id: int
    first_name: str
    username: str | None
    allows_write_to_pm: bool
    start_param: str
    auth_date: int


def secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def sign(fields: dict[str, str], bot_token: str) -> str:
    """The hash Telegram would put next to these fields (used by validate and by tests)."""
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    return hmac.new(secret_key(bot_token), check.encode(), hashlib.sha256).hexdigest()


def validate(init_data: str, bot_token: str, max_age: int = MAX_AGE, now: float | None = None) -> Launch:
    if not init_data or len(init_data) > MAX_LEN:
        raise InitDataError("empty or too long")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True, errors="strict")
    except (ValueError, UnicodeDecodeError) as e:
        raise InitDataError("not a query string") from e
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InitDataError("duplicate field")
    got = fields.pop("hash", "")
    if not hmac.compare_digest(sign(fields, bot_token).encode(), got.encode()):
        raise InitDataError("bad hash")
    try:
        auth_date = int(fields["auth_date"])
        user = json.loads(fields["user"])
        uid = user["id"]
    except (KeyError, ValueError, TypeError) as e:
        raise InitDataError("no auth_date or user") from e
    if type(uid) is not int or uid <= 0:
        raise InitDataError("bad user id")
    now = time.time() if now is None else now
    if now - auth_date > max_age or auth_date - now > 60:
        raise InitDataError("expired")
    return Launch(user_id=uid, first_name=str(user.get("first_name") or "")[:64],
                  username=(str(user["username"])[:64] if user.get("username") else None),
                  allows_write_to_pm=user.get("allows_write_to_pm") is True,
                  start_param=fields.get("start_param", ""), auth_date=auth_date)
