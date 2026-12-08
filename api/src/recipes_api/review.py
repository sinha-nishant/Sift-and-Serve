"""Review (spec §6 "Review: what the Author can edit"): the Author's edits to a processed draft's
Working copy, one small edit at a time.

Each edit changes the normalized tables in place, so ids and References survive it. After it,
the whole Working copy is read back and the parse checks that keep a Recipe renderable rerun:
an edit that would leave a `{rN}` with no Reference, a blank Step or a bad Reference is refused
(`ReviewError`) and the caller rolls it back. Everything the checks find is shown in the Issues
panel, each in its tier (`parse_checks.live_checks`, `CHECK_TIERS`). A saved edit moves the
Working copy's `updated_at`, its `version`: the last save wins, and the draft page's 5 s check
compares versions to say "Changed on another device — reload".

A new Category or a new Equipment item stays on the Working copy (`proposed_category`,
`recipe_equipment.proposed_name`) and joins its list only at Publish.

Ids in edits are the ones the view shows: "e<id>" for a Recipe's Equipment, "i<id>" for an
Ingredient line, "g<id>" for a group, "r<N>" for a Reference; Steps go by their number.
"""

import re
from typing import Any

from recipes_api.parse_checks import NEW_PLACEHOLDER, PLACEHOLDER, check_parse
from recipes_api.recipes import get_recipe
from recipes_api.scales import recompute_scales
from recipes_api.working_copy import RESERVED_SLUGS, Conn, _one, free_slug, load_parsed

SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
YIELD_KINDS = ("pieces", "servings", "amount", "whole_items")
EQUIPMENT_TYPES = ("shaped_pan", "counted", "pot", "other")
PAN_TYPES = ("shaped_pan", "counted", "pot")
MEASURE_KINDS = ("weight", "volume", "count")
VOLUME_UNITS = ("tsp", "tbsp", "cup")
VALUE_UNITS = {"temperature": "F", "duration": "min", "size": "inch"}
LEVEL_NAMES = {"hobbyist": "Hobbyist", "beginner": "Beginner", "expert": "Expert"}

# Parse checks that an edit may not break: the Recipe couldn't be rendered or stored.
BLOCKING = ("undefined_placeholders", "blank_text", "bad_targets", "bad_ref_values", "bad_ids")


class ReviewError(Exception):
    """An edit the Author can't make: `status` 404, 409 or 422, with what to tell them."""

    def __init__(self, status: int, detail: str, **extra: Any) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.extra = extra


def _invalid(detail: str) -> ReviewError:
    return ReviewError(422, detail)


# ---------- reading what Review needs besides the Working copy ----------


def content_row(conn: Conn, recipe_id: int, *, lock: bool = False) -> tuple[int, str] | None:
    """The Working copy's id and its version (`updated_at`), or None if it has none. `lock`
    holds the row until the transaction ends, so an edit and a Publish take turns."""
    row = conn.execute(
        "select id, updated_at from recipe_contents where recipe_id = %s and role = 'working_copy'"
        + (" for update" if lock else ""),
        (recipe_id,),
    ).fetchone()
    return None if row is None else (row[0], row[1].isoformat())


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


def linked_from(conn: Conn, content_id: int, kind: str = "equipment") -> dict[str, list[str]]:
    """Where each of the Recipe's Equipment items (or, with kind "ingredient", Ingredient lines)
    is linked: Steps at every Expertise Level ("Hobbyist step 3", "Beginner step 2.1") and
    ingredient notes. Keyed "e<id>" (or "i<id>")."""
    column, prefix = {"equipment": ("recipe_equipment_id", "e"), "ingredient": ("ingredient_line_id", "i")}[kind]
    targets = {
        n: f"{prefix}{target}"
        for n, target in conn.execute(
            f"select ref_number, {column} from recipe_references"  # noqa: S608
            " where content_id = %s and kind = %s",
            (content_id, kind),
        )
    }
    texts: list[tuple[str, str]] = []
    steps = conn.execute(
        "select id, level::text, position, text from method_steps where content_id = %s"
        " order by level, position",
        (content_id,),
    ).fetchall()
    subs = conn.execute(
        "select s.step_id, s.position, s.text from method_substeps s"
        " join method_steps m on m.id = s.step_id where m.content_id = %s order by s.position",
        (content_id,),
    ).fetchall()
    for step_id, level, position, text in steps:
        where = f"{LEVEL_NAMES[level]} step {position}"
        texts.append((where, text))
        texts += [(f"{where}.{p}", t) for s, p, t in subs if s == step_id]
    for item, *notes in conn.execute(
        "select l.item, l.prep_note, l.substitution_note, l.no_measure_phrase"
        " from ingredient_lines l"
        " join ingredient_groups g on g.id = l.group_id where g.content_id = %s"
        " order by g.position, l.position",
        (content_id,),
    ):
        texts += [(f"the note on {item}", note) for note in notes]
    found: dict[str, list[str]] = {}
    for where, text in texts:
        for n in PLACEHOLDER.findall(text):
            target = targets.get(int(n))
            if target is not None and where not in found.setdefault(target, []):
                found[target].append(where)
    return found


# ---------- applying an edit ----------


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _invalid(f"{what} must be a number.")
    return float(value)


def _text(value: Any, what: str, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise _invalid(f"{what} must be text.")
    if required and not value.strip():
        raise _invalid(f"{what} can't be empty.")
    return value


def _own_id(conn: Conn, prefix: str, value: Any, sql: str, content_id: int) -> int:
    """The database id in "e12"/"i5"/"g3", checked to belong to this Working copy."""
    if not isinstance(value, str) or not re.fullmatch(rf"{prefix}\d+", value):
        raise _invalid(f"Unknown item {value!r}.")
    row = conn.execute(sql, (int(value[1:]), content_id)).fetchone()
    if row is None:
        raise _invalid(f"Unknown item {value!r}.")
    return int(value[1:])


def _equipment_id(conn: Conn, value: Any, content_id: int) -> int:
    return _own_id(
        conn, "e", value, "select 1 from recipe_equipment where id = %s and content_id = %s", content_id
    )


def _line_id(conn: Conn, value: Any, content_id: int) -> int:
    return _own_id(
        conn,
        "i",
        value,
        "select 1 from ingredient_lines l join ingredient_groups g on g.id = l.group_id"
        " where l.id = %s and g.content_id = %s",
        content_id,
    )


def _group_id(conn: Conn, value: Any, content_id: int) -> int:
    return _own_id(
        conn, "g", value, "select 1 from ingredient_groups where id = %s and content_id = %s", content_id
    )


def _basics(conn: Conn, recipe_id: int, content_id: int, edit: dict[str, Any]) -> None:
    """Title, Yield, Headnote, the active and total times (minutes), Category and slug. Only
    the fields the edit names change; a `yield`, `category`, `active_minutes` or
    `total_minutes` of null clears it."""
    changes: dict[str, Any] = {}
    if "title" in edit:
        changes["title"] = _text(edit["title"], "The title", required=True).strip()
    if "headnote" in edit:
        changes["headnote"] = _text(edit["headnote"], "The headnote")

    if "yield" in edit:
        y = edit["yield"]
        if y is None:
            changes |= dict.fromkeys(("yield_quantity", "yield_unit", "yield_unit_plural", "yield_kind"))
        else:
            quantity = _number(y.get("quantity"), "The yield")
            unit = _text(y.get("unit"), "The yield's unit", required=True).strip()
            plural = _text(y.get("unit_plural") or unit, "The yield's plural", required=True).strip()
            if quantity <= 0:
                raise _invalid("The yield must be more than 0.")
            if y.get("kind") not in YIELD_KINDS:
                raise _invalid("Pick what the yield counts: pieces, servings, an amount or whole items.")
            changes |= {
                "yield_quantity": quantity,
                "yield_unit": unit,
                "yield_unit_plural": plural,
                "yield_kind": y["kind"],
            }

    times = {key: edit[key] for key in ("active_minutes", "total_minutes") if key in edit}
    for key, value in times.items():
        what = "The active time" if key == "active_minutes" else "The total time"
        if value is not None:
            value = _number(value, what)
            if value <= 0:
                raise _invalid(f"{what} must be more than 0 minutes.")
        changes[key] = value
    if times:
        row = conn.execute(
            "select active_minutes, total_minutes from recipe_contents where id = %s", (content_id,)
        ).fetchone()
        assert row is not None
        active = changes.get("active_minutes", row[0])
        total = changes.get("total_minutes", row[1])
        if active is not None and total is not None and float(active) > float(total):
            raise _invalid("The active time can't be longer than the total time.")

    if "category" in edit:
        category = edit["category"]
        category_id, proposed = None, None
        if isinstance(category, dict) and category.get("id") is not None:
            if not isinstance(category["id"], int) or isinstance(category["id"], bool):
                raise _invalid("That Category isn't on the list.")
            row = conn.execute("select id from categories where id = %s", (category["id"],)).fetchone()
            if row is None:
                raise _invalid("That Category isn't on the list.")
            category_id = row[0]
        elif isinstance(category, dict) and category.get("new") is not None:
            name = _text(category["new"], "The new Category", required=True).strip()
            row = conn.execute(
                "select id from categories where lower(name) = lower(%s)", (name,)
            ).fetchone()
            category_id, proposed = (row[0], None) if row else (None, name)
        elif category is not None:
            raise _invalid("Pick a Category from the list, or name a new one.")
        changes |= {"category_id": category_id, "proposed_category": proposed}

    slug = edit.get("slug")
    recipe = get_recipe(conn, recipe_id)
    assert recipe is not None
    if slug is not None and slug != recipe.slug:
        if recipe.first_published_at is not None:
            raise ReviewError(409, "The slug is permanent once the Recipe has been published.")
        if not isinstance(slug, str) or not SLUG.fullmatch(slug):
            raise _invalid("A slug is lowercase letters and digits joined by single hyphens.")
        if slug in RESERVED_SLUGS:
            suggestion = free_slug(conn, slug, recipe_id)
            raise ReviewError(409, f"“{slug}” is kept for the site.", suggestion=suggestion)
        taken = conn.execute(
            "select 1 from recipes where slug = %s and id <> %s", (slug, recipe_id)
        ).fetchone()
        if taken:
            suggestion = free_slug(conn, slug, recipe_id)
            raise ReviewError(409, f"Another Recipe has the slug “{slug}”.", suggestion=suggestion)
        conn.execute("update recipes set slug = %s where id = %s", (slug, recipe_id))

    if changes:
        # The column names are this function's own, never the edit's.
        assignments = ", ".join(f"{column} = %s" for column in changes)
        conn.execute(
            f"update recipe_contents set {assignments} where id = %s",  # noqa: S608
            (*changes.values(), content_id),
        )
    if "title" in changes:
        conn.execute(
            "update recipes set title = %s where id = %s and state = 'draft'",
            (changes["title"], recipe_id),
        )


def _check_size(conn: Conn, recipe_equipment_id: int, size: str) -> None:
    row = conn.execute(
        "select e.name, e.standard_sizes from recipe_equipment re"
        " left join equipment e on e.id = re.equipment_id where re.id = %s",
        (recipe_equipment_id,),
    ).fetchone()
    assert row is not None
    name, sizes = row
    if size and sizes and size not in sizes:
        raise _invalid(f"A {name} comes in {', '.join(sizes)}.")


def _add_equipment(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    on_recipe = {
        name.lower()
        for (name,) in conn.execute(
            "select coalesce(e.name, re.proposed_name) from recipe_equipment re"
            " left join equipment e on e.id = re.equipment_id where re.content_id = %s",
            (content_id,),
        )
    }
    new = edit.get("new")
    size = ""
    if new is not None:
        name = _text(new.get("name"), "The new item's name", required=True).strip()
        type_ = new.get("type")
        size = _text(new.get("size", ""), "The size").strip()
        if type_ not in EQUIPMENT_TYPES:
            raise _invalid("Pick whether the new item is a pan, a counted item, a pot or another tool.")
        if type_ == "shaped_pan" and not size:
            raise _invalid("A new pan needs its size.")
        row = conn.execute(
            "select id from equipment where lower(name) = lower(%s)", (name,)
        ).fetchone()
        equipment_id, proposed = (row[0], None) if row else (None, (name, type_))
    else:
        listed_id = edit.get("equipment_id")
        if not isinstance(listed_id, int) or isinstance(listed_id, bool):
            raise _invalid("That item isn't on the Equipment list.")
        row = conn.execute("select id, name from equipment where id = %s", (listed_id,)).fetchone()
        if row is None:
            raise _invalid("That item isn't on the Equipment list.")
        equipment_id, proposed, name = row[0], None, row[1]
    if name.lower() in on_recipe:
        raise ReviewError(409, f"The {name} is already in this Recipe's Equipment.")
    position = conn.execute(
        "select coalesce(max(position), 0) + 1 from recipe_equipment where content_id = %s",
        (content_id,),
    ).fetchone()
    assert position is not None
    added = _one(
        conn,
        "insert into recipe_equipment (content_id, equipment_id, proposed_name, proposed_type,"
        " position, size) values (%s, %s, %s, %s, %s, %s) returning id",
        (
            content_id,
            equipment_id,
            proposed[0] if proposed else None,
            proposed[1] if proposed else None,
            position[0],
            size,
        ),
    )
    _check_size(conn, added, size)
    # It was a Check item ("Equipment not on the list"); now it is on the Recipe.
    conn.execute(
        "update recipe_contents set unlisted_equipment = array(select x from"
        " unnest(unlisted_equipment) x where lower(x) <> lower(%s)) where id = %s",
        (name, content_id),
    )


def _resize_equipment(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    item = _equipment_id(conn, edit.get("id"), content_id)
    size = _text(edit.get("size", ""), "The size").strip()
    _check_size(conn, item, size)
    conn.execute("update recipe_equipment set size = %s where id = %s", (size, item))


def _remove_equipment(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    item = _equipment_id(conn, edit.get("id"), content_id)
    row = conn.execute("select is_base_pan from recipe_equipment where id = %s", (item,)).fetchone()
    assert row is not None
    if row[0]:
        raise ReviewError(409, "The Base pan can't be removed. Resize it, or switch to No pan.")
    linked = linked_from(conn, content_id).get(f"e{item}", [])
    if linked:
        raise ReviewError(409, f"Linked from {', '.join(linked)}. Edit those first.")
    # Its References are unused (no text links them), so they go with it.
    conn.execute("delete from recipe_equipment where id = %s", (item,))


def _base_pan(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    choice = edit.get("id")
    if choice == "none":
        conn.execute(
            "update recipe_equipment set is_base_pan = false, base_pan_added_words = ''"
            " where content_id = %s",
            (content_id,),
        )
        conn.execute("update recipe_contents set no_pan = true where id = %s", (content_id,))
        return
    item = _equipment_id(conn, choice, content_id)
    row = conn.execute(
        "select coalesce(e.type, re.proposed_type)::text, re.is_base_pan from recipe_equipment re"
        " left join equipment e on e.id = re.equipment_id where re.id = %s",
        (item,),
    ).fetchone()
    assert row is not None
    if row[0] not in PAN_TYPES:
        raise _invalid("Only a pan can be the Base pan.")
    if row[1]:
        return
    conn.execute(
        "update recipe_equipment set is_base_pan = false, base_pan_added_words = ''"
        " where content_id = %s",
        (content_id,),
    )
    conn.execute("update recipe_equipment set is_base_pan = true where id = %s", (item,))
    conn.execute("update recipe_contents set no_pan = false where id = %s", (content_id,))


def _measures(edit: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    measures = edit.get("measures") or []
    if not isinstance(measures, list):
        raise _invalid("Measures must be a list.")
    out, kinds = [], set()
    for m in measures:
        kind = m.get("kind")
        if kind not in MEASURE_KINDS or kind in kinds:
            raise _invalid("An amount has at most one weight, one volume and one count.")
        kinds.add(kind)
        lo = _number(m.get("min"), "An amount")
        hi = _number(m.get("max") if m.get("max") is not None else lo, "An amount")
        unit = _text(m.get("unit", ""), "A unit").strip()
        plural = _text(m.get("unit_plural") or unit, "A unit").strip()
        if lo <= 0 or hi < lo:
            raise _invalid("An amount must be more than 0, and a range must go up.")
        if kind == "weight":
            unit = plural = "g"
        elif kind == "volume" and unit not in VOLUME_UNITS:
            raise _invalid("A volume is in tsp, tbsp or cup.")
        elif kind == "count" and not unit:
            raise _invalid("A count needs its unit (for example “large”).")
        out.append({"kind": kind, "min": lo, "max": hi, "unit": unit, "unit_plural": plural})
    primary = edit.get("primary") or (out[0]["kind"] if out else "none")
    if out and primary not in kinds:
        raise _invalid("The main amount must be one of the line's measures.")
    return out, primary if out else "none"


def _line(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    line = _line_id(conn, edit.get("id"), content_id)
    item = _text(edit.get("item"), "The ingredient", required=True).strip()
    plural = _text(edit.get("item_plural") or item, "The ingredient's plural").strip()
    fields = {
        key: _text(edit.get(key, ""), key.replace("_", " ")).strip()
        for key in ("brand", "prep_note", "substitution_note", "no_measure_phrase")
    }
    measures, primary = _measures(edit)
    conn.execute(
        "update ingredient_lines set item = %s, item_plural = %s, brand = %s, prep_note = %s,"
        " substitution_note = %s, no_measure_phrase = %s, optional = %s where id = %s",
        (item, plural, *fields.values(), bool(edit.get("optional")), line),
    )
    # A looked-up value keeps its source until the Author changes it; then it is theirs. Rows
    # are updated in place, so an unchanged one keeps everything the lookup stored with it.
    existing = {
        kind: (id_, float(lo), float(hi if hi is not None else lo), unit)
        for id_, kind, lo, hi, unit in conn.execute(
            "select id, kind::text, min, max, unit from ingredient_measures where line_id = %s",
            (line,),
        )
    }
    wanted = {m["kind"] for m in measures}
    for kind, (id_, *_rest) in existing.items():
        if kind not in wanted:
            conn.execute("delete from ingredient_measures where id = %s", (id_,))
    conn.execute("update ingredient_measures set is_primary = false where line_id = %s", (line,))
    for m in measures:
        values = (m["min"], m["max"] if m["max"] > m["min"] else None, m["unit"], m["unit_plural"])
        old = existing.get(m["kind"])
        if old is None:
            conn.execute(
                "insert into ingredient_measures (line_id, kind, min, max, unit, unit_plural,"
                " is_primary) values (%s, %s, %s, %s, %s, %s, %s)",
                (line, m["kind"], *values, m["kind"] == primary),
            )
        elif old[1:] == (m["min"], m["max"], m["unit"]):
            conn.execute(
                "update ingredient_measures set unit_plural = %s, is_primary = %s where id = %s",
                (m["unit_plural"], m["kind"] == primary, old[0]),
            )
        else:
            conn.execute(
                "update ingredient_measures set min = %s, max = %s, unit = %s, unit_plural = %s,"
                " is_primary = %s, source = null, source_note = null where id = %s",
                (*values, m["kind"] == primary, old[0]),
            )


def _remove_line(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    """"Remove from list" for a line no step uses (an Issues panel Must fix). A line that a
    Step or note links to stays; a group left with no lines goes too, unless something links
    to the group."""
    line = _line_id(conn, edit.get("id"), content_id)
    linked = linked_from(conn, content_id, "ingredient").get(f"i{line}", [])
    if linked:
        row = conn.execute("select item from ingredient_lines where id = %s", (line,)).fetchone()
        assert row is not None
        uses = " and ".join([", ".join(linked[:-1]), linked[-1]] if len(linked) > 1 else linked)
        raise ReviewError(409, f"{row[0]} is used by {uses}. Edit those steps first.")
    group = _one(conn, "delete from ingredient_lines where id = %s returning group_id", (line,))
    conn.execute(
        "delete from ingredient_groups g where g.id = %s"
        " and not exists (select 1 from ingredient_lines l where l.group_id = g.id)"
        " and not exists (select 1 from recipe_references r where r.ingredient_group_id = g.id)",
        (group,),
    )


def _use_line(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    """Accept Processing's suggestion for a line no step uses (an Issues panel Must fix): its
    Step (or Sub-step) takes the suggested text, with a new Reference to the whole line where
    `{new}` was. Refused once that text has changed since the suggestion was made."""
    line = _line_id(conn, edit.get("id"), content_id)
    row = conn.execute("select use_suggestion from ingredient_lines where id = %s", (line,)).fetchone()
    suggestion = row[0] if row else None
    if not suggestion:
        raise ReviewError(409, "There is no suggestion for that line any more. Edit the steps instead.")
    step_number, substep_number = suggestion["step_number"], suggestion["substep_number"]
    if substep_number:
        found = conn.execute(
            "select x.id, x.text from method_substeps x join method_steps s on s.id = x.step_id"
            " where s.content_id = %s and s.level = 'hobbyist' and s.position = %s and x.position = %s",
            (content_id, step_number, substep_number),
        ).fetchone()
        table, where = "method_substeps", f"{step_number}.{substep_number}"
    else:
        found = conn.execute(
            "select id, text from method_steps where content_id = %s and level = 'hobbyist' and position = %s",
            (content_id, step_number),
        ).fetchone()
        table, where = "method_steps", f"{step_number}"
    if found is None or found[1] != suggestion["was"]:
        raise ReviewError(409, f"Step {where} has changed since the suggestion. Edit the steps instead.")
    number = _one(
        conn,
        "select coalesce(max(ref_number), 0) + 1 from recipe_references where content_id = %s",
        (content_id,),
    )
    conn.execute(
        "insert into recipe_references (content_id, ref_number, kind, ingredient_line_id, fraction)"
        " values (%s, %s, 'ingredient', %s, 1)",
        (content_id, number, line),
    )
    text = suggestion["step_text"].replace(NEW_PLACEHOLDER, f"{{r{number}}}")
    conn.execute(f"update {table} set text = %s where id = %s", (text, found[0]))  # noqa: S608
    conn.execute("update ingredient_lines set use_suggestion = null where id = %s", (line,))


def _accept_conversions(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    """Accept for "Review all ingredient conversions" (a Check item): the Author has looked at
    the looked-up measurements marked in the ingredients list. A new lookup asks again."""
    conn.execute("update recipe_contents set conversions_reviewed = true where id = %s", (content_id,))


def _step(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    number = edit.get("number")
    row = conn.execute(
        "select id from method_steps where content_id = %s and level = 'hobbyist' and position = %s",
        (content_id, number if isinstance(number, int) else -1),
    ).fetchone()
    if row is None:
        raise _invalid(f"There is no step {number}.")
    text = _text(edit.get("text"), f"Step {number}", required=True).strip()
    substeps = edit.get("substeps") or []
    if not isinstance(substeps, list):
        raise _invalid("Sub-steps must be a list.")
    subs = [_text(s, f"A sub-step of step {number}", required=True).strip() for s in substeps]
    conn.execute("update method_steps set text = %s where id = %s", (text, row[0]))
    conn.execute("delete from method_substeps where step_id = %s", (row[0],))
    for position, sub in enumerate(subs, 1):
        conn.execute(
            "insert into method_substeps (step_id, position, text) values (%s, %s, %s)",
            (row[0], position, sub),
        )


def _reference(conn: Conn, content_id: int, edit: dict[str, Any]) -> None:
    ref = edit.get("id")
    if not isinstance(ref, str) or not re.fullmatch(r"r\d+", ref):
        raise _invalid(f"Unknown link {ref!r}.")
    row = conn.execute(
        "select id, kind::text, fraction, min, max, convection from recipe_references"
        " where content_id = %s and ref_number = %s",
        (content_id, int(ref[1:])),
    ).fetchone()
    if row is None:
        raise _invalid(f"Unknown link {ref!r}.")
    ref_id, kind = row[0], row[1]
    target = edit.get("target")
    if kind == "ingredient":
        line = _line_id(conn, target, content_id) if target is not None else None
        fraction = _number(edit.get("fraction", float(row[2])), "The amount used")
        if not 0 < fraction <= 1:
            raise _invalid("The amount used is a fraction of the line, up to all of it.")
        conn.execute(
            "update recipe_references set ingredient_line_id = coalesce(%s, ingredient_line_id),"
            " fraction = %s where id = %s",
            (line, fraction, ref_id),
        )
    elif kind == "group":
        if target is not None:
            group = _group_id(conn, target, content_id)
            conn.execute(
                "update recipe_references set ingredient_group_id = %s where id = %s", (group, ref_id)
            )
    elif kind == "equipment":
        if target is not None:
            item = _equipment_id(conn, target, content_id)
            conn.execute(
                "update recipe_references set recipe_equipment_id = %s where id = %s", (item, ref_id)
            )
    else:
        lo = _number(edit.get("min", float(row[3])), "The value")
        if "max" not in edit:
            hi = float(row[4]) if row[4] is not None else lo
        else:
            # An explicit null means one value, not a range.
            hi = lo if edit["max"] is None else _number(edit["max"], "The value")
        if lo < 0 or hi < lo:
            raise _invalid("A value can't be negative, and a range must go up.")
        if kind in ("temperature", "duration") and lo <= 0:
            raise _invalid(f"A {kind} must be more than 0.")
        convection = None
        if kind == "temperature":
            raw = edit.get("convection", float(row[5]) if row[5] is not None else 0)
            convection = _number(raw or 0, "The convection temperature") or None
        conn.execute(
            "update recipe_references set min = %s, max = %s, convection = %s where id = %s",
            (lo, hi if hi > lo else None, convection, ref_id),
        )


OPERATIONS = {
    "add_equipment": _add_equipment,
    "resize_equipment": _resize_equipment,
    "remove_equipment": _remove_equipment,
    "base_pan": _base_pan,
    "line": _line,
    "remove_line": _remove_line,
    "use_line": _use_line,
    "accept_conversions": _accept_conversions,
    "step": _step,
    "reference": _reference,
}


def apply_edit(conn: Conn, recipe_id: int, edit: dict[str, Any]) -> None:
    """Make one Review edit to the Recipe's Working copy and move its version on. Raises
    ReviewError, leaving the caller to roll back, if the edit can't be made."""
    content = content_row(conn, recipe_id, lock=True)
    if content is None:
        raise ReviewError(404, "No such recipe.")
    content_id = content[0]
    before = load_parsed(conn, recipe_id)
    assert before is not None
    stage = conn.execute(
        "select state::text from publishing_stages where recipe_id = %s and stage = 'processing'",
        (recipe_id,),
    ).fetchone()
    if stage is not None and stage[0] != "done":
        raise ReviewError(409, "Processing hasn't finished, so there is nothing to review yet.")
    op = edit.get("op")
    try:
        if op == "basics":
            _basics(conn, recipe_id, content_id, edit)
        elif op in OPERATIONS:
            OPERATIONS[op](conn, content_id, edit)
        else:
            raise _invalid(f"Unknown edit {op!r}.")
    except (AttributeError, TypeError) as exc:
        # A field of the wrong shape (a string where an object belongs, say).
        raise _invalid("That edit isn't well formed.") from exc

    if op == "step":
        # Words Processing added for a proposed Base pan, which the Author has since edited
        # out, are no longer a Check item.
        conn.execute(
            "update recipe_equipment re set base_pan_added_words = '' where re.content_id = %s"
            " and re.base_pan_added_words <> '' and not exists (select 1 from method_steps m"
            " where m.content_id = re.content_id and m.level = 'hobbyist'"
            " and strpos(m.text, re.base_pan_added_words) > 0)",
            (content_id,),
        )

    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    # Refuse only what this edit breaks: a draft stored with a problem can still be edited.
    was = check_parse(before, before["pasted_text"] or "")
    found = check_parse(recipe, recipe["pasted_text"] or "")
    broken = [
        f"{name.replace('_', ' ')}: {', '.join(new)}"
        for name in BLOCKING
        if (new := [x for x in found[name] if x not in was[name]])
    ]
    if broken:
        raise _invalid(f"That would break the recipe ({'; '.join(broken)}).")
    conn.execute(
        "update recipe_contents set updated_at = clock_timestamp() where id = %s", (content_id,)
    )
    # Scales are recomputed after every edit (spec §7); overrides are kept.
    recompute_scales(conn, recipe_id)
