"""Recipe chat's call rows at startup and restart (spec-reader-chat §4, §10.5, §12): running rows
of an earlier process become interrupted and uncounted, old anonymous rows go, and a restart
waits for running calls that aren't stuck.
recipes-dev's database in a rolled-back transaction."""

import uuid
from typing import Any

import psycopg
import pytest

from fakes import OneConnectionDatabase

from recipes_api import chat_calls, main
from recipes_api.db import Database
from recipes_api.main import chat_startup

Conn = psycopg.Connection[Any]


def call(
    conn: Conn,
    *,
    outcome: str = "running",
    account_id: uuid.UUID | None = None,
    client_key: str | None = None,
    started: str = "clock_timestamp()",
) -> int:
    """A `chat_calls` row; `started` is an SQL expression for its `started_at`."""
    if account_id is None and client_key is None:
        client_key = f"test-client-{uuid.uuid4()}"
    row = conn.execute(
        "insert into chat_calls (chat_key, account_id, client_key, kind, outcome, started_at)"
        f" values (%s, %s, %s, 'message', %s, {started}) returning id",
        (f"test-chat-{uuid.uuid4()}", account_id, client_key, outcome),
    ).fetchone()
    assert row is not None
    call_id: int = row[0]
    return call_id


def row(conn: Conn, call_id: int) -> tuple[Any, ...] | None:
    found = conn.execute(
        "select outcome, counted, ended_at is not null from chat_calls where id = %s", (call_id,)
    ).fetchone()
    return None if found is None else tuple(found)


def test_running_calls_of_an_earlier_process_become_interrupted_and_free(conn: Conn) -> None:
    running = call(conn)
    done = call(conn, outcome="done")

    assert chat_calls.interrupt_running(conn) >= 1

    assert row(conn, running) == ("interrupted", False, True)
    assert row(conn, done) == ("done", True, False)


def test_anonymous_rows_older_than_30_days_are_deleted(conn: Conn) -> None:
    old_anonymous = call(conn, outcome="done", started="now() - interval '31 days'")
    new_anonymous = call(conn, outcome="done", started="now() - interval '29 days'")
    old_signed_in = call(conn, outcome="done", account_id=uuid.uuid4(), started="now() - interval '31 days'")

    assert chat_calls.delete_old_anonymous(conn) >= 1

    assert row(conn, old_anonymous) is None
    assert row(conn, new_anonymous) is not None
    assert row(conn, old_signed_in) is not None


def test_a_restart_waits_for_running_calls_but_not_stuck_ones(conn: Conn) -> None:
    before = chat_calls.active_count(conn)
    call(conn)
    call(conn, started="clock_timestamp() - interval '3 minutes'")
    call(conn, outcome="done")

    assert chat_calls.active_count(conn) == before + 1


def test_startup_without_a_database_is_logged_not_fatal(caplog: pytest.LogCaptureFixture) -> None:
    chat_startup(Database(None))

    assert "Recipe chat's startup sweeps" in caplog.text


def test_the_sweeps_still_happen_when_the_version_backfill_fails(
    conn: Conn, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    running = call(conn)
    old_anonymous = call(conn, outcome="done", started="now() - interval '31 days'")

    def broken(_conn: Conn) -> int:
        raise RuntimeError("backfill failed")

    monkeypatch.setattr(main, "backfill_versions", broken)
    chat_startup(OneConnectionDatabase(conn))

    assert row(conn, running) == ("interrupted", False, True)
    assert row(conn, old_anonymous) is None
    assert "Couldn't backfill Recipe Versions: RuntimeError" in caplog.text
