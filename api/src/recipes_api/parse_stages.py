"""The prompts and forms of split Processing's stages (`parse_split.py`).

Each stage's prompt is cut from the one-call prompt (`parse_prompt.SYSTEM_PROMPT`) by its section
headings, so a rule is written once and both pipelines follow it; each stage adds only what is
about its own part. Its form is the part of `RECIPE_SCHEMA` it fills in, with two changes:

- ingredients: each line starts with `source_line`, the Author's line copied exactly, and its
  measures are written as the Author wrote them, in parts ("½ cup + 1 tbsp", "200ml"); code adds
  parts up, converts units and picks between two volumes (`parse_split.measures_from_parts`);
- method: Equipment names are an enum of the list, and the Base pan comes with a reason.
"""

import re
from typing import Any

from recipes_api.parse_prompt import EQUIPMENT_NAMES, RECIPE_SCHEMA, SYSTEM_PROMPT

_P = RECIPE_SCHEMA["properties"]


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _arr(item: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": item}


def _enum(*values: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(values)}


_S: dict[str, Any] = {"type": "string"}
_N: dict[str, Any] = {"type": "number"}
_B: dict[str, Any] = {"type": "boolean"}

# ---------- the one-call prompt's sections, by heading ----------

_HEADING = re.compile(r"^(?:[A-Z][A-Z ]{2,}(?: —.*)?|MISSING:.*)$", re.M)


def sections(prompt: str = SYSTEM_PROMPT) -> dict[str, str]:
    """Each section of `prompt` by its heading's first words ("REFERENCES", "EQUIPMENT")."""
    marks = list(_HEADING.finditer(prompt))
    out = {}
    for mark, after in zip(marks, [*marks[1:], None]):
        title = re.split(r" —|:", mark[0])[0].strip()
        out[title] = prompt[mark.start() : after.start() if after else len(prompt)].strip()
    return out


SEC = sections()

INTRO = (
    "You do one part of Processing: turning an Author's pasted baking recipe into a structured "
    "Recipe. You are a careful transcriber, not an editor. Other parts are done separately; "
    "fill in only the form you are given."
)

# ---------- basics: title, headnote, yield, Category ----------

BASICS_PROMPT = "\n\n".join([INTRO, SEC["TITLE AND HEADNOTE"], SEC["YIELD"], SEC["CATEGORY"]])
BASICS_SCHEMA = _obj({k: _P[k] for k in ("title", "headnote", "yield", "category")})

# ---------- ingredients: the lines, their notes' References, actions in the list ----------

MEASURES_AS_WRITTEN = (
    '- measures: one for each amount of the ingredient the Author gives, as written: a weight and a '
    'volume both, two volumes both. kind: "weight", "volume" or "count". parts: the amount in the '
    "Author's own units (g, kg, oz, lb, tsp, tbsp, cup, ml, pinch, or a count word like \"large\", "
    '"whole", "clove"); parts are added up, so use several only for an amount the Author writes as '
    'a sum ("½ cup + 1 tbsp"); an amount in brackets that restates the same quantity in other units '
    '("1/3 cup (5.5 tbsp)") is a measure of its own; min = the number, max = min unless the Author '
    'gives a range. unit_plural: the plural of the last part\'s unit ("cup" → "cups", "clove" → '
    '"cloves"; same as the unit for "g", "tsp", "tbsp", "large"). The app converts units, adds parts '
    "up and chooses which volume to show: don't convert or choose yourself."
)


def _measures_as_written(section: str) -> str:
    out, n = re.subn(
        r"- measures: .*?\n(?=- A line with no measure)",
        lambda _: MEASURES_AS_WRITTEN + "\n",
        section,
        flags=re.S,
    )
    if n != 1:
        raise ValueError("the INGREDIENTS section has no measures rule to replace")
    return out


INGREDIENTS_PROMPT = "\n\n".join([
    INTRO,
    "IDs: Ingredient groups g1, g2…; Ingredient lines i1, i2…; References r1, r2… .",
    _measures_as_written(SEC["INGREDIENTS"]),
    """MORE ON LINES
- Lines stay in the Author's order, in the Author's groups.
- source_line: copy the Author's ingredient line exactly first, then fill in the rest from it. Every amount in it ends up in a measure or a note, unless a rule above drops it.
- A remark that belongs to one line is that line's note. A sentence about the whole recipe is not a line or a note (the Method keeps it).""",
    """LINES THAT ARE ACTIONS
A line in the ingredient list that is an action with its own time, temperature or Equipment ("Toast the pecans on a baking pan for 10 minutes") is not an Ingredient line or a note: copy it exactly into action_lines (another part makes it a Step). State words on a line ("toasted, crushed") are not actions. Otherwise action_lines is [].""",
    """REFERENCES IN NOTES
Your References are only those that prep notes, Substitution notes and no-measure phrases need (none for item names). Every number in those notes becomes a placeholder {rN} following the rules below, numbered r1, r2… in order; refs is [] if no note needs one. A note may also mention another line ("roasted in the milk and oil" → ingredient References to those lines).""",
    SEC["REFERENCES"],
])

_LINE = _P["groups"]["items"]["properties"]["lines"]["items"]["properties"]
_PART = _obj({"min": _N, "max": _N, "unit": _S})
LINE_AS_WRITTEN = {
    "source_line": _S,
    **_LINE,
    "measures": _arr(_obj({"kind": _enum("weight", "volume", "count"), "parts": _arr(_PART), "unit_plural": _S})),
}
INGREDIENTS_SCHEMA = _obj({
    "groups": _arr(_obj({"id": _S, "name": _S, "lines": _arr(_obj(LINE_AS_WRITTEN))})),
    "refs": _P["refs"],
    "action_lines": _arr(_S),
})

# ---------- method: Equipment, Base pan, Steps and their References ----------

METHOD_PROMPT = "\n\n".join([
    INTRO,
    "IDs: Equipment e1, e2…; References: continue from the number you are given. The Ingredient "
    "groups and lines are already done (given below with their ids): reference them, never change them.",
    SEC["ACTIONS WRITTEN IN THE INGREDIENT LIST"].replace(
        "A line in the ingredient list that is an action",
        "A line listed under action_lines below (an action in the ingredient list)",
    ),
    SEC["EQUIPMENT"],
    SEC["BASE PAN"]
    + "\n- base_pan.reason: one short sentence: why this pan (\"Step 11 bakes; Step 1 lines 'the pan' for brownies\") or why none.",
    SEC["REFERENCES"],
    """HOW TO WORK THROUGH THE STEPS
- Go Step by Step, Sub-step by Sub-step. In each, find every number, every word naming an Ingredient line (by any name), every Ingredient group, and every piece of Equipment, and make each a Reference.
- When two lines share a name, the line in the group the Step is working on.
- Lines no Step uses: leave them unused; never add words to put them in. Another part handles them.
- not_in_list: each tool that matters but isn't on the Equipment list; else [].""",
    SEC["METHOD"],
    SEC["TIMES"],
])

METHOD_SCHEMA = _obj({
    "equipment": _arr(_obj({"id": _S, "name": _enum(*EQUIPMENT_NAMES), "size": _S})),
    "base_pan": _obj({"equipment_id": _S, "reason": _S, "added_words": _S}),
    "refs": _P["refs"],
    "method": _P["method"],
    "moved_actions": _P["moved_actions"],
    "not_in_list": _arr(_S),
})

# ---------- review: what code found left over ----------

REVIEW_PROMPT = "\n\n".join([
    INTRO,
    """You check a finished parse. References in texts are written {rN}; the list of References and the Ingredient lines are given.

PLAIN MENTIONS
Code found words in Steps or notes that name an Ingredient line but are plain words, not References. For each, judge what the word means there:
- "ingredient": it means that line itself, or a part of it, being used. Then give fixed_text: the same text exactly, with only the word(s) naming it replaced by {new}, keeping every other character. line_id: the line it means.
- "mixture": the word is part of the name of something combined earlier in the Recipe.
- "other": anything else, such as something the Recipe produces rather than adds, a different product than the line, or a word used in another sense.
For "mixture" and "other": fixed_text "" and line_id "". reason: a few words, always. n: the mention's number in the list; one entry per mention.

NUMBERS LEFT PLAIN
Code found number words in Steps that may be amounts but are plain words. For each (n: its number in the list): is_amount true when it is a time, size or amount the cook acts on ("a minute or two" is a duration 1–2 min), false when it is not ("a few of the balls"). For an amount: kind, min, max (= min unless a range), unit as the References write it (a duration in "min", a size in "inch", a scaled amount in its own unit: "cup", "tbsp"; a fixed amount, one that never scales, in every word after the number that says what it measures, as written: "cups of water"), and fixed_text: the same text exactly with only the amount's words replaced by {new}. Otherwise kind "duration", min 0, max 0, unit "", fixed_text "".""",
    SEC["INGREDIENTS NO STEP USES"].replace(
        "When an Ingredient line is listed but no Step uses it (no Reference to the line, nor to its "
        "group), leave the Method as the Author wrote it and record the line in unused_lines; "
        "otherwise unused_lines is [].",
        "Code found the Ingredient lines below that no Step uses. Record each in unused_lines.",
    ),
])

REVIEW_SCHEMA = _obj({
    "numbers": _arr(_obj({
        "n": _N,
        "is_amount": _B,
        "kind": _enum("duration", "size", "fixed_amount", "scaled_amount"),
        "min": _N,
        "max": _N,
        "unit": _S,
        "fixed_text": _S,
    })),
    "mentions": _arr(_obj({
        "n": _N,
        "word": _S,
        "verdict": _enum("ingredient", "mixture", "other"),
        "reason": _S,
        "line_id": _S,
        "fixed_text": _S,
    })),
    "unused_lines": _P["unused_lines"],
})
