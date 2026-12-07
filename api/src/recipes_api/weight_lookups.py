"""Weight lookups: the Publishing stage after Processing that fills in missing weights and
volumes, each with its source (spec §4.2, §3 Ingredient lines, §6 Phase 1).

Which lines (`needed_lookups`):
- a liquid with a volume and no weight gets grams;
- a weighed ingredient with no volume (and no count) gets a volume;
- a line with no measure ("to taste") gets nothing, and a value the Author wrote is never
  replaced: a lookup only adds the missing kind.

How (`find_density`), once per ingredient however many lines name it:
- water is arithmetic (1 ml weighs 1 g), with no call;
- step 1, `WeightSearch`: Chat Completions with the Gateway's web search, strict JSON
  `{grams_per_cup, usda_entry, source_url, basis}`. It asks for USDA FoodData Central's entry
  for the exact ingredient first (linked on fdc.nal.usda.gov), another source only when USDA
  has none;
- step 2, if search fails: Haiku picks the most similar King Arthur weight chart row (an enum of
  the row names, the same ingredient preferred), and the chart is the source;
- if that fails too, the line keeps what the Author wrote and Review lists it. A lookup never
  blocks publishing.

`GatewaySearch` is the real search; tests use a fake. The chart call goes through `ai.AIClient`.
"""

import json
import logging
import re
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx2

from recipes_api.ai import (
    API_KEY_ENV,
    GATEWAY_BASE_URL,
    PROCESSING_MODEL,
    READ_TIMEOUT,
    RETRY_DELAYS,
    AIClient,
    AIError,
    retry_after,
)
from recipes_api.parse_checks import PLACEHOLDER, ParsedRecipe, lines_of

logger = logging.getLogger("uvicorn.error")

CUP_ML = 236.6
CUPS_PER_UNIT = {"cup": 1.0, "tbsp": 1 / 16, "tsp": 1 / 48}
WATER_NOTE = "Arithmetic: 1 ml of water weighs 1 g, so 1 cup (236.6 ml) is 236.6 g."
KING_ARTHUR_CHART_URL = "https://www.kingarthurbaking.com/learn/ingredient-weight-chart"
CHART_FILE = Path(__file__).with_name("king_arthur_weight_chart.json")
# A found weight per cup outside this is a misread page, not an ingredient (popped corn is about
# 5 g a cup, honey about 340 g).
PLAUSIBLE_GRAMS_PER_CUP = (2.0, 1000.0)

Find = Literal["weight", "volume"]


# ---------- which lines need a lookup ----------


@dataclass(frozen=True)
class Need:
    line_id: str
    # The line's item ("Water"), and what to look up ("Dark chocolate, chopped").
    item: str
    query: str
    find: Find
    # The Author's measure the new one is converted from.
    have: dict[str, Any]

    @property
    def is_water(self) -> bool:
        return self.item.strip().lower() == "water"


def describe(line: dict[str, Any]) -> str:
    """What to look up: the item with its brand and prep note ("Dark chocolate, chopped")."""
    text = line["item"].strip()
    if line["brand"].strip():
        text += f" ({line['brand'].strip()})"
    prep = " ".join(PLACEHOLDER.sub(" ", line["prep_note"]).split())
    return f"{text}, {prep}" if prep else text


def needed_lookups(recipe: ParsedRecipe) -> list[Need]:
    needs = []
    for line in lines_of(recipe):
        by_kind = {m["kind"]: m for m in line["measures"]}
        if line["liquid"] and "volume" in by_kind and "weight" not in by_kind:
            needs.append(Need(line["id"], line["item"], describe(line), "weight", by_kind["volume"]))
        elif "weight" in by_kind and "volume" not in by_kind and "count" not in by_kind:
            needs.append(Need(line["id"], line["item"], describe(line), "volume", by_kind["weight"]))
    return needs


# ---------- converting with a weight per cup ----------


def round_grams(grams: float) -> float:
    """Whole grams, or one decimal under 10 g (spec §5)."""
    return float(round(grams)) if grams >= 10 else round(grams, 1)


def round_volume(cups: float) -> tuple[float, str]:
    """A measuring amount: cups to the nearest ¼ or ⅓ from ¼ cup up; under that, tbsp to the
    nearest ¼ tbsp, or tsp to the nearest ⅛ tsp."""
    if cups >= 0.25 - 1e-9:
        return round_in(cups, "cup"), "cup"
    if cups * 16 >= 1:
        return round_in(cups, "tbsp"), "tbsp"
    return max(round_in(cups, "tsp"), 0.125), "tsp"


def round_in(cups: float, unit: str) -> float:
    """`cups` as an amount of `unit`, rounded by that unit's rule."""
    if unit == "cup":
        grid = [Fraction(n, 4) for n in range(1, int(cups * 4) + 3)]
        grid += [Fraction(n, 3) for n in range(1, int(cups * 3) + 3)]
        return round(float(min(grid, key=lambda f: abs(float(f) - cups))), 4)
    if unit == "tbsp":
        return round(cups * 16 * 4) / 4
    return round(cups * 48 * 8) / 8


def converted(need: Need, grams_per_cup: float) -> dict[str, Any] | None:
    """The missing measure, from the Author's one; None if it rounds to nothing."""
    have = need.have
    lo, hi = float(have["min"]), float(have["max"])
    if need.find == "weight":
        cups = CUPS_PER_UNIT[have["unit"]]
        g_lo, g_hi = round_grams(lo * cups * grams_per_cup), round_grams(hi * cups * grams_per_cup)
        if g_lo <= 0:
            return None
        return {"kind": "weight", "min": g_lo, "max": max(g_lo, g_hi), "unit": "g", "unit_plural": "g"}
    v_lo, unit = round_volume(lo / grams_per_cup)
    # A range is shown in its low end's unit ("3–5 tbsp", not "3 tbsp–⅓ cup").
    v_hi = round_in(hi / grams_per_cup, unit)
    if v_lo <= 0:
        return None
    return {
        "kind": "volume",
        "min": v_lo,
        "max": max(v_lo, v_hi),
        "unit": unit,
        "unit_plural": unit if unit != "cup" else "cups",
    }


# ---------- finding a weight per cup ----------


@dataclass(frozen=True)
class Density:
    grams_per_cup: float
    # A page's URL; None for arithmetic.
    source: str | None
    # One line on where the number came from, for the Author's Review.
    note: str
    cost: float = 0.0


class SearchFailed(Exception):
    pass


def _no_retry_listener(delay: float) -> None:
    pass


class WeightSearch(Protocol):
    def grams_per_cup(
        self, item: str, on_retry: Callable[[float], None] = _no_retry_listener
    ) -> Density:
        """Search the web for the weight of one US cup of `item`. `on_retry` hears about each
        wait before another attempt (as `ai.AIClient.stream_json`'s does), so the stage's
        last-progress time keeps moving. Raises SearchFailed."""
        ...


USDA_NAME = "USDA FoodData Central"
SEARCH_SYSTEM = (
    "You find how many grams one US cup (236.6 ml) of a baking ingredient weighs. Search the"
    " web. First find USDA FoodData Central's entry for the exact ingredient (for whole milk,"
    ' "Milk, whole, 3.25% milkfat"; not a similar food) whose portions give grams for 1 cup, 1'
    " tbsp or 1 fl oz. SR Legacy entries usually list these household portions. Then usda_entry"
    " is that entry's description, exactly as USDA writes it, and source_url is that same"
    " entry's own page on fdc.nal.usda.gov (https://fdc.nal.usda.gov/food-details/<FDC"
    " ID>/nutrients), never a site that copies it. Entries for the same food under other FDC"
    " IDs (Foundation, Branded) can list different grams, so the FDC ID must be the one whose"
    " portion you quote. Use another source only when USDA FoodData Central has no entry for"
    " this ingredient: then usda_entry is empty, and prefer King Arthur Baking or the"
    " manufacturer over unit-converter sites. basis is the portion the page lists, briefly"
    ' ("1 cup = 244 g").'
    " If you find only a density in g/ml, multiply by 236.6; grams per tablespoon, by 16;"
    " grams per fl oz, by 8."
)
SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["grams_per_cup", "usda_entry", "source_url", "basis"],
    "properties": {
        "grams_per_cup": {"type": "number"},
        "usda_entry": {"type": "string"},
        "source_url": {"type": "string"},
        "basis": {"type": "string"},
    },
}
# USDA's own entry pages, either the current form or the older `fdc-app.html#/...` one.
USDA_ENTRY_URL = re.compile(r"https?://fdc\.nal\.usda\.gov/\S*food-details/\d+")
SEARCH_MAX_TOKENS = 32_000
# The whole stage: once past this, the remaining lines are left for the Author (Review lists
# them), so a slow Gateway can't hold a background worker for long.
STAGE_BUDGET_SECONDS = 300.0


def search_answer(body: dict[str, Any]) -> Density:
    """The search call's answer, checked. A USDA FoodData Central answer must link USDA's own
    entry page, and its note names USDA and the entry. Raises SearchFailed."""
    try:
        choice = body["choices"][0]
        finish, content = choice["finish_reason"], choice["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise SearchFailed("no answer") from None
    if finish != "stop":
        raise SearchFailed(f"finish_reason {finish}")
    try:
        data = json.loads(content)
        grams, url = float(data["grams_per_cup"]), str(data["source_url"]).strip()
        entry, basis = " ".join(str(data["usda_entry"]).split()), " ".join(str(data["basis"]).split())
    except (TypeError, ValueError, KeyError):
        raise SearchFailed("the answer isn't the JSON asked for") from None
    low, high = PLAUSIBLE_GRAMS_PER_CUP
    if not low <= grams <= high:
        raise SearchFailed(f"implausible {grams} g per cup")
    if not re.match(r"https?://[^\s/]+\.[^\s]+$", url):
        raise SearchFailed("no source URL")
    if not basis:
        raise SearchFailed("no basis")
    if entry and not USDA_ENTRY_URL.match(url):
        raise SearchFailed("a USDA entry without its FoodData Central page")
    note = f"{USDA_NAME}, {entry}: {basis}" if entry else basis
    usage = body.get("usage") or {}
    cost = usage.get("cost") if isinstance(usage, dict) else None
    return Density(grams, url, note, float(cost or 0))


class GatewaySearch:
    """The real search: Haiku with the Gateway's `vercel:parallel_search`, through Chat
    Completions. Timeouts, 429 and 5xx are retried twice, as the AI client retries (2 s, then
    8 s, or the Gateway's capped `retry-after`); each attempt times out well inside the 60 s
    that marks a stage stuck."""

    def __init__(
        self,
        api_key: str,
        http: httpx2.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._key = api_key
        self._http = http or httpx2.Client(timeout=httpx2.Timeout(READ_TIMEOUT, connect=10.0))
        self._sleep = sleep

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "GatewaySearch | None":
        key = env.get(API_KEY_ENV)
        return cls(key) if key else None

    def _request(self, item: str) -> dict[str, Any]:
        return {
            "model": PROCESSING_MODEL,
            "max_tokens": SEARCH_MAX_TOKENS,
            "reasoning": {"effort": "low"},
            "messages": [
                {"role": "system", "content": SEARCH_SYSTEM},
                {"role": "user", "content": item},
            ],
            "tools": [{"type": "vercel:parallel_search", "config": {"mode": "fast"}}],
            "tool_choice": "required",
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "weight_per_cup", "strict": True, "schema": SEARCH_SCHEMA},
            },
        }

    def grams_per_cup(
        self, item: str, on_retry: Callable[[float], None] = _no_retry_listener
    ) -> Density:
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                response = self._http.post(
                    f"{GATEWAY_BASE_URL}/v1/chat/completions",
                    json=self._request(item),
                    headers={"authorization": f"Bearer {self._key}"},
                )
            except httpx2.TransportError as exc:  # includes timeouts
                logger.warning("Weight search unreachable: %s", type(exc).__name__)
                wait = None
            except httpx2.HTTPError as exc:
                raise SearchFailed(type(exc).__name__) from None
            else:
                if response.status_code == 200:
                    try:
                        return search_answer(response.json())
                    except ValueError:
                        raise SearchFailed("the answer isn't JSON") from None
                status, wait = response.status_code, retry_after(response.headers)
                # Status only: never the request, whose headers hold the key.
                logger.warning("Weight search answered %s", status)
                if status != 429 and status < 500:
                    raise SearchFailed(f"HTTP {status}")
            if attempt == len(RETRY_DELAYS):
                break
            delay = wait if wait is not None else RETRY_DELAYS[attempt]
            on_retry(delay)
            self._sleep(delay)
            on_retry(0.0)
        raise SearchFailed("unavailable")


# ---------- the King Arthur chart fallback ----------


@dataclass(frozen=True)
class ChartRow:
    name: str
    volume: str
    grams: str
    grams_per_cup: float


_UNIT_WORDS = {"cup": "cup", "cups": "cup", "tablespoon": "tbsp", "tablespoons": "tbsp",
               "teaspoon": "tsp", "teaspoons": "tsp"}  # fmt: skip


def _number(text: str) -> float:
    """"2 1/4" → 2.25, "1/2" → 0.5, "140 to 170" → 155 (a range's middle)."""
    if " to " in text:
        lo, hi = text.split(" to ", 1)
        return (_number(lo) + _number(hi)) / 2
    return float(sum(Fraction(part) for part in text.split()))


def chart_row(entry: dict[str, str]) -> ChartRow | None:
    """A chart entry with a weight per cup, or None for one that can't give it ("1 large" egg,
    rows the page's markup split badly)."""
    name = entry["item"].strip()
    if not name[:1].isalpha() or name.count("(") != name.count(")"):
        return None
    match = re.match(r"(\d+(?: \d+/\d+)?|\d+/\d+) (cups?|tablespoons?|teaspoons?)\b", entry["volume"])
    if match is None:
        return None
    try:
        cups = _number(match[1]) * CUPS_PER_UNIT[_UNIT_WORDS[match[2]]]
        grams = _number(entry["grams"])
    except (ValueError, ZeroDivisionError):
        return None
    return ChartRow(name, entry["volume"], entry["grams"], grams / cups)


@cache
def chart() -> dict[str, ChartRow]:
    rows: dict[str, ChartRow] = {}
    for entry in json.loads(CHART_FILE.read_text()):
        row = chart_row(entry)
        if row is not None and row.name not in rows:
            rows[row.name] = row
    return rows


CHART_SYSTEM = (
    "Pick the row of King Arthur Baking's ingredient weight chart whose weight per cup is most"
    " similar to the given baking ingredient. If the chart lists the same ingredient (in any"
    " wording), pick that. Otherwise pick by similar texture and density, not a similar name."
)


def chart_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["match", "why"],
        "properties": {"match": {"type": "string", "enum": list(chart())}, "why": {"type": "string"}},
    }


def chart_density(
    ai: AIClient, item: str, on_retry: Callable[[float], None] = _no_retry_listener
) -> Density | None:
    """The most similar chart row's weight, with the chart as the source; None if the call fails
    or its answer can't be used."""
    try:
        result = ai.stream_json(
            system=CHART_SYSTEM,
            user=item,
            schema=chart_schema(),
            on_thinking=lambda _: None,
            on_text=lambda _: None,
            on_retry=on_retry,
        )
    except AIError as exc:
        logger.warning("Chart lookup for %r failed: %s", item, exc.message)
        return None
    if result.stop_reason != "end_turn":
        logger.warning("Chart lookup for %r stopped: %s", item, result.stop_reason)
        return None
    try:
        row = chart()[json.loads(result.text)["match"]]
    except (ValueError, KeyError, TypeError):
        logger.warning("Chart lookup for %r gave no chart row", item)
        return None
    note = f"King Arthur weight chart, closest row: {row.name}, {row.volume} = {row.grams} g"
    return Density(row.grams_per_cup, KING_ARTHUR_CHART_URL, note, result.estimated_cost)


def find_density(
    need: Need,
    search: WeightSearch | None,
    ai: AIClient,
    on_retry: Callable[[float], None] = _no_retry_listener,
) -> Density | None:
    """The ingredient's weight per cup, or None. Never raises: whatever goes wrong with one
    ingredient leaves only its lines as the Author wrote them."""
    if need.is_water:
        return Density(CUP_ML, None, WATER_NOTE)
    if search is not None:
        try:
            return search.grams_per_cup(need.query, on_retry)
        except SearchFailed as exc:
            logger.info("Weight search for %r failed (%s); using the chart", need.query, exc)
        except Exception:
            logger.exception("Weight search for %r broke; using the chart", need.query)
    try:
        return chart_density(ai, need.query, on_retry)
    except Exception:
        logger.exception("Chart lookup for %r broke", need.query)
        return None


# ---------- the whole stage, without the database ----------


@dataclass(frozen=True)
class Found:
    line_id: str
    measure: dict[str, Any]
    source: str | None
    note: str


def lookup_weights(
    recipe: ParsedRecipe,
    search: WeightSearch | None,
    ai: AIClient,
    progress: Callable[[str], None] = lambda _: None,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[Found]:
    """The measures to add, each as soon as it is found (so the caller can save it then), one
    lookup per distinct ingredient. Lines whose lookup failed, or that the stage's time budget
    didn't reach, are left out (Review lists them)."""
    needs = needed_lookups(recipe)
    names = list(dict.fromkeys(n.query.lower() for n in needs if not n.is_water))
    densities: dict[str, Density | None] = {}
    spent = 0.0
    deadline = clock() + STAGE_BUDGET_SECONDS
    for need in needs:
        key = "water" if need.is_water else need.query.lower()
        if key not in densities:
            text = f"Looking up {need.query}"
            if not need.is_water:
                text += f" ({names.index(key) + 1} of {len(names)})"
                if clock() > deadline:
                    logger.warning("Weight lookups ran out of time before %r", need.query)
                    densities[key] = None
                    continue
                progress(text)

            def retrying(delay: float, text: str = text) -> None:
                progress(f"{text}: trying again…")

            densities[key] = find_density(need, search, ai, retrying)
            spent += getattr(densities[key], "cost", 0.0)
        density = densities[key]
        measure = converted(need, density.grams_per_cup) if density else None
        if density is not None and measure is not None:
            yield Found(need.line_id, measure, density.source, density.note)
    logger.info(
        "Weight lookups: %d line(s), %d ingredient(s), about $%.4f", len(needs), len(names), spent
    )
