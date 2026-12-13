"""Recipe chat's number review (spec-reader-chat §7.6): the numbers a turn's Step edits left
plain (`chat_checks`' `stray_digits` and `number_words`) go to the same judgement as Processing's
review (`number_refs`), instead of the retry.

- `flagged`: per place the answer's `step_text` or `step` wrote (a `step` op's text as "3", its
  Sub-steps as "3.1", "3.2"... in its own order), the new numbers as written ("20-30"), against
  each place's text before the turn (`chat_checks.baselines`: in a Step rewritten whole, the
  whole Step before, so a number that only moved isn't asked about).
- `review_system`, `review_user`, `review_schema`: the call. Only those places, their numbers, and
  the time, temperature and size References the page has, so one with the same value is reused.
- `apply_review`: code makes each fix. A number judged an amount of time, temperature or size
  becomes a placeholder only when the judgement's `fixed_text` is the Step text as written
  exactly with the number's words in the slot (`number_refs.slot_span`), its slot takes the unit
  in too (no unit word right after it, `number_refs.unit_follows`: the placeholder renders its
  own), and it overlaps no other fix; every fix in a place is matched against the text as
  written and made together (`number_refs.fill_all`). The placeholder is a listed Reference's
  `{rK}` when the review names one whose kind and value (`number_ref`, at the copy's Scale) are
  the number's, else a new `{nN}` declared in `new_refs`, which the applier numbers with the
  next free id like any other (`chat_edits._number_new_refs`). A number judged not an amount
  ("50% power", "in 3 batches") stays as written, and the checks don't find it again
  (`as_text`). A number judged an ingredient's amount ("2 eggs") isn't placed: it stays a finding
  (`ingredient_amounts`) and gets the edits-only retry. Anything else stays as written, logged.

Plain Python on dicts; `chat_turn` makes the call and runs the checks again.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from recipes_api.chat_checks import new_numbers, number_tokens
from recipes_api.chat_edits import NEW_REF_KINDS
from recipes_api.number_refs import CELSIUS, Span, fill_all, number_ref, number_schema, numbers_rule, overlaps, slot_span, unit_follows
from recipes_api.recipe_view import celsius
from recipes_api.revision_checks import NEW_PLACEHOLDER

# The kind the review gives an ingredient's amount: never placed here (§7.6).
INGREDIENT_AMOUNT = "ingredient_amount"
REVIEW_KINDS = (*NEW_REF_KINDS, INGREDIENT_AMOUNT)
# A listed Reference's value as the page has it at the copy's Scale: kind, min, max (stored units).
Values = Mapping[str, tuple[str, float, float]]

REVIEW_SYSTEM = "\n\n".join(
    [
        "You check Step text a recipe chat just wrote. Placeholders are written {rN} (or {nN} for one the chat "
        "is adding); the app renders each as its words, in the Reader's units and at their Scale, so a time, "
        "temperature or size the cook acts on belongs in a placeholder, not in digits or number words.",
        numbers_rule(
            found="numbers in digits or words",
            amount="a time, temperature or size, or an amount of an ingredient",
            not_amount='"a few of the balls", "50% power", "in 3 batches", "stir 3 times"',
            units='a duration in "min" or "sec", a temperature in "F" or "C", a size in "inch"',
            more=(
                f' An amount of an ingredient ("beat in 2 eggs", "add 2 tbsp more water") is kind '
                f'"{INGREDIENT_AMOUNT}", with fixed_text "": the chat writes those itself. A placeholder '
                "renders with its unit (\"30 seconds\", \"180°C\"), so the slot takes the number and its "
                'unit words together ("in {new} bursts" for "in 30-second bursts", "for {new}" for '
                '"for 30 seconds"), never the number alone, and every other character stays as '
                "written: rephrase nothing. existing: when the amount is the same value as one of the "
                'References listed, that Reference\'s id, so it is used again; otherwise "".'
            ),
            otherwise='kind "duration", min 0, max 0, unit "", existing "", fixed_text ""',
        ),
    ]
)
REVIEW_MAX_TOKENS = 2_000


@dataclass(frozen=True)
class Flagged:
    """A number the checks found new in a place: "step 3.2", its place "3.2", the words, and
    which of the place's numbers written the same it is (1 for the first)."""

    where: str
    place: str
    words: str
    nth: int = 1

    def label(self) -> str:
        return f"{self.where}: “{self.words}”" + (f" ({_ORDINALS.get(self.nth, f'#{self.nth}')})" if self.nth > 1 else "")


_ORDINALS = {2: "the second", 3: "the third", 4: "the fourth"}


# Where a place's text is in the edits: the op's index, and the Sub-step's index in a `step`
# op's `substeps` (None for the op's `text`).
Slot = tuple[int, int | None]


def _step_texts(edits: Sequence[Mapping[str, Any]]) -> dict[str, Slot]:
    """Each place an op writes, where its text is in the edits (the last op, if there are two):
    a `step_text`'s place, a `step` op's Step ("3", its text) and its Sub-steps ("3.1"...)."""
    out: dict[str, Slot] = {}
    for i, o in enumerate(edits):
        if o.get("op") == "step_text":
            out[str(o.get("place"))] = (i, None)
        elif o.get("op") == "step":
            step = str(o.get("place"))
            out[step] = (i, None)
            subs = o.get("substeps")
            for k in range(len(subs) if isinstance(subs, list) else 0):
                out[f"{step}.{k + 1}"] = (i, k)
    return out


def _text_at(edits: Sequence[Mapping[str, Any]], slot: Slot) -> str:
    i, k = slot
    return str(edits[i].get("text", "")) if k is None else str(edits[i]["substeps"][k])


def _set_text(edits: list[dict[str, Any]], slot: Slot, text: str) -> None:
    i, k = slot
    if k is None:
        edits[i]["text"] = text
    else:
        subs = list(edits[i]["substeps"])
        subs[k] = text
        edits[i]["substeps"] = subs


def flagged(
    edits: Sequence[Mapping[str, Any]],
    before: Mapping[str, str],
    findings: Mapping[str, Sequence[str]],
    as_text: Mapping[str, Sequence[str]] | None = None,
) -> list[Flagged]:
    """The numbers to ask about: in each place that has a number finding, the numbers its
    `step_text` or `step` op brought in (`chat_checks.new_numbers`), against `before` (each
    place's text before the turn, by "step 3.2": `chat_checks.baselines`)."""
    places = {item.partition(":")[0] for name in ("stray_digits", "number_words") for item in findings.get(name, [])}
    out = []
    for place, slot in _step_texts(edits).items():
        where = f"step {place}"
        if where not in places:
            continue
        text = _text_at(edits, slot)
        seen: dict[str, int] = {}
        for w in new_numbers(text, before.get(where, ""), (as_text or {}).get(where, ())):
            seen[w] = seen.get(w, 0) + 1
            out.append(Flagged(where, place, w, seen[w]))
    return out


def reusable(labels: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """The References a number may reuse, by id: the page's times, temperatures and sizes, as
    "115°F (46°C) (temperature)"."""
    rows = sorted(((ref, label) for ref, label in labels.items() if label.get("kind") in NEW_REF_KINDS), key=lambda kv: int(kv[0][1:]))
    return {ref: f"{label['label']} ({label['kind']})" for ref, label in rows}


def review_schema(existing: Sequence[str]) -> dict[str, Any]:
    item = number_schema(REVIEW_KINDS, list(existing))
    return {
        "type": "object",
        "properties": {"numbers": {"type": "array", "items": item}},
        "required": ["numbers"],
        "additionalProperties": False,
    }


def review_user(edits: Sequence[Mapping[str, Any]], numbers: Sequence[Flagged], existing: Mapping[str, str]) -> str:
    texts = _step_texts(edits)
    places = list(dict.fromkeys(f.place for f in numbers))
    steps = "\n".join(f"step {p}: {_text_at(edits, texts[p])}" for p in places)
    listed = "\n".join(f"{n}. {f.label()}" for n, f in enumerate(numbers, 1))
    refs = "\n".join(f"{{{ref}}} = {words}" for ref, words in existing.items()) or "(none)"
    return f"Steps as written:\n{steps}\n\nNumbers left plain (n. where: “words”):\n{listed}\n\nReferences that may be reused:\n{refs}"


@dataclass
class Reviewed:
    """The edits and `new_refs` after the review's fixes, the numbers it judged words (by
    place, as `chat_checks` counts them), and what happened to each number, for the log:
    `amounts` are the ones judged an ingredient's amount, as findings for the retry."""

    edits: list[dict[str, Any]]
    new_refs: list[dict[str, Any]]
    as_text: dict[str, list[str]] = field(default_factory=dict)
    placed: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    amounts: list[str] = field(default_factory=list)


def _new_ids(edits: Sequence[Mapping[str, Any]], new_refs: Sequence[Mapping[str, Any]]) -> int:
    """The next `{nN}` number no op, text or declaration of the answer uses."""
    used = [str(r.get("id", "")) for r in new_refs] + [str(o.get("ref", "")) for o in edits]
    written = [str(o.get("text", "")) for o in edits] + [str(x) for o in edits if isinstance(o.get("substeps"), list) for x in o["substeps"]]
    used += [f"n{n}" for text in written for n in NEW_PLACEHOLDER.findall(text)]
    return 1 + max((int(u[1:]) for u in used if u[:1] == "n" and u[1:].isdigit()), default=0)


def _same(value: Mapping[str, Any], unit: str, low: float, high: float, existing: tuple[str, float, float]) -> bool:
    """Whether a judged amount (`number_ref`'s `value`, as written `low`–`high` `unit`) is the
    listed Reference's value: the same kind, min and max; a °C one also when it is the °C the
    page writes for it."""
    kind, lo, hi = existing
    if value["kind"] != kind:
        return False
    if math.isclose(value["min"], lo, abs_tol=1e-6) and math.isclose(value["max"], hi, abs_tol=1e-6):
        return True
    return kind == "temperature" and unit.strip().lower() in CELSIUS and (low, high or low) == (celsius(lo), celsius(hi))


def apply_review(
    edits: Sequence[Mapping[str, Any]],
    new_refs: Sequence[Mapping[str, Any]],
    numbers: Sequence[Flagged],
    verdicts: Sequence[Mapping[str, Any]],
    existing: Values,
    as_text: Mapping[str, Sequence[str]] | None = None,
) -> Reviewed:
    """The answer's edits with the review's fixes made (see the module's docstring); `existing`
    the listed References' values, `as_text` the words an earlier review judged words."""
    out = Reviewed([dict(o) for o in edits], [dict(r) for r in new_refs], {k: list(v) for k, v in (as_text or {}).items()})
    texts = _step_texts(out.edits)
    written = {place: _text_at(out.edits, slot) for place, slot in texts.items()}
    fills: dict[str, list[tuple[Span, str]]] = {}
    next_n = _new_ids(out.edits, out.new_refs)
    done: set[int] = set()
    for v in verdicts:
        n = v.get("n")
        if not isinstance(n, (int, float)) or not float(n).is_integer() or not 1 <= n <= len(numbers) or int(n) in done:
            continue
        done.add(int(n))
        number = numbers[int(n) - 1]
        label = number.label()
        # An ingredient's amount first: judged `is_amount: false` too, it is still one ("beat in
        # 2 eggs"), so it keeps its finding and the retry.
        if v.get("kind") == INGREDIENT_AMOUNT:
            out.amounts.append(label)
            continue
        if not v.get("is_amount"):
            out.as_text.setdefault(number.where, []).extend(number_tokens(number.words))
            out.words.append(label)
            continue
        lo, hi, unit = float(v.get("min") or 0), float(v.get("max") or 0), str(v.get("unit", ""))
        value = number_ref(str(v.get("kind")), lo, hi, unit) if lo > 0 else None
        if value is None or value["kind"] not in NEW_REF_KINDS or value["max"] < value["min"]:
            out.kept.append(f"{label}: no value it can store")
            continue
        text = written[number.place]
        span = slot_span(text, number.words, str(v.get("fixed_text", "")))
        if span is None:
            out.kept.append(f"{label}: its fixed text didn't match the Step")
            continue
        if unit_follows(text, span[1]):
            out.kept.append(f"{label}: its unit is outside the slot")
            continue
        if overlaps(span, [s for s, _ in fills.get(number.place, [])]):
            out.kept.append(f"{label}: its slot overlaps another number's")
            continue
        ref = str(v.get("existing") or "")
        if ref in existing and _same(value, unit, lo, hi, existing[ref]):
            placeholder = f"{{{ref}}}"
        else:
            placeholder = f"{{n{next_n}}}"
            out.new_refs.append({"id": f"n{next_n}", **{k: value[k] for k in ("kind", "min", "max", "unit")}})
            next_n += 1
        fills.setdefault(number.place, []).append((span, placeholder))
        out.placed.append(f"{label} → {placeholder}")
    for place, spans in fills.items():
        _set_text(out.edits, texts[place], fill_all(written[place], spans))
    out.kept += [f"{f.label()}: not answered" for i, f in enumerate(numbers, 1) if i not in done]
    return out


def amount_findings(amounts: Sequence[str]) -> list[str]:
    """The `ingredient_amounts` findings, for the edits-only retry (§7.5, §7.6)."""
    return [f"{label} is an ingredient's amount written out; use its line's placeholder instead" for label in amounts]
