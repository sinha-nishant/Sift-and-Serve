"""Estimates for what a pasted Recipe leaves out: the yield, the total and active times, and
the Base pan's size. One Haiku call after Processing, made only when one of them is blank.

Each value it fills in is named in the Recipe's `estimates` (field → the basis the model gave,
"bake 30 min + cool 1 hr"), and stays a Check item in Review until the Author accepts it or
changes the value (`edits.py`); without an estimate the blank stays a Must fix. The call is
never fatal: when it fails, or its answer can't be used, the fields stay blank.

Fields: "yield", "total_time", "active_time", "pan_size" (the Base pan's size).
"""

import copy
import json
import logging
from typing import Any

from recipes_api import ai_usage
from recipes_api.ai import AIClient, AIError, AIResult
from recipes_api.parse_checks import ParsedRecipe, shape_errors
from recipes_api.parse_prompt import COUNTED, PAN_SIZES, POTS, YIELD_KINDS, _B, _N, _S, _enum, _obj
from recipes_api.progress import ProgressBatcher
from recipes_api.recipe_model import ESTIMATE_FIELDS as ESTIMATE_FIELDS
from recipes_api.recipe_model import has_yield

logger = logging.getLogger("uvicorn.error")

MINUTES_KEY = {"total_time": "total_minutes", "active_time": "active_minutes"}
PROGRESS_LABEL = "Estimating what the recipe leaves out…"

SYSTEM_PROMPT = """You estimate details a baking or cooking recipe leaves out, for a recipe site. The Author reviews every estimate, so give your best single estimate from the recipe itself: its amounts, pan, steps and stated times. Never invent a value the recipe states otherwise.

Only the fields you are asked for appear in the answer. For each: estimate true with a value, or false (and zero or "" values) only when the recipe gives nothing to go on. basis: a few words on how you got it ("9x13 pan cut 4 x 6", "prep 20 min + rise 1 hr + bake 35 min").

- yield: what the recipe makes. quantity, unit (singular), unit_plural, kind: "pieces" (24 cookies, 16 brownies), "servings" (unit "serving"), "amount" (2 cups), "whole_items" (1 loaf, 1 cake). The unit names the thing made ("brownie", "cookie", "roll"), never just "piece". Bars and brownies baked in a pan are pieces, cut from the pan's size.
- total_minutes: from starting the recipe to taking the finished bake out of the oven or off the heat, including every wait before that the steps name or need: rising, chilling, baking, and cooling a component before it is used. Never count the final cooling or setting after it is done. Stated times count as given; add realistic times for steps without one.
- active_minutes: the hands-on part: measuring, mixing, shaping, stovetop work. Never more than total_minutes.
- pan_size: the Base pan's size, from the batch's volume and the bake time. Use one of the sizes given for that pan when there are any."""


def needed(recipe: ParsedRecipe) -> list[str]:
    """The fields Processing's result leaves blank, that an estimate could fill."""
    out = []
    if not has_yield(recipe["yield"]):
        out.append("yield")
    for field, key in MINUTES_KEY.items():
        if not recipe.get(key):
            out.append(field)
    if (pan := base_pan(recipe)) is not None and not pan["size"] and pan["name"] not in POTS:
        out.append("pan_size")
    return out


def base_pan(recipe: ParsedRecipe) -> dict[str, Any] | None:
    pan_id = recipe["base_pan"]["equipment_id"]
    return next((e for e in recipe["equipment"] if e["id"] == pan_id), None)


def pan_sizes(name: str) -> list[str]:
    return PAN_SIZES.get(name, [])


def schema(fields: list[str]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    if "yield" in fields:
        props["yield"] = _obj(
            {"estimate": _B, "quantity": _N, "unit": _S, "unit_plural": _S, "kind": _enum(*YIELD_KINDS), "basis": _S}
        )
    for field, key in MINUTES_KEY.items():
        if field in fields:
            props[key] = _obj({"estimate": _B, "minutes": _N, "basis": _S})
    if "pan_size" in fields:
        props["pan_size"] = _obj({"estimate": _B, "size": _S, "basis": _S})
    return _obj(props)


def user_message(source: str, recipe: ParsedRecipe, fields: list[str]) -> str:
    asked = []
    if "yield" in fields:
        asked.append("yield")
    asked += [MINUTES_KEY[f] for f in ("total_time", "active_time") if f in fields]
    if "pan_size" in fields and (pan := base_pan(recipe)) is not None:
        sizes = pan_sizes(pan["name"])
        if pan["name"] in COUNTED:
            options = 'its number of cups, like "12 cups"'
        elif sizes:
            options = "one of " + ", ".join(f'"{s}"' for s in sizes)
        else:
            options = 'a size like "10 inch"'
        asked.append(f"pan_size (the {pan['name']}: {options})")
    return f"Estimate: {'; '.join(asked)}.\n\nThe recipe as pasted:\n\n{source}"


def apply(recipe: ParsedRecipe, answer: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    """`recipe` with the usable estimates in `answer` filled in and named in `estimates`."""
    out: dict[str, Any] = copy.deepcopy(dict(recipe))
    estimates: dict[str, str] = dict(out.get("estimates") or {})
    y = answer.get("yield")
    if "yield" in fields and y and y["estimate"] and y["quantity"] > 0 and y["unit"].strip():
        out["yield"] = {
            "quantity": y["quantity"],
            "unit": y["unit"].strip(),
            "unit_plural": (y["unit_plural"] or y["unit"]).strip(),
            "kind": y["kind"],
        }
        out["missing"] = [m for m in out.get("missing", []) if m.strip().lower() != "yield"]
        estimates["yield"] = y["basis"].strip()
    for field, key in MINUTES_KEY.items():
        t = answer.get(key)
        if field in fields and t and t["estimate"] and t["minutes"] > 0:
            out[key] = round(t["minutes"])
            estimates[field] = t["basis"].strip()
    total, active = out.get("total_minutes"), out.get("active_minutes")
    if total and active and active > total:
        # A contradiction is no estimate: the one estimated (or both) stays blank.
        for field, key in MINUTES_KEY.items():
            if field in estimates:
                out[key] = None
                del estimates[field]
    p = answer.get("pan_size")
    pan = base_pan(out)
    if "pan_size" in fields and p and p["estimate"] and pan is not None:
        size = p["size"].strip()
        sizes = pan_sizes(pan["name"])
        if size and (not sizes or size in sizes):
            pan["size"] = size
            estimates["pan_size"] = p["basis"].strip()
    if estimates:
        out["estimates"] = estimates
    return out


def estimate_missing(
    ai: AIClient, source: str, recipe: ParsedRecipe, progress: ProgressBatcher
) -> tuple[ParsedRecipe, list[AIResult]]:
    """`recipe` with its blank yield, times and Base pan size estimated where the model can,
    and the calls made. Never raises for the model's sake: a failure keeps `recipe` as it is."""
    fields = needed(recipe)
    if not fields:
        return recipe, []
    # Shown while it runs; afterwards Processing's own last progress (its counts) comes back.
    shown = progress.text
    progress.start_attempt(PROGRESS_LABEL)
    the_schema = schema(fields)
    try:
        with ai_usage.scope(kind="processing.estimates"):
            result = ai.stream_json(
                system=SYSTEM_PROMPT,
                user=user_message(source, recipe, fields),
                schema=the_schema,
                on_thinking=progress.thinking,
                on_text=lambda _delta: None,
                on_retry=progress.retrying,
            )
    except AIError as exc:
        logger.warning("Estimates call failed (%s); the fields stay blank", exc.message)
        progress.start_attempt(shown)
        return recipe, []
    progress.start_attempt(shown)
    logger.info("Estimates call: %s, about $%.4f, stop_reason %s", ", ".join(fields), result.cost, result.stop_reason)
    try:
        answer = json.loads(result.text)
    except json.JSONDecodeError:
        answer = None
    if result.stop_reason != "end_turn" or not isinstance(answer, dict) or shape_errors(answer, the_schema):
        logger.warning("Estimates answer unusable; the fields stay blank")
        return recipe, [result]
    return apply(recipe, answer, fields), [result]
