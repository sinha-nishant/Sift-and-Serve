"""Scaling (spec §5): a Recipe at ½×, 1× and 2×, by arithmetic only, never AI.

A pure module over a *parsed Recipe* (the shape of `parse_checks.ParsedRecipe`, as
`working_copy.load_parsed` reads it back). `scale_recipe` is the one entry point the database
layer needs; the rounding helpers are public so their rules can be tested one by one.
"""

import math
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from recipes_api.parse_checks import OVEN, PLACEHOLDER, ParsedRecipe
from recipes_api.parse_prompt import COUNTED, PAN_SIZES, POTS

# Volumes are worked in teaspoons.
TSP = {"tsp": 1.0, "tbsp": 3.0, "cup": 48.0}
QUARTER_CUP = 12.0
EPS = 1e-6
# Counts that are spoon-sized amounts ("1 pinch of salt").
SMALL_COUNT_UNITS = frozenset({"pinch", "pinches", "dash", "dashes", "smidgen", "smidgens", "drop", "drops"})


def under_a_tablespoon(measures: Iterable[Mapping[str, Any]], factor: float = 1.0) -> bool:
    """Whether a line's amount (times `factor`) is smaller than 1 tbsp: a volume under 1 tbsp, or
    a pinch, dash or drop. Such an amount is never given in grams (spec §8), whatever Processing
    or a weight lookup found: tsp, pinch and ½ tbsp read better than 1.4 g."""
    for m in measures:
        if m["kind"] == "volume" and m["unit"] in TSP:
            largest = max(m["min"], m["max"] or 0) * factor * TSP[m["unit"]]
            if largest < TSP["tbsp"] - EPS:
                return True
        if m["kind"] == "count" and str(m["unit"]).strip().lower() in SMALL_COUNT_UNITS:
            return True
    return False


def _half_up(x: float) -> int:
    return math.floor(x + 0.5 + EPS)


def _on_grid(x: float, step: float) -> bool:
    return abs(x / step - round(x / step)) < 1e-6


# ---------- rounding ----------


def round_grams(grams: float) -> float:
    """Whole grams, or one decimal under 10 g (never 0)."""
    if grams >= 9.95:
        return float(_half_up(grams))
    return max(0.1, _half_up(grams * 10) / 10)


def round_count(count: float) -> float:
    """Counts keep fractions ("1½ eggs", "½ lemon") to the nearest ¼ (never 0)."""
    return max(0.25, _half_up(count * 4) / 4)


def _nearest_cup(cups: float) -> float:
    """The nearest ¼ or ⅓ cup, whichever is closer (¼ on a tie)."""
    quarter = _half_up(cups * 4) / 4
    third = _half_up(cups * 3) / 3
    return quarter if abs(quarter - cups) <= abs(third - cups) + EPS else third


def _cleanest_unit(tsp: float) -> tuple[float, str]:
    """Spoons on the ⅛ tsp grid in the cleanest unit: cups when the amount is at least ¼ cup and
    on the ¼ or ⅓ cup grid, tbsp from 1 tbsp in ¼ tbsp steps, else tsp."""
    cups = tsp / TSP["cup"]
    if tsp >= QUARTER_CUP - EPS and (_on_grid(cups, 1 / 4) or _on_grid(cups, 1 / 3)):
        return cups, "cup"
    tbsp = tsp / TSP["tbsp"]
    if tsp >= TSP["tbsp"] - EPS and _on_grid(tbsp, 1 / 4):
        return tbsp, "tbsp"
    return tsp, "tsp"


def round_volume(tsp: float, *, source_unit: str, weighed: bool = False) -> tuple[float, str]:
    """A volume, given in teaspoons, rounded for display: (value, unit).

    - At least ¼ cup, whatever the unit written: the nearest ¼ or ⅓ cup (7¼ tbsp → ½ cup; a
      measuring cup, not seven spoonfuls; decided 2026-12-09). Cups show grams; spoons don't.
    - Spoons: the nearest ⅛ tsp, switching units when cleaner (3 tsp → 1 tbsp).
    - Under ¼ cup, a cup measure or a weighed ingredient's volume rounds to the nearest ¼ tbsp
      (from 1 tbsp up; smaller amounts keep the ⅛ tsp step, so 1 tsp stays 1 tsp).
    """
    if tsp >= QUARTER_CUP - EPS:
        return _nearest_cup(tsp / TSP["cup"]), "cup"
    return _round_spoons(tsp, source_unit=source_unit, weighed=weighed)


def _round_spoons(tsp: float, *, source_unit: str, weighed: bool) -> tuple[float, str]:
    """`round_volume`'s spoon rounding, at any size."""
    coarse = (source_unit == "cup" or weighed) and tsp >= TSP["tbsp"] - EPS
    step = TSP["tbsp"] / 4 if coarse else 1 / 8
    rounded = max(step, _half_up(tsp / step) * step)
    return _cleanest_unit(rounded)


def volume_range(
    lo_tsp: float, hi_tsp: float, *, source_unit: str, weighed: bool = False
) -> tuple[float, float | None, str]:
    """A min–max volume in one unit: (min, max or None for one amount, unit). When the two ends
    round to different units, both are written in the smaller one."""
    lo, lo_unit = round_volume(lo_tsp, source_unit=source_unit, weighed=weighed)
    hi, hi_unit = round_volume(hi_tsp, source_unit=source_unit, weighed=weighed)
    if hi_unit == "cup" and lo_unit != "cup":
        # Ends either side of ¼ cup: the top end in spoons too, on the spoon grid, so it is
        # never a cup value turned into an odd spoon amount ("3–5⅓ tbsp").
        hi, hi_unit = _round_spoons(hi_tsp, source_unit=source_unit, weighed=weighed)
    if hi_unit != lo_unit:
        unit = min(lo_unit, hi_unit, key=TSP.__getitem__)
        lo = lo * TSP[lo_unit] / TSP[unit]
        hi = hi * TSP[hi_unit] / TSP[unit]
        lo_unit = unit
    return lo, (None if abs(hi - lo) < EPS else hi), lo_unit


# ---------- pans ----------

# The Standard pans by family, with their areas in square inches. Families never cross.
_ROUND = {"8 inch": math.pi * 4**2, "9 inch": math.pi * 4.5**2}
FAMILIES: dict[str, list[tuple[str, str, float]]] = {
    "rectangular": [
        ("rectangular pan", "9x7", 63.0),
        ("square pan", "8x8", 64.0),
        ("square pan", "9x9", 81.0),
        ("rectangular pan", "9x13", 117.0),
        ("half sheet pan", "13x18", 234.0),
    ],
    "round": [("round pan", size, area) for size, area in _ROUND.items()],
    "loaf": [("loaf pan", "9x5", 45.0)],
}
HALF_SHEET = ("half sheet pan", "13x18")
# Pans a Recipe may bake in and scale from, that Scaling never picks for another Recipe: half a
# 9×13 fits a 9×7 and an 8×8 alike, and the 8×8 is the pan more kitchens have.
NEVER_PICKED = frozenset({("rectangular pan", "9x7")})
# A pan scaled by area must land within this share of factor × base area.
AREA_TOLERANCE = 0.10
# Pans on the predefined list that come in Standard sizes.
STANDARD_PAN_NAMES = frozenset(name for name, sizes in PAN_SIZES.items() if sizes)

NO_HALF_PAN = "No standard pan fits half this recipe"
NO_SMALLER_PAN = "No smaller pan of this kind"
NO_SIZE = "The Base pan has no size"


@dataclass(frozen=True)
class BasePan:
    """A Recipe's Base pan: an Equipment item's name, its size, and its type (`shaped_pan`,
    `counted`, or `pot` for a saucepan or pot on the stove)."""

    name: str
    size: str
    type: str


@dataclass(frozen=True)
class Pan:
    """The pan a scale bakes in. `cups_used` is set when a counted pan is only partly filled
    ("6 cups of a 12-cup tin")."""

    name: str
    size: str = ""
    count: int = 1
    cups_used: int | None = None


@dataclass(frozen=True)
class PanScale:
    available: bool
    pan: Pan | None
    # The pan differs from the Base pan (the untested-scale warning). Two of the original, the
    # same half sheet, or part of a muffin tin are not a change.
    changed: bool = False
    reason: str = ""


def _family(name: str, size: str) -> list[tuple[str, str, float]] | None:
    for members in FAMILIES.values():
        if any((n, s) == (name, size) for n, s, _ in members):
            return members
    return None


def _unavailable(reason: str) -> PanScale:
    return PanScale(available=False, pan=None, reason=reason)


def pan_at_scale(base: BasePan | None, factor: float) -> PanScale:
    """The pan for one scale (spec §5 Pans). None for a Recipe marked No pan."""
    if base is None:
        return PanScale(available=True, pan=None)
    same = Pan(base.name, base.size)
    if factor == 1:
        return PanScale(available=True, pan=same)
    two = Pan(base.name, base.size, count=2)

    # A saucepan or pot: the same one at every scale, sized or not.
    if base.type == "pot":
        return PanScale(available=True, pan=same)

    if base.type == "counted":
        if factor > 1:
            return PanScale(available=True, pan=two)
        cups = re.search(r"\d+", base.size)
        if cups is None:
            return _unavailable(f"The {base.name} has no size")
        used = math.ceil(int(cups[0]) * factor)
        return PanScale(available=True, pan=replace(same, cups_used=used))

    if (base.name, base.size) == HALF_SHEET:
        return PanScale(available=True, pan=same if factor < 1 else two)

    family = _family(base.name, base.size)
    if family is None:
        if base.name in STANDARD_PAN_NAMES and not base.size.strip():
            return _unavailable(NO_SIZE)
        # A pan outside the Standard pans is a family of one size.
        return PanScale(available=True, pan=two) if factor > 1 else _unavailable(NO_SMALLER_PAN)

    base_area = next(area for n, s, area in family if (n, s) == (base.name, base.size))
    target = factor * base_area
    fits = [
        m
        for m in family
        if abs(m[2] - target) <= AREA_TOLERANCE * target and (m[0], m[1]) not in NEVER_PICKED
    ]
    if fits:
        name, size, _ = min(fits, key=lambda m: abs(m[2] - target))
        return PanScale(available=True, pan=Pan(name, size), changed=True)
    return PanScale(available=True, pan=two) if factor > 1 else _unavailable(NO_HALF_PAN)


def opening_note(pan: Pan | None) -> str:
    """The Method's opening note when a scale uses two pans (generated here, never by AI)."""
    if pan is None or pan.count < 2:
        return ""
    noun = "tins" if pan.name.endswith("tin") else "pans"
    return f"Divide the batter evenly between the two {noun}."


def describe_pan(result: PanScale) -> str:
    """The computed pan in words, for remembering what a pan override replaced."""
    if not result.available:
        return "unavailable"
    if result.pan is None:
        return "none"
    pan = result.pan
    text = f"{pan.name} {pan.size}".strip()
    if pan.count > 1:
        text += f" ×{pan.count}"
    if pan.cups_used is not None:
        text += f" ({pan.cups_used} cups)"
    return text


# ---------- a whole Recipe at one scale ----------

FACTORS = (0.5, 1.0, 2.0)
VOLUME_PLURAL = {"tsp": "tsp", "tbsp": "tbsp", "cup": "cups"}
# About this many grams per egg (spec §5 Eggs).
EGG_GRAMS = [("yolk", 18), ("white", 30), ("", 50)]
EGG = re.compile(r"\beggs?\b", re.I)
# A line that already says what the rest of an egg is for ("remainder for egg wash").
EGG_REST = re.compile(r"\b(rest|remainder|remaining|leftover|reserved?|extra)\b", re.I)


@dataclass(frozen=True)
class Amount:
    """A number to show, rounded: one value (`max` None) or a range, with its unit. A temperature
    may carry its convection °F."""

    min: float
    max: float | None = None
    unit: str = ""
    unit_plural: str = ""
    convection: float | None = None


@dataclass(frozen=True)
class Overridable:
    """What the Author's overrides replace at one scale, before any override: the computed pan
    (`describe_pan`), the bake time and the oven temperature."""

    pan: str
    bake_time: tuple[float, float] | None
    oven_temperature: float | None


@dataclass(frozen=True)
class Overrides:
    """The Author's overrides for one scale. `was` is what they replaced when the Author set
    them; when that has changed since, the overrides are flagged."""

    pan: Pan | None = None
    bake_time: tuple[float, float] | None = None
    oven_temperature: float | None = None
    was: Overridable | None = None

    def any(self) -> bool:
        return self.pan is not None or self.bake_time is not None or self.oven_temperature is not None


@dataclass(frozen=True)
class Scale:
    """One scale of a Recipe: every number a Reader sees at it.

    - `measures`: line id → measure kind → amount. A kind missing from a line isn't shown at
      this scale (grams under ¼ cup).
    - `hints`: line id → the fractional-egg hint ("whisk 2, use 75 g").
    - `references`: ref id → amounts. Value References have one, keyed "". An ingredient
      Reference to part of a line has one per measure kind; to the whole line, none.
    - `equipment`: Equipment id → the item at this scale (the Base pan's row is the scale's pan).
    """

    factor: float
    available: bool
    reason: str
    pan: Pan | None
    untested_warning: bool
    opening_note: str
    yield_amount: Amount | None
    bake_time: Amount | None
    oven_temperature: float | None
    measures: dict[str, dict[str, Amount]]
    hints: dict[str, str]
    references: dict[str, dict[str, Amount]]
    equipment: dict[str, Pan]
    overridable: Overridable
    stale_overrides: tuple[str, ...]


def _equipment_type(item: dict[str, Any]) -> str:
    if item.get("type"):
        return str(item["type"])
    if item["name"] in COUNTED:
        return "counted"
    if item["name"] in POTS:
        return "pot"
    return "shaped_pan" if item["name"] in PAN_SIZES else "other"


def _one_or_range(lo: float, hi: float) -> tuple[float, float | None]:
    return lo, (None if abs(hi - lo) < EPS else hi)


def _whole_count(lo: float, hi: float) -> tuple[float, float | None]:
    """Counts of things that can't be split ("9 buns", "30 cookies"): whole numbers, and a half
    becomes a range ("4–5 buns")."""

    def is_half(x: float) -> bool:
        return abs(x - math.floor(x) - 0.5) < EPS

    low = math.floor(lo) if is_half(lo) else _half_up(lo)
    high = math.ceil(hi) if is_half(hi) else _half_up(hi)
    return _one_or_range(max(1, low), max(1, high))


def _tidy(x: float) -> bool:
    """Whether a number reads cleanly as the Author wrote it: a whole number plus eighths or
    thirds ("⅞", "1⅓"), or grams to one decimal."""
    return any(_on_grid(x, step) for step in (1 / 8, 1 / 3))


def _as_written(m: dict[str, Any]) -> Amount | None:
    """At 1×, the Author's own measure, when it is tidy (spec §5: 1× is the Recipe as written;
    only an untidy value such as 0.46 cup is rounded like a scaled one)."""
    lo, hi = m["min"], m["max"]
    tidy = _on_grid(lo, 0.1) and _on_grid(hi, 0.1) if m["kind"] == "weight" else _tidy(lo) and _tidy(hi)
    if not tidy:
        return None
    plural = VOLUME_PLURAL[m["unit"]] if m["kind"] == "volume" else m["unit_plural"]
    return Amount(*_one_or_range(lo, hi), m["unit"], plural)


def _scale_measure(m: dict[str, Any], multiplier: float, weighed: bool) -> Amount:
    if multiplier == 1 and (written := _as_written(m)) is not None:
        return written
    lo, hi = m["min"] * multiplier, m["max"] * multiplier
    if m["kind"] == "weight":
        return Amount(*_one_or_range(round_grams(lo), round_grams(hi)), "g", "g")
    if m["kind"] == "volume":
        unit = m["unit"]
        a, b, new_unit = volume_range(lo * TSP[unit], hi * TSP[unit], source_unit=unit, weighed=weighed)
        return Amount(a, b, new_unit, VOLUME_PLURAL[new_unit])
    return Amount(*_one_or_range(round_count(lo), round_count(hi)), m["unit"], m["unit_plural"])


def _scale_line(line: dict[str, Any], multiplier: float) -> dict[str, Amount]:
    weighed = line["primary"] == "weight"
    amounts = {m["kind"]: _scale_measure(m, multiplier, weighed) for m in line["measures"]}
    volume = amounts.get("volume")
    if volume is not None and "weight" in amounts:
        largest = (volume.max or volume.min) * TSP[volume.unit]
        if largest < QUARTER_CUP - EPS:
            # Under ¼ cup: spoons only, no grams.
            del amounts["weight"]
    if "weight" in amounts and under_a_tablespoon(line["measures"], multiplier):
        # A pinch or a dash: never in grams.
        del amounts["weight"]
    return amounts


def _egg_hint(line: dict[str, Any], count: Amount | None) -> str:
    if count is None or count.max is not None or not EGG.search(line["item"]):
        return ""
    n = count.min
    if abs(n - round(n)) < EPS:
        return ""
    if EGG_REST.search(f"{line['prep_note']} {line['substitution_note']}"):
        return ""
    item = line["item"].lower()
    grams = next(g for word, g in EGG_GRAMS if word in item)
    return f"whisk {math.ceil(n)}, use {_half_up(n * grams)} g"


def _scale_value_ref(ref: dict[str, Any], factor: float) -> Amount:
    lo, hi, unit = ref["min"], ref["max"], ref["unit"]
    plural = VOLUME_PLURAL.get(unit, unit)
    if ref["kind"] != "scaled_amount":
        convection = (ref["convection"] or None) if ref["kind"] == "temperature" else None
        return Amount(*_one_or_range(lo, hi), unit, plural, convection)
    lo, hi = lo * factor, hi * factor
    if unit == "":
        return Amount(*_whole_count(lo, hi))
    if unit == "g":
        return Amount(*_one_or_range(round_grams(lo), round_grams(hi)), "g", "g")
    if unit in TSP:
        a, b, new_unit = volume_range(lo * TSP[unit], hi * TSP[unit], source_unit=unit)
        return Amount(a, b, new_unit, VOLUME_PLURAL[new_unit])
    return Amount(*_one_or_range(round_count(lo), round_count(hi)), unit, plural)


def _step_texts(recipe: ParsedRecipe) -> list[str]:
    return [t for s in recipe["method"] for t in (s["text"], *s["substeps"])]


def oven_refs(recipe: ParsedRecipe, kind: str) -> list[str]:
    """References of one kind in an oven Step ("Preheat the oven to {r1}", "Bake for {r7}"):
    oven temperatures as opposed to thermometer readings, bake times as opposed to chilling."""
    of_kind = {r["id"] for r in recipe["refs"] if r["kind"] == kind}
    found: list[str] = []
    for text in _step_texts(recipe):
        if OVEN.search(text):
            found += [f"r{n}" for n in PLACEHOLDER.findall(text) if f"r{n}" in of_kind]
    return list(dict.fromkeys(found))


BAKE = re.compile(r"\b(bake|bakes|baking|roast|roasting)\b", re.I)


def bake_refs(recipe: ParsedRecipe) -> list[str]:
    """Duration References in a Step that bakes ("Bake for {r7}"), first one first: the bake
    time, as opposed to preheating or chilling. Falls back to durations in any oven Step."""
    durations = {r["id"] for r in recipe["refs"] if r["kind"] == "duration"}
    found: list[str] = []
    for text in _step_texts(recipe):
        if BAKE.search(PLACEHOLDER.sub(" ", text)):
            found += [f"r{n}" for n in PLACEHOLDER.findall(text) if f"r{n}" in durations]
    return list(dict.fromkeys(found)) or oven_refs(recipe, "duration")


def _yield(recipe: ParsedRecipe, factor: float, pan: Pan | None) -> Amount | None:
    y = recipe["yield"]
    if not y["quantity"] or not y["unit"].strip():
        return None
    q = y["quantity"]
    if y["kind"] == "whole_items" and pan is not None:
        # One loaf in a different pan is still one loaf; two pans make two.
        lo, hi = _one_or_range(q * pan.count, q * pan.count)
    elif y["kind"] == "whole_items":
        lo, hi = _whole_count(q * factor, q * factor)
    elif y["kind"] == "amount":
        lo, hi = _one_or_range(round_count(q * factor), round_count(q * factor))
    else:
        lo, hi = _whole_count(q * factor, q * factor)
    return Amount(lo, hi, y["unit"], y["unit_plural"])


def scale_recipe(
    recipe: ParsedRecipe,
    factor: float,
    overrides: Overrides | None = None,
    *,
    bake_ids: list[str] | None = None,
    oven_ids: list[str] | None = None,
    as_written: Collection[str] = (),
    original: Overridable | None = None,
) -> Scale:
    """The Recipe at ½×, 1× or 2× (spec §5), with the Author's overrides for that scale. 1×
    takes no overrides.

    A Recipe chat's copy (spec-reader-chat §9.1) passes what it must not find from its own,
    edited, Method and References: `bake_ids` and `oven_ids` (the Original's bake time and oven
    temperature References), `original` (the Original's bake time and oven temperature, which
    the overrides replace), and `as_written`, the References the chat changed, which no override
    touches."""
    if factor == 1 or overrides is None:
        overrides = Overrides()
    equipment_items = {e["id"]: e for e in recipe["equipment"]}
    base_id = recipe["base_pan"]["equipment_id"]
    base_item = equipment_items.get(base_id)
    base = (
        None
        if base_item is None
        else BasePan(base_item["name"], base_item["size"], _equipment_type(base_item))
    )
    computed = pan_at_scale(base, factor)

    # Overrides: any one makes the scale available, in the Base pan unless the pan is overridden.
    overridden = overrides.any()
    available = computed.available or overridden
    pan = computed.pan
    if base is not None and overridden:
        pan = overrides.pan or computed.pan or Pan(base.name, base.size)

    if oven_ids is None:
        oven_ids = oven_refs(recipe, "temperature")
    refs = {r["id"]: r for r in recipe["refs"]}
    # The bake time lives only in the Steps: the first duration in a Step that bakes. The
    # Author's bake time override replaces it, and any later Reference with the same value.
    if bake_ids is None:
        bake_ids = bake_refs(recipe)
    base_bake = (refs[bake_ids[0]]["min"], refs[bake_ids[0]]["max"]) if bake_ids else None
    # The first oven temperature is the one the Author overrides; later ones (a lowered oven)
    # keep their distance from it.
    base_oven = refs[oven_ids[0]]["min"] if oven_ids else None
    if original is not None:
        base_bake, base_oven = original.bake_time, original.oven_temperature
    overridable = Overridable(describe_pan(computed), base_bake, base_oven)

    measures: dict[str, dict[str, Amount]] = {}
    hints: dict[str, str] = {}
    lines = {ln["id"]: ln for g in recipe["groups"] for ln in g["lines"]}
    for line_id, line in lines.items():
        measures[line_id] = _scale_line(line, factor)
        hint = _egg_hint(line, measures[line_id].get("count"))
        if hint:
            hints[line_id] = hint

    bake_time = overrides.bake_time or base_bake
    references: dict[str, dict[str, Amount]] = {}
    for ref in recipe["refs"]:
        kind = ref["kind"]
        if kind in ("group", "equipment"):
            continue
        if kind == "ingredient":
            whole = abs(ref["fraction"] - 1) < EPS
            line = lines[ref["target"]]
            references[ref["id"]] = {} if whole else _scale_line(line, factor * ref["fraction"])
            continue
        value = _scale_value_ref(ref, factor)
        is_bake_time = ref["id"] in bake_ids and base_bake == (ref["min"], ref["max"])
        if ref["id"] in as_written:
            references[ref["id"]] = {"": value}
            continue
        if overrides.bake_time and is_bake_time:
            value = replace(value, min=overrides.bake_time[0], max=_one_or_range(*overrides.bake_time)[1])
        if overrides.oven_temperature and base_oven is not None and ref["id"] in oven_ids:
            shift = overrides.oven_temperature - base_oven
            value = replace(
                value,
                min=value.min + shift,
                max=None if value.max is None else value.max + shift,
                convection=None if value.convection is None else value.convection + shift,
            )
        references[ref["id"]] = {"": value}

    equipment: dict[str, Pan] = {}
    for item_id, item in equipment_items.items():
        if item_id == base_id:
            equipment[item_id] = pan or Pan(item["name"], item["size"])
        elif _equipment_type(item) == "counted":
            equipment[item_id] = Pan(item["name"], item["size"], count=max(1, math.ceil(factor)))
        else:
            equipment[item_id] = Pan(item["name"], item["size"])

    stale: tuple[str, ...] = ()
    if overrides.was is not None:
        was = overrides.was
        stale = tuple(
            name
            for name, is_set, then, now in (
                ("pan", overrides.pan is not None, was.pan, overridable.pan),
                ("bake_time", overrides.bake_time is not None, was.bake_time, overridable.bake_time),
                (
                    "oven_temperature",
                    overrides.oven_temperature is not None,
                    was.oven_temperature,
                    overridable.oven_temperature,
                ),
            )
            if is_set and then != now
        )

    return Scale(
        factor=factor,
        available=available,
        reason="" if available else computed.reason,
        pan=pan if available else None,
        untested_warning=available and computed.changed and not overridden,
        opening_note=opening_note(pan) if available else "",
        yield_amount=_yield(recipe, factor, pan),
        bake_time=None if bake_time is None else Amount(*_one_or_range(*bake_time), "min", "min"),
        oven_temperature=overrides.oven_temperature or base_oven,
        measures=measures,
        hints=hints,
        references=references,
        equipment=equipment,
        overridable=overridable,
        stale_overrides=stale,
    )
