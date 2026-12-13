"""What the Admin area shows of a draft: the Working copy as JSON, with every number formatted
by FastAPI (spec §3: nothing is computed in the browser; °C comes from the stored °F here).

References are sent as labels keyed by placeholder ("r3" → "kosher salt"); the browser swaps
each `{rN}` in Step and note text for its label, shown as a chip.
"""

import re
from collections.abc import Iterable
from datetime import datetime
from fractions import Fraction
from typing import Any

from recipes_api.ai import BUDGET_REACHED, CREDITS_URL
from recipes_api.parse_checks import (
    PLACEHOLDER,
    Issue,
    ParsedRecipe,
    lines_of,
    live_checks,
    refs_by_id,
    review_issues,
)
from recipes_api.parse_prompt import PAN_SIZES
from recipes_api.recipes import get_recipe
from recipes_api.edits import linked_from
from recipes_api.review import content_row
from recipes_api.revision_checks import check_revision, failures
from recipes_api.revision_store import LEVELS, Revision, hobbyist_hash, load_notes, load_revisions
from recipes_api.scales import load_overrides, load_scales, recompute_scales
from recipes_api.working_copy import lists
from recipes_api.scaling import Amount, Overrides, Pan, Scale, oven_refs, under_a_tablespoon
from recipes_api.weight_lookups import needed_lookups
from recipes_api.working_copy import (
    PROCESSING,
    WEIGHT_LOOKUPS,
    Conn,
    Stage,
    has_content,
    load_parsed,
    stages,
)

# Processing takes about 40–80 s (spec §4.1), and longer on a long recipe; the page shows
# "about 60-90 s".
PROCESSING_ESTIMATE_SECONDS = 60
PROCESSING_ESTIMATE_MAX_SECONDS = 90
# A weight lookup takes about 5–10 s, and a recipe needs a few.
WEIGHT_LOOKUPS_ESTIMATE_SECONDS = 20
# Beginner is a research call with a web search and then the rewrite on Opus; Expert one rewrite
# on Sonnet. On the brownie they took about 40 s and 6 s, in parallel (spec §6: at most 1.5–2 min).
REVISION_ESTIMATE_SECONDS = {"beginner": 60, "expert": 20}
REVISION_NAMES = {"beginner": "Beginner", "expert": "Expert"}
# Checks whose findings are links: shown by what they render as.
LINK_CHECKS = ("missing_links", "invented_links")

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
    """The primary measure, then one other in brackets: "260 g (2¼ cups)". An amount under
    1 tbsp shows no grams: "½ tsp", not "½ tsp (2.5 g)"."""
    by_kind = {m["kind"]: m for m in line["measures"]}
    primary_kind = line["primary"]
    if len(by_kind) > 1 and "weight" in by_kind and under_a_tablespoon(line["measures"], factor):
        del by_kind["weight"]
        if primary_kind == "weight":
            primary_kind = "volume" if "volume" in by_kind else "count"
    primary = by_kind.get(primary_kind)
    if primary is None:
        return str(line["no_measure_phrase"])
    text = measure_text(primary, factor)
    other = next((m for k, m in by_kind.items() if k != primary_kind), None)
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
    """Minutes as the page writes them: "45 seconds", "20–30 seconds" (under a minute, or a
    range up to one), "1 minute", "27–30 minutes", "1½ hours", "1 hr 10 min"."""
    if 0 < lo < 1 and hi <= 1:
        low, high = round(lo * 60), round(max(hi, lo) * 60)
        return f"{_range(low, high, str)} {'second' if high == 1 else 'seconds'}"
    if lo >= 60 and lo % 15 == 0 and hi % 15 == 0:
        return f"{_range(lo / 60, hi / 60, fraction_text)} {'hour' if hi <= 60 else 'hours'}"
    if lo >= 60:
        def hm(m: float) -> str:
            h, rest = divmod(round(m), 60)
            return f"{h} hr {rest} min" if rest else f"{h} hr"

        return _range(lo, hi, hm)
    return f"{_range(lo, hi, fraction_text)} {'minute' if hi <= 1 else 'minutes'}"


def inches_text(lo: float, hi: float) -> str:
    """A size Reference's words: "8″", "¼–½″"."""
    return f"{_range(lo, hi, fraction_text)}″"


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
            label = inches_text(ref["min"], ref["max"])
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


def looked_up(line: dict[str, Any]) -> list[dict[str, Any]]:
    """The line's measures the Author didn't write, with where each came from."""
    return [
        {"text": measure_text(m), "source": m.get("source"), "note": m["source_note"]}
        for m in line["measures"]
        if m.get("source_note")
    ]


REVIEW_CONVERSIONS = "Review all ingredient conversions: each looked-up measurement is marked in the ingredients list"


def lookup_issues(recipe: ParsedRecipe, lookups_state: str | None) -> list[Issue]:
    """Check items: one asking the Author to review the looked-up conversions, until they
    accept them (each is marked in the ingredients list, so there is no item per value), and,
    once the lookups have finished (or stopped), each line still without one."""
    items = []
    if not recipe.get("conversions_reviewed") and any(looked_up(line) for line in lines_of(recipe)):
        items.append(Issue("check", REVIEW_CONVERSIONS, {"field": "ingredients"}, ("accept", "edit_ingredients")))
    missing = [need for need in needed_lookups(recipe) if not need.is_water]
    if lookups_state == "done":
        items += [
            Issue("check", f"No {n.find} found for {n.item}; add it if you know it", {"field": "line", "id": n.line_id})
            for n in missing
        ]
    elif lookups_state == "failed":
        items += [
            Issue("check", f"The lookups stopped before {n.item} got a {n.find}", {"field": "line", "id": n.line_id})
            for n in missing
        ]
    return items


# The Issues panel's tiers, in the order it shows them (spec §6).
TIERS = ("must_fix", "check", "fyi")


def working_copy_view(
    recipe: ParsedRecipe,
    checks: dict[str, list[str]],
    linked: dict[str, list[str]] | None = None,
    lookups_state: str | None = None,
    extra: Iterable[Issue] = (),
) -> dict[str, Any]:
    """The Working copy for Review. `checks` are the parse checks failing now
    (`parse_checks.live_checks`), each shown in its tier, `linked` where each Equipment item is
    linked (`edits.linked_from`), `lookups_state` the weight lookups' stage state, and `extra` any other Issues panel items
    (the Revisions' failing checks and stale marks).
    Ids ("e12", "i5", "g3", "r4") are what Review's edits name."""
    labels = reference_labels(recipe)
    issues = [
        *review_issues(recipe, checks),
        *lookup_issues(recipe, lookups_state),
        *extra,
    ]
    base = recipe["base_pan"]
    y = recipe["yield"]
    refs = refs_by_id(recipe)
    return {
        "title": recipe["title"],
        "headnote": recipe["headnote"],
        "yield": yield_text(y),
        "yield_value": {
            "quantity": y["quantity"],
            "unit": y["unit"],
            "unit_plural": y["unit_plural"],
            "kind": y["kind"],
        }
        if y["quantity"]
        else None,
        "category": recipe["category"],
        # The Author's two times, in minutes (null until filled in) and as words.
        "times": {
            key: {"minutes": minutes, "text": duration_text(minutes, minutes) if minutes else ""}
            for key in ("active", "total")
            for minutes in [recipe.get(f"{key}_minutes")]
        },
        "equipment": [
            {
                "id": e["id"],
                "name": e["name"],
                "size": e["size"],
                "type": e.get("type", ""),
                "new": e.get("new", False),
                "is_base_pan": e["id"] == base["equipment_id"],
                "proposed": e["id"] == base["equipment_id"] and bool(base["added_words"]),
                "linked_from": (linked or {}).get(e["id"], []),
            }
            for e in recipe["equipment"]
        ],
        "no_pan": base["equipment_id"] == "none",
        "groups": [
            {
                "id": g["id"],
                "name": g["name"],
                "lines": [
                    {
                        "id": line["id"],
                        "item": line["item"],
                        "item_plural": line["item_plural"],
                        "brand": line["brand"],
                        "amount": line_amount(line),
                        "prep_note": line["prep_note"],
                        "substitution_note": line["substitution_note"],
                        "optional": line["optional"],
                        "looked_up": looked_up(line),
                        "no_measure_phrase": line["no_measure_phrase"],
                        "primary": line["primary"],
                        "measures": [
                            {
                                "kind": m["kind"],
                                "min": m["min"],
                                "max": m["max"],
                                "unit": m["unit"],
                                "unit_plural": m["unit_plural"],
                                "text": measure_text(m),
                                "source": m.get("source"),
                                "note": m.get("source_note"),
                            }
                            for m in line["measures"]
                        ],
                    }
                    for line in g["lines"]
                ],
            }
            for g in recipe["groups"]
        ],
        "method": [
            {"number": n, "text": s["text"], "substeps": s["substeps"]}
            for n, s in enumerate(recipe["method"], 1)
        ],
        "references": {
            ref_id: {
                **label,
                "target": refs[ref_id]["target"],
                "fraction": refs[ref_id]["fraction"],
                "min": refs[ref_id]["min"],
                "max": refs[ref_id]["max"],
                "convection": refs[ref_id]["convection"],
                "unit": refs[ref_id]["unit"],
            }
            for ref_id, label in labels.items()
        },
        "issues": {
            tier: [
                {
                    "text": render_text(x.text, labels),
                    "target": x.target,
                    "actions": list(x.actions),
                    "name": x.name,
                }
                for x in issues
                if x.tier == tier
            ]
            for tier in TIERS
        },
    }


# ---------- scales ----------

SCALE_LABELS = {0.5: "½×", 1.0: "1×", 2.0: "2×"}
SCALE_NAMES = {"half": 0.5, "double": 2.0}


def _as_measure(kind: str, a: Amount) -> dict[str, Any]:
    return {
        "kind": kind,
        "min": a.min,
        "max": a.min if a.max is None else a.max,
        "unit": a.unit,
        "unit_plural": a.unit_plural,
    }


def scaled_line_amount(line: dict[str, Any], amounts: dict[str, Amount]) -> str:
    """A line's amount at a scale: its primary measure (or, when grams aren't shown, the
    volume), then one other in brackets."""
    if not amounts:
        return str(line["no_measure_phrase"])
    if len(amounts) > 1 and under_a_tablespoon(_as_measure(k, a) for k, a in amounts.items()):
        amounts = {k: a for k, a in amounts.items() if k != "weight"}
    order = [line["primary"], "weight", "volume", "count"]
    primary = next(k for k in order if k in amounts)
    text = measure_text(_as_measure(primary, amounts[primary]))
    other = next((k for k in amounts if k != primary), None)
    if other is None:
        return text
    return f"{text} ({measure_text(_as_measure(other, amounts[other]))})"


def size_text(size: str) -> str:
    """"9x13" → "9×13", "8 inch" → "8-inch", "12 cups" → "12-cup"."""
    size = size.strip()
    size = re.sub(r"^(\d+)\s*x\s*(\d+)$", r"\1×\2", size)
    return re.sub(r"^(\d+(?:\.\d+)?)\s+(inch|cup)e?s?$", r"\1-\2", size)


def pan_text(pan: Pan) -> str:
    """"9×13 rectangular pan", "two 9×9 square pans", "6 cups of a 12-cup muffin tin"."""
    size = size_text(pan.size)
    if pan.cups_used is not None:
        return f"{pan.cups_used} cups of a {size} {pan.name}".replace("  ", " ")
    name = f"{size} {pan.name}".strip()
    return f"two {name}s" if pan.count == 2 else name


def pan_options(recipe: ParsedRecipe, saved: Iterable[Overrides] = ()) -> list[dict[str, str]]:
    """The pans an override may pick: every Standard pan size, the Base pan itself, and any pan
    already saved as an override (so a later save keeps it)."""
    options = [{"name": name, "size": size} for name, sizes in PAN_SIZES.items() for size in sizes]
    base = next((e for e in recipe["equipment"] if e["id"] == recipe["base_pan"]["equipment_id"]), None)
    extra = [] if base is None else [{"name": base["name"], "size": base["size"]}]
    extra += [{"name": o.pan.name, "size": o.pan.size} for o in saved if o.pan is not None]
    for option in extra:
        if option not in options:
            options.append(option)
    return options


def _oven_text(recipe: ParsedRecipe, scale: Scale) -> str:
    """The oven temperature at a scale, with its convection temperature if the Recipe has one."""
    if scale.oven_temperature is None:
        return ""
    first = oven_refs(recipe, "temperature")[:1]
    value = scale.references.get(first[0], {}).get("") if first else None
    convection = value.convection if value is not None else None
    return temperature_text(
        {"min": scale.oven_temperature, "max": scale.oven_temperature, "convection": convection or 0}
    )


def _amount_text(a: Amount | None, fmt: Any) -> str:
    return "" if a is None else fmt(a.min, a.min if a.max is None else a.max)


def scale_view(
    recipe: ParsedRecipe, scale: Scale, overrides: Overrides | None
) -> dict[str, Any]:
    y = scale.yield_amount
    return {
        "factor": scale.factor,
        "label": SCALE_LABELS[scale.factor],
        "available": scale.available,
        "reason": scale.reason,
        "untested_warning": scale.untested_warning,
        "pan": None if scale.pan is None else pan_text(scale.pan),
        "opening_note": scale.opening_note,
        "yield": ""
        if y is None
        else f"{_range(y.min, y.max or y.min, fraction_text)} "
        + (y.unit if (y.max or y.min) <= 1 else y.unit_plural),
        "bake_time": _amount_text(scale.bake_time, duration_text),
        "oven_temperature": _oven_text(recipe, scale),
        "groups": [
            {
                "name": g["name"],
                "lines": [
                    {
                        "item": line["item"],
                        "amount": scaled_line_amount(line, scale.measures.get(line["id"], {})),
                        "hint": scale.hints.get(line["id"], ""),
                    }
                    for line in g["lines"]
                ],
            }
            for g in recipe["groups"]
        ],
        "overrides": None
        if scale.factor == 1
        else {
            "pan": None
            if overrides is None or overrides.pan is None
            else {"name": overrides.pan.name, "size": overrides.pan.size, "count": overrides.pan.count},
            "bake_time": None
            if overrides is None or overrides.bake_time is None
            else {"min": overrides.bake_time[0], "max": overrides.bake_time[1]},
            "oven_temperature": None if overrides is None else overrides.oven_temperature,
            "stale": list(scale.stale_overrides),
        },
    }


def scales_view(conn: Conn, recipe_id: int, recipe: ParsedRecipe) -> dict[str, Any]:
    scales = load_scales(conn, recipe_id)
    if not scales:
        # A draft processed before scales were stored: work them out now (arithmetic only).
        recompute_scales(conn, recipe_id)
        scales = load_scales(conn, recipe_id)
    overrides = load_overrides(conn, recipe_id)
    return {
        "scales": [scale_view(recipe, scales[f], overrides.get(f)) for f in sorted(scales)],
        "pan_options": pan_options(recipe, overrides.values()),
        "no_pan": recipe["base_pan"]["equipment_id"] == "none",
    }


def _seconds(start: datetime | None, end: datetime | None) -> int | None:
    return None if start is None or end is None else max(0, round((end - start).total_seconds()))


def error_link(stage: Stage) -> dict[str, str] | None:
    """A link to show with a failed stage's message: OpenRouter credits when they are spent."""
    if stage.state == "failed" and stage.error == BUDGET_REACHED:
        return {"label": "Add OpenRouter credits", "url": CREDITS_URL}
    return None


def stage_view(
    stage: Stage | None, now: datetime, estimate_seconds: int, estimate_max_seconds: int | None = None
) -> dict[str, Any] | None:
    if stage is None:
        return None
    # A waiting stage hasn't started; after a Retry its row still holds the failed run's start.
    started = None if stage.state == "waiting" else stage.started_at
    return {
        "state": stage.state,
        "progress": stage.progress,
        "error": stage.error,
        "error_link": error_link(stage),
        # Every failed stage offers Retry (spec §6, Failures).
        "can_retry": stage.state == "failed",
        # The run's start, so the page's clock ticks from it (with elapsed_seconds as the
        # server's own count, which keeps a skewed browser clock out of it).
        "started_at": None if started is None else started.isoformat(),
        "elapsed_seconds": _seconds(started, stage.finished_at or now),
        "estimate_seconds": estimate_seconds,
        # The top of the range when the estimate is one ("about 60-90 s"), else null.
        "estimate_max_seconds": estimate_max_seconds,
    }


def revision_checks(level: str, revision: Revision, recipe: ParsedRecipe) -> list[str]:
    """The Revision checks failing now, one line each ("Missing links: square pan, sieve")."""
    new = {r["id"]: r["kind"] for r in revision.new_refs}
    labels = reference_labels(recipe)
    found = failures(check_revision(level, revision.method, recipe["method"], new))
    return [
        f"{name.replace('_', ' ').capitalize()}: "
        + (
            ", ".join(render_text(f"{{{ref}}}", labels) for ref in items)
            if name in LINK_CHECKS
            else "; ".join(items)
        )
        for name, items in found.items()
    ]


def revision_view(level: str, revision: Revision, recipe: ParsedRecipe) -> dict[str, Any]:
    """One Revision for Compare Levels: its Steps, its own new References (Beginner's, which
    the page highlights) with their labels, its sources, the checks failing now, and whether
    Hobbyist has changed since it was written."""
    new_labels = reference_labels({**recipe, "refs": revision.new_refs})
    return {
        "method": [
            {"number": n, "text": s["text"], "substeps": s["substeps"]}
            for n, s in enumerate(revision.method, 1)
        ],
        "new_references": [r["id"] for r in revision.new_refs],
        "references": new_labels,
        "sources": revision.sources,
        "checks": revision_checks(level, revision, recipe),
        "stale": revision.hobbyist_hash != hobbyist_hash(recipe["method"]),
    }


def revision_issues(revisions: dict[str, dict[str, Any]]) -> list[Issue]:
    """The Revisions' items for the Issues panel (spec §6), each linking to Compare Levels:
    a check still failing after its retry (Check), and a Revision the Hobbyist edits made
    stale (FYI)."""
    where = {"field": "revisions"}
    issues = []
    for level in LEVELS:
        if level not in revisions:
            continue
        name = REVISION_NAMES[level]
        issues += [Issue("check", f"{name} Revision: {item}", where) for item in revisions[level]["checks"]]
        if revisions[level]["stale"]:
            issues.append(
                Issue("fyi", f"The {name} Revision was written before your latest step edits", where)
            )
    return issues


def moderation_view(conn: Conn, recipe_id: int, has_working_copy: bool) -> dict[str, Any]:
    """Spec §17: `admin_changed`, "The Admin changed these pending changes" (only while there is a
    working copy), and `locked`, the Admin's Unpublish lock."""
    row = conn.execute(
        "select admin_changed_at is not null, locked_at is not null from recipes where id = %s", (recipe_id,)
    ).fetchone()
    assert row is not None
    return {"admin_changed": bool(row[0]) and has_working_copy, "locked": bool(row[1])}


def admin_recipe(conn: Conn, recipe_id: int) -> dict[str, Any] | None:
    """A Recipe as the Admin area's draft page shows it: the Recipe, its Processing and weight
    lookups stages, and the Working copy once Processing has filled it (the lookups add to it
    afterwards). None if there is no such Recipe."""
    recipe = get_recipe(conn, recipe_id)
    if recipe is None:
        return None
    now = conn.execute("select now()").fetchone()[0]  # type: ignore[index]
    by_name = {s.stage: s for s in stages(conn, recipe_id)}
    stage = by_name.get(PROCESSING)
    lookups = by_name.get(WEIGHT_LOOKUPS)
    processed = stage is not None and stage.state == "done"
    parsed = load_parsed(conn, recipe_id) if processed else None
    content = content_row(conn, recipe_id)
    stored = {} if parsed is None else load_revisions(conn, recipe_id)
    revisions = (
        {}
        if parsed is None
        else {level: revision_view(level, revision, parsed) for level, revision in stored.items()}
    )
    working_copy = (
        None
        if parsed is None or stage is None or content is None
        else working_copy_view(
            parsed,
            live_checks(parsed),
            linked_from(parsed, stored),
            lookups.state if lookups else None,
            revision_issues(revisions),
        )
    )
    return {
        "recipe": {
            "id": recipe.id,
            "title": recipe.title,
            "slug": recipe.slug,
            "state": recipe.state.value,
            # Permanent from the first Publish (spec §3).
            "slug_editable": recipe.first_published_at is None,
            "first_published_at": None
            if recipe.first_published_at is None
            else recipe.first_published_at.isoformat(),
            # Edits to a published or unpublished Recipe that aren't live yet (spec §7): its
            # Working copy. Readers see the live content until "Publish changes".
            "pending_changes": recipe.state.value in ("published", "unpublished") and content is not None,
        },
        **moderation_view(conn, recipe_id, content is not None),
        # The Working copy's last save: the page's 5 s check compares it (spec §6).
        "version": None if content is None else content[1],
        "processing": stage_view(stage, now, PROCESSING_ESTIMATE_SECONDS, PROCESSING_ESTIMATE_MAX_SECONDS),
        "weight_lookups": stage_view(lookups, now, WEIGHT_LOOKUPS_ESTIMATE_SECONDS),
        "working_copy": working_copy,
        # Phase 2: the Beginner and Expert stages (null until first queued) and the Revisions
        # written so far, by level (null until Processing is done).
        **{
            level: stage_view(by_name.get(level), now, REVISION_ESTIMATE_SECONDS[level])
            for level in LEVELS
        },
        "revisions": None if parsed is None else revisions,
        # The Author's saved instructions for each level, `{id, text}` in the order added: sent
        # with every rewrite of that level.
        "revision_notes": load_notes(conn, recipe_id),
        "lists": None
        if parsed is None
        else lists(conn),
        "scales": None
        if parsed is None or not has_content(parsed)
        else scales_view(conn, recipe_id, parsed),
    }
