"""Publish (spec §6 Photo & publish, §3 Recipe and Versions, §7 Editing): a reviewed draft
Recipe goes live for Readers, and later a published Recipe's pending changes replace what they
see ("Publish changes"), as do an unpublished one's when the Author republishes with them.

`publish` refuses while anything blocks it (`blockers`): a Must fix item, or a Revision that
isn't written, is still being written, fails its checks or was written before the latest
Hobbyist edits ("Nothing goes live unless every Revision matches the Hobbyist Method and passes
its checks"). Otherwise, in the caller's transaction:

1. A proposed Category and proposed Equipment items join their lists, and the scales are
   recomputed (a proposed item had no scale row until it was on the list).
2. The Working copy becomes the live content, the content Readers see (`working_copy.LIVE`); no
   rows are copied, so its References, Revisions and scales keep their ids. The live content it
   replaces (a published Recipe's, or an unarchived one's) is deleted; its Version keeps it.
3. The Recipe is published: `state`, its title and Category, and `first_published_at`, set once
   (which also locks the slug, see review.py).
4. Version N is saved when this Publish changed the Recipe: the whole Recipe as it went live,
   with its number and date. Content that matches the latest Version (pending changes edited
   back to what was live, say) saves none.

Stale Revisions aren't rewritten here: "Publish changes" does that first (pending.py).
"""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from recipes_api.moderation import LOCKED, locked_for
from recipes_api.parse_checks import ParsedRecipe, review_issues
from recipes_api.photos import live_photo, working_copy_photo
from recipes_api.revision_checks import check_revision, failures
from recipes_api.revision_store import LEVELS, Revision, hobbyist_hash, load_revisions
from recipes_api.scales import load_overrides, load_scales, recompute_scales
from recipes_api.working_copy import (
    LIVE,
    WORKING_COPY,
    Conn,
    _content_id,
    has_content,
    load_parsed,
    stages,
)

NAMES = {"beginner": "Beginner", "expert": "Expert"}


class PublishRefused(Exception):
    """Something blocks the Publish. `status` is the HTTP status the API answers with; `reasons`
    name each blocker, for the page to list."""

    def __init__(self, status: int, detail: str, reasons: list[str] | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.reasons = reasons or []


@dataclass(frozen=True)
class Published:
    slug: str
    first_published_at: datetime
    # None when the Publish changed nothing, so no Version was saved.
    version: int | None


# What keeps a Revision from going live. A rewrite can fix the first three by itself, so
# "Publish changes" rewrites those automatically (spec §7 Rewrites); the others wait for a run
# that is under way, or for the Author.
NOT_WRITTEN = "not_written"
LAST_RUN_FAILED = "last_run_failed"
STALE = "stale"
BEING_WRITTEN = "being_written"
FAILS_CHECKS = "fails_checks"
REWRITABLE = frozenset({NOT_WRITTEN, LAST_RUN_FAILED, STALE})


def revision_problems(
    recipe: ParsedRecipe, revisions: dict[str, Revision], stage_states: dict[str, str]
) -> dict[str, tuple[str, str]]:
    """Why each Revision can't go live yet, by level: its problem (NOT_WRITTEN, STALE…) and the
    reason the Author reads. A level that can go live isn't in it."""
    problems: dict[str, tuple[str, str]] = {}
    current = hobbyist_hash(recipe["method"])
    for level in LEVELS:
        name = NAMES[level]
        state = stage_states.get(level)
        revision = revisions.get(level)
        if state in ("waiting", "running"):
            problems[level] = (BEING_WRITTEN, f"The {name} Revision is still being written")
        elif revision is None:
            problems[level] = (NOT_WRITTEN, f"The {name} Revision hasn't been written")
        elif state == "failed":
            problems[level] = (LAST_RUN_FAILED, f"The {name} Revision needs a rewrite: its last run failed")
        elif revision.hobbyist_hash != current:
            problems[level] = (STALE, f"The {name} Revision was written before your latest step edits")
        else:
            new = {r["id"]: r["kind"] for r in revision.new_refs}
            failing = failures(check_revision(level, revision.method, recipe["method"], new))
            if failing:
                checks = ", ".join(n.replace("_", " ") for n in failing)
                problems[level] = (FAILS_CHECKS, f"The {name} Revision fails its checks ({checks})")
    return problems


def stage_states(conn: Conn, recipe_id: int) -> dict[str, str]:
    return {s.stage: s.state for s in stages(conn, recipe_id)}


def blockers(
    conn: Conn, recipe_id: int, recipe: ParsedRecipe, *, skip_levels: frozenset[str] = frozenset()
) -> list[str]:
    """Everything that blocks a Publish of the Working copy: Processing or the weight lookups
    still filling it in, Must fix items, then Revisions, except those in `skip_levels` (about to
    be rewritten)."""
    states = stage_states(conn, recipe_id)
    running = [
        f"{name} {'is' if stage == 'processing' else 'are'} still running"
        for stage, name in (("processing", "Processing"), ("weight_lookups", "The weight lookups"))
        if states.get(stage) in ("waiting", "running")
    ]
    must_fix = [issue.text for issue in review_issues(recipe) if issue.tier == "must_fix"]
    problems = revision_problems(recipe, load_revisions(conn, recipe_id), states)
    return running + must_fix + [r for level, (_, r) in problems.items() if level not in skip_levels]


def _list_id(conn: Conn, table: str, name: str, extra: dict[str, Any]) -> int:
    """The id of `name` on the Category or Equipment list (case doesn't matter), adding it if
    it isn't there. Safe against a rename or another Publish taking the name in between: the
    insert yields to the unique name (`lower(name)`), and the name is looked up again."""
    columns = ", ".join(["name", *extra])
    marks = ", ".join(["%s"] * (1 + len(extra)))
    while True:
        found = conn.execute(
            f"select id from {table} where lower(name) = lower(%s)",  # noqa: S608 (our own name)
            (name,),
        ).fetchone()
        if found is not None:
            existing: int = found[0]
            return existing
        row = conn.execute(
            f"insert into {table} ({columns}) values ({marks})"  # noqa: S608
            " on conflict ((lower(name))) do nothing returning id",
            (name, *extra.values()),
        ).fetchone()
        if row is not None:
            added: int = row[0]
            return added
        # Taken meanwhile: the next look finds it (unless renamed away again, then try again).


def _add_proposed_items(conn: Conn, content_id: int) -> None:
    """A proposed Category and proposed Equipment items join their lists (spec §3)."""
    row = conn.execute(
        "select proposed_category from recipe_contents where id = %s", (content_id,)
    ).fetchone()
    if row is not None and row[0] is not None:
        category_id = _list_id(conn, "categories", row[0].strip(), {})
        conn.execute(
            "update recipe_contents set category_id = %s, proposed_category = null where id = %s",
            (category_id, content_id),
        )
    proposed = conn.execute(
        "select id, proposed_name, proposed_type::text from recipe_equipment"
        " where content_id = %s and equipment_id is null",
        (content_id,),
    ).fetchall()
    for item_id, name, kind in proposed:
        equipment_id = _list_id(conn, "equipment", name.strip(), {"type": kind})
        conn.execute(
            "update recipe_equipment set equipment_id = %s, proposed_name = null,"
            " proposed_type = null where id = %s",
            (equipment_id, item_id),
        )


def _plain(value: Any) -> Any:
    """Dataclasses as dicts and float keys as text, so a Scale fits in JSON."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def snapshot(conn: Conn, recipe_id: int, role: str = LIVE) -> dict[str, Any]:
    """The live Recipe, whole, as a Version keeps it (spec §3): the Hobbyist content, both
    Revisions, every scale and override, the Equipment, the photo and the Category by id. With
    `role` WORKING_COPY, the Working copy the same way."""
    recipe = load_parsed(conn, recipe_id, role)
    assert recipe is not None
    content_id = _content_id(conn, recipe_id, role)
    row = conn.execute(
        "select category_id from recipe_contents where id = %s", (content_id,)
    ).fetchone()
    assert row is not None
    return {
        # Not Review's aids (suggestions for unused lines, conversions reviewed, cleared flags,
        # estimates still to check):
        # not the Recipe.
        "recipe": {
            k: v
            for k, v in recipe.items()
            if k not in ("pasted_text", "unused_lines", "conversions_reviewed", "cleared_mentions", "estimates")
        },
        "category_id": row[0],
        "revisions": {
            level: asdict(revision) for level, revision in load_revisions(conn, recipe_id, role).items()
        },
        "scales": _plain({f: asdict(s) for f, s in load_scales(conn, recipe_id, role).items()}),
        "overrides": _plain({f: asdict(o) for f, o in load_overrides(conn, recipe_id, role).items()}),
        # Both file names, or None: a Recipe can be published without a photo. Replaced photos'
        # files are never deleted, so a Version's photo can always be shown again.
        "photo": live_photo(conn, recipe_id) if role == LIVE else working_copy_photo(conn, recipe_id),
    }


def _canonical(content: dict[str, Any]) -> Any:
    """A Version's content with its row ids ("g12", "i40", "e7") renamed by position, so two
    copies of the same Recipe compare equal: pending changes are a copy of the live content, with
    new ids (pending.py). References keep their numbers. The technique spans stored with a
    Version later (techniques.py) aren't part of what was published."""
    content = {k: v for k, v in content.items() if k != "techniques"}
    recipe = content.get("recipe", {})
    names: dict[str, str] = {}
    for n, item in enumerate(recipe.get("equipment", []), 1):
        names[item["id"]] = f"e#{n}"
    lines = 0
    for n, group in enumerate(recipe.get("groups", []), 1):
        names[group["id"]] = f"g#{n}"
        for line in group["lines"]:
            lines += 1
            names[line["id"]] = f"i#{lines}"

    def rename(value: Any) -> Any:
        if isinstance(value, dict):
            return {names.get(k, k): rename(v) for k, v in value.items()}
        if isinstance(value, list):
            return [rename(v) for v in value]
        if isinstance(value, str):
            return names.get(value, value)
        return value

    # Through JSON, as jsonb stores it: tuples become lists, float keys text.
    return rename(json.loads(json.dumps(content)))


def _save_version(conn: Conn, recipe_id: int, by: str) -> int | None:
    """Version N for the content now live, unless it is the same as the latest Version (a
    Publish that changed nothing). Returns its number, or None."""
    content = snapshot(conn, recipe_id)
    latest = conn.execute(
        "select content from recipe_versions where recipe_id = %s order by number desc limit 1",
        (recipe_id,),
    ).fetchone()
    if latest is not None and _canonical(latest[0]) == _canonical(content):
        return None
    row = conn.execute(
        "insert into recipe_versions (recipe_id, number, content, published_by)"
        " select %s, coalesce(max(number), 0) + 1, %s, %s from recipe_versions where recipe_id = %s"
        " returning number",
        (recipe_id, Jsonb(content), by, recipe_id),
    ).fetchone()
    assert row is not None
    number: int = row[0]
    return number


def publish(conn: Conn, recipe_id: int, *, republish: bool = False, by: str | None = None) -> Published:
    """Publish a draft Recipe, or a published Recipe's pending changes (see the module's
    docstring); with `republish`, also an unpublished Recipe's pending changes, which the recipe
    list's Republish chose (recipe_states.py). `by` is who publishes (the Recipe's Author when
    None), recorded on its Version. Raises PublishRefused, with nothing changed, when it can't
    go live, as when the Admin locked it and `by` isn't the Admin (spec §17)."""
    row = conn.execute(
        "select state::text, author_id::text from recipes where id = %s for update", (recipe_id,)
    ).fetchone()
    if row is None:
        raise PublishRefused(404, "No such recipe.")
    state, author_id = row
    if locked_for(conn, recipe_id, by):
        raise PublishRefused(409, LOCKED)
    if state == "unpublished" and not republish:
        # Republishing, with or without the pending changes, is the recipe list's (spec §7).
        raise PublishRefused(409, "This Recipe is unpublished: republish it first.")
    if state not in ("draft", "published", "unpublished"):
        raise PublishRefused(409, "Only a draft Recipe or pending changes can be published.")
    if republish and state != "unpublished":
        # A draft reaches published only by its own Publish, after Review; a Recipe republished
        # meanwhile (what was last live) keeps its changes pending.
        raise PublishRefused(409, "Only an unpublished Recipe can be republished.")
    # Held until commit: a Review edit waits, so what is checked is what goes live.
    held = conn.execute(
        "select id from recipe_contents where recipe_id = %s and role = 'working_copy' for update",
        (recipe_id,),
    ).fetchone()
    if held is None and state in ("published", "unpublished"):
        raise PublishRefused(409, "There are no pending changes to publish.")
    recipe = load_parsed(conn, recipe_id)
    if recipe is None or not has_content(recipe):
        raise PublishRefused(409, "Process the recipe first.")
    reasons = blockers(conn, recipe_id, recipe)
    if reasons:
        raise PublishRefused(409, "Fix these before publishing.", reasons)

    content_id = _content_id(conn, recipe_id, WORKING_COPY)
    _add_proposed_items(conn, content_id)
    recompute_scales(conn, recipe_id)
    # The content it replaces: a published Recipe's, or that of one published before and
    # unarchived to draft. Its Version keeps a copy.
    conn.execute("delete from recipe_contents where recipe_id = %s and role = 'live'", (recipe_id,))
    conn.execute(
        "update recipe_contents set role = 'live', pasted_text = null, updated_at = now()"
        " where id = %s",
        (content_id,),
    )
    published = conn.execute(
        "update recipes r set state = 'published', title = c.title, category_id = c.category_id,"
        " first_published_at = coalesce(r.first_published_at, now()), admin_changed_at = null"
        " from recipe_contents c where c.id = %s and r.id = %s"
        " returning r.slug, r.first_published_at",
        (content_id, recipe_id),
    ).fetchone()
    assert published is not None
    return Published(published[0], published[1], _save_version(conn, recipe_id, by or author_id))
