"""Recipe chat's number review, code's side (`chat_numbers`, spec-reader-chat §7.6): what it asks
about, and the fixes it makes from the judgements. The call itself is in test_chat_turn.py."""

from typing import Any

from recipes_api.chat_numbers import REVIEW_SYSTEM, Flagged, apply_review, flagged, review_schema, review_user, reusable


def step(place: str, text: str) -> dict[str, Any]:
    return {"op": "step_text", "place": place, "text": text}


EDITS = [
    {"op": "add_line", "line": "i53", "group": "g11", "item": "Butter", "prep_note": "", "measures": [], "liquid": False, "ref": "n1"},
    step("3.2", "Melt the {n1} in 20-30 second bursts at 50% power."),
    step("7", "Preheat the oven to 180°C."),
]
NUMBERS = [Flagged("step 3.2", "3.2", "20-30"), Flagged("step 3.2", "3.2", "50"), Flagged("step 7", "7", "180")]
VALUES = {"r19": ("temperature", 375.0, 375.0)}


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
    out = apply_review(EDITS, [], NUMBERS, verdicts, VALUES)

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
    out = apply_review(EDITS, [], NUMBERS, verdicts, VALUES)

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


def test_several_numbers_in_one_step_are_each_matched_against_the_text_as_written() -> None:
    # Fix A: both slots hold, though the first fix changed the text the second was written for.
    edits = [step("7", "Bake at 180°C for 20 minutes.")]
    numbers = [Flagged("step 7", "7", "180"), Flagged("step 7", "7", "20")]
    verdicts = [
        verdict(1, "temperature", 180, 180, "C", "Bake at {new} for 20 minutes."),
        verdict(2, "duration", 20, 20, "min", "Bake at 180°C for {new}."),
    ]
    out = apply_review(edits, [], numbers, verdicts, {})
    assert out.edits[0]["text"] == "Bake at {n1} for {n2}."
    assert [r["id"] for r in out.new_refs] == ["n1", "n2"] and out.kept == []


def test_the_same_number_written_twice_is_asked_about_and_placed_each_time() -> None:
    edits = [step("3.2", "Microwave for 30 seconds, stir, then 30 seconds more.")]
    numbers = flagged(edits, {}, {"stray_digits": ["step 3.2: 30, 30 written as digits; use a placeholder"]})
    assert numbers == [Flagged("step 3.2", "3.2", "30"), Flagged("step 3.2", "3.2", "30", 2)]
    assert "2. step 3.2: “30” (the second)" in review_user(edits, numbers, {})
    verdicts = [
        verdict(1, "duration", 30, 30, "sec", "Microwave for {new}, stir, then 30 seconds more."),
        verdict(2, "duration", 30, 30, "sec", "Microwave for 30 seconds, stir, then {new} more."),
    ]
    out = apply_review(edits, [], numbers, verdicts, {})
    assert out.edits[0]["text"] == "Microwave for {n1}, stir, then {n2} more."
    # The same slot twice: the second isn't made.
    twice = apply_review(edits, [], numbers, [verdicts[0], {**verdicts[0], "n": 2}], {})
    assert twice.edits[0]["text"] == "Microwave for {n1}, stir, then 30 seconds more."
    assert twice.kept == ["step 3.2: “30” (the second): its slot overlaps another number's"]


def test_an_ingredients_amount_is_not_placed_and_stays_a_finding() -> None:
    # Fix B: "2 eggs" is not words; the review says it is an ingredient's amount, for the retry.
    edits = [step("4", "Beat in 2 eggs, then microwave at 50% power.")]
    numbers = [Flagged("step 4", "4", "2"), Flagged("step 4", "4", "50")]
    verdicts = [
        {**verdict(1, "ingredient_amount", 2, 2, "", ""), "fixed_text": ""},
        {"n": 2, "is_amount": False, "kind": "duration", "min": 0, "max": 0, "unit": "", "existing": "", "fixed_text": ""},
    ]
    out = apply_review(edits, [], numbers, verdicts, {})
    assert out.edits == edits and out.new_refs == []
    assert out.amounts == ["step 4: “2”"] and out.as_text == {"step 4": ["50"]}
    assert "ingredient_amount" in review_schema([])["properties"]["numbers"]["items"]["properties"]["kind"]["enum"]
    assert "2 eggs" in REVIEW_SYSTEM


def test_an_ingredients_amount_judged_not_an_amount_still_stays_a_finding() -> None:
    # "beat in 2 eggs" judged {is_amount: false, kind: ingredient_amount}: the kind wins, so
    # the number is not taken as words and the retry still sees it.
    edits = [step("4", "Beat in 2 eggs.")]
    numbers = [Flagged("step 4", "4", "2")]
    judged = {**verdict(1, "ingredient_amount", 0, 0, "", ""), "is_amount": False}
    out = apply_review(edits, [], numbers, [judged], {})
    assert out.amounts == ["step 4: “2”"] and out.as_text == {} and out.words == []


def test_a_reused_reference_must_have_the_numbers_value() -> None:
    # Fix C: r19 is 375°F; a review naming it for 400°F gets a new {nN}. The °C the page writes
    # for it (190°C) is its value too.
    edits = [step("7", "Preheat the oven to 400°F.")]
    numbers = [Flagged("step 7", "7", "400")]
    out = apply_review(edits, [], numbers, [verdict(1, "temperature", 400, 400, "F", "Preheat the oven to {new}.", "r19")], VALUES)
    assert out.edits[0]["text"] == "Preheat the oven to {n1}." and out.new_refs[0]["min"] == 400
    wrong_kind = apply_review(edits, [], numbers, [verdict(1, "temperature", 375, 375, "F", "Preheat the oven to {new}.", "r10")], {"r10": ("duration", 375.0, 375.0)})
    assert wrong_kind.edits[0]["text"] == "Preheat the oven to {n1}."
    celsius = [step("7", "Preheat the oven to 190°C.")]
    out = apply_review(celsius, [], [Flagged("step 7", "7", "190")], [verdict(1, "temperature", 190, 190, "C", "Preheat the oven to {new}.", "r19")], VALUES)
    assert out.edits[0]["text"] == "Preheat the oven to {r19}." and out.new_refs == []


def test_a_slot_that_leaves_its_unit_out_is_not_made() -> None:
    # Fix D: the placeholder renders "30 seconds", so "{new} seconds" would say it twice.
    edits = [step("3.2", "Microwave for 30 seconds, then in 20-second bursts.")]
    numbers = [Flagged("step 3.2", "3.2", "30"), Flagged("step 3.2", "3.2", "20")]
    verdicts = [
        verdict(1, "duration", 30, 30, "sec", "Microwave for {new} seconds, then in 20-second bursts."),
        verdict(2, "duration", 20, 20, "sec", "Microwave for 30 seconds, then in {new}-second bursts."),
    ]
    out = apply_review(edits, [], numbers, verdicts, {})
    assert out.edits == edits and out.new_refs == []
    assert out.kept == [
        "step 3.2: “30”: its unit is outside the slot",
        "step 3.2: “20”: its unit is outside the slot",
    ]
    covered = [
        verdict(1, "duration", 30, 30, "sec", "Microwave for {new}, then in 20-second bursts."),
        verdict(2, "duration", 20, 20, "sec", "Microwave for 30 seconds, then in {new} bursts."),
    ]
    assert apply_review(edits, [], numbers, covered, {}).edits[0]["text"] == "Microwave for {n1}, then in {n2} bursts."
    assert "rephrase nothing" in REVIEW_SYSTEM


# ---------- a Step rewritten whole (§6.3 `step`) ----------

WHOLE = {
    "op": "step",
    "place": "3",
    "text": "Make the {r6} in the microwave.",
    "substeps": ["Combine the {r7} and {r8}.", "Microwave in 30 second bursts at 50% power.", "Stir until smooth."],
}
# The whole Step before, one text a line (`chat_checks.baselines`): 50% was there already.
BEFORE_3 = "Make the {r6}.\nCombine the {r7} and {r8} in a bowl at 50% power."


def test_a_whole_step_edit_asks_about_its_sub_steps_by_new_place_against_the_whole_step_before() -> None:
    findings = {"stray_digits": ["step 3.2: 30 written as digits; use a placeholder"]}
    before = {"step 3.2": BEFORE_3, "step 3": BEFORE_3}
    assert flagged([WHOLE], before, findings) == [Flagged("step 3.2", "3.2", "30")]
    assert review_user([WHOLE], [Flagged("step 3.2", "3.2", "30")], {}).startswith(
        "Steps as written:\nstep 3.2: Microwave in 30 second bursts at 50% power."
    )


def test_a_fix_in_a_whole_step_edit_lands_in_its_sub_step_with_a_new_placeholder() -> None:
    numbers = [Flagged("step 3.2", "3.2", "30")]
    out = apply_review([WHOLE], [], numbers, [verdict(1, "duration", 30, 30, "sec", "Microwave in {new} bursts at 50% power.")], {})

    assert out.edits[0]["substeps"] == ["Combine the {r7} and {r8}.", "Microwave in {n1} bursts at 50% power.", "Stir until smooth."]
    assert out.edits[0]["text"] == WHOLE["text"] and out.new_refs == [{"id": "n1", "kind": "duration", "min": 0.5, "max": 0.5, "unit": "min"}]
    assert WHOLE["substeps"][1] == "Microwave in 30 second bursts at 50% power."  # the answer's own, untouched
