"""Weight lookups (spec §4.2): which lines get one, water by arithmetic, the search, the King
Arthur chart fallback, storing each value with its source, and the stage after Processing. A
fake search and a fake AI client: no network, no spend."""

import copy
import json
from collections.abc import Callable, Iterable
from typing import Any

import anthropic
import httpx2
import psycopg
import pytest
from fakes import (
    admin_id,
    Answer,
    FakeAI,
    FakeSearch,
    OneConnectionDatabase,
    chart_answer,
    issue_texts,
    parsed,
    source,
    table_answer,
    the_admin,
)

from recipes_api import processing as processing_module
from recipes_api.ai import AIUnavailable
from recipes_api.processing import LOOKUPS_FAILED, Processing
from recipes_api.recipe_view import REVIEW_CONVERSIONS, admin_recipe, working_copy_view
from recipes_api.weight_lookups import (
    KING_ARTHUR_CHART_URL,
    SEARCH_SCHEMA,
    SEARCH_SYSTEM,
    WATER_NOTE,
    Density,
    OpenRouterSearch,
    Need,
    SearchFailed,
    chart,
    chart_row,
    chart_schema,
    converted,
    lookup_weights,
    needed_lookups,
    round_volume,
)
from recipes_api.working_copy import add_looked_up_measure, create_from_paste, load_parsed, save_parsed, stages

Conn = psycopg.Connection[Any]


def lines(recipe: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {line["id"]: line for g in recipe["groups"] for line in g["lines"]}


def found_by_line(found: Iterable[Any]) -> dict[str, Any]:
    return {f.line_id: f for f in found}


def not_in_the_tables(recipe: dict[str, Any]) -> FakeAI:
    """An AI client whose bundled-tables pick is "none" for every ingredient, once each."""
    names = {n.query.lower() for n in needed_lookups(recipe) if not n.is_water}
    return FakeAI([table_answer() for _ in names])


# ---------- which lines ----------


def test_liquids_with_a_volume_and_no_weight_need_grams() -> None:
    needs = needed_lookups(parsed("pao-de-queijo"))
    assert [(n.item, n.find) for n in needs] == [("Whole milk", "weight"), ("Olive oil", "weight")]


def test_weighed_ingredients_with_no_volume_need_a_volume() -> None:
    needs = needed_lookups(parsed("pecan-sticky-buns"))
    assert [(n.item, n.find) for n in needs if n.find == "volume"] == [
        ("Dark brown sugar", "volume"),
        ("Unsalted butter", "volume"),
        ("Brown sugar", "volume"),
    ]


def test_lines_with_both_measures_a_count_or_no_measure_need_nothing() -> None:
    recipe = parsed("brownie")
    to_taste = copy.deepcopy(lines(recipe)["i9"])
    to_taste.update(id="i99", item="Flaky salt", measures=[], primary="none", no_measure_phrase="to taste")
    recipe["groups"][0]["lines"].append(to_taste)
    names = [n.item for n in needed_lookups(recipe)]
    # Water (a liquid by volume) and the chocolate (weight only), nothing else: not the coconut
    # oil or date syrup the Author weighed and measured, not the eggs, not the salt, and not the
    # ½ tbsp of vanilla paste (under 1 tbsp: never shown in grams).
    assert names == ["Water", "Dark chocolate"]


@pytest.mark.parametrize(
    ("amount", "unit", "looked_up"),
    [(0.5, "tbsp", False), (2, "tsp", False), (0.125, "tsp", False), (1, "tbsp", True), (2, "tbsp", True)],
)
def test_a_liquid_under_a_tablespoon_gets_no_grams(amount: float, unit: str, looked_up: bool) -> None:
    recipe = parsed("brownie")
    vanilla = lines(recipe)["i9"]
    vanilla["measures"] = [{"kind": "volume", "min": amount, "max": amount, "unit": unit, "unit_plural": unit}]
    assert ("Vanilla bean paste" in [n.item for n in needed_lookups(recipe)]) is looked_up


def test_the_item_is_described_with_its_brand_and_prep_note() -> None:
    recipe = parsed("pao-de-queijo")
    milk = lines(recipe)["i7"]
    milk.update(brand="Organic Valley", prep_note="warmed to {r4}")
    [need, _] = needed_lookups(recipe)
    assert (need.item, need.query) == ("Whole milk", "Whole milk (Organic Valley), warmed to")


# ---------- converting ----------


def need(find: str, kind: str, lo: float, hi: float, unit: str, item: str = "Milk") -> Need:
    have = {"kind": kind, "min": lo, "max": hi, "unit": unit, "unit_plural": unit}
    return Need("i1", item, item, find, have)  # type: ignore[arg-type]


def test_grams_from_a_volume_round_to_whole_grams_or_a_tenth_under_ten() -> None:
    assert converted(need("weight", "volume", 0.875, 0.875, "cup"), 240) == {
        "kind": "weight", "min": 210.0, "max": 210.0, "unit": "g", "unit_plural": "g",
    }  # fmt: skip
    assert converted(need("weight", "volume", 1, 1, "tsp"), 240)["min"] == 5.0  # type: ignore[index]
    assert converted(need("weight", "volume", 0.5, 0.5, "tsp"), 240)["min"] == 2.5  # type: ignore[index]
    ranged = converted(need("weight", "volume", 1, 2, "tbsp"), 240)
    assert ranged is not None and (ranged["min"], ranged["max"]) == (15.0, 30.0)


@pytest.mark.parametrize(
    ("cups", "volume"),
    [
        (1.0, (1.0, "cup")),
        (0.95, (1.0, "cup")),
        (0.7, (0.6667, "cup")),
        (0.3, (0.3333, "cup")),
        (0.25, (0.25, "cup")),
        (0.2, (3.25, "tbsp")),
        (1 / 16, (1.0, "tbsp")),
        (1 / 48, (1.0, "tsp")),
        (0.001, (0.125, "tsp")),
    ],
)
def test_volumes_round_to_measuring_amounts(cups: float, volume: tuple[float, str]) -> None:
    assert round_volume(cups) == volume


def test_a_volume_from_grams() -> None:
    assert converted(need("volume", "weight", 200, 200, "g"), 200) == {
        "kind": "volume", "min": 1.0, "max": 1.0, "unit": "cup", "unit_plural": "cups",
    }  # fmt: skip
    small = converted(need("volume", "weight", 20, 20, "g"), 200)  # 1.6 tbsp
    assert small is not None and (small["min"], small["unit"], small["unit_plural"]) == (1.5, "tbsp", "tbsp")
    tiny = converted(need("volume", "weight", 10, 10, "g"), 200)  # 2.4 tsp
    assert tiny is not None and (tiny["min"], tiny["unit"]) == (2.375, "tsp")


# ---------- the lookups ----------


def test_a_liquid_gets_grams_with_its_source_and_water_needs_no_search() -> None:
    search = FakeSearch({"whole milk": 244, "olive oil": 216})
    ai = FakeAI([table_answer("none"), table_answer("none")])

    found = found_by_line(lookup_weights(parsed("pao-de-queijo"), search, ai))

    assert found["i7"].measure["min"] == 214.0  # 0.875 cup × 244 g, rounded
    assert found["i7"].source == "https://example.com/whole-milk"
    assert found["i8"].measure["min"] == 54.0  # ¼ cup × 216 g
    assert search.items == ["Whole milk", "Olive oil"]
    # One call each to the bundled tables first, none for water.
    assert [c.user.split("\n")[0] for c in ai.calls] == ["Whole milk", "Olive oil"]


def test_water_is_arithmetic_with_no_call() -> None:
    recipe = parsed("brownie")
    search = FakeSearch({n.query.lower(): 200 for n in needed_lookups(recipe)})

    found = found_by_line(lookup_weights(recipe, search, not_in_the_tables(recipe)))

    water = found["i1"]  # ⅓ cup
    assert water.measure["min"] == 78.0  # 0.33 × 236.6
    assert (water.source, water.note) == (None, WATER_NOTE)
    assert not [item for item in search.items if item.startswith("Water")]


def test_each_ingredient_is_looked_up_once() -> None:
    search = FakeSearch({n.query.lower(): 213 for n in needed_lookups(parsed("pecan-sticky-buns"))})
    found = found_by_line(lookup_weights(parsed("pecan-sticky-buns"), search, not_in_the_tables(parsed("pecan-sticky-buns"))))
    assert sorted(search.items) == sorted(set(search.items))
    # The two water lines are arithmetic; the weighed sugar gets a volume.
    assert found["i21"].measure["min"] == 30.0  # 2 tbsp of water
    assert found["i13"].measure == {
        "kind": "volume", "min": 1.0, "max": 1.0, "unit": "cup", "unit_plural": "cups",
    }  # fmt: skip


def test_progress_names_each_lookup() -> None:
    saved: list[str] = []
    list(lookup_weights(parsed("pao-de-queijo"), FakeSearch({"whole milk": 244, "olive oil": 216}), not_in_the_tables(parsed("pao-de-queijo")), saved.append))
    assert saved == ["Looking up Whole milk (1 of 2)", "Looking up Olive oil (2 of 2)"]


def test_when_search_fails_the_most_similar_chart_row_is_used_with_the_chart_as_source() -> None:
    ai = FakeAI([table_answer(), chart_answer("Milk (fresh)"), table_answer(), chart_answer("Olive oil")])

    found = found_by_line(lookup_weights(parsed("pao-de-queijo"), FakeSearch(fail_all=True), ai))

    assert found["i7"].measure["min"] == 199.0  # 0.875 cup × 227 g
    assert found["i7"].source == KING_ARTHUR_CHART_URL
    assert found["i7"].note == "King Arthur weight chart, closest row: Milk (fresh), 1 cup = 227 g"
    assert found["i8"].measure["min"] == 50.0  # ¼ cup = 50 g on the chart
    # The call names the ingredient, asks for the same one first, and offers only chart rows.
    assert ai.calls[1].user == "Whole milk"
    assert "If the chart lists the same ingredient" in ai.calls[1].system
    assert ai.calls[1].schema == chart_schema()
    assert "Milk (fresh)" in ai.calls[1].schema["properties"]["match"]["enum"]


def test_when_search_and_the_chart_both_fail_the_line_is_left_and_nothing_raises() -> None:
    ai = FakeAI([table_answer(), Answer(error=AIUnavailable()), table_answer(), Answer(text="{}", thinking=[])])
    assert list(lookup_weights(parsed("pao-de-queijo"), FakeSearch(fail_all=True), ai)) == []


def test_a_broken_search_falls_back_to_the_chart() -> None:
    class BrokenSearch:
        def grams_per_cup(self, item: str, on_retry: Callable[[float], None] = lambda _: None) -> Density:
            raise RuntimeError("bug")

    ai = FakeAI([table_answer(), chart_answer("Milk (fresh)"), table_answer(), chart_answer("Olive oil")])
    found = list(lookup_weights(parsed("pao-de-queijo"), BrokenSearch(), ai))
    assert {f.source for f in found} == {KING_ARTHUR_CHART_URL}


def test_lines_past_the_time_budget_are_left_for_the_author() -> None:
    now = [0.0]

    class SlowSearch(FakeSearch):
        def grams_per_cup(self, item: str, on_retry: Callable[[float], None] = lambda _: None) -> Density:
            now[0] += 400  # longer than the whole stage may take
            return super().grams_per_cup(item)

    search = SlowSearch({"whole milk": 244, "olive oil": 216})
    found = list(lookup_weights(parsed("pao-de-queijo"), search, FakeAI([table_answer()]), clock=lambda: now[0]))
    assert [f.line_id for f in found] == ["i7"]
    assert search.items == ["Whole milk"]


def test_without_a_search_client_the_chart_is_used() -> None:
    ai = FakeAI([table_answer(), chart_answer("Milk (fresh)"), table_answer(), chart_answer("Olive oil")])
    found = lookup_weights(parsed("pao-de-queijo"), None, ai)
    assert {f.source for f in found} == {KING_ARTHUR_CHART_URL}


# ---------- step 1: the bundled tables ----------

USDA_WHOLE_MILK = "USDA 171265: Milk, whole, 3.25% milkfat, with added vitamin D (1 cup = 244 g)"


def test_a_usda_row_more_specific_than_the_chart_gives_the_weight_with_its_fdc_page() -> None:
    ai = FakeAI([table_answer(USDA_WHOLE_MILK), table_answer("King Arthur: Olive oil")])
    search = FakeSearch({"whole milk": 999, "olive oil": 999})

    found = found_by_line(lookup_weights(parsed("pao-de-queijo"), search, ai))

    assert found["i7"].measure["min"] == 214.0  # 0.875 cup × 244 g
    assert found["i7"].source == "https://fdc.nal.usda.gov/food-details/171265/nutrients"
    assert found["i7"].note == (
        "USDA FoodData Central (SR Legacy), Milk, whole, 3.25% milkfat, with added vitamin D: 1 cup = 244 g"
    )
    assert found["i8"].measure["min"] == 50.0  # ¼ cup = 50 g on the chart
    assert found["i8"].source == KING_ARTHUR_CHART_URL
    assert found["i8"].note == "King Arthur weight chart, Olive oil: 1/4 cup = 50 g"
    # Neither needed a search.
    assert search.items == []


def test_the_pick_offers_the_chart_the_usda_rows_sharing_a_word_and_none() -> None:
    ai = FakeAI([table_answer(USDA_WHOLE_MILK), table_answer("none")])
    list(lookup_weights(parsed("pao-de-queijo"), FakeSearch({"olive oil": 216}), ai))

    milk = ai.calls[0]
    assert milk.user.startswith("Whole milk")
    choices = milk.schema["properties"]["match"]["enum"]
    assert "King Arthur: Milk (fresh)" in choices
    assert "King Arthur: All-Purpose Flour" in choices
    assert USDA_WHOLE_MILK in choices
    assert choices[-1] == "none"
    usda = [c for c in choices if c.startswith("USDA ")]
    assert 0 < len(usda) <= 40
    # Only rows sharing a word with the ingredient: no butter, no flour.
    assert not [c for c in usda if "Butter" in c or "flour" in c]
    # The USDA rows are listed by name in the message too, as the chart's are.
    assert USDA_WHOLE_MILK in milk.user and "King Arthur: Milk (fresh)" in milk.user
    # The rule: King Arthur first; USDA only when more specific; none when neither lists it.
    assert milk.schema["required"] == ["why", "match"]
    assert "Prefer King Arthur" in milk.system
    assert "more specific" in milk.system
    assert '"none"' in milk.system


def test_the_closest_usda_rows_come_first() -> None:
    ai = FakeAI([table_answer("none"), table_answer("none")])
    list(lookup_weights(parsed("pao-de-queijo"), FakeSearch({"whole milk": 244, "olive oil": 216}), ai))

    usda = [c for c in ai.calls[0].schema["properties"]["match"]["enum"] if c.startswith("USDA ")]
    # Rows naming both words before rows naming only "milk"; plurals match ("Oils, olive").
    assert all("whole" in c.lower() for c in usda[:3])
    assert any("Oil, olive" in c for c in ai.calls[1].schema["properties"]["match"]["enum"])


def test_when_neither_table_lists_it_the_search_finds_it() -> None:
    ai = FakeAI([table_answer("none"), table_answer("King Arthur: Olive oil")])
    search = FakeSearch({"whole milk": 244})

    found = found_by_line(lookup_weights(parsed("pao-de-queijo"), search, ai))

    assert found["i7"].source == "https://example.com/whole-milk"
    assert search.items == ["Whole milk"]


def recipe_with(item: str, brand: str = "") -> dict[str, Any]:
    """Pão de queijo with its milk line renamed, and the olive oil weighed so it needs nothing."""
    recipe = parsed("pao-de-queijo")
    lines(recipe)["i7"].update(item=item, brand=brand)
    oil = lines(recipe)["i8"]
    oil["measures"].append({"kind": "weight", "min": 54, "max": 54, "unit": "g", "unit_plural": "g"})
    return recipe


def test_an_ingredient_sharing_no_word_with_either_table_goes_straight_to_the_search() -> None:
    ai = FakeAI([])
    search = FakeSearch({"gochujang": 280})
    found = found_by_line(lookup_weights(recipe_with("Gochujang"), search, ai))
    assert found["i7"].source == "https://example.com/gochujang"
    assert ai.calls == []


def test_usda_rows_are_found_by_the_item_in_either_number_with_their_portion() -> None:
    ai = FakeAI([table_answer()])
    list(lookup_weights(recipe_with("Raspberry", brand="Red Mill"), FakeSearch(), ai))
    choices = ai.calls[0].schema["properties"]["match"]["enum"]
    usda = [c for c in choices if c.startswith("USDA ")]
    # "Raspberries, raw" matches "Raspberry", and shows the portion its weight comes from.
    assert "USDA 167755: Raspberries, raw (1 cup = 123 g)" in choices
    assert "USDA 168209: Raspberries, frozen, red, unsweetened (1 cup, unthawed = 140 g)" in choices
    # The brand doesn't bring in rows that share only its words ("Red", "Mill").
    assert usda and all("raspberr" in c.lower() for c in usda)
    # The model still sees the whole line.
    assert ai.calls[0].user.startswith("Raspberry (Red Mill)")


@pytest.mark.parametrize(
    "first",
    [
        Answer(error=AIUnavailable()),
        Answer(text="{}", thinking=[]),
        table_answer("King Arthur: Not a row"),
        table_answer(USDA_WHOLE_MILK.replace("171265", "1")),
    ],
)
def test_an_unusable_pick_goes_on_to_the_search(first: Answer) -> None:
    ai = FakeAI([first, table_answer("King Arthur: Olive oil")])
    search = FakeSearch({"whole milk": 244})
    found = found_by_line(lookup_weights(parsed("pao-de-queijo"), search, ai))
    assert found["i7"].source == "https://example.com/whole-milk"


# ---------- the chart ----------


def test_chart_rows_give_grams_per_cup() -> None:
    rows = chart()
    assert rows["Milk (fresh)"].grams_per_cup == 227
    assert rows["Honey"].grams_per_cup == 21 * 16  # 1 tbsp = 21 g
    assert rows["Agave syrup"].grams_per_cup == 84 * 4  # ¼ cup = 84 g
    assert rows["Blueberries (fresh or frozen)"].grams_per_cup == 155  # "140 to 170"
    assert rows["Yeast (instant)"].volume == "2 teaspoons"  # the first of its rows
    assert "Egg (fresh)" not in rows  # "1 large": no volume
    assert "Flour)" not in rows  # a row the page's markup split
    assert len(rows) > 300


def test_a_chart_row_with_a_mixed_number_and_a_trailing_note() -> None:
    row = chart_row({"item": "Butter", "volume": "8 tablespoons (1/2", "ounces": "4", "grams": "113"})
    assert row is not None and row.grams_per_cup == 226
    yeast = chart_row({"item": "Yeast", "volume": "2 1/4 teaspoons", "ounces": "1/4", "grams": "7"})
    assert yeast is not None and round(yeast.grams_per_cup) == 149


# ---------- the real search client, against a fake OpenRouter (HTTP transport) ----------


def completion(
    content: str, finish: str = "end_turn", results: Iterable[str] = ("https://a.example/milk",)
) -> dict[str, Any]:
    """OpenRouter's Messages answer: the search call, its results (as an empty text block's
    citations), then the JSON answer, with what it cost."""
    citations = [
        {"type": "web_search_result_location", "url": url, "title": "t", "cited_text": "c"} for url in results
    ]
    return {
        "id": "gen-1",
        "type": "message",
        "role": "assistant",
        "model": "anthropic/claude-haiku-5.5",
        "content": [
            {"type": "server_tool_use", "id": "srvtoolu_1", "name": "openrouter:web_search", "input": {"query": "q"}},
            {"type": "text", "text": "", "citations": citations},
            {"type": "text", "text": content, "citations": []},
        ],
        "stop_reason": finish,
        "stop_sequence": None,
        "usage": {"input_tokens": 16, "output_tokens": 484, "cost": 0.0018},
    }


USDA_MILK_URL = "https://fdc.nal.usda.gov/food-details/171265/nutrients"


def answer(
    grams: float = 244,
    url: str = USDA_MILK_URL,
    usda_entry: str = "Milk, whole, 3.25% milkfat",
    basis: str = "1 cup = 244 g",
) -> str:
    return json.dumps({"grams_per_cup": grams, "usda_entry": usda_entry, "source_url": url, "basis": basis})


def openrouter(*responses: httpx2.Response) -> tuple[OpenRouterSearch, list[httpx2.Request], list[float]]:
    queue = list(responses)
    requests: list[httpx2.Request] = []
    sleeps: list[float] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return queue.pop(0)

    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return OpenRouterSearch("test-key", http_client=http, sleep=sleeps.append), requests, sleeps


def test_the_search_request() -> None:
    search, requests, _ = openrouter(httpx2.Response(200, json=completion(answer())))

    density = search.grams_per_cup("Whole milk")

    assert density == Density(
        244, USDA_MILK_URL, "USDA FoodData Central, Milk, whole, 3.25% milkfat: 1 cup = 244 g", 0.0018
    )
    [request] = requests
    assert str(request.url) == "https://openrouter.ai/api/v1/messages"
    assert request.headers["authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "anthropic/claude-haiku-5.5"
    assert body["tools"] == [
        {"type": "openrouter:web_search", "parameters": {"engine": "parallel", "mode": "fast"}}
    ]
    assert body["tool_choice"] == {"type": "any"}  # it must search
    assert body["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SEARCH_SCHEMA}}
    assert body["thinking"] == {"type": "adaptive"}
    assert body["provider"] == {"order": ["anthropic"], "allow_fallbacks": False}
    assert body["max_tokens"] >= 32_000
    assert "temperature" not in body
    assert body["system"] == [{"type": "text", "text": SEARCH_SYSTEM, "cache_control": {"type": "ephemeral"}}]
    assert body["messages"] == [{"role": "user", "content": "Whole milk"}]


def test_the_search_asks_for_usdas_entry_for_the_exact_ingredient_first() -> None:
    assert SEARCH_SYSTEM.index("USDA FoodData Central") < SEARCH_SYSTEM.index("King Arthur")
    assert '"Milk, whole, 3.25% milkfat"' in SEARCH_SYSTEM
    assert "only when USDA FoodData Central has no entry" in SEARCH_SYSTEM
    assert "fdc.nal.usda.gov" in SEARCH_SYSTEM
    assert SEARCH_SCHEMA["required"] == ["grams_per_cup", "usda_entry", "source_url", "basis"]
    assert SEARCH_SCHEMA["properties"]["usda_entry"] == {"type": "string"}


def test_another_source_is_shown_as_its_page_says_when_usda_has_none() -> None:
    url = "https://www.kingarthurbaking.com/learn/ingredient-weight-chart"
    basis = "King Arthur: Golden syrup, 1 cup = 213 g"
    search, _, _ = openrouter(httpx2.Response(200, json=completion(answer(213, url, "", basis))))
    density = search.grams_per_cup("Golden syrup")
    assert (density.source, density.note) == (url, basis)


def test_a_sentence_before_the_search_doesnt_spoil_the_answer() -> None:
    body = completion(answer())
    body["content"].insert(0, {"type": "text", "text": "I'll look up USDA's entry."})
    search, _, _ = openrouter(httpx2.Response(200, json=body))
    assert search.grams_per_cup("Whole milk").grams_per_cup == 244


def test_an_answer_that_didnt_search_is_a_failed_search() -> None:
    search, _, _ = openrouter(httpx2.Response(200, json=completion(answer(), results=())))
    with pytest.raises(SearchFailed):
        search.grams_per_cup("Whole milk")


@pytest.mark.parametrize(
    "url",
    [
        "https://fdc.nal.usda.gov/fdc-app.html#/food-details/171265/nutrients",
        "http://fdc.nal.usda.gov/food-details/171265",
    ],
)
def test_a_usda_entry_may_link_either_form_of_its_page(url: str) -> None:
    search, _, _ = openrouter(httpx2.Response(200, json=completion(answer(url=url))))
    assert search.grams_per_cup("Whole milk").source == url


@pytest.mark.parametrize(
    "body",
    [
        completion(answer(), finish="max_tokens"),
        completion("not json"),
        completion(answer(grams=0)),
        completion(answer(grams=5000)),
        completion(answer(url="")),
        completion(answer(url="see King Arthur")),
        # A USDA entry links USDA's own page, not a site quoting it.
        completion(answer(url="https://www.nutritionvalue.org/Milk_nutritional_value.html")),
        completion(answer(url="https://fdc.nal.usda.gov.example.com/food-details/171265")),
        completion(answer(url="https://a.example/x", usda_entry="", basis=" ")),
        completion(json.dumps({"grams_per_cup": 244, "source_url": "https://a.example/x", "basis": "1 cup"})),
        {**completion(answer()), "content": []},
    ],
)
def test_an_unusable_answer_is_a_failed_search(body: dict[str, Any]) -> None:
    search, _, _ = openrouter(httpx2.Response(200, json=body))
    with pytest.raises(SearchFailed):
        search.grams_per_cup("Whole milk")


def test_a_busy_openrouter_is_retried_twice_then_the_search_fails() -> None:
    search, requests, sleeps = openrouter(
        httpx2.Response(503), httpx2.Response(429, headers={"retry-after": "3"}), httpx2.Response(500)
    )
    heard: list[float] = []
    with pytest.raises(SearchFailed):
        search.grams_per_cup("Whole milk", heard.append)
    assert len(requests) == 3
    assert sleeps == [2.0, 3.0]
    # Each wait and each new attempt is heard, so the stage's progress keeps moving.
    assert heard == [2.0, 0.0, 3.0, 0.0]


def test_a_negative_retry_after_is_ignored() -> None:
    search, _, sleeps = openrouter(
        httpx2.Response(503, headers={"retry-after": "-1"}), httpx2.Response(200, json=completion(answer()))
    )
    assert search.grams_per_cup("Whole milk").grams_per_cup == 244
    assert sleeps == [2.0]


def test_a_retry_that_succeeds() -> None:
    search, _, _ = openrouter(httpx2.Response(502), httpx2.Response(200, json=completion(answer())))
    assert search.grams_per_cup("Whole milk").grams_per_cup == 244


def test_a_refused_request_is_not_retried() -> None:
    search, requests, _ = openrouter(httpx2.Response(402))
    with pytest.raises(SearchFailed):
        search.grams_per_cup("Whole milk")
    assert len(requests) == 1


# ---------- the view ----------


def test_looked_up_values_show_their_source_and_are_check_items() -> None:
    recipe = parsed("pao-de-queijo")
    milk = lines(recipe)["i7"]
    milk["measures"].append(
        {"kind": "weight", "min": 214.0, "max": 214.0, "unit": "g", "unit_plural": "g",
         "source": "https://example.com/milk", "source_note": "USDA: 1 cup = 244 g"}  # fmt: skip
    )

    view = working_copy_view(recipe, {}, lookups_state="done")

    line = view["groups"][0]["lines"][6]
    assert line["amount"] == "⅞ cup (214 g)"
    assert line["looked_up"] == [
        {"text": "214 g", "source": "https://example.com/milk", "note": "USDA: 1 cup = 244 g"}
    ]
    # One Check item asks to review them all, at the ingredients, until the Author accepts.
    [review] = [x for x in view["issues"]["check"] if x["text"] == REVIEW_CONVERSIONS]
    assert review["target"] == {"field": "ingredients"}
    assert review["actions"] == ["accept", "edit_ingredients"]
    assert not any(x.startswith("Looked up:") for x in issue_texts(view["issues"]["check"]))
    reviewed = working_copy_view({**recipe, "conversions_reviewed": True}, {}, lookups_state="done")
    assert REVIEW_CONVERSIONS not in issue_texts(reviewed["issues"]["check"])
    # Nothing looked up, nothing to review.
    assert REVIEW_CONVERSIONS not in issue_texts(working_copy_view(parsed("pao-de-queijo"), {})["issues"]["check"])
    assert "No weight found for Olive oil; add it if you know it" in issue_texts(view["issues"]["check"])
    # Until the lookups finish, a missing weight isn't an issue yet.
    assert not any(x.startswith("No weight") for x in issue_texts(working_copy_view(recipe, {})["issues"]["check"]))
    # A stage that stopped says so, rather than claiming nothing was found.
    stopped = issue_texts(working_copy_view(recipe, {}, lookups_state="failed")["issues"]["check"])
    assert "The lookups stopped before Olive oil got a weight" in stopped


# ---------- the stage, against recipes-dev ----------


def processed(conn: Conn, name: str = "pao-de-queijo") -> int:
    recipe_id = create_from_paste(conn, source(name), admin_id(conn))
    recipe = parsed(name)
    recipe["category"] = {"name": "Test category", "is_new": True}
    save_parsed(conn, recipe_id, recipe)
    return recipe_id


def stored_lines(conn: Conn, recipe_id: int) -> dict[str, Any]:
    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    return {line["item"]: line for g in recipe["groups"] for line in g["lines"]}


def test_a_looked_up_measure_is_stored_with_its_source(conn: Conn) -> None:
    recipe_id = processed(conn)
    milk = stored_lines(conn, recipe_id)["Whole milk"]
    measure = {"kind": "weight", "min": 214.0, "max": 214.0, "unit": "g", "unit_plural": "g"}

    assert add_looked_up_measure(conn, milk["id"], measure, "https://example.com/milk", "USDA")

    milk = stored_lines(conn, recipe_id)["Whole milk"]
    assert milk["primary"] == "volume"
    [weight] = [m for m in milk["measures"] if m["kind"] == "weight"]
    assert (weight["min"], weight["source"], weight["source_note"]) == (214, "https://example.com/milk", "USDA")


def test_a_value_the_author_wrote_is_never_replaced(conn: Conn) -> None:
    recipe_id = processed(conn)
    flour = stored_lines(conn, recipe_id)["Tapioca flour"]  # 260 g (2¼ cups), both the Author's
    before = copy.deepcopy(flour["measures"])

    for kind, unit in (("weight", "g"), ("volume", "cup")):
        measure = {"kind": kind, "min": 1.0, "max": 1.0, "unit": unit, "unit_plural": unit}
        assert not add_looked_up_measure(conn, flour["id"], measure, "https://example.com", "x")

    assert stored_lines(conn, recipe_id)["Tapioca flour"]["measures"] == before


def test_processing_then_the_lookups_run_and_the_author_values_stay(conn: Conn) -> None:
    ai = FakeAI([Answer.of(parsed("pao-de-queijo")), table_answer(), table_answer()])
    search = FakeSearch({"whole milk": 244, "olive oil": 216})
    queued: list[Any] = []
    processing = Processing(OneConnectionDatabase(conn), ai, search, submit=queued.append)
    recipe_id = processing.start(source("pao-de-queijo"), admin_id(conn))
    # The lookups are queued only once Processing is done.
    assert [s.stage for s in stages(conn, recipe_id)] == ["processing"]

    queued.pop()()

    processing_stage, lookups = stages(conn, recipe_id)
    assert (processing_stage.stage, processing_stage.state) == ("processing", "done")
    assert (lookups.stage, lookups.state, lookups.progress) == ("weight_lookups", "done", "Added 2 looked-up amounts")
    after = stored_lines(conn, recipe_id)
    milk = {m["kind"]: m for m in after["Whole milk"]["measures"]}
    assert (milk["weight"]["min"], milk["weight"]["source"]) == (214, "https://example.com/whole-milk")
    assert milk["volume"]["source"] is None and milk["volume"]["min"] == 0.875
    # The scales are worked out again, so the looked-up weight scales too.
    scaled = conn.execute(
        "select count(*) from scale_measures s join ingredient_measures m on m.id = s.measure_id"
        " where m.line_id = %s and m.kind = 'weight'",
        (int(after["Whole milk"]["id"][1:]),),
    ).fetchone()
    assert scaled is not None and scaled[0] > 0
    # Every measure the Author wrote is stored as Processing gave it, with no source.
    def values(ms: list[dict[str, Any]]) -> set[tuple[Any, ...]]:
        return {(m["kind"], m["min"], m["max"], m["unit"]) for m in ms}

    for line in lines(parsed("pao-de-queijo")).values():
        stored = after[line["item"]]["measures"]
        authors = [m for m in stored if m["source_note"] is None]
        assert values(authors) == values(line["measures"]), line["item"]
        assert all(m["source"] is None for m in authors)

    view = admin_recipe(conn, recipe_id)
    assert view is not None
    assert view["weight_lookups"]["state"] == "done"
    milk = next(x for g in view["working_copy"]["groups"] for x in g["lines"] if x["item"] == "Whole milk")
    assert milk["looked_up"][0]["note"] == "Whole milk: per cup"
    assert REVIEW_CONVERSIONS in issue_texts(view["working_copy"]["issues"]["check"])


def test_a_failed_lookups_stage_keeps_the_processing_result_and_what_it_found(
    conn: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved: list[str] = []

    def add_then_break(conn: Conn, line_id: str, *args: Any) -> bool:
        if saved:
            raise RuntimeError("bug")
        saved.append(line_id)
        return add_looked_up_measure(conn, line_id, *args)

    monkeypatch.setattr(processing_module, "add_looked_up_measure", add_then_break)
    ai = FakeAI([Answer.of(parsed("pao-de-queijo")), *[table_answer() for _ in range(4)]])  # two runs of the lookups
    search = FakeSearch({"whole milk": 244, "olive oil": 216})
    processing = Processing(OneConnectionDatabase(conn), ai, search, submit=lambda task: task())

    recipe_id = processing.start(source("pao-de-queijo"), admin_id(conn))

    processing_stage, lookups = stages(conn, recipe_id)
    assert processing_stage.state == "done"
    assert (lookups.state, lookups.error) == ("failed", LOOKUPS_FAILED)
    # The milk's weight, found and saved before the failure, is kept.
    milk = {m["kind"]: m for m in stored_lines(conn, recipe_id)["Whole milk"]["measures"]}
    assert milk["weight"]["min"] == 214
    view = admin_recipe(conn, recipe_id)
    assert view is not None and view["working_copy"]["title"] == "Pão de Queijo"
    assert view["weight_lookups"]["error"] == LOOKUPS_FAILED
    assert view["weight_lookups"]["can_retry"] is True

    # Retry runs the lookups again; the milk's weight isn't added twice.
    monkeypatch.setattr(processing_module, "add_looked_up_measure", add_looked_up_measure)
    assert processing.retry_lookups(recipe_id)
    assert stages(conn, recipe_id)[1].state == "done"
    oil = {m["kind"]: m for m in stored_lines(conn, recipe_id)["Olive oil"]["measures"]}
    assert oil["weight"]["min"] == 54
    assert not processing.retry_lookups(recipe_id)  # only a failed stage


def test_the_retry_route_retries_the_lookups(conn: Conn, tmp_path: Any) -> None:
    from fastapi.testclient import TestClient

    from recipes_api.auth import AdminAuth, Author, require_author
    from recipes_api.main import create_app

    database = OneConnectionDatabase(conn)
    recipe_id = processed(conn)
    conn.execute(
        "insert into publishing_stages (recipe_id, stage, state, error) values"
        " (%s, 'weight_lookups', 'failed', 'x')",
        (recipe_id,),
    )
    queued: list[Any] = []
    processing = Processing(database, FakeAI([]), FakeSearch(), submit=queued.append)
    app = create_app(
        web_dist=tmp_path, database=database, auth=AdminAuth(verifier=None),
        processing=processing,
    )  # fmt: skip
    app.dependency_overrides[require_author] = lambda: the_admin(conn)

    response = TestClient(app).post(f"/recipes/api/admin/recipes/{recipe_id}/stages/weight_lookups/retry")

    assert response.status_code == 202
    assert stages(conn, recipe_id)[1].state == "waiting"
    assert len(queued) == 1


def test_a_retried_processing_queues_the_lookups_again(conn: Conn) -> None:
    lookups = [table_answer(), table_answer()]
    ai = FakeAI([Answer.of(parsed("pao-de-queijo")), *lookups, Answer.of(parsed("pao-de-queijo")), *lookups])
    search = FakeSearch({"whole milk": 244, "olive oil": 216})
    processing = Processing(OneConnectionDatabase(conn), ai, search, submit=lambda task: task())
    recipe_id = processing.start(source("pao-de-queijo"), admin_id(conn))
    conn.execute(
        "update publishing_stages set state = 'failed', error = 'x' where recipe_id = %s", (recipe_id,)
    )

    assert processing.retry(recipe_id)

    assert [(s.stage, s.state) for s in stages(conn, recipe_id)] == [
        ("processing", "done"),
        ("weight_lookups", "done"),
    ]


def test_the_table_prompt_counts_salt_as_more_specific_but_not_brand_or_vitamins() -> None:
    # The Author's rule: unsalted butter takes USDA's "Butter, without salt" over King Arthur's
    # "Butter", as whole milk takes "Milk, whole, 3.25% milkfat" over "Milk".
    from recipes_api.weight_lookups import TABLES_SYSTEM

    assert '"Butter, without salt" rather than King Arthur\'s "Butter"' in TABLES_SYSTEM
    assert "brand and added vitamins don't make a row more specific" in TABLES_SYSTEM
    assert "salt, brand and enrichment" not in TABLES_SYSTEM


def test_a_chart_volume_with_an_unclosed_parenthesis_shows_without_it() -> None:
    # The chart's Butter row reads "8 tablespoons (1/2" (the page split "(1/2 cup)").
    from recipes_api.weight_lookups import chart_row

    row = chart_row({"item": "Butter", "volume": "8 tablespoons (1/2", "ounces": "4", "grams": "113"})
    assert row is not None
    assert row.volume == "8 tablespoons"
    assert row.grams_per_cup == 226
