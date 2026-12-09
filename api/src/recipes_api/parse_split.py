"""Split Processing: the pasted text → a Recipe in stages, each with its own prompt and form,
joined by code (spec §4.1). On when PROCESSING_PIPELINE=split; otherwise Processing is one call.

    basics ‖ ingredients  →  method  →  review (only when code finds something left over)

- basics: title, headnote, yield, Category.
- ingredients: the lines, each starting from the Author's line copied exactly (`source_line`),
  their measures as written (code adds parts up, converts units, picks a volume:
  `measures_from_parts`), the References their notes need, and list lines that are actions.
- method (medium effort): Equipment, Base pan, the Steps and their References, given the lines.
- code joins them, cleans the result (`clean_parsed`), runs the parse checks and looks for Author
  sentences missing from the parse (`dropped_sentences`). Failures are fed back to one retry of
  the method stage, and of the ingredients stage first when they are about the lines; the better
  answer is kept.
- review, only when code finds lines no Step uses, ingredient words left plain
  (`unreferenced_names`) or number words left plain (`plain_numbers`): the model judges each, and
  code applies a fix only when its text matches the Step exactly.

A stage whose answer can't be used (cut off, not the form) is asked again once; a review that
fails leaves the parse as it was. Every stage runs on Processing's model.
"""

import copy
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from recipes_api.ai import AIClient, AIError, AIResult, Effort
from recipes_api.parse_checks import (
    RawRecipe,
    all_texts,
    check_parse,
    failure_count,
    failures,
    is_storable,
    shape_errors,
    unreferenced_names,
)
from recipes_api.parse_cleanup import clean_parsed
from recipes_api.parse_prompt import RECIPE_SCHEMA
from recipes_api.parse_stages import (
    BASICS_PROMPT,
    BASICS_SCHEMA,
    INGREDIENTS_PROMPT,
    INGREDIENTS_SCHEMA,
    METHOD_PROMPT,
    METHOD_SCHEMA,
    REVIEW_PROMPT,
    REVIEW_SCHEMA,
)
from recipes_api.progress import ProgressBatcher

logger = logging.getLogger("uvicorn.error")

UNUSABLE_RESULT = "Processing didn't produce a recipe the app can store."
STOP_PROBLEMS = {
    "max_tokens": "The AI's answer was cut off.",
    "refusal": "The AI declined to process this text.",
}
# The method stage reads the whole Recipe against its lines: worth more thought than the rest.
STAGE_EFFORT: dict[str, Effort] = {"basics": "low", "ingredients": "low", "method": "medium", "review": "low"}
# Failed checks about the lines: the ingredients stage is asked again before the method stage.
INGREDIENT_CHECKS = {"repeated_measure_kinds", "bad_measures", "item_names_not_clean"}


class StageFailed(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class SplitOutcome:
    recipe: RawRecipe
    failed_checks: list[str]
    calls: list[AIResult]


# ---------- amounts: code does the arithmetic ----------

TSP = {"tsp": 1.0, "tbsp": 3.0, "cup": 48.0, "ml": 0.2, "l": 200.0, "pinch": 0.125}
GRAMS = {"g": 1.0, "kg": 1000.0, "oz": 28.35, "lb": 453.6}
UNIT_WORDS = {
    "teaspoon": "tsp", "teaspoons": "tsp", "tsps": "tsp", "tablespoon": "tbsp", "tablespoons": "tbsp",
    "tbsps": "tbsp", "cups": "cup", "gm": "g", "gms": "g", "gram": "g", "grams": "g", "pinches": "pinch",
    "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml", "ounce": "oz",
    "ounces": "oz", "pound": "lb", "pounds": "lb", "liter": "l", "litre": "l", "liters": "l", "litres": "l",
}  # fmt: skip
SPOON_PLURAL = {"tsp": "tsp", "tbsp": "tbsp", "cup": "cups"}


def _unit(unit: str) -> str:
    unit = unit.strip().lower().rstrip(".")
    return UNIT_WORDS.get(unit, unit)


def _measurable(x: float) -> bool:
    """A value a cook can measure: a multiple of ⅛ or of ⅓."""
    return any(abs(x * d - round(x * d)) < 0.02 for d in (8, 3))


def combine(measure: dict[str, Any]) -> dict[str, Any] | None:
    """One measure written in parts → the Recipe's measure: units converted, parts added up.
    None when a unit isn't one the app knows for its kind."""
    parts = [{**p, "unit": _unit(p["unit"])} for p in measure["parts"]]
    if not parts:
        return None
    kind = measure["kind"]
    if kind == "count":
        part = parts[0]
        unit = part["unit"] or "whole"  # "4 eggs": a count with no word
        plural = measure["unit_plural"] if part["unit"] and measure["unit_plural"] else unit
        return {"kind": kind, "min": part["min"], "max": part["max"] or part["min"], "unit": unit, "unit_plural": plural}
    table = TSP if kind == "volume" else GRAMS
    if any(p["unit"] not in table for p in parts):
        return None
    low = sum(p["min"] * table[p["unit"]] for p in parts)
    high = sum((p["max"] or p["min"]) * table[p["unit"]] for p in parts)
    if kind == "weight":
        return {"kind": kind, "min": round(low, 2), "max": round(high, 2), "unit": "g", "unit_plural": "g"}
    spoons = [p["unit"] for p in parts if p["unit"] in SPOON_PLURAL]
    if spoons:
        unit = spoons[0]  # the Author's own (first) spoon or cup unit
    else:  # ml or a pinch on its own
        unit = "cup" if low >= TSP["cup"] / 4 - 1e-9 else "tbsp" if low >= TSP["tbsp"] - 1e-9 else "tsp"
    return {
        "kind": kind,
        "min": round(low / TSP[unit], 4),
        "max": round(high / TSP[unit], 4),
        "unit": unit,
        "unit_plural": SPOON_PLURAL[unit],
    }


def pick_volume(volumes: list[dict[str, Any]], from_ml: list[bool]) -> dict[str, Any]:
    """Of several volumes for one line: not one from ml; then a measurable value, in the largest
    unit where it is at least ⅓ ("1 tbsp (3 tsp)" → 1 tbsp; "1/3 cup (5.5 tbsp)" → ⅓ cup;
    "0.25 tbsp (¾ tsp)" → ¾ tsp)."""
    pool = [v for v, ml in zip(volumes, from_ml) if not ml] or volumes
    measurable = [v for v in pool if _measurable(v["min"])]
    big_enough = [v for v in measurable if v["min"] >= 1 / 3 - 0.01]
    if big_enough:
        return max(big_enough, key=lambda v: TSP[v["unit"]])
    return (measurable or pool)[0]


def measures_from_parts(measures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A line's measures as written → at most one of each kind, as the Recipe stores them."""
    by_kind: dict[str, list[tuple[dict[str, Any], bool]]] = {}
    for m in measures:
        combined = combine(m)
        if combined is not None:
            from_ml = all(_unit(p["unit"]) == "ml" for p in m["parts"])
            by_kind.setdefault(combined["kind"], []).append((combined, from_ml))
    out = []
    for kind, found in by_kind.items():
        if kind == "volume" and len(found) > 1:
            out.append(pick_volume([c for c, _ in found], [ml for _, ml in found]))
        else:
            out.append(found[0][0])
    return out


# ---------- what code finds left over ----------

_WORD = re.compile(r"[a-z]{4,}")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in _WORD.findall(text.lower())}


def dropped_sentences(source: str, recipe: RawRecipe, ingredient_lines: list[str]) -> list[str]:
    """Author sentences, outside the ingredient lines, whose words are mostly missing from the
    parse (title, headnote, Steps, notes, names). Short ones (under 6 words of 4+ letters) are
    left out: headings and amounts aren't sentences to keep."""
    taken = {x.strip() for x in ingredient_lines}
    have = _words(
        " ".join(
            [recipe["title"], recipe["headnote"]]
            + [t for s in recipe["method"] for t in [s["text"], *s["substeps"]]]
            + [x[k] for g in recipe["groups"] for x in g["lines"] for k in ("item", "prep_note", "substitution_note")]
            + [g["name"] for g in recipe["groups"]]
            + [e["name"] for e in recipe["equipment"]]
            + [m["source_text"] for m in recipe["moved_actions"]]
        )
    )
    out = []
    for raw in source.splitlines():
        line = _LINK.sub(r"\1", raw).strip()
        if not line or raw.strip() in taken:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            words = _words(sentence)
            if len(words) >= 6 and len(words - have) / len(words) > 0.5:
                out.append(sentence)
    return out


NUMBER_WORDS = re.compile(
    r"\b(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|"
    r"forty|half an?|a half|a quarter|a couple of|a few)(?:\s+(?:or|to)\s+(?:two|three|four|five|ten))?\s+"
    r"(?:more\s+|additional\s+|extra\s+)?(?:minutes?|hours?|seconds?|days?|cups?|tablespoons?|teaspoons?"
    r"|inch(?:es)?|degrees)\b(?:\s+or\s+(?:two|three|four|five))?",
    re.I,
)


MINUTES = {"min": 1.0, "mins": 1.0, "minute": 1.0, "minutes": 1.0, "h": 60.0, "hr": 60.0, "hrs": 60.0, "hour": 60.0,
           "hours": 60.0, "s": 1 / 60, "sec": 1 / 60, "secs": 1 / 60, "second": 1 / 60, "seconds": 1 / 60,
           "day": 1440.0, "days": 1440.0}  # fmt: skip


def number_ref(kind: str, low: float, high: float, unit: str) -> dict[str, Any] | None:
    """A value Reference from the review's answer, in the units the Recipe stores (durations in
    minutes, sizes in inches); None when its unit can't be."""
    high = high or low
    unit = unit.strip().lower()
    if kind == "duration":
        if unit not in MINUTES:
            return None
        low, high, unit = low * MINUTES[unit], high * MINUTES[unit], "min"
    elif kind == "size":
        if unit not in ("inch", "inches", "in", '"'):
            return None
        unit = "inch"
    return {"kind": kind, "target": "", "fraction": 0, "min": low, "max": high, "unit": unit, "convection": 0}


def _texts(recipe: RawRecipe) -> dict[str, tuple[dict[str, Any], int | None]]:
    """Each Step and Sub-step by where it is ("step 3", "step 3.2"): its Step, and which Sub-step."""
    out: dict[str, tuple[dict[str, Any], int | None]] = {}
    for i, step in enumerate(recipe["method"], 1):
        out[f"step {i}"] = (step, None)
        for j in range(len(step["substeps"])):
            out[f"step {i}.{j + 1}"] = (step, j)
    return out


def plain_numbers(recipe: RawRecipe) -> list[str]:
    """Number words before a unit left as plain words in Steps ("step 4: “a minute or two”")."""
    found = []
    for where, (step, j) in _texts(recipe).items():
        text = step["text"] if j is None else step["substeps"][j]
        found += [f"{where}: “{m[0]}”" for m in NUMBER_WORDS.finditer(text)]
    return found


def unused_lines(recipe: RawRecipe) -> list[dict[str, Any]]:
    """Lines no Step uses: no Reference in a Step to the line, nor to its group before the line's
    own first one (a group Reference after that means what was made from it: "add the glaze")."""
    targets = {r["id"]: r["target"] for r in recipe["refs"] if r["kind"] in ("ingredient", "group")}
    order = [
        targets[m]
        for s in recipe["method"]
        for t in [s["text"], *s["substeps"]]
        for m in re.findall(r"\{(r\d+)\}", t)
        if m in targets
    ]
    first: dict[str, int] = {}
    for i, target in enumerate(order):
        first.setdefault(target, i)
    unused = []
    for g in recipe["groups"]:
        line_first = min((first[x["id"]] for x in g["lines"] if x["id"] in first), default=None)
        group_uses = g["id"] in first and (line_first is None or first[g["id"]] <= line_first)
        unused += [x for x in g["lines"] if x["id"] not in first and not group_uses]
    return unused


# ---------- the stages ----------


class _Split:
    def __init__(self, ai: AIClient, source: str, categories: list[str], progress: ProgressBatcher) -> None:
        self.ai = ai
        self.source = source
        self.categories = categories
        self.progress = progress
        self.calls: list[AIResult] = []
        self._lock = threading.Lock()

    def call(self, label: str, system: str, schema: dict[str, Any], user: str, quiet: bool = False) -> dict[str, Any]:
        """One stage's answer, asked again once when it can't be used. Raises StageFailed."""
        problem = ""
        for attempt in range(2):
            started = time.monotonic()
            try:
                result = self.ai.stream_json(
                    system=system,
                    user=user if not problem else f"{user}\n\n---\nYour previous answer couldn't be used ({problem}); answer again.",
                    schema=schema,
                    on_thinking=(lambda _: None) if quiet else self.progress.thinking,
                    on_text=(lambda _: None) if quiet else self.progress.json,
                    on_retry=(lambda _: None) if quiet else self.progress.retrying,
                    effort=STAGE_EFFORT[label],
                )
            except AIError as exc:
                raise StageFailed(exc.message) from exc
            with self._lock:
                self.calls.append(result)
            if not quiet:
                self.progress.flush()
            logger.info(
                "Processing %s: %.0f s, %d in / %d out tokens, about $%.4f, stop_reason %s",
                label, time.monotonic() - started, result.input_tokens, result.output_tokens, result.cost,
                result.stop_reason,
            )  # fmt: skip
            if result.stop_reason != "end_turn":
                problem = STOP_PROBLEMS.get(str(result.stop_reason), UNUSABLE_RESULT)
                if result.stop_reason == "refusal":
                    break
                continue
            try:
                data = json.loads(result.text)
            except json.JSONDecodeError:
                problem = "it wasn't valid JSON"
                continue
            if errors := shape_errors(data, schema):
                problem = "it didn't fit the form: " + "; ".join(errors[:5])
                continue
            assert isinstance(data, dict)
            return data
        logger.warning("Processing %s stage unusable: %s", label, problem)
        raise StageFailed(problem if problem in STOP_PROBLEMS.values() else UNUSABLE_RESULT)

    def pasted(self) -> str:
        return f"Pasted recipe:\n\n{self.source}"

    @staticmethod
    def fix_note(found: dict[str, list[str]]) -> str:
        if not found:
            return ""
        lines = "\n".join(f"- {name}: {'; '.join(items)}" for name, items in found.items())
        return f"\n\n---\nA previous attempt failed these checks; fix them:\n{lines}"

    def basics(self) -> dict[str, Any]:
        existing = ", ".join(self.categories) or "(none yet: propose one)"
        user = f"Existing Categories: {existing}\n\n{self.pasted()}"
        return self.call("basics", BASICS_PROMPT, BASICS_SCHEMA, user, quiet=True)

    def ingredients(self, found: dict[str, list[str]]) -> dict[str, Any]:
        self.progress.start_attempt("Reading the ingredients…" if not found else "Fixing the ingredients…")
        answer = self.call("ingredients", INGREDIENTS_PROMPT, INGREDIENTS_SCHEMA, self.pasted() + self.fix_note(found))
        return self.finish_ingredients(answer)

    def finish_ingredients(self, answer: dict[str, Any]) -> dict[str, Any]:
        """Measures added up and converted; References no note uses dropped (this stage's are
        only for its notes); lines back in the Author's order."""
        ing: dict[str, Any] = json.loads(json.dumps(answer))
        notes = " ".join(
            x[k] for g in ing["groups"] for x in g["lines"] for k in ("prep_note", "substitution_note", "no_measure_phrase")
        )
        used = set(re.findall(r"\{(r\d+)\}", notes))
        ing["refs"] = [r for r in ing["refs"] if r["id"] in used]
        for g in ing["groups"]:
            for line in g["lines"]:
                line["measures"] = measures_from_parts(line["measures"])
                kinds = {m["kind"] for m in line["measures"]}
                if not kinds:
                    line["primary"] = "none"
                elif line["primary"] not in kinds:
                    line["primary"] = "count" if "count" in kinds else "volume" if "volume" in kinds else "weight"
        return self.reorder(ing)

    def reorder(self, ing: dict[str, Any]) -> dict[str, Any]:
        """Lines back in the Author's order (where each source_line is in the text), numbered
        i1, i2… again, with the notes' References following them. Unchanged when a line can't be
        found."""

        def position(line: dict[str, Any]) -> int:
            text = re.sub(r"^[\s*•\-]+", "", line["source_line"]).strip()[:40]
            return self.source.find(text) if text else -1

        if any(position(x) < 0 for g in ing["groups"] for x in g["lines"]):
            return ing
        rename = {}
        n = 1
        for g in ing["groups"]:
            g["lines"].sort(key=position)
            for line in g["lines"]:
                rename[line["id"]] = f"i{n}"
                line["id"] = f"i{n}"
                n += 1
        for ref in ing["refs"]:
            if ref["kind"] == "ingredient":
                ref["target"] = rename.get(ref["target"], ref["target"])
        return ing

    def method(self, ing: dict[str, Any], found: dict[str, list[str]]) -> dict[str, Any]:
        self.progress.start_attempt("Reading the method…" if not found else "Fixing what the checks found…")
        groups = [
            {
                "id": g["id"],
                "name": g["name"],
                "lines": [{k: x[k] for k in ("id", "item", "prep_note", "substitution_note", "measures")} for x in g["lines"]],
            }
            for g in ing["groups"]
        ]
        first = 1 + max((int(r["id"][1:]) for r in ing["refs"] if r["id"][1:].isdigit()), default=0)
        user = (
            self.pasted()
            + "\n\n---\nIngredient groups and lines (done; reference them by id):\n"
            + json.dumps(groups, ensure_ascii=False)
            + "\n\naction_lines (make each a Step at the start, and record it in moved_actions): "
            + json.dumps(ing["action_lines"], ensure_ascii=False)
            + f"\n\nNumber your References from r{first}."
            + self.fix_note(found)
        )
        return self.call("method", METHOD_PROMPT, METHOD_SCHEMA, user)

    @staticmethod
    def join(basics: dict[str, Any], ing: dict[str, Any], met: dict[str, Any]) -> RawRecipe:
        """One Recipe from the three answers; a method Reference id that a note already took is
        renumbered."""
        refs = list(ing["refs"])
        taken = {r["id"] for r in refs}
        rename = {}
        n = 1 + max((int(i[1:]) for i in taken if i[1:].isdigit()), default=0)
        for ref in met["refs"]:
            if ref["id"] in taken:
                while f"r{n}" in taken:
                    n += 1
                rename[ref["id"]] = f"r{n}"
            taken.add(rename.get(ref["id"], ref["id"]))
            refs.append({**ref, "id": rename.get(ref["id"], ref["id"])})

        def renamed(text: str) -> str:
            return re.sub(r"\{(r\d+)\}", lambda m: "{" + rename.get(m[1], m[1]) + "}", text)

        method = [{"text": renamed(s["text"]), "substeps": [renamed(t) for t in s["substeps"]]} for s in met["method"]]
        missing = (["yield"] if not basics["yield"]["quantity"] else []) + [
            f"equipment not in list: {tool}" for tool in met["not_in_list"]
        ]
        recipe: RawRecipe = {
            **basics,
            "equipment": met["equipment"],
            "base_pan": {
                "equipment_id": met["base_pan"]["equipment_id"],
                "added_words": renamed(met["base_pan"]["added_words"]),
            },
            "groups": [
                {"id": g["id"], "name": g["name"], "lines": [{k: v for k, v in x.items() if k != "source_line"} for x in g["lines"]]}
                for g in ing["groups"]
            ],
            "refs": refs,
            "method": method,
            "moved_actions": met["moved_actions"],
            "unused_lines": [],
            "missing": missing,
        }
        return {k: recipe[k] for k in RECIPE_SCHEMA["properties"]}

    def review(self, recipe: RawRecipe) -> None:
        """Asks about what code found left over, and applies the fixes whose text matches."""
        mentions = unreferenced_names(recipe)
        unused = unused_lines(recipe)
        numbers = plain_numbers(recipe)
        if not mentions and not unused and not numbers:
            return
        self.progress.start_attempt("Checking what's left over…")
        lines = [{"id": x["id"], "item": x["item"], "group": g["name"]} for g in recipe["groups"] for x in g["lines"]]

        def numbered(items: list[str]) -> str:
            return "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1)) or "(none)"

        user = (
            self.pasted()
            + "\n\n---\nThe parse (Steps with References):\n"
            + json.dumps({"method": recipe["method"], "refs": recipe["refs"], "lines": lines}, ensure_ascii=False)
            + "\n\nPlain mentions (n. where: “word”):\n" + numbered(mentions)
            + "\n\nLines no Step uses:\n" + ("\n".join(f"{x['id']} {x['item']}" for x in unused) or "(none)")
            + "\n\nNumbers left plain (n. where: “words”):\n" + numbered(numbers)
        )  # fmt: skip
        try:
            out = self.call("review", REVIEW_PROMPT, REVIEW_SCHEMA, user)
        except StageFailed as exc:
            logger.warning("Processing review skipped: %s", exc.message)
            return
        unused_ids = {x["id"] for x in unused}
        recipe["unused_lines"] = [u for u in out["unused_lines"] if u["line_id"] in unused_ids]
        texts = _texts(recipe)
        line_ids = {x["id"] for x in lines}
        next_id = 1 + max((int(r["id"][1:]) for r in recipe["refs"]), default=0)

        def apply(where: str, word: str, fixed_text: str, ref: dict[str, Any]) -> None:
            nonlocal next_id
            place = texts.get(where)
            if place is None or "{new}" not in fixed_text:
                return
            step, j = place
            old = step["text"] if j is None else step["substeps"][j]
            before, _, after = fixed_text.partition("{new}")
            middle = old[len(before) : len(old) - len(after)] if len(before) + len(after) <= len(old) else ""
            if not (old.startswith(before) and old.endswith(after) and word.lower() in middle.lower() and len(middle) <= 40):
                return
            rid = f"r{next_id}"
            next_id += 1
            recipe["refs"].append({"id": rid, **ref})
            fixed = fixed_text.replace("{new}", "{" + rid + "}")
            if j is None:
                step["text"] = fixed
            else:
                step["substeps"][j] = fixed

        def found_at(items: list[str], n: float) -> str | None:
            return items[int(n) - 1] if float(n).is_integer() and 1 <= n <= len(items) else None

        for v in out["mentions"]:
            mention = found_at(mentions, v["n"])
            if mention and v["verdict"] == "ingredient" and v["line_id"] in line_ids:
                ref = {"kind": "ingredient", "target": v["line_id"], "fraction": 1, "min": 0, "max": 0, "unit": "", "convection": 0}
                apply(mention.split(":")[0], v["word"], v["fixed_text"], ref)
        for v in out["numbers"]:
            number = found_at(numbers, v["n"])
            if number and v["is_amount"] and v["min"] > 0:
                where, _, words = number.partition(": ")
                if (value := number_ref(v["kind"], v["min"], v["max"], v["unit"])) is not None:
                    apply(where, words.strip("“”").split()[0], v["fixed_text"], value)
        # Mentions judged a mixture or something else: cleared in their text as it now stands.
        now = dict(all_texts(recipe))
        recipe["cleared_mentions"] = [
            {"text": now[where], "word": word}
            for v in out["mentions"]
            if v["verdict"] != "ingredient" and (mention := found_at(mentions, v["n"]))
            for where, _, quoted in [mention.partition(": ")]
            if where in now and (word := quoted.strip("“”"))
        ]

    def run(self) -> SplitOutcome:
        with ThreadPoolExecutor(1, thread_name_prefix="processing-basics") as pool:
            basics_future = pool.submit(self.basics)
            ing = self.ingredients({})
            basics = basics_future.result()
        found: dict[str, list[str]] = {}
        best: tuple[int, RawRecipe, dict[str, list[str]]] | None = None
        for attempt in range(2):
            try:
                met = self.method(ing, found)
            except StageFailed:
                if best is None:
                    raise
                break  # the retry failed: the first answer is kept
            recipe = clean_parsed(self.join(basics, ing, met))
            checks = check_parse(recipe, self.source)
            found = failures(checks)
            source_lines = [x["source_line"] for g in ing["groups"] for x in g["lines"]]
            if dropped := dropped_sentences(self.source, recipe, source_lines):
                found["author_text_dropped"] = [f"“{d}” is missing: keep every sentence the Author wrote" for d in dropped]
            count = failure_count(checks) + len(dropped)
            if best is None or count <= best[0]:
                best = (count, recipe, checks)
            if not found or attempt == 1:
                break
            logger.info("Processing checks failed, retrying once: %s", ", ".join(found))
            about_lines = bool(INGREDIENT_CHECKS & set(found)) or any(
                not where.startswith("step ") for where in found.get("stray_digits", [])
            )
            if about_lines:
                try:
                    ing = self.ingredients(found)
                except StageFailed:
                    break
        assert best is not None
        _, recipe, checks = best
        if not is_storable(checks):
            logger.warning("Processing result can't be stored: %s", failures(checks))
            raise StageFailed(UNUSABLE_RESULT)
        reviewed = copy.deepcopy(recipe)
        self.review(reviewed)
        reviewed_checks = check_parse(reviewed, self.source)
        # A review fix that breaks the structure (it never should) is not kept.
        if is_storable(reviewed_checks):
            recipe, checks = reviewed, reviewed_checks
        return SplitOutcome(recipe, sorted(failures(checks)), self.calls)


def parse_recipe_split(
    ai: AIClient, source: str, categories: list[str], progress: ProgressBatcher
) -> SplitOutcome:
    """Process `source` in stages. Raises StageFailed with a message for the Author."""
    split = _Split(ai, source, categories, progress)
    try:
        return split.run()
    finally:
        logger.info(
            "Processing spent about $%.4f in %d call(s)", sum(c.cost for c in split.calls), len(split.calls)
        )

