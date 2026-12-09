"""Pending changes (spec §7 Editing, CONTEXT.md "Pending changes"): edits to a published or
unpublished Recipe that aren't live yet. Readers keep seeing the live content until the Author
publishes the changes; the Author can also discard them.

Pending changes live in the Working copy, like a draft's content. A Publish turns the Working
copy into the live content (publish.py), so a published Recipe has none until the Author edits it:

- `start_editing` ("Edit") copies the live content into a new Working copy, whole: Equipment,
  Ingredient groups and lines with their measures, every level's Steps, References, both
  Revisions with their sources, and the Author's scale overrides; then the scales are computed
  for it. The Review edits, Rewrites and scales then work on it as on a draft's. The slug stays
  as it is: it is permanent from the first Publish.
- `discard` ("Discard changes") deletes the Working copy; the live content is untouched.
- `PublishChanges` ("Publish changes") rewrites stale Revisions first, with their checks, and
  then publishes (spec §7 Rewrites). If a rewrite still fails, nothing goes live: the Recipe
  "Needs attention", and Readers keep the previous live content.

"Paste" (`Processing.reprocess`) starts the pending changes over from new text.
"""

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg

from recipes_api.db import Database
from recipes_api.publish import (
    REWRITABLE,
    Published,
    PublishRefused,
    blockers,
    publish,
    revision_problems,
    stage_states,
)
from recipes_api.revision_store import LEVELS, load_revisions
from recipes_api.revisions import Revisions
from recipes_api.scales import recompute_scales
from recipes_api.working_copy import (
    LIVE,
    WORKING_COPY,
    Conn,
    _content_id,
    fail_stuck_stages,
    has_content,
    load_parsed,
)

logger = logging.getLogger("uvicorn.error")

BUSY = ("waiting", "running")


class EditRefused(Exception):
    """The Recipe can't be edited, or its pending changes discarded, as asked. `status` is the
    HTTP status the API answers with."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


# ---------- copying the live content ----------


def _columns(conn: Conn, table: str) -> list[str]:
    """The table's columns that a copy carries over: all but identity ids. Read from the
    database, so a column added later (a photo's, say) is copied too."""
    return [
        name
        for (name,) in conn.execute(
            "select column_name from information_schema.columns"
            " where table_schema = 'public' and table_name = %s and is_identity = 'NO'"
            " and is_generated = 'NEVER' order by ordinal_position",
            (table,),
        )
    ]


def _copy(
    conn: Conn, table: str, source: str, values: dict[str, str], params: dict[str, Any], *, returning: bool = False
) -> int | None:
    """`insert into table select … from source`: each column as `src.<column>`, unless `values`
    gives an expression for it. Table and column names are our own, never input."""
    columns = _columns(conn, table)
    exprs = [values.get(c, f"src.{c}") for c in columns]
    sql = f"insert into {table} ({', '.join(columns)}) select {', '.join(exprs)} from {source}"  # noqa: S608
    if not returning:
        conn.execute(sql, params)
        return None
    row = conn.execute(f"{sql} returning id", params).fetchone()
    assert row is not None
    new_id: int = row[0]
    return new_id


# The copy of an old row, found by what is unique within its content: a group or an Equipment
# item by position, a line by its group's position and its own, a Step by level and position, a
# Reference by number.
_NEW_GROUP = (
    "(select ng.id from ingredient_groups og join ingredient_groups ng"
    " on ng.content_id = %(new)s and ng.position = og.position where og.id = {old})"
)
_NEW_LINE = (
    "(select nl.id from ingredient_lines ol join ingredient_groups og on og.id = ol.group_id"
    " join ingredient_groups ng on ng.content_id = %(new)s and ng.position = og.position"
    " join ingredient_lines nl on nl.group_id = ng.id and nl.position = ol.position"
    " where ol.id = {old})"
)
_NEW_EQUIPMENT = (
    "(select ne.id from recipe_equipment oe join recipe_equipment ne"
    " on ne.content_id = %(new)s and ne.position = oe.position where oe.id = {old})"
)
_NEW_STEP = (
    "(select ns.id from method_steps os join method_steps ns on ns.content_id = %(new)s"
    " and ns.level = os.level and ns.position = os.position where os.id = {old})"
)


def copy_live_to_working_copy(conn: Conn, recipe_id: int) -> int:
    """A new Working copy holding everything the live content holds (see the module's
    docstring), with its scales computed. Returns its id."""
    old = _content_id(conn, recipe_id, LIVE)
    params: dict[str, Any] = {"old": old}
    new = _copy(
        conn,
        "recipe_contents",
        "recipe_contents src where src.id = %(old)s",
        {"role": f"'{WORKING_COPY}'", "pasted_text": "null", "created_at": "now()", "updated_at": "clock_timestamp()"},
        params,
        returning=True,
    )
    assert new is not None
    params["new"] = new
    own = {"content_id": "%(new)s"}
    for table in ("recipe_equipment", "ingredient_groups", "method_steps"):
        _copy(conn, table, f"{table} src where src.content_id = %(old)s", own, params)  # noqa: S608
    _copy(
        conn,
        "ingredient_lines",
        "ingredient_lines src join ingredient_groups g on g.id = src.group_id where g.content_id = %(old)s",
        {"group_id": _NEW_GROUP.format(old="src.group_id")},
        params,
    )
    _copy(
        conn,
        "ingredient_measures",
        "ingredient_measures src join ingredient_lines l on l.id = src.line_id"
        " join ingredient_groups g on g.id = l.group_id where g.content_id = %(old)s",
        {"line_id": _NEW_LINE.format(old="src.line_id")},
        params,
    )
    _copy(
        conn,
        "method_substeps",
        "method_substeps src join method_steps s on s.id = src.step_id where s.content_id = %(old)s",
        {"step_id": _NEW_STEP.format(old="src.step_id")},
        params,
    )
    _copy(
        conn,
        "recipe_references",
        "recipe_references src where src.content_id = %(old)s",
        {
            **own,
            "ingredient_line_id": _NEW_LINE.format(old="src.ingredient_line_id"),
            "ingredient_group_id": _NEW_GROUP.format(old="src.ingredient_group_id"),
            "recipe_equipment_id": _NEW_EQUIPMENT.format(old="src.recipe_equipment_id"),
        },
        params,
    )
    # The Revisions, still matching the Hobbyist Steps they were written from; and the Author's
    # overrides, which every recompute keeps.
    for table in ("method_revisions", "revision_sources", "scale_overrides"):
        _copy(conn, table, f"{table} src where src.content_id = %(old)s", own, params)  # noqa: S608
    recompute_scales(conn, recipe_id)
    return new


# ---------- Edit and Discard ----------


def _state(conn: Conn, recipe_id: int) -> str:
    """The Recipe's state, its row locked until the transaction ends (Edit, Discard and Publish
    take turns). Raises EditRefused (404) if there is no such Recipe."""
    row = conn.execute("select state::text from recipes where id = %s for update", (recipe_id,)).fetchone()
    if row is None:
        raise EditRefused(404, "No such recipe.")
    state: str = row[0]
    return state


def has_working_copy(conn: Conn, recipe_id: int) -> bool:
    return (
        conn.execute(
            "select 1 from recipe_contents where recipe_id = %s and role = 'working_copy'", (recipe_id,)
        ).fetchone()
        is not None
    )


def start_editing(conn: Conn, recipe_id: int) -> bool:
    """"Edit" (spec §7): a published or unpublished Recipe gets a Working copy filled from its
    live content, for Review. True if it was made; False if the Recipe already has one (a draft,
    or pending changes already under way), which is kept. Raises EditRefused."""
    state = _state(conn, recipe_id)
    if state == "archived":
        raise EditRefused(409, "An archived Recipe can't be edited: unarchive it first.")
    if has_working_copy(conn, recipe_id):
        return False
    if state == "draft":
        raise EditRefused(409, "This draft has no content to edit.")
    copy_live_to_working_copy(conn, recipe_id)
    _settle_failed_stages(conn, recipe_id)
    return True


def _settle_failed_stages(conn: Conn, recipe_id: int) -> None:
    """The stages finished the live content; a failed run since (a Paste whose Processing
    failed, say) belonged to pending changes that are gone, and its Retry has nothing to run on."""
    conn.execute(
        "update publishing_stages set state = 'done', error = null, failed_checks = '{}',"
        " progress = '', finished_at = coalesce(finished_at, now()), updated_at = now()"
        " where recipe_id = %s and state = 'failed'",
        (recipe_id,),
    )


def discard(conn: Conn, recipe_id: int) -> None:
    """"Discard changes" (spec §7): the pending changes are deleted, and the live content stays as
    Readers see it. Refused for a draft (its Working copy is the Recipe), with no pending
    changes, or while a stage is still writing to them."""
    state = _state(conn, recipe_id)
    if state not in ("published", "unpublished"):
        raise EditRefused(409, "Only a published or unpublished Recipe has pending changes to discard.")
    if not has_working_copy(conn, recipe_id):
        raise EditRefused(409, "There are no pending changes to discard.")
    fail_stuck_stages(conn, recipe_id)
    if any(state in BUSY for state in stage_states(conn, recipe_id).values()):
        raise EditRefused(409, "Wait for the steps still running to finish, then discard.")
    conn.execute(
        "delete from recipe_contents where recipe_id = %s and role = 'working_copy'", (recipe_id,)
    )
    conn.execute("update recipes set admin_changed_at = null where id = %s", (recipe_id,))
    _settle_failed_stages(conn, recipe_id)


# ---------- Publish changes ----------

REWRITING = "rewriting"
NEEDS_ATTENTION = "needs_attention"
# Beginner takes about a minute and Expert less, with retries a few minutes at most; a stage with
# no update for 60 s is marked failed anyway.
POLL_SECONDS = 3.0
WAIT_SECONDS = 15 * 60.0
GAVE_UP = "The rewrites took too long. Rewrite again, then publish."


class PublishChanges:
    """"Publish changes" on a published Recipe (spec §7). `request` publishes at once when
    nothing needs rewriting. Otherwise it rewrites the Revisions that are stale, missing or whose
    last run failed (the other one is kept), in the background, then publishes; while it waits,
    and if the Publish is then refused, `status` says so ("rewriting", or "needs_attention" with
    the reasons) for the Admin area. The status lives in this process: after a restart the
    rewrites' stages are marked interrupted, and the Author publishes again."""

    def __init__(
        self,
        database: Database,
        revisions: Revisions,
        submit: Callable[[Callable[[], None]], object] | None = None,
        poll_seconds: float = POLL_SECONDS,
        wait_seconds: float = WAIT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._database = database
        self._revisions = revisions
        self._executor: ThreadPoolExecutor | None = None
        if submit is None:
            self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="publish-changes")
            submit = self._executor.submit
        self._submit = submit
        self._poll_seconds = poll_seconds
        self._wait_seconds = wait_seconds
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._status: dict[int, dict[str, Any]] = {}
        # Called with the Recipe's id and its publisher once a Publish is saved (notify.py's
        # email to the Admin).
        self.on_published: Callable[[int, str | None], None] = lambda recipe_id, by: None

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)

    def status(self, recipe_id: int) -> dict[str, Any] | None:
        with self._lock:
            found = self._status.get(recipe_id)
            return None if found is None else dict(found)

    def _set(self, recipe_id: int, status: dict[str, Any] | None) -> None:
        with self._lock:
            if status is None:
                self._status.pop(recipe_id, None)
            else:
                self._status[recipe_id] = status

    def forget(self, recipe_id: int) -> None:
        """The pending changes went away (discarded): so does what was said about publishing them."""
        self._set(recipe_id, None)

    def clear_attention(self, recipe_id: int) -> None:
        """The Author is fixing what stopped "Publish changes" (a Rewrite or Retry is under way):
        its reasons no longer hold. A Publish still rewriting is left as it is."""
        with self._lock:
            if self._status.get(recipe_id, {}).get("state") == NEEDS_ATTENTION:
                del self._status[recipe_id]

    def request(self, recipe_id: int, *, republish: bool = False, by: str | None = None) -> Published | None:
        """Publish now and return what was published, or start the rewrites (returning None)
        and publish when they finish. With `republish`, an unpublished Recipe's pending changes
        too (the recipe list's "Republish" with them, recipe_states.py). Raises PublishRefused,
        NotReady, AINotConfigured, or psycopg errors, with nothing started."""
        with self._database.connection() as conn:
            with conn.transaction():
                levels = self._to_rewrite(conn, recipe_id, republish)
                if not levels:
                    published = publish(conn, recipe_id, republish=republish, by=by)
        if not levels:
            self._set(recipe_id, None)
            self.on_published(recipe_id, by)
            return published
        self._set(recipe_id, {"state": REWRITING, "levels": levels, "reasons": []})
        queued = 0
        try:
            for level in levels:
                # False: that level was queued meanwhile (a Rewrite from another tab); the wait
                # below covers it too.
                self._revisions.rewrite(recipe_id, level)
                queued += 1
        except Exception:
            if queued:
                # A rewrite is under way: still wait for it, then say why nothing went live.
                self._submit(lambda: self._finish(recipe_id, republish, by))
            else:
                self._set(recipe_id, None)
            raise
        logger.info("Recipe %s: rewriting %s before publishing its changes", recipe_id, ", ".join(levels))
        self._submit(lambda: self._finish(recipe_id, republish, by))
        return None

    @staticmethod
    def _to_rewrite(conn: Conn, recipe_id: int, republish: bool = False) -> list[str]:
        """The Revision levels to rewrite before a Publish of a published Recipe's pending
        changes (or, with `republish`, an unpublished one's); [] to publish now (a draft never
        waits: its Author writes its Revisions). Raises PublishRefused if something else blocks
        it, which a rewrite wouldn't fix."""
        row = conn.execute("select state::text from recipes where id = %s for update", (recipe_id,)).fetchone()
        if row is None or row[0] != ("unpublished" if republish else "published") or not has_working_copy(
            conn, recipe_id
        ):
            return []
        recipe = load_parsed(conn, recipe_id)
        if recipe is None or not has_content(recipe):
            return []
        problems = revision_problems(recipe, load_revisions(conn, recipe_id), stage_states(conn, recipe_id))
        levels = [level for level in LEVELS if level in problems and problems[level][0] in REWRITABLE]
        if levels:
            others = blockers(conn, recipe_id, recipe, skip_levels=frozenset(levels))
            if others:
                raise PublishRefused(409, "Fix these before publishing.", others)
        return levels

    def _finish(self, recipe_id: int, republish: bool = False, by: str | None = None) -> None:
        """The background task: wait for the rewrites, then publish. Never raises."""
        try:
            reasons = self._wait(recipe_id)
            if not reasons:
                with self._database.connection() as conn:
                    with conn.transaction():
                        published = publish(conn, recipe_id, republish=republish, by=by)
                self._set(recipe_id, None)
                self.on_published(recipe_id, by)
                logger.info(
                    "Recipe %s: changes published after rewriting, Milestone %s", recipe_id, published.milestone
                )
                return
        except PublishRefused as exc:
            if not self._still_pending(recipe_id):
                # Discarded meanwhile, or published by another request: nothing to say.
                self._set(recipe_id, None)
                return
            reasons = exc.reasons or [exc.detail]
        except Exception:
            logger.exception("Publishing the changes of Recipe %s failed", recipe_id)
            reasons = ["Something went wrong while publishing. Publish again."]
        logger.info("Recipe %s needs attention: %s", recipe_id, "; ".join(reasons))
        self._set(recipe_id, {"state": NEEDS_ATTENTION, "levels": [], "reasons": reasons})

    def _still_pending(self, recipe_id: int) -> bool:
        try:
            with self._database.connection() as conn:
                return has_working_copy(conn, recipe_id)
        except psycopg.Error:
            return True

    def _wait(self, recipe_id: int) -> list[str]:
        """Until neither Revision stage is waiting or running: [] then, or why it gave up."""
        deadline = self._clock() + self._wait_seconds
        while True:
            with self._database.connection() as conn:
                fail_stuck_stages(conn, recipe_id)
                states = stage_states(conn, recipe_id)
            if not any(states.get(level) in BUSY for level in LEVELS):
                return []
            if self._clock() >= deadline:
                return [GAVE_UP]
            self._sleep(self._poll_seconds)
