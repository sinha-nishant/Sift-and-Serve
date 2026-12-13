"""Checks on Chat edits, on the brownie (spec-reader-chat §7, §14.1 Checks)."""

import re
from typing import Any

import pytest

from chat_brownie import LINE, SPANS, ready_copy, version_content
from recipes_api.chat_checks import (
    INGREDIENT_AMOUNTS,
    Checked,
    RecipeRefs,
    Techniques,
    better,
    coverage_findings,
    hard_findings,
    new_numbers,
    number_tokens,
    set_aside,
    soft_findings,
)
from recipes_api.chat_edits import Applied, Copy, Refused, apply_turn, original_method, parse_new_refs, parse_ops, place_text
from recipes_api.reader import labels_at
from recipes_api.scaling import scale_recipe

CONTENT = version_content()
HOBBYIST = original_method(CONTENT, "hobbyist")
ORIGINAL_LINES = {line["id"]: line for g in CONTENT["recipe"]["groups"] for line in g["lines"]}


def turn(ops: list[dict[str, Any]], new_refs: list[dict[str, Any]] | None = None) -> tuple[Copy, list[dict[str, Any]]]:
    """A Hobbyist turn applied to a fresh copy: the copy and the ops as dicts."""
    result = apply_turn(ready_copy(), CONTENT, parse_ops(ops), parse_new_refs(new_refs or []), "hobbyist", 1.0)
    assert isinstance(result, Applied), result
    return result.copy, [o.model_dump() for o in parse_ops(ops)]


def labels(chat_copy: Copy) -> dict[str, dict[str, Any]]:
    """What the page renders for each Reference, from the copy, at 1×."""
    recipe = {**CONTENT["recipe"], "groups": chat_copy["groups"], "equipment": chat_copy["equipment"], "refs": chat_copy["refs"]}
    return labels_at(recipe, scale_recipe(recipe, 1.0))


def soft(ops: list[dict[str, Any]]) -> dict[str, list[str]]:
    chat_copy, as_dicts = turn(ops)
    edited = chat_copy["methods"].get("hobbyist", HOBBYIST)
    return soft_findings("hobbyist", edited, HOBBYIST, labels(chat_copy), as_dicts, ORIGINAL_LINES)


def step(place: str, text: str) -> dict[str, Any]:
    return {"op": "step_text", "place": place, "text": text}


BUTTER = {
    "op": "change_line",
    "line": LINE["coconut_oil"],
    "item": "Butter",
    "prep_note": "",
    "measures": [{"kind": "weight", "min": 113, "max": 113, "unit": "g"}, {"kind": "volume", "min": 0.5, "max": 0.5, "unit": "cup"}],
    "liquid": False,
}
MIXTURE_FIXED = step("3.3", "Put the saucepan on the stove and heat the water. Set the bowl on top. Stir the {r7} and {r8}.")


# ---------- hard ----------


def test_blank_text_is_hard() -> None:
    chat_copy, _ = turn([step("7", "  ")])
    assert hard_findings("hobbyist", chat_copy["methods"]["hobbyist"], HOBBYIST) == {"blank_text": ["step 7"]}


def test_an_undeclared_placeholder_left_after_numbering_is_hard() -> None:
    chat_copy, _ = turn(
        [step("11", "Bake {n1}, then rest {n3}.")], new_refs=[{"id": "n1", "kind": "duration", "min": 30, "max": 34, "unit": "min"}]
    )
    edited = chat_copy["methods"]["hobbyist"]
    assert edited[10]["text"] == "Bake {r28}, then rest {n3}."
    assert hard_findings("hobbyist", edited, HOBBYIST) == {"undeclared_links": ["step 11: n3"]}


def test_the_appliers_refusals_are_hard() -> None:
    result = apply_turn(ready_copy(), CONTENT, parse_ops([{"op": "drop_line", "line": "i99"}]), [], "hobbyist", 1.0)
    assert isinstance(result, Refused)
    assert hard_findings("hobbyist", HOBBYIST, HOBBYIST, result.findings) == result.findings


def test_clean_step_edits_have_no_hard_findings() -> None:
    chat_copy, _ = turn([step("5.1", "Whisk the {r17} well so there are no clumps.")])
    assert hard_findings("hobbyist", chat_copy["methods"]["hobbyist"], HOBBYIST) == {}


# ---------- soft ----------


def test_a_time_written_as_digits_is_new() -> None:
    assert soft([step("11", "Bake 30–34 minutes, test for moist crumbs.")]) == {
        "stray_digits": ["step 11: 30, 34 written as digits; use a placeholder"]
    }
    assert soft([step("11", "Bake {r25}, then test for moist crumbs.")]) == {}


def test_digits_the_original_had_are_not_new() -> None:
    chat_copy, as_dicts = turn([step("12", "Cool on a {r26}. Slice into 16 squares.")])
    original = [dict(s) for s in HOBBYIST]
    original[11] = {"text": "Cool on a {r26}. Cut 16 squares.", "substeps": []}
    found = soft_findings("hobbyist", chat_copy["methods"]["hobbyist"], original, labels(chat_copy), as_dicts, ORIGINAL_LINES)
    assert found == {}


def test_a_number_word_is_new_only_if_the_original_lacked_it() -> None:
    assert soft([step("11", "Bake {r25}, then rest two minutes.")]) == {"number_words": ["step 11: two minutes"]}
    chat_copy, as_dicts = turn([step("12", "Cool on a {r26} for two minutes, then slice.")])
    original = [dict(s) for s in HOBBYIST]
    original[11] = {"text": "Let them sit two minutes on a {r26}.", "substeps": []}
    found = soft_findings("hobbyist", chat_copy["methods"]["hobbyist"], original, labels(chat_copy), as_dicts, ORIGINAL_LINES)
    assert found == {}


def test_a_placeholder_written_out_as_its_label() -> None:
    assert soft([BUTTER, MIXTURE_FIXED, step("3.1", "In a separate large heat-proof bowl, combine the {r7} and the butter.")]) == {
        "placeholder_written_out": ["step 3.1: {r8} written out as “butter”; keep the placeholder"]
    }
    assert soft([BUTTER, MIXTURE_FIXED, step("3.1", "In a large heat-proof bowl, combine the {r7} and {r8}.")]) == {}


def test_stale_words_after_a_change_line() -> None:
    assert soft([BUTTER]) == {"stale_words": ["step 3.3: still says “coconut oil”, which this turn changed"]}
    assert soft([BUTTER, MIXTURE_FIXED]) == {}


def test_stale_words_after_a_drop_line_but_not_after_a_new_amount() -> None:
    assert soft([{"op": "drop_line", "line": LINE["coconut_oil"]}, step("3.1", "Put the {r7} in a large heat-proof bowl.")]) == {
        "stale_words": ["step 3.3: still says “coconut oil”, which this turn changed"]
    }
    same_item = {**BUTTER, "item": "Cold-pressed coconut oil"}
    assert soft([same_item]) == {}


# ---------- Technique spans: coverage and their tools ----------


def same(*places: str) -> list[dict[str, Any]]:
    """Places written out word for word."""
    return [step(p, place_text(HOBBYIST, p)) for p in places]


WATER_BATH = ["t1"]
MICROWAVE = {
    "3.2": "Microwave the bowl in short bursts, stirring between each.",
    "3.3": "Stir the {r7} and {r8} until smooth.",
}


def with_techniques(
    ops: list[dict[str, Any]],
    affected: list[str],
    dropped: tuple[str, ...] = (),
    in_use: tuple[str, ...] = (),
    spans: list[dict[str, Any]] = SPANS,
    changed: tuple[str, ...] = (),
) -> dict[str, list[str]]:
    chat_copy, as_dicts = turn(ops)
    edited = chat_copy["methods"].get("hobbyist", HOBBYIST)
    techniques = Techniques(spans, affected, dropped, in_use, changed)
    return soft_findings("hobbyist", edited, HOBBYIST, labels(chat_copy), as_dicts, ORIGINAL_LINES, techniques)


def unwritten(*steps: str) -> list[str]:
    return [f"Step {s} wasn't addressed: rewrite it whole with a step op, or keep it if it stays right for the change" for s in steps]


def keep(*places: str) -> list[dict[str, Any]]:
    return [{"op": "keep", "place": p} for p in places]


def whole(n: str, text: str | None = None, substeps: list[str] | None = None) -> dict[str, Any]:
    """A `step` op on Step n: the Original's text and Sub-steps unless given."""
    was = HOBBYIST[int(n) - 1]
    return {"op": "step", "place": n, "text": was["text"] if text is None else text, "substeps": list(was["substeps"]) if substeps is None else substeps}


STEP3 = HOBBYIST[2]["substeps"]
# Step 3 rewritten for a microwave: 3.1 stays, 3.2 and 3.3 rewritten, 3.4 dropped, 3.5 stays.
MICROWAVED = whole("3", substeps=[STEP3[0], MICROWAVE["3.2"], MICROWAVE["3.3"], STEP3[4]])


def test_every_step_of_an_affected_span_must_be_rewritten_whole_or_kept() -> None:
    two = [{**SPANS[0], "places": ["3", "5"]}]
    assert with_techniques([MICROWAVED], WATER_BATH, spans=two)["coverage"] == unwritten("5")
    # A keep of the whole Step addresses it.
    assert "coverage" not in with_techniques([MICROWAVED, *keep("5")], WATER_BATH, spans=two)
    # So does a step op that writes it out as it was: the page shows no change there.
    assert "coverage" not in with_techniques([MICROWAVED, whole("5")], WATER_BATH, spans=two)
    # A step_text inside the Step does not (the applier refuses it in a chat with spans).
    assert with_techniques([step("3.2", MICROWAVE["3.2"])], WATER_BATH)["coverage"] == unwritten("3")


def test_spans_labelled_by_sub_step_are_read_by_their_steps() -> None:
    # SPANS[1] is stored as "5.1": its Step is 5.
    assert with_techniques(keep("3"), ["t2"])["coverage"] == unwritten("5")
    assert "coverage" not in with_techniques(keep("5"), ["t2"])


def test_an_edited_step_asks_nothing_of_steps_outside_the_affected_spans() -> None:
    # Without spans, or with none named, nothing is required.
    chat_copy, as_dicts = turn([MIXTURE_FIXED])
    assert coverage_findings(chat_copy["methods"]["hobbyist"], as_dicts, Techniques()) == []
    assert coverage_findings(HOBBYIST, [step("5", "Add the dry ingredients.")], Techniques()) == []
    assert "coverage" not in with_techniques([MIXTURE_FIXED], [])
    # A span named: only its Steps, not the rest of the Method.
    preheat = [{"id": "t3", "name": "preheat the oven", "how": "", "places": ["7"], "relies_on": [{"tool": "oven", "job": "heats"}]}]
    assert with_techniques([MICROWAVED], ["t3"], spans=preheat)["coverage"] == unwritten("7")
    assert "coverage" not in with_techniques([whole("7", "Preheat the oven to {r19}.")], ["t3"], spans=preheat)


def test_a_span_whose_step_the_turn_changes_is_affected_though_unnamed() -> None:
    # Fix H: Step 3 really changes, so the water bath is affected, as if it were named.
    assert Techniques(SPANS, [], changed=("3",)).affected_spans() == [SPANS[0]]
    assert Techniques(SPANS, [], changed=("3.2",)).affected_spans() == [SPANS[0]]
    assert Techniques(SPANS, ["t2"], changed=("7",)).affected_spans() == [SPANS[1]]
    sift = with_techniques([whole("5", substeps=["Whisk the {r17} in."])], [], changed=("5",), spans=[{**SPANS[1], "places": ["5", "6"]}])
    assert sift["coverage"] == unwritten("6")
    # A Step kept is no change: the span asks nothing.
    assert with_techniques(keep("3"), []) == {}


def test_a_span_nobody_named_adds_no_steps_and_unknown_ids_are_ignored() -> None:
    assert with_techniques([step("7", "Preheat the oven to {r19}.")], []) == {}
    assert with_techniques([step("7", "Preheat the oven to {r19}.")], ["t9"]) == {}


def test_tools_of_dropped_equipment_must_leave_every_text_of_the_spans_steps() -> None:
    # 3.2 and 3.3 rewritten for a microwave; 3.1 and the old 3.5 (now 3.4) stay: one still says "stove".
    found = with_techniques([MICROWAVED], WATER_BATH, dropped=("small saucepan", "stove"))
    assert found == {"stale_words": ["step 3.4: still says “stove”, which this change no longer uses"]}
    # Kept whole, the Step's every Sub-step is read.
    assert with_techniques(keep("3"), WATER_BATH, dropped=("saucepan",))["stale_words"] == [
        "step 3.2: still says “saucepan”, which this change no longer uses",
        "step 3.3: still says “saucepan”, which this change no longer uses",
    ]


def test_a_tool_is_gone_only_when_dropped_equipment_names_it_and_no_item_in_use_does() -> None:
    left = [whole("3", substeps=[*STEP3[:2], "Put the saucepan of water on the stove; set the bowl on top and stir.", *STEP3[3:]])]
    assert with_techniques(left, WATER_BATH, dropped=("saucepan",)) == {
        "stale_words": [
            "step 3.2: still says “saucepan”, which this change no longer uses",
            "step 3.3: still says “saucepan”, which this change no longer uses",
        ]
    }
    # Another saucepan is still in the copy: the word is right.
    assert with_techniques(left, WATER_BATH, dropped=("small saucepan",), in_use=("large saucepan",)) == {}
    # Nothing dropped: whatever the Reader said, no tool is gone (the one they name may be the
    # replacement, or one they found again).
    assert with_techniques(left, WATER_BATH) == {}


def test_tool_words_match_any_case_hyphen_and_plural_but_not_inside_other_words() -> None:
    ops = [whole("5", substeps=["Whisk the {r17} with a fork, then shake it through the Sieves."])]
    assert with_techniques(ops, ["t2"], dropped=("sieve",))["stale_words"] == [
        "step 5.1: still says “sieve”, which this change no longer uses"
    ]
    span = [{**SPANS[0], "relies_on": [{"tool": "pan", "job": "holds water"}]}]
    found = with_techniques([whole("3", substeps=[*STEP3[:2], "Put the saucepan on the stove.", *STEP3[3:]])], WATER_BATH, ("pan",), spans=span)
    assert found == {}


def test_a_tool_named_with_alternatives_is_each_alone() -> None:
    span = [{**SPANS[1], "relies_on": [{"tool": "sieve or sifter", "job": "sifts"}, {"tool": "fine-mesh strainer/sieve", "job": "x"}]}]
    ops = [whole("5", substeps=["Whisk the {r17}, then tap it through the sifter and the strainer."])]
    found = with_techniques(ops, ["t2"], ("sifter", "fine-mesh strainer"), spans=span)
    assert found["stale_words"] == ["step 5.1: still says “sifter”, which this change no longer uses"]


@pytest.mark.parametrize(
    "text",
    [
        "Whisk the {r17} without a sieve.",
        "If you don't have a sieve, whisk the {r17} well.",
        "Whisk the {r17}; no sieve needed.",
        "Whisk the {r17} with a fork instead of a sieve.",
        "Whisk the {r17}: the fork does the job a sifter would do.",
        "Whisk in the {r17} rather than sifting it.",
        "Use a fork in place of the sieve to loosen the {r17}.",
        "Whisk the {r17} well, just like sifting would.",
    ],
)
def test_a_tool_the_text_says_is_absent_or_replaced_is_not_stale(text: str) -> None:
    span = [{**SPANS[1], "relies_on": [{"tool": "sieve or sifter", "job": "sifts the flour"}, {"tool": "sifting", "job": "x"}]}]
    assert "stale_words" not in with_techniques([whole("5", substeps=[text])], ["t2"], ("sieve", "sifter", "sifting"), spans=span)


def test_a_tool_still_used_is_stale_though_another_mention_sets_it_aside() -> None:
    found = with_techniques([whole("5", substeps=["Sift the {r17} through the sieve."])], ["t2"], ("sieve",))
    assert found["stale_words"] == ["step 5.1: still says “sieve”, which this change no longer uses"]
    both = "Without a whisk, sift the {r17} through the sieve."
    assert "stale_words" in with_techniques([whole("5", substeps=[both])], ["t2"], ("sieve",))
    # A bare negation is still the old way's instruction.
    assert "stale_words" in with_techniques([whole("5", substeps=["Do not press the {r17} through the sieve."])], ["t2"], ("sieve",))


TOOLS = re.compile(r"sauce ?pan|\bpot\b|\bwater\b|sieve|sifter|\bsift|\bmixer|double boiler|thermometer", re.I)

USED = [
    "Let it melt without stirring over the saucepan of simmering water.",
    "Skip the stirring and leave the bowl over the saucepan.",
    "You don't need to grease the saucepan.",
    "Don't use high heat under the saucepan.",
    "Rather than stirring use the sieve to smooth it.",
    "Cook no longer than {r10} over the pot of water.",
    "Heat no more than {r10} in the saucepan, stirring.",
    "Make sure there are no lumps in the sieve.",
    "Simmer until it looks like syrup in the saucepan.",
    "Stir the batter, then the sieve would do the rest.",
    # A bare "than" or "like" compares nothing away; "and" chains no tools; a use put off is a use.
    "Use a heatproof bowl slightly wider than the saucepan so it sits on top.",
    "Add no more water than the pot can hold.",
    "Like the saucepan, the bowl must be dry.",
    "Pour off the water so there is no water and the saucepan is dry.",
    "You won't need the sieve until Step 5.",
    "Don't use the sieve yet.",
    "Don't use the sieve for the sugar.",
    # How or when to use it, after a negated use; an imperative "replace" puts a thing back.
    "Don't use the saucepan on high heat.",
    "You won't need the sieve before Step 4.",
    "Don't have the saucepan too hot when the eggs go in.",
    "Do not use the sieve on the wet batter until it is mixed.",
    "Replace the saucepan's lid and simmer 5 minutes.",
    "Replace the thermometer in the saucepan and keep heating.",
    "Don't forget the sieve.",
]
ASIDE = [
    "Whisk the {r17} without a sieve.",
    "If you don't have a sieve, whisk the {r17} well.",
    "Whisk the {r17}; no sieve needed.",
    "Whisk the {r17} with a fork instead of a sieve.",
    "This does the job a sifter would do.",
    "Whisk in the {r17} rather than sifting it.",
    "Use a fork in place of the sieve to loosen the {r17}.",
    "Whisk the {r17} well, just like sifting would.",
    "If you don't have a fine-mesh sieve, whisk the {r17} well.",
    "Whisk the {r17}, pressing out any clumps of flour and cocoa, rather than sifting.",
    "Whisk the {r17}: the sieve isn't needed.",
    "This breaks up clumps, so you don't need to sift.",
    "Place the bowl in the microwave. You don't need a pot or any water for this.",
    "You won't need a pot of water this way.",
    "Whisk until smooth, a few minutes longer than with a mixer.",
    "This takes longer than using a mixer.",
    "There's no need to sift.",
    "Microwave it instead of using a double boiler.",
    "Microwave it rather than using a water bath.",
    "Knead by hand instead of with the mixer.",
    "Knead by hand rather than in the stand mixer.",
    "Whisk, rather than pushing it through a sieve.",
    "Without your trusty fine-mesh sieve, whisk the flour.",
    "Whisk until smooth, the way a sieve would.",
    "The whisk is doing the sieve's job.",
    "Not having a thermometer, judge by eye.",
    "Whisk well, since you're not sifting.",
    "Whisk longer to make up for not sifting.",
    "This replaces the sieve.",
    "This stands in for the double boiler.",
    "Skip the saucepan and water bath. Microwave it instead.",
    "Microwave it instead of melting it over a pot of water.",
    "You don't need a sieve for this recipe.",
    "You won't need a pot of water for this method.",
    "You don't need to sift the flour.",
    "You don't need to sift the cocoa powder here.",
    "Unlike with a mixer, this takes a while.",
    "Forget the sieve; whisk it well.",
    "There's no call for a thermometer.",
    "This saves you from using a double boiler.",
    "Instead of reaching for the sieve, whisk the flour.",
    "Rather than dragging out the mixer, knead by hand.",
    "Microwave it instead of setting up a water bath.",
    "A thermometer is not essential.",
]


@pytest.mark.parametrize("text", USED)
def test_a_tool_the_text_still_uses_is_not_set_aside(text: str) -> None:
    # The marker binds to the tool's own phrase: other words between ("without stirring over
    # the saucepan"), a placeholder ("than {r10} over the pot") or the tool doing the work ("the
    # sieve would do the rest") leave it used.
    assert any(not set_aside(text, m.start(), m.end()) for m in TOOLS.finditer(text))


@pytest.mark.parametrize("text", ASIDE)
def test_a_tool_the_text_sets_aside_is_set_aside(text: str) -> None:
    assert all(set_aside(text, m.start(), m.end()) for m in TOOLS.finditer(text))


@pytest.mark.parametrize("text", USED)
def test_a_leftover_the_text_still_uses_is_stale(text: str) -> None:
    span = [{**SPANS[1], "relies_on": [{"tool": "saucepan", "job": "x"}, {"tool": "pot", "job": "x"}, {"tool": "sieve", "job": "x"}]}]
    found = with_techniques([whole("5", substeps=[text])], ["t2"], ("saucepan", "pot", "sieve"), spans=span)
    assert "stale_words" in found


def test_a_reordered_step_finds_no_new_numbers_in_its_moved_sub_steps() -> None:
    # 3.5 moved first: its text is the Step's before, so nothing in it is new.
    moved = whole("3", substeps=[STEP3[4], *STEP3[:4]])
    assert soft([moved]) == {}
    # A Sub-step dropped and the rest reordered: still nothing new.
    assert soft([whole("3", substeps=[STEP3[2], STEP3[0], STEP3[1]])]) == {}
    # A new number in a new Sub-step is.
    assert "stray_digits" in soft([whole("3", substeps=[*STEP3, "Stir for 2 minutes."])])


# ---------- which answer ----------

CLEAN = Checked()
ONE_SOFT = Checked(soft={"stray_digits": ["step 11: 30"]})
TWO_SOFT = Checked(soft={"stray_digits": ["step 11: 30"], "stale_words": ["step 3.3: coconut oil"]})
HARD = Checked(hard={"blank_text": ["step 7"]})


def test_both_pass_fewer_soft_findings_wins_and_the_first_on_a_tie() -> None:
    assert better(TWO_SOFT, ONE_SOFT) == "retry"
    assert better(ONE_SOFT, TWO_SOFT) == "first"
    assert better(ONE_SOFT, Checked(soft={"number_words": ["step 2: two minutes"]})) == "first"


def test_only_one_passes() -> None:
    assert better(HARD, TWO_SOFT) == "retry"
    assert better(TWO_SOFT, HARD) == "first"


def test_neither_passes() -> None:
    assert better(HARD, HARD) is None
    assert better(HARD, None) is None


def test_a_clean_first_answer_needs_no_retry() -> None:
    assert CLEAN.clean and not ONE_SOFT.clean
    assert better(CLEAN, None) == "first"


def test_findings_as_one_dict_by_check_name() -> None:
    checked = Checked(hard={"blank_text": ["step 7"], "undeclared_links": []}, soft=ONE_SOFT.soft)
    assert checked.as_dict() == {"blank_text": ["step 7"], "stray_digits": ["step 11: 30"]}


# ---------- numbers left plain and the number review (§7.6) ----------


def test_numbers_left_plain_never_cause_the_retry_but_other_findings_do() -> None:
    numbers = Checked(soft={"stray_digits": ["step 3.2: 20, 30 written as digits; use a placeholder"], "number_words": ["step 11: two minutes"]})
    assert numbers.numbers and not numbers.needs_retry and not numbers.clean
    both = Checked(soft={**numbers.soft, "coverage": ["3.1 wasn't addressed"]})
    assert both.needs_retry and both.for_retry() == {"coverage": ["3.1 wasn't addressed"]}
    assert HARD.needs_retry and not CLEAN.needs_retry


def test_an_ingredients_amount_the_review_found_causes_the_retry() -> None:
    # Fix B: the number review adds `ingredient_amounts`, which the retry is asked about.
    amounts = Checked(soft={"stray_digits": ["step 4: 2 written as digits; use a placeholder"], INGREDIENT_AMOUNTS: ["step 4: “2” is an ingredient's amount"]})
    assert amounts.needs_retry and amounts.for_retry() == {INGREDIENT_AMOUNTS: ["step 4: “2” is an ingredient's amount"]}


def test_a_number_judged_words_is_not_found_again_at_its_place() -> None:
    chat_copy, as_dicts = turn([step("3.2", "Microwave at 50% power in 3 batches, two minutes each.")])
    edited = chat_copy["methods"]["hobbyist"]

    def found(as_text: dict[str, list[str]]) -> dict[str, list[str]]:
        return soft_findings("hobbyist", edited, HOBBYIST, labels(chat_copy), as_dicts, ORIGINAL_LINES, as_text=as_text)

    assert found({}) == {
        "stray_digits": ["step 3.2: 50, 3 written as digits; use a placeholder"],
        "number_words": ["step 3.2: two minutes"],
    }
    assert found({"step 3.2": ["50", "3"]}) == {"number_words": ["step 3.2: two minutes"]}
    assert found({"step 3.1": ["50", "3"], "step 3.2": ["two minutes"]})["stray_digits"]


def test_new_numbers_are_the_new_ones_as_written_with_their_ranges_in_text_order() -> None:
    text = "Microwave in 20-30 second bursts at 50% power for {r10}, then rest two minutes and cut 16."
    assert new_numbers(text, "Cut 16 squares.") == ["20-30", "50", "two minutes"]
    assert new_numbers(text, "Cut 16 squares.", ["20", "30", "two minutes"]) == ["50"]
    # The same number written twice is asked about twice.
    assert new_numbers("Microwave for 30 seconds, stir, then 30 seconds more.", "") == ["30", "30"]
    assert number_tokens("20 to 30") == ["20", "30"] and number_tokens("Two  Minutes") == ["two minutes"]


# ---------- References a step op lost ----------


def with_lost(ops: list[dict[str, Any]]) -> dict[str, list[str]]:
    chat_copy, as_dicts = turn(ops)
    edited = chat_copy["methods"].get("hobbyist", HOBBYIST)
    return soft_findings(
        "hobbyist", edited, HOBBYIST, labels(chat_copy), as_dicts, ORIGINAL_LINES, recipe=RecipeRefs.of(chat_copy)
    )


def test_a_microwave_step_may_lose_what_only_the_water_bath_used() -> None:
    # The water's amount ({r9}) and the glass-bowl time ({r10}) go with the water bath.
    assert "lost_refs" not in with_lost([MICROWAVED])
    # So may every Sub-step at all, when nothing the Reader buys is lost.
    one_line = whole("3", "Make the {r6}: microwave the {r7} and {r8} in short bursts until smooth.", substeps=[])
    assert "lost_refs" not in with_lost([one_line])


def test_a_step_op_that_loses_an_ingredient_still_in_the_recipe_is_found() -> None:
    # The coconut oil ({r8}) is in no other Step; the chocolate ({r7}) is still in Step 4.
    one_line = whole("3", "Make the {r6} in the microwave.", substeps=[])
    assert with_lost([one_line])["lost_refs"] == ["Step 3 lost {r8} (cold-pressed coconut oil): keep it, or drop what it belongs to"]
    # Dropped in the same turn, it may go.
    assert "lost_refs" not in with_lost([{"op": "drop_line", "line": LINE["coconut_oil"]}, one_line])


def test_a_step_cut_down_losing_every_sub_steps_reference_is_found() -> None:
    # Step 5 without its Sub-step, the flour's line dropped: the sieve ({r16}) was all the
    # Sub-step held still in the recipe, and it is gone, though it is no ingredient.
    cut = [{"op": "drop_line", "line": LINE["flour"]}, whole("5", substeps=[])]
    assert with_lost(cut)["lost_refs"] == ["Step 5 lost {r16} (sieve): keep it, or drop what it belongs to"]
    # With the flour kept elsewhere (Step 10), the Sub-step's References aren't all lost.
    assert "lost_refs" not in with_lost([whole("5", substeps=[])])
    # Every one of Step 3's: the times and the thermometer are named with the ingredients.
    four = step("4", "While the {r6} is warm, add your {r13} and the {r14}. Mix to combine.")
    found = with_lost([whole("3", "Make the {r6} in the microwave.", substeps=[]), four])["lost_refs"]
    assert found == [
        "Step 3 lost {r7} (dark chocolate), {r8} (cold-pressed coconut oil), {r9} (1–2 cups), {r10} (1–2 minutes),"
        " {r12} (food thermometer), {r11} (95–115°F (35–46°C)): keep them, or drop what they belong to"
    ]
