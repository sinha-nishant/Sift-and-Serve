"""Recipe chat's number review, code's side (`chat_numbers`, spec-reader-chat §7.6): what it asks
about, and the fixes it makes from the judgements. The call itself is in test_chat_turn.py."""

from typing import Any

from recipes_api.chat_numbers import Flagged, apply_review, flagged, review_user, reusable


def step(place: str, text: str) -> dict[str, Any]:
    return {"op": "step_text", "place": place, "text": text}


EDITS = [
    {"op": "add_line", "line": "i53", "group": "g11", "item": "Butter", "prep_note": "", "measures": [], "liquid": False, "ref": "n1"},
    step("3.2", "Melt the {n1} in 20-30 second bursts at 50% power."),
    step("7", "Preheat the oven to 180°C."),
]
NUMBERS = [Flagged("step 3.2", "3.2", "20-30"), Flagged("step 3.2", "3.2", "50"), Flagged("step 7", "7", "180")]


def verdict(n: int, kind: str, low: float, high: float, unit: str, fixed: str, existing: str = "") -> dict[str, Any]:
    return {"n": n, "is_amount": True, "kind": kind, "min": low, "max": high, "unit": unit, "existing": existing, "fixed_text": fixed}


def test_only_places_with_a_number_finding_are_asked_about() -> None:
    findings = {"stray_digits": ["step 3.2: 20, 30, 50 written as digits; use a placeholder"]}
    assert flagged(EDITS, {"step 3.2": "Add {r9} of water."}, findings) == NUMBERS[:2]
    assert flagged(EDITS, {}, findings, {"step 3.2": ["50"]}) == NUMBERS[:1]


def test_amounts_become_new_placeholders_after_the_answers_own_and_words_stay() -> None:
    verdicts = [
        verdict(1, "duration", 20, 30, "sec", "Melt the {n1} in {new} bursts at 50% power."),
        {"n": 2, "is_amount": False, "kind": "duration", "min": 0, "max": 0, "unit": "", "existing": "", "fixed_text": ""},
        verdict(3, "temperature", 180, 180, "C", "Preheat the oven to {new}."),
    ]
    out = apply_review(EDITS, [], NUMBERS, verdicts, ["r19"])

    assert out.edits[1]["text"] == "Melt the {n1} in {n2} bursts at 50% power."
    assert out.edits[2]["text"] == "Preheat the oven to {n3}."
    assert out.new_refs == [
        {"id": "n2", "kind": "duration", "min": 20 / 60, "max": 0.5, "unit": "min"},
        {"id": "n3", "kind": "temperature", "min": 356, "max": 356, "unit": "F"},
    ]
    assert out.as_text == {"step 3.2": ["50"]} and out.kept == []
    assert EDITS[1]["text"] == "Melt the {n1} in 20-30 second bursts at 50% power."  # the answer's own, untouched


def test_an_existing_value_is_reused_and_what_cant_be_made_is_kept_as_written() -> None:
    verdicts = [
        verdict(3, "temperature", 375, 375, "F", "Preheat the oven to {new}.", existing="r19"),
        verdict(1, "duration", 20, 30, "fortnights", "Melt the {n1} in {new} bursts at 50% power."),
    ]
    out = apply_review(EDITS, [], NUMBERS, verdicts, ["r19"])

    assert out.edits[2]["text"] == "Preheat the oven to {r19}." and out.new_refs == []
    assert out.edits[1] == EDITS[1]
    assert out.kept == ["step 3.2: “20-30”: no value it can store", "step 3.2: “50”: not answered"]


def test_the_review_reads_the_steps_its_numbers_and_the_references_it_may_reuse() -> None:
    labels = {"r10": {"kind": "duration", "label": "1–2 minutes"}, "r7": {"kind": "ingredient", "label": "chocolate"}}
    existing = reusable(labels)
    assert existing == {"r10": "1–2 minutes (duration)"}
    text = review_user(EDITS, NUMBERS[:1], existing)
    assert text == (
        "Steps as written:\nstep 3.2: Melt the {n1} in 20-30 second bursts at 50% power.\n\n"
        "Numbers left plain (n. where: “words”):\n1. step 3.2: “20-30”\n\n"
        "References that may be reused:\n{r10} = 1–2 minutes (duration)"
    )
