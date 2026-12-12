"""A signed-in Recipe chat's rows (spec-reader-chat §4, §5.2): `recipe_chats` and `chat_turns`,
and the Versions a chat reads.

- `live_version` and `version`: a published Recipe's newest Version, and the one a chat started
  at (its content is `publish.snapshot`'s shape), with their `{number, published_at}` stamps.
- `open_chat`: the account's chat on a Recipe that Start over hasn't cleared. `start_call`
  (`chat_limits`) makes it, at the live Version, on its first message.
- `turns` and `save_turn`: a chat's completed turns in order, and one more, written with the copy
  and Level states when its edits applied, under the chat's row lock (`n` is the next number)
  and the `revision` guard. A Level rewrite (`chat_rewrite`) is a turn too, `kind = rewrite` at
  its target Level, with no Reader text or reply; `turns` keeps it (its applied ops tell no
  rewrite source, `chat_rewrite.source_level` skips it), the log leaves it out.
- `ui_messages`: the turns as the AI SDK's `UIMessage`s, with the data parts the live stream sent,
  for `GET .../chat`; `chat_level`: the Level the page opens at.

Sync psycopg on a `Database` connection; the async routes call these through a thread.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from recipes_api import chat_stream as ui
from recipes_api.chat_edits import Copy, edits_summary, parse_ops
from recipes_api.chat_turn import TurnRecord
from recipes_api.db import Database

Conn = psycopg.Connection[Any]

TURN_COLUMNS = (
    "n, kind, level, scale, reader_text, option, could_mean, reply_raw, reply_clean, options, edits,"
    " retry_edits, findings, applied, note, call_id, recipe_now, answer"
)


class RevisionMoved(Exception):
    """The chat's copy was written by another call since this one read it."""


@dataclass(frozen=True)
class VersionRow:
    id: int
    number: int
    published_at: datetime
    content: dict[str, Any] | None = None

    @property
    def stamp(self) -> dict[str, Any]:
        """`{number, published_at}`, as the chat's replies carry it."""
        return {"number": self.number, "published_at": self.published_at.isoformat()}


@dataclass(frozen=True)
class OpenChat:
    id: int
    version_id: int
    started_level: str
    copy: Copy
    level_states: dict[str, str]
    revision: int


def live_version(conn: Conn, recipe_id: int) -> VersionRow | None:
    """The Recipe's newest Version (no content)."""
    row = conn.execute(
        "select id, number, published_at from recipe_versions where recipe_id = %s order by number desc limit 1",
        (recipe_id,),
    ).fetchone()
    return None if row is None else VersionRow(row[0], row[1], row[2])


def version(conn: Conn, recipe_id: int, version_id: int) -> VersionRow | None:
    """One of the Recipe's Versions, with its content; None if it isn't the Recipe's."""
    row = conn.execute(
        "select id, number, published_at, content from recipe_versions where id = %s and recipe_id = %s",
        (version_id, recipe_id),
    ).fetchone()
    return None if row is None else VersionRow(row[0], row[1], row[2], row[3])


def open_chat(conn: Conn, account_id: str, recipe_id: int) -> OpenChat | None:
    row = conn.execute(
        "select id, version_id, started_level, copy, level_states, revision from recipe_chats"
        " where account_id = %s and recipe_id = %s and cleared_at is null",
        (account_id, recipe_id),
    ).fetchone()
    return None if row is None else OpenChat(*row)


def turns(conn: Conn, chat_id: int) -> list[dict[str, Any]]:
    """The chat's turns in order, each with the history's keys (`text`, `options`, `tapped`,
    `recipe_now`, `answer`, `note`) beside its columns."""
    with conn.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(
            f"select {TURN_COLUMNS} from chat_turns where chat_id = %s order by n",  # noqa: S608
            (chat_id,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        turn = dict(row)
        turn["text"] = row["option"] if row["kind"] == "tap" else (row["reader_text"] or "")
        turn["options"] = row["options"] or []
        turn["tapped"] = None
        talk = [t for t in out if t["kind"] in ("message", "tap")]
        if row["kind"] == "tap" and talk and row["option"] in talk[-1]["options"]:
            talk[-1]["tapped"] = row["option"]
        out.append(turn)
    return out


def save_turn(
    conn: Conn,
    chat_id: int,
    record: TurnRecord,
    chat_copy: Copy | None,
    level_states: dict[str, str] | None,
    revision: int,
) -> None:
    """Keep a completed turn, and the copy and Level states when its edits applied. The chat's
    row is locked first, so `n` is the next number; the copy's write checks `revision`. Raises
    RevisionMoved, writing nothing, if another call wrote the copy since."""
    row = conn.execute("select revision from recipe_chats where id = %s for update", (chat_id,)).fetchone()
    if row is None or row[0] != revision:
        raise RevisionMoved(f"chat {chat_id}")
    if chat_copy is not None:
        conn.execute(
            "update recipe_chats set copy = %s, level_states = %s, revision = revision + 1"
            " where id = %s and revision = %s",
            (Jsonb(chat_copy), Jsonb(level_states or {}), chat_id, revision),
        )
    conn.execute(
        "insert into chat_turns (chat_id, n, kind, level, scale, reader_text, option, could_mean, reply_raw,"
        " reply_clean, options, edits, retry_edits, findings, applied, note, call_id, recipe_now, answer)"
        " select %s, coalesce(max(n), 0) + 1, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s"
        " from chat_turns where chat_id = %s",
        (
            chat_id,
            record.kind,
            record.level,
            record.scale,
            record.text if record.kind == "message" else None,
            record.text if record.kind == "tap" else None,
            Jsonb(record.could_mean),
            record.reply_raw,
            record.reply_clean,
            Jsonb(record.options),
            Jsonb(record.edits),
            None if record.retry_edits is None else Jsonb(record.retry_edits),
            Jsonb(record.findings),
            record.applied,
            record.note,
            record.call_id,
            record.recipe_now,
            record.answer,
            chat_id,
        ),
    )


def clear(conn: Conn, account_id: str, recipe_id: int) -> bool:
    """Start over: the open chat is cleared (and kept). False when there was none."""
    cursor = conn.execute(
        "update recipe_chats set cleared_at = now() where account_id = %s and recipe_id = %s and cleared_at is null",
        (account_id, recipe_id),
    )
    return cursor.rowcount > 0


class SignedInKeeper:
    """Keeps a signed-in chat's turns in `chat_turns` (`chat_turn.Keeper`)."""

    def __init__(self, database: Database, chat_id: int, revision: int) -> None:
        self.database = database
        self.chat_id = chat_id
        self.revision = revision

    async def keep(self, record: TurnRecord, chat_copy: Copy | None, level_states: dict[str, str] | None) -> list[ui.Part]:
        def run() -> None:
            with self.database.connection() as conn:
                save_turn(conn, self.chat_id, record, chat_copy, level_states, self.revision)

        await run_in_threadpool(run)
        return []


# ---------- GET .../chat ----------


def _talk(turns: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The turns the log shows: a Level rewrite isn't in it (§3.7)."""
    return [t for t in turns if t["kind"] in ("message", "tap")]


def applied_summary(turn: Mapping[str, Any]) -> dict[str, Any]:
    """`data-chat-edits`' data for an applied turn, from the edits it applied."""
    chosen = (turn.get("findings") or {}).get("chosen")
    edits = turn["retry_edits"] if chosen == "retry" else turn["edits"]
    return edits_summary(parse_ops(edits or []), turn["level"])


def ui_messages(turns: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The chat as `useChat`'s initial messages (§5.2): per turn, the Reader's message (a tap as
    its label) and the reply's text with the data parts the stream sent: `data-options` (with
    `tapped` once a later turn tapped one), `data-chat-edits` when applied, `data-edits-failed`
    when its edits failed hard."""
    out: list[dict[str, Any]] = []
    for turn in _talk(turns):
        n = turn["n"]
        out.append({"id": f"turn-{n}-reader", "role": "user", "parts": [{"type": "text", "text": turn["text"]}]})
        parts: list[dict[str, Any]] = [{"type": "text", "text": turn["reply_clean"] or ""}]
        if turn["options"]:
            options: dict[str, Any] = {"options": list(turn["options"])}
            if turn.get("tapped"):
                options["tapped"] = turn["tapped"]
            parts.append(ui.data("options", options))
        if turn["applied"]:
            parts.append(ui.data("chat-edits", applied_summary(turn)))
        elif turn["note"]:
            parts.append(ui.data("edits-failed", {}))
        out.append({"id": f"turn-{n}", "role": "assistant", "parts": parts})
    return out


def chat_level(turns: Sequence[Mapping[str, Any]], started_level: str) -> str:
    """The Level the page opens at (§3.9): the last turn with applied edits', else the start's."""
    applied = [t for t in turns if t["applied"]]
    level: str = applied[-1]["level"] if applied else started_level
    return level
