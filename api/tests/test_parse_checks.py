"""The parse checks (spec §4.4) and Review issues (spec §6), on the four sample recipes."""

import copy
import json
from typing import Any

import pytest
from fakes import SOURCES, parsed, source

from recipes_api.parse_checks import (
    CHECK_TIERS,
    STRUCTURAL,
    check_parse,
    clean_pasted_text,
    failures,
    is_storable,
    Issue,
    review_issues,
    shape_errors,
    unreferenced_names,
    use_suggestions,
)
from recipes_api.parse_prompt import RECIPE_SCHEMA, SYSTEM_PROMPT


def found(recipe: dict[str, Any], name: str = "brownie") -> dict[str, list[str]]:
    return failures(check_parse(recipe, clean_pasted_text(source(name))))


def brownie() -> dict[str, Any]:
    return copy.deepcopy(parsed("brownie"))


@pytest.mark.parametrize("name", list(SOURCES))
def test_the_sample_recipes_pass_every_check(name: str) -> None:
    recipe = parsed(name)
    assert shape_errors(recipe, RECIPE_SCHEMA) == []
    assert found(recipe, name) == {}


def test_placeholders_must_all_be_defined_and_used() -> None:
    recipe = brownie()
    recipe["method"][0]["text"] = "Line the {r4} with {r99}."  # was "… with {r5}."
    assert found(recipe) == {"undefined_placeholders": ["r99"], "unused_references": ["r5"]}


def test_targets_must_be_valid() -> None:
    recipe = brownie()
    ingredient = next(r for r in recipe["refs"] if r["kind"] == "ingredient")
    ingredient["target"] = "e1"
    equipment = next(r for r in recipe["refs"] if r["kind"] == "equipment")
    equipment["target"] = "i1"
    result = found(recipe)
    assert len(result["bad_targets"]) == 2
    assert not is_storable(check_parse(recipe, source("brownie")))


def test_an_ingredient_fraction_is_more_than_0_and_at_most_1() -> None:
    recipe = brownie()
    next(r for r in recipe["refs"] if r["kind"] == "ingredient")["fraction"] = 1.5
    assert "bad_targets" in found(recipe)


def test_no_stray_digits_outside_placeholders_in_steps_and_notes() -> None:
    recipe = brownie()
    recipe["method"][2]["substeps"][0] += " Use ½ of it."
    recipe["groups"][0]["lines"][0]["prep_note"] = "about 80 ml"
    result = found(recipe)
    assert [s.split(":")[0] for s in result["stray_digits"]] == ["step 3.1", "Water prep note"]


def test_the_headnote_keeps_its_digits_and_must_be_the_authors_text() -> None:
    recipe = brownie()
    recipe["headnote"] = "Brownie Recipe To Share"  # the Author's words, digits allowed
    assert found(recipe) == {}
    recipe["headnote"] = "A brownie recipe for sharing, tuned over 12 batches."
    assert list(found(recipe)) == ["headnote_not_exact"]


def test_at_most_one_volume_measure() -> None:
    recipe = brownie()
    recipe["groups"][0]["lines"][0]["measures"].append(
        {"kind": "volume", "min": 5.5, "max": 5.5, "unit": "tbsp", "unit_plural": "tbsp"}
    )
    assert found(recipe) == {"repeated_measure_kinds": ["Water: volume"]}


def test_volumes_are_never_ml() -> None:
    recipe = brownie()
    recipe["groups"][0]["lines"][0]["measures"][0]["unit"] = "ml"
    assert "bad_measures" in found(recipe)


def test_a_duration_replaces_its_whole_phrase_article_included() -> None:
    recipe = brownie()
    recipe["method"][-2]["text"] = "Bake for a {r25}, test for moist crumbs."
    assert found(recipe) == {"article_before_duration": ["step 11: “a {r25}”"]}


def test_the_equipment_comes_from_the_list() -> None:
    recipe = brownie()
    recipe["equipment"][0]["name"] = "baking dish"
    result = found(recipe)
    assert result["equipment_name_not_in_list"] == ["baking dish"]
    assert "bad_base_pan" in result


def test_added_words_for_a_proposed_base_pan_must_be_in_a_step() -> None:
    recipe = copy.deepcopy(parsed("nankhatai"))
    recipe["base_pan"]["added_words"] = "onto the {r17}"
    assert list(found(recipe, "nankhatai")) == ["bad_base_pan"]


def test_structural_failures_are_the_ones_the_tables_cant_store() -> None:
    assert {"bad_targets", "repeated_measure_kinds", "bad_ids"} <= STRUCTURAL
    assert "stray_digits" not in STRUCTURAL
    assert "headnote_not_exact" not in STRUCTURAL


def test_an_ingredient_named_without_a_reference_is_found() -> None:
    assert unreferenced_names(parsed("brownie")) == [
        "step 3.3: “oil”",
        "step 3.5: “oil”",
    ]
    # The double boiler's "{r9} of water" names that fixed amount, not the Water line, and so
    # does a later "the water" in the same Step.
    recipe = brownie()
    assert not any("water" in x for x in unreferenced_names(recipe))


def test_a_fixed_amounts_word_is_skipped_only_after_it_in_its_own_step() -> None:
    recipe = brownie()
    step3 = recipe["method"][2]
    step3["substeps"][0] += " Keep the water handy."
    recipe["method"][11]["text"] += " Rinse the bowl with water."
    assert [x for x in unreferenced_names(recipe) if "water" in x] == [
        "step 12: “water”",
        "step 3.1: “water”",
    ]


def test_a_fixed_amount_holding_its_own_words_names_what_it_measures() -> None:
    # "1-2 cups of water" as one Reference, unit "cups of water": the whole phrase is the link,
    # and a later "the water" in the same Step is that water too.
    recipe = brownie()
    step3 = recipe["method"][2]
    step3["substeps"][1] = step3["substeps"][1].replace("{r9} of water", "{r9}")
    next(r for r in recipe["refs"] if r["id"] == "r9")["unit"] = "cups of water"
    step3["substeps"][2] += " Bring the water to a simmer."
    assert not any("water" in x for x in unreferenced_names(recipe))


def texts(issues: list[Issue], tier: str) -> list[str]:
    return [x.text for x in issues if x.tier == tier]


def test_review_issues_for_the_samples() -> None:
    issues = review_issues(parsed("brownie"))
    assert texts(issues, "must_fix") == [
        "Missing yield",
        "Missing total time",
        "Missing active time",
        "The Base pan (square pan) has no size",
    ]
    assert "Ingredient named without a reference: step 3.3: “oil”" in texts(issues, "check")

    issues = review_issues(parsed("pecan-sticky-buns"))
    assert "Peaches (Glaze) are listed but no step uses them" in texts(issues, "must_fix")
    assert texts(issues, "check")[0].startswith("Moved from the ingredient list to step 1: ")
    assert texts(issues, "fyi") == []


def test_each_issue_links_to_where_it_is_fixed() -> None:
    recipe = brownie()
    by_text = {x.text: x for x in review_issues(recipe)}
    pan = next(e for e in recipe["equipment"] if e["id"] == recipe["base_pan"]["equipment_id"])
    assert by_text["Missing yield"].target == {"field": "yield"}
    assert by_text["Missing total time"].target == {"field": "total_time"}
    assert by_text["Missing active time"].target == {"field": "active_time"}
    assert by_text["The Base pan (square pan) has no size"].target == {"field": "equipment", "id": pan["id"]}
    assert by_text["Ingredient named without a reference: step 3.3: “oil”"].target == {"field": "step", "number": 3}

    buns = parsed("pecan-sticky-buns")
    by_text = {x.text: x for x in review_issues(buns)}
    peaches = by_text["Peaches (Glaze) are listed but no step uses them"]
    line = next(line for g in buns["groups"] for line in g["lines"] if line["item"] == "Peach")
    assert peaches.target == {"field": "line", "id": line["id"]}
    assert peaches.actions == ("remove_line", "edit_steps")
    moved = next(x for x in by_text.values() if x.text.startswith("Moved from the ingredient list"))
    assert moved.target == {"field": "step", "number": 1}


def test_the_times_are_a_must_fix_until_the_author_fills_them_in() -> None:
    recipe = brownie()
    recipe["total_minutes"] = 65
    must = texts(review_issues(recipe), "must_fix")
    assert "Missing total time" not in must and "Missing active time" in must
    recipe["active_minutes"] = 35
    assert not any("time" in x for x in texts(review_issues(recipe), "must_fix"))


def test_processing_records_no_recipe_level_times() -> None:
    # Bake and cook times and temperatures live only in the Steps; the two times are the Author's.
    assert "times" not in RECIPE_SCHEMA["properties"]
    assert "bake_time" not in json.dumps(RECIPE_SCHEMA)
    assert "TIMES\n- Bake and cook times and oven temperatures belong only in the Steps" in SYSTEM_PROMPT


GLAZE = "In a small pot, combine {r24}, {r25}, and {r26}. Place on stove over medium heat, and stir until thoroughly combined."


def peach_suggestion(**fields: Any) -> dict[str, Any]:
    return {
        "line_id": "i19",
        "where": "5.1",
        "step_text": GLAZE.replace("and {r26}", "{r26} and {new}"),
        **fields,
    }


def test_an_unused_line_with_a_suggestion_offers_accept() -> None:
    buns = copy.deepcopy(parsed("pecan-sticky-buns"))
    assert buns["method"][4]["substeps"][0] == GLAZE
    buns["unused_lines"] = [peach_suggestion()]
    [peaches] = [x for x in review_issues(buns) if x.text.startswith("Peaches")]
    assert peaches.text == (
        "Peaches (Glaze) are listed but no step uses them."
        " Suggestion for step 5.1: In a small pot, combine {r24}, {r25}, {r26} and peaches."
        " Place on stove over medium heat, and stir until thoroughly combined."
    )
    assert use_suggestions(buns)["i19"] == {
        "line_id": "i19",
        "step_number": 5,
        "substep_number": 1,
        "suggestion": peaches.text.split("step 5.1: ")[1],
        "step_text": GLAZE.replace("and {r26}", "{r26} and {new}"),
    }
    assert peaches.tier == "must_fix"
    assert peaches.target == {"field": "line", "id": "i19"}
    assert peaches.actions == ("accept", "edit_steps", "remove_line")


def test_a_suggestion_for_a_step_itself() -> None:
    buns = copy.deepcopy(parsed("pecan-sticky-buns"))
    step = buns["method"][4]["text"]
    buns["unused_lines"] = [peach_suggestion(where=" 5 ", step_text=f"{step} Add the {{new}}.")]
    [suggestion] = use_suggestions(buns).values()
    assert (suggestion["step_number"], suggestion["substep_number"]) == (5, 0)


@pytest.mark.parametrize(
    "bad",
    [
        {"line_id": "i99"},
        {"where": "99"},
        {"where": "5.9"},
        {"where": "step 5"},
        {"where": ""},
        {"where": "5.1.2"},
        # The new Reference must go in once, and nothing else may change but words.
        {"step_text": GLAZE},
        {"step_text": GLAZE.replace("and {r26}", "{new} and {new}")},
        {"step_text": GLAZE.replace("and {r26}", "and {new}")},
        {"step_text": GLAZE.replace("and {r26}", "{r26} and {r99} {new}")},
        {"step_text": GLAZE.replace("and {r26}", "{r26} and 2 {new}")},
    ],
)
def test_a_suggestion_that_cant_be_applied_as_it_is_is_dropped(bad: dict[str, Any]) -> None:
    buns = copy.deepcopy(parsed("pecan-sticky-buns"))
    buns["unused_lines"] = [peach_suggestion(**bad)]
    assert use_suggestions(buns) == {}
    [peaches] = [x for x in review_issues(buns) if x.text.startswith("Peaches")]
    assert peaches.text == "Peaches (Glaze) are listed but no step uses them"
    assert peaches.actions == ("remove_line", "edit_steps")


def test_processing_suggests_where_an_unused_line_goes() -> None:
    assert "unused_lines" in RECIPE_SCHEMA["required"]
    # A fourth field made OpenRouter refuse the schema (its grammar too large).
    assert RECIPE_SCHEMA["properties"]["unused_lines"]["items"]["required"] == ["line_id", "where", "step_text"]
    assert "INGREDIENTS NO STEP USES" in SYSTEM_PROMPT
    assert "{new}" in SYSTEM_PROMPT


def test_a_partly_used_line_is_not_flagged() -> None:
    recipe = brownie()
    for ref in recipe["refs"]:
        if ref["kind"] == "ingredient" and ref["fraction"] == 1:
            ref["fraction"] = 0.5
    assert not any("no step uses" in x.text for x in review_issues(recipe))


def test_equipment_not_on_the_list_offers_add_to_list() -> None:
    recipe = brownie()
    recipe["missing"] = ["equipment not in list: stand mixer"]
    [item] = [x for x in review_issues(recipe) if x.text.startswith("Equipment not on the list")]
    assert item.tier == "check"
    assert item.text == "Equipment not on the list: stand mixer"
    assert item.actions == ("add_to_list",)
    assert item.name == "stand mixer"
    assert item.target == {"field": "equipment"}


def test_an_oven_step_with_no_base_pan_must_be_fixed() -> None:
    recipe = brownie()
    recipe["base_pan"]["equipment_id"] = "none"
    [oven] = [x for x in review_issues(recipe) if "oven" in x.text]
    assert (oven.tier, oven.text) == ("must_fix", "Step 7 uses the oven, but no Base pan is named")
    assert oven.target == {"field": "base_pan"}


def halwa_in_a_pot(name: str = "pot") -> dict[str, Any]:
    recipe = copy.deepcopy(parsed("gajar-ka-halwa"))
    recipe["equipment"] = [{"id": "e1", "name": name, "size": ""}]
    recipe["base_pan"] = {"equipment_id": "e1", "added_words": ""}
    return recipe


@pytest.mark.parametrize("name", ["pot", "saucepan"])
def test_a_saucepan_or_pot_can_be_the_base_pan_and_needs_no_size(name: str) -> None:
    recipe = halwa_in_a_pot(name)
    assert check_parse(recipe, "")["bad_base_pan"] == []
    assert not [x for x in review_issues(recipe) if "has no size" in x.text]


def test_processing_is_told_a_stovetop_recipe_cooks_in_a_saucepan_or_pot() -> None:
    assert '"saucepan"' in SYSTEM_PROMPT and '"pot"' in SYSTEM_PROMPT
    assert "pots, saucepans" not in SYSTEM_PROMPT


# ---------- every parse check reaches the Issues panel (#75) ----------


def test_every_parse_check_has_an_issues_panel_tier() -> None:
    # No check is hidden: a new one must say which tier it shows in.
    assert set(CHECK_TIERS) == set(check_parse(parsed("brownie"), ""))
    assert CHECK_TIERS["headnote_not_exact"] == "fyi"
    assert CHECK_TIERS["equipment_name_not_in_list"] == "check"
    assert CHECK_TIERS["bad_base_pan"] == "must_fix"
    assert CHECK_TIERS["stray_digits"] == "check"


def working_copy() -> dict[str, Any]:
    """The Brownie as Review reads it back: Equipment carries its type and whether it is new."""
    recipe = brownie()
    recipe["pasted_text"] = clean_pasted_text(source("brownie"))
    types = {"square pan": "shaped_pan", "parchment paper": "other"}
    for item in recipe["equipment"]:
        item.update(type=types.get(item["name"], "other"), new=False)
    return recipe


def test_a_working_copy_checks_equipment_against_the_list_it_was_read_from() -> None:
    recipe = working_copy()
    # A pan the Author added to the list at an earlier Publish is listed, and is a pan.
    recipe["equipment"][0]["name"] = "tart pan"
    recipe["equipment"][0]["size"] = "10 inch"
    assert found(recipe) == {}
    # One proposed in Review joins the list only at Publish.
    recipe["equipment"][1].update(name="bench scraper", new=True)
    assert found(recipe) == {"equipment_name_not_in_list": ["bench scraper"]}


def test_the_hidden_checks_show_in_their_tiers() -> None:
    recipe = working_copy()
    recipe["headnote"] = "Fudgy, and better the next day."
    recipe["equipment"][1].update(name="bench scraper", new=True)
    pan = recipe["equipment"][0]
    pan["type"] = "other"  # the Base pan is no longer a pan
    by_text = {x.text: x for x in review_issues(recipe)}

    headnote = by_text["The headnote isn't word for word from the pasted recipe"]
    assert (headnote.tier, headnote.target) == ("fyi", {"field": "basics"})
    scraper = by_text["New item for the Equipment list: bench scraper (it joins the list at Publish)"]
    assert (scraper.tier, scraper.target) == ("check", {"field": "equipment", "id": recipe["equipment"][1]["id"]})
    base = by_text["Base pan: square pan isn't a pan"]
    assert (base.tier, base.target) == ("must_fix", {"field": "base_pan"})


def test_added_words_missing_from_the_steps_are_only_a_check() -> None:
    recipe = copy.deepcopy(parsed("nankhatai"))
    recipe["base_pan"]["added_words"] = "onto the {r17}"
    issues = review_issues(recipe, found(recipe, "nankhatai"))
    [words] = [x for x in issues if x.text.startswith("Base pan: the added words")]
    assert (words.tier, words.target) == ("check", {"field": "base_pan"})
    # Not also "… added “onto the {r17}” to a Step", which is no longer so.
    assert not any(x.text.startswith("No pan was named") for x in issues)
    assert not any(x.text.startswith("Base pan") for x in issues if x.tier == "must_fix")


def test_a_failing_structural_check_blocks_publish() -> None:
    recipe = working_copy()
    recipe["method"][0]["text"] += " Then {r99}."
    [undefined] = [x for x in review_issues(recipe) if x.text == "Undefined placeholders: r99"]
    assert (undefined.tier, undefined.target) == ("must_fix", {"field": "step", "number": 1})


def test_apple_data_detector_links_are_unwrapped() -> None:
    text = "Preheat the oven to [375F](x-apple-data-detectors://embedded-result/2377).\r\n"
    assert clean_pasted_text(text) == "Preheat the oven to 375F."


def test_the_prompt_asks_for_the_decided_rules() -> None:
    assert "scaled_amount" in SYSTEM_PROMPT and "9 equal-sized buns" in SYSTEM_PROMPT
    assert "added_words = exactly the words you added" in SYSTEM_PROMPT
    assert "{r5} earlier" in SYSTEM_PROMPT  # the whole duration phrase, article included
    assert "{{" not in SYSTEM_PROMPT
    # A prep word is dropped only when a Step always performs the action (spec §4).
    assert "a Step always performs" in SYSTEM_PROMPT
    assert "when the Step does it only sometimes" in SYSTEM_PROMPT
    assert "If using fresh cheeses, grate the cheeses" in SYSTEM_PROMPT
    assert "a Step that grates the cheeses" not in SYSTEM_PROMPT  # the old drop example
    assert "Never drop Author text." not in SYSTEM_PROMPT  # it now has that one exception


def test_the_sample_parse_keeps_a_prep_word_a_conditional_step_performs() -> None:
    # Pão de Queijo's Step 2 grates the cheeses only "If using fresh cheeses"; no Step minces the garlic.
    lines = {line["item"]: line for g in parsed("pao-de-queijo")["groups"] for line in g["lines"]}
    assert lines["Parmesan cheese"]["prep_note"] == "grated"
    assert lines["Low-moisture mozzarella cheese"]["prep_note"] == "grated"
    assert lines["Garlic"]["prep_note"].startswith("minced")
