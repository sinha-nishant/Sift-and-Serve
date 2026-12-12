"""Recipe chat's `chat_calls` rows at startup and restart (spec-reader-chat §4, §10.5, §12).

One row per AI call started; it is the limits counter and holds no message content.

- `interrupt_running`: at startup no call of an earlier process is still running, so every
  `running` row becomes `interrupted` and uncounted (trying again is free).
- `delete_old_anonymous`: anonymous rows go after 30 days, also at startup.
- `active_count`: the calls a restart waits for (`stage_check`): running ones that aren't stuck.
"""

from typing import Any

import psycopg

Conn = psycopg.Connection[Any]

# A call still running this long after it started is stuck: the one-call-in-flight rule and the
# restart check ignore it (spec-reader-chat §4).
STUCK_SECONDS = 120

ANONYMOUS_KEPT_DAYS = 30


def interrupt_running(conn: Conn) -> int:
    """Every `running` row becomes `interrupted`, uncounted, ended now. Returns how many."""
    cursor = conn.execute(
        "update chat_calls set outcome = 'interrupted', counted = false, ended_at = now()"
        " where outcome = 'running'"
    )
    return cursor.rowcount


def delete_old_anonymous(conn: Conn) -> int:
    """Delete anonymous rows started more than 30 days ago. Returns how many."""
    cursor = conn.execute(
        "delete from chat_calls where account_id is null"
        " and started_at < now() - make_interval(days => %s)",
        (ANONYMOUS_KEPT_DAYS,),
    )
    return cursor.rowcount


def active_count(conn: Conn) -> int:
    """Running calls started within STUCK_SECONDS. `clock_timestamp()`, not `now()`, as
    `working_copy.active_stage_count` does: `now()` is the transaction's start."""
    row = conn.execute(
        "select count(*) from chat_calls where outcome = 'running'"
        " and started_at >= clock_timestamp() - make_interval(secs => %s)",
        (STUCK_SECONDS,),
    ).fetchone()
    assert row is not None
    count: int = row[0]
    return count
