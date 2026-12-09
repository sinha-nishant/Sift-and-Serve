"""Clean-up of Processing's answer by code, before its checks run (spec §4.1).

- an amount under 1 tbsp (tsp, ½ tbsp, a pinch) has no weight: grams are dropped from it. Only
  code applies this: the prompt asks Processing to keep every weight the Author gives, as a
  model told to drop small weights also dropped some that weren't small ("5 teaspoons (18g)");
- a value Reference with max 0 (the schema's "unused" sentinel) is a single value: max = min;
- a pan is matched (the prompt asks for this too; this makes it hold whatever the model answers) by its shape and size, never its material: "9 by 7 glass pan", "9x7 glass
  baking dish" and "9 x 7 inch pan" are all the rectangular pan, size "9x7". Sizes are written
  the way the Standard pans write them ("9x7", "8x8", "9 inch").
"""

import copy
import re
from typing import Any

from recipes_api.parse_checks import TARGET_KINDS, ParsedRecipe, RawRecipe, lines_of
from recipes_api.parse_prompt import COUNTED, EQUIPMENT_NAMES, PAN_SIZES, POTS, TOOLS
from recipes_api.scaling import under_a_tablespoon

# ---------- no grams under 1 tbsp ----------


def drop_small_weights(line: dict[str, Any]) -> None:
    """No grams on a line whose amount is under 1 tbsp; its primary moves to what is left."""
    measures = line["measures"]
    if not any(m["kind"] == "weight" for m in measures) or not under_a_tablespoon(measures):
        return
    line["measures"] = [m for m in measures if m["kind"] != "weight"]
    if line["primary"] == "weight":
        kinds = {m["kind"] for m in line["measures"]}
        line["primary"] = "volume" if "volume" in kinds else "count"


# ---------- pans by shape and size ----------

_NUMBER = r"(\d+(?:\.\d+)?)"
_INCHES = r"""(?:\s*(?:"|”|″|-?\s*in(?:ch(?:es)?)?\b\.?))?"""
# "9x7", "9 x 7 inch", "9 by 7", '9" × 7"', "9-inch by 7-inch".
_TWO_SIDES = re.compile(rf"{_NUMBER}{_INCHES}\s*(?:x|×|by)\s*{_NUMBER}{_INCHES}", re.I)
# "9 inch", "9-inch", '9"', "9".
_ONE_SIDE = re.compile(rf"^{_NUMBER}{_INCHES}$", re.I)

STANDARD_SIZES = {size for sizes in PAN_SIZES.values() for size in sizes}
NOT_PANS = {*COUNTED, *POTS, *TOOLS}

# Words that say what a pan is made of or how dark it is: never part of matching.
MATERIAL = re.compile(
    r"\b(glass|pyrex|ceramic|stoneware|porcelain|earthenware|metal|aluminum|aluminium|steel"
    r"|stainless|non-?stick|cast[- ]iron|enamel(?:ed)?|silicone|disposable|foil|dark|light"
    r"|oven-?proof|baking|inch(?:es)?)\b",
    re.I,
)
PAN_WORD = re.compile(r"\b(pan|dish|tin|tray|casserole|sheet|baker|mou?ld)s?\b", re.I)
SHAPES = [
    (re.compile(r"\bhalf[- ]sheet\b|\bsheet\b|\btray\b", re.I), "half sheet pan"),
    (re.compile(r"\bsquare\b", re.I), "square pan"),
    (re.compile(r"\brect(?:angle|angular)?\b|\boblong\b|\bcasserole\b", re.I), "rectangular pan"),
    (re.compile(r"\bround\b", re.I), "round pan"),
    (re.compile(r"\bloaf\b", re.I), "loaf pan"),
    (re.compile(r"\bbundt\b", re.I), "bundt pan"),
    (re.compile(r"\btube\b|\bangel food\b", re.I), "tube pan"),
    (re.compile(r"\bspringform\b", re.I), "springform pan"),
]


def _number(text: str) -> str:
    return f"{float(text):g}"


def pan_size(size: str) -> str:
    """A pan size as the Standard pans write it: "9 by 7", "7 x 9 inch" → "9x7" (the sides in
    the order a Standard size has them, else as written); "9-inch", '9"' → "9 inch"."""
    text = " ".join(size.split())
    if found := _TWO_SIDES.search(text):
        a, b = _number(found[1]), _number(found[2])
        return next((s for s in (f"{a}x{b}", f"{b}x{a}") if s in STANDARD_SIZES), f"{a}x{b}")
    if found := _ONE_SIDE.match(text):
        return f"{_number(found[1])} inch"
    return text


def _owner(size: str) -> str | None:
    """The one pan on the list that comes in this Standard size, if exactly one does."""
    owners = [name for name, sizes in PAN_SIZES.items() if size in sizes]
    return owners[0] if len(owners) == 1 else None


def canonical_pan(name: str, size: str) -> str:
    """The list's name for a pan, from its shape and size; the material never matters. A name
    that isn't a pan, or a pan that can't be told, is returned as it is (the checks flag it)."""
    key = " ".join(name.lower().split())
    two_sides = bool(_TWO_SIDES.fullmatch(size))
    if key in PAN_SIZES:
        # A listed pan given another pan's Standard size ("square pan" 9x13) is that pan.
        owner = _owner(size) if two_sides and size not in PAN_SIZES[key] else None
        return owner or key
    if key in EQUIPMENT_NAMES:
        return key
    words = MATERIAL.sub(" ", key)
    if not PAN_WORD.search(words):
        return name
    # Two sides tell the shape ("9x7" is the rectangular pan); one ("9 inch") may be a round
    # pan or a pie dish, so only a shape word decides then.
    if two_sides and (owner := _owner(size)):
        return owner
    for shape, pan in SHAPES:
        if shape.search(words):
            return pan
    return name


def match_pan(item: dict[str, Any]) -> None:
    """One Equipment item, its size and its name made canonical (a size written only in the
    name, "9x7 glass pan", moves to the size)."""
    if item["name"].strip().lower() in NOT_PANS:
        return
    size = item["size"]
    if not size.strip() and (in_name := _TWO_SIDES.search(item["name"])):
        size = in_name[0]
    item["size"] = pan_size(size)
    item["name"] = canonical_pan(item["name"], item["size"])
    if item["name"] == "half sheet pan" and not item["size"]:
        # A cookie sheet or baking tray is the half sheet, which has one size.
        item["size"] = "13x18"


def clean_parsed(parsed: ParsedRecipe) -> RawRecipe:
    """A copy of Processing's answer with the rules above applied."""
    recipe = dict(copy.deepcopy(parsed))
    for line in lines_of(recipe):
        drop_small_weights(line)
    for ref in recipe["refs"]:
        if ref["kind"] not in TARGET_KINDS and ref["max"] == 0 and ref["min"] > 0:
            ref["max"] = ref["min"]
    for item in recipe["equipment"]:
        match_pan(item)
    return recipe
