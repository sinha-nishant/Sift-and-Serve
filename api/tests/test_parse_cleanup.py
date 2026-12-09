"""Processing's answer cleaned by code before its checks (spec §4.1)."""

from typing import Any

import pytest
from fakes import parsed, source

from recipes_api.parse_checks import check_parse, lines_of
from recipes_api.parse_cleanup import canonical_pan, clean_parsed, match_pan, pan_size
from recipes_api.parse_prompt import SYSTEM_PROMPT


def by_item(recipe: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {line["item"]: line for line in lines_of(recipe)}


def weight(grams: float) -> dict[str, Any]:
    return {"kind": "weight", "min": grams, "max": grams, "unit": "g", "unit_plural": "g"}


def spoon(amount: float, unit: str) -> dict[str, Any]:
    return {"kind": "volume", "min": amount, "max": amount, "unit": unit, "unit_plural": unit}


PINCH = {"kind": "count", "min": 1, "max": 1, "unit": "pinch", "unit_plural": "pinches"}


# ---------- no grams under 1 tbsp ----------


def test_grams_are_dropped_from_an_amount_under_a_tablespoon() -> None:
    recipe = parsed("nankhatai")
    cleaned = by_item(clean_parsed(recipe))
    assert cleaned["Baking powder"]["measures"] == [spoon(0.5, "tsp")]
    # The answer itself is left as it was.
    assert len(by_item(recipe)["Baking powder"]["measures"]) == 2
    # Cup amounts keep their grams.
    assert cleaned["Ghee"]["measures"] == by_item(recipe)["Ghee"]["measures"]


def test_a_weighed_line_under_a_tablespoon_moves_its_primary_to_what_is_left() -> None:
    recipe = parsed("nankhatai")
    lines = by_item(recipe)
    lines["Salt"].update(primary="weight", measures=[weight(0.7), spoon(0.125, "tsp")])
    lines["Cardamom powder"].update(primary="weight", measures=[weight(1), PINCH])
    cleaned = by_item(clean_parsed(recipe))
    assert (cleaned["Salt"]["primary"], cleaned["Salt"]["measures"]) == ("volume", [spoon(0.125, "tsp")])
    assert (cleaned["Cardamom powder"]["primary"], cleaned["Cardamom powder"]["measures"]) == ("count", [PINCH])


def test_grams_stay_from_a_tablespoon_up_and_on_a_line_with_only_grams() -> None:
    recipe = parsed("nankhatai")
    lines = by_item(recipe)
    lines["Salt"].update(primary="weight", measures=[weight(12), spoon(1, "tbsp")])
    lines["Cardamom powder"].update(primary="weight", measures=[weight(2)])
    cleaned = by_item(clean_parsed(recipe))
    assert cleaned["Salt"]["measures"] == [weight(12), spoon(1, "tbsp")]
    assert cleaned["Cardamom powder"]["measures"] == [weight(2)]


def test_processing_keeps_every_weight_and_code_alone_drops_small_ones() -> None:
    assert "Keep every weight the Author gives" in SYSTEM_PROMPT
    assert "NO weight" not in SYSTEM_PROMPT


# ---------- a value Reference's max ----------


def test_a_value_reference_with_max_0_is_a_single_value() -> None:
    recipe = parsed("brownie")
    refs = {ref["id"]: ref for ref in recipe["refs"]}
    refs["r1"]["max"] = 0  # the scaled 2 tbsp in the Espresso powder note
    assert check_parse(recipe, source("brownie"))["bad_ref_values"] == ["r1 scaled_amount 2–0"]
    cleaned = clean_parsed(recipe)
    r1 = next(ref for ref in cleaned["refs"] if ref["id"] == "r1")
    assert (r1["min"], r1["max"]) == (2, 2)
    assert check_parse(cleaned, source("brownie"))["bad_ref_values"] == []


# ---------- pans by shape and size, never material ----------


@pytest.mark.parametrize(
    ("name", "size"),
    [
        ("glass pan", "9 by 7"),
        ("9 by 7 glass pan", ""),
        ("9x7 glass baking dish", ""),
        ("pan", "9 x 7 inch"),
        ("rectangular pan", "9 x 7 inch"),
        ("rectangle pan", "9x7"),
        ("ceramic baking dish", '7" x 9"'),
        ("square pan", "9x7"),
        ("Pyrex dish", "9-inch by 7-inch"),
    ],
)
def test_a_9_by_7_pan_of_any_material_is_the_rectangular_pan_9x7(name: str, size: str) -> None:
    item = {"id": "e1", "name": name, "size": size}
    match_pan(item)
    assert item == {"id": "e1", "name": "rectangular pan", "size": "9x7"}


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ("9x7", "9x7"),
        ("7x9", "9x7"),
        ("9 X 13 inches", "9x13"),
        ("18 x 13", "13x18"),
        ("5 by 9", "9x5"),
        ("8×8", "8x8"),
        ("11 x 7", "11x7"),
        ("9-inch", "9 inch"),
        ('8"', "8 inch"),
        ("12 cups", "12 cups"),
        ("", ""),
    ],
)
def test_pan_sizes_are_written_like_the_standard_sizes(size: str, expected: str) -> None:
    assert pan_size(size) == expected


@pytest.mark.parametrize(
    ("name", "size", "expected"),
    [
        ("glass baking dish", "8x8", "square pan"),
        ("Pyrex casserole dish", "9x13", "rectangular pan"),
        ("dark metal loaf pan", "", "loaf pan"),
        ("bread pan", "9x5", "loaf pan"),
        ("baking tray", "", "half sheet pan"),
        ("nonstick round cake pan", "9 inch", "round pan"),
        # A single size doesn't tell a round pan from a pie dish: left for the checks.
        ("pie dish", "9 inch", "pie dish"),
        # Not pans, or pans that can't be told: left as they are.
        ("frying pan", "", "frying pan"),
        ("piping bag", "", "piping bag"),
        ("muffin tin", "12 cups", "muffin tin"),
        ("saucepan", "", "saucepan"),
    ],
)
def test_other_pans_are_matched_by_shape_and_size(name: str, size: str, expected: str) -> None:
    assert canonical_pan(name, size) == expected


def test_a_baking_tray_is_the_half_sheet_with_its_size() -> None:
    item = {"id": "e1", "name": "baking tray", "size": ""}
    match_pan(item)
    assert item == {"id": "e1", "name": "half sheet pan", "size": "13x18"}


def test_a_matched_pan_passes_the_equipment_checks() -> None:
    recipe = parsed("brownie")
    recipe["equipment"][0].update(name="9 by 7 glass pan", size="")
    raw = check_parse(recipe, source("brownie"))
    assert raw["equipment_name_not_in_list"] == ["9 by 7 glass pan"]
    checks = check_parse(clean_parsed(recipe), source("brownie"))
    assert checks["equipment_name_not_in_list"] == []
    assert checks["pan_size_not_standard"] == []
    assert checks["bad_base_pan"] == []


def test_processing_is_told_to_match_pans_by_shape_and_size_not_material() -> None:
    assert '"rectangular pan" (size "9x7" or "9x13")' in SYSTEM_PROMPT
    assert '"9 by 7 glass pan", "9x7 glass baking dish", "9 x 7 inch pan" → "rectangular pan" size "9x7"' in SYSTEM_PROMPT
