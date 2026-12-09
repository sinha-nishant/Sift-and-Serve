"""Review's edits (spec §6 "Review: what the Author can edit") as plain Python on the one recipe
model (`recipe_model.Recipe`): `apply_edit` takes a Recipe and one edit and returns the edited
copy, or raises `ReviewError` with what to tell the Author. It never changes its input and
touches no database, so the Author's Working copy (`review.py`, which then writes only what
changed) and the demo (in memory) share it.

Every rule an edit must keep is checked here, with its own message: the tables' constraints
stay as a backstop only. After the edit, the parse checks that keep a Recipe renderable rerun,
and an edit that would newly leave a `{rN}` with no Reference, a blank text or a bad Reference
is refused.

Ids in edits are the ones the view shows: "e<n>" for the Recipe's Equipment, "i<n>" for an
Ingredient line, "g<n>" for a group, "r<n>" for a Reference; Steps go by their number. A new
Equipment item takes the next free "e<n>", a new Reference the next number neither Hobbyist
nor Beginner's own References use.

The slug isn't part of the Working copy: `review.py` checks it against the other Recipes.
"""

import copy
import re
from collections.abc import Callable, Mapping
from typing import Any

from recipes_api.parse_checks import NEW_PLACEHOLDER, PLACEHOLDER, check_parse, suggested_text
from recipes_api.recipe_model import (
    Equipment,
    Lists,
    Measure,
    Recipe,
    by_name,
    category_of,
    join_missing,
    no_yield,
    split_missing,
    yield_of,
)
from recipes_api.revision_store import Revision

YIELD_KINDS = ("pieces", "servings", "amount", "whole_items")
EQUIPMENT_TYPES = ("shaped_pan", "counted", "pot", "other")
PAN_TYPES = ("shaped_pan", "counted", "pot")
MEASURE_KINDS = ("weight", "volume", "count")
VOLUME_UNITS = ("tsp", "tbsp", "cup")
LEVEL_NAMES = {"hobbyist": "Hobbyist", "beginner": "Beginner", "expert": "Expert"}

# Parse checks that an edit may not break: the Recipe couldn't be rendered or stored.
BLOCKING = ("undefined_placeholders", "blank_text", "bad_targets", "bad_ref_values", "bad_ids")

Revisions = Mapping[str, Revision]
Edit = Mapping[str, Any]


class ReviewError(Exception):
    """An edit the Author can't make: `status` 404, 409 or 422, with what to tell them."""

    def __init__(self, status: int, detail: str, **extra: Any) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.extra = extra


def _invalid(detail: str) -> ReviewError:
    return ReviewError(422, detail)


# ---------- where things are linked ----------


def linked_from(recipe: Recipe, revisions: Revisions, kind: str = "equipment") -> dict[str, list[str]]:
    """Where each of the Recipe's Equipment items (or, with kind "ingredient", Ingredient lines)
    is linked: Steps at every Expertise Level ("Hobbyist step 3", "Beginner step 2.1") and
    ingredient notes ("the note on Butter"). Keyed by the item's id."""
    targets = {r["id"]: r["target"] for r in recipe["refs"] if r["kind"] == kind}
    methods: dict[str, list[Any]] = {"hobbyist": list(recipe["method"])}
    methods |= {level: r.method for level, r in revisions.items()}
    texts: list[tuple[str, str]] = []
    for level in LEVEL_NAMES:
        for position, step in enumerate(methods.get(level, []), 1):
            where = f"{LEVEL_NAMES[level]} step {position}"
            texts.append((where, step["text"]))
            texts += [(f"{where}.{p}", t) for p, t in enumerate(step["substeps"], 1)]
    for group in recipe["groups"]:
        for line in group["lines"]:
            notes = (line["prep_note"], line["substitution_note"], line["no_measure_phrase"])
            texts += [(f"the note on {line['item']}", note) for note in notes]
    found: dict[str, list[str]] = {}
    for where, text in texts:
        for n in PLACEHOLDER.findall(text):
            target = targets.get(f"r{n}")
            if target is not None and where not in found.setdefault(target, []):
                found[target].append(where)
    return found


def next_ref_number(recipe: Recipe, revisions: Revisions) -> int:
    """One past every Reference number in use, Beginner's own included."""
    refs = [*recipe["refs"], *(r for revision in revisions.values() for r in revision.new_refs)]
    return max((int(r["id"][1:]) for r in refs), default=0) + 1


# ---------- reading an edit's fields ----------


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


def _list_id(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _find(items: list[Any], value: Any, prefix: str) -> Any:
    """The item with id `value` ("e12", "i5", "g3"), which must be this Recipe's."""
    if isinstance(value, str) and re.fullmatch(rf"{prefix}\d+", value):
        found = next((x for x in items if x["id"] == value), None)
        if found is not None:
            return found
    raise _invalid(f"Unknown item {value!r}.")


def _lines(recipe: Recipe) -> list[Any]:
    return [line for group in recipe["groups"] for line in group["lines"]]


# ---------- the operations, each changing its own copy ----------


def _basics(recipe: Recipe, edit: Edit, lists: Lists) -> None:
    """Title, Yield, Headnote, the active and total times (minutes) and Category. Only the
    fields the edit names change; a `yield`, `category`, `active_minutes` or `total_minutes`
    of null clears it."""
    if "title" in edit:
        recipe["title"] = _text(edit["title"], "The title", required=True).strip()
    if "headnote" in edit:
        recipe["headnote"] = _text(edit["headnote"], "The headnote")

    if "yield" in edit:
        y = edit["yield"]
        if y is None:
            recipe["yield"] = no_yield()
        else:
            quantity = _number(y.get("quantity"), "The yield")
            unit = _text(y.get("unit"), "The yield's unit", required=True).strip()
            plural = _text(y.get("unit_plural") or unit, "The yield's plural", required=True).strip()
            if quantity <= 0:
                raise _invalid("The yield must be more than 0.")
            if y.get("kind") not in YIELD_KINDS:
                raise _invalid("Pick what the yield counts: pieces, servings, an amount or whole items.")
            recipe["yield"] = yield_of({"quantity": quantity, "unit": unit, "unit_plural": plural, "kind": y["kind"]})
        unlisted, notes = split_missing(recipe["missing"])
        recipe["missing"] = join_missing(y is not None, unlisted, notes)

    for key in ("active_minutes", "total_minutes"):
        if key in edit:
            what = "The active time" if key == "active_minutes" else "The total time"
            value = edit[key]
            if value is not None:
                value = _number(value, what)
                if value <= 0:
                    raise _invalid(f"{what} must be more than 0 minutes.")
            recipe[key] = value
    active, total = recipe["active_minutes"], recipe["total_minutes"]
    times_edited = "active_minutes" in edit or "total_minutes" in edit
    if times_edited and active is not None and total is not None and active > total:
        raise _invalid("The active time can't be longer than the total time.")

    if "category" in edit:
        category = edit["category"]
        if isinstance(category, dict) and category.get("id") is not None:
            listed = next((c for c in lists["categories"] if c["id"] == _list_id(category["id"])), None)
            if listed is None:
                raise _invalid("That Category isn't on the list.")
            recipe["category"] = {"name": listed["name"], "is_new": False}
        elif isinstance(category, dict) and category.get("new") is not None:
            name = _text(category["new"], "The new Category", required=True).strip()
            recipe["category"] = category_of(name, lists)
        elif category is not None:
            raise _invalid("Pick a Category from the list, or name a new one.")
        else:
            recipe["category"] = {"name": "", "is_new": False}


def _check_size(item: Equipment, lists: Lists) -> None:
    listed = None if item["new"] else by_name(lists["equipment"], item["name"])
    sizes = listed["sizes"] if listed else []
    if item["size"] and sizes and item["size"] not in sizes:
        raise _invalid(f"A {item['name']} comes in {', '.join(sizes)}.")


def _add_equipment(recipe: Recipe, edit: Edit, lists: Lists) -> None:
    new = edit.get("new")
    if new is not None:
        name = _text(new.get("name"), "The new item's name", required=True).strip()
        type_ = new.get("type")
        size = _text(new.get("size", ""), "The size").strip()
        if type_ not in EQUIPMENT_TYPES:
            raise _invalid("Pick whether the new item is a pan, a counted item, a pot or another tool.")
        if type_ == "shaped_pan" and not size:
            raise _invalid("A new pan needs its size.")
        listed = by_name(lists["equipment"], name)
    else:
        listed = next((e for e in lists["equipment"] if e["id"] == _list_id(edit.get("equipment_id"))), None)
        if listed is None:
            raise _invalid("That item isn't on the Equipment list.")
        name, type_, size = listed["name"], listed["type"], ""
    if listed is not None:
        name, type_ = listed["name"], listed["type"]
    if by_name(recipe["equipment"], name) is not None:
        raise ReviewError(409, f"The {name} is already in this Recipe's Equipment.")
    number = max((int(e["id"][1:]) for e in recipe["equipment"]), default=0) + 1
    item: Equipment = {"id": f"e{number}", "name": name, "size": size, "type": type_, "new": listed is None}
    _check_size(item, lists)
    recipe["equipment"].append(item)
    # It was a Check item ("Equipment not on the list"); now it is on the Recipe.
    unlisted, notes = split_missing(recipe["missing"])
    unlisted = [x for x in unlisted if x.lower() != name.lower()]
    recipe["missing"] = join_missing(recipe["yield"]["quantity"] > 0, unlisted, notes)


def _resize_equipment(recipe: Recipe, edit: Edit, lists: Lists) -> None:
    item = _find(recipe["equipment"], edit.get("id"), "e")
    item["size"] = _text(edit.get("size", ""), "The size").strip()
    _check_size(item, lists)


def _remove_equipment(recipe: Recipe, edit: Edit, revisions: Revisions) -> None:
    item = _find(recipe["equipment"], edit.get("id"), "e")
    if recipe["base_pan"]["equipment_id"] == item["id"]:
        raise ReviewError(409, "The Base pan can't be removed. Resize it, or switch to No pan.")
    linked = linked_from(recipe, revisions).get(item["id"], [])
    if linked:
        raise ReviewError(409, f"Linked from {', '.join(linked)}. Edit those first.")
    recipe["equipment"].remove(item)
    # Its References are unused (no text links them), so they go with it.
    recipe["refs"] = [r for r in recipe["refs"] if not (r["kind"] == "equipment" and r["target"] == item["id"])]


def _base_pan(recipe: Recipe, edit: Edit) -> None:
    choice = edit.get("id")
    if choice == "none":
        recipe["base_pan"] = {"equipment_id": "none", "added_words": ""}
        return
    item = _find(recipe["equipment"], choice, "e")
    if item["type"] not in PAN_TYPES:
        raise _invalid("Only a pan can be the Base pan.")
    if recipe["base_pan"]["equipment_id"] != item["id"]:
        recipe["base_pan"] = {"equipment_id": item["id"], "added_words": ""}


def _measures(edit: Edit) -> tuple[list[dict[str, Any]], str]:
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


def _line(recipe: Recipe, edit: Edit) -> None:
    line = _find(_lines(recipe), edit.get("id"), "i")
    item = _text(edit.get("item"), "The ingredient", required=True).strip()
    plural = _text(edit.get("item_plural") or item, "The ingredient's plural").strip()
    notes = {
        key: _text(edit.get(key, ""), key.replace("_", " ")).strip()
        for key in ("brand", "prep_note", "substitution_note", "no_measure_phrase")
    }
    measures, primary = _measures(edit)
    old = {m["kind"]: m for m in line["measures"]}
    new: list[Measure] = []
    for m in measures:
        was = old.get(m["kind"])
        # A looked-up value keeps its source until the Author changes it; then it is theirs.
        kept = was is not None and (was["min"], was["max"], was["unit"]) == (m["min"], m["max"], m["unit"])
        new.append(
            {
                **m,  # type: ignore[typeddict-item]
                "source": was["source"] if kept and was else None,
                "source_note": was["source_note"] if kept and was else None,
            }
        )
    line.update(
        item=item,
        item_plural=plural,
        optional=bool(edit.get("optional")),
        primary=primary,
        measures=new,
        **notes,
    )


def _remove_line(recipe: Recipe, edit: Edit, revisions: Revisions) -> None:
    """"Remove from list" for a line no step uses (an Issues panel Must fix). A line that a
    Step or note links to stays; a group left with no lines goes too, unless a Reference
    points at the group."""
    line = _find(_lines(recipe), edit.get("id"), "i")
    linked = linked_from(recipe, revisions, "ingredient").get(line["id"], [])
    if linked:
        uses = " and ".join([", ".join(linked[:-1]), linked[-1]] if len(linked) > 1 else linked)
        raise ReviewError(409, f"{line['item']} is used by {uses}. Edit those steps first.")
    group = next(g for g in recipe["groups"] if line in g["lines"])
    group["lines"].remove(line)
    recipe["refs"] = [r for r in recipe["refs"] if not (r["kind"] == "ingredient" and r["target"] == line["id"])]
    recipe["unused_lines"] = [s for s in recipe["unused_lines"] if s["line_id"] != line["id"]]
    if not group["lines"] and not any(r["kind"] == "group" and r["target"] == group["id"] for r in recipe["refs"]):
        recipe["groups"].remove(group)


def _use_line(recipe: Recipe, edit: Edit, revisions: Revisions) -> None:
    """Accept Processing's suggestion for a line no step uses (an Issues panel Must fix): its
    Step (or Sub-step) takes the suggested text, with a new Reference to the whole line where
    `{new}` was. A suggestion goes once its Step changes."""
    line = _find(_lines(recipe), edit.get("id"), "i")
    suggestion = next((s for s in recipe["unused_lines"] if s["line_id"] == line["id"]), None)
    if suggestion is None:
        raise ReviewError(409, "There is no suggestion for that line any more. Edit the steps instead.")
    number = next_ref_number(recipe, revisions)
    recipe["refs"].append(
        {
            "id": f"r{number}",
            "kind": "ingredient",
            "target": line["id"],
            "fraction": 1.0,
            "min": 0.0,
            "max": 0.0,
            "unit": "",
            "convection": 0.0,
        }
    )
    text = suggestion["step_text"].replace(NEW_PLACEHOLDER, f"{{r{number}}}")
    step = recipe["method"][suggestion["step_number"] - 1]
    if suggestion["substep_number"]:
        step["substeps"][suggestion["substep_number"] - 1] = text
    else:
        step["text"] = text
    recipe["unused_lines"].remove(suggestion)


def _accept_estimate(recipe: Recipe, edit: Edit) -> None:
    """Accept for an estimated value's Check item: the Author keeps Processing's estimate."""
    field = edit.get("field")
    if not isinstance(field, str) or field not in recipe["estimates"]:
        raise ReviewError(409, "That value isn't an estimate waiting to be checked.")
    del recipe["estimates"][field]


def _estimated_values(recipe: Recipe) -> dict[str, Any]:
    """What each estimate is about, to tell when an edit changed it."""
    pan_id = recipe["base_pan"]["equipment_id"]
    pan = next((e for e in recipe["equipment"] if e["id"] == pan_id), None)
    return {
        "yield": recipe["yield"],
        "total_time": recipe["total_minutes"],
        "active_time": recipe["active_minutes"],
        "pan_size": (pan_id, pan["size"] if pan else ""),
    }


def _accept_conversions(recipe: Recipe) -> None:
    """Accept for "Review all ingredient conversions" (a Check item): the Author has looked at
    the looked-up measurements marked in the ingredients list. A new lookup asks again."""
    recipe["conversions_reviewed"] = True


def _step(recipe: Recipe, edit: Edit) -> None:
    number = edit.get("number")
    if not (isinstance(number, int) and not isinstance(number, bool) and 1 <= number <= len(recipe["method"])):
        raise _invalid(f"There is no step {number}.")
    text = _text(edit.get("text"), f"Step {number}", required=True).strip()
    substeps = edit.get("substeps") or []
    if not isinstance(substeps, list):
        raise _invalid("Sub-steps must be a list.")
    subs = [_text(s, f"A sub-step of step {number}", required=True).strip() for s in substeps]
    recipe["method"][number - 1] = {"text": text, "substeps": subs}
    # Words Processing added for a proposed Base pan, which the Author has since edited out,
    # are no longer a Check item.
    words = recipe["base_pan"]["added_words"]
    if words and not any(words in s["text"] for s in recipe["method"]):
        recipe["base_pan"]["added_words"] = ""


def _reference(recipe: Recipe, edit: Edit) -> None:
    ref_id = edit.get("id")
    ref = next((r for r in recipe["refs"] if r["id"] == ref_id), None) if isinstance(ref_id, str) else None
    if ref is None or not re.fullmatch(r"r\d+", str(ref_id)):
        raise _invalid(f"Unknown link {ref_id!r}.")
    kind, target = ref["kind"], edit.get("target")
    if kind == "ingredient":
        if target is not None:
            ref["target"] = _find(_lines(recipe), target, "i")["id"]
        fraction = _number(edit.get("fraction", ref["fraction"]), "The amount used")
        if not 0 < fraction <= 1:
            raise _invalid("The amount used is a fraction of the line, up to all of it.")
        ref["fraction"] = fraction
    elif kind == "group":
        if target is not None:
            ref["target"] = _find(recipe["groups"], target, "g")["id"]
    elif kind == "equipment":
        if target is not None:
            ref["target"] = _find(recipe["equipment"], target, "e")["id"]
    else:
        lo = _number(edit.get("min", ref["min"]), "The value")
        if "max" not in edit:
            hi = ref["max"] if ref["max"] > ref["min"] else lo
        else:
            # An explicit null means one value, not a range.
            hi = lo if edit["max"] is None else _number(edit["max"], "The value")
        if lo < 0 or hi < lo:
            raise _invalid("A value can't be negative, and a range must go up.")
        if kind in ("temperature", "duration") and lo <= 0:
            raise _invalid(f"A {kind} must be more than 0.")
        convection = 0.0
        if kind == "temperature":
            convection = _number(edit.get("convection", ref["convection"]) or 0, "The convection temperature")
        ref["min"], ref["max"], ref["convection"] = lo, hi, convection
        if kind == "fixed_amount" and "unit" in edit:
            # The words after the number, shown as written: "cups of water".
            ref["unit"] = re.sub(r"\s+", " ", _text(edit["unit"], "The amount's words")).strip()


OPERATIONS: dict[str, Callable[[Recipe, Edit, Revisions, Lists], None]] = {
    "basics": lambda r, e, _v, lists: _basics(r, e, lists),
    "add_equipment": lambda r, e, _v, lists: _add_equipment(r, e, lists),
    "resize_equipment": lambda r, e, _v, lists: _resize_equipment(r, e, lists),
    "remove_equipment": lambda r, e, v, _l: _remove_equipment(r, e, v),
    "base_pan": lambda r, e, _v, _l: _base_pan(r, e),
    "line": lambda r, e, _v, _l: _line(r, e),
    "remove_line": lambda r, e, v, _l: _remove_line(r, e, v),
    "use_line": lambda r, e, v, _l: _use_line(r, e, v),
    "accept_conversions": lambda r, _e, _v, _l: _accept_conversions(r),
    "accept_estimate": lambda r, e, _v, _l: _accept_estimate(r, e),
    "step": lambda r, e, _v, _l: _step(r, e),
    "reference": lambda r, e, _v, _l: _reference(r, e),
}


def apply_edit(recipe: Recipe, revisions: Revisions, edit: Edit, lists: Lists) -> Recipe:
    """The Recipe with one Review edit made, or ReviewError if it can't be."""
    op = edit.get("op")
    operation = OPERATIONS.get(op) if isinstance(op, str) else None
    if operation is None:
        raise _invalid(f"Unknown edit {op!r}.")
    after = copy.deepcopy(recipe)
    try:
        operation(after, edit, revisions, lists)
    except (AttributeError, TypeError, KeyError) as exc:
        # A field of the wrong shape (a string where an object belongs, say).
        raise _invalid("That edit isn't well formed.") from exc

    # An estimate the Author changed is theirs now: its Check item goes.
    was_values, now_values = _estimated_values(recipe), _estimated_values(after)
    after["estimates"] = {k: v for k, v in after["estimates"].items() if was_values[k] == now_values[k]}

    # A suggestion is offered only while its Step reads as it did.
    after["unused_lines"] = [
        s
        for s in after["unused_lines"]
        if suggested_text(after, s["step_number"], s["substep_number"])
        == suggested_text(recipe, s["step_number"], s["substep_number"])
    ]
    # Refuse only what this edit breaks: a draft stored with a problem can still be edited.
    was = check_parse(recipe, recipe["pasted_text"] or "")
    found = check_parse(after, after["pasted_text"] or "")
    broken = [
        f"{name.replace('_', ' ')}: {', '.join(new)}"
        for name in BLOCKING
        if (new := [x for x in found[name] if x not in was[name]])
    ]
    if broken:
        raise _invalid(f"That would break the recipe ({'; '.join(broken)}).")
    return after
