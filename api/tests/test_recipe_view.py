"""How the Admin area's draft view formats stored numbers (FastAPI formats, the browser shows)."""

from typing import Any

import pytest
from fakes import issue_texts, parsed

from recipes_api.parse_checks import Issue
from recipes_api.recipe_view import (
    amount_text,
    duration_text,
    fraction_text,
    line_amount,
    reference_labels,
    render_text,
    temperature_text,
    working_copy_view,
)


def ref(**fields: Any) -> dict[str, Any]:
    return {"id": "r1", "kind": "", "target": "", "fraction": 0, "min": 0, "max": 0, "unit": "", "convection": 0, **fields}


@pytest.mark.parametrize(
    ("value", "text"),
    [(1, "1"), (1.5, "1½"), (0.6667, "⅔"), (2.25, "2¼"), (0.125, "⅛"), (0.333, "⅓"), (7.3, "7.3"), (2.999, "3")],
)
def test_fractions(value: float, text: str) -> None:
    assert fraction_text(value) == text


def test_temperatures_show_celsius_rounded_for_the_oven() -> None:
    assert temperature_text(ref(min=375, max=375, unit="F")) == "375°F (190°C)"
    assert temperature_text(ref(min=375, max=375, unit="F", convection=360)) == (
        "375°F (190°C), or 360°F (180°C) with convection"
    )
    assert temperature_text(ref(min=95, max=115, unit="F")) == "95–115°F (35–46°C)"


def test_durations() -> None:
    assert duration_text(1, 2) == "1–2 minutes"
    assert duration_text(1, 1) == "1 minute"
    assert duration_text(27, 30) == "27–30 minutes"
    assert duration_text(90, 90) == "1½ hours"
    assert duration_text(60, 60) == "1 hour"
    assert duration_text(70, 80) == "1 hr 10 min–1 hr 20 min"


def test_durations_under_a_minute_read_in_seconds() -> None:
    assert duration_text(20 / 60, 0.5) == "20–30 seconds"
    assert duration_text(0.75, 0.75) == "45 seconds"
    assert duration_text(0.5, 1) == "30–60 seconds"
    assert duration_text(1 / 60, 1 / 60) == "1 second"
    # A range past a minute stays in minutes.
    assert duration_text(0.5, 2) == "½–2 minutes"


def test_amounts() -> None:
    assert amount_text(ref(min=1, max=2, unit="cup")) == "1–2 cups"
    assert amount_text(ref(min=2, max=2, unit="tbsp")) == "2 tbsp"
    assert amount_text(ref(min=50, max=50, unit="%")) == "50%"
    assert amount_text(ref(min=9, max=9, unit="")) == "9"


def test_line_amounts_show_the_primary_measure_first() -> None:
    lines = {line["item"]: line for g in parsed("pao-de-queijo")["groups"] for line in g["lines"]}
    assert line_amount(lines["Tapioca flour"]) == "260 g (2¼ cups)"
    assert line_amount(lines["Whole milk"]) == "⅞ cup"
    assert line_amount(lines["Egg"]) == "1½ large"
    assert line_amount(lines["Egg"], 0.5) == "¾ large"


def test_an_amount_under_a_tablespoon_shows_no_grams() -> None:
    lines = {line["item"]: line for g in parsed("nankhatai")["groups"] for line in g["lines"]}
    # The Author wrote "½ tsp (2.5 g)": the Admin area shows the teaspoon only.
    assert line_amount(lines["Baking powder"]) == "½ tsp"
    flour = {
        "primary": "weight",
        "no_measure_phrase": "",
        "measures": [
            {"kind": "weight", "min": 12, "max": 12, "unit": "g", "unit_plural": "g"},
            {"kind": "volume", "min": 1, "max": 1, "unit": "tbsp", "unit_plural": "tbsp"},
        ],
    }
    assert line_amount(flour) == "12 g (1 tbsp)"
    # Part of the line: half of it is ½ tbsp, so no grams.
    assert line_amount(flour, 0.5) == "½ tbsp"


def test_references_render_as_labels() -> None:
    recipe = parsed("pao-de-queijo")
    labels = reference_labels(recipe)
    assert render_text(recipe["method"][0]["text"], labels) == "Preheat oven to 400°F (200°C)."
    kinds = {v["kind"] for v in labels.values()}
    assert {"ingredient", "equipment", "temperature", "duration", "fixed_amount"} <= kinds


def test_the_view_lists_the_review_issues_with_placeholders_rendered() -> None:
    recipe = parsed("nankhatai")
    recipe["active_minutes"], recipe["total_minutes"] = 30, 45
    view = working_copy_view(recipe, {"stray_digits": ["step 3: Bake 20 minutes"]})
    assert view["issues"]["must_fix"] == []
    assert view["times"] == {
        "active": {"minutes": 30, "text": "30 minutes"},
        "total": {"minutes": 45, "text": "45 minutes"},
    }
    assert view["issues"]["fyi"] == []
    proposed = (
        "No pan was named, so Processing proposed the half sheet pan 13x18 and added"
        " “on the half sheet pan” to a Step"
    )
    by_text = {x["text"]: x for x in view["issues"]["check"]}
    step = next(n for n, s in enumerate(recipe["method"], 1) if recipe["base_pan"]["added_words"] in s["text"])
    assert by_text[proposed]["target"] == {"field": "step", "number": step}
    assert by_text["Stray digits: step 3: Bake 20 minutes"] == {
        "text": "Stray digits: step 3: Bake 20 minutes",
        "target": {"field": "step", "number": 3},
        "actions": [],
        "name": "",
    }


def test_a_failing_check_links_to_the_line_or_step_it_names() -> None:
    recipe = parsed("brownie")
    egg = next(line for g in recipe["groups"] for line in g["lines"] if line["item"] == "Egg")
    view = working_copy_view(
        recipe,
        {
            "bad_measures": [f"{egg['item']}: 0–0 g"],
            "unused_references": ["r5"],
            # A note that mentions a step is still the line's note.
            "stray_digits": ["Egg prep note: beat before step 2"],
            "blank_text": [f"line {egg['id']} item", "title"],
            "pan_size_not_standard": ["square pan '7x7'"],
        },
    )
    targets = {x["text"]: x["target"] for tier in view["issues"].values() for x in tier}
    # A finding that leaves the Recipe unrenderable blocks Publish; the rest ask for a look.
    assert issue_texts(view["issues"]["must_fix"])[-3:] == [
        f"Bad measures: {egg['item']}: 0–0 g",
        f"Blank text: line {egg['id']} item",
        "Blank text: title",
    ]
    egg_line = {"field": "line", "id": egg["id"]}
    assert targets[f"Bad measures: {egg['item']}: 0–0 g"] == egg_line
    assert targets["Unused references: r5"] == {"field": "steps"}
    assert targets["Stray digits: Egg prep note: beat before step 2"] == egg_line
    assert targets[f"Blank text: line {egg['id']} item"] == egg_line
    assert targets["Blank text: title"] == {"field": "basics"}
    pan = next(e for e in recipe["equipment"] if e["name"] == "square pan")
    assert targets["Pan size not standard: square pan '7x7'"] == {"field": "equipment", "id": pan["id"]}


def test_revision_issues_join_the_panel_in_their_tier() -> None:
    # The Revisions slice adds its own items (a check still failing after the retry, a stale
    # Revision): the panel takes them as they come.
    view = working_copy_view(
        parsed("nankhatai"),
        {},
        extra=[
            Issue("check", "Beginner check still failing after the retry: stray digits", {"field": "revisions"}),
            Issue("fyi", "The Expert Revision is stale: step 2 changed since it was written", {"field": "revisions"}),
        ],
    )
    assert issue_texts(view["issues"]["fyi"]) == ["The Expert Revision is stale: step 2 changed since it was written"]
    assert "Beginner check still failing after the retry: stray digits" in issue_texts(view["issues"]["check"])
    [pan] = [e for e in view["equipment"] if e["is_base_pan"]]
    assert pan["proposed"] is True
    assert view["yield"] == "12 servings"
