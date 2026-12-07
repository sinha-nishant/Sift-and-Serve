"""The Reader's recipe page at 1× Hobbyist (spec §8): display rules, "You'll need" chips and
Sources, worked out from the stored scale. Pure: the scale is `scale_recipe`'s, as stored."""

from typing import Any

from fakes import parsed

from recipes_api.parse_checks import ParsedRecipe
from recipes_api.reader import recipe_page
from recipes_api.scaling import scale_recipe


def brownie() -> ParsedRecipe:
    recipe = parsed("brownie")
    recipe["equipment"][0]["size"] = "8x8"
    recipe["yield"] = {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}
    return recipe


def page(recipe: ParsedRecipe) -> dict[str, Any]:
    return recipe_page(recipe, scale_recipe(recipe, 1.0), "brownies")


def lines(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {line["item"]: line for g in view["groups"] for line in g["lines"]}


def amounts(view: dict[str, Any]) -> dict[str, str]:
    return {item: line["amount"] for item, line in lines(view).items()}


def text(parts: list[dict[str, Any]]) -> str:
    return "".join(p["text"] for p in parts)


def test_the_page_has_the_title_headnote_makes_and_pan_and_equipment() -> None:
    view = page(brownie())
    assert view["title"] == brownie()["title"]
    assert view["slug"] == "brownies"
    assert view["makes"] == "16 brownies"
    assert view["pan"] == "8×8 square pan"
    assert view["equipment"] == ["8×8 square pan", "parchment paper", "food thermometer", "sieve", "cooling rack"]
    assert view["photo"] is None


def test_weighed_solids_show_grams_first_and_liquids_their_volume_first() -> None:
    shown = amounts(page(brownie()))
    assert shown["Granulated sugar"] == "150 g (¾ cup)"
    assert shown["All-purpose flour"] == "60 g (½ cup)"
    # Liquids: the volume first (the stored 1× rounds 0.5625 cup to ½).
    assert shown["Date syrup"] == "½ cup (130 g)"
    assert shown["Cold-pressed coconut oil"] == "½ cup (100 g)"


def test_teaspoons_and_tablespoons_never_show_with_grams() -> None:
    view = page(parsed("pecan-sticky-buns"))
    dough = {line["item"]: line["amount"] for line in view["groups"][1]["lines"]}
    # A weighed solid keeps its grams (88 g, 6 tbsp); a liquid its spoons (110 g, 5 tbsp).
    assert dough["Granulated sugar"] == "88 g"
    assert dough["Water"] == "5 tbsp"
    assert dough["Instant dry yeast"] == "5 tsp"
    nankhatai = amounts(page(parsed("nankhatai")))
    assert nankhatai["Baking powder"] == "½ tsp"


def test_countables_show_a_count_with_the_plural_item() -> None:
    view = lines(page(brownie()))
    assert view["Eggs"]["amount"] == "3 large"
    garlic = lines(page(parsed("pao-de-queijo")))["Garlic"]
    assert garlic["amount"] == "1 clove"


def test_a_line_with_no_measure_reads_item_comma_phrase() -> None:
    recipe = brownie()
    salt = recipe["groups"][3]["lines"][1]
    salt.update(measures=[], primary="none", no_measure_phrase="to taste")
    shown = lines(page(recipe))["Kosher salt, to taste"]
    assert shown["amount"] == ""


def test_at_most_two_kinds_of_measure_on_a_line() -> None:
    recipe = brownie()
    eggs = recipe["groups"][2]["lines"][1]
    eggs["measures"] += [
        {"kind": "weight", "min": 150, "max": 150, "unit": "g", "unit_plural": "g"},
        {"kind": "volume", "min": 0.75, "max": 0.75, "unit": "cup", "unit_plural": "cups"},
    ]
    assert lines(page(recipe))["Eggs"]["amount"] == "3 large (150 g)"


def test_ranges_show_only_when_the_max_differs() -> None:
    recipe = brownie()
    view = page(recipe)
    bake = next(s for s in view["method"] if "Bake" in text(s["parts"]))
    assert {"text": "27–30 minutes", "kind": "duration"} in bake["parts"]
    flour = recipe["groups"][3]["lines"][0]
    flour["measures"][0].update(min=60, max=70)
    assert amounts(page(recipe))["All-purpose flour"] == "60–70 g (½ cup)"


def test_temperatures_show_fahrenheit_then_celsius_rounded_to_ten_for_the_oven() -> None:
    view = page(parsed("pao-de-queijo"))
    assert view["method"][0]["parts"] == [
        {"text": "Preheat oven to "},
        {"text": "400°F (200°C)", "kind": "temperature"},
        {"text": "."},
    ]
    # In a note too.
    dough = page(parsed("pecan-sticky-buns"))["groups"][1]["lines"]
    assert dough[1]["prep_note"] == "lukewarm (around 98°F (37°C))"


def test_steps_are_numbered_n_of_m_with_sub_steps_n_dot_1() -> None:
    view = page(brownie())
    third = view["method"][2]
    assert (third["number"], third["of"]) == (3, 12)
    assert [s["number"] for s in third["substeps"]] == ["3.1", "3.2", "3.3", "3.4", "3.5"]
    assert text(view["method"][0]["parts"]) == "Line the square pan with parchment paper."


def test_youll_need_shows_an_ingredient_once_on_the_first_step_naming_it() -> None:
    chips = [[c["item"] for c in s["needs"]] for s in page(brownie())["method"]]
    every = [item for step in chips for item in step]
    assert len(every) == len(set(every))
    assert chips[1] == ["water", "espresso powder"]
    # The ganache's lines, named in its sub-steps; the group's name never shows.
    assert chips[2] == ["dark chocolate", "cold-pressed coconut oil"]
    assert not {"ganache", "dry ingredients", "wet ingredients", "espresso mixture"} & set(every)
    # Kosher salt is never named in a step: it comes with the first step naming its group.
    assert "kosher salt" in chips[4]
    # The wet ingredients were each named in step 8 before step 9 names their group.
    assert chips[8] == []


def test_youll_need_shows_a_fraction_at_every_step_with_its_own_amount() -> None:
    view = page(parsed("pecan-sticky-buns"))
    pecans = [(s["number"], c["amount"]) for s in view["method"] for c in s["needs"] if c["item"] == "pecans"]
    assert pecans[0] == (1, "280 g (2½ cups)")
    assert (8, "140 g (1¼ cups)") in pecans
    butter = [(s["number"], c["amount"]) for s in view["method"] for c in s["needs"] if c["item"] == "butter"]
    assert (6, "70 g") in butter and (6, "140 g") in butter


def test_sources_name_and_link_each_looked_up_value_and_the_authors_values_have_none() -> None:
    recipe = parsed("pao-de-queijo")
    milk = recipe["groups"][0]["lines"][6]
    milk["measures"].append(
        {
            "kind": "weight", "min": 214, "max": 214, "unit": "g", "unit_plural": "g",
            "source": "https://fdc.nal.usda.gov/food-details/746782/nutrients",
            "source_note": "USDA FoodData Central, Milk, whole: 1 cup = 244 g",
        }  # fmt: skip
    )
    view = page(recipe)
    shown = lines(view)
    assert shown["Whole milk"]["amount"] == "⅞ cup (214 g)"
    assert shown["Whole milk"]["looked_up"] is True
    assert shown["Tapioca flour"]["looked_up"] is False
    assert view["sources"] == [
        {
            "item": "whole milk",
            "sources": [
                {"name": "USDA FoodData Central", "url": "https://fdc.nal.usda.gov/food-details/746782/nutrients"}
            ],
        }
    ]


def test_a_king_arthur_value_names_the_chart() -> None:
    recipe = parsed("pao-de-queijo")
    oil = recipe["groups"][0]["lines"][7]
    oil["measures"].append(
        {
            "kind": "weight", "min": 50, "max": 50, "unit": "g", "unit_plural": "g",
            "source": "https://www.kingarthurbaking.com/learn/ingredient-weight-chart",
            "source_note": "King Arthur weight chart, Vegetable oil: 1 cup = 198 g",
        }  # fmt: skip
    )
    [source] = page(recipe)["sources"]
    assert source["sources"][0]["name"] == "King Arthur Baking weight chart"
