"""A Recipe's Working copy in the normalized tables (spec §3), and its Publishing stages.

- `create_from_paste` starts a new draft Recipe from the Author's text: the Recipe, an empty
  Working copy holding the text, and its Processing stage, `waiting`.
- `save_parsed` stores Processing's result in the Working copy (replacing anything there).
- `load_parsed` reads it back in the same shape Processing returns (`parse_checks.ParsedRecipe`),
  so the parse checks and the Review issues run on stored Recipes too. Ids become "g<id>",
  "i<id>", "e<id>" from the tables; References keep their "r<N>" numbers.

Stage rows move waiting → running → done or failed, and failed → waiting on Retry. A running
stage with no update for 60 s is marked failed (stuck), and at startup every unfinished one is
marked failed (interrupted). Functions take a connection and run in the caller's transaction.
"""

import re
import secrets
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from recipes_api.parse_checks import ParsedRecipe, lines_of, suggested_text
from recipes_api.recipe_model import (
    BasePan,
    Equipment,
    Group,
    Line,
    Lists,
    Measure,
    Recipe,
    Reference,
    Step,
    Suggestion,
    by_name,
    join_missing,
    normalize,
    split_missing,
)

Conn = psycopg.Connection[Any]

PLACEHOLDER_TITLE = "New recipe"
WORKING_COPY = "working_copy"
# What Readers see: a Publish makes the Working copy the live content (publish.py).
LIVE = "live"
HOBBYIST = "hobbyist"
PROCESSING = "processing"
WEIGHT_LOOKUPS = "weight_lookups"


# ---------- creating a draft from pasted text ----------


def create_from_paste(conn: Conn, pasted_text: str, author_id: str) -> int:
    """A new draft Recipe of `author_id`'s whose Working copy holds `pasted_text`, with its
    Processing stage waiting. Returns the Recipe's id. Its title and slug are placeholders until
    Processing."""
    row = conn.execute(
        "insert into recipes (title, slug, author_id) values (%s, %s, %s) returning id",
        (PLACEHOLDER_TITLE, f"new-recipe-{secrets.token_hex(4)}", author_id),
    ).fetchone()
    assert row is not None
    recipe_id: int = row[0]
    conn.execute(
        "insert into recipe_contents (recipe_id, role, pasted_text, title)"
        " values (%s, 'working_copy', %s, %s)",
        (recipe_id, pasted_text, PLACEHOLDER_TITLE),
    )
    conn.execute(
        "insert into publishing_stages (recipe_id, stage) values (%s, 'processing')", (recipe_id,)
    )
    return recipe_id


def pasted_text(conn: Conn, recipe_id: int) -> str:
    row = conn.execute(
        "select pasted_text from recipe_contents where recipe_id = %s and role = 'working_copy'",
        (recipe_id,),
    ).fetchone()
    if row is None or row[0] is None:
        raise LookupError(f"Recipe {recipe_id} has no pasted text")
    text: str = row[0]
    return text


def category_names(conn: Conn) -> list[str]:
    return [r[0] for r in conn.execute("select name from categories order by lower(name)")]


# ---------- Publishing stages ----------


@dataclass(frozen=True)
class Stage:
    stage: str
    state: str
    started_at: datetime | None
    last_progress_at: datetime | None
    finished_at: datetime | None
    progress: str
    error: str | None
    failed_checks: list[str]


def stages(conn: Conn, recipe_id: int) -> list[Stage]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "select stage::text, state::text, started_at, last_progress_at, finished_at,"
            " progress, error, failed_checks from publishing_stages"
            " where recipe_id = %s order by stage",
            (recipe_id,),
        )
        return [Stage(**row) for row in cur.fetchall()]


# A `running` stage with no update for this long is stuck (spec §6, Failures): it is marked
# failed, and the restart wait stops counting it.
STUCK_SECONDS = 60
STUCK = "This step stopped answering. Retry it."
INTERRUPTED = "This step was interrupted by a server restart. Retry it."


class Superseded(Exception):
    """The stage row is no longer this run's: it was marked stuck or interrupted, or retried."""


def stage_running(conn: Conn, recipe_id: int, stage: str = PROCESSING) -> datetime:
    """Move a waiting stage to running. Returns its `started_at`, which names this run: every
    later write of the run is conditional on it, so a run that was marked stuck (and maybe
    retried) can't overwrite what came after. Raises Superseded if the stage isn't waiting."""
    row = conn.execute(
        "update publishing_stages set state = 'running', started_at = clock_timestamp(),"
        " last_progress_at = clock_timestamp(), finished_at = null, progress = '', error = null,"
        " failed_checks = '{}', updated_at = now()"
        " where recipe_id = %s and stage = %s and state = 'waiting' returning started_at",
        (recipe_id, stage),
    ).fetchone()
    if row is None:
        raise Superseded()
    started_at: datetime = row[0]
    return started_at


def stage_queue(conn: Conn, recipe_id: int, stage: str) -> None:
    """Put a stage at waiting, adding its row if it has none: the weight lookups, each time
    Processing finishes (a retried Processing queues them again)."""
    conn.execute(
        "insert into publishing_stages (recipe_id, stage) values (%s, %s)"
        " on conflict (recipe_id, stage) do update set state = 'waiting', error = null,"
        " finished_at = null, progress = '', failed_checks = '{}', updated_at = now()",
        (recipe_id, stage),
    )


def _this_run(cursor: psycopg.Cursor[Any]) -> None:
    if cursor.rowcount == 0:
        raise Superseded()


def stage_progress(
    conn: Conn, recipe_id: int, run: datetime, progress: str, stage: str = PROCESSING
) -> None:
    _this_run(
        conn.execute(
            "update publishing_stages set progress = %s, last_progress_at = clock_timestamp(),"
            " updated_at = now() where recipe_id = %s and stage = %s and state = 'running'"
            " and started_at = %s",
            (progress, recipe_id, stage, run),
        )
    )


def stage_done(
    conn: Conn, recipe_id: int, run: datetime, failed_checks: list[str], stage: str = PROCESSING
) -> None:
    _this_run(
        conn.execute(
            "update publishing_stages set state = 'done', finished_at = now(), failed_checks = %s,"
            " updated_at = now() where recipe_id = %s and stage = %s and state = 'running'"
            " and started_at = %s",
            (failed_checks, recipe_id, stage, run),
        )
    )


def stage_failed(
    conn: Conn, recipe_id: int, run: datetime | None, error: str, stage: str = PROCESSING
) -> None:
    """Fail this run of the stage; with `run` None, fail it while still waiting (a run that
    never got to start)."""
    _this_run(
        conn.execute(
            "update publishing_stages set state = 'failed', finished_at = now(), error = %s,"
            " updated_at = now() where recipe_id = %s and stage = %s"
            " and (state = 'running' and started_at = %s"
            "      or %s::timestamptz is null and state = 'waiting')",
            (error, recipe_id, stage, run, run),
        )
    )


def stage_retry(conn: Conn, recipe_id: int, stage: str) -> bool:
    """Put a failed stage back to waiting, for Retry. False if it isn't failed. The Working copy
    is untouched, so finished work is kept."""
    cursor = conn.execute(
        "update publishing_stages set state = 'waiting', error = null, finished_at = null,"
        " progress = '', updated_at = now()"
        " where recipe_id = %s and stage = %s and state = 'failed'",
        (recipe_id, stage),
    )
    return cursor.rowcount > 0


def fail_stuck_stages(conn: Conn, recipe_id: int | None = None) -> int:
    """Mark `running` stages with no update for STUCK_SECONDS failed (one Recipe's, or all).
    Returns how many."""
    cursor = conn.execute(
        "update publishing_stages set state = 'failed', finished_at = now(), error = %s,"
        " updated_at = now() where state = 'running'"
        " and coalesce(last_progress_at, started_at, updated_at)"
        "     < clock_timestamp() - make_interval(secs => %s)"
        " and (%s::bigint is null or recipe_id = %s)",
        (STUCK, STUCK_SECONDS, recipe_id, recipe_id),
    )
    return cursor.rowcount


def interrupt_unfinished_stages(conn: Conn) -> int:
    """At startup (spec §6): every `running` stage is marked interrupted. So is every `waiting`
    one, whose queued task went with the old process. Returns how many."""
    cursor = conn.execute(
        "update publishing_stages set state = 'failed', finished_at = now(), error = %s,"
        " updated_at = now() where state in ('waiting', 'running')",
        (INTERRUPTED,),
    )
    return cursor.rowcount


def active_stage_count(conn: Conn) -> int:
    """Stages a restart should wait for (spec §6, §14 deploy step 3): running ones that aren't
    stuck, and waiting ones queued in the last STUCK_SECONDS. The one check both restart paths
    use (ops/restart.sh, through `python -m recipes_api.stage_check`)."""
    row = conn.execute(
        "select count(*) from publishing_stages where"
        " (state = 'running' and coalesce(last_progress_at, started_at, updated_at)"
        "     >= clock_timestamp() - make_interval(secs => %s))"
        " or (state = 'waiting' and updated_at >= clock_timestamp() - make_interval(secs => %s))",
        (STUCK_SECONDS, STUCK_SECONDS),
    ).fetchone()
    assert row is not None
    count: int = row[0]
    return count


# ---------- saving Processing's result ----------


def slugify(title: str) -> str:
    """"Pão de Queijo" → "pao-de-queijo"."""
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-") or "recipe"


# Paths under /recipes that aren't Recipes: the Admin area, FastAPI, the built assets, the share
# pictures and the demo and join pages. A Recipe at one of them could never be opened.
RESERVED_SLUGS = frozenset({"admin", "api", "assets", "demo", "join", "kitchen", "share"})


def free_slug(conn: Conn, base: str, recipe_id: int) -> str:
    """`base`, or `base-2`, `base-3`… when another Recipe, in any state, has it (or the site
    keeps it)."""
    taken = RESERVED_SLUGS | {
        r[0]
        for r in conn.execute(
            "select slug from recipes where id <> %s and (slug = %s or slug like %s)",
            (recipe_id, base, f"{base}-%"),
        )
    }
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def _content_id(conn: Conn, recipe_id: int, role: str = WORKING_COPY) -> int:
    """The id of the Recipe's content row in `role`: its Working copy, or its live content."""
    row = conn.execute(
        "select id from recipe_contents where recipe_id = %s and role = %s",
        (recipe_id, role),
    ).fetchone()
    if row is None:
        raise LookupError(f"Recipe {recipe_id} has no {role} content")
    content_id: int = row[0]
    return content_id


def _one(conn: Conn, sql: str, params: tuple[Any, ...]) -> int:
    row = conn.execute(sql, params).fetchone()
    assert row is not None
    value: int = row[0]
    return value


def category_list(conn: Conn) -> list[dict[str, Any]]:
    return [
        {"id": id_, "name": name}
        for id_, name in conn.execute("select id, name from categories order by lower(name)")
    ]


def equipment_list(conn: Conn) -> list[dict[str, Any]]:
    return [
        {"id": id_, "name": name, "type": type_, "sizes": sizes}
        for id_, name, type_, sizes in conn.execute(
            "select id, name, type::text, standard_sizes from equipment order by id"
        )
    ]


def lists(conn: Conn) -> Lists:
    """The Category and Equipment lists, as Review shows them."""
    categories, equipment = rows_batch(
        conn,
        [
            "select id, name from categories order by lower(name)",
            "select id, name, type::text as type, standard_sizes as sizes from equipment order by id",
        ],
        (),
    )
    return {"categories": categories, "equipment": equipment}


def save_parsed(conn: Conn, recipe_id: int, parsed: ParsedRecipe) -> None:
    """Store Processing's result as the Recipe's Working copy, replacing what was there. The
    draft Recipe takes its title and a free slug from it. `parsed` must pass the structural
    parse checks (`parse_checks.is_storable`); a stored or snapshot Recipe may be saved too."""
    content_id = _content_id(conn, recipe_id)
    tables = ("method_revisions", "recipe_references", "method_steps", "ingredient_groups", "recipe_equipment")
    _send(conn, [(f"delete from {table} where content_id = %s", (content_id,)) for table in tables])  # noqa: S608

    the_lists = lists(conn)
    recipe = normalize(parsed, the_lists)
    if "estimates" in parsed:
        # A new paste keeps the Author's own times over Processing's estimates.
        had = conn.execute(
            "select active_minutes, total_minutes from recipe_contents where id = %s", (content_id,)
        ).fetchone() or (None, None)
        for field, key, value in (("active_time", "active_minutes", had[0]), ("total_time", "total_minutes", had[1])):
            if value is not None:
                recipe[key] = _num(value)  # type: ignore[literal-required]
                recipe["estimates"].pop(field, None)
    _update_content(conn, content_id, recipe, the_lists)
    slug = free_slug(conn, slugify(recipe["title"]), recipe_id)
    updates: list[Statement] = [
        ("update recipe_contents set conversions_reviewed = false where id = %s", (content_id,)),
        (
            "update recipes set title = %s, slug = %s where id = %s and state = 'draft'",
            (recipe["title"], slug, recipe_id),
        ),
    ]
    # The active and total times are the Author's (Review), never Processing's: a Processing
    # result has none, so a new paste keeps the times already there. A Milestone restore brings
    # back its own.
    if "total_minutes" in parsed or "active_minutes" in parsed:
        updates.append(
            (
                "update recipe_contents set active_minutes = %s, total_minutes = %s where id = %s",
                (recipe["active_minutes"], recipe["total_minutes"], content_id),
            )
        )
    _send(conn, updates)

    # Inserted a level at a time, each level in one round trip: a row's parent ids come first.
    items, groups_in, method = recipe["equipment"], recipe["groups"], recipe["method"]
    moved = {m["step_number"]: m["source_text"] for m in recipe["moved_actions"]}
    first = _send_returning(
        conn,
        [
            *(_equipment_insert(content_id, p, item, recipe["base_pan"], the_lists) for p, item in enumerate(items, 1)),
            *(_group_insert(content_id, p, group) for p, group in enumerate(groups_in, 1)),
            *(_step_insert(content_id, p, step, moved.get(p)) for p, step in enumerate(method, 1)),
        ],
    )
    equipment = {item["id"]: id_ for item, id_ in zip(items, first, strict=False)}
    groups = {g["id"]: id_ for g, id_ in zip(groups_in, first[len(items) :], strict=False)}
    step_ids = first[len(items) + len(groups_in) :]

    all_lines = [(groups[g["id"]], p, line) for g in groups_in for p, line in enumerate(g["lines"], 1)]
    line_ids = _send_returning(conn, [_line_insert(group_id, p, line) for group_id, p, line in all_lines])
    lines = {line["id"]: id_ for (_, _, line), id_ in zip(all_lines, line_ids, strict=True)}

    ids = {**lines, **groups, **equipment}
    _send(
        conn,
        [
            *(
                _measure_insert(lines[line["id"]], m, line["primary"])
                for _, _, line in all_lines
                for m in line["measures"]
            ),
            *(st for step_id, step in zip(step_ids, method, strict=True) for st in _substep_inserts(step_id, step["substeps"])),
            *(_suggestion_update(lines[s["line_id"]], recipe, s) for s in recipe["unused_lines"]),
            *(_reference_insert(content_id, ref, ids) for ref in recipe["refs"]),
        ],
    )


def write_changes(conn: Conn, content_id: int, before: Recipe, after: Recipe, the_lists: Lists) -> None:
    """Store a Review edit: `after` is `before` (as `load_parsed` read it) with one edit made
    (`edits.apply_edit`). Only what changed is written, in place, so every row keeps its id: a
    weight lookup still running finds its line, and a measure it stored meanwhile stays."""
    _update_content(conn, content_id, after, the_lists)
    conn.execute(
        "update recipe_contents set active_minutes = %s, total_minutes = %s,"
        " conversions_reviewed = %s where id = %s",
        (after["active_minutes"], after["total_minutes"], after["conversions_reviewed"], content_id),
    )

    # References that went: their rows first, so nothing points at what goes next.
    after_refs = {r["id"]: r for r in after["refs"]}
    for ref in before["refs"]:
        if ref["id"] not in after_refs:
            conn.execute(
                "delete from recipe_references where content_id = %s and ref_number = %s"
                " and added_by_level is null",
                (content_id, int(ref["id"][1:])),
            )

    ids = _write_equipment(conn, content_id, before, after, the_lists)
    _write_groups(conn, before, after)
    _write_steps(conn, content_id, before, after)

    before_refs = {r["id"]: r for r in before["refs"]}
    for ref in after["refs"]:
        if ref["id"] not in before_refs:
            _insert_reference(conn, content_id, ref, ids)
        elif ref != before_refs[ref["id"]]:
            conn.execute(
                "update recipe_references set ingredient_line_id = %s, ingredient_group_id = %s,"
                " recipe_equipment_id = %s, fraction = %s, min = %s, max = %s, unit = %s,"
                " convection = %s where content_id = %s and ref_number = %s and added_by_level is null",
                (*_ref_values(ref, ids), content_id, int(ref["id"][1:])),
            )

    kept = {s["line_id"] for s in after["unused_lines"]}
    lines = {x["id"] for g in after["groups"] for x in g["lines"]}
    for s in before["unused_lines"]:
        if s["line_id"] not in kept and s["line_id"] in lines:
            _set_suggestion(conn, _row_id(s["line_id"]), after, None)


def _row_id(model_id: str) -> int:
    return int(model_id[1:])


class _Ids(dict[str, int]):
    """Rows by model id: "e12" is row 12, and so on, besides the ones just inserted."""

    def __missing__(self, key: str) -> int:
        return _row_id(key)


def _write_equipment(conn: Conn, content_id: int, before: Recipe, after: Recipe, the_lists: Lists) -> _Ids:
    ids = _Ids()
    after_items = {e["id"]: e for e in after["equipment"]}
    for item in before["equipment"]:
        if item["id"] not in after_items:
            conn.execute("delete from recipe_equipment where id = %s", (_row_id(item["id"]),))
    base, was = after["base_pan"], before["base_pan"]
    if base != was and was["equipment_id"] != "none":
        # One Base pan per Working copy: the old one stops being it first.
        conn.execute(
            "update recipe_equipment set is_base_pan = false, base_pan_added_words = '' where id = %s",
            (_row_id(was["equipment_id"]),),
        )
    before_items = {e["id"]: e for e in before["equipment"]}
    for item in after["equipment"]:
        if item["id"] not in before_items:
            position = _one(
                conn,
                "select coalesce(max(position), 0) + 1 from recipe_equipment where content_id = %s",
                (content_id,),
            )
            ids[item["id"]] = _insert_equipment(conn, content_id, position, item, base, the_lists)
        elif item != before_items[item["id"]]:
            old = before_items[item["id"]]
            changed = {key for key in item.keys() | old.keys() if item.get(key) != old.get(key)}
            # Resizing is the only edit to an item already there; anything else would be lost.
            assert changed == {"size"}, f"Equipment {item['id']} changed {sorted(changed)}, not only its size"
            conn.execute(
                "update recipe_equipment set size = %s where id = %s", (item["size"], _row_id(item["id"]))
            )
    if base != was and base["equipment_id"] != "none":
        conn.execute(
            "update recipe_equipment set is_base_pan = true, base_pan_added_words = %s where id = %s",
            (base["added_words"], ids[base["equipment_id"]]),
        )
    return ids


def _write_groups(conn: Conn, before: Recipe, after: Recipe) -> None:
    """Lines and groups are updated in place or deleted: no edit adds one."""
    after_groups = {g["id"] for g in after["groups"]}
    after_lines = {x["id"]: x for g in after["groups"] for x in g["lines"]}
    for group in before["groups"]:
        for line in group["lines"]:
            if line["id"] not in after_lines:
                conn.execute("delete from ingredient_lines where id = %s", (_row_id(line["id"]),))
                continue
            new = after_lines[line["id"]]
            if new != line:
                _update_line(conn, line, new)
        if group["id"] not in after_groups:
            conn.execute("delete from ingredient_groups where id = %s", (_row_id(group["id"]),))


def _update_line(conn: Conn, old: Line, new: Line) -> None:
    line_id = _row_id(new["id"])
    conn.execute(
        "update ingredient_lines set item = %s, item_plural = %s, brand = %s, prep_note = %s,"
        " substitution_note = %s, no_measure_phrase = %s, optional = %s, liquid = %s where id = %s",
        (
            new["item"],
            new["item_plural"],
            new["brand"],
            new["prep_note"],
            new["substitution_note"],
            new["no_measure_phrase"],
            new["optional"],
            new["liquid"],
            line_id,
        ),
    )
    wanted = {m["kind"]: m for m in new["measures"]}
    had = {m["kind"]: m for m in old["measures"]}
    for kind in had:
        if kind not in wanted:
            conn.execute(
                "delete from ingredient_measures where line_id = %s and kind = %s", (line_id, kind)
            )
    for kind, m in wanted.items():
        if m != had.get(kind) or new["primary"] != old["primary"]:
            _write_measure(conn, line_id, m, new["primary"], replace=True)


def _write_steps(conn: Conn, content_id: int, before: Recipe, after: Recipe) -> None:
    """Hobbyist Steps keep their positions: an edit changes a Step's text or Sub-steps."""
    step_ids = dict(
        conn.execute(
            "select position, id from method_steps where content_id = %s and level = 'hobbyist'",
            (content_id,),
        ).fetchall()
    )
    for position, (old, new) in enumerate(zip(before["method"], after["method"], strict=True), 1):
        if new["text"] != old["text"]:
            conn.execute("update method_steps set text = %s where id = %s", (new["text"], step_ids[position]))
        if new["substeps"] != old["substeps"]:
            conn.execute("delete from method_substeps where step_id = %s", (step_ids[position],))
            _insert_substeps(conn, step_ids[position], new["substeps"])


# ---------- writing parts of the model ----------


def _update_content(conn: Conn, content_id: int, recipe: Recipe, the_lists: Lists) -> None:
    """The Working copy's own row: everything but the times, `conversions_reviewed` and the
    Recipe's title. The estimates still to check are written here too."""
    y = recipe["yield"]
    yielded = y["quantity"] > 0
    category = recipe["category"]
    listed = by_name(the_lists["categories"], category["name"]) if category["name"] else None
    unlisted, notes = split_missing(recipe["missing"])
    conn.execute(
        "update recipe_contents set title = %s, headnote = %s, yield_quantity = %s,"
        " yield_unit = %s, yield_unit_plural = %s, yield_kind = %s, category_id = %s,"
        " proposed_category = %s, no_pan = %s, unlisted_equipment = %s, missing_notes = %s,"
        " cleared_mentions = %s, estimates = %s, updated_at = now() where id = %s",
        (
            recipe["title"],
            recipe["headnote"],
            y["quantity"] if yielded else None,
            y["unit"] if yielded else None,
            y["unit_plural"] if yielded else None,
            y["kind"] if yielded else None,
            listed["id"] if listed else None,
            (category["name"] or None) if listed is None else None,
            recipe["base_pan"]["equipment_id"] == "none",
            unlisted,
            notes,
            Jsonb(recipe["cleared_mentions"]),
            Jsonb(recipe["estimates"]),
            content_id,
        ),
    )


Statement = tuple[str, tuple[Any, ...]]


def _send(conn: Conn, statements: Iterable[Statement]) -> None:
    """Run statements that return nothing and don't depend on each other's results, in order,
    in one round trip (pipeline mode)."""
    todo = list(statements)
    if not todo:
        return
    with conn.pipeline():
        for sql, params in todo:
            conn.execute(sql, params)


def _send_returning(conn: Conn, statements: Iterable[Statement]) -> list[int]:
    """Like `_send`, for inserts that each return one id: the ids, in order."""
    cursors = []
    with conn.pipeline():
        for sql, params in statements:
            cur = conn.cursor()
            cur.execute(sql, params)
            cursors.append(cur)
    ids = []
    for cur in cursors:
        row = cur.fetchone()
        assert row is not None
        ids.append(int(row[0]))
        cur.close()
    return ids


def _equipment_insert(
    content_id: int, position: int, item: Equipment, base: BasePan, the_lists: Lists
) -> Statement:
    is_base = item["id"] == base["equipment_id"]
    listed = None if item["new"] else by_name(the_lists["equipment"], item["name"])
    return (
        "insert into recipe_equipment (content_id, equipment_id, proposed_name, proposed_type,"
        " position, size, is_base_pan, base_pan_added_words) values (%s, %s, %s, %s, %s, %s, %s, %s)"
        " returning id",
        (
            content_id,
            listed["id"] if listed else None,
            None if listed else item["name"],
            None if listed else item["type"],
            position,
            item["size"],
            is_base,
            base["added_words"] if is_base else "",
        ),
    )


def _insert_equipment(
    conn: Conn, content_id: int, position: int, item: Equipment, base: BasePan, the_lists: Lists
) -> int:
    return _one(conn, *_equipment_insert(content_id, position, item, base, the_lists))


def _group_insert(content_id: int, position: int, group: Group) -> Statement:
    return (
        "insert into ingredient_groups (content_id, position, name) values (%s, %s, %s) returning id",
        (content_id, position, group["name"]),
    )


def _line_insert(group_id: int, position: int, line: Line) -> Statement:
    return (
        "insert into ingredient_lines (group_id, position, item, item_plural, brand,"
        " prep_note, substitution_note, optional, liquid, no_measure_phrase)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
        (
            group_id,
            position,
            line["item"],
            line["item_plural"],
            line["brand"],
            line["prep_note"],
            line["substitution_note"],
            line["optional"],
            line["liquid"],
            line["no_measure_phrase"],
        ),
    )


def _measure_insert(line_id: int, m: Measure, primary: str, *, replace: bool = False) -> Statement:
    """Insert a line's measure of its kind. With `replace`, it wins over one of that kind a
    weight lookup stored meanwhile; without, the table refuses a second one."""
    return (
        "insert into ingredient_measures (line_id, kind, min, max, unit, unit_plural, is_primary,"
        " source, source_note) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
        + (
            " on conflict (line_id, kind) do update set min = excluded.min, max = excluded.max,"
            " unit = excluded.unit, unit_plural = excluded.unit_plural,"
            " is_primary = excluded.is_primary, source = excluded.source,"
            " source_note = excluded.source_note"
            if replace
            else ""
        ),
        (
            line_id,
            m["kind"],
            m["min"],
            m["max"] if m["max"] > m["min"] else None,
            m["unit"],
            m["unit_plural"],
            m["kind"] == primary,
            m["source"],
            m["source_note"],
        ),
    )


def _write_measure(conn: Conn, line_id: int, m: Measure, primary: str, *, replace: bool = False) -> None:
    conn.execute(*_measure_insert(line_id, m, primary, replace=replace))


def _step_insert(content_id: int, position: int, step: Step, moved: str | None) -> Statement:
    return (
        "insert into method_steps (content_id, level, position, text,"
        " moved_from_ingredient_list) values (%s, 'hobbyist', %s, %s, %s) returning id",
        (content_id, position, step["text"], moved),
    )


def _substep_inserts(step_id: int, substeps: list[str]) -> list[Statement]:
    return [
        ("insert into method_substeps (step_id, position, text) values (%s, %s, %s)", (step_id, position, sub))
        for position, sub in enumerate(substeps, 1)
    ]


def _insert_substeps(conn: Conn, step_id: int, substeps: list[str]) -> None:
    _send(conn, _substep_inserts(step_id, substeps))


def _suggestion_update(line_id: int, recipe: Recipe, s: Suggestion | None) -> Statement:
    """Processing's suggestion for a line no Step uses, kept on the line with the Step text it
    was made for: `load_parsed` offers it until that Step changes. None clears it."""
    stored = None
    if s is not None:
        was = (suggested_text(recipe, s["step_number"], s["substep_number"]) or "").strip()
        stored = Jsonb({**{k: v for k, v in s.items() if k != "line_id"}, "was": was})
    return ("update ingredient_lines set use_suggestion = %s where id = %s", (stored, line_id))


def _set_suggestion(conn: Conn, line_id: int, recipe: Recipe, s: Suggestion | None) -> None:
    conn.execute(*_suggestion_update(line_id, recipe, s))


def _ref_values(ref: Reference, ids: Mapping[str, int]) -> tuple[Any, ...]:
    """A Reference's columns after its kind: target line, group and Equipment, fraction, min,
    max, unit, convection. `ids` maps the model's target ids to rows."""
    kind = ref["kind"]
    has_value = kind not in ("ingredient", "group", "equipment")
    return (
        ids[ref["target"]] if kind == "ingredient" else None,
        ids[ref["target"]] if kind == "group" else None,
        ids[ref["target"]] if kind == "equipment" else None,
        ref["fraction"] if kind == "ingredient" else None,
        ref["min"] if has_value else None,
        ref["max"] if has_value and ref["max"] > ref["min"] else None,
        ref["unit"] if has_value else "",
        (ref["convection"] or None) if kind == "temperature" else None,
    )


def _reference_insert(content_id: int, ref: Reference, ids: Mapping[str, int]) -> Statement:
    return (
        "insert into recipe_references (content_id, ref_number, kind, ingredient_line_id,"
        " ingredient_group_id, recipe_equipment_id, fraction, min, max, unit, convection)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (content_id, int(ref["id"][1:]), ref["kind"], *_ref_values(ref, ids)),
    )


def _insert_reference(conn: Conn, content_id: int, ref: Reference, ids: Mapping[str, int]) -> None:
    conn.execute(*_reference_insert(content_id, ref, ids))


# ---------- looked-up weights and volumes ----------


def add_looked_up_measure(
    conn: Conn, line_id: str, measure: dict[str, Any], source: str | None, note: str
) -> bool:
    """Add a looked-up measure to a stored line ("i<id>", as `load_parsed` names it), never the
    primary one. A measure of that kind already on the line, which the Author wrote or edited,
    is kept: nothing is replaced. Returns whether it was added."""
    added = conn.execute(
        "insert into ingredient_measures (line_id, kind, min, max, unit, unit_plural, is_primary,"
        " source, source_note) values (%s, %s, %s, %s, %s, %s, false, %s, %s)"
        " on conflict (line_id, kind) do nothing returning id",
        (
            int(line_id.removeprefix("i")),
            measure["kind"],
            measure["min"],
            measure["max"] if measure["max"] > measure["min"] else None,
            measure["unit"],
            measure["unit_plural"],
            source,
            note,
        ),
    ).fetchone()
    if added is not None:
        # A new conversion to review: the Check item asking for it comes back.
        conn.execute(
            "update recipe_contents c set conversions_reviewed = false from ingredient_groups g"
            " join ingredient_lines l on l.group_id = g.id where l.id = %s and c.id = g.content_id",
            (int(line_id.removeprefix("i")),),
        )
    return added is not None


# ---------- reading it back ----------


def _num(value: Decimal | None) -> float:
    return 0.0 if value is None else float(value)


def _rows(conn: Conn, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def rows_batch(
    conn: Conn, queries: list[str], params: tuple[Any, ...] | dict[str, Any]
) -> list[list[dict[str, Any]]]:
    """Each query's rows, as `_rows` gives them, all sent in one round trip (pipeline mode):
    for reads that don't depend on each other, each taking the same `params`."""
    cursors = []
    with conn.pipeline():
        for sql in queries:
            cur = conn.cursor(row_factory=dict_row)
            cur.execute(sql, params)
            cursors.append(cur)
    try:
        return [cur.fetchall() for cur in cursors]
    finally:
        for cur in cursors:
            cur.close()


def load_parsed(conn: Conn, recipe_id: int, role: str = WORKING_COPY) -> Recipe | None:
    """The Working copy in Processing's shape, or None if the Recipe has none (with `role`
    LIVE, the live content instead, the same way). Equipment items
    also carry their `type` and whether they are `new` (proposed for the list during Review),
    and the content its `pasted_text`."""
    contents = _rows(
        conn,
        "select c.*, cat.name as category_name from recipe_contents c"
        " left join categories cat on cat.id = c.category_id"
        " where c.recipe_id = %s and c.role = %s",
        (recipe_id, role),
    )
    if not contents:
        return None
    c = contents[0]
    cid = c["id"]

    # One round trip for the rest: they all hang off the content row.
    equipment, groups, lines, measures, steps, substeps, refs = rows_batch(
        conn,
        [
            "select re.*, coalesce(e.name, re.proposed_name) as name,"
            " coalesce(e.type, re.proposed_type)::text as type from recipe_equipment re"
            " left join equipment e on e.id = re.equipment_id where re.content_id = %s"
            " order by position",
            "select * from ingredient_groups where content_id = %s order by position",
            "select l.* from ingredient_lines l join ingredient_groups g on g.id = l.group_id"
            " where g.content_id = %s order by l.position",
            "select m.* from ingredient_measures m join ingredient_lines l on l.id = m.line_id"
            " join ingredient_groups g on g.id = l.group_id where g.content_id = %s"
            " order by array_position(array['weight','volume','count']::measure_kind[], m.kind)",
            "select * from method_steps where content_id = %s and level = 'hobbyist' order by position",
            "select s.* from method_substeps s join method_steps m on m.id = s.step_id"
            " where m.content_id = %s and m.level = 'hobbyist' order by s.position",
            # Beginner's own new References belong to its Revision (revision_store.py), not Hobbyist.
            "select * from recipe_references where content_id = %s and added_by_level is null"
            " order by ref_number",
        ],
        (cid,),
    )
    base = next((e for e in equipment if e["is_base_pan"]), None)
    def measure(m: dict[str, Any]) -> Measure:
        return {
            "kind": m["kind"],
            "min": _num(m["min"]),
            "max": _num(m["max"] if m["max"] is not None else m["min"]),
            "unit": m["unit"],
            "unit_plural": m["unit_plural"],
            "source": m["source"],
            "source_note": m["source_note"],
        }

    def line(row: dict[str, Any]) -> Line:
        own = [m for m in measures if m["line_id"] == row["id"]]
        primary = next((m["kind"] for m in own if m["is_primary"]), "none")
        return {
            "id": f"i{row['id']}",
            "item": row["item"],
            "item_plural": row["item_plural"],
            "brand": row["brand"],
            "prep_note": row["prep_note"],
            "substitution_note": row["substitution_note"],
            "optional": row["optional"],
            "liquid": row["liquid"],
            "no_measure_phrase": row["no_measure_phrase"],
            "primary": primary,
            "measures": [measure(m) for m in own],
        }

    def target(ref: dict[str, Any]) -> str:
        if ref["ingredient_line_id"] is not None:
            return f"i{ref['ingredient_line_id']}"
        if ref["ingredient_group_id"] is not None:
            return f"g{ref['ingredient_group_id']}"
        if ref["recipe_equipment_id"] is not None:
            return f"e{ref['recipe_equipment_id']}"
        return ""

    method: list[Step] = [
        {"text": s["text"], "substeps": [x["text"] for x in substeps if x["step_id"] == s["id"]]}
        for s in steps
    ]
    recipe: Recipe = {
        "title": c["title"],
        "headnote": c["headnote"],
        "yield": {
            "quantity": _num(c["yield_quantity"]),
            "unit": c["yield_unit"] or "",
            "unit_plural": c["yield_unit_plural"] or "",
            "kind": c["yield_kind"] or "pieces",
        },
        "category": {
            "name": c["category_name"] or c["proposed_category"] or "",
            "is_new": c["category_id"] is None and c["proposed_category"] is not None,
        },
        # The Author's, in minutes; None until they fill them in.
        "active_minutes": None if c["active_minutes"] is None else _num(c["active_minutes"]),
        "total_minutes": None if c["total_minutes"] is None else _num(c["total_minutes"]),
        # Whether the Author accepted the looked-up conversions (Review's one Check item).
        "conversions_reviewed": c["conversions_reviewed"],
        "estimates": dict(c["estimates"] or {}),
        "equipment": [
            {
                "id": f"e{e['id']}",
                "name": e["name"],
                "size": e["size"],
                "type": e["type"],
                "new": e["equipment_id"] is None,
            }
            for e in equipment
        ],
        "base_pan": {
            "equipment_id": f"e{base['id']}" if base else "none",
            "added_words": base["base_pan_added_words"] if base else "",
        },
        "groups": [
            {
                "id": f"g{g['id']}",
                "name": g["name"],
                "lines": [line(row) for row in lines if row["group_id"] == g["id"]],
            }
            for g in groups
        ],
        "refs": [
            {
                "id": f"r{r['ref_number']}",
                "kind": r["kind"],
                "target": target(r),
                "fraction": _num(r["fraction"]),
                "min": _num(r["min"]),
                "max": _num(r["max"] if r["max"] is not None else r["min"]),
                "unit": r["unit"],
                "convection": _num(r["convection"]),
            }
            for r in refs
        ],
        "method": method,
        "moved_actions": [
            {"source_text": s["moved_from_ingredient_list"], "step_number": s["position"]}
            for s in steps
            if s["moved_from_ingredient_list"] is not None
        ],
        # Suggestions for lines no Step uses, while their Step is as it was when they were made.
        "unused_lines": [
            {
                "line_id": f"i{row['id']}",
                "step_number": s["step_number"],
                "substep_number": s["substep_number"],
                "suggestion": s["suggestion"],
                "step_text": s["step_text"],
            }
            for row in lines
            if (s := row["use_suggestion"])
            and suggested_text({"method": method}, s["step_number"], s["substep_number"]) == s["was"]
        ],
        "cleared_mentions": [{"text": m["text"], "word": m["word"]} for m in c["cleared_mentions"]],
        "missing": join_missing(c["yield_quantity"] is not None, c["unlisted_equipment"], c["missing_notes"]),
        "pasted_text": c["pasted_text"],
    }
    return recipe


def has_content(recipe: ParsedRecipe) -> bool:
    """Whether Processing has filled the Working copy yet."""
    return bool(recipe["method"] or lines_of(recipe))
