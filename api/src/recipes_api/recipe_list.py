"""The Admin recipe list (spec §6 "Admin recipe list"): every Recipe with its state (draft,
published, unpublished; archived ones behind the "Archived" filter), whether it has pending
changes, and where its Publishing flow stands:

- "processing": a Publishing stage is waiting or running, or "Publish changes" is rewriting.
- "needs_attention": a stage failed, or "Publish changes" stopped with nothing live.
- "ready_to_publish": nothing blocks a Publish (for pending changes, Revisions that "Publish
  changes" rewrites by itself don't count).
- "ready_to_review": the Author has something to do first: a Must fix, Revisions to write…
- null: nothing is in progress (a published or unpublished Recipe with no pending changes, or
  an archived one).
"""

from collections.abc import Callable
from typing import Any

from recipes_api.pending import BUSY, NEEDS_ATTENTION, REWRITING
from recipes_api.publish import REWRITABLE, blockers, revision_problems, stage_states
from recipes_api.revision_store import load_revisions
from recipes_api.working_copy import Conn, fail_stuck_stages, has_content, load_parsed

PROCESSING = "processing"
NEEDS_ATTENTION_PROGRESS = "needs_attention"
READY_TO_REVIEW = "ready_to_review"
READY_TO_PUBLISH = "ready_to_publish"

PublishStatus = Callable[[int], dict[str, Any] | None]


def progress(conn: Conn, recipe_id: int, state: str, publish_status: PublishStatus) -> str | None:
    """Where the Recipe's Publishing flow stands (see the module's docstring), for a Recipe
    with a Working copy."""
    fail_stuck_stages(conn, recipe_id)
    states = stage_states(conn, recipe_id)
    status = publish_status(recipe_id) or {}
    if status.get("state") == REWRITING or any(s in BUSY for s in states.values()):
        return PROCESSING
    if status.get("state") == NEEDS_ATTENTION or "failed" in states.values():
        return NEEDS_ATTENTION_PROGRESS
    recipe = load_parsed(conn, recipe_id)
    if recipe is None or not has_content(recipe):
        return READY_TO_REVIEW
    skip: frozenset[str] = frozenset()
    if state in ("published", "unpublished"):
        problems = revision_problems(recipe, load_revisions(conn, recipe_id), states)
        skip = frozenset(level for level, (kind, _) in problems.items() if kind in REWRITABLE)
    return READY_TO_REVIEW if blockers(conn, recipe_id, recipe, skip_levels=skip) else READY_TO_PUBLISH


_SELECT = (
    "select r.id, r.title, r.slug, r.state::text, r.first_published_at, r.created_at,"
    "  exists (select 1 from recipe_contents c where c.recipe_id = r.id and c.role = 'working_copy')"
    " from recipes r"
)


def list_recipes(conn: Conn, *, archived: bool, publish_status: PublishStatus) -> list[dict[str, Any]]:
    """Every Recipe that isn't archived (or, with `archived`, every archived one), newest
    first."""
    rows = conn.execute(
        f"{_SELECT} where (r.state = 'archived') = %s order by r.created_at desc, r.id desc",  # noqa: S608
        (archived,),
    ).fetchall()
    return [_listed(conn, row, publish_status) for row in rows]


def listed_recipe(conn: Conn, recipe_id: int, publish_status: PublishStatus) -> dict[str, Any] | None:
    """One Recipe as the list shows it, or None if there is no such Recipe."""
    row = conn.execute(f"{_SELECT} where r.id = %s", (recipe_id,)).fetchone()  # noqa: S608
    return None if row is None else _listed(conn, row, publish_status)


def _listed(conn: Conn, row: Any, publish_status: PublishStatus) -> dict[str, Any]:
    recipe_id, title, slug, state, first_published_at, created_at, working_copy = row
    return {
        "id": recipe_id,
        "title": title,
        "slug": slug,
        "state": state,
        "first_published_at": None if first_published_at is None else first_published_at.isoformat(),
        "created_at": created_at.isoformat(),
        # Edits to a published or unpublished Recipe that aren't live yet (spec §7).
        "pending_changes": working_copy and state in ("published", "unpublished"),
        "progress": None
        if not working_copy or state == "archived"
        else progress(conn, recipe_id, state, publish_status),
    }


def archived_count(conn: Conn) -> int:
    row = conn.execute("select count(*) from recipes where state = 'archived'").fetchone()
    assert row is not None
    count: int = row[0]
    return count
