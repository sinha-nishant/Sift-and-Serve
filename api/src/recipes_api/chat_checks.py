"""The checks on a turn's Chat edits (spec-reader-chat §7), as pure functions on plain dicts:
Methods as `[{text, substeps}]`, ops as dicts (`op.model_dump()`), labels as `reader.labels_at`
gives them (`{"r8": {"kind", "label"}}`, the words the page renders at the turn's Level and
Scale).

- **Hard** (`hard_findings`): the applier's refusals (`chat_edits.Refused.findings`), plus
  `revision_checks.check_revision`'s `blank_text` and `undeclared_links` on the edited Method,
  after the turn's new References are numbered. Any hard finding refuses the turn's edits.
- **Soft** (`soft_findings`): feed the one retry, and are applied anyway if the retry does no
  better. "New" means in the edited text of a place but not in its text before the turn (the
  Original's, unless an earlier turn edited it):
  - new `stray_digits` and `number_words` (`check_revision` reports every one, with no
    baseline; the chat keeps only the new);
  - `placeholder_written_out`: a `{rN}` of the Original text gone from the edited text while its
    label now appears there outside any placeholder;
  - `stale_words`: after a `change_line` that renames an item, or a `drop_line`, the old item's
    words (the line's item before the turn) outside placeholders anywhere in that Level's Steps.
- Not used: `missing_links`, `invented_links`, `long_sentences`, `banned_words`,
  `microwave_outside_tip`.

`better` picks which of the first answer and the retry is applied (§7.5). Findings are JSON-able
dicts by check name, each item a sentence naming its place ("step 11: ..."), for
`chat_turns.findings` and the retry's prompt.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from recipes_api.revision_checks import ANY_PLACEHOLDER, NUMBER_WORDS, check_revision, texts

Method = Sequence[Mapping[str, Any]]
Findings = dict[str, list[str]]
Labels = Mapping[str, Mapping[str, Any]]

HARD = ("blank_text", "undeclared_links")
DIGITS = re.compile(r"[\d½⅓⅔¼¾⅛⅜⅝⅞⅕⅖⅗⅘⅙⅚]+(?:[.,/]\d+)?")
_REFERENCE = re.compile(r"\{(r\d+)\}")


def _places(method: Method) -> dict[str, str]:
    """Each text by place ("step 3", "step 3.2"), as `check_revision` names them."""
    return dict(texts([dict(step) for step in method]))


def _plain(text: str) -> str:
    """The text outside any placeholder."""
    return ANY_PLACEHOLDER.sub(" ", text)


def _phrase(words: str) -> re.Pattern[str]:
    """`words` as a whole phrase, any case: "coconut oil" in "chocolate-coconut oil mixture"."""
    return re.compile(rf"(?<!\w){re.escape(words)}(?!\w)", re.I)


def hard_findings(level: str, edited: Method, original: Method, refusals: Findings | None = None) -> Findings:
    """The applier's refusals and the edited Method's blank texts and undeclared `{nN}`."""
    found = {name: list(items) for name, items in (refusals or {}).items() if items}
    checks = check_revision(level, [dict(s) for s in edited], [dict(s) for s in original], {})
    found |= {name: checks[name] for name in HARD if checks[name]}
    return found


def _new_digits(where: str, edited: str, original: str) -> list[str]:
    before = Counter(DIGITS.findall(_plain(original)))
    after = Counter(DIGITS.findall(_plain(edited)))
    new = list((after - before).elements())
    return [f"{where}: {', '.join(new)} written as digits; use a placeholder"] if new else []


def _new_number_words(where: str, edited: str, original: str) -> list[str]:
    def words(text: str) -> Counter[str]:
        return Counter(" ".join(m[0].lower().split()) for m in NUMBER_WORDS.finditer(text))

    new = list((words(edited) - words(original)).elements())
    return [f"{where}: {w}" for w in new]


def _written_out(where: str, edited: str, original: str, labels: Labels) -> list[str]:
    gone = set(_REFERENCE.findall(original)) - set(_REFERENCE.findall(edited))
    found = []
    for ref in sorted(gone, key=lambda r: int(r[1:])):
        label = str(labels.get(ref, {}).get("label", "")).strip()
        if label and _phrase(label).search(_plain(edited)):
            found.append(f"{where}: {{{ref}}} written out as “{label}”; keep the placeholder")
    return found


def _item_phrases(line: Mapping[str, Any]) -> list[str]:
    """The words a Step might use for a line's item: its name and plural, and their endings of
    two words or more ("coconut oil" of "Cold-pressed coconut oil")."""
    phrases: list[str] = []
    for name in (line["item"], line.get("item_plural") or ""):
        words = name.lower().split(",")[0].split()
        for start in range(max(1, len(words) - 1)):
            phrase = " ".join(words[start:])
            if phrase and phrase not in phrases:
                phrases.append(phrase)
    return phrases


def _stale_words(
    edited: Method, ops: Sequence[Mapping[str, Any]], original_lines: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    found = []
    for op in ops:
        line = original_lines.get(str(op.get("line", "")))
        if op.get("op") not in ("change_line", "drop_line") or line is None:
            continue
        new_item = str(op.get("item", "")).lower() if op["op"] == "change_line" else ""
        if new_item == line["item"].lower():
            continue  # A new amount or note: the item's words still hold.
        for where, text in _places(edited).items():
            for phrase in _item_phrases(line):
                if phrase not in new_item and _phrase(phrase).search(_plain(text)):
                    found.append(f"{where}: still says “{phrase}”, which this turn changed")
                    break
    return found


def soft_findings(
    level: str,
    edited: Method,
    original: Method,
    labels: Labels,
    ops: Sequence[Mapping[str, Any]],
    original_lines: Mapping[str, Mapping[str, Any]],
) -> Findings:
    """The new problems the turn's Step edits brought in, by check name (empty lists dropped).
    `edited` is the Level's whole Method after the turn, `original` the same Method before it
    (the Original's when the Level had no Step edits), so only the places this turn wrote are
    checked; `original_lines` the copy's lines by id before the turn, so a renamed line's old
    item is the name this turn replaced (a line added in the chat too)."""
    del level  # Every check here reads the same at each Level.
    after, before = _places(edited), _places(original)
    found: Findings = {"stray_digits": [], "number_words": [], "placeholder_written_out": []}
    for where, text in after.items():
        was = before.get(where, "")
        if text == was:
            continue
        found["stray_digits"] += _new_digits(where, text, was)
        found["number_words"] += _new_number_words(where, text, was)
        found["placeholder_written_out"] += _written_out(where, text, was, labels)
    found["stale_words"] = _stale_words(edited, ops, original_lines)
    return {name: items for name, items in found.items() if items}


@dataclass
class Checked:
    """One answer's findings: `hard` refuses its edits, `soft` only counts against it."""

    hard: Findings = field(default_factory=dict)
    soft: Findings = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return not any(self.hard.values())

    @property
    def soft_count(self) -> int:
        return sum(len(items) for items in self.soft.values())

    @property
    def clean(self) -> bool:
        """Nothing found: no retry needed."""
        return self.passed and self.soft_count == 0

    def as_dict(self) -> Findings:
        """Every finding by check name, for `chat_turns.findings` and the retry's prompt."""
        return {name: list(items) for name, items in (*self.hard.items(), *self.soft.items()) if items}


def better(first: Checked, retry: Checked | None) -> Literal["first", "retry"] | None:
    """Which answer to apply (§7.5): of two that pass the hard checks, the one with fewer soft
    findings (the first on a tie); of one, that one; of none, neither (`data-edits-failed`)."""
    if retry is None or not retry.passed:
        return "first" if first.passed else None
    if not first.passed:
        return "retry"
    return "retry" if retry.soft_count < first.soft_count else "first"
