"""Versions in the Admin area (spec §7 Versions, §3 Data model, §9 Photos): the Author lists a
Recipe's Versions, views one in full, and restores one as pending changes.

A Version is the whole Recipe as one Publish that changed it put it live (`publish.snapshot`),
kept as JSON in `recipe_versions`. Supabase keeps no history of its own, so this is it.

- `list_versions`: number and date, newest first.
- `version_view`: one Version as the Admin area shows it: the Hobbyist content, both
  Revisions, every scale with the Author's overrides (as stored at that Publish), the Equipment,
  the photo and the Category. The Category is kept by id, so a renamed one shows its new name.
- `restore_version`: the Version becomes the Recipe's pending changes, the same Working copy
  "Edit" makes (pending.py), replacing any pending changes already there. Nothing goes live: the
  Author reviews them and chooses "Publish changes", which saves a new Version. Its photo's
  files were never deleted (spec §9), so the photo comes back too.
- `backfill_versions`: Version 1, from LIVE, for each published Recipe that has no Version
  (spec-reader-chat §12): one published before Versions existed and not republished since.
  Run at every startup (main.py); after the first it finds nothing.
"""

from typing import Any

from psycopg.types.json import Jsonb

from recipes_api.pending import BUSY, EditRefused, _settle_failed_stages, _state, has_working_copy
from recipes_api.photos import PhotoStore, photo_urls
from recipes_api.publish import snapshot, stage_states
from recipes_api.recipe_view import revision_view, scale_view, working_copy_view
from recipes_api.revision_store import LEVELS, Revision
from recipes_api.scales import _dec, recompute_scales
from recipes_api.scaling import Amount, Overridable, Overrides, Pan, Scale
from recipes_api.working_copy import Conn, _content_id, _one, _rows, fail_stuck_stages, save_parsed


def list_versions(conn: Conn, recipe_id: int) -> list[dict[str, Any]]:
    """The Recipe's Versions, newest first: number, date (ISO), the title it had then, and
    whether the Admin published it (spec §17)."""
    return [
        {
            "number": r["number"],
            "published_at": r["published_at"].isoformat(),
            "title": r["title"],
            "by_the_admin": bool(r["by_the_admin"]),
        }
        for r in _rows(
            conn,
            "select v.number, v.published_at, v.content -> 'recipe' ->> 'title' as title,"
            " coalesce(a.is_admin, false) as by_the_admin"
            " from recipe_versions v left join authors a on a.user_id = v.published_by"
            " where v.recipe_id = %s order by v.number desc",
            (recipe_id,),
        )
    ]


def _version(conn: Conn, recipe_id: int, number: int) -> dict[str, Any] | None:
    rows = _rows(
        conn,
        "select number, published_at, content from recipe_versions where recipe_id = %s and number = %s",
        (recipe_id, number),
    )
    return rows[0] if rows else None


# ---------- viewing ----------


def _amount(value: dict[str, Any] | None) -> Amount | None:
    return None if value is None else Amount(**value)


def _pan(value: dict[str, Any] | None) -> Pan | None:
    return None if value is None else Pan(**value)


def _pair(value: list[float] | None) -> tuple[float, float] | None:
    return None if value is None else (value[0], value[1])


def _overridable(value: dict[str, Any]) -> Overridable:
    return Overridable(value["pan"], _pair(value["bake_time"]), value["oven_temperature"])


def scale_from_json(value: dict[str, Any]) -> Scale:
    """A stored scale back from the Version's JSON (`publish._plain`)."""

    def amounts(by_id: dict[str, dict[str, Any]]) -> dict[str, dict[str, Amount]]:
        return {k: {kind: Amount(**a) for kind, a in v.items()} for k, v in by_id.items()}

    return Scale(
        factor=value["factor"],
        available=value["available"],
        reason=value["reason"],
        pan=_pan(value["pan"]),
        untested_warning=value["untested_warning"],
        opening_note=value["opening_note"],
        yield_amount=_amount(value["yield_amount"]),
        bake_time=_amount(value["bake_time"]),
        oven_temperature=value["oven_temperature"],
        measures=amounts(value["measures"]),
        hints=value["hints"],
        references=amounts(value["references"]),
        equipment={k: Pan(**p) for k, p in value["equipment"].items()},
        overridable=_overridable(value["overridable"]),
        stale_overrides=tuple(value["stale_overrides"]),
    )


def overrides_from_json(value: dict[str, Any]) -> Overrides:
    return Overrides(
        pan=_pan(value["pan"]),
        bake_time=_pair(value["bake_time"]),
        oven_temperature=value["oven_temperature"],
        was=None if value["was"] is None else _overridable(value["was"]),
    )


def _category(conn: Conn, category_id: int | None) -> dict[str, Any]:
    """The Version's Category under its name now (a rename shows everywhere)."""
    row = None
    if category_id is not None:
        row = conn.execute("select name from categories where id = %s", (category_id,)).fetchone()
    return {"name": row[0] if row else "", "is_new": False}


def version_view(conn: Conn, recipe_id: int, number: int, store: PhotoStore) -> dict[str, Any] | None:
    """Version `number` of the Recipe in full (see the module's docstring), or None if there
    is no such Version."""
    found = _version(conn, recipe_id, number)
    if found is None:
        return None
    content: dict[str, Any] = found["content"]
    recipe = {**content["recipe"], "pasted_text": None}
    copy = working_copy_view(recipe, {})
    del copy["issues"]
    copy["category"] = _category(conn, content.get("category_id"))
    for item in copy["equipment"]:
        item["new"] = item["proposed"] = False
    revisions = {
        level: revision_view(level, Revision(**content["revisions"][level]), recipe)
        for level in LEVELS
        if level in content.get("revisions", {})
    }
    overrides = content.get("overrides", {})
    scales = sorted(content.get("scales", {}).items(), key=lambda item: float(item[0]))
    return {
        "version": {"number": found["number"], "published_at": found["published_at"].isoformat()},
        "content": copy,
        "revisions": revisions,
        "scales": [
            scale_view(recipe, scale_from_json(scale), overrides_from_json(overrides[key]) if key in overrides else None)
            for key, scale in scales
        ],
        "photo": photo_urls(store, content.get("photo")),
    }


# ---------- restoring ----------


def _restore_revision(conn: Conn, content_id: int, level: str, revision: dict[str, Any]) -> None:
    """One level's Revision as the Version kept it: its Steps, Beginner's own References under
    their own numbers (the Steps name them), the Hobbyist hash it was written from, and its
    sources."""
    for ref in revision.get("new_refs", []):
        conn.execute(
            "insert into recipe_references (content_id, ref_number, kind, min, max, unit,"
            " added_by_level) values (%s, %s, %s, %s, %s, %s, %s)",
            (
                content_id,
                int(ref["id"][1:]),
                ref["kind"],
                ref["min"],
                ref["max"] if ref["max"] > ref["min"] else None,
                ref["unit"],
                level,
            ),
        )
    for position, step in enumerate(revision["method"], 1):
        step_id = _one(
            conn,
            "insert into method_steps (content_id, level, position, text) values (%s, %s, %s, %s)"
            " returning id",
            (content_id, level, position, step["text"]),
        )
        for s_position, sub in enumerate(step["substeps"], 1):
            conn.execute(
                "insert into method_substeps (step_id, position, text) values (%s, %s, %s)",
                (step_id, s_position, sub),
            )
    conn.execute(
        "insert into method_revisions (content_id, level, hobbyist_hash) values (%s, %s, %s)",
        (content_id, level, revision["hobbyist_hash"]),
    )
    for position, source in enumerate(revision.get("sources", []), 1):
        conn.execute(
            "insert into revision_sources (content_id, level, position, url, title)"
            " values (%s, %s, %s, %s, %s)",
            (content_id, level, position, source["url"], source["title"]),
        )


def _restore_overrides(conn: Conn, content_id: int, overrides: dict[str, Any]) -> None:
    """The Author's overrides, with what they replaced then (so a change since is flagged)."""
    for factor, o in overrides.items():
        pan, bake, was = o["pan"], o["bake_time"], o["was"] or {}
        was_bake = was.get("bake_time")
        pan_id = None
        if pan is not None:
            row = conn.execute(
                "select id from equipment where lower(name) = lower(%s)", (pan["name"],)
            ).fetchone()
            if row is None:
                raise EditRefused(409, f"The {pan['name']} this Version's overrides use isn't on the Equipment list.")
            pan_id = row[0]
        conn.execute(
            "insert into scale_overrides (content_id, factor, pan_equipment_id, pan_size,"
            " pan_count, bake_min, bake_max, oven_temperature, was_pan, was_bake_min,"
            " was_bake_max, was_oven_temperature)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                content_id,
                _dec(float(factor)),
                pan_id,
                pan["size"] if pan_id is not None else "",
                pan["count"] if pan_id is not None else None,
                _dec(bake[0]) if bake else None,
                _dec(bake[1]) if bake else None,
                _dec(o["oven_temperature"]),
                was.get("pan", ""),
                _dec(was_bake[0]) if was_bake else None,
                _dec(was_bake[1]) if was_bake else None,
                _dec(was.get("oven_temperature")),
            ),
        )


def _restore_sources(conn: Conn, content_id: int, recipe: dict[str, Any]) -> None:
    """Where each looked-up weight or volume came from (`save_parsed` stores the values only)."""
    for g_position, group in enumerate(recipe["groups"], 1):
        for l_position, line in enumerate(group["lines"], 1):
            for m in line["measures"]:
                if m.get("source") is None and m.get("source_note") is None:
                    continue
                conn.execute(
                    "update ingredient_measures m set source = %s, source_note = %s"
                    " from ingredient_lines l join ingredient_groups g on g.id = l.group_id"
                    " where m.line_id = l.id and g.content_id = %s and g.position = %s"
                    " and l.position = %s and m.kind = %s",
                    (m.get("source"), m.get("source_note"), content_id, g_position, l_position, m["kind"]),
                )


REPLACES_PENDING = "This replaces your pending changes."


def restore_version(conn: Conn, recipe_id: int, number: int, *, replace_pending: bool = True) -> None:
    """Restore Version `number` as the Recipe's pending changes (see the module's docstring).
    Raises EditRefused: 404 for no such Recipe or Version; 409 unless the Recipe is published
    or unpublished, while a stage is still writing to its pending changes, or when it has
    pending changes and `replace_pending` is False (the Author wasn't warned about them)."""
    state = _state(conn, recipe_id)
    found = _version(conn, recipe_id, number)
    if found is None:
        raise EditRefused(404, "No such Version.")
    if state not in ("published", "unpublished"):
        raise EditRefused(409, "Only a published or unpublished Recipe can restore a Version.")
    fail_stuck_stages(conn, recipe_id)
    if any(s in BUSY for s in stage_states(conn, recipe_id).values()):
        raise EditRefused(409, "Wait for the steps still running to finish, then restore.")
    pending = has_working_copy(conn, recipe_id)
    if pending and not replace_pending:
        raise EditRefused(409, REPLACES_PENDING)
    content: dict[str, Any] = found["content"]
    recipe = content["recipe"]

    if pending:
        conn.execute("delete from recipe_contents where recipe_id = %s and role = 'working_copy'", (recipe_id,))
    photo = content.get("photo") or {}
    conn.execute(
        "insert into recipe_contents (recipe_id, role, title, photo_large, photo_small)"
        " values (%s, 'working_copy', %s, %s, %s)",
        (recipe_id, recipe["title"], photo.get("large"), photo.get("small")),
    )
    save_parsed(conn, recipe_id, {**recipe, "pasted_text": None})
    content_id = _content_id(conn, recipe_id)
    # The Category by id: `save_parsed` looks it up by the name it had then.
    conn.execute(
        "update recipe_contents set category_id = %s, proposed_category = null where id = %s",
        (content.get("category_id"), content_id),
    )
    _restore_sources(conn, content_id, recipe)
    for level, revision in content.get("revisions", {}).items():
        _restore_revision(conn, content_id, level, revision)
    _restore_overrides(conn, content_id, content.get("overrides", {}))
    recompute_scales(conn, recipe_id)
    _settle_failed_stages(conn, recipe_id)


# ---------- the backfill ----------


def backfill_versions(conn: Conn) -> int:
    """Version 1 for each published Recipe with no Version, from its live content, dated at its
    first Publish and by its Author, so it looks as if that Publish had saved it (no Republish
    bar for a chat started on it). Never saved lazily anywhere else: that would date it wrongly.
    Returns how many were saved; a second call saves none."""
    missing = _rows(
        conn,
        "select r.id, r.first_published_at, r.author_id from recipes r"
        " where r.state = 'published'"
        " and not exists (select 1 from recipe_versions v where v.recipe_id = r.id)"
        " order by r.id",
        (),
    )
    for recipe in missing:
        conn.execute(
            "insert into recipe_versions (recipe_id, number, published_at, content, published_by)"
            " values (%s, 1, %s, %s, %s)",
            (recipe["id"], recipe["first_published_at"], Jsonb(snapshot(conn, recipe["id"])), recipe["author_id"]),
        )
    return len(missing)
