"""The parse checks (spec §4.4) and the Review issues they feed (spec §6), as pure functions.

They work on a *parsed Recipe*: the dict Processing returns (`parse_prompt.RECIPE_SCHEMA`), or
the same shape read back from the Working copy (`working_copy.load_parsed`). Ids are strings
("g1", "i3", "e2"); References are "rN", and texts hold `{rN}` placeholders.

- `check_parse` is the gate after each Processing attempt. A failure is retried once with the
  errors fed back; what still fails is an Issues panel item in its `CHECK_TIERS` tier. The
  `STRUCTURAL` ones also mean the result can't be stored, so the stage fails.
- `unreferenced_names` (an ingredient named in a Step without a Reference) is a heuristic: a
  Check item only, never a retry and never a Must fix.
- `review_issues` lists the Issues panel's items for Review, each with where it can be fixed:
  the ones from the Working copy itself, and every failing parse check. No check is hidden.
"""

import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from recipes_api.parse_prompt import COUNTED, EQUIPMENT_NAMES, PAN_SIZES, POTS

ParsedRecipe = Mapping[str, Any]
RawRecipe = dict[str, Any]  # Processing's answer, before `recipe_model.normalize`

PLACEHOLDER = re.compile(r"\{r(\d+)\}")
REF_ID = re.compile(r"r([1-9]\d*)")
# Digits, and the vulgar fractions `\d` doesn't match.
DIGIT = re.compile(r"[\d½⅓⅔¼¾⅛⅜⅝⅞⅕⅖⅗⅘⅙⅚]")
STATE_WORDS = [
    "hot",
    "cold",
    "warm",
    "lukewarm",
    "room temperature",
    "softened",
    "melted",
    "browned",
    "toasted",
    "crushed",
    "chopped",
    "minced",
    "grated",
    "sifted",
    "beaten",
    "peeled",
    "sliced",
    "ripe",
]
OVEN = re.compile(r"\b(oven|bake|baking|roast)\b", re.I)
VOLUME_UNITS = {"tsp", "tbsp", "cup"}
REF_UNITS = {"temperature": "F", "duration": "min", "size": "inch"}
TARGET_KINDS = {"ingredient", "group", "equipment"}

# Failures that mean the result can't be stored in the normalized tables.
STRUCTURAL = frozenset(
    {
        "bad_ids",
        "blank_text",
        "bad_targets",
        "bad_ref_values",
        "repeated_measure_kinds",
        "bad_measures",
        "equipment_name_not_in_list",
        "bad_base_pan",
    }
)

Tier = Literal["must_fix", "check", "fyi"]

# The Issues panel tier of each parse check (spec §6): Must fix where Publish would put a Recipe
# live that can't be rendered or scaled, FYI for the Author's own headnote, Check for the rest.
CHECK_TIERS: dict[str, Tier] = {
    "bad_ids": "must_fix",
    "blank_text": "must_fix",
    "undefined_placeholders": "must_fix",
    "unused_references": "check",
    "bad_targets": "must_fix",
    "bad_ref_values": "must_fix",
    "article_before_duration": "check",
    "stray_digits": "check",
    "repeated_measure_kinds": "must_fix",
    "bad_measures": "must_fix",
    "headnote_not_exact": "fyi",
    "equipment_name_not_in_list": "check",
    "pan_size_not_standard": "check",
    "bad_base_pan": "must_fix",
    "moved_action_bad_step": "check",
    "item_names_not_clean": "check",
    "markdown_emphasis": "check",
}

_DATA_DETECTOR_LINK = re.compile(r"\[([^\]]+)\]\(x-apple-data-detectors://[^)]*\)")


def clean_pasted_text(text: str) -> str:
    """The Author's text as Processing sees it: Apple Notes' data-detector links unwrapped
    ("[375F](x-apple-data-detectors://…)" → "375F"), line endings normalized, ends trimmed."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _DATA_DETECTOR_LINK.sub(r"\1", text).strip()


# ---------- the schema's shape ----------


def shape_errors(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Where `value` breaks the strict schema (types, enums, required and extra keys). Strict
    structured outputs should never break it; a result that does is retried once."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{path}: not an object"]
        errors = [f"{path}: missing {k}" for k in schema["required"] if k not in value]
        errors += [f"{path}: unexpected {k}" for k in value if k not in schema["properties"]]
        for key, sub in schema["properties"].items():
            if key in value:
                errors += shape_errors(value[key], sub, f"{path}.{key}")
        return errors
    if kind == "array":
        if not isinstance(value, list):
            return [f"{path}: not an array"]
        return [e for i, item in enumerate(value) for e in shape_errors(item, schema["items"], f"{path}[{i}]")]
    if kind == "string":
        if not isinstance(value, str):
            return [f"{path}: not a string"]
        if "enum" in schema and value not in schema["enum"]:
            return [f"{path}: {value!r} not allowed"]
        return []
    if kind == "number":
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        return [] if ok else [f"{path}: not a number"]
    if kind == "boolean":
        return [] if isinstance(value, bool) else [f"{path}: not a boolean"]
    raise ValueError(f"unknown schema type {kind}")


# ---------- walking a parsed Recipe ----------


def lines_of(recipe: ParsedRecipe) -> list[dict[str, Any]]:
    return [line for group in recipe["groups"] for line in group["lines"]]


def step_texts(recipe: ParsedRecipe) -> Iterator[tuple[str, str]]:
    for i, step in enumerate(recipe["method"], 1):
        yield f"step {i}", step["text"]
        for j, sub in enumerate(step["substeps"], 1):
            yield f"step {i}.{j}", sub


def note_texts(recipe: ParsedRecipe) -> Iterator[tuple[str, str]]:
    for line in lines_of(recipe):
        for key in ("prep_note", "substitution_note", "no_measure_phrase"):
            if line[key]:
                yield f"{line['item']} {key.replace('_', ' ')}", line[key]


def all_texts(recipe: ParsedRecipe) -> list[tuple[str, str]]:
    return [*step_texts(recipe), *note_texts(recipe)]


def refs_by_id(recipe: ParsedRecipe) -> dict[str, dict[str, Any]]:
    return {ref["id"]: ref for ref in recipe["refs"]}


def used_placeholders(recipe: ParsedRecipe) -> set[str]:
    return {f"r{n}" for _, text in all_texts(recipe) for n in PLACEHOLDER.findall(text)}


# ---------- the parse checks ----------


def check_parse(recipe: ParsedRecipe, source: str) -> dict[str, list[str]]:
    """Every parse check, by name: what each found (empty lists pass)."""
    refs = refs_by_id(recipe)
    texts = all_texts(recipe)
    used = used_placeholders(recipe)
    lines = lines_of(recipe)
    targets = {
        "ingredient": {line["id"] for line in lines},
        "group": {group["id"] for group in recipe["groups"]},
        "equipment": {item["id"] for item in recipe["equipment"]},
    }
    equipment = {item["id"]: item for item in recipe["equipment"]}

    all_ids = [x["id"] for x in [*recipe["groups"], *lines, *recipe["equipment"], *recipe["refs"]]]
    bad_ids = sorted({i for i, n in Counter(all_ids).items() if n > 1})
    bad_ids += [r["id"] for r in recipe["refs"] if not REF_ID.fullmatch(r["id"])]

    blank = [] if recipe["title"].strip() else ["title"]
    blank += [where for where, text in step_texts(recipe) if not text.strip()]
    blank += [f"line {line['id']} item" for line in lines if not line["item"].strip() or not line["item_plural"].strip()]

    bad_targets = []
    bad_values = []
    for ref in recipe["refs"]:
        kind = ref["kind"]
        if kind in TARGET_KINDS:
            if ref["target"] not in targets[kind]:
                bad_targets.append(f"{ref['id']} ({kind} → {ref['target'] or 'nothing'})")
            if kind == "ingredient" and not 0 < ref["fraction"] <= 1:
                bad_targets.append(f"{ref['id']} fraction {ref['fraction']:g}")
        else:
            if ref["min"] < 0 or ref["max"] < ref["min"]:
                bad_values.append(f"{ref['id']} {kind} {ref['min']:g}–{ref['max']:g}")
            if kind in REF_UNITS and ref["unit"] != REF_UNITS[kind]:
                bad_values.append(f"{ref['id']} {kind} unit {ref['unit']!r}")

    articles = [
        f"{where}: “{m[0]}”"
        for where, text in texts
        for m in re.finditer(r"\b(?:a|an|the)\s+\{r(\d+)\}", text, re.I)
        if refs.get(f"r{m[1]}", {}).get("kind") == "duration"
    ]
    stray = [f"{where}: {text}" for where, text in texts if DIGIT.search(PLACEHOLDER.sub("", text))]

    repeated = [
        f"{line['item']}: {kind}"
        for line in lines
        for kind, n in Counter(m["kind"] for m in line["measures"]).items()
        if n > 1
    ]
    bad_measures = []
    for line in lines:
        kinds = {m["kind"] for m in line["measures"]}
        if line["primary"] == "none" and kinds:
            bad_measures.append(f"{line['item']}: measures but no primary")
        if line["primary"] != "none" and line["primary"] not in kinds:
            bad_measures.append(f"{line['item']}: primary {line['primary']} has no measure")
        for m in line["measures"]:
            unit_ok = {
                "weight": m["unit"] == "g",
                "volume": m["unit"] in VOLUME_UNITS,
                "count": bool(m["unit"].strip() and m["unit_plural"].strip()),
            }[m["kind"]]
            if not unit_ok:
                bad_measures.append(f"{line['item']}: {m['kind']} unit {m['unit']!r}")
            if m["min"] <= 0 or m["max"] < m["min"]:
                bad_measures.append(f"{line['item']}: {m['min']:g}–{m['max']:g} {m['unit']}")

    headnote = recipe["headnote"].strip()
    headnote_bad = [headnote[:120]] if headnote and headnote not in source else []

    # A Working copy's Equipment says whether it is on the list (which grows at each Publish)
    # and its type; a Processing result is checked against the list Processing was given.
    not_listed = [item["name"] for item in recipe["equipment"] if not _listed(item)]
    bad_sizes = [
        f"{item['name']} {item['size']!r}"
        for item in recipe["equipment"]
        if item["size"] and PAN_SIZES.get(item["name"]) and item["size"] not in PAN_SIZES[item["name"]]
    ]

    base = recipe["base_pan"]
    bad_base = []
    if base["equipment_id"] != "none":
        pan = equipment.get(base["equipment_id"])
        if pan is None:
            bad_base.append(f"{base['equipment_id']} isn't in the Equipment list")
        elif not _is_pan(pan):
            bad_base.append(f"{pan['name']} isn't a pan")
    elif base["added_words"]:
        bad_base.append("a proposal without a pan")
    added = base["added_words"].strip()
    if added and not any(added in text for _, text in step_texts(recipe)):
        bad_base.append(f"the added words “{added}” aren't in any Step")

    n_steps = len(recipe["method"])
    bad_moves = [
        f"step {m['step_number']:g}: {m['source_text']}"
        for m in recipe["moved_actions"]
        if not (1 <= m["step_number"] <= n_steps and float(m["step_number"]).is_integer())
    ]

    unclean = [
        line["item"]
        for line in lines
        if "(" in line["item"]
        or re.search(r"[^\x00-\x7F’'éèêàâçñüöäîïôûãõÉ%\-]", line["item"])
        or any(re.search(rf"(?<![\w-]){w}(?![\w-])", line["item"], re.I) for w in STATE_WORDS)
    ]
    emphasis = [where for where, text in texts if re.search(r"\*\*|__|(?<![\w\\])[*_](?=\w)", text)]

    return {
        "bad_ids": bad_ids,
        "blank_text": blank,
        "undefined_placeholders": sorted(used - set(refs)),
        "unused_references": sorted(set(refs) - used),
        "bad_targets": bad_targets,
        "bad_ref_values": bad_values,
        "article_before_duration": articles,
        "stray_digits": stray,
        "repeated_measure_kinds": repeated,
        "bad_measures": bad_measures,
        "headnote_not_exact": headnote_bad,
        "equipment_name_not_in_list": not_listed,
        "pan_size_not_standard": bad_sizes,
        "bad_base_pan": bad_base,
        "moved_action_bad_step": bad_moves,
        "item_names_not_clean": unclean,
        "markdown_emphasis": emphasis,
    }


def _listed(item: dict[str, Any]) -> bool:
    return not item["new"] if "new" in item else item["name"] in EQUIPMENT_NAMES


def _is_pan(item: dict[str, Any]) -> bool:
    if "type" in item:
        return item["type"] in ("shaped_pan", "counted", "pot")
    return item["name"] in PAN_SIZES or item["name"] in (*COUNTED, *POTS)


def _is_pot(item: dict[str, Any]) -> bool:
    """A saucepan or pot: a stovetop Base pan, which needs no size."""
    return item["type"] == "pot" if "type" in item else item["name"] in POTS


def pasted_source(recipe: ParsedRecipe) -> str:
    """What a Working copy's checks compare against: its pasted text. Pending changes copied
    from the live content have none (the paste isn't kept at Publish), so there is nothing to
    hold the Headnote to: it is compared with itself."""
    pasted = recipe.get("pasted_text")
    return recipe["headnote"] if pasted is None else str(pasted)


def live_checks(recipe: ParsedRecipe) -> dict[str, list[str]]:
    """The parse checks failing on a Working copy as it is now (against its `pasted_text`)."""
    return failures(check_parse(recipe, pasted_source(recipe)))


def failures(checks: dict[str, list[str]]) -> dict[str, list[str]]:
    return {name: found for name, found in checks.items() if found}


def failure_count(checks: dict[str, list[str]]) -> int:
    return sum(len(found) for found in checks.values())


def is_storable(checks: dict[str, list[str]]) -> bool:
    return not any(checks.get(name) for name in STRUCTURAL)


# ---------- ingredients named without a Reference (a Check item) ----------

# Words too generic to stand for one line on their own.
_ADJECTIVES = {
    "all-purpose", "whole", "fine", "dark", "light", "brown", "powdered", "granulated",
    "unsalted", "salted", "instant", "dry", "low-moisture", "black", "kosher", "baking",
    "fresh", "large", "cold-pressed", "dutch-process", "sea", "pure", "ground",
}  # fmt: skip


def _name_variants(recipe: ParsedRecipe) -> dict[str, set[str]]:
    """Names an Ingredient line can be mentioned by: its item and plural, plus its first and
    last word when no other line has that word (so "sugar" is skipped with three sugars)."""
    lines = lines_of(recipe)

    def words(line: dict[str, Any]) -> list[str]:
        return str(line["item"]).lower().split()

    counts = Counter(w for line in lines for w in set(words(line)))
    out: dict[str, set[str]] = {}
    for line in lines:
        ws = words(line)
        names = {line["item"].lower(), line["item_plural"].lower()}
        for w in {ws[0], ws[-1]} if ws else set():
            if w not in _ADJECTIVES and len(w) >= 3 and counts[w] == 1 and not DIGIT.search(w):
                names |= {w, w + "s"}
        out[line["id"]] = names
    return out


def unreferenced_names(recipe: ParsedRecipe) -> list[str]:
    """Ingredients named in a Step or note as plain words. Skips Method headings (a short Step
    text over Sub-steps), a line's own notes, and the thing a fixed amount measures (its own
    words, "cups of water", or in older parses the word after it, "{r9} of water": that amount,
    not the Water line), along with that word later in the same Step
    and its Sub-steps ("heat the water"), and words Processing cleared in that very text
    (`cleared_mentions`: "the oil" naming a batter)."""
    cleared = {(c["text"], c["word"].lower()) for c in recipe.get("cleared_mentions", [])}
    refs = refs_by_id(recipe)
    variants = _name_variants(recipe)
    headings = {
        s["text"]
        for s in recipe["method"]
        if s["substeps"] and len(s["text"].split()) <= 5 and not PLACEHOLDER.search(s["text"])
    }
    own_notes = {
        (line["id"], line[key])
        for line in lines_of(recipe)
        for key in ("prep_note", "substitution_note", "no_measure_phrase")
    }
    found = []
    # The words fixed amounts have named so far, by Step: "step 3.2" and "step 3.3" share "3".
    amount_words: dict[str, set[str]] = {}

    def skip_amount(m: re.Match[str], step: str) -> str:
        if refs.get(f"r{m[1]}", {}).get("kind") != "fixed_amount":
            return m[0]
        amount_words.setdefault(step, set()).add(m[2].lower())
        return " "

    def amount_unit_words(text: str, step: str) -> None:
        # A fixed amount that holds its own words ("cups of water"): the thing it measures.
        for n in PLACEHOLDER.findall(text):
            ref = refs.get(f"r{n}", {})
            if ref.get("kind") == "fixed_amount":
                words = re.findall(r"[\w-]+", str(ref.get("unit", "")).lower())
                amount_words.setdefault(step, set()).update(w for w in words if w != "of")

    for where, text in all_texts(recipe):
        if text in headings:
            continue
        original = text
        step = where.split(".")[0] if where.startswith("step ") else ""
        text = re.sub(r"\{r(\d+)\}\s+of\s+([\w-]+)", lambda m: skip_amount(m, step), text)
        amount_unit_words(text, step)
        plain = PLACEHOLDER.sub(" ", text).lower()
        for word in amount_words.get(step, set()) if step else ():
            plain = re.sub(rf"(?<![\w-]){re.escape(word)}(?![\w-])", " ", plain)
        for line_id, names in variants.items():
            if (line_id, text) in own_notes:
                continue
            for name in sorted(names, key=len, reverse=True):
                if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", plain):
                    if (original, name) not in cleared:
                        found.append(f"{where}: “{name}”")
                    break
    return sorted(set(found))


# ---------- Review issues (spec §6) ----------


def _first_uses(recipe: ParsedRecipe) -> dict[str, tuple[int, int]]:
    """Where each placeholder is first used in the Method: (step, sub-step)."""
    first: dict[str, tuple[int, int]] = {}
    for i, step in enumerate(recipe["method"]):
        for j, text in enumerate([step["text"], *step["substeps"]]):
            for n in PLACEHOLDER.findall(text):
                first.setdefault(f"r{n}", (i, j))
    return first


NEW_PLACEHOLDER = "{new}"


def suggested_text(recipe: ParsedRecipe, step_number: Any, substep_number: Any) -> str | None:
    """The text a suggestion for an unused line rewrites: Step `step_number`'s own text, or its
    Sub-step `substep_number` (1-based; 0 for the Step itself). None if there is no such text."""
    def whole(n: Any) -> bool:
        return isinstance(n, (int, float)) and not isinstance(n, bool) and float(n).is_integer()

    if not (whole(step_number) and whole(substep_number) and 1 <= step_number <= len(recipe["method"])):
        return None
    step = recipe["method"][int(step_number) - 1]
    if substep_number == 0:
        text: str = step["text"]
        return text
    if 1 <= substep_number <= len(step["substeps"]):
        sub: str = step["substeps"][int(substep_number) - 1]
        return sub
    return None


_WHERE = re.compile(r"\s*(\d+)(?:\.(\d+))?\s*")


def _suggested_place(s: dict[str, Any]) -> tuple[Any, Any]:
    """The Step and Sub-step (0 for the Step itself) a suggestion names: Processing writes
    `where` ("5" or "5.1"); a stored suggestion has the two numbers."""
    if "where" not in s:
        return s.get("step_number"), s.get("substep_number", 0)
    m = _WHERE.fullmatch(str(s["where"]))
    return (int(m[1]), int(m[2] or 0)) if m else (None, None)


def use_suggestions(recipe: ParsedRecipe) -> dict[str, dict[str, Any]]:
    """Processing's suggestions for lines no Step uses (`unused_lines`), by line id: only those
    that can be applied as they are. A usable one names a line and a Step (or Sub-step) that
    exist, and its `step_text` is that text with `{new}` once where the line's Reference goes,
    every other placeholder kept and no stray digits. The rest are dropped: the Author still
    has Edit steps and Remove from list. Each comes back as stored: `step_number`,
    `substep_number`, and the `suggestion` the Issues panel shows, which is the new text with
    the line's name in place of `{new}`."""
    lines = {line["id"]: line for line in lines_of(recipe)}
    usable: dict[str, dict[str, Any]] = {}
    for s in recipe.get("unused_lines", []):
        if s.get("line_id") not in lines or s["line_id"] in usable:
            continue
        step_number, substep_number = _suggested_place(s)
        current = suggested_text(recipe, step_number, substep_number)
        step_text = s.get("step_text", "").strip()
        if current is None or step_text.count(NEW_PLACEHOLDER) != 1:
            continue
        rest = step_text.replace(NEW_PLACEHOLDER, " ")
        if sorted(PLACEHOLDER.findall(rest)) != sorted(PLACEHOLDER.findall(current)):
            continue
        if DIGIT.search(PLACEHOLDER.sub(" ", rest)) or "{" in PLACEHOLDER.sub(" ", rest):
            continue
        line = lines[s["line_id"]]
        name = (line["item_plural"] if line["primary"] == "count" else line["item"]).lower()
        suggestion = s["suggestion"] if "suggestion" in s else step_text.replace(NEW_PLACEHOLDER, name)
        if not suggestion.strip():
            continue
        usable[s["line_id"]] = {
            "line_id": s["line_id"],
            "step_number": int(step_number),
            "substep_number": int(substep_number),
            "suggestion": " ".join(suggestion.split()),
            "step_text": step_text,
        }
    return usable


@dataclass(frozen=True)
class Issue:
    """One item in Review's Issues panel (spec §6). Must fix blocks Publish; Check asks the
    Author to look; FYI informs.

    `target` is where it can be fixed: {"field": "yield"}, {"field": "total_time"},
    {"field": "active_time"}, {"field": "base_pan"},
    {"field": "category"}, {"field": "basics"}, {"field": "equipment"} (the section) or
    {"field": "equipment", "id": "e3"}, {"field": "line", "id": "i5"},
    {"field": "step", "number": 3}, {"field": "steps"} or {"field": "ingredients"} (the section).
    `actions` are one-click fixes besides the link: "accept" (apply the suggestion the text
    gives, or confirm what it asks to review; for an estimate, `name` is its field),
    "remove_line", "edit_steps", "edit_ingredients", and "add_to_list" (with `name`, the item
    to add)."""

    tier: Tier
    text: str
    target: dict[str, Any] = field(default_factory=dict)
    actions: tuple[str, ...] = ()
    name: str = ""


def minutes_text(minutes: float) -> str:
    """"45 min", "1 hr", "2 hr 15 min"."""
    h, m = divmod(round(minutes), 60)
    return " ".join(x for x in (f"{h} hr" if h else "", f"{m} min" if m else "") if x) or "0 min"


def estimate_issues(recipe: ParsedRecipe) -> list[Issue]:
    """A Check item for each value Processing estimated that the Author hasn't yet accepted
    or changed. Accept keeps it; the item's link goes to the field to change it."""
    estimates = recipe.get("estimates") or {}
    out = []

    def item(field: str, what: str, target: dict[str, Any]) -> None:
        basis = estimates[field]
        text = f"Estimated {what}" + (f" ({basis})" if basis else "") + ". Check it, or change it."
        out.append(Issue("check", text, target, ("accept",), field))

    y = recipe["yield"]
    if "yield" in estimates and y["quantity"]:
        unit = y["unit"] if y["quantity"] == 1 else y["unit_plural"]
        item("yield", f"yield: {y['quantity']:g} {unit}", {"field": "yield"})
    for field, key, name in (("total_time", "total_minutes", "total"), ("active_time", "active_minutes", "active")):
        if field in estimates and recipe.get(key):
            item(field, f"{name} time: {minutes_text(recipe[key])}", {"field": field})
    pan_id = recipe["base_pan"]["equipment_id"]
    pan = next((e for e in recipe["equipment"] if e["id"] == pan_id), None)
    if "pan_size" in estimates and pan is not None and pan["size"]:
        item("pan_size", f"Base pan size: {pan['size']} {pan['name']}", {"field": "equipment", "id": pan["id"]})
    return out


_WHERE_STEP = re.compile(r"\bstep (\d+)", re.I)


def step_target(where: str) -> dict[str, Any] | None:
    """{"field": "step", "number": 3} for text naming "step 3" or "step 3.2", else None."""
    m = _WHERE_STEP.search(where)
    return {"field": "step", "number": int(m[1])} if m else None


def line_target(recipe: ParsedRecipe, text: str) -> dict[str, Any] | None:
    """The line a finding names by its item first ("Butter: weight unit 'oz'", "Butter prep
    note"), longest item first, else None."""
    for line in sorted(lines_of(recipe), key=lambda x: len(x["item"]), reverse=True):
        if line["item"] and text.startswith(line["item"]):
            return {"field": "line", "id": line["id"]}
    return None


def check_issues(recipe: ParsedRecipe, checks: dict[str, list[str]]) -> list[Issue]:
    """Failing parse checks as Issues panel items in their `CHECK_TIERS` tier ("Stray digits:
    step 3: Bake 20 minutes"), each linked to what its finding names first (a line, a note's
    line, a Step, an Equipment item), else to the Steps."""

    def target(name: str, found: str) -> dict[str, Any]:
        if name == "headnote_not_exact" or found == "title":
            return {"field": "basics"}
        if name == "bad_base_pan":
            return {"field": "base_pan"}
        if name == "undefined_placeholders":
            used = next((where for where, text in all_texts(recipe) if f"{{{found}}}" in text), "")
            return step_target(used) or line_target(recipe, used) or {"field": "steps"}
        if m :=re.fullmatch(r"line (i\d+) item", found):
            return {"field": "line", "id": m[1]}
        for e in recipe["equipment"]:
            if found == e["name"] or found.startswith(f"{e['name']} "):
                return {"field": "equipment", "id": e["id"]}
        head = found.split(":", 1)[0]
        return line_target(recipe, head) or step_target(head) or {"field": "steps"}

    def issue(name: str, found: str) -> Issue:
        tier = CHECK_TIERS.get(name, "check")
        if name == "headnote_not_exact":
            text = "The headnote isn't word for word from the pasted recipe"
        elif name == "equipment_name_not_in_list":
            text = f"New item for the Equipment list: {found} (it joins the list at Publish)"
        elif name == "bad_base_pan":
            text = f"Base pan: {found}"
            # Words that left the Steps break nothing; the pan itself is what Scaling uses.
            if found.startswith("the added words"):
                tier = "check"
        else:
            text = f"{name.replace('_', ' ').capitalize()}: {found}"
        return Issue(tier, text, target(name, found))

    return [issue(name, found) for name, items in checks.items() for found in items]


def review_issues(recipe: ParsedRecipe, checks: dict[str, list[str]] | None = None) -> list[Issue]:
    """Every Issues panel item that comes from the Working copy itself, Must fix first: what
    Review knows of it, then its failing parse checks (`checks`, else `live_checks`)."""
    refs = refs_by_id(recipe)
    equipment = {item["id"]: item for item in recipe["equipment"]}
    must: list[Issue] = []
    check: list[Issue] = []

    if not recipe["yield"]["quantity"] or not recipe["yield"]["unit"]:
        must.append(Issue("must_fix", "Missing yield", {"field": "yield"}))
    # The two times are the Author's, or Processing's estimates for the Author to check.
    if not recipe.get("total_minutes"):
        must.append(Issue("must_fix", "Missing total time", {"field": "total_time"}))
    if not recipe.get("active_minutes"):
        must.append(Issue("must_fix", "Missing active time", {"field": "active_time"}))
    base_id = recipe["base_pan"]["equipment_id"]
    pan = equipment.get(base_id)
    if pan is not None and not pan["size"] and not _is_pot(pan):
        text = f"The Base pan ({pan['name']}) has no size"
        must.append(Issue("must_fix", text, {"field": "equipment", "id": pan["id"]}))
    oven = [where for where, text in step_texts(recipe) if OVEN.search(PLACEHOLDER.sub(" ", text))]
    if base_id == "none" and oven:
        text = f"{oven[0].capitalize()} uses the oven, but no Base pan is named"
        must.append(Issue("must_fix", text, {"field": "base_pan"}))

    # A line is used when a Step references it, or references its group no later than the
    # first direct use of any of the group's lines. A group named only after its lines were
    # used one by one names the mixture they made, so it doesn't cover the unused ones.
    first = _first_uses(recipe)

    def first_use(target: str, kind: str) -> tuple[int, int] | None:
        uses = [first[i] for i, r in refs.items() if r["kind"] == kind and r["target"] == target and i in first]
        return min(uses, default=None)

    used_lines = {r["target"] for i, r in refs.items() if r["kind"] == "ingredient" and i in first}
    suggestions = use_suggestions(recipe)
    for group in recipe["groups"]:
        group_use = first_use(group["id"], "group")
        direct = [u for u in (first_use(line["id"], "ingredient") for line in group["lines"]) if u]
        if group_use is not None and (not direct or group_use <= min(direct)):
            continue
        for line in group["lines"]:
            if line["id"] not in used_lines:
                plural = line["primary"] == "count"
                name = line["item_plural"] if plural else line["item"]
                where = f" ({group['name']})" if group["name"] else ""
                verb, pronoun = ("are", "them") if plural else ("is", "it")
                text = f"{name}{where} {verb} listed but no step uses {pronoun}"
                target = {"field": "line", "id": line["id"]}
                suggestion = suggestions.get(line["id"])
                if suggestion is None:
                    must.append(Issue("must_fix", text, target, ("remove_line", "edit_steps")))
                    continue
                # Processing's one-line suggestion: Accept puts the line into that Step.
                where = f"{suggestion['step_number']}" + (
                    f".{suggestion['substep_number']}" if suggestion["substep_number"] else ""
                )
                text += f". Suggestion for step {where}: {suggestion['suggestion']}"
                must.append(Issue("must_fix", text, target, ("accept", "edit_steps", "remove_line")))

    check += estimate_issues(recipe)
    for note in recipe["missing"]:
        if note.lower().startswith("equipment not in list"):
            tool = note.split(":", 1)[-1].strip()
            text = f"Equipment not on the list: {tool}"
            check.append(Issue("check", text, {"field": "equipment"}, ("add_to_list",), tool))
        elif note.strip().lower() != "yield":
            check.append(Issue("check", f"Missing: {note}", {"field": "basics"}))
    for moved in recipe["moved_actions"]:
        text = f"Moved from the ingredient list to step {moved['step_number']:g}: “{moved['source_text']}”"
        check.append(Issue("check", text, {"field": "step", "number": int(moved["step_number"])}))
    added = recipe["base_pan"]["added_words"]
    step = next((where for where, step_text in step_texts(recipe) if added and added in step_text), "")
    # Words no longer in any Step are the bad_base_pan parse check's item instead.
    if pan is not None and step:
        size = f" {pan['size']}" if pan["size"] else ""
        text = f"No pan was named, so Processing proposed the {pan['name']}{size} and added “{added}” to a Step"
        check.append(Issue("check", text, step_target(step) or {"field": "base_pan"}))
    for found in unreferenced_names(recipe):
        where = found.split(":", 1)[0]
        target = step_target(where) or line_target(recipe, where) or {"field": "steps"}
        check.append(Issue("check", f"Ingredient named without a reference: {found}", target))
    if recipe["category"]["is_new"]:
        text = f"New Category proposed: {recipe['category']['name']}"
        check.append(Issue("check", text, {"field": "category"}))
    failing = check_issues(recipe, live_checks(recipe) if checks is None else checks)
    return [x for tier in ("must_fix", "check", "fyi") for x in [*must, *check, *failing] if x.tier == tier]
