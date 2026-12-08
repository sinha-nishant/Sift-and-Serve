"""Review (spec §6 "Review: what the Author can edit"): the Author's edits to a processed draft's
Working copy, one small edit at a time.

The edit itself is plain Python (`edits.apply_edit`, shared with the demo): this module reads
the Working copy, its Revisions and the lists, has the edit made, checks the slug against the
other Recipes, and writes only what changed (`working_copy.write_changes`), so ids and
References survive it. A refused edit (`ReviewError`) writes nothing. A saved edit moves the
Working copy's `updated_at`, its `version`: the last save wins, and the draft page's 5 s check
compares versions to say "Changed on another device — reload".

A new Category or a new Equipment item stays on the Working copy (`proposed_category`,
`recipe_equipment.proposed_name`) and joins its list only at Publish.
"""

import re
from typing import Any

from recipes_api.edits import ReviewError
from recipes_api.edits import apply_edit as edit_recipe
from recipes_api.recipes import get_recipe
from recipes_api.revision_store import load_revisions
from recipes_api.scales import recompute_scales
from recipes_api.working_copy import RESERVED_SLUGS, Conn, free_slug, lists, load_parsed, write_changes

__all__ = ["ReviewError", "apply_edit", "content_row"]

SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def content_row(conn: Conn, recipe_id: int, *, lock: bool = False) -> tuple[int, str] | None:
    """The Working copy's id and its version (`updated_at`), or None if it has none. `lock`
    holds the row until the transaction ends, so an edit and a Publish take turns."""
    row = conn.execute(
        "select id, updated_at from recipe_contents where recipe_id = %s and role = 'working_copy'"
        + (" for update" if lock else ""),
        (recipe_id,),
    ).fetchone()
    return None if row is None else (row[0], row[1].isoformat())


def _slug(conn: Conn, recipe_id: int, slug: Any) -> None:
    """A basics edit's slug: the Recipe's, not the Working copy's. Permanent once published,
    and no other Recipe's or the site's own."""
    recipe = get_recipe(conn, recipe_id)
    assert recipe is not None
    if slug is None or slug == recipe.slug:
        return
    if recipe.first_published_at is not None:
        raise ReviewError(409, "The slug is permanent once the Recipe has been published.")
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        raise ReviewError(422, "A slug is lowercase letters and digits joined by single hyphens.")
    if slug in RESERVED_SLUGS:
        raise ReviewError(409, f"“{slug}” is kept for the site.", suggestion=free_slug(conn, slug, recipe_id))
    if conn.execute("select 1 from recipes where slug = %s and id <> %s", (slug, recipe_id)).fetchone():
        raise ReviewError(
            409, f"Another Recipe has the slug “{slug}”.", suggestion=free_slug(conn, slug, recipe_id)
        )
    conn.execute("update recipes set slug = %s where id = %s", (slug, recipe_id))


def apply_edit(conn: Conn, recipe_id: int, edit: dict[str, Any]) -> None:
    """Make one Review edit to the Recipe's Working copy and move its version on. Raises
    ReviewError, having written nothing, if the edit can't be made."""
    content = content_row(conn, recipe_id, lock=True)
    if content is None:
        raise ReviewError(404, "No such recipe.")
    content_id = content[0]
    stage = conn.execute(
        "select state::text from publishing_stages where recipe_id = %s and stage = 'processing'",
        (recipe_id,),
    ).fetchone()
    if stage is not None and stage[0] != "done":
        raise ReviewError(409, "Processing hasn't finished, so there is nothing to review yet.")
    before = load_parsed(conn, recipe_id)
    assert before is not None
    the_lists = lists(conn)
    after = edit_recipe(before, load_revisions(conn, recipe_id), edit, the_lists)
    if edit.get("op") == "basics":
        _slug(conn, recipe_id, edit.get("slug"))

    write_changes(conn, content_id, before, after, the_lists)
    if after["title"] != before["title"]:
        conn.execute(
            "update recipes set title = %s where id = %s and state = 'draft'", (after["title"], recipe_id)
        )
    conn.execute(
        "update recipe_contents set updated_at = clock_timestamp() where id = %s", (content_id,)
    )
    # Scales are recomputed after every edit (spec §7); overrides are kept.
    recompute_scales(conn, recipe_id, after)
