"""The Expert eval (#67): the app's own Expert writer on the Author's recipes, a blind review
page, and the Author's ratings unblinded."""

import json
import re
from pathlib import Path
from typing import Any

from fakes import Answer, FakeAI, parsed

from evals.expert_eval import CRITERIA, prompt_version, review_page, run, score
from recipes_api.revision_prompt import EXPERT_SYSTEM


def expert_answer(name: str) -> Answer:
    """An Expert answer that keeps the Hobbyist Method as it is: it passes every check."""
    return Answer.of({"method": parsed(name)["method"]})


def test_each_model_writes_expert_for_each_recipe_with_the_apps_own_prompt(tmp_path: Path) -> None:
    # Jobs run in parallel: two copies of one recipe, so the order answers are taken in doesn't matter.
    sonnet = FakeAI([expert_answer("nankhatai"), expert_answer("nankhatai")])
    haiku = FakeAI([expert_answer("nankhatai"), expert_answer("nankhatai")])
    recipes = {"cookies": parsed("nankhatai"), "nankhatai": parsed("nankhatai")}

    lines = run({"sonnet": sonnet, "haiku": haiku}, recipes, tmp_path)

    assert sorted(p.name for p in tmp_path.glob("*.json")) == [
        "cookies--haiku.json", "cookies--sonnet.json", "nankhatai--haiku.json", "nankhatai--sonnet.json",
    ]  # fmt: skip
    assert len(lines) == 4
    assert {c.system for c in [*sonnet.calls, *haiku.calls]} == {EXPERT_SYSTEM}
    saved = json.loads((tmp_path / "nankhatai--sonnet.json").read_text())
    assert saved["model"] == "sonnet" and saved["recipe"] == "nankhatai"
    assert saved["method"] == parsed("nankhatai")["method"]
    assert saved["failed_checks"] == []
    assert saved["version"] == prompt_version()


def test_outputs_already_written_are_not_asked_for_again(tmp_path: Path) -> None:
    recipes = {"nankhatai": parsed("nankhatai")}
    run({"sonnet": FakeAI([expert_answer("nankhatai")])}, recipes, tmp_path)
    again = FakeAI([])

    run({"sonnet": again}, recipes, tmp_path)

    assert again.calls == []


def test_a_failed_output_is_reported_and_not_saved(tmp_path: Path) -> None:
    refused = FakeAI([Answer(text="{}", stop_reason="refusal")] * 2)  # the answer and its retry

    [line] = run({"haiku": refused}, {"nankhatai": parsed("nankhatai")}, tmp_path)

    assert line == "nankhatai / haiku: FAILED The AI declined to rewrite these steps."
    assert list(tmp_path.glob("*.json")) == []


def test_the_prompt_version_changes_with_the_expert_prompt() -> None:
    assert re.fullmatch(r"expert-[0-9a-f]{6}", prompt_version())
    assert prompt_version("another prompt") != prompt_version()


def outputs(names: list[str], models: list[str]) -> list[dict[str, Any]]:
    return [
        {"recipe": n, "model": m, "method": parsed(n)["method"], "failed_checks": [], "version": "expert-abc123"}
        for n in names
        for m in models
    ]


def test_the_review_page_hides_which_model_wrote_each_output() -> None:
    recipes = {"brownie": parsed("brownie"), "nankhatai": parsed("nankhatai")}

    page, key = review_page(recipes, outputs(list(recipes), ["sonnet", "haiku"]), "expert-abc123")

    assert sorted(key) == ["brownie:A", "brownie:B", "nankhatai:A", "nankhatai:B"]
    assert {key["brownie:A"], key["brownie:B"]} == {"sonnet", "haiku"}
    assert "sonnet" not in page.lower() and "haiku" not in page.lower()
    for c, _ in CRITERIA:
        assert page.count(f'name="{c}"') == 4
    assert page.count("<select name=overall>") == 4
    # References render as the words a Reader sees, never as placeholders.
    assert not re.search(r"\{r\d+\}", page)
    assert "Your Hobbyist version" in page


def test_the_blind_order_is_fixed_for_a_version_and_differs_between_recipes() -> None:
    names = ["brownie", "nankhatai", "gajar-ka-halwa", "pecan-sticky-buns", "pao-de-queijo"]
    recipes = {n: parsed(n) for n in names}
    runs = outputs(names, ["sonnet", "haiku"])

    _, first = review_page(recipes, runs, "expert-abc123")
    _, again = review_page(recipes, list(reversed(runs)), "expert-abc123")

    assert first == again
    assert len({first[f"{n}:A"] for n in names}) == 2  # not always the same model first


def test_failed_checks_are_shown_on_the_card() -> None:
    runs = outputs(["brownie"], ["sonnet"])
    runs[0]["failed_checks"] = ["placeholders_changed"]

    page, _ = review_page({"brownie": parsed("brownie")}, runs, "expert-abc123")

    assert "Automatic checks failed: placeholders_changed" in page


def test_score_unblinds_the_ratings_into_averages_per_model() -> None:
    key = {"brownie:A": "sonnet", "brownie:B": "haiku", "nankhatai:A": "haiku", "nankhatai:B": "sonnet"}
    yes = {c: True for c, _ in CRITERIA}
    ratings = {
        "brownie:A": {**yes, "overall": "5", "note": ""},
        "brownie:B": {**yes, "terse": False, "overall": "3", "note": ""},
        "nankhatai:A": {**yes, "keeps": False, "overall": "2", "note": ""},
        "nankhatai:B": {**yes, "overall": "", "note": "not rated yet"},
    }

    result = score(ratings, key)

    assert result["sonnet"] == {"rated": 1, "overall": 5.0, **{c: 1.0 for c, _ in CRITERIA}}
    assert result["haiku"]["rated"] == 2
    assert result["haiku"]["overall"] == 2.5
    assert result["haiku"]["keeps"] == 0.5 and result["haiku"]["terse"] == 0.5
