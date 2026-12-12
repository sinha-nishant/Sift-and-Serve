"""Scaling (spec §5): pure arithmetic over a parsed Recipe, never AI."""

from dataclasses import replace
from typing import Any

import pytest
from fakes import SOURCES, parsed

from recipes_api.parse_checks import ParsedRecipe
from recipes_api.scaling import (
    FACTORS,
    Amount,
    BasePan,
    Overridable,
    Overrides,
    Pan,
    bake_refs,
    oven_refs,
    opening_note,
    pan_at_scale,
    scale_recipe,
    under_a_tablespoon,
    round_count,
    round_grams,
    round_volume,
    volume_range,
)


def approx(expected: tuple[Any, ...]) -> Any:
    """A tuple whose numbers compare approximately."""
    return tuple(pytest.approx(x) if isinstance(x, (int, float)) else x for x in expected)


# ---------- rounding: grams ----------


@pytest.mark.parametrize(
    ("grams", "expected"),
    [(130.4, 130), (130.6, 131), (12.5, 13), (10.04, 10), (9.96, 10), (7.25, 7.3), (2.66, 2.7), (0.04, 0.1)],
)
def test_grams_round_to_whole_grams_or_one_decimal_under_10(grams: float, expected: float) -> None:
    assert round_grams(grams) == pytest.approx(expected)


# ---------- rounding: spoons ----------


@pytest.mark.parametrize(
    ("tsp", "source", "expected"),
    [
        # Nearest ⅛ tsp.
        (1.1, "tsp", (1.125, "tsp")),
        (0.3, "tsp", (0.25, "tsp")),
        (0.01, "tsp", (0.125, "tsp")),  # never rounds to nothing
        (2.25 / 2, "tsp", (1.125, "tsp")),
        # Switching units when cleaner: 3 tsp is 1 tbsp, 4½ tsp is 1½ tbsp, 2 tsp stays.
        (3, "tsp", (1, "tbsp")),
        (4.5, "tsp", (1.5, "tbsp")),
        (3.75, "tsp", (1.25, "tbsp")),
        (2, "tsp", (2, "tsp")),
        (4, "tsp", (4, "tsp")),
        (1.5, "tbsp", (1.5, "tsp")),  # ½ of 1 tbsp
        # 2 tbsp doubled is ¼ cup; 5 tbsp doubled isn't on the cup grid, so it stays in spoons.
        (12, "tbsp", (0.25, "cup")),
        (36, "tbsp", (0.75, "cup")),
        (30, "tbsp", (2 / 3, "cup")),  # 10 tbsp: at least ¼ cup, so the nearest ⅓ cup
        (21.9, "tbsp", (1 / 2, "cup")),  # 7.3 tbsp of coconut oil: ½ cup, which shows its grams
        (12, "tsp", (1 / 4, "cup")),
    ],
)
def test_spoons_round_to_the_nearest_eighth_tsp_and_switch_units_when_cleaner(
    tsp: float, source: str, expected: tuple[float, str]
) -> None:
    value, unit = round_volume(tsp, source_unit=source)
    assert (value, unit) == approx(expected)


# ---------- rounding: cups ----------


@pytest.mark.parametrize(
    ("cups", "expected"),
    [
        (0.33, 1 / 3),
        (0.46, 0.5),
        (1.125, 1.25),  # halfway rounds up
        (1.3, 4 / 3),
        (1.2, 1.25),
        (0.7, 2 / 3),
        (0.74, 0.75),
        (4.5, 4.5),
        (0.25, 0.25),
    ],
)
def test_cups_round_to_the_nearest_quarter_or_third(cups: float, expected: float) -> None:
    value, unit = round_volume(cups * 48, source_unit="cup")
    assert unit == "cup"
    assert value == pytest.approx(expected)


@pytest.mark.parametrize(
    ("cups", "expected"),
    [
        (0.2, (3.25, "tbsp")),  # 3.2 tbsp
        (1 / 6, (2.75, "tbsp")),  # ⅓ cup halved: 2⅔ tbsp
        (1 / 8, (2, "tbsp")),  # ¼ cup halved
        # Under 1 tbsp, ¼ tbsp steps would turn 1 tsp into ¾ tsp: teaspoons keep the ⅛ tsp step.
        (0.02, (1, "tsp")),
        (0.245, (0.25, "cup")),  # rounds up to ¼ cup, which is cleaner than 4 tbsp
    ],
)
def test_under_a_quarter_cup_cups_become_spoons_to_the_nearest_quarter_tbsp(
    cups: float, expected: tuple[float, str]
) -> None:
    value, unit = round_volume(cups * 48, source_unit="cup")
    assert (value, unit) == approx(expected)


def test_a_weighed_ingredients_spoons_round_to_the_nearest_quarter_tbsp() -> None:
    # 4⅛ tsp would be the nearest ⅛ tsp; a weighed line's spoons use the ¼ tbsp step.
    assert round_volume(4.1, source_unit="tsp", weighed=True) == approx((1.25, "tbsp"))
    assert round_volume(4.1, source_unit="tsp") == approx((4.125, "tsp"))
    # Under 1 tbsp the ⅛ tsp step stays, so the Author's "1 tsp" is still 1 tsp.
    assert round_volume(1, source_unit="tsp", weighed=True) == approx((1, "tsp"))


def test_a_volume_range_shares_one_unit() -> None:
    # 1–2 tbsp doubled: 2 tbsp and ¼ cup, written as 2–4 tbsp.
    assert volume_range(6, 12, source_unit="tbsp") == approx((2, 4, "tbsp"))
    # 2–4 tbsp doubled: ¼–½ cup.
    assert volume_range(12, 24, source_unit="tbsp") == approx((0.25, 0.5, "cup"))
    # A range that rounds to one value is one value.
    assert volume_range(1.0, 1.05, source_unit="tsp") == approx((1, None, "tsp"))
    # Ends either side of ¼ cup: both in spoons, each on the spoon grid (never "3–5⅓ tbsp").
    assert volume_range(9, 15, source_unit="tbsp") == approx((3, 5, "tbsp"))


# ---------- rounding: counts ----------


@pytest.mark.parametrize(("count", "expected"), [(1.5, 1.5), (0.5, 0.5), (0.75, 0.75), (2.1, 2), (0.1, 0.25)])
def test_counts_keep_fractions_to_the_nearest_quarter(count: float, expected: float) -> None:
    assert round_count(count) == pytest.approx(expected)


# ---------- pans ----------

SQUARE_8 = BasePan("square pan", "8x8", "shaped_pan")
SQUARE_9 = BasePan("square pan", "9x9", "shaped_pan")
RECT_9x13 = BasePan("rectangular pan", "9x13", "shaped_pan")
HALF_SHEET = BasePan("half sheet pan", "13x18", "shaped_pan")
ROUND_8 = BasePan("round pan", "8 inch", "shaped_pan")
ROUND_9 = BasePan("round pan", "9 inch", "shaped_pan")
LOAF = BasePan("loaf pan", "9x5", "shaped_pan")
MUFFIN_12 = BasePan("muffin tin", "12 cups", "counted")
BUNDT = BasePan("bundt pan", "10 inch", "shaped_pan")
PIE_DISH = BasePan("pie dish", "9 inch", "shaped_pan")  # one the Author added to the list


def test_one_times_is_the_base_pan_unchanged() -> None:
    result = pan_at_scale(SQUARE_8, 1)
    assert result.available and not result.changed
    assert result.pan == Pan("square pan", "8x8")


@pytest.mark.parametrize(
    ("base", "factor", "expected"),
    [
        # 8×8 doubled is 128 in²: the 9×13 (117 in²) is within 10%.
        (SQUARE_8, 2, Pan("rectangular pan", "9x13")),
        # 9×13 halved is 58.5 in²: the 8×8 (64 in²) is within 10%.
        (RECT_9x13, 0.5, Pan("square pan", "8x8")),
        # 9×13 doubled is exactly a half sheet.
        (RECT_9x13, 2, Pan("half sheet pan", "13x18")),
    ],
)
def test_a_same_family_pan_within_ten_percent_of_the_scaled_area_is_picked_and_marked_changed(
    base: BasePan, factor: float, expected: Pan
) -> None:
    result = pan_at_scale(base, factor)
    assert result.available
    assert result.pan == expected
    assert result.changed


@pytest.mark.parametrize("base", [SQUARE_9, ROUND_8, ROUND_9, LOAF])
def test_doubling_with_no_single_pan_match_uses_two_of_the_original_with_no_warning(
    base: BasePan,
) -> None:
    result = pan_at_scale(base, 2)
    assert result.available
    assert result.pan == Pan(base.name, base.size, count=2)
    assert not result.changed


def test_a_9x7_pan_doubles_to_a_9x13_and_cant_be_halved() -> None:
    rect_9x7 = BasePan("rectangular pan", "9x7", "shaped_pan")
    # 9×7 doubled is 126 in²: the 9×13 (117 in²) is within 10%.
    double = pan_at_scale(rect_9x7, 2)
    assert double.pan == Pan("rectangular pan", "9x13") and double.changed
    half = pan_at_scale(rect_9x7, 0.5)
    assert not half.available and half.reason == "No standard pan fits half this recipe"


def test_scaling_never_picks_a_9x7_for_another_pan() -> None:
    # Half a 9×13 (58.5 in²) is nearer a 9×7 (63 in²) than an 8×8 (64 in²); the 8×8 is picked.
    assert pan_at_scale(RECT_9x13, 0.5).pan == Pan("square pan", "8x8")


def test_families_never_cross() -> None:
    # A 9" round doubled is 127 in², near a 9×13 (117 in²), but rounds stay rounds.
    assert pan_at_scale(ROUND_9, 2).pan == Pan("round pan", "9 inch", count=2)


@pytest.mark.parametrize("base", [SQUARE_8, SQUARE_9, ROUND_8, ROUND_9, LOAF])
def test_halving_with_no_match_is_unavailable_with_a_reason(base: BasePan) -> None:
    result = pan_at_scale(base, 0.5)
    assert not result.available
    assert result.pan is None
    assert result.reason == "No standard pan fits half this recipe"


def test_a_half_sheet_keeps_the_same_sheet_at_half_and_uses_two_at_double() -> None:
    half = pan_at_scale(HALF_SHEET, 0.5)
    assert half.available and not half.changed
    assert half.pan == Pan("half sheet pan", "13x18")
    double = pan_at_scale(HALF_SHEET, 2)
    assert double.pan == Pan("half sheet pan", "13x18", count=2)
    assert not double.changed


def test_a_counted_base_pan_uses_two_tins_at_double_and_half_the_cups_at_half() -> None:
    double = pan_at_scale(MUFFIN_12, 2)
    assert double.pan == Pan("muffin tin", "12 cups", count=2)
    assert not double.changed
    half = pan_at_scale(MUFFIN_12, 0.5)
    assert half.pan == Pan("muffin tin", "12 cups", cups_used=6)
    assert half.available and not half.changed


def test_a_counted_base_pan_with_no_cup_count_cant_be_halved() -> None:
    result = pan_at_scale(BasePan("muffin tin", "", "counted"), 0.5)
    assert not result.available
    assert result.reason == "The muffin tin has no size"


@pytest.mark.parametrize("base", [PIE_DISH, BUNDT])
def test_a_pan_outside_the_standard_families_is_its_own_one_size_family(base: BasePan) -> None:
    double = pan_at_scale(base, 2)
    assert double.pan == Pan(base.name, base.size, count=2)
    assert double.available and not double.changed
    half = pan_at_scale(base, 0.5)
    assert not half.available
    assert half.reason == "No smaller pan of this kind"


def test_a_standard_pan_with_no_size_cant_be_scaled() -> None:
    result = pan_at_scale(BasePan("square pan", "", "shaped_pan"), 2)
    assert not result.available
    assert result.reason == "The Base pan has no size"


@pytest.mark.parametrize("base", [BasePan("saucepan", "", "pot"), BasePan("pot", "4 quart", "pot")])
def test_a_stovetop_base_pan_is_the_same_pot_at_every_scale(base: BasePan) -> None:
    # A saucepan or pot needs no size, and halving or doubling cooks in the same one.
    for factor in (0.5, 1, 2):
        result = pan_at_scale(base, factor)
        assert result.available and not result.changed
        assert result.pan == Pan(base.name, base.size)


def test_with_no_pan_the_pan_part_is_skipped() -> None:
    for factor in (0.5, 1, 2):
        result = pan_at_scale(None, factor)
        assert result.available and not result.changed
        assert result.pan is None


def test_two_pans_open_the_method_with_a_note() -> None:
    assert opening_note(Pan("square pan", "9x9", count=2)) == "Divide the batter evenly between the two pans."
    assert opening_note(Pan("muffin tin", "12 cups", count=2)) == "Divide the batter evenly between the two tins."
    assert opening_note(Pan("rectangular pan", "9x13")) == ""
    assert opening_note(None) == ""


# ---------- a whole Recipe at a scale ----------


def measure(kind: str, lo: float, hi: float | None = None, unit: str = "", plural: str = "") -> dict[str, Any]:
    if kind == "weight":
        unit = plural = "g"
    return {"kind": kind, "min": lo, "max": lo if hi is None else hi, "unit": unit, "unit_plural": plural or unit}


def line(id_: str, item: str, *measures: dict[str, Any], primary: str = "", **notes: str) -> dict[str, Any]:
    return {
        "id": id_,
        "item": item,
        "item_plural": item + "s",
        "brand": "",
        "prep_note": notes.get("prep_note", ""),
        "substitution_note": notes.get("substitution_note", ""),
        "optional": False,
        "liquid": False,
        "no_measure_phrase": "" if measures else "to taste",
        "primary": primary or (measures[0]["kind"] if measures else "none"),
        "measures": list(measures),
    }


def ref(id_: str, kind: str, lo: float = 0, hi: float | None = None, unit: str = "", **extra: Any) -> dict[str, Any]:
    return {
        "id": id_,
        "kind": kind,
        "target": extra.get("target", ""),
        "fraction": extra.get("fraction", 0),
        "min": lo,
        "max": lo if hi is None else hi,
        "unit": unit,
        "convection": extra.get("convection", 0),
    }


def recipe(
    *lines: dict[str, Any],
    refs: list[dict[str, Any]] | None = None,
    pan: tuple[str, str] | None = ("square pan", "8x8"),
    equipment: list[tuple[str, str]] | None = None,
    yield_: tuple[float, str] = (16, "pieces"),
    method: list[str] | None = None,
) -> ParsedRecipe:
    items = ([pan] if pan else []) + (equipment or [])
    return {
        "title": "Test",
        "headnote": "",
        "yield": {"quantity": yield_[0], "unit": "piece", "unit_plural": "pieces", "kind": yield_[1]},
        "category": {"name": "Bars", "is_new": False},
        "active_minutes": None,
        "total_minutes": None,
        "equipment": [{"id": f"e{n}", "name": name, "size": size} for n, (name, size) in enumerate(items, 1)],
        "base_pan": {"equipment_id": "e1" if pan else "none", "added_words": ""},
        "groups": [{"id": "g1", "name": "", "lines": list(lines)}],
        "refs": [dict(r) for r in refs or []],
        "method": [{"text": t, "substeps": []} for t in (method or [])],
        "moved_actions": [],
        "missing": [],
    }


FLOUR = line("i1", "flour", measure("weight", 260), measure("volume", 2, unit="cup", plural="cups"))
SALT = line("i2", "salt", measure("weight", 6), measure("volume", 1, unit="tsp"))
EGGS = line("i3", "egg", measure("count", 3, unit="large"))


def test_amounts_scale_by_the_factor_and_are_rounded() -> None:
    half = scale_recipe(recipe(FLOUR), 0.5)
    assert half.measures["i1"] == {
        "weight": Amount(130, None, "g", "g"),
        "volume": Amount(1, None, "cup", "cups"),
    }
    double = scale_recipe(recipe(FLOUR), 2)
    assert double.measures["i1"]["weight"] == Amount(520, None, "g", "g")
    assert double.measures["i1"]["volume"] == Amount(4, None, "cup", "cups")


def test_one_times_keeps_the_authors_amounts() -> None:
    one = scale_recipe(recipe(FLOUR, SALT, EGGS), 1)
    assert one.measures["i1"]["weight"] == Amount(260, None, "g", "g")
    assert one.measures["i2"]["volume"] == Amount(1, None, "tsp", "tsp")
    assert one.measures["i3"]["count"] == Amount(3, None, "large", "large")


def test_one_times_keeps_an_authors_fraction_and_rounds_only_an_untidy_value() -> None:
    milk = line("i1", "milk", measure("volume", 0.875, unit="cup", plural="cups"))
    yeast = line("i2", "yeast", measure("weight", 18), measure("volume", 5, unit="tsp"), primary="weight")
    syrup = line("i3", "syrup", measure("volume", 0.5625, unit="cup", plural="cups"))
    cheese = line("i4", "cheese", measure("weight", 127.5), primary="weight")
    one = scale_recipe(recipe(milk, yeast, syrup, cheese), 1)
    assert one.measures["i1"]["volume"] == Amount(0.875, None, "cup", "cups")
    # Kept as written (no ¼ tbsp step), still with no grams under ¼ cup.
    assert one.measures["i2"] == {"volume": Amount(5, None, "tsp", "tsp")}
    assert one.measures["i3"]["volume"] == Amount(0.5, None, "cup", "cups")
    assert one.measures["i4"]["weight"] == Amount(127.5, None, "g", "g")


def test_a_range_scales_both_ends() -> None:
    milk = line("i1", "milk", measure("volume", 1, 1.5, unit="cup", plural="cups"))
    assert scale_recipe(recipe(milk), 2).measures["i1"]["volume"] == Amount(2, 3, "cup", "cups")


def test_under_a_quarter_cup_a_line_shows_spoons_only_with_no_grams() -> None:
    half = scale_recipe(recipe(SALT), 0.5)
    assert half.measures["i2"] == {"volume": Amount(0.5, None, "tsp", "tsp")}
    # A line with only grams keeps them.
    yeast = line("i9", "yeast", measure("weight", 7))
    assert scale_recipe(recipe(yeast), 0.5).measures["i9"] == {"weight": Amount(3.5, None, "g", "g")}


@pytest.mark.parametrize(
    ("m", "factor", "small"),
    [
        ({"kind": "volume", "min": 1, "max": 1, "unit": "tsp"}, 1, True),
        ({"kind": "volume", "min": 2.75, "max": 2.75, "unit": "tsp"}, 1, True),
        ({"kind": "volume", "min": 0.5, "max": 0.5, "unit": "tbsp"}, 1, True),
        ({"kind": "volume", "min": 0.125, "max": 0.125, "unit": "tsp"}, 1, True),
        ({"kind": "volume", "min": 3, "max": 3, "unit": "tsp"}, 1, False),
        ({"kind": "volume", "min": 1, "max": 1, "unit": "tbsp"}, 1, False),
        ({"kind": "volume", "min": 1, "max": 1, "unit": "tbsp"}, 0.5, True),
        ({"kind": "volume", "min": 2, "max": 4, "unit": "tsp"}, 1, False),
        ({"kind": "volume", "min": 0.25, "max": 0.25, "unit": "cup"}, 1, False),
        ({"kind": "count", "min": 1, "max": 1, "unit": "pinch"}, 1, True),
        ({"kind": "count", "min": 2, "max": 2, "unit": "large"}, 1, False),
        ({"kind": "weight", "min": 2, "max": 2, "unit": "g"}, 1, False),
    ],
)
def test_under_a_tablespoon(m: dict[str, Any], factor: float, small: bool) -> None:
    assert under_a_tablespoon([m], factor) is small


def test_an_amount_under_a_tablespoon_never_shows_grams_even_when_given() -> None:
    # The model gave grams for ½ tsp and for a pinch; neither scale shows them.
    powder = line("i1", "baking powder", measure("volume", 0.5, unit="tsp", plural="tsp"), measure("weight", 2.5))
    pinch = line("i2", "salt", measure("count", 1, unit="pinch", plural="pinches"), measure("weight", 0.4))
    for factor in FACTORS:
        scale = scale_recipe(recipe(powder, pinch), factor)
        assert "weight" not in scale.measures["i1"]
        assert "weight" not in scale.measures["i2"]


def test_cups_under_a_quarter_cup_become_tablespoons() -> None:
    oil = line("i1", "oil", measure("volume", 0.25, unit="cup", plural="cups"))
    assert scale_recipe(recipe(oil), 0.5).measures["i1"]["volume"] == Amount(2, None, "tbsp", "tbsp")


def test_fractional_eggs_get_a_hint() -> None:
    half = scale_recipe(recipe(EGGS), 0.5)
    assert half.measures["i3"]["count"] == Amount(1.5, None, "large", "large")
    assert half.hints == {"i3": "whisk 2, use 75 g"}
    assert scale_recipe(recipe(EGGS), 2).hints == {}


def test_the_egg_hint_is_dropped_when_the_line_says_what_the_rest_is_for() -> None:
    eggs = line("i3", "egg", measure("count", 3, unit="large"), prep_note="remainder for egg wash")
    assert scale_recipe(recipe(eggs), 0.5).hints == {}


def test_only_eggs_get_the_hint() -> None:
    lemons = line("i4", "lemon", measure("count", 1, unit="", plural=""))
    half = scale_recipe(recipe(lemons), 0.5)
    assert half.measures["i4"]["count"].min == 0.5
    assert half.hints == {}


def test_a_line_with_no_measure_never_scales() -> None:
    assert scale_recipe(recipe(line("i5", "flaky salt")), 2).measures["i5"] == {}


def test_part_of_a_line_scales_as_an_amount() -> None:
    butter = line("i1", "butter", measure("weight", 100), measure("volume", 0.5, unit="cup", plural="cups"))
    r = recipe(butter, refs=[ref("r1", "ingredient", target="i1", fraction=0.5)])
    assert scale_recipe(r, 2).references["r1"] == {
        "weight": Amount(100, None, "g", "g"),
        "volume": Amount(0.5, None, "cup", "cups"),
    }
    # The whole line is named, with no amount.
    whole = recipe(butter, refs=[ref("r2", "ingredient", target="i1", fraction=1)])
    assert scale_recipe(whole, 2).references["r2"] == {}


def test_a_scaled_count_rounds_to_whole_numbers_and_a_half_becomes_a_range() -> None:
    r = recipe(refs=[ref("r1", "scaled_amount", 9), ref("r2", "scaled_amount", 2, unit="tbsp")])
    half = scale_recipe(r, 0.5)
    assert half.references["r1"] == {"": Amount(4, 5, "", "")}
    assert half.references["r2"] == {"": Amount(1, None, "tbsp", "tbsp")}
    double = scale_recipe(r, 2)
    assert double.references["r1"] == {"": Amount(18, None, "", "")}
    assert double.references["r2"] == {"": Amount(0.25, None, "cup", "cups")}


def test_fixed_amounts_sizes_temperatures_and_durations_dont_scale() -> None:
    refs = [
        ref("r1", "fixed_amount", 1, 2, unit="cup"),
        ref("r2", "size", 0.25, unit="inch"),
        ref("r3", "temperature", 350, unit="F", convection=325),
        ref("r4", "duration", 10, unit="min"),
    ]
    double = scale_recipe(recipe(refs=refs), 2)
    assert double.references["r1"] == {"": Amount(1, 2, "cup", "cups")}
    assert double.references["r2"] == {"": Amount(0.25, None, "inch", "inch")}
    assert double.references["r3"] == {"": Amount(350, None, "F", "F", convection=325)}
    assert double.references["r4"] == {"": Amount(10, None, "min", "min")}


@pytest.mark.parametrize(
    ("quantity", "kind", "factor", "expected"),
    [
        (30, "pieces", 0.5, Amount(15, None)),
        (9, "pieces", 0.5, Amount(4, 5)),
        (12, "servings", 2, Amount(24, None)),
        (2, "amount", 0.5, Amount(1, None)),
        (1.5, "amount", 0.5, Amount(0.75, None)),
    ],
)
def test_yield_scales_by_the_factor(quantity: float, kind: str, factor: float, expected: Amount) -> None:
    result = scale_recipe(recipe(pan=("rectangular pan", "9x13"), yield_=(quantity, kind)), factor)
    assert result.yield_amount == replace(expected, unit="piece", unit_plural="pieces")


def test_a_whole_item_yield_stays_one_with_a_different_pan_and_is_two_with_two_pans() -> None:
    cake = recipe(pan=("rectangular pan", "9x13"), yield_=(1, "whole_items"))
    assert scale_recipe(cake, 0.5).yield_amount == Amount(1, None, "piece", "pieces")
    loaf = recipe(pan=("loaf pan", "9x5"), yield_=(1, "whole_items"))
    assert scale_recipe(loaf, 2).yield_amount == Amount(2, None, "piece", "pieces")


def test_a_missing_yield_stays_missing() -> None:
    assert scale_recipe(recipe(yield_=(0, "pieces")), 2).yield_amount is None


def test_count_based_equipment_multiplies_and_other_items_stay() -> None:
    r = recipe(pan=("half sheet pan", "13x18"), equipment=[("muffin tin", "12 cups"), ("sieve", ""), ("loaf pan", "9x5")])
    double = scale_recipe(r, 2)
    assert double.equipment == {
        "e1": Pan("half sheet pan", "13x18", count=2),
        "e2": Pan("muffin tin", "12 cups", count=2),
        "e3": Pan("sieve"),
        "e4": Pan("loaf pan", "9x5"),  # not the Base pan, so it stays
    }
    assert scale_recipe(r, 0.5).equipment["e2"] == Pan("muffin tin", "12 cups")


def test_two_pans_open_the_method_with_the_note() -> None:
    double = scale_recipe(recipe(pan=("square pan", "9x9")), 2)
    assert double.pan == Pan("square pan", "9x9", count=2)
    assert double.opening_note == "Divide the batter evenly between the two pans."
    assert not double.untested_warning
    assert scale_recipe(recipe(pan=("square pan", "9x9")), 1).opening_note == ""


def test_a_scale_whose_pan_changed_is_marked_for_the_untested_scale_warning() -> None:
    double = scale_recipe(recipe(), 2)
    assert double.pan == Pan("rectangular pan", "9x13")
    assert double.untested_warning
    assert double.equipment["e1"] == Pan("rectangular pan", "9x13")
    assert not scale_recipe(recipe(), 1).untested_warning


def test_an_unavailable_scale_has_its_reason() -> None:
    half = scale_recipe(recipe(), 0.5)
    assert not half.available
    assert half.reason == "No standard pan fits half this recipe"
    assert not half.untested_warning


def test_no_pan_skips_the_pan_but_still_scales_amounts_and_yield() -> None:
    frosting = recipe(FLOUR, pan=None)
    half = scale_recipe(frosting, 0.5)
    assert half.available and half.pan is None and not half.untested_warning
    assert half.measures["i1"]["weight"] == Amount(130, None, "g", "g")
    assert half.yield_amount == Amount(8, None, "piece", "pieces")


# ---------- the Author's overrides ----------

OVEN_STEPS = ["Preheat the oven to {r1}.", "Warm the cream to {r2}.", "Bake for {r3}, then cool for {r4}."]
OVEN_REFS = [
    ref("r1", "temperature", 350, unit="F", convection=325),
    ref("r2", "temperature", 95, 115, unit="F"),
    ref("r3", "duration", 27, 30, unit="min"),
    ref("r4", "duration", 10, unit="min"),
]


def oven_recipe(**kwargs: Any) -> ParsedRecipe:
    return recipe(refs=OVEN_REFS, method=OVEN_STEPS, **kwargs)


def test_an_override_removes_the_untested_scale_warning() -> None:
    double = scale_recipe(oven_recipe(), 2, Overrides(bake_time=(32, 36)))
    assert double.pan == Pan("rectangular pan", "9x13")
    assert not double.untested_warning


def test_a_bake_time_override_replaces_the_bake_time_and_its_references() -> None:
    double = scale_recipe(oven_recipe(), 2, Overrides(bake_time=(32, 36)))
    assert double.bake_time == Amount(32, 36, "min", "min")
    assert double.references["r3"] == {"": Amount(32, 36, "min", "min")}
    assert double.references["r4"] == {"": Amount(10, None, "min", "min")}  # not the bake time
    assert scale_recipe(oven_recipe(), 2).bake_time == Amount(27, 30, "min", "min")


def test_an_oven_temperature_override_replaces_the_oven_references_only() -> None:
    double = scale_recipe(oven_recipe(), 2, Overrides(oven_temperature=325))
    assert double.oven_temperature == 325
    # The convection temperature keeps its distance from the oven temperature.
    assert double.references["r1"] == {"": Amount(325, None, "F", "F", convection=300)}
    assert double.references["r2"] == {"": Amount(95, 115, "F", "F")}
    assert scale_recipe(oven_recipe(), 2).oven_temperature == 350


def test_the_chat_arguments_default_to_todays_scale() -> None:
    overrides = Overrides(bake_time=(32, 36), oven_temperature=325)
    r = oven_recipe()
    for factor in (0.5, 1, 2):
        today = scale_recipe(r, factor, overrides)
        found = scale_recipe(
            r,
            factor,
            overrides,
            bake_ids=bake_refs(r),
            oven_ids=oven_refs(r, "temperature"),
            as_written=set(),
            original=today.overridable,
        )
        assert found == today


def test_references_as_written_skip_the_overrides() -> None:
    overrides = Overrides(bake_time=(32, 36), oven_temperature=325)
    double = scale_recipe(oven_recipe(), 2, overrides, as_written={"r1", "r3"})
    assert double.references["r1"] == {"": Amount(350, None, "F", "F", convection=325)}
    assert double.references["r3"] == {"": Amount(27, 30, "min", "min")}


def test_the_bake_and_oven_references_can_come_from_elsewhere() -> None:
    # The Method no longer says "Bake" or "oven", but the References given still take the
    # overrides, against the Original values given (the chat changed r1 to 375).
    r = recipe(refs=[*OVEN_REFS], method=["Heat to {r1}.", "Warm the cream to {r2}.", "Leave {r3}, cool {r4}."])
    r["refs"][0] = ref("r1", "temperature", 375, unit="F", convection=350)
    r["refs"].append(ref("r5", "temperature", 300, unit="F"))
    original = scale_recipe(oven_recipe(), 2).overridable
    double = scale_recipe(
        r,
        2,
        Overrides(bake_time=(32, 36), oven_temperature=325),
        bake_ids=["r3"],
        oven_ids=["r1", "r5"],
        as_written={"r1"},
        original=original,
    )
    assert double.references["r3"] == {"": Amount(32, 36, "min", "min")}
    assert double.references["r1"] == {"": Amount(375, None, "F", "F", convection=350)}
    # 325 is 25 below the Original's 350, so the lowered oven goes 25 down too.
    assert double.references["r5"] == {"": Amount(275, None, "F", "F")}


def test_a_pan_override_makes_an_unavailable_scale_available() -> None:
    half = scale_recipe(oven_recipe(), 0.5, Overrides(pan=Pan("loaf pan", "9x5")))
    assert half.available
    assert half.pan == Pan("loaf pan", "9x5")
    assert half.equipment["e1"] == Pan("loaf pan", "9x5")
    assert not half.untested_warning


def test_any_override_makes_an_unavailable_scale_available_in_the_base_pan() -> None:
    bundt = oven_recipe(pan=("bundt pan", ""))
    half = scale_recipe(bundt, 0.5, Overrides(bake_time=(30, 35)))
    assert half.available
    assert half.pan == Pan("bundt pan", "")


def test_a_pan_override_with_two_pans_uses_the_plural_and_the_note() -> None:
    double = scale_recipe(oven_recipe(), 2, Overrides(pan=Pan("square pan", "8x8", count=2)))
    assert double.pan == Pan("square pan", "8x8", count=2)
    assert double.opening_note == "Divide the batter evenly between the two pans."


def test_a_whole_item_yield_follows_the_overridden_pan_count() -> None:
    loaf = oven_recipe(pan=("loaf pan", "9x5"), yield_=(1, "whole_items"))
    double = scale_recipe(loaf, 2, Overrides(pan=Pan("rectangular pan", "9x13")))
    assert double.yield_amount == Amount(1, None, "piece", "pieces")


def test_an_oven_temperature_override_keeps_a_later_change_of_temperature() -> None:
    r = recipe(
        refs=[ref("r1", "temperature", 425, unit="F"), ref("r2", "temperature", 350, unit="F")],
        method=["Preheat the oven to {r1}.", "Bake 10 minutes, then reduce the oven to {r2}."],
    )
    double = scale_recipe(r, 2, Overrides(oven_temperature=400))
    assert double.oven_temperature == 400
    assert double.references["r1"] == {"": Amount(400, None, "F", "F")}
    assert double.references["r2"] == {"": Amount(325, None, "F", "F")}


def test_a_bake_time_override_leaves_an_equal_duration_outside_the_oven() -> None:
    r = recipe(
        refs=[ref("r1", "duration", 30, unit="min"), ref("r2", "duration", 30, unit="min")],
        method=["Chill for {r1}.", "Bake for {r2}."],
    )
    double = scale_recipe(r, 2, Overrides(bake_time=(40, 40)))
    assert double.references["r1"] == {"": Amount(30, None, "min", "min")}
    assert double.references["r2"] == {"": Amount(40, None, "min", "min")}


def test_the_bake_time_is_the_first_duration_in_a_step_that_bakes() -> None:
    r = recipe(
        refs=[
            ref("r1", "temperature", 350, unit="F"),
            ref("r2", "duration", 15, unit="min"),
            ref("r3", "duration", 40, 45, unit="min"),
        ],
        method=["Preheat the oven to {r1} for {r2}.", "Bake for {r3} until golden."],
    )
    assert scale_recipe(r, 2).overridable.bake_time == (40, 45)
    # With no Step that bakes, a duration in an oven Step; with none at all, no bake time.
    oven_only = recipe(refs=[ref("r1", "duration", 20, unit="min")], method=["Leave in the oven for {r1}."])
    assert scale_recipe(oven_only, 2).overridable.bake_time == (20, 20)
    assert scale_recipe(recipe(), 2).bake_time is None


def test_a_whole_item_yield_with_no_pan_scales_by_the_factor() -> None:
    bread = recipe(pan=None, yield_=(2, "whole_items"))
    assert scale_recipe(bread, 2).yield_amount == Amount(4, None, "piece", "pieces")
    assert scale_recipe(bread, 0.5).yield_amount == Amount(1, None, "piece", "pieces")


def test_one_times_has_no_overrides() -> None:
    one = scale_recipe(oven_recipe(), 1, Overrides(bake_time=(1, 2)))
    assert one.bake_time == Amount(27, 30, "min", "min")


def test_an_override_is_flagged_when_the_value_it_overrides_changed() -> None:
    r = oven_recipe()
    current = scale_recipe(r, 2)
    fresh = Overrides(
        pan=Pan("square pan", "8x8", count=2),
        bake_time=(32, 36),
        oven_temperature=325,
        was=current.overridable,
    )
    assert scale_recipe(r, 2, fresh).stale_overrides == ()

    # The Author then edits the base bake time (in its Step), oven temperature and pan.
    edited = oven_recipe(pan=("square pan", "9x9"))
    edited["refs"][0] = ref("r1", "temperature", 375, unit="F")
    edited["refs"][2] = ref("r3", "duration", 25, 28, unit="min")
    assert scale_recipe(edited, 2, fresh).stale_overrides == ("pan", "bake_time", "oven_temperature")


def test_the_overridable_values_describe_what_an_override_would_replace() -> None:
    assert scale_recipe(oven_recipe(), 2).overridable == Overridable(
        pan="rectangular pan 9x13", bake_time=(27, 30), oven_temperature=350
    )
    assert scale_recipe(oven_recipe(), 0.5).overridable.pan == "unavailable"


# ---------- the Author's recipes ----------


@pytest.mark.parametrize("name", list(SOURCES))
@pytest.mark.parametrize("factor", FACTORS)
def test_every_sample_recipe_scales(name: str, factor: float) -> None:
    sample = parsed(name)
    result = scale_recipe(sample, factor)
    lines = [ln for g in sample["groups"] for ln in g["lines"]]
    assert set(result.measures) == {ln["id"] for ln in lines}
    value_refs = {r["id"] for r in sample["refs"] if r["kind"] not in ("group", "equipment")}
    assert set(result.references) == value_refs
    assert set(result.equipment) == {e["id"] for e in sample["equipment"]}


def test_the_brownie_eggs_halve_with_the_hint() -> None:
    brownie = parsed("brownie")
    brownie["equipment"][0]["size"] = "8x8"
    half = scale_recipe(brownie, 0.5)
    eggs = next(ln["id"] for g in brownie["groups"] for ln in g["lines"] if ln["item"] == "Egg")
    assert half.measures[eggs]["count"].min == 1.5
    assert half.hints[eggs] == "whisk 2, use 75 g"
    assert not half.available  # no standard pan fits half an 8×8
    assert scale_recipe(brownie, 2).untested_warning  # 9×13


def test_the_pao_de_queijo_eggs_say_what_the_rest_is_for() -> None:
    pao = parsed("pao-de-queijo")
    assert scale_recipe(pao, 1).hints == {}
    half = scale_recipe(pao, 0.5)
    assert half.hints == {}
    assert half.available and not half.untested_warning  # the same half sheet
