"""The brownie as a Version's content (`publish.snapshot`'s shape), for the chat's tests.

Its ids are like row ids (not 1..n), as a published Recipe's are: lines i41 to i52, groups g11
to g15, Equipment e21 to e25 (the square pan, e21, is the Base pan). Both Revisions are there:
Beginner has its own duration Reference r27 and one more Sub-step than Hobbyist ("5.2"), and
Expert has one Step fewer (no "12"). Every Scale is computed as Publish stores it.
"""

import json
from dataclasses import asdict
from typing import Any

from recipes_api.chat_edits import Copy, new_copy
from recipes_api.publish import _plain
from recipes_api.revision_store import hobbyist_hash
from recipes_api.scaling import FACTORS, Overrides, scale_recipe
from fakes import brownie_revision, parsed

LINE = {
    "water": "i41",
    "espresso": "i42",
    "coconut_oil": "i43",
    "chocolate": "i44",
    "cocoa": "i45",
    "sugar": "i46",
    "egg": "i47",
    "date_syrup": "i48",
    "vanilla": "i49",
    "flour": "i50",
    "salt": "i51",
    "chips": "i52",
}
GROUP = {"espresso": "g11", "ganache": "g12", "wet": "g13", "dry": "g14", "add_ins": "g15"}
EQUIPMENT = {"pan": "e21", "parchment": "e22", "thermometer": "e23", "sieve": "e24", "rack": "e25"}
SPARE_LINES = ["i53", "i54", "i55", "i56", "i57"]
SPARE_EQUIPMENT = ["e26", "e27", "e28"]
# References the tests name.
REF = {
    "pan": "r4",
    "chocolate": "r7",
    "coconut_oil": "r8",
    "melt_time": "r10",
    "melt_temperature": "r11",
    "sieve": "r16",
    "flour": "r17",
    "oven": "r19",
    "bake": "r25",
    "beginner_wait": "r27",
}


def _renamed(value: Any, names: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {k: _renamed(v, names) for k, v in value.items()}
    if isinstance(value, list):
        return [_renamed(v, names) for v in value]
    if isinstance(value, str):
        return names.get(value, value)
    return value


def recipe() -> dict[str, Any]:
    """The Hobbyist Recipe as a Version keeps it, with row-like ids."""
    raw = parsed("brownie")
    names = {f"i{n}": f"i{40 + n}" for n in range(1, 13)}
    names |= {f"g{n}": f"g{10 + n}" for n in range(1, 6)}
    names |= {f"e{n}": f"e{20 + n}" for n in range(1, 6)}
    out: dict[str, Any] = _renamed(raw, names)
    out.pop("unused_lines", None)
    for item in out["equipment"]:
        item["type"] = "shaped_pan" if item["id"] == EQUIPMENT["pan"] else "other"
        item["new"] = False
    out["equipment"][0]["size"] = "8x8"
    out["yield"] = {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}
    out["active_minutes"], out["total_minutes"] = 65, 65
    return out


def beginner_method() -> list[dict[str, Any]]:
    method = brownie_revision()
    method[4]["substeps"].append("Whisk the {r15} for {r27} so it is even.")
    return method


def expert_method() -> list[dict[str, Any]]:
    method = json.loads(json.dumps(parsed("brownie")["method"]))
    last = method.pop()
    method[-1]["text"] = f"{method[-1]['text']} {last['text']}"
    return list(method)


def version_content() -> dict[str, Any]:
    hobbyist = recipe()
    digest = hobbyist_hash(hobbyist["method"])
    wait = {
        "id": REF["beginner_wait"],
        "kind": "duration",
        "target": "",
        "fraction": 0.0,
        "min": 1.0,
        "max": 1.0,
        "unit": "min",
        "convection": 0.0,
    }
    return {
        "recipe": hobbyist,
        "category_id": None,
        "revisions": {
            "beginner": {"method": beginner_method(), "hobbyist_hash": digest, "new_refs": [wait], "sources": []},
            "expert": {"method": expert_method(), "hobbyist_hash": digest, "new_refs": [], "sources": []},
        },
        "scales": _plain({f: asdict(scale_recipe(hobbyist, f)) for f in FACTORS}),
        "overrides": _plain({f: asdict(Overrides()) for f in FACTORS if f != 1}),
        "photo": None,
    }


# The Hobbyist Method's Technique spans, as the pass would store them (techniques.py).
SPANS: list[dict[str, Any]] = [
    {
        "id": "t1",
        "name": "melt chocolate over a water bath",
        "how": "A heat-proof bowl sits over a saucepan of heating water on the stove.",
        "places": ["3", "3.1", "3.2", "3.3", "3.4", "3.5"],
        "relies_on": [
            {"tool": "heat-proof bowl", "job": "sits over the simmering water"},
            {"tool": "saucepan", "job": "holds the simmering water"},
            {"tool": "stove", "job": "heats the water"},
        ],
    },
    {
        "id": "t2",
        "name": "sift the flour",
        "how": "The flour is sifted into the bowl.",
        "places": ["5.1"],
        "relies_on": [{"tool": "sieve", "job": "sifts the flour into the bowl"}],
    },
]


# SPANS as the chat reads them (`techniques.spans_at`): places are whole Steps. SPANS are stored
# as labelled before by Sub-step, so every chat test reads them through the normalization.
WHOLE_SPANS: list[dict[str, Any]] = [{**SPANS[0], "places": ["3"]}, {**SPANS[1], "places": ["5"]}]


def with_spans(content: dict[str, Any], spans: list[dict[str, Any]] | None = None, level: str = "hobbyist") -> dict[str, Any]:
    """The Version with Technique spans stored for `level`'s Method (the brownie's by default)."""
    from recipes_api.techniques import level_method, method_hash

    entry = {"method_hash": method_hash(level_method(content, level)), "model": "test", "effort": "low", "spans": SPANS if spans is None else spans}
    return {**content, "techniques": {**content.get("techniques", {}), level: entry}}


def ready_copy() -> Copy:
    """A chat's copy of the brownie before any edit."""
    return new_copy(version_content())
