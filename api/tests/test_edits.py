"""Review's edits as plain Python (`edits.apply_edit`) on the one recipe model: every operation,
every refusal with the message the Author sees, `linked_from` and Reference numbering. No
database: the Brownie fixture is normalized against a list like the seeded one."""

import copy
from typing import Any

import pytest
from fakes import parsed

from recipes_api.edits import ReviewError, apply_edit, linked_from
from recipes_api.recipe_model import Recipe, normalize
from recipes_api.revision_store import Revision

LISTS: dict[str, list[dict[str, Any]]] = {
    "categories": [{"id": 1, "name": "Brownies & Bars"}, {"id": 2, "name": "Breads"}],
    "equipment": [
        {"id": 1, "name": "square pan", "type": "shaped_pan", "sizes": ["8x8", "9x9"]},
        {"id": 2, "name": "round pan", "type": "shaped_pan", "sizes": ["8 inch", "9 inch"]},
        {"id": 3, "name": "parchment paper", "type": "other", "sizes": []},
        {"id": 4, "name": "food thermometer", "type": "other", "sizes": []},
        {"id": 5, "name": "sieve", "type": "other", "sizes": []},
        {"id": 6, "name": "cooling rack", "type": "other", "sizes": []},
        {"id": 7, "name": "stand mixer", "type": "other", "sizes": []},
        {"id": 8, "name": "rolling pin", "type": "other", "sizes": []},
        {"id": 9, "name": "pot", "type": "pot", "sizes": []},
    ],
}
NO_REVISIONS: dict[str, Revision] = {}


def brownie() -> Recipe:
    return normalize(parsed("brownie"), LISTS)


def edit(recipe: Recipe, body: dict[str, Any], revisions: dict[str, Revision] | None = None) -> Recipe:
    return apply_edit(recipe, revisions or NO_REVISIONS, body, LISTS)


def refused(recipe: Recipe, body: dict[str, Any], status: int = 422) -> str:
    with pytest.raises(ReviewError) as caught:
        edit(recipe, body)
    assert caught.value.status == status, caught.value.detail
    return caught.value.detail


def item(recipe: Recipe, name: str) -> Any:
    return next(e for e in recipe["equipment"] if e["name"] == name)


def line(recipe: Recipe, name: str) -> Any:
    return next(x for g in recipe["groups"] for x in g["lines"] if x["item"] == name)


def ref(recipe: Recipe, ref_id: str) -> Any:
    return next(r for r in recipe["refs"] if r["id"] == ref_id)


# ---------- the edit itself ----------


def test_an_edit_returns_a_new_recipe_and_leaves_its_input_alone() -> None:
    recipe = brownie()
    before = copy.deepcopy(recipe)
    after = edit(recipe, {"op": "basics", "title": "Fudgy Brownies"})
    assert after["title"] == "Fudgy Brownies"
    assert recipe == before


def test_an_unknown_or_badly_shaped_edit_is_refused() -> None:
    assert refused(brownie(), {"op": "nonsense"}) == "Unknown edit 'nonsense'."
    assert refused(brownie(), {"op": "basics", "yield": "lots"}) == "That edit isn't well formed."


# ---------- basics ----------


def test_the_basics_change_and_the_yield_follows_missing() -> None:
    recipe = brownie()
    assert recipe["missing"] == ["yield"]
    after = edit(
        recipe,
        {
            "op": "basics",
            "title": "  Fudgy Brownies ",
            "headnote": "My  favourite.",
            "yield": {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"},
        },
    )
    assert (after["title"], after["headnote"]) == ("Fudgy Brownies", "My  favourite.")
    assert after["yield"] == {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}
    assert after["missing"] == []
    cleared = edit(after, {"op": "basics", "yield": None})
    assert cleared["yield"]["quantity"] == 0 and cleared["missing"] == ["yield"]


def test_bad_basics_are_refused_with_their_messages() -> None:
    recipe = brownie()
    assert refused(recipe, {"op": "basics", "title": "  "}) == "The title can't be empty."
    zero = {"quantity": 0, "unit": "x", "kind": "pieces"}
    assert refused(recipe, {"op": "basics", "yield": zero}) == "The yield must be more than 0."
    lots = {"quantity": 2, "unit": "x", "kind": "lots"}
    assert refused(recipe, {"op": "basics", "yield": lots}).startswith("Pick what the yield counts")


def test_the_times_are_checked_against_each_other() -> None:
    recipe = edit(brownie(), {"op": "basics", "active_minutes": 20, "total_minutes": 60})
    assert (recipe["active_minutes"], recipe["total_minutes"]) == (20, 60)
    assert refused(recipe, {"op": "basics", "active_minutes": 90}) == (
        "The active time can't be longer than the total time."
    )
    assert refused(recipe, {"op": "basics", "total_minutes": 0}) == "The total time must be more than 0 minutes."
    assert edit(recipe, {"op": "basics", "total_minutes": None})["total_minutes"] is None


def test_a_category_is_picked_from_the_list_or_proposed() -> None:
    recipe = brownie()
    assert edit(recipe, {"op": "basics", "category": {"id": 2}})["category"] == {"name": "Breads", "is_new": False}
    assert edit(recipe, {"op": "basics", "category": {"new": "breads "}})["category"] == {
        "name": "Breads",
        "is_new": False,
    }
    assert edit(recipe, {"op": "basics", "category": {"new": "Pies"}})["category"] == {"name": "Pies", "is_new": True}
    assert edit(recipe, {"op": "basics", "category": None})["category"] == {"name": "", "is_new": False}
    assert refused(recipe, {"op": "basics", "category": {"id": 99}}) == "That Category isn't on the list."
    assert refused(recipe, {"op": "basics", "category": {"id": [1]}}) == "That Category isn't on the list."


# ---------- Equipment ----------


def test_pans_are_resized_from_their_standard_sizes() -> None:
    recipe = brownie()
    after = edit(recipe, {"op": "resize_equipment", "id": "e1", "size": "9x9"})
    assert item(after, "square pan")["size"] == "9x9"
    assert refused(recipe, {"op": "resize_equipment", "id": "e1", "size": "10x10"}) == "A square pan comes in 8x8, 9x9."
    assert refused(recipe, {"op": "resize_equipment", "id": "e99", "size": ""}) == "Unknown item 'e99'."


def test_equipment_is_added_from_the_list_or_proposed() -> None:
    recipe = brownie()
    added = edit(recipe, {"op": "add_equipment", "equipment_id": 7})
    assert item(added, "stand mixer") == {"id": "e6", "name": "stand mixer", "size": "", "type": "other", "new": False}
    assert refused(added, {"op": "add_equipment", "equipment_id": 7}, 409) == (
        "The stand mixer is already in this Recipe's Equipment."
    )
    assert refused(recipe, {"op": "add_equipment", "equipment_id": {}}) == "That item isn't on the Equipment list."

    tart = {"name": "Tart pan", "type": "shaped_pan"}
    assert refused(recipe, {"op": "add_equipment", "new": tart}) == "A new pan needs its size."
    proposed = edit(recipe, {"op": "add_equipment", "new": {**tart, "size": "10 inch"}})
    assert item(proposed, "Tart pan") == {"id": "e6", "name": "Tart pan", "size": "10 inch", "type": "shaped_pan", "new": True}
    # A "new" item that is on the list is that item, size checked.
    listed = edit(recipe, {"op": "add_equipment", "new": {"name": "Rolling Pin", "type": "other"}})
    assert item(listed, "rolling pin")["new"] is False
    round_pan = {"name": "Round pan", "type": "shaped_pan", "size": "7 inch"}
    assert refused(recipe, {"op": "add_equipment", "new": round_pan}) == "A round pan comes in 8 inch, 9 inch."


def test_adding_an_unlisted_tool_clears_its_note() -> None:
    raw = parsed("brownie")
    raw["missing"] = ["yield", "equipment not in list: Stand Mixer", "a note"]
    recipe = normalize(raw, LISTS)
    after = edit(recipe, {"op": "add_equipment", "equipment_id": 7})
    assert after["missing"] == ["yield", "a note"]


def test_linked_equipment_and_the_base_pan_stay() -> None:
    recipe = brownie()
    assert refused(recipe, {"op": "remove_equipment", "id": "e2"}, 409) == (
        "Linked from Hobbyist step 1. Edit those first."
    )
    assert refused(recipe, {"op": "remove_equipment", "id": "e1"}, 409) == (
        "The Base pan can't be removed. Resize it, or switch to No pan."
    )


def test_unlinked_equipment_goes_with_its_unused_references() -> None:
    recipe = edit(brownie(), {"op": "add_equipment", "equipment_id": 7})
    extra: Any = {**ref(recipe, "r26"), "id": "r27", "target": "e6"}
    recipe["refs"].append(extra)
    after = edit(recipe, {"op": "remove_equipment", "id": "e6"})
    assert "stand mixer" not in [e["name"] for e in after["equipment"]]
    assert "r27" not in [r["id"] for r in after["refs"]]


def test_a_fixed_amounts_words_can_be_edited_and_only_a_fixed_amounts() -> None:
    recipe = brownie()
    after = edit(recipe, {"op": "reference", "id": "r9", "min": 1, "max": 2, "unit": "  cups of  water "})
    assert ref(after, "r9")["unit"] == "cups of water"
    temperature = next(r["id"] for r in recipe["refs"] if r["kind"] == "temperature")
    kept = edit(recipe, {"op": "reference", "id": temperature, "min": 350, "max": None, "unit": "cups"})
    assert ref(kept, temperature)["unit"] == ref(recipe, temperature)["unit"]


def test_the_base_pan_switches_between_pans_and_no_pan() -> None:
    recipe = brownie()
    none = edit(recipe, {"op": "base_pan", "id": "none"})
    assert none["base_pan"] == {"equipment_id": "none", "added_words": ""}
    pot = edit(edit(recipe, {"op": "add_equipment", "equipment_id": 9}), {"op": "base_pan", "id": "e6"})
    assert pot["base_pan"]["equipment_id"] == "e6"
    assert refused(recipe, {"op": "base_pan", "id": "e4"}) == "Only a pan can be the Base pan."


def test_a_step_edit_drops_base_pan_words_no_step_has_any_more() -> None:
    recipe = brownie()
    recipe["base_pan"]["added_words"] = "lined"
    recipe["method"][0]["text"] = "Line the {r4} with {r5}, lined."
    kept = edit(recipe, {"op": "step", "number": 2, "text": "Heat the {r2}, add the {r3}.", "substeps": []})
    assert kept["base_pan"]["added_words"] == "lined"
    gone = edit(recipe, {"op": "step", "number": 1, "text": "Line the {r4} with {r5}.", "substeps": []})
    assert gone["base_pan"]["added_words"] == ""


# ---------- Ingredient lines ----------


def test_a_line_is_edited_and_a_looked_up_value_keeps_its_source_until_changed() -> None:
    recipe = brownie()
    water = line(recipe, "Water")
    water["measures"].append(
        {"kind": "weight", "min": 79, "max": 79, "unit": "g", "unit_plural": "g", "source": "USDA", "source_note": "n"}
    )
    measures = [{k: m[k] for k in ("kind", "min", "max", "unit", "unit_plural")} for m in water["measures"]]
    body = {"op": "line", "id": water["id"], "item": "Hot water", "measures": measures, "primary": "volume", "prep_note": " warm "}
    after = line(edit(recipe, body), "Hot water")
    assert after["prep_note"] == "warm" and after["item_plural"] == "Hot water"
    assert after["measures"][1]["source"] == "USDA"

    measures[1]["min"] = measures[1]["max"] = 80
    changed = line(edit(recipe, {**body, "measures": measures}), "Hot water")
    assert changed["measures"][1]["source"] is None and changed["measures"][1]["max"] == 80


def test_bad_amounts_are_refused() -> None:
    recipe = brownie()
    water = {"op": "line", "id": "i1", "item": "Water", "primary": "volume"}
    cup = {"kind": "volume", "min": 1, "unit": "cup"}
    assert refused(recipe, {**water, "measures": [cup, cup]}) == "An amount has at most one weight, one volume and one count."
    assert refused(recipe, {**water, "measures": [{**cup, "max": 0.5}]}) == (
        "An amount must be more than 0, and a range must go up."
    )
    assert refused(recipe, {**water, "measures": [{**cup, "unit": "pint"}]}) == "A volume is in tsp, tbsp or cup."
    assert refused(recipe, {**water, "measures": [{"kind": "count", "min": 1, "unit": ""}]}) == (
        "A count needs its unit (for example “large”)."
    )
    assert refused(recipe, {**water, "measures": [cup], "primary": "weight"}) == (
        "The main amount must be one of the line's measures."
    )
    grams = {**water, "primary": None, "measures": [{"kind": "weight", "min": 80, "unit": "oz"}]}
    weight = line(edit(recipe, grams), "Water")
    assert weight["measures"][0]["unit"] == "g" and weight["primary"] == "weight"
    assert refused(recipe, {**water, "measures": [cup], "prep_note": "{r999}"}).startswith("That would break the recipe")


def test_a_line_a_step_uses_stays_and_an_unused_one_goes_with_its_empty_group() -> None:
    recipe = brownie()
    assert refused(recipe, {"op": "remove_line", "id": "i1"}, 409) == "Water is used by Hobbyist step 2. Edit those steps first."
    assert refused(recipe, {"op": "remove_line", "id": "i0"}) == "Unknown item 'i0'."
    mint: Any = {**line(recipe, "Water"), "id": "i13", "item": "Mint"}
    recipe["groups"].append({"id": "g6", "name": "Garnish", "lines": [mint]})
    after = edit(recipe, {"op": "remove_line", "id": "i13"})
    assert "Garnish" not in [g["name"] for g in after["groups"]]


def test_accepting_a_suggestion_links_the_line_with_the_next_free_reference() -> None:
    recipe = brownie()
    walnut: Any = {**line(recipe, "Water"), "id": "i13", "item": "Walnut", "item_plural": "Walnuts"}
    recipe["groups"][4]["lines"].append(walnut)
    recipe["unused_lines"] = [
        {
            "line_id": "i13",
            "step_number": 6,
            "substep_number": 0,
            "suggestion": "Mix the add-ins and walnut to the dry ingredients.",
            "step_text": "Mix the {r18} and {new} to the {r15}.",
        }
    ]
    # Beginner's own References share the numbers: r27 is taken.
    beginner = Revision([], "", [{"id": "r27", "kind": "duration", "min": 1, "max": 1, "unit": "min"}])
    after = edit(recipe, {"op": "use_line", "id": "i13"}, {"beginner": beginner})
    assert after["method"][5]["text"] == "Mix the {r18} and {r28} to the {r15}."
    assert ref(after, "r28") == {
        "id": "r28", "kind": "ingredient", "target": "i13", "fraction": 1.0,
        "min": 0.0, "max": 0.0, "unit": "", "convection": 0.0,
    }  # fmt: skip
    assert after["unused_lines"] == []
    assert refused(after, {"op": "use_line", "id": "i13"}, 409) == (
        "There is no suggestion for that line any more. Edit the steps instead."
    )


def test_a_suggestion_goes_once_its_step_changes() -> None:
    recipe = brownie()
    recipe["unused_lines"] = [
        {"line_id": "i1", "step_number": 6, "substep_number": 0, "suggestion": "x", "step_text": "Mix {r18}, {new}, {r15}."}
    ]
    other = edit(recipe, {"op": "step", "number": 5, "text": "Mix the {r15}.", "substeps": ["Sift the {r17}."]})
    assert len(other["unused_lines"]) == 1
    changed = edit(recipe, {"op": "step", "number": 6, "text": "Stir the {r18} into the {r15}.", "substeps": []})
    assert changed["unused_lines"] == []


# ---------- Steps and References ----------


def test_a_step_is_edited_and_blank_or_missing_ones_are_refused() -> None:
    recipe = brownie()
    after = edit(recipe, {"op": "step", "number": 1, "text": " Line the {r4}. ", "substeps": ["Use {r5}."]})
    assert after["method"][0] == {"text": "Line the {r4}.", "substeps": ["Use {r5}."]}
    assert refused(recipe, {"op": "step", "number": 99, "text": "x"}) == "There is no step 99."
    assert refused(recipe, {"op": "step", "number": 1, "text": " "}) == "Step 1 can't be empty."
    assert refused(recipe, {"op": "step", "number": 1, "text": "x", "substeps": [""]}) == "A sub-step of step 1 can't be empty."
    assert "undefined placeholders" in refused(recipe, {"op": "step", "number": 1, "text": "Line the {r90}."})


def test_an_edit_is_refused_only_for_what_it_breaks() -> None:
    recipe = brownie()
    recipe["method"][0]["text"] = "Line the {r4} with {r5}, {r90}."
    assert edit(recipe, {"op": "basics", "title": "Still editable"})["title"] == "Still editable"


def test_a_references_target_and_fraction_change() -> None:
    recipe = brownie()
    after = edit(recipe, {"op": "reference", "id": "r2", "target": "i2", "fraction": 0.5})
    assert (ref(after, "r2")["target"], ref(after, "r2")["fraction"]) == ("i2", 0.5)
    assert ref(edit(recipe, {"op": "reference", "id": "r4", "target": "e2"}), "r4")["target"] == "e2"
    assert ref(edit(recipe, {"op": "reference", "id": "r6", "target": "g3"}), "r6")["target"] == "g3"
    assert refused(recipe, {"op": "reference", "id": "r2", "fraction": 1.5}) == (
        "The amount used is a fraction of the line, up to all of it."
    )
    assert refused(recipe, {"op": "reference", "id": "r2", "target": "i99"}) == "Unknown item 'i99'."
    assert refused(recipe, {"op": "reference", "id": "r99"}) == "Unknown link 'r99'."


def test_a_value_keeps_its_range_unless_told() -> None:
    recipe = brownie()
    ranged = edit(recipe, {"op": "reference", "id": "r25", "min": 25})
    assert (ref(ranged, "r25")["min"], ref(ranged, "r25")["max"]) == (25, 30)
    single = edit(recipe, {"op": "reference", "id": "r25", "min": 28, "max": None})
    assert (ref(single, "r25")["min"], ref(single, "r25")["max"]) == (28, 28)
    assert refused(recipe, {"op": "reference", "id": "r25", "min": 0}) == "A duration must be more than 0."
    assert refused(recipe, {"op": "reference", "id": "r25", "min": 40}) == (
        "A value can't be negative, and a range must go up."
    )
    oven = edit(recipe, {"op": "reference", "id": "r19", "min": 350, "convection": 0})
    assert ref(oven, "r19")["convection"] == 0


def test_conversions_are_accepted() -> None:
    assert edit(brownie(), {"op": "accept_conversions"})["conversions_reviewed"] is True


# ---------- where things are linked ----------


def test_linked_from_reads_every_level_and_the_notes() -> None:
    recipe = brownie()
    line(recipe, "Kosher salt")["no_measure_phrase"] = "enough to dust the {r16}"
    beginner = Revision([{"text": "Get out the {r26}.", "substeps": ["Cool on the {r26}."]}], "")
    linked = linked_from(recipe, {"beginner": beginner})
    assert linked["e2"] == ["Hobbyist step 1"]
    assert linked["e5"] == ["Hobbyist step 12", "Beginner step 1", "Beginner step 1.1"]
    assert linked["e4"] == ["Hobbyist step 5.1", "the note on Kosher salt"]
    assert linked_from(recipe, {}, "ingredient")["i1"] == ["Hobbyist step 2"]
