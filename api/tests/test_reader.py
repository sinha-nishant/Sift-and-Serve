"""The Reader's recipe page at 1× Hobbyist (spec §8): display rules, "You'll need" chips and
Sources, worked out from the stored scale. Pure: the scale is `scale_recipe`'s, as stored."""

from dataclasses import replace
from typing import Any

from fakes import brownie_revision, parsed

from recipes_api.parse_checks import RawRecipe
from recipes_api.reader import line_amount, recipe_page, scale_choices, untested_warning
from recipes_api.revision_store import Revision
from recipes_api.scaling import Amount, Pan, scale_recipe


def brownie() -> RawRecipe:
    recipe = parsed("brownie")
    recipe["equipment"][0]["size"] = "8x8"
    recipe["yield"] = {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}
    return recipe


def page(recipe: RawRecipe) -> dict[str, Any]:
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


def test_an_amount_under_a_tablespoon_never_shows_grams() -> None:
    # Even a stored scale holding grams beside a teaspoon or a pinch shows no grams, for a
    # weighed solid (grams would come first) as for a liquid.
    solid = {"primary": "weight", "liquid": False}
    tsp = {"weight": Amount(2.5, None, "g", "g"), "volume": Amount(0.5, None, "tsp", "tsp")}
    assert line_amount(solid, tsp) == "½ tsp"
    assert line_amount({"primary": "volume", "liquid": True}, tsp) == "½ tsp"
    half_tbsp = {"weight": Amount(7, None, "g", "g"), "volume": Amount(0.5, None, "tbsp", "tbsp")}
    assert line_amount(solid, half_tbsp) == "½ tbsp"
    pinch = {"weight": Amount(0.4, None, "g", "g"), "count": Amount(1, None, "pinch", "pinches")}
    assert line_amount({"primary": "count", "liquid": False}, pinch) == "1 pinch"
    # From 1 tbsp a weighed solid keeps its grams (spoons are never shown with grams).
    tbsp = {"weight": Amount(12, None, "g", "g"), "volume": Amount(1, None, "tbsp", "tbsp")}
    assert line_amount(solid, tbsp) == "12 g"
    # A line with only grams keeps them: there is nothing else to show.
    assert line_amount(solid, {"weight": Amount(2, None, "g", "g")}) == "2 g"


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
    assert {"text": "27–30 minutes", "kind": "duration", "timer": {"min": 27, "max": 30}} in bake["parts"]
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
    # 70 g of butter is 5 tbsp: at least ¼ cup, so a cup measure, and grams show with it.
    assert (6, "70 g (⅓ cup)") in butter and (6, "140 g") in butter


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


# ---------- Reader choices (#51): Expertise Level, Scaling and grams ----------


def beginner() -> Revision:
    """A Beginner Revision of the brownie with one of Beginner's own References (r40, a
    duration) and the pages its tips drew on."""
    method = brownie_revision()
    method[0]["text"] = "Line the {r4} with {r5}. Take {r40} over it."
    new_ref = {"id": "r40", "kind": "duration", "target": "", "fraction": 0.0, "min": 2.0, "max": 3.0, "unit": "min", "convection": 0.0}
    sources = [{"url": "https://example.com/brownie-mistakes", "title": "Brownie mistakes"}]
    return Revision(method, "hash", new_refs=[new_ref], sources=sources)


def at(recipe: RawRecipe, factor: float = 1.0, level: str = "hobbyist", grams: bool = True) -> dict[str, Any]:
    revision = {"beginner": beginner(), "expert": Revision(brownie_revision(), "hash")}.get(level)
    return recipe_page(recipe, scale_recipe(recipe, factor), "brownies", level=level, revision=revision, grams=grams)


def test_beginner_shows_its_own_method_with_its_added_references_labelled() -> None:
    view = at(brownie(), level="beginner")
    assert view["level"] == "beginner"
    assert view["method"][0]["parts"] == [
        {"text": "Line the "},
        {"text": "square pan", "kind": "equipment"},
        {"text": " with "},
        {"text": "parchment paper", "kind": "equipment"},
        {"text": ". Take "},
        {"text": "2–3 minutes", "kind": "duration", "timer": {"min": 2.0, "max": 3.0}},
        {"text": " over it."},
    ]
    assert "This is called blooming" in text(view["method"][3]["parts"])
    assert at(brownie())["level"] == "hobbyist"


def test_beginner_lists_its_sources_and_gives_no_thermometer_notice() -> None:
    # Beginner's steps give a cue to see or feel in place of a temperature; no notice above them.
    view = at(brownie(), level="beginner")
    assert "thermometer_warning" not in view
    assert view["method_sources"] == [{"url": "https://example.com/brownie-mistakes", "title": "Brownie mistakes"}]
    for level in ("hobbyist", "expert"):
        other = at(brownie(), level=level)
        assert other["method_sources"] == []


def test_the_page_gives_the_authors_times_unscaled() -> None:
    recipe = brownie()
    recipe["total_minutes"], recipe["active_minutes"] = 60, 25
    assert at(recipe)["time"] == "About 1 hr (25 min active)"
    recipe["active_minutes"] = None
    assert at(recipe)["time"] == "About 1 hr"
    recipe["total_minutes"] = None
    assert at(recipe)["time"] == ""


def test_the_page_names_the_category() -> None:
    recipe = brownie()
    recipe["category"] = {"name": "Bars and brownies", "is_new": False}
    assert at(recipe)["category"] == "Bars and brownies"
    recipe["category"] = {"name": "", "is_new": False}
    assert at(recipe)["category"] == ""


def test_the_headnote_is_hidden_at_expert_and_shown_unchanged_otherwise() -> None:
    recipe = brownie()
    recipe["headnote"] = "My 3 favourite brownies."
    assert at(recipe)["headnote"] == "My 3 favourite brownies."
    assert at(recipe, level="beginner")["headnote"] == "My 3 favourite brownies."
    assert at(recipe, level="expert")["headnote"] == ""


def test_double_shows_the_stored_scaled_amounts_yield_and_pan_with_the_untested_warning() -> None:
    view = at(brownie(), 2.0)
    assert view["factor"] == 2.0
    assert view["makes"] == "32 brownies"
    assert view["pan"] == "9×13 rectangular pan"
    assert view["equipment"][0] == "9×13 rectangular pan"
    assert amounts(view)["Granulated sugar"] == "300 g (1½ cups)"
    assert view["untested_warning"] == (
        "Not tested at double size. At this scale it uses a 9×13 rectangular pan instead of the original."
        " Watch the bake and check doneness early."
    )
    assert at(brownie())["untested_warning"] == ""


def test_the_untested_warning_names_the_pan_with_the_right_article() -> None:
    scale = scale_recipe(brownie(), 2.0)
    one = replace(scale, pan=Pan("square pan", "8x8"))
    assert "uses an 8×8 square pan instead" in untested_warning(one)
    two = replace(scale, pan=Pan("square pan", "9x9", count=2))
    assert "uses two 9×9 square pans instead" in untested_warning(two)


def test_two_pans_read_in_the_plural_with_the_divide_note() -> None:
    recipe = brownie()
    recipe["equipment"][0]["size"] = "9x9"
    view = at(recipe, 2.0)
    assert view["pan"] == "two 9×9 square pans"
    assert view["equipment"][0] == "two 9×9 square pans"
    assert {"text": "two square pans", "kind": "equipment"} in view["method"][0]["parts"]
    assert view["opening_note"] == "Divide the batter evenly between the two pans."
    assert view["untested_warning"] == ""


def test_the_scale_choices_name_an_unavailable_scale_and_what_each_makes() -> None:
    recipe = brownie()
    scales = {f: scale_recipe(recipe, f) for f in (2.0, 1.0, 0.5)}
    bake = "27–30 minutes"
    assert scale_choices(recipe, scales) == [
        {"factor": 0.5, "label": "½×", "available": False, "reason": "No standard pan fits half this recipe",
         "makes": "8 brownies", "pan": None, "bake_time": bake},
        {"factor": 1.0, "label": "1×", "available": True, "reason": "",
         "makes": "16 brownies", "pan": "8×8 square pan", "bake_time": bake},
        {"factor": 2.0, "label": "2×", "available": True, "reason": "",
         "makes": "32 brownies", "pan": "9×13 rectangular pan", "bake_time": bake},
    ]


def test_grams_off_hides_grams_everywhere() -> None:
    view = at(brownie(), grams=False)
    assert view["grams"] is False
    shown = amounts(view)
    assert shown["Granulated sugar"] == "¾ cup"
    assert shown["Date syrup"] == "½ cup"
    # A line weighed only in grams keeps them: it has nothing else to show.
    assert shown["Dark chocolate"].endswith(" g")
    chips = [c["amount"] for s in view["method"] for c in s["needs"]]
    assert "150 g" not in chips and "¾ cup" in chips
    assert not [c for c in chips if "(" in c]


def test_grams_off_drops_the_sources_of_looked_up_grams() -> None:
    recipe = parsed("pao-de-queijo")
    milk = recipe["groups"][0]["lines"][6]
    milk["measures"].append(
        {
            "kind": "weight", "min": 214, "max": 214, "unit": "g", "unit_plural": "g",
            "source": "https://fdc.nal.usda.gov/food-details/746782/nutrients",
            "source_note": "USDA FoodData Central, Milk, whole: 1 cup = 244 g",
        }  # fmt: skip
    )
    view = recipe_page(recipe, scale_recipe(recipe, 1.0), "p", grams=False)
    assert lines(view)["Whole milk"]["amount"] == "⅞ cup"
    assert lines(view)["Whole milk"]["looked_up"] is False
    assert view["sources"] == []


def test_a_fractional_egg_hint_without_grams() -> None:
    recipe = brownie()
    recipe["equipment"][0]["size"] = "9x13"
    half = scale_recipe(recipe, 0.5)
    assert lines(recipe_page(recipe, half, "b"))["Eggs"]["amount"] == "1½ large: whisk 2, use 75 g"
    no_grams = lines(recipe_page(recipe, half, "b", grams=False))["Eggs"]["amount"]
    assert no_grams == "1½ large: whisk 2, use 1½ of them"


# ---------- Timers (spec §8) ----------


def all_parts(view: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for s in view["method"] for p in [*s["parts"], *(q for sub in s["substeps"] for q in sub["parts"])]]


def test_a_wait_gets_a_timer_and_an_offset_does_not() -> None:
    # The brownie's "take this off the stove {r10} earlier" is an offset: bold, but no timer.
    durations = [p for p in all_parts(page(brownie())) if p.get("kind") == "duration"]
    earlier = [p for p in durations if "timer" not in p]
    assert [p["text"] for p in earlier] == ["1–2 minutes"]
    assert {"text": "27–30 minutes", "kind": "duration", "timer": {"min": 27, "max": 30}} in durations


def test_offset_words_after_a_time_and_long_times_get_no_timer() -> None:
    from recipes_api.reader import parts

    labels = {"r1": {"kind": "duration", "label": "5 minutes", "minutes": (5, 5)}}
    for after in [" earlier", " early.", " sooner", " less", " ahead of time", " in advance", " ago", " beforehand"]:
        assert parts("Check {r1}" + after, labels)[1] == {"text": "5 minutes", "kind": "duration"}
    for before in ["Keeps for ", "Store up to ", "Keeps up to ", "Stir every ", "It lasts ", "Use within "]:
        assert parts(before + "{r1}.", labels)[1] == {"text": "5 minutes", "kind": "duration"}
    # Real waits, including the ones the brownie, barfi and buns use.
    for text in ["Bake {r1} before slicing", "Bake {r1} longer", "Check after {r1}: golden",
                 "Rest for another {r1}", "Cool to room temperature ({r1}).", "This should take {r1}",
                 "Chill for at least {r1}", "Cook {r1} per side", "Bake {r1}", "Bake {r1}. Early on, check it.",
                 "Simmer for up to {r1}, until thick"]:
        assert [p for p in parts(text, labels) if p.get("kind")][0]["timer"] == {"min": 5, "max": 5}, text
    days = {"r1": {"kind": "duration", "label": "2 days", "minutes": (2880, 2880)}}
    assert "timer" not in parts("Rest {r1}.", days)[1]
