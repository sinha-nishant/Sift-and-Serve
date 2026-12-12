"""Recipe chat's limits, read from `chat_calls` (spec-reader-chat §10).

15 AI calls a rolling day per account (signed in) or per IP (anonymous), never both, and 10 per
chat. The Admin is exempt. Counted in Postgres, not with `rate_limit.Limit`: every deploy
restarts the process, and the per-chat count must survive it.

A call counts from when it starts (`counted` is true while `running`); one that turns out free
has `counted` set false when it ends (§10.3).

The gate, in the Demo's order (`demo._counted`), so no lock is held across a network call:

1. `check`: the kill switch and both counts. Counts nothing.
2. `verify_turnstile`, on a chat's first message: the blocking siteverify call, in a thread.
3. `start_call`: under a per-caller advisory lock, the switch, one call in flight per chat and
   both counts again; a signed-in first message's `recipe_chats` row; the `chat_calls` row.
   Its transaction commits before the AI call starts.

Then `end_call` records the outcome and whether it counted, and answers the corrected counts.
Every refusal is a `ChatRefused`, which the route turns into §5.5's JSON. The pool is sync
psycopg; an async route calls these through a thread (`run_in_threadpool`).

An anonymous caller is keyed by `client_hmac`: HMAC-SHA256 of `rate_limit.client_key` (the IPv4
address, or the IPv6 /64) with the chat signing key, so no IP address is stored.
"""

import hashlib
import hmac
import math
import secrets
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from recipes_api import chat_settings
from recipes_api.chat_calls import STUCK_SECONDS
from recipes_api.chat_edits import LEVELS, new_copy, new_level_states
from recipes_api.demo import CAPTCHA_FAILED, Verifier
from recipes_api.rate_limit import client_key

Conn = psycopg.Connection[Any]

DAY_LIMIT = 15
CHAT_LIMIT = 10
DAY_SECONDS = 24 * 60 * 60

KINDS = ("message", "tap", "rewrite")
ENDINGS = ("done", "failed", "aborted")

NOT_AVAILABLE = "Recipe chat isn't available right now."
IN_FLIGHT = "Wait for the reply to finish"
CHAT_LIMIT_REACHED = f"This chat has used its {CHAT_LIMIT} messages."
DAY_LIMIT_REACHED = f"You've used all {DAY_LIMIT} chat messages for today."

Counts = dict[str, int | None]
NO_COUNTS: Counts = {
    "chat_used": None,
    "chat_limit": None,
    "day_used": None,
    "day_limit": None,
    "next_free_in_hours": None,
}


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
    seconds = _free_in_seconds(conn, account_id=account_id, client=client)
    return None if seconds is None else hours_until(seconds)


def _free_in_seconds(conn: Conn, *, account_id: str | None = None, client: str | None = None) -> float | None:
    """Seconds until a call is free again under the day limit; None while under it."""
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
    return max(0.0, float(row[0]))


def free_in_words(hours: int) -> str:
    """"about an hour" or "about N hours", as the Demo words its wait (`demo._check_cap`)."""
    return "about an hour" if hours == 1 else f"about {hours} hours"


def chat_used(conn: Conn, chat_key: str) -> int:
    """A chat's counted calls, all time: a chat limit never clears with time. Always from
    `chat_calls`, never from an anonymous chat's blob (§5.4)."""
    row = conn.execute("select count(*) from chat_calls where chat_key = %s and counted", (chat_key,)).fetchone()
    assert row is not None
    used: int = row[0]
    return used


# ---------- the gate (§10.2) ----------


@dataclass(frozen=True)
class Caller:
    """Who a chat call is counted as: a signed-in account (the Admin exempt), or an anonymous
    caller's IP HMAC (`client_hmac`) with the IP itself for Turnstile. Never both."""

    account_id: str | None = None
    is_admin: bool = False
    client_key: str | None = None
    ip: str | None = None

    @classmethod
    def signed_in(cls, account_id: str, *, is_admin: bool = False) -> "Caller":
        return cls(account_id=account_id, is_admin=is_admin)

    @classmethod
    def anonymous(cls, client_key: str, ip: str | None) -> "Caller":
        return cls(client_key=client_key, ip=ip)

    @property
    def key(self) -> str:
        """The account id or the client key: what the lock and the day count are keyed by."""
        value = self.account_id if self.account_id is not None else self.client_key
        assert value is not None
        return value


class ChatRefused(Exception):
    """A chat call that can't start (§5.5): `status`, the `detail`, and for a limit `extra`'s
    `limit_kind`, `used` and `limit`. `retry_after` (seconds) for the day limit only: a chat
    limit never clears with time."""

    def __init__(
        self, status: int, detail: str, extra: dict[str, Any] | None = None, retry_after: int | None = None
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.extra = extra or {}
        self.retry_after = retry_after


def _day_args(caller: Caller) -> dict[str, str | None]:
    if caller.account_id is not None:
        return {"account_id": caller.account_id}
    return {"client": caller.client_key}


def counts(conn: Conn, caller: Caller, chat_key: str | None) -> Counts:
    """The counter's numbers (§3.3, §5.3 metadata). All null for the Admin."""
    if caller.is_admin:
        return dict(NO_COUNTS)
    day = _day_args(caller)
    return {
        "chat_used": 0 if chat_key is None else chat_used(conn, chat_key),
        "chat_limit": CHAT_LIMIT,
        "day_used": day_used(conn, **day),
        "day_limit": DAY_LIMIT,
        "next_free_in_hours": next_free_in_hours(conn, **day),
    }


def check(conn: Conn, caller: Caller, chat_key: str | None) -> None:
    """The kill switch, then the day limit, then the chat limit (none for the Admin). Raises
    ChatRefused; counts nothing."""
    if not chat_settings.enabled(conn):
        raise ChatRefused(503, NOT_AVAILABLE)
    if caller.is_admin:
        return
    day = _day_args(caller)
    used = day_used(conn, **day)
    if used >= DAY_LIMIT:
        seconds = _free_in_seconds(conn, **day) or 0.0
        hours = hours_until(seconds)
        raise ChatRefused(
            429,
            f"{DAY_LIMIT_REACHED} The next one is free in {free_in_words(hours)}.",
            {"limit_kind": "day", "used": used, "limit": DAY_LIMIT, "next_free_in_hours": hours},
            max(1, math.ceil(seconds)),
        )
    if chat_key is not None and (in_chat := chat_used(conn, chat_key)) >= CHAT_LIMIT:
        raise ChatRefused(429, CHAT_LIMIT_REACHED, {"limit_kind": "chat", "used": in_chat, "limit": CHAT_LIMIT})


async def verify_turnstile(verifier: Verifier, token: str, ip: str | None) -> None:
    """A chat's first message's Turnstile token (§10.1). `verify` is a blocking call with a 10 s
    timeout, so it runs in a thread, never on the event loop. Raises ChatRefused (400)."""
    if not await run_in_threadpool(verifier.verify, token, ip):
        raise ChatRefused(400, CAPTCHA_FAILED)


@dataclass(frozen=True)
class Started:
    """A started call: its chat's key (`recipe_chats.id` as text, or the anonymous key), the
    `chat_calls` id, and the counts with this call counted. `chat_id` for a signed-in chat;
    `minted` when an anonymous chat's key was made for this call."""

    chat_key: str
    call_id: int
    counts: Counts
    chat_id: int | None = None
    minted: bool = False


def _in_flight(conn: Conn, chat_key: str) -> bool:
    """A call on this chat still running and not stuck (`chat_calls.active_count`'s rule)."""
    row = conn.execute(
        "select exists (select 1 from chat_calls where chat_key = %s and outcome = 'running'"
        " and started_at >= clock_timestamp() - make_interval(secs => %s))",
        (chat_key, STUCK_SECONDS),
    ).fetchone()
    return bool(row and row[0])


def _open_chat(conn: Conn, account_id: str, recipe_id: int, version_id: int, level: str) -> int:
    """The account's open chat on the Recipe, else a new one at the Version (§10.2): an open
    chat whose first call failed has no turn, and is reused (one open chat per Recipe)."""
    row = conn.execute(
        "select id from recipe_chats where account_id = %s and recipe_id = %s and cleared_at is null",
        (account_id, recipe_id),
    ).fetchone()
    if row is not None:
        found: int = row[0]
        return found
    if level not in LEVELS:
        raise ValueError(f"no such Level: {level}")
    version = conn.execute(
        "select content from recipe_versions where id = %s and recipe_id = %s", (version_id, recipe_id)
    ).fetchone()
    if version is None:
        raise ValueError(f"Recipe {recipe_id} has no Version {version_id}")
    inserted = conn.execute(
        "insert into recipe_chats (account_id, recipe_id, version_id, started_level, copy, level_states)"
        " values (%s, %s, %s, %s, %s, %s) returning id",
        (account_id, recipe_id, version_id, level, Jsonb(new_copy(version[0])), Jsonb(new_level_states(level))),
    ).fetchone()
    assert inserted is not None
    chat_id: int = inserted[0]
    return chat_id


def start_call(
    conn: Conn,
    caller: Caller,
    *,
    kind: str,
    chat_key: str | None,
    recipe_id: int | None = None,
    version_id: int | None = None,
    level: str | None = None,
) -> Started:
    """Record one counted call, or raise ChatRefused recording nothing. `chat_key` is the chat's
    key, or None on a chat's first message: then a signed-in caller's open chat on `recipe_id`
    is reused or a new one started at `version_id` and `level`, and an anonymous chat's key is
    minted. Run it in its own transaction (`database.connection()`), committed before the AI
    call starts: the lock is held until then. Calls by one account or IP are started one at a
    time, so two tabs can't both take the last call."""
    if kind not in KINDS:
        raise ValueError(f"no such chat call: {kind}")
    new_chat = (recipe_id, version_id, level)
    if chat_key is None and caller.account_id is not None and None in new_chat:
        raise ValueError("a signed-in chat's first message needs its Recipe, Version and Level")
    conn.execute("select pg_advisory_xact_lock(hashtext('chat_calls:' || %s))", (caller.key,))
    chat_id: int | None = None
    minted = False
    if chat_key is None and caller.account_id is not None:
        assert recipe_id is not None and version_id is not None and level is not None
        chat_id = _open_chat(conn, caller.account_id, recipe_id, version_id, level)
        chat_key = str(chat_id)
    elif chat_key is None:
        chat_key, minted = secrets.token_urlsafe(16), True
    elif caller.account_id is not None and chat_key.isdigit():
        chat_id = int(chat_key)
    check(conn, caller, chat_key)
    if _in_flight(conn, chat_key):
        raise ChatRefused(409, IN_FLIGHT)
    row = conn.execute(
        "insert into chat_calls (chat_key, account_id, client_key, kind) values (%s, %s, %s, %s) returning id",
        (chat_key, caller.account_id, caller.client_key, kind),
    ).fetchone()
    assert row is not None
    return Started(chat_key, row[0], counts(conn, caller, chat_key), chat_id, minted)


def start_retry(conn: Conn, parent: int) -> int:
    """A retry of a running call (§7.5's edits retry, §6.8's rewrite retry): its own row, never
    counted, with `parent` set. Part of the same Reader action, so no limit or in-flight check."""
    row = conn.execute(
        "insert into chat_calls (chat_key, account_id, client_key, kind, parent, counted)"
        " select chat_key, account_id, client_key, kind, id, false from chat_calls where id = %s"
        " returning id",
        (parent,),
    ).fetchone()
    if row is None:
        raise ValueError(f"no chat call {parent}")
    call_id: int = row[0]
    return call_id


# ---------- the ending (§10.3) ----------


def end_call(
    conn: Conn,
    caller: Caller,
    call_id: int,
    outcome: str,
    *,
    counted: bool,
    cost: float | None = None,
    output_tokens: int | None = None,
) -> Counts:
    """End a call: `done`, `failed` or `aborted`. `counted` false makes it free (server and AI
    errors, a `max_tokens` stop, OpenRouter's 402 and 429, edits that failed hard); a free row
    (a retry) never becomes counted. `cost` is null for an aborted call, with its tokens so far.
    Answers the corrected counts, for the stream's `message-metadata` part."""
    if outcome not in ENDINGS:
        raise ValueError(f"a call ends {', '.join(ENDINGS)}, not {outcome}")
    row = conn.execute(
        "update chat_calls set outcome = %s, counted = counted and %s, cost = %s, output_tokens = %s,"
        " ended_at = now() where id = %s returning chat_key",
        (outcome, counted, cost, output_tokens, call_id),
    ).fetchone()
    if row is None:
        raise ValueError(f"no chat call {call_id}")
    return counts(conn, caller, row[0])
