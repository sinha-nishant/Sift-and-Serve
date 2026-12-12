"""Recipe chat's limits, read from `chat_calls` (spec-reader-chat §10).

15 AI calls a rolling day per account (signed in) or per IP (anonymous), never both, and 10 per
chat. The Admin is exempt. Counted in Postgres, not with `rate_limit.Limit`: every deploy
restarts the process, and the per-chat count must survive it.

A call counts from when it starts (`counted` is true while `running`); one that turns out free
has `counted` set false when it ends. These are the read-only counts; the gate that refuses and
records a call is built on them.

An anonymous caller is keyed by `client_hmac`: HMAC-SHA256 of `rate_limit.client_key` (the IPv4
address, or the IPv6 /64) with the chat signing key, so no IP address is stored.
"""

import hashlib
import hmac
import math
from typing import Any

import psycopg

from recipes_api.rate_limit import client_key

Conn = psycopg.Connection[Any]

DAY_LIMIT = 15
CHAT_LIMIT = 10
DAY_SECONDS = 24 * 60 * 60


def client_hmac(signing_key: str, host: str | None) -> str:
    """Who an anonymous caller is counted as: an HMAC of their IP (by /64 for IPv6), hex."""
    return hmac.new(signing_key.encode(), client_key(host).encode(), hashlib.sha256).hexdigest()


def _who(account_id: str | None, client: str | None) -> tuple[str, str]:
    """The column and value a count is keyed by: the account, or else the IP's HMAC."""
    if account_id is not None and client is None:
        return "account_id", account_id
    if client is not None and account_id is None:
        return "client_key", client
    raise ValueError("count by an account or by a client key, one of them")


def day_used(conn: Conn, *, account_id: str | None = None, client: str | None = None) -> int:
    """Counted calls started in the last 24 hours, by the account or the client key."""
    column, value = _who(account_id, client)
    row = conn.execute(
        f"select count(*) from chat_calls where {column} = %s and counted"  # noqa: S608
        " and started_at > now() - make_interval(secs => %s)",
        (value, DAY_SECONDS),
    ).fetchone()
    assert row is not None
    used: int = row[0]
    return used


def hours_until(seconds: float) -> int:
    """Whole hours, rounded to the nearest, at least 1 (the Demo's wording rule)."""
    return max(1, math.floor(seconds / 3600 + 0.5))


def next_free_in_hours(conn: Conn, *, account_id: str | None = None, client: str | None = None) -> int | None:
    """Hours until a call is free again under the day limit: until the oldest counted call
    that keeps the count at the limit is 24 hours old. None while under the limit."""
    column, value = _who(account_id, client)
    used = day_used(conn, account_id=account_id, client=client)
    if used < DAY_LIMIT:
        return None
    row = conn.execute(
        "select extract(epoch from started_at + make_interval(secs => %s) - now())"
        f" from chat_calls where {column} = %s and counted"  # noqa: S608
        " and started_at > now() - make_interval(secs => %s)"
        " order by started_at offset %s limit 1",
        (DAY_SECONDS, value, DAY_SECONDS, used - DAY_LIMIT),
    ).fetchone()
    assert row is not None
    return hours_until(float(row[0]))
