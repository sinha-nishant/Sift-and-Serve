"""The Processing allowance (spec §17): 20 Processing runs per Author per calendar month (UTC).
A new paste and a replaced draft text each use one; a retry after a failed run, the weight
lookups and the Revisions don't. The Admin has none, though their runs are recorded too."""

from datetime import UTC, datetime
from typing import Any

import psycopg

from recipes_api.auth import Author

ALLOWANCE = 20

Conn = psycopg.Connection[Any]


class AllowanceUsed(Exception):
    """This month's runs are used; more on `resets_at` (the 1st of next month, UTC)."""

    def __init__(self, resets_at: datetime) -> None:
        super().__init__(resets_at.isoformat())
        self.resets_at = resets_at
        self.detail = (
            f"You've used this month's {ALLOWANCE} Processing runs. More on {resets_at:%B} {resets_at.day}."
        )


def month_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_month_start(now: datetime) -> datetime:
    start = month_start(now)
    return start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)


def runs_this_month(conn: Conn, author_id: str, now: datetime) -> int:
    row = conn.execute(
        "select count(*) from processing_runs where author_id = %s and started_at >= %s",
        (author_id, month_start(now)),
    ).fetchone()
    assert row is not None
    return int(row[0])


def use_a_run(conn: Conn, author: Author, recipe_id: int) -> None:
    """Record one Processing run of `author`'s on `recipe_id`, in the caller's transaction.
    Raises AllowanceUsed (recording nothing) when an Author other than the Admin has none left.
    Runs for one Author are counted one at a time, so two pastes at once can't both take the
    last one."""
    now = datetime.now(UTC)
    if not author.is_admin:
        conn.execute("select pg_advisory_xact_lock(hashtext('processing_runs:' || %s))", (author.user_id,))
        if runs_this_month(conn, author.user_id, now) >= ALLOWANCE:
            raise AllowanceUsed(next_month_start(now))
    conn.execute(
        "insert into processing_runs (author_id, recipe_id) values (%s, %s)",
        (author.user_id, recipe_id),
    )


def allowance_view(conn: Conn, author: Author) -> dict[str, int | None]:
    """"Processing runs this month: x of 20" for the Kitchen; `allowance` None for the Admin."""
    return {
        "used": runs_this_month(conn, author.user_id, datetime.now(UTC)),
        "allowance": None if author.is_admin else ALLOWANCE,
    }
