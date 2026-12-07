"""Publish (spec §6 Photo & publish, §3 Recipe and Milestones): a reviewed draft Recipe goes
live for Readers.

`publish` refuses while anything blocks it (`blockers`): a Must fix item, or a Revision that
isn't written, is still being written, fails its checks or was written before the latest
Hobbyist edits ("Nothing goes live unless every Revision matches the Hobbyist version and passes
its checks"). Otherwise, in the caller's transaction:

1. A proposed Category and proposed Equipment items join their lists, and the scales are
   recomputed (a proposed item had no scale row until it was on the list).
2. The Working copy becomes the live content, the content Readers see (`working_copy.LIVE`); no
   rows are copied, so its References, Revisions and scales keep their ids.
3. The Recipe is published: `state`, its title and Category, and `first_published_at`, set once
   (which also locks the slug, see review.py).
4. Milestone N is saved: the whole Recipe as it went live, with its number and date.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from recipes_api.parse_checks import ParsedRecipe, review_issues
from recipes_api.photos import live_photo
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
    milestone: int


def revision_blockers(
    recipe: ParsedRecipe, revisions: dict[str, Revision], stage_states: dict[str, str]
) -> list[str]:
    """Why the Revisions can't go live yet: one reason per level, or none."""
    reasons = []
    current = hobbyist_hash(recipe["method"])
    for level in LEVELS:
        name = NAMES[level]
        state = stage_states.get(level)
        revision = revisions.get(level)
        if state in ("waiting", "running"):
            reasons.append(f"The {name} version is still being written")
        elif revision is None:
            reasons.append(f"The {name} version hasn't been written")
        elif state == "failed":
            reasons.append(f"The {name} version needs a rewrite: its last run failed")
        elif revision.hobbyist_hash != current:
            reasons.append(f"The {name} version was written before your latest step edits")
        else:
            new = {r["id"]: r["kind"] for r in revision.new_refs}
            failing = failures(check_revision(level, revision.method, recipe["method"], new))
            if failing:
                checks = ", ".join(n.replace("_", " ") for n in failing)
                reasons.append(f"The {name} version fails its checks ({checks})")
    return reasons


def blockers(conn: Conn, recipe_id: int, recipe: ParsedRecipe) -> list[str]:
    """Everything that blocks a Publish of the Working copy: Processing or the weight lookups
    still filling it in, Must fix items, then Revisions."""
    stage_states = {s.stage: s.state for s in stages(conn, recipe_id)}
    running = [
        f"{name} {'is' if stage == 'processing' else 'are'} still running"
        for stage, name in (("processing", "Processing"), ("weight_lookups", "The weight lookups"))
        if stage_states.get(stage) in ("waiting", "running")
    ]
    must_fix = [issue.text for issue in review_issues(recipe) if issue.tier == "must_fix"]
    return running + must_fix + revision_blockers(recipe, load_revisions(conn, recipe_id), stage_states)


def _list_id(conn: Conn, table: str, name: str, extra: dict[str, Any]) -> int:
    """The id of `name` on the Category or Equipment list (case doesn't matter), adding it if
    it isn't there."""
    found = conn.execute(
        f"select id from {table} where lower(name) = lower(%s)",  # noqa: S608 (our own name)
        (name,),
    ).fetchone()
    if found is not None:
        existing: int = found[0]
        return existing
    columns = ", ".join(["name", *extra])
    marks = ", ".join(["%s"] * (1 + len(extra)))
    row = conn.execute(
        f"insert into {table} ({columns}) values ({marks}) returning id",  # noqa: S608
        (name, *extra.values()),
    ).fetchone()
    assert row is not None
    added: int = row[0]
    return added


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


def snapshot(conn: Conn, recipe_id: int) -> dict[str, Any]:
    """The live Recipe, whole, as a Milestone keeps it (spec §3): the Hobbyist content, both
    Revisions, every scale and override, the Equipment, the photo and the Category by id."""
    recipe = load_parsed(conn, recipe_id, LIVE)
    assert recipe is not None
    content_id = _content_id(conn, recipe_id, LIVE)
    row = conn.execute(
        "select category_id from recipe_contents where id = %s", (content_id,)
    ).fetchone()
    assert row is not None
    return {
        "recipe": {k: v for k, v in recipe.items() if k != "pasted_text"},
        "category_id": row[0],
        "revisions": {
            level: asdict(revision) for level, revision in load_revisions(conn, recipe_id, LIVE).items()
        },
        "scales": _plain({f: asdict(s) for f, s in load_scales(conn, recipe_id, LIVE).items()}),
        "overrides": _plain({f: asdict(o) for f, o in load_overrides(conn, recipe_id, LIVE).items()}),
        # Both file names, or None: a Recipe can be published without a photo. Replaced photos'
        # files are never deleted, so a Milestone's photo can always be shown again.
        "photo": live_photo(conn, recipe_id),
    }


def publish(conn: Conn, recipe_id: int) -> Published:
    """Publish a draft Recipe (see the module's docstring). Raises PublishRefused, with nothing
    changed, when it can't go live."""
    row = conn.execute(
        "select state::text from recipes where id = %s for update", (recipe_id,)
    ).fetchone()
    if row is None:
        raise PublishRefused(404, "No such recipe.")
    if row[0] != "draft":
        raise PublishRefused(409, "Only a draft Recipe can be published.")
    # Held until commit: a Review edit waits, so what is checked is what goes live.
    conn.execute(
        "select id from recipe_contents where recipe_id = %s and role = 'working_copy' for update",
        (recipe_id,),
    )
    recipe = load_parsed(conn, recipe_id)
    if recipe is None or not has_content(recipe):
        raise PublishRefused(409, "Process the recipe first.")
    reasons = blockers(conn, recipe_id, recipe)
    if reasons:
        raise PublishRefused(409, "Fix these before publishing.", reasons)

    content_id = _content_id(conn, recipe_id, WORKING_COPY)
    _add_proposed_items(conn, content_id)
    recompute_scales(conn, recipe_id)
    # A Recipe published before and unarchived to draft still has its old live content; its
    # Milestone keeps a copy.
    conn.execute("delete from recipe_contents where recipe_id = %s and role = 'live'", (recipe_id,))
    conn.execute(
        "update recipe_contents set role = 'live', pasted_text = null, updated_at = now()"
        " where id = %s",
        (content_id,),
    )
    published = conn.execute(
        "update recipes r set state = 'published', title = c.title, category_id = c.category_id,"
        " first_published_at = coalesce(r.first_published_at, now())"
        " from recipe_contents c where c.id = %s and r.id = %s"
        " returning r.slug, r.first_published_at",
        (content_id, recipe_id),
    ).fetchone()
    assert published is not None
    number = conn.execute(
        "insert into recipe_milestones (recipe_id, number, content)"
        " select %s, coalesce(max(number), 0) + 1, %s from recipe_milestones where recipe_id = %s"
        " returning number",
        (recipe_id, Jsonb(snapshot(conn, recipe_id)), recipe_id),
    ).fetchone()
    assert number is not None
    return Published(published[0], published[1], number[0])
