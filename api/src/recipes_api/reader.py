"""What a Reader sees of a published Recipe (spec §8 Recipe page, layout D), as JSON for the web
app's `/recipes/<slug>`. Every number is formatted here from the stored scale (spec §3: nothing
is computed in the browser; °C comes from the stored °F here).

`reader_recipe` reads a published Recipe's live content by slug; `recipe_page` is the pure part:
the Recipe at one stored scale, with the Hobbyist Method.

Display rules (spec §8):
- weighed solids: grams first, the volume in brackets; liquids: the volume first, grams in
  brackets; countables: the count first;
- tsp and tbsp never with grams (the line keeps whichever comes first for it), and an amount
  under 1 tbsp (tsp, ½ tbsp, a pinch) never in grams at all;
- at most two kinds of measure on a line; ranges only when the max differs (`recipe_view`);
- a line with no measure reads "Salt, to taste";
- temperatures "350°F (180°C)", oven °C to the nearest 10 (`recipe_view.temperature_text`).

Step text comes as parts: plain text, or a Reference's label with its kind, so the page can set
temperatures and times in bold without parsing anything.
"""

import math
import re
from typing import Any
from urllib.parse import urlparse

from recipes_api.home import times_text
from recipes_api.parse_checks import PLACEHOLDER, ParsedRecipe
from recipes_api.photos import live_photo
from recipes_api.recipe_view import (
    SCALE_LABELS,
    _as_measure,
    amount_text,
    duration_text,
    fraction_text,
    measure_text,
    pan_text,
    reference_labels,
    scale_view,
    temperature_text,
)
from recipes_api.revision_store import Revision, load_revisions
from recipes_api.scales import load_scales
from recipes_api.scaling import Amount, Pan, Scale, under_a_tablespoon
from recipes_api.weight_lookups import USDA_NAME
from recipes_api.working_copy import LIVE, Conn, load_parsed

SPOONS = ("tsp", "tbsp")

Part = dict[str, Any]


# ---------- amounts ----------


def shown_kinds(line: dict[str, Any], amounts: dict[str, Amount], grams: bool = True) -> list[str]:
    """The measures a line shows, first one first: at most two, never grams with a spoon, and
    never grams for an amount under 1 tbsp. With grams off, no grams unless the line has nothing
    else to show."""
    if line["primary"] == "count":
        order = ["count", "weight", "volume"]
    elif line["liquid"]:
        order = ["volume", "weight", "count"]
    else:
        order = ["weight", "volume", "count"]
    kinds = [k for k in order if k in amounts]
    small = under_a_tablespoon(_as_measure(k, a) for k, a in amounts.items())
    if small and len(kinds) > 1 and "weight" in kinds:
        kinds.remove("weight")
    if not grams and len(kinds) > 1 and "weight" in kinds:
        kinds.remove("weight")
    volume = amounts.get("volume")
    if volume is not None and volume.unit in SPOONS and "weight" in kinds:
        kinds.remove(max(("weight", "volume"), key=kinds.index))
    return kinds[:2]


def _text(kind: str, a: Amount) -> str:
    return measure_text(_as_measure(kind, a))


def hint_without_grams(amounts: dict[str, Amount]) -> str:
    """The fractional-egg hint for a page without grams: "whisk 2, use 1½ of them"."""
    count = amounts["count"].min
    return f"whisk {math.ceil(count)}, use {fraction_text(count)} of them"


def line_amount(
    line: dict[str, Any], amounts: dict[str, Amount], hint: str = "", grams: bool = True
) -> str:
    """"260 g (2¼ cups)", "⅞ cup (214 g)", "1 tsp", "3 large"; "" for a line with no measure.
    An egg hint follows ("1½ large: whisk 2, use 75 g")."""
    kinds = shown_kinds(line, amounts, grams)
    if not kinds:
        return ""
    text = _text(kinds[0], amounts[kinds[0]])
    if len(kinds) > 1:
        text += f" ({_text(kinds[1], amounts[kinds[1]])})"
    if hint and not grams and "count" in amounts:
        hint = hint_without_grams(amounts)
    return f"{text}: {hint}" if hint else text


def item_name(line: dict[str, Any], amounts: dict[str, Amount]) -> str:
    """The item, in the plural when it is counted and there is more than one."""
    kinds = shown_kinds(line, amounts)
    if kinds and kinds[0] == "count":
        count = amounts["count"]
        if (count.max or count.min) > 1:
            return str(line["item_plural"])
    return str(line["item"])


def line_name(line: dict[str, Any], amounts: dict[str, Amount]) -> str:
    """The item as the list names it: "Eggs", or "Salt, to taste" for a line with no measure."""
    name = item_name(line, amounts)
    if not amounts and line["no_measure_phrase"]:
        return f"{name}, {line['no_measure_phrase']}"
    return name


# ---------- References ----------


def _value(scale: Scale, ref_id: str) -> Amount | None:
    return scale.references.get(ref_id, {}).get("")


def labels_at(
    recipe: ParsedRecipe, scale: Scale, grams: bool = True, added: list[dict[str, Any]] | None = None
) -> dict[str, dict[str, Any]]:
    """Each Reference's label at a scale, by placeholder ("r3" → {kind, label}), with a
    Revision's own `added` References (Beginner's durations and sizes, which never scale). A
    duration also carries its `minutes` (min, max), for its timer."""
    labels: dict[str, dict[str, Any]] = dict(reference_labels({**recipe, "refs": [*recipe["refs"], *(added or [])]}))
    for ref in added or []:
        if ref["kind"] == "duration":
            labels[ref["id"]] = {**labels[ref["id"]], "minutes": (ref["min"], ref["max"] or ref["min"])}
    lines = {line["id"]: line for g in recipe["groups"] for line in g["lines"]}
    equipment = {e["id"]: e for e in recipe["equipment"]}
    for ref in recipe["refs"]:
        kind, ref_id = ref["kind"], ref["id"]
        value = _value(scale, ref_id)
        if kind == "ingredient":
            line = lines[ref["target"]]
            whole = abs(ref["fraction"] - 1) < 1e-9
            amounts = scale.measures.get(line["id"], {}) if whole else scale.references.get(ref_id, {})
            name = item_name(line, amounts).lower()
            part = "" if whole else line_amount(line, amounts, grams=grams)
            label = f"{name} ({part})" if part else name
        elif kind == "equipment":
            item = equipment[ref["target"]]
            pan = scale.equipment.get(item["id"])
            name = pan.name if pan else item["name"]
            label = f"two {name}s" if pan and pan.count == 2 and pan.cups_used is None else name
        elif value is None:
            continue
        elif kind == "temperature":
            label = temperature_text(
                {"min": value.min, "max": value.max or value.min, "convection": value.convection or 0}
            )
        elif kind == "duration":
            labels[ref_id] = {
                "kind": kind,
                "label": duration_text(value.min, value.max or value.min),
                "minutes": (value.min, value.max or value.min),
            }
            continue
        elif kind == "scaled_amount" or kind == "fixed_amount":
            label = amount_text({"min": value.min, "max": value.max or value.min, "unit": value.unit})
        else:
            continue
        labels[ref_id] = {"kind": kind, "label": label}
    return labels


# Words right after a time that make it an offset rather than a wait: "check {r5} earlier".
# The parse leaves them outside the placeholder (parse_prompt.py), so the Reader can tell.
RELATIVE_AFTER = re.compile(
    r"[\s)]*(earlier|early|sooner|less|fewer|shorter|ahead|beforehand|in advance|ago)\b", re.IGNORECASE
)
# Words right before a time that make it a storage time or a repeat, not one wait: "keeps for
# {r2}", "store up to {r2}", "stir every {r3}". ("after", "at least", "another", "take" and a bare
# "up to", as in "simmer for up to {r2}", come before real waits, so they aren't here.)
NOT_A_WAIT_BEFORE = re.compile(
    r"\b(?:(?:keeps?|keep it|stores?|stored|lasts?|will last)(?:\s+(?:for|up to))?|every|within)\W*$", re.IGNORECASE
)
# A timer is for a wait in the kitchen, overnight at most.
LONGEST_TIMER = 24 * 60


def parts(text: str, labels: dict[str, dict[str, Any]]) -> list[Part]:
    """Step text as parts: {"text"} for plain words, {"text", "kind"} for a Reference, and for a
    duration that is a wait, its `timer` {min, max} in minutes (spec §8)."""
    out: list[Part] = []
    at = 0
    for m in PLACEHOLDER.finditer(text):
        if m.start() > at:
            out.append({"text": text[at : m.start()]})
        label = labels.get(f"r{m[1]}")
        if label is None:
            out.append({"text": m[0]})
        else:
            part: Part = {"text": label["label"], "kind": label["kind"]}
            minutes = label.get("minutes")
            wait = not RELATIVE_AFTER.match(text, m.end()) and not NOT_A_WAIT_BEFORE.search(text, 0, m.start())
            if minutes and 0 < minutes[0] <= minutes[1] <= LONGEST_TIMER and wait:
                part["timer"] = {"min": minutes[0], "max": minutes[1]}
            out.append(part)
        at = m.end()
    if at < len(text):
        out.append({"text": text[at:]})
    return out


def plain(text: str, labels: dict[str, dict[str, Any]]) -> str:
    return "".join(p["text"] for p in parts(text, labels))


# ---------- "You'll need" ----------


def needs(
    recipe: ParsedRecipe, scale: Scale, method: list[dict[str, Any]] | None = None, grams: bool = True
) -> list[list[dict[str, str]]]:
    """Each Step's "You'll need" chips (spec §8) for `method` (Hobbyist's by default): an
    ingredient once, on the first Step naming it; an ingredient never named in a Step on the
    first Step naming its group; group names never; a fraction of a line at every Step that
    uses it, with its own amount."""
    method = recipe["method"] if method is None else method
    refs = {r["id"]: r for r in recipe["refs"]}
    lines = {line["id"]: line for g in recipe["groups"] for line in g["lines"]}
    groups = {g["id"]: g for g in recipe["groups"]}

    def refs_in(step: dict[str, Any]) -> list[dict[str, Any]]:
        texts = [step["text"], *step["substeps"]]
        return [refs[f"r{n}"] for t in texts for n in PLACEHOLDER.findall(t) if f"r{n}" in refs]

    named = {r["target"] for s in method for r in refs_in(s) if r["kind"] == "ingredient"}
    shown: set[str] = set()
    result = []
    for step in method:
        chips: list[dict[str, str]] = []

        def add(line: dict[str, Any], amounts: dict[str, Amount], whole: bool) -> None:
            if whole:
                if line["id"] in shown:
                    return
                shown.add(line["id"])
            chips.append(
                {
                    "amount": line_amount(line, amounts, grams=grams),
                    "item": line_name(line, amounts).lower(),
                }
            )

        for ref in refs_in(step):
            if ref["kind"] == "ingredient":
                line = lines[ref["target"]]
                whole = abs(ref["fraction"] - 1) < 1e-9
                amounts = scale.measures.get(line["id"], {}) if whole else scale.references.get(ref["id"], {})
                add(line, amounts, whole)
            elif ref["kind"] == "group":
                for line in groups[ref["target"]]["lines"]:
                    if line["id"] not in named:
                        add(line, scale.measures.get(line["id"], {}), True)
        result.append(chips)
    return result


# ---------- Sources ----------


def source_name(note: str, url: str | None) -> str:
    """The source's name as the Sources line shows it."""
    if note.startswith(USDA_NAME) or "fdc.nal.usda.gov" in (url or ""):
        return USDA_NAME
    if note.startswith("King Arthur"):
        return "King Arthur Baking weight chart"
    host = urlparse(url or "").hostname or ""
    return host.removeprefix("www.") or note


def line_sources(line: dict[str, Any], kinds: list[str]) -> list[dict[str, Any]]:
    """Where the line's shown looked-up values came from (the Author's own values have none)."""
    found = []
    for m in line["measures"]:
        if m["kind"] in kinds and m.get("source_note"):
            source = {"name": source_name(m["source_note"], m.get("source")), "url": m.get("source")}
            if source not in found:
                found.append(source)
    return found


# ---------- the page ----------


SCALE_WORDS = {0.5: "half", 2.0: "double"}


def scale_choices(recipe: ParsedRecipe, scales: dict[float, Scale]) -> list[dict[str, Any]]:
    """The ½×/1×/2× control: each stored scale, why one is unavailable, and what it makes, in
    which pan and for how long, so the Reader picks by outcome ("2× · 32 brownies")."""
    choices = []
    for f, s in sorted(scales.items()):
        facts = scale_view(recipe, s, None)
        choices.append(
            {
                "factor": f,
                "label": SCALE_LABELS[f],
                "available": s.available,
                "reason": s.reason,
                "makes": facts["yield"],
                "pan": facts["pan"],
                "bake_time": facts["bake_time"],
            }
        )
    return choices


def _a(noun: str) -> str:
    """"a 9×13 pan", "an 8×8 pan", "an 11-inch tart pan"."""
    return f"an {noun}" if re.match(r"(8|11|18)\b|[aeiou]", noun, re.IGNORECASE) else f"a {noun}"


def untested_warning(scale: Scale) -> str:
    """The untested-scale warning (spec §5), or "" when the scale's pan didn't change or the
    Author overrode the scale (both stored as `untested_warning`)."""
    size = SCALE_WORDS.get(scale.factor)
    if not scale.untested_warning or scale.pan is None or size is None:
        return ""
    single = scale.pan.count == 1 and scale.pan.cups_used is None
    pan = _a(pan_text(scale.pan)) if single else pan_text(scale.pan)
    return (
        f"Not tested at {size} size. At this scale it uses {pan}"
        " instead of the original. Watch the bake and check doneness early."
    )


def recipe_page(
    recipe: ParsedRecipe,
    scale: Scale,
    slug: str,
    *,
    level: str = "hobbyist",
    revision: Revision | None = None,
    grams: bool = True,
) -> dict[str, Any]:
    """The Recipe at one stored scale, at `level` (a Beginner or Expert `revision`'s Method, or
    Hobbyist's), with grams or without, as the recipe page shows it."""
    assert (level == "hobbyist") == (revision is None)
    method = recipe["method"] if revision is None else revision.method
    labels = labels_at(recipe, scale, grams, None if revision is None else revision.new_refs)
    facts = scale_view(recipe, scale, None)
    sources = []
    groups = []
    for g in recipe["groups"]:
        lines = []
        for line in g["lines"]:
            amounts = scale.measures.get(line["id"], {})
            found = line_sources(line, shown_kinds(line, amounts, grams))
            if found:
                sources.append({"item": line["item"].lower(), "sources": found})
            lines.append(
                {
                    "amount": line_amount(line, amounts, scale.hints.get(line["id"], ""), grams),
                    "item": line_name(line, amounts),
                    "brand": line["brand"],
                    "prep_note": plain(line["prep_note"], labels),
                    "substitution_note": plain(line["substitution_note"], labels),
                    "optional": line["optional"],
                    "looked_up": bool(found),
                }
            )
        groups.append({"name": g["name"], "lines": lines})
    chips = needs(recipe, scale, method, grams)
    beginner = level == "beginner"
    return {
        "slug": slug,
        "level": level,
        "factor": scale.factor,
        "grams": grams,
        "title": recipe["title"],
        # Hidden at Expert; otherwise exactly as the Author wrote it.
        "headnote": "" if level == "expert" else recipe["headnote"],
        "photo": None,
        "makes": facts["yield"],
        # As on the home cards: "About 1 hr (25 min active)"; the Author's times, never scaled.
        "time": times_text(recipe.get("active_minutes"), recipe.get("total_minutes")),
        # Links to that Category on the home page; "" while it has none.
        "category": recipe["category"]["name"],
        "pan": facts["pan"],
        "equipment": [
            pan_text(scale.equipment.get(e["id"], Pan(e["name"], e["size"]))) for e in recipe["equipment"]
        ],
        "groups": groups,
        "sources": sources,
        "untested_warning": untested_warning(scale),
        "method_sources": revision.sources if beginner and revision is not None else [],
        "opening_note": scale.opening_note,
        "method": [
            {
                "number": n,
                "of": len(method),
                "parts": parts(step["text"], labels),
                "substeps": [
                    {"number": f"{n}.{j}", "parts": parts(sub, labels)}
                    for j, sub in enumerate(step["substeps"], 1)
                ],
                "needs": chips[n - 1],
            }
            for n, step in enumerate(method, 1)
        ],
    }


def published_recipe_id(conn: Conn, slug: str) -> int | None:
    """The id of the published Recipe with `slug`; None for a draft, an unpublished or archived
    Recipe, or an unknown slug."""
    row = conn.execute(
        "select id from recipes where slug = %s and state = 'published'", (slug,)
    ).fetchone()
    return None if row is None else int(row[0])


def reader_recipe(
    conn: Conn, slug: str, factor: float = 1.0, level: str = "hobbyist", grams: bool = True
) -> dict[str, Any] | None:
    """A published Recipe's page at `factor` and `level`, from its live content, with the
    scales and levels the Reader can pick. None unless it is published and has that scale
    available and that level written (a Publish needs both Revisions, so only a bad request
    misses)."""
    recipe_id = published_recipe_id(conn, slug)
    if recipe_id is None:
        return None
    recipe = load_parsed(conn, recipe_id, LIVE)
    if recipe is None:
        return None
    scales = load_scales(conn, recipe_id, LIVE)
    if factor not in scales or not scales[factor].available:
        return None
    revision = None
    if level != "hobbyist":
        revision = load_revisions(conn, recipe_id, LIVE).get(level)
        if revision is None:
            return None
    page = recipe_page(recipe, scales[factor], slug, level=level, revision=revision, grams=grams)
    return {
        **page,
        # The live photo's file names (`large`, `small`) or None; the route makes them URLs.
        "photo": live_photo(conn, recipe_id),
        "scales": scale_choices(recipe, scales),
        "levels": written_levels(conn, recipe_id),
        # "By <byline>" (spec §17).
        "byline": byline(conn, recipe_id),
    }


def byline(conn: Conn, recipe_id: int) -> str:
    row = conn.execute(
        "select a.byline from recipes r join authors a on a.user_id = r.author_id where r.id = %s", (recipe_id,)
    ).fetchone()
    assert row is not None
    text: str = row[0]
    return text


def written_levels(conn: Conn, recipe_id: int) -> list[str]:
    """The levels a Reader can pick, in the control's order: Hobbyist, and each Revision the
    live content has."""
    rows = conn.execute(
        "select r.level::text from method_revisions r join recipe_contents c on c.id = r.content_id"
        " where c.recipe_id = %s and c.role = %s",
        (recipe_id, LIVE),
    ).fetchall()
    written = {row[0] for row in rows}
    return [level for level in ("beginner", "hobbyist", "expert") if level == "hobbyist" or level in written]

