"""The stored scales and the Author's overrides, against recipes-dev. Each test is rolled back."""

from typing import Any

import psycopg
import pytest
from fakes import admin_id, SOURCES
from test_working_copy import parsed

from recipes_api.parse_checks import RawRecipe
from recipes_api.recipe_model import Recipe
from recipes_api.scales import (
    OverrideInput,
    UnknownPan,
    load_overrides,
    load_scales,
    recompute_scales,
    set_overrides,
)
from recipes_api.scaling import FACTORS, Pan, scale_recipe
from recipes_api.working_copy import create_from_paste, load_parsed, save_parsed

Conn = psycopg.Connection[Any]


def stored(conn: Conn, name: str, edit: Any = None) -> tuple[int, Recipe]:
    recipe_id = create_from_paste(conn, "the pasted text", admin_id(conn))
    sample = parsed(name)
    if edit:
        edit(sample)
    save_parsed(conn, recipe_id, sample)
    recompute_scales(conn, recipe_id)
    loaded = load_parsed(conn, recipe_id)
    assert loaded is not None
    return recipe_id, loaded


def eight_by_eight(sample: RawRecipe) -> None:
    sample["equipment"][0]["size"] = "8x8"
    sample["yield"] = {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}


@pytest.mark.parametrize("name", list(SOURCES))
def test_every_scale_is_stored_exactly_as_computed(conn: Conn, name: str) -> None:
    recipe_id, recipe = stored(conn, name)
    assert load_scales(conn, recipe_id) == {f: scale_recipe(recipe, f) for f in FACTORS}


def test_nothing_is_stored_before_processing(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "the pasted text", admin_id(conn))
    recompute_scales(conn, recipe_id)
    assert load_scales(conn, recipe_id) == {}


def test_overrides_are_stored_and_applied(conn: Conn) -> None:
    recipe_id, recipe = stored(conn, "brownie", eight_by_eight)
    assert not load_scales(conn, recipe_id)[0.5].available

    set_overrides(
        conn,
        recipe_id,
        0.5,
        OverrideInput(pan=Pan("loaf pan", "9x5"), bake_time=(30, 35), oven_temperature=350),
    )

    half = load_scales(conn, recipe_id)[0.5]
    assert half.available and not half.untested_warning
    assert half.pan == Pan("loaf pan", "9x5")
    assert half.oven_temperature == 350
    assert half.bake_time is not None and (half.bake_time.min, half.bake_time.max) == (30, 35)
    overrides = load_overrides(conn, recipe_id)[0.5]
    assert overrides.was is not None and overrides.was.pan == "unavailable"
    assert load_scales(conn, recipe_id) == {
        f: scale_recipe(recipe, f, load_overrides(conn, recipe_id).get(f)) for f in FACTORS
    }


def test_clearing_every_override_removes_them(conn: Conn) -> None:
    recipe_id, _ = stored(conn, "brownie", eight_by_eight)
    set_overrides(conn, recipe_id, 2, OverrideInput(bake_time=(35, 40)))
    assert not load_scales(conn, recipe_id)[2].untested_warning

    set_overrides(conn, recipe_id, 2, OverrideInput())

    assert load_overrides(conn, recipe_id) == {}
    assert load_scales(conn, recipe_id)[2].untested_warning


def test_overrides_survive_a_recompute_and_are_flagged_when_their_base_changed(conn: Conn) -> None:
    recipe_id, _ = stored(conn, "brownie", eight_by_eight)
    set_overrides(conn, recipe_id, 2, OverrideInput(bake_time=(35, 40)))
    assert load_scales(conn, recipe_id)[2].stale_overrides == ()

    # An edit to the base bake time in its Step ("Bake {r25}"), then the recompute every edit runs.
    conn.execute(
        "update recipe_references set min = 25 where ref_number = 25 and content_id ="
        " (select id from recipe_contents where recipe_id = %s)",
        (recipe_id,),
    )
    recompute_scales(conn, recipe_id)

    double = load_scales(conn, recipe_id)[2]
    assert double.stale_overrides == ("bake_time",)
    assert double.bake_time is not None and double.bake_time.min == 35


def test_overrides_survive_processing_saving_again(conn: Conn) -> None:
    recipe_id, _ = stored(conn, "brownie", eight_by_eight)
    set_overrides(conn, recipe_id, 2, OverrideInput(oven_temperature=350))
    sample = parsed("brownie")
    eight_by_eight(sample)
    save_parsed(conn, recipe_id, sample)
    recompute_scales(conn, recipe_id)
    assert load_scales(conn, recipe_id)[2].oven_temperature == 350


def test_only_half_and_double_take_overrides(conn: Conn) -> None:
    recipe_id, _ = stored(conn, "brownie", eight_by_eight)
    with pytest.raises(ValueError):
        set_overrides(conn, recipe_id, 1, OverrideInput(oven_temperature=350))


def test_an_overriding_pan_must_be_on_the_equipment_list(conn: Conn) -> None:
    recipe_id, _ = stored(conn, "brownie", eight_by_eight)
    with pytest.raises(UnknownPan):
        set_overrides(conn, recipe_id, 2, OverrideInput(pan=Pan("wok", "14 inch")))
