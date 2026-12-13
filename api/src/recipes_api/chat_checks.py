"""The checks on a turn's Chat edits (spec-reader-chat §7), as pure functions on plain dicts:
Methods as `[{text, substeps}]`, ops as dicts (`op.model_dump()`), labels as `reader.labels_at`
gives them (`{"r8": {"kind", "label"}}`, the words the page renders at the turn's Level and
Scale).

- **Hard** (`hard_findings`): the applier's refusals (`chat_edits.Refused.findings`), plus
  `revision_checks.check_revision`'s `blank_text` and `undeclared_links` on the edited Method,
  after the turn's new References are numbered; and `dropped_refs`, a Step of the turn's Level
  that still uses the Reference of a line or Equipment item the chat dropped ("Step 4 still uses
  {r20} (stand mixer), which is dropped: rewrite Step 4 with a step op, or don't drop it"; one
  dropped earlier only in a Step the turn wrote or kept: `dropped_refs_findings`). Any hard
  finding refuses the turn's edits (and gets the edits-only retry).
- **Soft** (`soft_findings`): feed the one retry, and are applied anyway if the retry does no
  better. "New" means in the edited text of a place but not in its text before the turn (the
  Original's, unless an earlier turn edited it). In a Step a `step` op rewrote whole, a place's
  text before is the whole Step's texts before (`baselines`): its Sub-steps may have moved, so a
  sentence or number that was anywhere in the Step isn't new, and a text the Step had word for
  word isn't checked at all:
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
    item in use names it) still written in one of the span's places, unless where it is written
    sets it aside (`set_aside`: "without a sieve", "instead of sifting", "a sifter would do");
  - `coverage`: every Step of an affected Technique span (its places are whole Steps) needs a
    `step` op or a `keep` at the Step (a `step` that writes it out unchanged counts too; a `keep`
    of a Step still holding a dropped item's Reference doesn't). A span
    is affected when the answer names it, or when one of its Steps really changes in this turn
    (`Applied.places`, by Step); a turn that names none and changes none of a span's Steps (or a
    Version without spans) requires nothing. "Step 3 wasn't addressed: rewrite it whole with a
    step op, or keep it if it stays right for the change".
  - `lost_refs`: a `step` op that lost a Reference the Step had, now nowhere in the Level's
    Method: an ingredient's or group's whose line is still in the recipe, or every Reference
    its Sub-steps held ("Step 3 lost {r8} (coconut oil): keep it, or drop what it belongs to").
    A time, temperature, amount or tool that only served the replaced way of doing it may go,
    and so may one whose line or Equipment item the chat dropped (`lost_refs_findings`).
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
# Ops that address a Technique span's Step (`coverage`): whole, or kept.
ADDRESS_OPS = ("step", "keep")
DIGITS = re.compile(r"[\d½⅓⅔¼¾⅛⅜⅝⅞⅕⅖⅗⅘⅙⅚]+(?:[.,/]\d+)?")
# A number in digits with the rest of its range, as the number review is asked about it: "20-30".
NUMBER_PHRASE = re.compile(rf"{DIGITS.pattern}(?:\s*(?:-|–|to|or)\s*{DIGITS.pattern})?")
# Per place ("step 3.2"), the numbers the number review judged words, not amounts (`number_tokens`).
AsText = Mapping[str, Collection[str]]
_REFERENCE = re.compile(r"\{(r\d+)\}")


def _places(method: Method) -> dict[str, str]:
    """Each text by place ("step 3", "step 3.2"), as `check_revision` names them."""
    return dict(texts([dict(step) for step in method]))


def _step(where_or_place: str) -> str:
    """The Step of "step 3.2" or "3.2": "3"."""
    return where_or_place.removeprefix("step ").partition(".")[0]


def whole_steps(ops: Sequence[Mapping[str, Any]]) -> set[str]:
    """The Steps the turn's `step` ops rewrote whole ("3")."""
    return {str(o.get("place")) for o in ops if o.get("op") == "step"}


def baselines(edited: Method, original: Method, whole: Collection[str] = ()) -> dict[str, str]:
    """Each place of `edited` ("step 3.2") with its text before the turn: the same place's in
    `original`, or "" for a place it didn't have; in a Step of `whole`, all of that Step's
    texts in `original`, one a line, so moved Sub-steps and their numbers aren't new."""
    before = _places(original)
    steps: dict[str, list[str]] = {}
    for where, text in before.items():
        steps.setdefault(_step(where), []).append(text)
    return {
        where: "\n".join(steps.get(_step(where), [])) if _step(where) in whole else before.get(where, "")
        for where in _places(edited)
    }


def _unchanged(where: str, text: str, original: Method, whole: Collection[str]) -> bool:
    """Whether a place's text is as it was: its own text before, or in a Step rewritten whole,
    any text that Step had."""
    before = _places(original)
    if _step(where) in whole:
        return any(text == was for w, was in before.items() if _step(w) == _step(where))
    return text == before.get(where, "")


def _plain(text: str) -> str:
    """The text outside any placeholder."""
    return ANY_PLACEHOLDER.sub(" ", text)


def _phrase(words: str) -> re.Pattern[str]:
    """`words` as a whole phrase, any case: "coconut oil" in "chocolate-coconut oil mixture"."""
    return re.compile(rf"(?<!\w){re.escape(words)}(?!\w)", re.I)


def hard_findings(
    level: str,
    edited: Method,
    original: Method,
    refusals: Findings | None = None,
    ops: Sequence[Mapping[str, Any]] = (),
    recipe: "RecipeRefs | None" = None,
) -> Findings:
    """The applier's refusals and the edited Method's blank texts and undeclared `{nN}`; with
    `recipe` (the copy's References after the turn), the Steps still using a dropped line's or
    item's Reference (`dropped_refs`, `dropped_refs_findings`)."""
    found = {name: list(items) for name, items in (refusals or {}).items() if items}
    checks = check_revision(level, [dict(s) for s in edited], [dict(s) for s in original], {})
    found |= {name: checks[name] for name in HARD if checks[name]}
    if recipe is not None and (dropped := dropped_refs_findings(edited, ops, recipe)):
        found["dropped_refs"] = dropped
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


def _written_out(where: str, edited: str, original: str, labels: Labels, still: str = "") -> list[str]:
    """A `{rN}` of `original` gone from `edited` (and from `still`, the rest of a Step rewritten
    whole) while its label is written in `edited`."""
    gone = set(_REFERENCE.findall(original)) - set(_REFERENCE.findall(edited)) - set(_REFERENCE.findall(still))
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
        are ignored), or one with a Step the turn changed (any place in it)."""
        named = {str(i) for i in self.affected}
        changed = {_step(str(p)) for p in self.changed}
        return [span for span in self.spans if span.get("id") in named or changed & set(span_steps(span))]

    def gone(self, tool: str) -> bool:
        return _mentioned(tool, self.dropped) and not _mentioned(tool, self.in_use)


def span_steps(span: Mapping[str, Any]) -> list[str]:
    """A span's places as whole Steps ("3"; a "3.1" stored before is its Step), in order."""
    return list(dict.fromkeys(_step(str(p)) for p in span.get("places") or []))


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


# A clause's ends: a sentence's or clause's punctuation (not a decimal point), a dash between
# spaces, "but".
_CLAUSE_END = re.compile(r"[.;:!?](?=\s|$)|[,()\n]|\s[—–-]\s|\bbut\b", re.I)
# A determiner or possessive, before which a tool's phrase may also take any one adjective
# ("your trusty fine-mesh sieve").
_DETERMINER = r"(?:a|an|the|your|my|our|their|its|any|one|some|this|that|another)"
# The words a tool's own noun phrase may have before it: determiners, possessives and the
# adjectives tools take ("a fine-mesh sieve", "your stand mixer"), and any one adjective after a
# determiner. Nothing else: "without stirring over the saucepan" doesn't set the saucepan aside.
_TOOL_WORDS = (
    r"(?:a|an|the|your|my|any|one|some|this|that|another|separate|proper|real|dedicated|regular|"
    r"fine|fine-mesh|mesh|wire|metal|large|small|big|medium|deep|heavy|heavy-bottomed|"
    r"heat-?proof|electric|stand|hand|hot|warm|simmering|boiling)"
)
_NOUN_WORDS = rf"(?:{_DETERMINER}\s+(?:[a-z][\w-]*\s+)?)?(?:{_TOOL_WORDS}\s+){{0,3}}"
# The tool's phrase may follow another set aside with it: "no pot or water", "no pot of water",
# "skip the saucepan and water bath"; after "and" only with no determiner of its own: "no water
# and the saucepan is dry" uses the saucepan.
_TOOL_PHRASE = (
    rf"{_NOUN_WORDS}(?:[\w-]+\s+(?:(?:or|nor|of)\s+{_NOUN_WORDS}|and\s+(?!{_DETERMINER}\b)(?:{_TOOL_WORDS}\s+){{0,3}})){{0,2}}"
)
# How a replaced or compared way is done, between the marker and the tool's phrase ("rather than
# using a water bath", "instead of with the mixer", "rather than pushing it through a sieve",
# "instead of melting it over a pot of water").
_CONNECTOR = (
    r"(?:using|use|with|by|in|into|on|over|through|"
    r"\w+ing\s+(?:it|them|this|that|everything)\s+(?:through|into|in|over|on))"
)
# After "instead of", "rather than", "in place of" or "in lieu of" the replaced way may also be any
# "-ing" verb, with a particle: "instead of reaching for the rolling pin", "rather than dragging
# out the food processor", "instead of setting up a water bath".
_REPLACED_WAY = r"(?:" + _CONNECTOR + r"|\w+ing(?:\s+(?:for|out|up|on|off))?)"
# Right before the tool's phrase (its own determiners and adjectives between at most): the tool
# is absent ("without", "no", "no need for", "no need to", "no call for", "skip", "missing",
# "forget" but not "don't forget", "saves you from using") or replaced ("instead of", "rather
# than", "in place of", "replaces", "stands in for", "unlike with"), a replacement taking one
# connector too ("instead of using a double boiler"). A bare "than" compares only with a
# connector ("longer than with a mixer"): "wider than the saucepan" uses the saucepan. The
# imperative "replace" puts a thing back ("Replace the saucepan's lid"), so only "replaces",
# "replaced" and "replacing" count.
_ASIDE_BEFORE = re.compile(
    r"(?:\b(?:instead\s+of|rather\s+than|in\s+place\s+of|in\s+lieu\s+of)(?:\s+" + _REPLACED_WAY + r")?|"
    r"\b(?:without|replaces|replaced|replacing|unlike|"
    r"stands?\s+in\s+for|standing\s+in\s+for|stood\s+in\s+for)(?:\s+" + _CONNECTOR + r")?|"
    r"\b(?:skip|skipping|lack|lacking|missing|no|no\s+(?:need|call)\s+(?:for|of|to(?:\s+(?:use|have))?)|"
    r"saves?\s+you(?:\s+from)?(?:\s+(?:using|having|needing))?)|"
    r"(?<!n['’]t\s)(?<!not\s)\bforget|"
    r"\bthan\s+" + _CONNECTOR + r")"
    rf"\s+{_TOOL_PHRASE}$",
    re.I,
)
# Having, needing or using negated ("don't have a sieve", "not having a thermometer", "you won't
# need a pot"). A bare "not" doesn't count: "don't let the bowl touch the water" is still the old
# way's instruction. Only when nothing follows in its clause but filler ("for this recipe", "this
# way", another tool set aside with it) or, for a verb, its object ("you don't need to sift the
# flour") (`_IDLE_REST`): "don't use the sieve yet", "for the sugar", "until Step 5", "on high
# speed" or "too hot" is how or when to use it.
_NEGATED_BEFORE = re.compile(
    r"(?:\bnot\b|n['’]t\b)\s+(?:\w+\s+)?(?:have|has|had|having|need|needs|needed|own|use|using|require|requires|required)"
    rf"(?:\s+to(?:\s+(?:use|have))?)?\s+{_TOOL_PHRASE}$",
    re.I,
)
_IDLE_REST = re.compile(
    rf"^(?:\s+(?:or|nor|of|and)\s+{_NOUN_WORDS}[\w-]+)*"
    r"(?:\s+(?:here|now|either|anymore|any\s+more|at\s+all|today|this\s+(?:time|way)|"
    r"for\s+(?:this|it|that)(?:\s+(?:recipe|step|one|part|method|version|batch))?))*\s*$",
    re.I,
)

def _idle(clause: str, rest: str) -> bool:
    """Whether `rest`, after a negated tool, says nothing of how or when it's used (`_IDLE_REST`);
    after a verb ("don't need to sift"), its object first."""
    if _IDLE_REST.match(rest):
        return True
    if re.search(r"\bto\s+$", clause):
        return any(_IDLE_REST.match(rest[m.end() :]) for m in _verb_objects(rest))
    return False


def _verb_objects(rest: str) -> list[re.Match[str]]:
    """The ways `rest` may start with a verb's object: "the flour", "the cocoa powder"."""
    found = []
    for words in (1, 2):
        m = re.match(
            rf"^\s+(?:it|them|{_DETERMINER}(?:\s+[\w-]+){{{words}}})(?=\W|$)", rest, re.I
        )
        if m:
            found.append(m)
    return found
# A way of doing it (a word in "-ing") right after "like", "than" or "not": "just like sifting",
# "longer than sifting", "since you're not sifting". "like the saucepan" compares nothing away.
_DOING_BEFORE = re.compile(r"\b(?:like|than|not|n['’]t)\s+$", re.I)
# Right after the tool's phrase: that it isn't needed ("the sieve isn't needed").
_ASIDE_AFTER = re.compile(
    r"^\s*(?:(?:is|are)?\s*(?:not|n['’]t)\s+(?:needed|necessary|required|essential)|(?:is\s+|are\s+)?(?:unnecessary|optional))\b",
    re.I,
)
# What it "would do", only as a comparison: the job or work it would do ("the job a sifter
# would do", "what a sieve would do", "as a sieve would", "the way a sieve would", "like a sieve
# would"). "then the sieve would do the rest" uses it.
_WOULD_AFTER = re.compile(r"^\s*(?:would|could)\b", re.I)
_WOULD_BEFORE = re.compile(rf"\b(?:job|work|what|as|way|like)\s+{_NOUN_WORDS}$", re.I)
# Its job done by something else: "doing the sieve's job".
_JOB_AFTER = re.compile(r"^['’]s\s+(?:job|work|role)\b", re.I)
_JOB_BEFORE = re.compile(rf"\b(?:do|does|did|doing|done)\s+{_NOUN_WORDS}$", re.I)


def set_aside(text: str, start: int, end: int) -> bool:
    """Whether the words at `text[start:end]` (a tool, or a way of doing it) are set aside, not
    used, read on the tool's own phrase in its clause: right before it (its determiners and
    adjectives between at most, or another tool set aside with it: "no pot or water") a word
    says it's absent, replaced or compared ("without a sieve", "no need to sift", "instead of
    using a double boiler", "longer than with a mixer", "this replaces the sieve"), or having,
    needing or using it is negated ("don't have a fine-mesh sieve", "not having a thermometer")
    and not just put off ("don't use the sieve yet"); a way of doing it right after "like",
    "than" or "not" ("just like sifting", "since you're not sifting"); or right after it, that
    it isn't needed ("the sieve isn't needed"), what it would do in a comparison ("the job a
    sifter would do", "the way a sieve would") or its job done ("doing the sieve's job"). A
    placeholder reads as a word (`{r10}` in "no longer than {r10} over the pot" is no tool
    phrase). The app's stale tools (`_span_stale_words`) and the eval's leftovers
    (`evals/chat_eval.check_run`) both read it."""
    text = ANY_PLACEHOLDER.sub(lambda m: "X" * len(m.group(0)), text)  # same length: start and end hold
    before = text[:start]
    cut = max((m.end() for m in _CLAUSE_END.finditer(before)), default=0)
    word = re.match(r"\w*", text[start:])
    doing = bool(word and word.group(0).lower().endswith("ing"))
    after = re.sub(r"^\w+", "", text[end:])  # the rest of a word matched in part ("sift" of "sifter")
    stop = _CLAUSE_END.search(after)
    clause, rest = before[cut:], after[: stop.start() if stop else len(after)]
    return bool(
        _ASIDE_BEFORE.search(clause)
        or (_NEGATED_BEFORE.search(clause) and _idle(clause, rest))
        or (doing and _DOING_BEFORE.search(clause))
        or _ASIDE_AFTER.search(rest)
        or (_WOULD_AFTER.search(rest) and _WOULD_BEFORE.search(clause))
        or (_JOB_AFTER.search(rest) and _JOB_BEFORE.search(clause))
    )


def _still_used(pattern: re.Pattern[str], text: str) -> bool:
    """Whether `text` names the tool anywhere but where it sets it aside (`set_aside`)."""
    return any(not set_aside(text, m.start(), m.end()) for m in pattern.finditer(text))


def _span_stale_words(edited: Method, techniques: Techniques) -> list[str]:
    found = []
    places = _places(edited)
    for span in techniques.affected_spans():
        tools = [t for tool in _tool_names(span) for t in _alternatives(tool)]
        gone = [t for t in tools if techniques.gone(t)]
        steps = set(span_steps(span))
        for where, text in places.items():
            if _step(where) not in steps:
                continue
            place = where.removeprefix("step ")
            for tool in gone:
                pattern = _tool_pattern(tool)
                if pattern is not None and _still_used(pattern, text):
                    found.append(f"step {place}: still says “{tool}”, which this change no longer uses")
                    break
    return found


@dataclass(frozen=True)
class RecipeRefs:
    """What the lost-References check reads of the copy after the turn: each Reference's `kind`
    and `target` by id, the lines and Equipment items dropped (in this chat, this turn's too),
    and each group's line ids."""

    refs: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    dropped: Collection[str] = ()
    groups: Mapping[str, Collection[str]] = field(default_factory=dict)
    names: Mapping[str, str] = field(default_factory=dict)  # each line's item, item's and group's name, by id

    @classmethod
    def of(cls, chat_copy: Mapping[str, Any]) -> "RecipeRefs":
        names = {str(e["id"]): str(e.get("name") or "") for e in chat_copy["equipment"]}
        for g in chat_copy["groups"]:
            names[str(g["id"])] = str(g.get("name") or "")
            names |= {str(line["id"]): str(line.get("item") or "") for line in g["lines"]}
        return cls(
            {str(r["id"]): (str(r["kind"]), str(r.get("target", ""))) for r in chat_copy["refs"]},
            {*chat_copy["dropped"]["lines"], *chat_copy["dropped"]["equipment"]},
            {str(g["id"]): [str(line["id"]) for line in g["lines"]] for g in chat_copy["groups"]},
            names,
        )

    def in_recipe(self, ref: str) -> bool:
        """Whether what a Reference points at is still in the recipe: its line or Equipment item
        not dropped, a group with a line left. A time, temperature or amount always is."""
        kind, target = self.refs.get(ref, ("", ""))
        if kind == "group":
            return any(line not in self.dropped for line in self.groups.get(target, [target]))
        return target not in self.dropped


def _refs_in(texts: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(r for text in texts for r in _REFERENCE.findall(text)))


def lost_refs_findings(edited: Method, original: Method, ops: Sequence[Mapping[str, Any]], labels: Labels, recipe: RecipeRefs) -> list[str]:
    """The References a `step` op lost by mistake (§7.2). A Reference is lost when the Step had
    it before the turn and it is now nowhere in the Level's Method (another Reference to the
    same line counts as it). A lost one counts when:
    - it is an ingredient's or a group's whose line is still in the recipe (the Reader would be
      told to buy what no Step uses), or
    - the Step had Sub-steps and every Reference they held is lost (the Step was cut down,
      not rewritten).
    A duration, temperature, fixed amount or tool that only served the way of doing it the turn
    replaced may go (the water of a water bath swapped for the microwave), and so may one whose
    line or Equipment item the chat dropped."""
    found = []
    after = _refs_in([t for step in edited for t in (step["text"], *step["substeps"])])
    kept_targets = {recipe.refs[r][1] for r in after if r in recipe.refs and recipe.refs[r][1]}
    for step in sorted(whole_steps(ops) & {str(n) for n in range(1, min(len(edited), len(original)) + 1)}, key=int):
        was = original[int(step) - 1]
        lost = [
            r for r in _refs_in([was["text"], *was["substeps"]])
            if r not in after and recipe.in_recipe(r) and recipe.refs.get(r, ("", ""))[1] not in kept_targets
        ]  # fmt: skip
        named = [r for r in lost if recipe.refs.get(r, ("", ""))[0] in ("ingredient", "group")]
        held = [r for r in _refs_in(list(was["substeps"])) if recipe.in_recipe(r)]
        if held and all(r in lost for r in held):
            named = [r for r in lost if r in named or r in held]
        if not named:
            continue
        words = ", ".join(f"{{{r}}} ({labels[r]['label']})" if labels.get(r, {}).get("label") else f"{{{r}}}" for r in named)
        keep, belong = ("it", "it belongs") if len(named) == 1 else ("them", "they belong")
        found.append(f"Step {step} lost {words}: keep {keep}, or drop what {belong} to")
    return found


def _dropped_targets(ref: str, recipe: RecipeRefs) -> list[str]:
    """What a Reference points at that the chat dropped: its line or Equipment item, or a
    group's lines once every one is dropped. A time, temperature or amount points at nothing."""
    if recipe.in_recipe(ref):
        return []
    kind, target = recipe.refs.get(ref, ("", ""))
    if kind == "group":
        return list(recipe.groups.get(target, [target]))
    return [target] if kind in ("ingredient", "equipment") else []


def _held_dropped(step: Mapping[str, Any], recipe: RecipeRefs) -> list[str]:
    """The References a Step (its own text and every Sub-step) holds to something dropped."""
    return [r for r in _refs_in([step["text"], *step["substeps"]]) if _dropped_targets(r, recipe)]


def dropped_refs_findings(edited: Method, ops: Sequence[Mapping[str, Any]], recipe: RecipeRefs) -> list[str]:
    """The Steps of the turn's Level that still use a dropped line's or Equipment item's
    Reference after the turn (a hard finding, §7.2): the page would show it struck through, and
    with the struck words hidden the Step reads "into the  bowl". One dropped this turn counts in
    any Step; one dropped earlier only in a Step this turn wrote or kept (`step`, `step_text`,
    `keep`), so a turn at a Level the chat hasn't rewritten yet (its Original Steps, with the
    rewrite bar for them, §9.2) isn't held to the earlier drop. A `keep` never excuses it."""
    now = {str(o.get("line") or o.get("equipment")) for o in ops if o.get("op") in ("drop_line", "drop_equipment")}
    touched = {_step(str(o.get("place"))) for o in ops if o.get("op") in ("step", "step_text", "keep")}
    found = []
    for n, step in enumerate(edited, 1):
        for ref in _held_dropped(step, recipe):
            targets = _dropped_targets(ref, recipe)
            if str(n) not in touched and not now & set(targets):
                continue
            name = recipe.names.get(recipe.refs[ref][1], "")
            words = f"{{{ref}}} ({name})" if name else f"{{{ref}}}"
            found.append(f"Step {n} still uses {words}, which is dropped: rewrite Step {n} with a step op, or don't drop it")
    return found


def _document_order(method: Method) -> dict[str, int]:
    places = []
    for n, step in enumerate(method, 1):
        places += [str(n), *(f"{n}.{k}" for k in range(1, len(step["substeps"]) + 1))]
    return {place: i for i, place in enumerate(places)}


def _keeps_dropped(method: Method, place: str, recipe: RecipeRefs | None) -> bool:
    """Whether a `keep` at `place` keeps a Step that still holds a dropped item's Reference."""
    if recipe is None or not place.isdigit() or not 1 <= int(place) <= len(method):
        return False
    return bool(_held_dropped(method[int(place) - 1], recipe))


def _must_rewrite(places: set[str]) -> set[str]:
    """Of a group of places, the ones a turn must address: their whole Steps ("3.2" is "3")."""
    return {_step(p) for p in places}


def coverage_findings(
    method: Method, ops: Sequence[Mapping[str, Any]], techniques: Techniques, recipe: RecipeRefs | None = None
) -> list[str]:
    """The Steps the turn had to address and didn't (§7.2): each Step of each affected span. A
    Step is addressed by a `step` op (even one that leaves it as it was) or a `keep` at the
    Step, but with `recipe`, a `keep` doesn't address a Step that still holds a dropped line's
    or item's Reference (`dropped_refs_findings`). Steps the turn edits outside the affected
    spans require nothing more."""
    order = _document_order(method)
    addressed = {
        str(o.get("place")) for o in ops
        if o.get("op") == "step" or (o.get("op") == "keep" and not _keeps_dropped(method, str(o.get("place")), recipe))
    }  # fmt: skip
    required: set[str] = set()
    for span in techniques.affected_spans():
        required |= _must_rewrite({p for p in span_steps(span) if p in order})
    missing = sorted((p for p in required - addressed if p in order), key=order.__getitem__)
    return [
        f"Step {step} wasn't addressed: rewrite it whole with a step op, or keep it if it stays right for the change"
        for step in missing
    ]


def soft_findings(
    level: str,
    edited: Method,
    original: Method,
    labels: Labels,
    ops: Sequence[Mapping[str, Any]],
    original_lines: Mapping[str, Mapping[str, Any]],
    techniques: Techniques | None = None,
    as_text: AsText | None = None,
    recipe: RecipeRefs | None = None,
) -> Findings:
    """The new problems the turn's Step edits brought in, by check name (empty lists dropped).
    `edited` is the Level's whole Method after the turn, `original` the same Method before it
    (the Original's when the Level had no Step edits), so only the places this turn wrote are
    checked (in a Step a `step` op rewrote, against the whole Step before: `baselines`); `original_lines` the copy's lines by id before the turn, so a renamed line's old
    item is the name this turn replaced (a line added in the chat too). With `techniques`, the
    coverage check and the spans' stale tools too. `as_text`: numbers the number review judged
    words, by place, never found again. With `recipe` (the copy's References after the turn),
    the References a `step` op lost (`lost_refs_findings`)."""
    del level  # Every check here reads the same at each Level.
    whole = whole_steps(ops)
    after, before = _places(edited), baselines(edited, original, whole)
    found: Findings = {"stray_digits": [], "number_words": [], "placeholder_written_out": []}
    for where, text in after.items():
        was = before[where]
        if _unchanged(where, text, original, whole):
            continue
        words = (as_text or {}).get(where, ())
        still = "\n".join(t for w, t in after.items() if _step(w) == _step(where) and w != where) if _step(where) in whole else ""
        found["stray_digits"] += _new_digits(where, text, was, words)
        found["number_words"] += _new_number_words(where, text, was, words)
        found["placeholder_written_out"] += _written_out(where, text, was, labels, still)
    found["stale_words"] = _stale_words(edited, ops, original_lines)
    if techniques is not None:
        found["stale_words"] += _span_stale_words(edited, techniques)
        found["coverage"] = coverage_findings(edited, ops, techniques, recipe)
    if recipe is not None:
        found["lost_refs"] = lost_refs_findings(edited, original, ops, labels, recipe)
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
