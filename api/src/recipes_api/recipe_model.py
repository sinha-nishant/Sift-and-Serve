"""The one model of a Recipe's Working copy: what Processing produces once normalized, what
`working_copy.load_parsed` reads back, what Review's edits (`edits.py`) change, and what the
demo keeps in memory.

Ids are strings: "e<n>" for the Recipe's Equipment, "g<n>" for a group, "i<n>" for an
Ingredient line, "r<n>" for a Reference (texts hold `{rN}` placeholders). Stored, the number
is the row's id (a Reference's is its `ref_number`); in memory, Processing's own.

`missing` keeps Processing's three kinds of note in one list, as the Issues panel reads it:
"yield" while the yield is blank, "equipment not in list: <name>" for a tool Processing found
no list item for, and any other note. `split_missing` takes them apart for storing.

`normalize` turns Processing's raw result (`parse_prompt.RECIPE_SCHEMA`, checked by
`parse_checks.check_parse`), or a stored or snapshot Recipe, into this model with every
default filled in and text stripped as the tables store it. Raw results stay plain dicts
until then: the checks read either shape.
"""

from collections.abc import Iterable, Mapping
from typing import Any, TypedDict

from recipes_api.parse_checks import use_suggestions


class Yield(TypedDict):
    quantity: float  # 0 while blank
    unit: str
    unit_plural: str
    kind: str  # pieces, servings, amount or whole_items


class Category(TypedDict):
    name: str  # "" while none is picked
    is_new: bool  # proposed: joins the list at Publish


class Equipment(TypedDict):
    id: str
    name: str
    size: str
    type: str  # shaped_pan, counted, pot or other
    new: bool  # proposed for the Equipment list: joins it at Publish


class BasePan(TypedDict):
    equipment_id: str  # an Equipment id, or "none"
    added_words: str  # words Processing added to a Step for the pan, until the Author edits them out


class Measure(TypedDict):
    kind: str  # weight, volume or count
    min: float
    max: float  # min when it isn't a range
    unit: str
    unit_plural: str
    source: str | None  # where a looked-up value came from; None for the Author's own
    source_note: str | None


class Line(TypedDict):
    id: str
    item: str
    item_plural: str
    brand: str
    prep_note: str
    substitution_note: str
    optional: bool
    liquid: bool
    no_measure_phrase: str
    primary: str  # a measure kind, or "none"
    measures: list[Measure]


class Group(TypedDict):
    id: str
    name: str
    lines: list[Line]


class Reference(TypedDict):
    id: str
    kind: str  # ingredient, group, equipment, temperature, duration or size
    target: str  # a line, group or Equipment id for those kinds, else ""
    fraction: float  # of the line, for an ingredient; else 0
    min: float
    max: float
    unit: str
    convection: float  # a temperature's convection value; 0 for none


class Step(TypedDict):
    text: str
    substeps: list[str]


class MovedAction(TypedDict):
    source_text: str
    step_number: int


class ClearedMention(TypedDict):
    """An ingredient word Processing judged not to name its line in this text ("the oil" once
    it is a batter): the flag is cleared while the text is unchanged."""

    text: str
    word: str


class Suggestion(TypedDict):
    """Processing's suggestion for a line no Step uses, offered while its Step is unchanged."""

    line_id: str
    step_number: int
    substep_number: int  # 0 for the Step itself
    suggestion: str
    step_text: str  # the Step's new text, with `{new}` where the line's Reference goes


# Functional syntax: "yield" is a Python keyword.
Recipe = TypedDict(
    "Recipe",
    {
        "title": str,
        "headnote": str,
        "yield": Yield,
        "category": Category,
        "active_minutes": float | None,  # the Author's; None until filled in
        "total_minutes": float | None,
        "conversions_reviewed": bool,  # the Author accepted the looked-up conversions
        # Values Processing estimated and the Author hasn't yet accepted or changed: field
        # ("yield", "total_time", "active_time", "pan_size") → the estimate's basis.
        "estimates": dict[str, str],
        "equipment": list[Equipment],
        "base_pan": BasePan,
        "groups": list[Group],
        "refs": list[Reference],
        "method": list[Step],
        "moved_actions": list[MovedAction],
        "unused_lines": list[Suggestion],
        "cleared_mentions": list[ClearedMention],
        "missing": list[str],
        "pasted_text": str | None,
    },
)


Lists = Mapping[str, list[dict[str, Any]]]
"""The Category and Equipment lists, as Review shows them: `{"categories": [{id, name}],
"equipment": [{id, name, type, sizes}]}`."""

UNLISTED = "equipment not in list"
ESTIMATE_FIELDS = ("yield", "total_time", "active_time", "pan_size")


def split_missing(missing: list[str]) -> tuple[list[str], list[str]]:
    """The tools with no list item, and the other notes ("yield" is neither: it follows the
    yield itself)."""
    unlisted, notes = [], []
    for note in missing:
        if note.lower().startswith(UNLISTED):
            unlisted.append(note.split(":", 1)[-1].strip())
        elif note.strip().lower() != "yield":
            notes.append(note)
    return unlisted, notes


def join_missing(has_yield: bool, unlisted: list[str], notes: list[str]) -> list[str]:
    return (
        ([] if has_yield else ["yield"])
        + [f"{UNLISTED}: {tool}" for tool in unlisted]
        + notes
    )


def has_yield(y: Mapping[str, Any]) -> bool:
    return bool(y["quantity"] > 0 and y["unit"].strip() and y["unit_plural"].strip())


def _num(value: Any) -> float:
    return 0.0 if value is None else float(value)


def by_name(items: Iterable[Mapping[str, Any]], name: str) -> Any:
    """The item called `name`, case aside, or None."""
    return next((x for x in items if x["name"].lower() == name.strip().lower()), None)


def category_of(name: str, lists: Lists) -> Category:
    """A Category by name: the list's own spelling, or a new one; blank for none."""
    listed = by_name(lists["categories"], name)
    if listed is not None:
        return {"name": listed["name"], "is_new": False}
    return {"name": name.strip(), "is_new": bool(name.strip())}


def _measure(m: Mapping[str, Any]) -> Measure:
    lo = float(m["min"])
    return {
        "kind": m["kind"],
        "min": lo,
        "max": max(lo, _num(m.get("max", lo))),
        "unit": m["unit"].strip(),
        "unit_plural": m["unit_plural"].strip(),
        "source": m.get("source"),
        "source_note": m.get("source_note"),
    }


def _line(line: Mapping[str, Any]) -> Line:
    return {
        "id": line["id"],
        "item": line["item"].strip(),
        "item_plural": line["item_plural"].strip(),
        "brand": line["brand"].strip(),
        "prep_note": line["prep_note"].strip(),
        "substitution_note": line["substitution_note"].strip(),
        "optional": bool(line["optional"]),
        "liquid": bool(line["liquid"]),
        "no_measure_phrase": line["no_measure_phrase"].strip(),
        "primary": line["primary"] if line["measures"] else "none",
        "measures": [_measure(m) for m in line["measures"]],
    }


def _reference(ref: Mapping[str, Any]) -> Reference:
    kind = ref["kind"]
    has_value = kind not in ("ingredient", "group", "equipment")
    lo = _num(ref.get("min")) if has_value else 0.0
    return {
        "id": ref["id"],
        "kind": kind,
        "target": "" if has_value else ref["target"],
        "fraction": _num(ref.get("fraction")) if kind == "ingredient" else 0.0,
        "min": lo,
        "max": max(lo, _num(ref.get("max"))) if has_value else 0.0,
        "unit": ref["unit"].strip() if has_value else "",
        "convection": _num(ref.get("convection")) if kind == "temperature" else 0.0,
    }


def normalize(parsed: Mapping[str, Any], lists: Lists) -> Recipe:
    """`parsed` as this model: a raw Processing result, or a Recipe read back or snapshotted.
    Equipment takes its type from the list (a proposed item keeps its own), the Category the
    list's spelling, and suggestions their stored form. Times the result doesn't carry are None,
    as Processing never sets them."""
    y = parsed["yield"]
    yielded = has_yield(y)
    unlisted, notes = split_missing(list(parsed.get("missing", [])))
    equipment: list[Equipment] = []
    for item in parsed["equipment"]:
        listed = by_name(lists["equipment"], item["name"])
        equipment.append(
            {
                "id": item["id"],
                "name": item["name"].strip() if listed is None else listed["name"],
                "size": item["size"].strip(),
                "type": (item.get("type") or "other") if listed is None else listed["type"],
                "new": listed is None,
            }
        )
    base = parsed["base_pan"]
    method: list[Step] = [
        {"text": s["text"].strip(), "substeps": [x.strip() for x in s["substeps"]]} for s in parsed["method"]
    ]
    recipe: Recipe = {
        "title": parsed["title"].strip(),
        "headnote": parsed["headnote"],
        "yield": yield_of(y) if yielded else no_yield(),
        "category": category_of(parsed["category"]["name"], lists),
        "active_minutes": _minutes(parsed.get("active_minutes")),
        "total_minutes": _minutes(parsed.get("total_minutes")),
        "conversions_reviewed": bool(parsed.get("conversions_reviewed", False)),
        "estimates": {
            k: str(v) for k, v in (parsed.get("estimates") or {}).items() if k in ESTIMATE_FIELDS
        },
        "equipment": equipment,
        "base_pan": {
            "equipment_id": base["equipment_id"],
            "added_words": base["added_words"].strip() if base["equipment_id"] != "none" else "",
        },
        "groups": [
            {"id": g["id"], "name": g["name"].strip(), "lines": [_line(x) for x in g["lines"]]}
            for g in parsed["groups"]
        ],
        "refs": [_reference(r) for r in parsed["refs"]],
        "method": method,
        "moved_actions": [
            {"source_text": m["source_text"], "step_number": int(m["step_number"])}
            for m in parsed["moved_actions"]
        ],
        "unused_lines": [],
        "cleared_mentions": [
            {"text": c["text"], "word": c["word"]} for c in parsed.get("cleared_mentions", [])
        ],
        "missing": join_missing(yielded, unlisted, notes),
        "pasted_text": parsed.get("pasted_text"),
    }
    recipe["unused_lines"] = [
        {
            "line_id": s["line_id"],
            "step_number": s["step_number"],
            "substep_number": s["substep_number"],
            "suggestion": s["suggestion"],
            "step_text": s["step_text"],
        }
        for s in use_suggestions({**recipe, "unused_lines": parsed.get("unused_lines", [])}).values()
    ]
    return recipe


def yield_of(y: Mapping[str, Any]) -> Yield:
    return {
        "quantity": float(y["quantity"]),
        "unit": y["unit"].strip(),
        "unit_plural": (y.get("unit_plural") or y["unit"]).strip(),
        "kind": y.get("kind") or "pieces",
    }


def no_yield() -> Yield:
    return {"quantity": 0.0, "unit": "", "unit_plural": "", "kind": "pieces"}


def _minutes(value: Any) -> float | None:
    return float(value) if value else None
