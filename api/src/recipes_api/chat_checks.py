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
    baseline; the chat keeps only the new). These never cause the retry: the number review
    (`chat_numbers`, §7.6) makes each amount of time, temperature or size a placeholder, and a
    number it judged words (`as_text`) isn't found again. One it judged an ingredient's amount
    ("2 eggs") stays, and the review adds `ingredient_amounts`, which does get the retry;
  - `placeholder_written_out`: a `{rN}` of the Original text gone from the edited text while its
    label now appears there outside any placeholder;
  - `stale_words`: after a `change_line` that renames an item, or a `drop_line`, the old item's
    words (the line's item before the turn) outside placeholders anywhere in that Level's Steps;
    and in each affected Technique span (`Techniques.affected_spans`), a tool it relies on (its `tool`;
    "pot or saucepan" is each alone) that is gone (the chat dropped its Equipment item, and no
    item in use names it) still written in one of the span's places;
  - `coverage`: every Sub-step of an affected Technique span needs a `step_text` or a `keep`
    (a `step_text` that writes it out unchanged counts too). A Step's own text ("5") needs one
    only when the span has none of that Step's Sub-steps. A span is affected when the answer
    names it, or when one of its places really changes in this turn (`Applied.places`); a turn
    that names none and changes none of a span's places (or a Version without spans) requires
    nothing. "3.1 wasn't addressed: edit it, or keep it if it stays right for the change".
- Not used: `missing_links`, `invented_links`, `long_sentences`, `banned_words`,
  `microwave_outside_tip`.

`Checked.needs_retry` says whether an answer gets the retry; `better` picks which of the first
answer and the retry is applied (§7.5). Findings are JSON-able
dicts by check name, each item a sentence naming its place ("step 11: ..."), for
`chat_turns.findings` and the retry's prompt.
"""

import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from recipes_api.revision_checks import ANY_PLACEHOLDER, NUMBER_WORDS, check_revision, texts

Method = Sequence[Mapping[str, Any]]
Findings = dict[str, list[str]]
Labels = Mapping[str, Mapping[str, Any]]

HARD = ("blank_text", "undeclared_links")
# The checks on numbers left plain: the number review handles them (§7.6), never the retry.
NUMBER_CHECKS = ("stray_digits", "number_words")
# The number review's own finding: a number it judged an ingredient's amount (§7.6), for the retry.
INGREDIENT_AMOUNTS = "ingredient_amounts"
# Ops that address a place (`coverage`).
ADDRESS_OPS = ("step_text", "keep")
DIGITS = re.compile(r"[\d½⅓⅔¼¾⅛⅜⅝⅞⅕⅖⅗⅘⅙⅚]+(?:[.,/]\d+)?")
# A number in digits with the rest of its range, as the number review is asked about it: "20-30".
NUMBER_PHRASE = re.compile(rf"{DIGITS.pattern}(?:\s*(?:-|–|to|or)\s*{DIGITS.pattern})?")
# Per place ("step 3.2"), the numbers the number review judged words, not amounts (`number_tokens`).
AsText = Mapping[str, Collection[str]]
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


def number_tokens(words: str) -> list[str]:
    """What the checks count of a number as written: its digits ("20-30" → "20", "30"), or its
    number words, in lower case ("A minute" → "a minute")."""
    return DIGITS.findall(words) or [" ".join(words.lower().split())]


def _digits(edited: str, original: str, as_text: Collection[str] = ()) -> list[str]:
    before = Counter(DIGITS.findall(_plain(original)))
    after = Counter(DIGITS.findall(_plain(edited)))
    return [d for d in (after - before).elements() if d not in as_text]


def _number_words(edited: str, original: str, as_text: Collection[str] = ()) -> list[str]:
    def words(text: str) -> Counter[str]:
        return Counter(" ".join(m[0].lower().split()) for m in NUMBER_WORDS.finditer(text))

    return [w for w in (words(edited) - words(original)).elements() if w not in as_text]


def _new_digits(where: str, edited: str, original: str, as_text: Collection[str] = ()) -> list[str]:
    new = _digits(edited, original, as_text)
    return [f"{where}: {', '.join(new)} written as digits; use a placeholder"] if new else []


def _new_number_words(where: str, edited: str, original: str, as_text: Collection[str] = ()) -> list[str]:
    return [f"{where}: {w}" for w in _number_words(edited, original, as_text)]


def new_numbers(edited: str, original: str, as_text: Collection[str] = ()) -> list[str]:
    """The numbers a place's edit brought in, as written there, for the number review (§7.6):
    digits with the rest of their range ("20-30"), and number words before a unit ("a minute"),
    in text order, each time it is written ("30 seconds, stir, then 30 seconds more" asks about
    both); less those already judged words (`as_text`)."""
    digits, words = set(_digits(edited, original, as_text)), set(_number_words(edited, original, as_text))
    plain = _plain(edited)
    found = [(m.start(), m[0]) for m in NUMBER_PHRASE.finditer(plain) if digits & set(DIGITS.findall(m[0]))]
    found += [(m.start(), m[0]) for m in NUMBER_WORDS.finditer(plain) if " ".join(m[0].lower().split()) in words]
    return [phrase for _, phrase in sorted(found)]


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


@dataclass(frozen=True)
class Techniques:
    """What the turn's Technique checks read: the Level's spans (`techniques.spans_at`: `id`,
    `places`, `relies_on` as `[{tool, job}]`...), the ids of the ones the answer named as
    affected, the names of the copy's Equipment items after the turn, dropped (in this chat,
    this turn's too) and still in use, and the places the turn's Step edits really changed
    (`Applied.places`). A tool is gone when a dropped item's name says it and no item in use
    does: a tool the Reader only mentions (the replacement, say) is not."""

    spans: Sequence[Mapping[str, Any]] = ()
    affected: Sequence[str] = ()
    dropped: Sequence[str] = ()
    in_use: Sequence[str] = ()
    changed: Sequence[str] = ()

    def affected_spans(self) -> list[Mapping[str, Any]]:
        """Each affected span in span order, once: one the answer named (ids that aren't a span
        are ignored), or one with a place the turn changed."""
        named = {str(i) for i in self.affected}
        changed = {str(p) for p in self.changed}
        return [
            span
            for span in self.spans
            if span.get("id") in named or changed & {str(p) for p in span.get("places") or []}
        ]

    def gone(self, tool: str) -> bool:
        return _mentioned(tool, self.dropped) and not _mentioned(tool, self.in_use)


def _tool_pattern(tool: str) -> re.Pattern[str] | None:
    """A tool's words as a phrase, any case, a hyphen or space between words or none, plural
    too: "heat-proof bowl" finds "heatproof bowls"."""
    words = re.findall(r"[a-z0-9]+", tool.lower())
    if not words:
        return None
    return re.compile(r"(?<!\w)" + r"[\s-]*".join(map(re.escape, words)) + r"(?:e?s)?(?!\w)", re.I)


def _alternatives(tool: str) -> list[str]:
    """"pot or saucepan" (or "sieve/sifter") is two tools, each checked alone."""
    return [t.strip() for t in re.split(r"\s+or\s+|/", tool) if t.strip()]


def _mentioned(tool: str, texts: Sequence[str]) -> bool:
    pattern = _tool_pattern(tool)
    return pattern is not None and any(pattern.search(text) for text in texts)


def _tool_names(span: Mapping[str, Any]) -> list[str]:
    """A span's tools by name (`relies_on`'s `tool`s)."""
    raw = span.get("relies_on")
    return [str(t["tool"]) for t in raw if isinstance(t, Mapping) and t.get("tool")] if isinstance(raw, list) else []


def _span_stale_words(edited: Method, techniques: Techniques) -> list[str]:
    found = []
    for span in techniques.affected_spans():
        tools = [t for tool in _tool_names(span) for t in _alternatives(tool)]
        gone = [t for t in tools if techniques.gone(t)]
        for place in span.get("places") or []:
            text = _places(edited).get(f"step {place}")
            if text is None:
                continue
            for tool in gone:
                pattern = _tool_pattern(tool)
                if pattern is not None and pattern.search(_plain(text)):
                    found.append(f"step {place}: still says “{tool}”, which this change no longer uses")
                    break
    return found


def _document_order(method: Method) -> dict[str, int]:
    places = []
    for n, step in enumerate(method, 1):
        places += [str(n), *(f"{n}.{k}" for k in range(1, len(step["substeps"]) + 1))]
    return {place: i for i, place in enumerate(places)}


def _must_rewrite(places: set[str]) -> set[str]:
    """Of a group of places, the ones a turn must address, Step by Step: a Step's Sub-steps in
    the group, or its lead when the group has none of its Sub-steps (a lead only introduces
    what its Sub-steps do)."""
    by_step: dict[str, set[str]] = {}
    for place in places:
        by_step.setdefault(place.partition(".")[0], set()).add(place)
    return {p for group in by_step.values() for p in ({q for q in group if "." in q} or group)}


def coverage_findings(method: Method, ops: Sequence[Mapping[str, Any]], techniques: Techniques) -> list[str]:
    """The places the turn had to address and didn't (§7.2): the places of each affected span,
    Step by Step (`_must_rewrite`: its Sub-steps there, or a Step's own text when the span has
    none of them). A place is addressed by a `step_text` (even one that leaves its words as they
    were) or a `keep`. Steps the turn edits outside the affected spans require nothing more."""
    order = _document_order(method)
    addressed = {str(o.get("place")) for o in ops if o.get("op") in ADDRESS_OPS}
    required: set[str] = set()
    for span in techniques.affected_spans():
        required |= _must_rewrite({str(p) for p in span.get("places") or [] if str(p) in order})
    missing = sorted((p for p in required - addressed if p in order), key=order.__getitem__)
    return [f"{place} wasn't addressed: edit it, or keep it if it stays right for the change" for place in missing]


def soft_findings(
    level: str,
    edited: Method,
    original: Method,
    labels: Labels,
    ops: Sequence[Mapping[str, Any]],
    original_lines: Mapping[str, Mapping[str, Any]],
    techniques: Techniques | None = None,
    as_text: AsText | None = None,
) -> Findings:
    """The new problems the turn's Step edits brought in, by check name (empty lists dropped).
    `edited` is the Level's whole Method after the turn, `original` the same Method before it
    (the Original's when the Level had no Step edits), so only the places this turn wrote are
    checked; `original_lines` the copy's lines by id before the turn, so a renamed line's old
    item is the name this turn replaced (a line added in the chat too). With `techniques`, the
    coverage check and the spans' stale tools too. `as_text`: numbers the number review judged
    words, by place, never found again."""
    del level  # Every check here reads the same at each Level.
    after, before = _places(edited), _places(original)
    found: Findings = {"stray_digits": [], "number_words": [], "placeholder_written_out": []}
    for where, text in after.items():
        was = before.get(where, "")
        if text == was:
            continue
        words = (as_text or {}).get(where, ())
        found["stray_digits"] += _new_digits(where, text, was, words)
        found["number_words"] += _new_number_words(where, text, was, words)
        found["placeholder_written_out"] += _written_out(where, text, was, labels)
    found["stale_words"] = _stale_words(edited, ops, original_lines)
    if techniques is not None:
        found["stale_words"] += _span_stale_words(edited, techniques)
        found["coverage"] = coverage_findings(edited, ops, techniques)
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
        """Nothing found."""
        return self.passed and self.soft_count == 0

    @property
    def numbers(self) -> bool:
        """Numbers left plain: for the number review (§7.6)."""
        return any(self.soft.get(name) for name in NUMBER_CHECKS)

    @property
    def needs_retry(self) -> bool:
        """A hard finding, or a soft one other than numbers left plain (§7.5): those go to the
        number review, and any it couldn't fix stay as written."""
        return not self.passed or any(items for name, items in self.soft.items() if name not in NUMBER_CHECKS)

    def for_retry(self) -> Findings:
        """The findings the retry's prompt names: not the numbers, which code handles."""
        return {name: items for name, items in self.as_dict().items() if name not in NUMBER_CHECKS}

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
