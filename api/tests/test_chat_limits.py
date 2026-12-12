"""Recipe chat's limits (spec-reader-chat §10, §5.5, §14.1 Limits under concurrency).

First what needs no database: the IP's HMAC and the wait's wording. Then the gate every chat
call passes and its ending, against recipes-dev (the `conn` fixture, rolled back), each test
with fresh account ids and client keys so it never sees another's rows. The two-tabs test
commits on two connections of its own and deletes its rows after. `chat/config`'s counts are
in test_chat_config.py.
"""

import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import anyio
import psycopg
import pytest
from test_pending import published

from recipes_api import chat_limits, chat_settings
from recipes_api.chat_calls import STUCK_SECONDS
from recipes_api.chat_edits import new_copy
from recipes_api.chat_limits import Caller, ChatRefused, client_hmac, day_used, hours_until
from recipes_api.db import DatabaseUrl
from recipes_api.demo import CAPTCHA_FAILED

Conn = psycopg.Connection[Any]


def test_the_ips_hmac_is_keyed_and_hides_the_address() -> None:
    one = client_hmac("key-one", "203.0.113.9")

    assert len(one) == 64 and "203" not in one
    assert one == client_hmac("key-one", "203.0.113.9")
    assert one != client_hmac("key-two", "203.0.113.9")
    assert one != client_hmac("key-one", "203.0.113.10")


def test_ipv6_callers_share_their_64() -> None:
    assert client_hmac("k", "2001:db8:1:2::1") == client_hmac("k", "2001:db8:1:2:ffff::9")
    assert client_hmac("k", "2001:db8:1:2::1") != client_hmac("k", "2001:db8:1:3::1")


@pytest.mark.parametrize(
    ("seconds", "hours"), [(1, 1), (1800, 1), (5399, 1), (5400, 2), (3.8 * 3600, 4), (23.9 * 3600, 24)]
)
def test_the_wait_is_whole_hours_at_least_one(seconds: float, hours: int) -> None:
    assert hours_until(seconds) == hours


def test_a_count_is_by_account_or_by_ip_never_both() -> None:
    with pytest.raises(ValueError):
        day_used(None, account_id="a", client="b")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        day_used(None)  # type: ignore[arg-type]


# ---------- the gate and the ending (§10.2, §10.3, §5.5) ----------


def signed_in(is_admin: bool = False) -> Caller:
    return Caller.signed_in(str(uuid.uuid4()), is_admin=is_admin)


def anonymous() -> Caller:
    return Caller.anonymous(f"test-client-{uuid.uuid4()}", "203.0.113.9")


def chat_key() -> str:
    return f"test-chat-{uuid.uuid4()}"


def seed(
    conn: Conn,
    caller: Caller,
    count: int,
    *,
    key: str | None = None,
    hours_ago: float = 1,
    counted: bool = True,
    outcome: str = "done",
) -> None:
    """`count` calls of the caller's, started `hours_ago`."""
    for _ in range(count):
        conn.execute(
            "insert into chat_calls (chat_key, account_id, client_key, kind, outcome, counted, started_at)"
            " values (%s, %s, %s, 'message', %s, %s, now() - make_interval(secs => %s))",
            (key or chat_key(), caller.account_id, caller.client_key, outcome, counted, hours_ago * 3600),
        )


def refusal(conn: Conn, caller: Caller, key: str | None) -> ChatRefused:
    with pytest.raises(ChatRefused) as refused:
        chat_limits.check(conn, caller, key)
    return refused.value


@pytest.fixture
def on(conn: Conn) -> Conn:
    chat_settings.set_enabled(conn, True)
    return conn


def start(conn: Conn, caller: Caller, key: str | None = None, **kwargs: Any) -> chat_limits.Started:
    """A message call on an existing chat (`key`), or an anonymous chat's first."""
    return chat_limits.start_call(conn, caller, kind="message", chat_key=key, **kwargs)


# ---------- what counts ----------


def test_counted_rows_count_and_free_ones_dont(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    seed(on, caller, 2, key=key)
    seed(on, caller, 3, key=key, counted=False, outcome="failed")

    assert chat_limits.counts(on, caller, key) == {
        "chat_used": 2,
        "chat_limit": 10,
        "day_used": 2,
        "day_limit": 15,
        "next_free_in_hours": None,
    }


def test_a_retry_is_its_own_free_row_with_its_parent(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    first = start(on, caller, key)

    retry = chat_limits.start_retry(on, first.call_id)

    row = on.execute(
        "select parent, counted, outcome, chat_key, account_id::text from chat_calls where id = %s", (retry,)
    ).fetchone()
    assert row == (first.call_id, False, "running", key, caller.account_id)
    assert chat_limits.counts(on, caller, key)["chat_used"] == 1
    # A retry never becomes counted when it ends.
    chat_limits.end_call(on, caller, retry, "done", counted=True)
    assert chat_limits.counts(on, caller, key)["chat_used"] == 1


def test_the_day_is_a_rolling_24_hours(on: Conn) -> None:
    caller = signed_in()
    seed(on, caller, 1, hours_ago=23)
    seed(on, caller, 1, hours_ago=25)

    assert chat_limits.counts(on, caller, None)["day_used"] == 1


def test_the_chat_count_has_no_window(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    seed(on, caller, 2, key=key, hours_ago=30)

    assert chat_limits.counts(on, caller, key)["chat_used"] == 2


# ---------- the limits ----------


def test_the_day_limit_at_15(on: Conn) -> None:
    caller = signed_in()
    seed(on, caller, 14, hours_ago=2)
    chat_limits.check(on, caller, chat_key())
    seed(on, caller, 1, hours_ago=20.2)

    refused = refusal(on, caller, chat_key())

    assert refused.status == 429
    assert refused.extra == {"limit_kind": "day", "used": 15, "limit": 15, "next_free_in_hours": 4}
    assert refused.detail == "You've used all 15 chat messages for today. The next one is free in about 4 hours."
    assert refused.retry_after is not None and 3.7 * 3600 < refused.retry_after <= 3.8 * 3600 + 1


def test_the_day_limits_wait_says_about_an_hour_for_one(on: Conn) -> None:
    caller = signed_in()
    seed(on, caller, 1, hours_ago=23.2)
    seed(on, caller, 14, hours_ago=1)

    assert refusal(on, caller, None).detail.endswith("The next one is free in about an hour.")


def test_the_chat_limit_at_10_has_no_retry_after(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    seed(on, caller, 9, key=key)
    chat_limits.check(on, caller, key)
    seed(on, caller, 1, key=key)

    refused = refusal(on, caller, key)

    assert refused.status == 429
    assert refused.detail == "This chat has used its 10 messages."
    assert refused.extra == {"limit_kind": "chat", "used": 10, "limit": 10}
    assert refused.retry_after is None
    # Another chat of the same caller's is still open to them.
    chat_limits.check(on, caller, chat_key())


def test_start_call_checks_the_limits_again(on: Conn) -> None:
    caller, key = anonymous(), chat_key()
    seed(on, caller, 10, key=key)

    with pytest.raises(ChatRefused) as refused:
        start(on, caller, key)

    assert refused.value.extra["limit_kind"] == "chat"
    assert chat_limits.counts(on, caller, key)["chat_used"] == 10


def test_with_the_switch_off_nothing_starts(conn: Conn) -> None:
    chat_settings.set_enabled(conn, False)
    caller = signed_in()

    for attempt in (lambda: chat_limits.check(conn, caller, None), lambda: start(conn, caller, chat_key())):
        with pytest.raises(ChatRefused) as refused:
            attempt()
        assert (refused.value.status, refused.value.detail) == (503, "Recipe chat isn't available right now.")
    assert chat_limits.counts(conn, caller, None)["day_used"] == 0


# ---------- account or IP, never both ----------


def test_a_signed_in_caller_is_counted_by_account_not_ip(on: Conn) -> None:
    client = f"test-client-{uuid.uuid4()}"
    account = Caller.signed_in(str(uuid.uuid4()))
    seed(on, Caller.anonymous(client, "203.0.113.9"), 15)

    chat_limits.check(on, account, None)
    assert chat_limits.counts(on, account, None)["day_used"] == 0


def test_an_anonymous_caller_is_counted_by_ip_not_account(on: Conn) -> None:
    account = signed_in()
    seed(on, account, 15)
    ip = anonymous()

    chat_limits.check(on, ip, None)
    assert chat_limits.counts(on, ip, None)["day_used"] == 0


# ---------- the Admin ----------


def test_the_admin_is_exempt_and_has_no_counts(on: Conn) -> None:
    admin, key = signed_in(is_admin=True), chat_key()
    seed(on, admin, 15, key=key)

    chat_limits.check(on, admin, key)
    started = start(on, admin, key)

    assert started.counts == {
        "chat_used": None,
        "chat_limit": None,
        "day_used": None,
        "day_limit": None,
        "next_free_in_hours": None,
    }
    assert chat_limits.end_call(on, admin, started.call_id, "done", counted=True) == started.counts


# ---------- one call in flight ----------


def test_a_second_call_in_flight_is_409(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    start(on, caller, key)

    with pytest.raises(ChatRefused) as refused:
        start(on, caller, key)

    assert (refused.value.status, refused.value.detail) == (409, "Wait for the reply to finish")
    assert chat_limits.counts(on, caller, key)["chat_used"] == 1


def test_the_in_flight_rule_ignores_stuck_rows(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    seed(on, caller, 1, key=key, outcome="running", hours_ago=180 / 3600)
    assert STUCK_SECONDS < 180

    start(on, caller, key)


def test_an_ended_call_frees_the_chat(on: Conn) -> None:
    caller, key = anonymous(), chat_key()
    first = start(on, caller, key)
    chat_limits.end_call(on, caller, first.call_id, "done", counted=True)

    start(on, caller, key)


# ---------- the ending ----------


def test_a_free_ending_corrects_the_counts(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    seed(on, caller, 2, key=key)
    started = start(on, caller, key)
    assert (started.counts["chat_used"], started.counts["day_used"]) == (3, 3)

    after = chat_limits.end_call(on, caller, started.call_id, "failed", counted=False, cost=None)

    assert (after["chat_used"], after["day_used"]) == (2, 2)
    row = on.execute(
        "select outcome, counted, ended_at is not null from chat_calls where id = %s", (started.call_id,)
    ).fetchone()
    assert row == ("failed", False, True)


def test_an_aborted_call_still_counts_with_its_tokens_so_far(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    started = start(on, caller, key)

    after = chat_limits.end_call(on, caller, started.call_id, "aborted", counted=True, output_tokens=42)

    assert after["chat_used"] == 1
    row = on.execute("select outcome, cost, output_tokens from chat_calls where id = %s", (started.call_id,)).fetchone()
    assert row == ("aborted", None, 42)


def test_a_done_call_keeps_its_cost(on: Conn) -> None:
    caller, key = signed_in(), chat_key()
    started = start(on, caller, key)

    chat_limits.end_call(on, caller, started.call_id, "done", counted=True, cost=0.0123, output_tokens=900)

    row = on.execute("select cost::float, output_tokens from chat_calls where id = %s", (started.call_id,)).fetchone()
    assert row == (0.0123, 900)


def test_an_ending_is_one_of_three(on: Conn) -> None:
    caller = signed_in()
    started = start(on, caller, chat_key())

    with pytest.raises(ValueError):
        chat_limits.end_call(on, caller, started.call_id, "interrupted", counted=False)


# ---------- the first message ----------


def test_an_anonymous_first_message_mints_a_chat_key(on: Conn) -> None:
    caller = anonymous()

    started = start(on, caller)

    assert started.minted and len(started.chat_key) >= 16
    assert started.counts["chat_used"] == 1
    row = on.execute(
        "select chat_key, client_key, account_id from chat_calls where id = %s", (started.call_id,)
    ).fetchone()
    assert row == (started.chat_key, caller.client_key, None)


def open_chats(conn: Conn, caller: Caller, recipe_id: int) -> list[tuple[Any, ...]]:
    return [
        tuple(r)
        for r in conn.execute(
            "select id, version_id, started_level, copy, level_states from recipe_chats"
            " where account_id = %s and recipe_id = %s and cleared_at is null",
            (caller.account_id, recipe_id),
        )
    ]


def live_version(conn: Conn, recipe_id: int) -> tuple[int, Any]:
    row = conn.execute(
        "select id, content from recipe_versions where recipe_id = %s order by number desc limit 1", (recipe_id,)
    ).fetchone()
    assert row is not None
    return row[0], row[1]


def test_a_signed_in_first_message_starts_a_chat_at_the_version(on: Conn) -> None:
    caller, recipe_id = signed_in(), published(on)
    version_id, content = live_version(on, recipe_id)

    started = start(on, caller, recipe_id=recipe_id, version_id=version_id, level="beginner")

    chats = open_chats(on, caller, recipe_id)
    assert len(chats) == 1
    chat_id, at_version, level, copy, level_states = chats[0]
    assert (started.chat_key, started.chat_id, started.minted) == (str(chat_id), chat_id, False)
    assert (at_version, level) == (version_id, "beginner")
    assert copy == new_copy(content)
    assert level_states == {"hobbyist": "none", "beginner": "none", "expert": "none"}
    key = on.execute("select chat_key from chat_calls where id = %s", (started.call_id,)).fetchone()
    assert key == (str(chat_id),)


def test_an_open_chat_with_no_turn_is_reused(on: Conn) -> None:
    caller, recipe_id = signed_in(), published(on)
    version_id, _ = live_version(on, recipe_id)
    first = start(on, caller, recipe_id=recipe_id, version_id=version_id, level="hobbyist")
    chat_limits.end_call(on, caller, first.call_id, "failed", counted=False)

    again = start(on, caller, recipe_id=recipe_id, version_id=version_id, level="expert")

    assert again.chat_id == first.chat_id
    assert len(open_chats(on, caller, recipe_id)) == 1


def test_a_signed_in_first_message_needs_the_recipe_and_version(on: Conn) -> None:
    with pytest.raises(ValueError):
        start(on, signed_in())


# ---------- Turnstile ----------


class RecordingVerifier:
    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.threads: list[str] = []
        self.calls: list[tuple[str, str | None]] = []

    def verify(self, token: str, remote_ip: str | None) -> bool:
        self.threads.append(threading.current_thread().name)
        self.calls.append((token, remote_ip))
        return self.answer


def test_turnstile_runs_off_the_event_loop() -> None:
    verifier = RecordingVerifier(True)

    anyio.run(chat_limits.verify_turnstile, verifier, "token", "203.0.113.9")

    assert verifier.calls == [("token", "203.0.113.9")]
    assert verifier.threads != [threading.current_thread().name]


def test_a_failed_turnstile_is_400_and_counts_nothing(on: Conn) -> None:
    caller = anonymous()
    chat_limits.check(on, caller, None)

    with pytest.raises(ChatRefused) as refused:
        anyio.run(chat_limits.verify_turnstile, RecordingVerifier(False), "token", caller.ip)

    assert (refused.value.status, refused.value.detail) == (400, CAPTCHA_FAILED)
    assert chat_limits.counts(on, caller, None)["day_used"] == 0


# ---------- two tabs at the 15th call (§14.1), on two committing connections ----------


@pytest.fixture
def committed_caller(db_url: DatabaseUrl) -> Iterator[Caller]:
    caller = signed_in()
    try:
        yield caller
    finally:
        with psycopg.connect(db_url, connect_timeout=10, sslmode="require") as cleanup:
            cleanup.execute("delete from chat_calls where account_id = %s", (caller.account_id,))


def test_two_tabs_at_the_15th_call_only_one_starts(
    db_url: DatabaseUrl, committed_caller: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The switch is read as on without writing recipes-dev's real one.
    monkeypatch.setattr(chat_settings, "enabled", lambda conn: True)
    caller = committed_caller
    with psycopg.connect(db_url, connect_timeout=10, sslmode="require") as setup:
        seed(setup, caller, 14)
        setup.commit()
    ready = threading.Barrier(2)

    def tab(key: str) -> str:
        with psycopg.connect(db_url, connect_timeout=10, sslmode="require") as tab_conn:
            ready.wait(timeout=10)
            try:
                with tab_conn.transaction():
                    start(tab_conn, caller, key)
            except ChatRefused as exc:
                return str(exc.extra.get("limit_kind"))
            return "started"

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(tab, [chat_key(), chat_key()]))

    assert results == ["day", "started"]
