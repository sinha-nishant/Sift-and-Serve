"""Clean-up of Processing's answer by code, before its checks run (spec §4.1).

The prompt asks for these too; this makes them hold whatever the model answers:

- an amount under 1 tbsp (tsp, ½ tbsp, a pinch) has no weight: grams are dropped from it.
"""

import copy
from typing import Any

from recipes_api.parse_checks import ParsedRecipe, lines_of
from recipes_api.scaling import under_a_tablespoon


def drop_small_weights(line: dict[str, Any]) -> None:
    """No grams on a line whose amount is under 1 tbsp; its primary moves to what is left."""
    measures = line["measures"]
    if not any(m["kind"] == "weight" for m in measures) or not under_a_tablespoon(measures):
        return
    line["measures"] = [m for m in measures if m["kind"] != "weight"]
    if line["primary"] == "weight":
        kinds = {m["kind"] for m in line["measures"]}
        line["primary"] = "volume" if "volume" in kinds else "count"


def clean_parsed(recipe: ParsedRecipe) -> ParsedRecipe:
    """A copy of Processing's answer with the rules above applied."""
    recipe = copy.deepcopy(recipe)
    for line in lines_of(recipe):
        drop_small_weights(line)
    return recipe
