"""A Recipe's state moves from the Admin recipe list (spec §7 Unpublish, Archive, Unarchive; §3
Recipe state; CONTEXT.md "Recipe"):

    draft → published ⇄ unpublished → archived, and draft ⇄ archived

- Unpublish: published → unpublished. Readers get a 404; everything is kept, pending changes
  included.
- Republish: unpublished → published, bringing back what was last live, with no Milestone and
  the same `first_published_at`. If the Recipe has pending changes, the Author chooses: the
  last live version (the changes stay pending), or the changes, which go through "Publish
  changes" (pending.py) and save a Milestone if they changed the Recipe.
- Archive: draft or unpublished → archived (a published Recipe is unpublished first). Kept
  whole.
- Unarchive: archived → draft, always, keeping the slug, Milestones, photos and
  `first_published_at`. A Recipe that was live before gets a Working copy of its live content
  (unless it kept pending changes), so making it live again means Review and Publish.

The other move to published is a Publish from draft (publish.py). Every other move is refused,
and nothing is ever deleted.

Each function runs in the caller's transaction, with the Recipe's row locked.
"""

import logging
from typing import Any, Literal

import psycopg
from fastapi import HTTPException, Request

from recipes_api.db import Database
from recipes_api.pending import BUSY, copy_live_to_working_copy, has_working_copy
from recipes_api.moderation import LOCKED, locked_for
from recipes_api.publish import stage_states
from recipes_api.working_copy import Conn, fail_stuck_stages

# The states each move starts from.
MOVES: dict[str, tuple[str, ...]] = {
    "unpublish": ("published",),
    "republish": ("unpublished",),
    "archive": ("draft", "unpublished"),
    "unarchive": ("archived",),
}

REFUSED = {
    "unpublish": "Only a published Recipe can be unpublished.",
    "republish": "Only an unpublished Recipe can be republished.",
    "archive": "Only a draft or unpublished Recipe can be archived: unpublish it first.",
    "unarchive": "Only an archived Recipe can be unarchived.",
}
HAS_PENDING_CHANGES = "This Recipe has pending changes"
ARCHIVED = "This Recipe is archived. Unarchive it first."

logger = logging.getLogger("uvicorn.error")


def refuse_archived(request: Request) -> None:
    """A router dependency (#81): every request that would change a Recipe (any method but GET
    or HEAD on a path with `recipe_id`) is refused with 409 while the Recipe is archived, so a
    new route can't forget it. The state moves (Unarchive among them) are on their own router,
    which doesn't use this. A missing Recipe is left to the route (404).

    The check runs before the route's own transaction; an edit racing an Archive can still land.
    Archive keeps everything and Unarchive returns to draft, so nothing is lost if it does."""
    raw = request.path_params.get("recipe_id")
    if request.method in ("GET", "HEAD") or raw is None or not str(raw).isdigit():
        return
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            row = conn.execute("select state::text from recipes where id = %s", (int(raw),)).fetchone()
    except psycopg.Error as exc:
        logger.warning("Recipe %s state unreadable: %s", raw, type(exc).__name__)
        raise HTTPException(
            503, "Can't reach the database. Try again shortly.", headers={"Cache-Control": "no-store"}
        ) from exc
    if row is not None and row[0] == "archived":
        raise HTTPException(409, ARCHIVED, headers={"Cache-Control": "no-store"})

Choice = Literal["live", "changes"]


class StateRefused(Exception):
    """A move the Recipe can't make. `status` is the HTTP status the API answers with; `extra`
    goes into the answer too (Republish's `pending_changes`)."""

    def __init__(self, status: int, detail: str, **extra: Any) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.extra = extra


def _locked_state(conn: Conn, recipe_id: int, move: str) -> str:
    """The Recipe's state, its row locked until the transaction ends. Raises StateRefused: 404
    if there is no such Recipe, 409 if `move` can't start from its state."""
    row = conn.execute("select state::text from recipes where id = %s for update", (recipe_id,)).fetchone()
    if row is None:
        raise StateRefused(404, "No such recipe.")
    state: str = row[0]
    if state not in MOVES[move]:
        raise StateRefused(409, REFUSED[move])
    return state


def _set_state(conn: Conn, recipe_id: int, state: str) -> None:
    conn.execute("update recipes set state = %s where id = %s", (state, recipe_id))


def _has_live_content(conn: Conn, recipe_id: int) -> bool:
    return (
        conn.execute(
            "select 1 from recipe_contents where recipe_id = %s and role = 'live'", (recipe_id,)
        ).fetchone()
        is not None
    )


def unpublish(conn: Conn, recipe_id: int) -> None:
    """Hide a published Recipe from Readers, keeping everything."""
    _locked_state(conn, recipe_id, "unpublish")
    _set_state(conn, recipe_id, "unpublished")


def check_republish(conn: Conn, recipe_id: int, choice: Choice | None, by: str | None = None) -> Choice:
    """What a Republish by `by` (None: the Recipe's Author) does: "live" (what was last live) or
    "changes" (publish the pending changes). Raises StateRefused: 409 with `pending_changes` true
    when the Recipe has pending changes and the Author hasn't chosen; 409 when "changes" is
    chosen and there are none; 409 when the Admin locked it and `by` isn't the Admin."""
    _locked_state(conn, recipe_id, "republish")
    if locked_for(conn, recipe_id, by):
        raise StateRefused(409, LOCKED)
    pending = has_working_copy(conn, recipe_id)
    if choice is None:
        if pending:
            raise StateRefused(
                409,
                f"{HAS_PENDING_CHANGES}. Publish them, or republish what was last live?",
                pending_changes=True,
            )
        return "live"
    if choice == "changes" and not pending:
        raise StateRefused(409, "There are no pending changes to publish.")
    return choice


def republish_live(conn: Conn, recipe_id: int) -> None:
    """Bring back what was last live: no Milestone, the same `first_published_at`. Pending
    changes stay pending."""
    _locked_state(conn, recipe_id, "republish")
    _set_state(conn, recipe_id, "published")


def archive(conn: Conn, recipe_id: int) -> None:
    """Put a draft or unpublished Recipe away, whole. Refused while a Publishing stage is still
    writing to it."""
    _locked_state(conn, recipe_id, "archive")
    fail_stuck_stages(conn, recipe_id)
    if any(state in BUSY for state in stage_states(conn, recipe_id).values()):
        raise StateRefused(409, "Wait for the steps still running to finish, then archive.")
    _set_state(conn, recipe_id, "archived")


def unarchive(conn: Conn, recipe_id: int) -> None:
    """Back to draft, never straight to published. A Recipe that was live before and kept no
    pending changes gets a Working copy of its live content to review."""
    _locked_state(conn, recipe_id, "unarchive")
    _set_state(conn, recipe_id, "draft")
    if not has_working_copy(conn, recipe_id) and _has_live_content(conn, recipe_id):
        copy_live_to_working_copy(conn, recipe_id)
