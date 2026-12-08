"""Processing's answer cleaned by code before its checks (spec §4.1)."""

from typing import Any

from fakes import parsed

from recipes_api.parse_checks import lines_of
from recipes_api.parse_cleanup import clean_parsed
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


def test_processing_is_told_an_amount_under_a_tablespoon_gets_no_weight() -> None:
    assert "under 1 tbsp (tsp, ½ tbsp, a pinch) gets NO weight" in SYSTEM_PROMPT
