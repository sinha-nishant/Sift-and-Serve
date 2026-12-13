"""The Technique eval's scoring (evals/technique_eval.py), offline: tool recall reads each
`relies_on` entry's `tool` (jobs aren't scored), and runs from before jobs still score."""

from typing import Any

from evals.technique_eval import gold, score_run, tools_of, tools_text

WATER_BATH_PLACES = ["3", "3.1", "3.2", "3.3", "3.4", "3.5"]


def span(relies_on: list[Any]) -> dict[str, Any]:
    return {"id": "t1", "name": "melt over a water bath", "how": "", "places": WATER_BATH_PLACES, "relies_on": relies_on}


def test_tools_are_read_by_name_in_either_shape() -> None:
    assert tools_of(span([{"tool": "saucepan", "job": "holds the water"}, "stove"])) == ["saucepan", "stove"]
    assert tools_text(span([{"tool": "saucepan", "job": "holds the water"}, {"tool": "stove", "job": ""}])) == "saucepan (holds the water), stove"


def test_tool_recall_counts_the_tools_and_not_their_jobs() -> None:
    techs = gold()["brownie"]["techniques"]
    named = [{"tool": "saucepan", "job": "anything"}, {"tool": "heat-proof bowl", "job": "x"}, {"tool": "stove", "job": "y"}]
    with_jobs = score_run([span(named)], techs)
    plain = score_run([span(["saucepan", "heat-proof bowl", "stove"])], techs)
    assert with_jobs["tool_hit"] == plain["tool_hit"] and with_jobs["tool_hit"] >= 3
    assert with_jobs["per_tech"]["t1"]["missing_tools"] == plain["per_tech"]["t1"]["missing_tools"]
