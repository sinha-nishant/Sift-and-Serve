"""Recipe chat's number review (spec-reader-chat §7.6): the numbers a turn's Step edits left
plain (`chat_checks`' `stray_digits` and `number_words`) go to the same judgement as Processing's
review (`number_refs`), instead of the retry.

- `flagged`: per place the answer's `step_text` wrote, the new numbers as written ("20-30").
- `review_system`, `review_user`, `review_schema`: the call. Only those places, their numbers, and
  the time, temperature and size References the page has, so one with the same value is reused.
- `apply_review`: code makes each fix. A number judged an amount of time, temperature or size
  becomes a placeholder only when the judgement's `fixed_text` is the Step text exactly with the
  number's words in the slot (`number_refs.fill`): a listed Reference's `{rK}` when the review
  names one, else a new `{nN}` declared in `new_refs`, which the applier numbers with the next
  free id like any other (`chat_edits._number_new_refs`). A number judged not an amount ("50%
  power", "in 3 batches") stays as written, and the checks don't find it again (`as_text`).
  Anything else stays as written too, and is logged.

Plain Python on dicts; `chat_turn` makes the call and runs the checks again.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from recipes_api.chat_checks import new_numbers, number_tokens
from recipes_api.chat_edits import NEW_REF_KINDS
from recipes_api.number_refs import fill, number_ref, number_schema, numbers_rule
from recipes_api.revision_checks import NEW_PLACEHOLDER

REVIEW_SYSTEM = "\n\n".join(
    [
        "You check Step text a recipe chat just wrote. Placeholders are written {rN} (or {nN} for one the chat "
        "is adding); the app renders each as its words, in the Reader's units and at their Scale, so a time, "
        "temperature or size the cook acts on belongs in a placeholder, not in digits or number words.",
        numbers_rule(
            found="numbers in digits or words",
            amount="a time, temperature or size",
            not_amount='"a few of the balls", "50% power", "in 3 batches", "2 at a time"',
            units='a duration in "min" or "sec", a temperature in "F" or "C", a size in "inch"',
            more=(
                " existing: when the amount is the same value as one of the References listed, that "
                'Reference\'s id, so it is used again; otherwise "".'
            ),
            otherwise='kind "duration", min 0, max 0, unit "", existing "", fixed_text ""',
        ),
    ]
)
REVIEW_MAX_TOKENS = 2_000


@dataclass(frozen=True)
class Flagged:
    """A number the checks found new in a place: "step 3.2", its place "3.2", the words."""

    where: str
    place: str
    words: str


def _step_texts(edits: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Each place's `step_text` op, by its index in the edits (the last, if there are two)."""
    return {str(o.get("place")): i for i, o in enumerate(edits) if o.get("op") == "step_text"}


def flagged(
    edits: Sequence[Mapping[str, Any]],
    before: Mapping[str, str],
    findings: Mapping[str, Sequence[str]],
    as_text: Mapping[str, Sequence[str]] | None = None,
) -> list[Flagged]:
    """The numbers to ask about: in each place that has a number finding, the numbers its
    `step_text` brought in (`chat_checks.new_numbers`), against `before` (each place's text
    before the turn, by "step 3.2")."""
    places = {item.partition(":")[0] for name in ("stray_digits", "number_words") for item in findings.get(name, [])}
    out = []
    for place, i in _step_texts(edits).items():
        where = f"step {place}"
        if where not in places:
            continue
        text = str(edits[i].get("text", ""))
        out += [Flagged(where, place, w) for w in new_numbers(text, before.get(where, ""), (as_text or {}).get(where, ()))]
    return out


def reusable(labels: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """The References a number may reuse, by id: the page's times, temperatures and sizes, as
    "115°F (46°C) (temperature)"."""
    rows = sorted(((ref, label) for ref, label in labels.items() if label.get("kind") in NEW_REF_KINDS), key=lambda kv: int(kv[0][1:]))
    return {ref: f"{label['label']} ({label['kind']})" for ref, label in rows}


def review_schema(existing: Sequence[str]) -> dict[str, Any]:
    item = number_schema(NEW_REF_KINDS, list(existing))
    return {
        "type": "object",
        "properties": {"numbers": {"type": "array", "items": item}},
        "required": ["numbers"],
        "additionalProperties": False,
    }


def review_user(edits: Sequence[Mapping[str, Any]], numbers: Sequence[Flagged], existing: Mapping[str, str]) -> str:
    texts = _step_texts(edits)
    places = list(dict.fromkeys(f.place for f in numbers))
    steps = "\n".join(f"step {p}: {edits[texts[p]]['text']}" for p in places)
    listed = "\n".join(f"{n}. {f.where}: “{f.words}”" for n, f in enumerate(numbers, 1))
    refs = "\n".join(f"{{{ref}}} = {words}" for ref, words in existing.items()) or "(none)"
    return f"Steps as written:\n{steps}\n\nNumbers left plain (n. where: “words”):\n{listed}\n\nReferences that may be reused:\n{refs}"


@dataclass
class Reviewed:
    """The edits and `new_refs` after the review's fixes, the numbers it judged words (by
    place, as `chat_checks` counts them), and what happened to each number, for the log."""

    edits: list[dict[str, Any]]
    new_refs: list[dict[str, Any]]
    as_text: dict[str, list[str]] = field(default_factory=dict)
    placed: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


def _new_ids(edits: Sequence[Mapping[str, Any]], new_refs: Sequence[Mapping[str, Any]]) -> int:
    """The next `{nN}` number no op, text or declaration of the answer uses."""
    used = [str(r.get("id", "")) for r in new_refs] + [str(o.get("ref", "")) for o in edits]
    used += [f"n{n}" for o in edits for n in NEW_PLACEHOLDER.findall(str(o.get("text", "")))]
    return 1 + max((int(u[1:]) for u in used if u[:1] == "n" and u[1:].isdigit()), default=0)


def apply_review(
    edits: Sequence[Mapping[str, Any]],
    new_refs: Sequence[Mapping[str, Any]],
    numbers: Sequence[Flagged],
    verdicts: Sequence[Mapping[str, Any]],
    existing: Sequence[str],
    as_text: Mapping[str, Sequence[str]] | None = None,
) -> Reviewed:
    """The answer's edits with the review's fixes made (see the module's docstring); `as_text`
    carries the words an earlier review judged words."""
    out = Reviewed([dict(o) for o in edits], [dict(r) for r in new_refs], {k: list(v) for k, v in (as_text or {}).items()})
    texts = _step_texts(out.edits)
    next_n = _new_ids(out.edits, out.new_refs)
    done: set[int] = set()
    for v in verdicts:
        n = v.get("n")
        if not isinstance(n, (int, float)) or not float(n).is_integer() or not 1 <= n <= len(numbers) or int(n) in done:
            continue
        done.add(int(n))
        number = numbers[int(n) - 1]
        label = f"{number.where}: “{number.words}”"
        if not v.get("is_amount"):
            out.as_text.setdefault(number.where, []).extend(number_tokens(number.words))
            out.words.append(label)
            continue
        op = out.edits[texts[number.place]]
        ref = str(v.get("existing") or "")
        value = None
        if ref in existing:
            placeholder = f"{{{ref}}}"
        else:
            lo, hi = float(v.get("min") or 0), float(v.get("max") or 0)
            value = number_ref(str(v.get("kind")), lo, hi, str(v.get("unit", ""))) if lo > 0 else None
            if value is None or value["kind"] not in NEW_REF_KINDS or value["max"] < value["min"]:
                out.kept.append(f"{label}: no value it can store")
                continue
            placeholder = f"{{n{next_n}}}"
        text = fill(str(op["text"]), number.words, str(v.get("fixed_text", "")), placeholder)
        if text is None:
            out.kept.append(f"{label}: its fixed text didn't match the Step")
            continue
        op["text"] = text
        if value is not None:
            out.new_refs.append({"id": f"n{next_n}", **{k: value[k] for k in ("kind", "min", "max", "unit")}})
            next_n += 1
        out.placed.append(f"{label} → {placeholder}")
    out.kept += [f"{f.where}: “{f.words}”: not answered" for i, f in enumerate(numbers, 1) if i not in done]
    return out
