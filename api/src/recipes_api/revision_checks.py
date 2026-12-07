"""The Revision checks (spec §4.4 Checks, Revisions), as pure functions: code, not AI.

A Revision is a Method, `[{text, substeps[]}]`, with `{rN}` placeholders. Against the Hobbyist
Method it was written from, it must have:

- exactly the same placeholder set as Hobbyist; Beginner may also use its own new duration and
  size References (`new_refs`, placeholder → kind), Expert none;
- no stray digits outside placeholders, and no numbers written as words next to a unit ("two
  minutes", "half an hour");
- no banned words (fridge, chill, freeze, wrist, lip, taste it), unless the Author's own
  Hobbyist text uses the word ("chill the dough" must survive);
- a microwave mention only inside a "Tip:" (or where the Author's text has one);
- sentences of 25 words or fewer (a placeholder counts as one word).

`check_revision` returns every check by name with what it found (empty lists pass), each item
"step 3.2: …" so the Author can find it.
"""

import re
from collections.abc import Iterator
from typing import Any

from recipes_api.parse_checks import DIGIT, PLACEHOLDER

Method = list[dict[str, Any]]

# A new Reference the model declared but the app hasn't numbered: "{n1}".
NEW_PLACEHOLDER = re.compile(r"\{(n\d+)\}")
ANY_PLACEHOLDER = re.compile(r"\{[rn]\d+\}")
NEW_REF_KINDS = ("duration", "size")
MAX_SENTENCE_WORDS = 25

_NUMBER = (
    r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty"
    r"|forty-five|sixty|a couple of|a dozen"
)
_UNIT = (
    r"seconds?|minutes?|mins?|hours?|hrs?|cups?|tablespoons?|teaspoons?|tbsp|tsp|inch(?:es)?"
    r"|grams?|ounces?|degrees?"
)
NUMBER_WORDS = re.compile(
    rf"\b(?:(?:{_NUMBER})\s+(?:more\s+|extra\s+)?(?:{_UNIT})|half\s+an?\s+(?:{_UNIT})"
    rf"|an\s+hour|(?:a\s+)?quarter\s+(?:of\s+)?an?\s+(?:{_UNIT}))\b",
    re.I,
)
BANNED = re.compile(
    r"\b(fridge|refrigerat\w*|freez\w*|chill(?!i)\w*|wrists?|lips?|taste\s+it|tongues?)\b", re.I
)
# Each banned word's root, so "lips" in a Revision matches "lip" in the Author's text.
_ROOTS = ("fridge", "refrigerat", "freez", "chill", "wrist", "lip", "taste", "tongue")
MICROWAVE = re.compile(r"\bmicrowav", re.I)
TIP = re.compile(r"\btip:", re.I)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def texts(method: Method) -> Iterator[tuple[str, str]]:
    """Each Step's and Sub-step's text, with where it is ("step 3", "step 3.2")."""
    for i, step in enumerate(method, 1):
        yield f"step {i}", step["text"]
        for j, sub in enumerate(step["substeps"], 1):
            yield f"step {i}.{j}", sub


def placeholders(method: Method) -> set[str]:
    return {f"r{n}" for _, text in texts(method) for n in PLACEHOLDER.findall(text)}


def sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(text.strip()) if s.strip()]


def word_count(sentence: str) -> int:
    return len(ANY_PLACEHOLDER.sub(" X ", sentence).split())


def _stem(word: str) -> str:
    word = word.lower()
    return next(root for root in _ROOTS if word.startswith(root))


def check_revision(
    level: str, method: Method, hobbyist: Method, new_refs: dict[str, str]
) -> dict[str, list[str]]:
    """Every Revision check, by name. `new_refs` are Beginner's own new References
    (placeholder id → kind); any other level's are ignored, so they count as invented."""
    allowed_new = (
        {ref for ref, kind in new_refs.items() if kind in NEW_REF_KINDS} if level == "beginner" else set()
    )
    want = placeholders(hobbyist)
    got = placeholders(method)
    original = " ".join(text for _, text in texts(hobbyist)).lower()
    original_stems = {_stem(m[0]) for m in BANNED.finditer(original)}
    author_microwave = bool(MICROWAVE.search(original))

    def key(ref: str) -> int:
        return int(ref[1:])

    undeclared, digits, number_words, banned, microwave, long_sentences, blank = (
        [] for _ in range(7)
    )
    for where, text in texts(method):
        if not text.strip():
            blank.append(where)
            continue
        undeclared += [f"{where}: {n}" for n in NEW_PLACEHOLDER.findall(text)]
        if DIGIT.search(ANY_PLACEHOLDER.sub("", text)):
            digits.append(f"{where}: {text}")
        number_words += [f"{where}: {m[0]}" for m in NUMBER_WORDS.finditer(text)]
        banned += [
            f"{where}: {' '.join(m[0].lower().split())}"
            for m in BANNED.finditer(text)
            if _stem(m[0]) not in original_stems
        ]
        if not author_microwave:
            for m in MICROWAVE.finditer(text):
                if not TIP.search(text, 0, m.start()):
                    microwave.append(f"{where}: {text}")
                    break
        long_sentences += [
            f"{where}: {s}" for s in sentences(text) if word_count(s) > MAX_SENTENCE_WORDS
        ]

    return {
        "empty_method": [] if method else ["the Revision has no steps"],
        "blank_text": blank,
        "missing_links": sorted(want - got, key=key),
        "invented_links": sorted(got - want - allowed_new, key=key),
        "undeclared_links": undeclared,
        "stray_digits": digits,
        "number_words": number_words,
        "banned_words": banned,
        "microwave_outside_tip": microwave,
        "long_sentences": long_sentences,
    }


def failures(checks: dict[str, list[str]]) -> dict[str, list[str]]:
    return {name: found for name, found in checks.items() if found}


def failure_count(checks: dict[str, list[str]]) -> int:
    return sum(len(found) for found in checks.values())
