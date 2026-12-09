"""Estimates for what a pasted Recipe leaves out: the call, its Check items, and the edits that
accept or change them."""

from typing import Any

from fakes import Answer, FakeAI, parsed

from recipes_api.ai import AIError
from recipes_api.edits import ReviewError, apply_edit
from recipes_api.estimates import SYSTEM_PROMPT, estimate_missing, needed
from recipes_api.parse_checks import review_issues
from recipes_api.progress import ProgressBatcher
from recipes_api.recipe_model import Recipe, normalize

from test_edits import LISTS

GOOD = {
    "yield": {"estimate": True, "quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces",
              "basis": "8x8 pan cut 4 x 4"},
    "total_minutes": {"estimate": True, "minutes": 150, "basis": "prep 30 min + bake 30 min + cool 90 min"},
    "active_minutes": {"estimate": True, "minutes": 30, "basis": "melting and mixing"},
    "pan_size": {"estimate": True, "size": "8x8", "basis": "about 4 cups of batter"},
}  # fmt: skip


def run(answer: dict[str, Any] | AIError) -> tuple[dict[str, Any], FakeAI]:
    canned = Answer(error=answer) if isinstance(answer, AIError) else Answer.of(answer)
    ai = FakeAI([], estimates=[canned])
    recipe, _calls = estimate_missing(ai, "pasted brownie", parsed("brownie"), ProgressBatcher(lambda _t: None))
    return dict(recipe), ai


def estimated() -> Recipe:
    return normalize(run(GOOD)[0], LISTS)


def test_only_what_the_recipe_leaves_blank_is_asked_for() -> None:
    brownie = parsed("brownie")
    assert needed(brownie) == ["yield", "total_time", "active_time", "pan_size"]
    full = {**brownie, "total_minutes": 60, "active_minutes": 20,
            "yield": {"quantity": 9, "unit": "bar", "unit_plural": "bars", "kind": "pieces"}}  # fmt: skip
    full["equipment"] = [{**e, "size": "8x8"} if e["id"] == "e1" else e for e in brownie["equipment"]]
    assert needed(full) == []
    ai = FakeAI([])
    assert estimate_missing(ai, "", full, ProgressBatcher(lambda _t: None)) == (full, [])
    assert ai.calls == []


def test_the_estimates_fill_the_blanks_and_are_named_with_their_basis() -> None:
    recipe, ai = run(GOOD)
    assert ai.calls[0].system == SYSTEM_PROMPT
    assert '"8x8", "9x9"' in ai.calls[0].user  # the square pan's sizes
    assert recipe["yield"] == {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}
    assert "yield" not in recipe["missing"]
    assert (recipe["total_minutes"], recipe["active_minutes"]) == (150, 30)
    assert next(e for e in recipe["equipment"] if e["id"] == "e1")["size"] == "8x8"
    assert recipe["estimates"] == {
        "yield": "8x8 pan cut 4 x 4",
        "total_time": "prep 30 min + bake 30 min + cool 90 min",
        "active_time": "melting and mixing",
        "pan_size": "about 4 cups of batter",
    }


def test_an_unusable_estimate_leaves_its_blank() -> None:
    answer = {
        **GOOD,
        "yield": {**GOOD["yield"], "estimate": False},
        "active_minutes": {**GOOD["active_minutes"], "minutes": 200},  # longer than the total
        "pan_size": {**GOOD["pan_size"], "size": "10x10"},  # not a square pan's size
    }
    recipe, _ = run(answer)
    assert recipe["yield"]["quantity"] == 0 and "yield" in recipe["missing"]
    assert recipe.get("total_minutes") is None and recipe.get("active_minutes") is None
    assert next(e for e in recipe["equipment"] if e["id"] == "e1")["size"] == ""
    assert "estimates" not in recipe


def test_a_failed_call_keeps_the_recipe_as_it_was() -> None:
    recipe, _ = run(AIError("down"))
    assert recipe == parsed("brownie")


def test_each_estimate_is_a_check_item_in_place_of_a_must_fix() -> None:
    issues = review_issues(estimated())
    must = [i.text for i in issues if i.tier == "must_fix"]
    assert not any(t in must for t in ("Missing yield", "Missing total time", "Missing active time"))
    assert not any("has no size" in t for t in must)
    checks = [(i.text, i.target, i.actions, i.name) for i in issues if i.tier == "check" and i.name]
    assert checks == [
        ("Estimated yield: 16 brownies (8x8 pan cut 4 x 4). Check it, or change it.",
         {"field": "yield"}, ("accept",), "yield"),
        ("Estimated total time: 2 hr 30 min (prep 30 min + bake 30 min + cool 90 min). Check it, or change it.",
         {"field": "total_time"}, ("accept",), "total_time"),
        ("Estimated active time: 30 min (melting and mixing). Check it, or change it.",
         {"field": "active_time"}, ("accept",), "active_time"),
        ("Estimated Base pan size: 8x8 square pan (about 4 cups of batter). Check it, or change it.",
         {"field": "equipment", "id": "e1"}, ("accept",), "pan_size"),
    ]  # fmt: skip


def test_accept_keeps_an_estimate_and_ends_its_check_item() -> None:
    after = apply_edit(estimated(), {}, {"op": "accept_estimate", "field": "yield"}, LISTS)
    assert "yield" not in after["estimates"] and after["yield"]["quantity"] == 16
    try:
        apply_edit(after, {}, {"op": "accept_estimate", "field": "yield"}, LISTS)
    except ReviewError as exc:
        assert exc.status == 409
    else:
        raise AssertionError("accepted twice")


def test_changing_an_estimated_value_makes_it_the_authors() -> None:
    recipe = estimated()
    times = apply_edit(recipe, {}, {"op": "basics", "total_minutes": 120}, LISTS)
    assert set(times["estimates"]) == {"yield", "active_time", "pan_size"}
    resized = apply_edit(recipe, {}, {"op": "resize_equipment", "id": "e1", "size": "9x9"}, LISTS)
    assert "pan_size" not in resized["estimates"]
    # Saving a value unchanged keeps the estimate to check.
    same = apply_edit(recipe, {}, {"op": "basics", "active_minutes": 30}, LISTS)
    assert "active_time" in same["estimates"]
    cleared = apply_edit(recipe, {}, {"op": "basics", "yield": None}, LISTS)
    assert "yield" not in cleared["estimates"]
    assert "Missing yield" in [i.text for i in review_issues(cleared)]
