"""Numbers left plain in Step text, made References: a model judges each number code found, and
code makes the fix. Shared by Processing's review stage (`parse_split`, spec §4.1) and Recipe
chat's number review (`chat_numbers`, spec-reader-chat §7.6).

- `numbers_rule`: the prompt's NUMBERS LEFT PLAIN section; each caller fills in what code found
  and which kinds and units it takes.
- `number_schema`: one judgement's form (`n`, `is_amount`, `kind`, `min`, `max`, `unit`, the
  chat's `existing`, `fixed_text`).
- `number_ref`: a judged amount as the Recipe stores it: durations in minutes (seconds, hours and
  days converted), sizes in inches, temperatures in °F (°C converted).
- `slot_span`: where a judgement's `{new}` slot falls in the text, only when its `fixed_text` is
  the text exactly with the number's words in the slot. `fill_all` puts placeholders in at several
  such spans of one text, each matched against the text as written, right to left, so a second
  number in the same Step still matches; `fill` is one of them.
- `unit_follows`: a time, temperature or size unit right after a slot ("{new} seconds",
  "{new}-second"), which the placeholder already renders: such a fix is not made (the chat's).
"""

import re
from collections.abc import Sequence
from typing import Any

MINUTES = {"min": 1.0, "mins": 1.0, "minute": 1.0, "minutes": 1.0, "h": 60.0, "hr": 60.0, "hrs": 60.0, "hour": 60.0,
           "hours": 60.0, "s": 1 / 60, "sec": 1 / 60, "secs": 1 / 60, "second": 1 / 60, "seconds": 1 / 60,
           "day": 1440.0, "days": 1440.0}  # fmt: skip
INCHES = ("inch", "inches", "in", '"')
FAHRENHEIT = ("f", "°f", "fahrenheit")
CELSIUS = ("c", "°c", "celsius")
# The slot in `fixed_text`, and the longest words it may take the place of.
SLOT = "{new}"
LONGEST_SLOT = 40
# A unit word right after a slot: a placeholder renders its own unit ("30 seconds"), so a slot
# must take the unit in too. ("in" alone is not one: "30 seconds in the microwave".)
UNIT_AFTER = re.compile(
    r"[\s-]*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|inch(?:es)?|cm|mm|centimet(?:er|re)s?"
    r"|degrees?|fahrenheit|celsius|°\s*[fc]?)(?!\w)|\"",
    re.I,
)

# Processing's review: the kinds it judges, and how it says them.
IMPORT_KINDS = ("duration", "size", "fixed_amount", "scaled_amount")
IMPORT_UNITS = (
    'a duration in "min", a size in "inch", a scaled amount in its own unit: "cup", "tbsp"; a fixed amount, '
    "one that never scales, in every word after the number that says what it measures, as written: "
    '"cups of water"'
)


def numbers_rule(
    *,
    found: str = "number words",
    amount: str = "a time, size or amount",
    not_amount: str = '"a few of the balls"',
    units: str = IMPORT_UNITS,
    more: str = "",
    otherwise: str = 'kind "duration", min 0, max 0, unit "", fixed_text ""',
) -> str:
    """The NUMBERS LEFT PLAIN section. Its defaults are Processing's review; the chat's number
    review says what it found, the kinds and units it takes, and `more` (its `existing`)."""
    return (
        "NUMBERS LEFT PLAIN\n"
        f"Code found {found} in Steps that may be amounts but are plain words. For each (n: its number in the "
        f'list): is_amount true when it is {amount} the cook acts on ("a minute or two" is a duration 1–2 min), '
        f"false when it is not ({not_amount}). For an amount: kind, min, max (= min unless a range), unit as the "
        f"References write it ({units}), and fixed_text: the same text exactly with only the amount's words "
        f"replaced by {SLOT}.{more} Otherwise {otherwise}."
    )


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def number_schema(kinds: tuple[str, ...] = IMPORT_KINDS, existing: list[str] | None = None) -> dict[str, Any]:
    """One number's judgement. With `existing` (the chat's), it may name a Reference to reuse:
    one of those ids, or ""."""
    props: dict[str, Any] = {
        "n": {"type": "number"},
        "is_amount": {"type": "boolean"},
        "kind": {"type": "string", "enum": list(kinds)},
        "min": {"type": "number"},
        "max": {"type": "number"},
        "unit": {"type": "string"},
    }
    if existing is not None:
        props["existing"] = {"type": "string", "enum": ["", *existing]}
    props["fixed_text"] = {"type": "string"}
    return _obj(props)


def number_ref(kind: str, low: float, high: float, unit: str) -> dict[str, Any] | None:
    """A value Reference from a judged number, in the units the Recipe stores (durations in
    minutes, sizes in inches, temperatures in °F); None when its unit can't be."""
    high = high or low
    unit = unit.strip().lower()
    if kind == "duration":
        if unit not in MINUTES:
            return None
        low, high, unit = low * MINUTES[unit], high * MINUTES[unit], "min"
    elif kind == "size":
        if unit not in INCHES:
            return None
        unit = "inch"
    elif kind == "temperature":
        if unit in CELSIUS:
            low, high = round(low * 9 / 5 + 32), round(high * 9 / 5 + 32)
        elif unit not in FAHRENHEIT:
            return None
        unit = "F"
    return {"kind": kind, "target": "", "fraction": 0, "min": low, "max": high, "unit": unit, "convection": 0}


Span = tuple[int, int]


def slot_span(text: str, words: str, fixed_text: str) -> Span | None:
    """Where `fixed_text`'s one slot falls in `text` (start, end), when `fixed_text` is `text`
    exactly with the slot in place of at most 40 characters that hold `words` (any case); None
    otherwise."""
    if fixed_text.count(SLOT) != 1:
        return None
    before, _, after = fixed_text.partition(SLOT)
    if len(before) + len(after) > len(text) or not (text.startswith(before) and text.endswith(after)):
        return None
    start, end = len(before), len(text) - len(after)
    middle = text[start:end]
    if words.lower() not in middle.lower() or len(middle) > LONGEST_SLOT:
        return None
    return start, end


def overlaps(span: Span, spans: Sequence[Span]) -> bool:
    """Whether `span` shares a character with any of `spans`."""
    return any(span[0] < end and start < span[1] for start, end in spans)


def unit_follows(text: str, end: int) -> bool:
    """A unit word ("seconds", "-minute", "°C", "inch") right after a slot ending at `end`."""
    return UNIT_AFTER.match(text, end) is not None


def fill_all(text: str, fills: Sequence[tuple[Span, str]]) -> str:
    """`text` with each span's placeholder in its place, right to left so each span holds as it
    was matched against `text` as written. The spans must not overlap (`overlaps`)."""
    out = text
    for (start, end), placeholder in sorted(fills, key=lambda f: f[0][0], reverse=True):
        out = out[:start] + placeholder + out[end:]
    return out


def fill(text: str, words: str, fixed_text: str, placeholder: str) -> str | None:
    """`fixed_text` with its slot as `placeholder`, when it is `text` exactly with the slot in
    place of at most 40 characters that hold `words` (any case); None otherwise."""
    span = slot_span(text, words, fixed_text)
    return None if span is None else fill_all(text, [(span, placeholder)])
