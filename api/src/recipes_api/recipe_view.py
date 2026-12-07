"""What the Admin area shows of a draft: the Working copy as JSON, with every number formatted
by FastAPI (spec §3: nothing is computed in the browser; °C comes from the stored °F here).

References are sent as labels keyed by placeholder ("r3" → "kosher salt"); the browser swaps
each `{rN}` in Step and note text for its label, shown as a chip.
"""

from datetime import datetime
from fractions import Fraction
from typing import Any

from recipes_api.ai import BUDGET_REACHED, GATEWAY_BILLING_URL
from recipes_api.parse_checks import PLACEHOLDER, ParsedRecipe, review_issues
from recipes_api.recipes import get_recipe
from recipes_api.working_copy import PROCESSING, Conn, Stage, load_parsed, stages

# Processing takes about 40–80 s (spec §4.1); the page shows this as its estimate.
PROCESSING_ESTIMATE_SECONDS = 60

_NICE = {
    Fraction(1, 8): "⅛",
    Fraction(1, 4): "¼",
    Fraction(1, 3): "⅓",
    Fraction(3, 8): "⅜",
    Fraction(1, 2): "½",
    Fraction(5, 8): "⅝",
    Fraction(2, 3): "⅔",
    Fraction(3, 4): "¾",
    Fraction(7, 8): "⅞",
}


def fraction_text(value: float) -> str:
    """1.5 → "1½", 0.6667 → "⅔", 2.25 → "2¼"; anything else to two decimals at most."""
    whole = int(value)
    rest = value - whole
    if abs(rest) < 0.02:
        return str(whole)
    if rest > 0.98:
        return str(whole + 1)
    nearest = min(_NICE, key=lambda f: abs(float(f) - rest))
    if abs(float(nearest) - rest) < 0.02:
        return (str(whole) if whole else "") + _NICE[nearest]
    return f"{value:.2f}".rstrip("0").rstrip(".")


def grams_text(value: float) -> str:
    return f"{round(value)}" if value >= 10 else f"{round(value, 1):g}"


def _range(lo: float, hi: float, fmt: Any) -> str:
    return fmt(lo) if hi <= lo else f"{fmt(lo)}–{fmt(hi)}"


def measure_text(m: dict[str, Any], factor: float = 1.0) -> str:
    lo, hi = m["min"] * factor, m["max"] * factor
    if m["kind"] == "weight":
        return f"{_range(lo, hi, grams_text)} g"
    unit = m["unit_plural"] if hi > 1 else m["unit"]
    if m["kind"] == "volume" and m["unit"] == "cup":
        unit = "cups" if hi > 1 else "cup"
    return f"{_range(lo, hi, fraction_text)} {unit}"


def line_amount(line: dict[str, Any], factor: float = 1.0) -> str:
    """The primary measure, then one other in brackets: "260 g (2¼ cups)"."""
    by_kind = {m["kind"]: m for m in line["measures"]}
    primary = by_kind.get(line["primary"])
    if primary is None:
        return str(line["no_measure_phrase"])
    text = measure_text(primary, factor)
    other = next((m for k, m in by_kind.items() if k != line["primary"]), None)
    return f"{text} ({measure_text(other, factor)})" if other else text


def celsius(f: float) -> float:
    c = (f - 32) * 5 / 9
    # Oven temperatures round to the nearest 10 °C (spec §8).
    return round(c / 10) * 10 if f >= 200 else round(c)


def temperature_text(ref: dict[str, Any]) -> str:
    """"375°F (190°C)", "95–115°F (35–46°C)", plus the convection temperature if any."""
    lo, hi = ref["min"], ref["max"]
    text = f"{_range(lo, hi, lambda f: f'{f:g}')}°F ({_range(celsius(lo), celsius(hi), lambda c: f'{c:g}')}°C)"
    if ref["convection"]:
        conv = ref["convection"]
        text += f", or {conv:g}°F ({celsius(conv):g}°C) with convection"
    return text


def duration_text(lo: float, hi: float) -> str:
    if lo >= 60 and lo % 15 == 0 and hi % 15 == 0:
        return f"{_range(lo / 60, hi / 60, fraction_text)} {'hour' if hi <= 60 else 'hours'}"
    if lo >= 60:
        def hm(m: float) -> str:
            h, rest = divmod(round(m), 60)
            return f"{h} hr {rest} min" if rest else f"{h} hr"

        return _range(lo, hi, hm)
    return f"{_range(lo, hi, fraction_text)} {'minute' if hi <= 1 else 'minutes'}"


def amount_text(ref: dict[str, Any]) -> str:
    """A scaled or fixed amount: "2 tbsp", "1–2 cups", "50%", or a bare count "9"."""
    lo, hi, unit = ref["min"], ref["max"], ref["unit"]
    if unit == "%":
        return f"{_range(lo, hi, fraction_text)}%"
    if unit == "g":
        return f"{_range(lo, hi, grams_text)} g"
    if unit == "cup" and hi > 1:
        unit = "cups"
    number = _range(lo, hi, fraction_text)
    return f"{number} {unit}" if unit else number


def reference_labels(recipe: ParsedRecipe) -> dict[str, dict[str, str]]:
    lines = {line["id"]: line for g in recipe["groups"] for line in g["lines"]}
    groups = {g["id"]: g for g in recipe["groups"]}
    equipment = {e["id"]: e for e in recipe["equipment"]}
    labels: dict[str, dict[str, str]] = {}
    for ref in recipe["refs"]:
        kind = ref["kind"]
        if kind == "ingredient":
            line = lines[ref["target"]]
            whole = abs(ref["fraction"] - 1) < 1e-9
            counts = [m for m in line["measures"] if m["kind"] == "count"]
            plural = bool(counts) and counts[0]["max"] * ref["fraction"] > 1
            name = (line["item_plural"] if plural else line["item"]).lower()
            label = name if whole else f"{name} ({line_amount(line, ref['fraction'])})"
        elif kind == "group":
            label = (groups[ref["target"]]["name"] or "the ingredients").lower()
        elif kind == "equipment":
            label = equipment[ref["target"]]["name"]
        elif kind == "temperature":
            label = temperature_text(ref)
        elif kind == "duration":
            label = duration_text(ref["min"], ref["max"])
        elif kind == "size":
            label = f"{_range(ref['min'], ref['max'], fraction_text)}″"
        else:
            label = amount_text(ref)
        labels[ref["id"]] = {"kind": kind, "label": label}
    return labels


def render_text(text: str, labels: dict[str, dict[str, str]]) -> str:
    """Placeholders replaced by their labels, for plain-text places like the issues list."""
    return PLACEHOLDER.sub(lambda m: labels.get(f"r{m[1]}", {}).get("label", m[0]), text)


def yield_text(y: dict[str, Any]) -> str:
    if not y["quantity"]:
        return ""
    unit = y["unit"] if y["quantity"] == 1 else y["unit_plural"]
    return f"{fraction_text(y['quantity'])} {unit}"


def working_copy_view(recipe: ParsedRecipe, failed_checks: list[str]) -> dict[str, Any]:
    labels = reference_labels(recipe)
    must_fix, check = review_issues(recipe, failed_checks)
    base = recipe["base_pan"]
    return {
        "title": recipe["title"],
        "headnote": recipe["headnote"],
        "yield": yield_text(recipe["yield"]),
        "category": recipe["category"],
        "times": [
            {"kind": t["kind"], "text": duration_text(t["min_minutes"], t["max_minutes"])}
            for t in recipe["times"]
        ],
        "equipment": [
            {
                "name": e["name"],
                "size": e["size"],
                "type": e.get("type", ""),
                "is_base_pan": e["id"] == base["equipment_id"],
                "proposed": e["id"] == base["equipment_id"] and bool(base["added_words"]),
            }
            for e in recipe["equipment"]
        ],
        "no_pan": base["equipment_id"] == "none",
        "groups": [
            {
                "name": g["name"],
                "lines": [
                    {
                        "item": line["item"],
                        "brand": line["brand"],
                        "amount": line_amount(line),
                        "prep_note": line["prep_note"],
                        "substitution_note": line["substitution_note"],
                        "optional": line["optional"],
                    }
                    for line in g["lines"]
                ],
            }
            for g in recipe["groups"]
        ],
        "method": recipe["method"],
        "references": labels,
        "issues": {
            "must_fix": [render_text(x, labels) for x in must_fix],
            "check": [render_text(x, labels) for x in check],
        },
    }


def _seconds(start: datetime | None, end: datetime | None) -> int | None:
    return None if start is None or end is None else max(0, round((end - start).total_seconds()))


def error_link(stage: Stage) -> dict[str, str] | None:
    """A link to show with a failed stage's message: Gateway billing when the budget is spent."""
    if stage.state == "failed" and stage.error == BUDGET_REACHED:
        return {"label": "Open AI Gateway billing", "url": GATEWAY_BILLING_URL}
    return None


def admin_recipe(conn: Conn, recipe_id: int) -> dict[str, Any] | None:
    """A Recipe as the Admin area's draft page shows it: the Recipe, its Processing stage, and
    the Working copy once Processing has filled it. None if there is no such Recipe."""
    recipe = get_recipe(conn, recipe_id)
    if recipe is None:
        return None
    now = conn.execute("select now()").fetchone()[0]  # type: ignore[index]
    stage = next((s for s in stages(conn, recipe_id) if s.stage == PROCESSING), None)
    processed = stage is not None and stage.state == "done"
    parsed = load_parsed(conn, recipe_id) if processed else None
    return {
        "recipe": {
            "id": recipe.id,
            "title": recipe.title,
            "slug": recipe.slug,
            "state": recipe.state.value,
        },
        "processing": None
        if stage is None
        else {
            "state": stage.state,
            "progress": stage.progress,
            "error": stage.error,
            "error_link": error_link(stage),
            # Every failed stage offers Retry (spec §6, Failures).
            "can_retry": stage.state == "failed",
            "elapsed_seconds": _seconds(stage.started_at, stage.finished_at or now),
            "estimate_seconds": PROCESSING_ESTIMATE_SECONDS,
        },
        "working_copy": None
        if parsed is None or stage is None
        else working_copy_view(parsed, stage.failed_checks),
    }
