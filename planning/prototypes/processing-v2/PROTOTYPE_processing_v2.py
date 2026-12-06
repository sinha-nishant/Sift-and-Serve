"""PROTOTYPE — throwaway. Processing v2: the updated Processing prompt, schema and checks (spec §3, §4.1, §4.4,
§6 Must fix / Check), run on four real recipes in parallel.

Run:  python3 -I PROTOTYPE_processing_v2.py            (all four)
      python3 -I PROTOTYPE_processing_v2.py Nankhatai  (names containing that text)
Writes out/<recipe>.json and report.html next to this file. Stdlib only; reuses _call/obj/arr/qty/line_amount
from ../revision-prompts/PROTOTYPE_revision_prompts.py (which reads the Gateway key from .env).
"""
import sys, json, re, html, subprocess, time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "revision-prompts"))
import PROTOTYPE_revision_prompts as old  # noqa: E402  (_call, obj, arr, qty, line_amount)

ROOT = Path("/Users/nishantsinha/Projects/Recipes")
OUT = HERE / "out"; OUT.mkdir(exist_ok=True)
MAX_TOKENS = 48000
EFFORT = "low"
CATEGORIES = ["Cookies", "Brownies & Bars", "Breads", "Cakes"]
RECIPES = [
    ROOT / "Brownie Recipe To Share.md",
    ROOT / "Pao de Queijo.rtf",
    HERE.parent / "beginner-models/eval/recipes/Nankhatai.md",
    HERE.parent / "beginner-models/eval/recipes/Pecan Sticky Buns.md",
]

# ---------- Equipment list (spec §3) ----------
PANS = {  # name -> allowed sizes
    "square pan": ["8x8", "9x9"], "rectangular pan": ["9x13"], "half sheet pan": ["13x18"],
    "round pan": ["8 inch", "9 inch"], "loaf pan": ["9x5"], "bundt pan": [], "tube pan": [], "springform pan": [],
}
COUNTED = {"muffin tin"}
TOOLS = ["food scale", "stand mixer", "hand mixer", "food processor", "food thermometer", "sieve", "cooling rack",
         "parchment paper", "rolling pin", "pastry brush"]
EQUIPMENT_NAMES = list(PANS) + sorted(COUNTED) + TOOLS
def eq_type(name): return "shaped pan" if name in PANS else "counted" if name in COUNTED else "other"

# ---------- schema (strict: no nullables/unions, sentinels instead; additionalProperties false via obj()) ----------
S = lambda: {"type": "string"}
N = lambda: {"type": "number"}
B = lambda: {"type": "boolean"}
E = lambda *v: {"type": "string", "enum": list(v)}
obj, arr = old.obj, old.arr

STEP = obj({"text": S(), "substeps": arr(S())})
RECIPE_SCHEMA = obj({
    "title": S(),
    "headnote": S(),
    "yield": obj({"quantity": N(), "unit": S(), "unit_plural": S(), "kind": E("pieces", "servings", "amount", "whole_items")}),
    "category": obj({"name": S(), "is_new": B()}),
    "times": arr(obj({"kind": E("prep", "bake", "rest", "proof", "chill"), "min_minutes": N(), "max_minutes": N()})),
    "equipment": arr(obj({"id": S(), "name": S(), "size": S()})),  # name checked in code (an enum made the grammar too large)
    "base_pan": obj({"equipment_id": S(), "proposed_reason": S()}),  # proposed iff reason != "" (fewer booleans: grammar limit)
    "groups": arr(obj({"id": S(), "name": S(), "lines": arr(obj({
        "id": S(), "item": S(), "item_plural": S(), "brand": S(), "prep_note": S(), "substitution_note": S(),
        "optional": B(), "liquid": B(), "no_measure_phrase": S(),
        "primary": E("weight", "volume", "count", "none"),
        "measures": arr(obj({"kind": E("weight", "volume", "count"), "min": N(), "max": N(), "unit": S(), "unit_plural": S()})),
    }))})),
    "refs": arr(obj({
        "id": S(),
        "kind": E("ingredient", "group", "equipment", "temperature", "duration", "fixed_amount", "size"),
        "target": S(), "fraction": N(), "min": N(), "max": N(), "unit": S(), "convection": N(),
    })),
    "method": arr(STEP),
    "moved_actions": arr(obj({"source_text": S(), "step_number": N()})),
    "missing": arr(S()),
})

PROCESSING_SYSTEM = f"""You do Processing: you turn an Author's pasted baking recipe into a structured Recipe. You are a careful transcriber, not an editor.

IDs: Ingredient groups g1, g2…; Ingredient lines i1, i2…; Equipment e1, e2…; References r1, r2… .

TITLE AND HEADNOTE
- title: the recipe's name (no markdown).
- headnote: the Author's introductory paragraph(s) before the ingredients, copied EXACTLY, character for character: no grammar fixes, no unit changes, keep its digits, no placeholders. A title, or an ingredient-list heading like "Tuned Ingredients (Serves 12)", is not a headnote. "" if there is none.

YIELD
- quantity, unit (singular), unit_plural, kind: "pieces" (30 cookies, 9 buns), "servings" ("serves 8" → unit "serving"), "amount" (2 cups), "whole_items" (1 loaf, 1 cake). A heading such as "(Serves 12)" counts.
- If the text never states it: quantity 0, unit "", unit_plural "", kind "pieces", and add "yield" to missing. Never guess.

CATEGORY
- The user message lists the existing Categories. Pick the one that fits (name exactly as listed, is_new false). Only if none fits, propose a short new name with is_new true.

INGREDIENTS
- Keep the Author's Ingredient groups and their order; a recipe without headings has one group named "". Group names drop markdown and counts.
- item is English only: drop translations in brackets or in other scripts ("Pure Ghee (शुद्ध घी)" → "Ghee"; "Chopped Pistachios (कटा हुआ पिस्ता)" → "Pistachios"). Keep a foreign term that is the established baking name (ganache, tangzhong).
- item carries no state words: temperature or condition words (hot, cold, warm, lukewarm, room temperature, softened, melted, browned, toasted, crushed, chopped, minced, grated, sifted, beaten, peeled, sliced, ripe, fresh) go to prep_note in the Author's words ("hot water" → item "Water", prep_note "hot"; "2.5 cups toasted pecans, crushed" → item "Pecans", prep_note "toasted, crushed"). Words naming a different product stay ("Powdered sugar", "Dark brown sugar", "Instant dry yeast", "Low-moisture mozzarella cheese"). Product details like "63%" stay in item.
- item_plural: plural of item for counts above one ("Egg" → "Eggs"); same as item for mass nouns.
- brand: brand or maker ("Guittard", "Diamond Crystal") or "".
- prep_note: every note the Author attaches to the line, in their words ("softened. Add gradually.", "remainder for egg wash", "roasted in the milk and oil"); else "". Never drop Author text. A prep note comes only from the ingredient line itself: never copy an action from the Method into it (a Step that sifts the flour does not make "sifted" a prep note).
- substitution_note: the Author's own swap advice for that line ("can also use the same amount of vanilla extract"); else "". Swap advice never goes in the Method.
- optional: true only if the Author says so.
- liquid: true for things poured and measured by volume (water, milk, oil, honey, syrups, extracts, pastes, juice, cream); else false.
- measures: at most ONE weight (unit "g"), ONE volume (unit "tsp", "tbsp" or "cup" — never "ml"), ONE count (unit like "large", "whole", "clove"). Prefer cups over ml: when the Author gives ml and a cup/tbsp/tsp amount keep only the latter ("200ml (3/4 cup + 2 tbsp)" → volume 0.875 cup); ml alone is converted (240 ml = 1 cup, 15 ml = 1 tbsp, 5 ml = 1 tsp). Two volumes for the same line → keep the cleanest one ("1 tbsp (3 tsp)" → 1 tbsp; "0.25 tbsp ≈ 0.82 tsp (≈ 3/4 tsp)" → 0.75 tsp). "a pinch" = 0.125 tsp. min = the amount; max = min unless the Author gives a range. unit_plural on every measure ("cup" → "cups", "clove" → "cloves"; same as unit for "g", "tsp", "tbsp", "large").
- A line with no measure: measures [], primary "none", no_measure_phrase = the Author's short phrase ("to taste", "for dusting"). Otherwise no_measure_phrase "".
- primary: "count" for countables (eggs); "volume" for liquids measured by volume and anything in tsp/tbsp; otherwise "weight".
- Never add a weight or volume the Author did not give (not even for water: the app does that arithmetic). Drop totals the Author computed ("components total ≈ 234 g").

ACTIONS WRITTEN IN THE INGREDIENT LIST
- A line in the ingredient list that is an action with its own time, temperature or Equipment ("Toast the pecans on a baking pan for 10 minutes") is not an Ingredient line or a note. Make it a Step at the START of the Method, in the order needed (before any Step needing its result; before the first Step if nothing else must come first), with References like any Step. Record it in moved_actions: source_text = the Author's line exactly, step_number = the 1-based number of that new Step.
- State words on a line ("toasted, crushed", "melted", "browned") are not actions: they stay prep notes.

EQUIPMENT — the predefined list only (use these exact names; size in "size", "" when the text gives none)
- Pans: "square pan" (size "8x8" or "9x9"), "rectangular pan" ("9x13"), "half sheet pan" ("13x18"), "round pan" ("8 inch" or "9 inch"), "loaf pan" ("9x5"), "muffin tin" (size in cups, e.g. "12 cups"), "bundt pan", "tube pan", "springform pan".
- A cookie sheet, baking sheet, baking tray, sheet pan, or a "baking pan" used to toast or bake small pieces IS the "half sheet pan", size "13x18".
- Tools: "food scale", "stand mixer", "hand mixer", "food processor", "food thermometer", "sieve", "cooling rack", "parchment paper", "rolling pin", "pastry brush". A spice grinder, or the word "pulse", means the "food processor". An "electric hand mixer" is the "hand mixer".
- NOT Equipment (plain words in Steps, never References, never in missing): a dough hook (part of the stand mixer), knives, bowls, pots, saucepans, a pan used on the stove, whisks, spatulas, scoops, plastic wrap, towels, serving trays, the oven, the stove.
- Any other tool that matters (kitchen torch, piping bag, bench scraper): plain words in the Step AND add "equipment not in list: <tool>" to missing.
- List each item once and reuse its id.

BASE PAN
- base_pan.equipment_id = id of the pan the Recipe bakes in (a shaped pan or a muffin tin), or "none" when nothing bakes in a pan (frosting, ganache, sauce). A pan used only for toasting nuts is not the Base pan when another pan holds the bake.
- A pan named for the bake without a size ("Line pan with parchment paper", "the pan"): that IS a named pan, not a proposal. Pick its most likely type, keep size "" (never guess a size), proposed_reason "".
- If a Step puts anything in the oven and the text names no pan at all: propose one, add it to equipment, and set proposed_reason = one short sentence why. Cookies, balls and other shaped pieces → "half sheet pan" "13x18". Otherwise proposed_reason "".

REFERENCES — the core rule
Every number, and every mention of an ingredient, an Ingredient group or a piece of Equipment, in Steps, Sub-steps, prep notes and Substitution notes is a Reference placeholder {{rN}}. Afterwards those texts contain NO digits outside placeholders (number words that are amounts, times or lengths become placeholders too: "a quarter inch", "a tablespoon", "a minute or two"). The headnote keeps its digits and gets no placeholders.
Fields: target, fraction, min, max, unit, convection. Unused fields: target "", fraction 0, min 0, max 0, unit "", convection 0.
- ingredient: target = line id. fraction 1 = the whole line ("add the date syrup"); a part of the line as a fraction of it ("half the sugar" → 0.5; brushing "5 tbsp (70g)" of a "10 tablespoon (140g)" butter line → 0.5; "1 tablespoon" of a "½ cup" line → 0.125). It renders as the item name, plus the amount when fraction ≠ 1, so write "brush with {{r9}}", never "brush with 5 tbsp {{r9}}"; when a Step repeats the line's whole amount ("5 tablespoons (110g) of water") use fraction 1 and drop the amount words.
- group: target = group id ("the dry ingredients", "the tangzhong ingredients", "the cinnamon sugar mixture").
- equipment: target = equipment id ("the pan", "the stand mixer", "a sieve"). The size is never repeated in the Step ("In a 9x9 inch baking pan" → "In the {{r4}}").
- temperature: unit "F", min, max (= min unless a range), convection = the convection temperature or 0. "375F. 360F with convection" is ONE reference. Celsius is dropped when Fahrenheit is given ("400°F (200°C)" → one reference, no Celsius words) and converted when alone. Reuse the id for the same temperature.
- duration: unit "min", min and max in minutes ("1.5 hours" → 90; "45-60 mins" → 45/60; "a minute or two" → 1/2). The placeholder replaces the WHOLE time phrase including any article or number words: "a minute or two earlier" → "{{r5}} earlier"; "for 10 minutes" → "for {{r6}}". Never leave "a {{r}}" or "the {{r}}" before a duration.
- fixed_amount: a measured quantity that is not an Ingredient line and never scales: water for a double boiler ("1-2 cups of water" → "{{r5}} of water", min 1, max 2, unit "cup"), "1 tbsp at a time", a "1 tablespoon scoop", "balls that are 30g each", "no more than a tablespoon", percentages ("50%": unit "%"). unit is only a measuring unit (cup, tbsp, tsp, g, %), and the placeholder replaces the number and that unit. For a count of things, or when a word sits between the number and the unit, unit is "" and the placeholder replaces ONLY the number, keeping every other word: "score 4 cuts" → "score {{r6}} cuts"; "rows of 3"; "9 equal-sized buns" → "{{r7}} equal-sized buns"; "approximately 4 heaping cups" → "approximately {{r8}} heaping cups".
  The thing a fixed amount measures is not an Ingredient line: "1-2 cups of water" for a double boiler, and later "heat the water" meaning that same water, never point at a Water line (that later mention stays plain words).
- size: a length in inches that never scales; unit "inch"; renders like 2″. "20” long" → "{{r7}} long"; "¼” thick"; "2” rolls"; "3” apart"; "a quarter inch around the borders" → "{{r8}} around the borders"; "1-inch cubes" → "{{r9}} cubes".
A placeholder replaces the words it renders as: "add the {{r3}}", not "add the date syrup {{r3}}".
An ingredient mentioned by a shorter or different name is still that line's reference: "the cardamom seeds" for a "Cardamom powder" line, "the AP flour" for "All-purpose flour", "the cheeses" for two cheese lines ("{{r4}} and {{r5}}"), "the eggs". Only a mixture made in an earlier Step ("the pistachio and cardamom mix", "the dough") stays plain words.
Every reference is used at least once; reuse an id when the same thing is meant again.

METHOD
- Keep the Author's wording, meaning, order and every note, tip and warning. Fix only basic grammar (agreement, plurals, missing articles, punctuation) without changing intent. Do not add, remove or simplify anything.
- No bold, italic or other markdown (keep the words; keep the Author's capitals).
- Numbered sub-items become Sub-steps (one level only). A Method heading over several instructions ("Glaze", "Dough Shaping") becomes one Step whose text is the heading and whose Sub-steps are its instructions; a heading over a single instruction ("Oven temp") becomes just that instruction.
- A note on an Ingredient group heading ("do not mix the butter with the sugar yet!") is kept in the Step that first uses that group.
- Notes and tips at the end of the text (storage, variations, serving ideas) become a final Step.

TIMES (minutes; only kinds that apply)
- bake: the baking durations. proof: yeast dough rising. chill: refrigerating or freezing. rest: other passive waits (dough resting, standing, cooling or setting). prep: active hands-on work.
- Fill bake, proof, chill and rest from the Steps' duration References (sum them when there are several; min with min, max with max). prep: the Author's stated prep time, else your estimate of the hands-on work, including the active Steps' durations.

MISSING: "yield" if not stated; "equipment not in list: <tool>"; anything else the Author must supply.
"""

# ---------- checks ----------
PH = re.compile(r"\{(r\d+)\}")
STATE_WORDS = ["hot", "cold", "warm", "lukewarm", "room temperature", "softened", "melted", "browned", "toasted", "crushed",
               "chopped", "minced", "grated", "sifted", "beaten", "peeled", "sliced", "ripe"]
OVEN = re.compile(r"\b(oven|bake|baking|roast)\b", re.I)

def lines_of(r): return [l for g in r["groups"] for l in g["lines"]]
def step_texts(r):
    for i, s in enumerate(r["method"], 1):
        yield f"step {i}", s["text"]
        for j, x in enumerate(s["substeps"], 1): yield f"step {i}.{j}", x
def note_texts(r):
    for l in lines_of(r):
        for k in ("prep_note", "substitution_note", "no_measure_phrase"):
            if l[k]: yield f"{l['id']} {k}", l[k]
def all_texts(r): return list(step_texts(r)) + list(note_texts(r))

def check_processing(r, source):
    refs = {x["id"]: x for x in r["refs"]}
    texts = all_texts(r)
    used = {m for _, t in texts for m in PH.findall(t)}
    line_ids = {l["id"] for l in lines_of(r)}; grp_ids = {g["id"] for g in r["groups"]}; eq_ids = {e["id"] for e in r["equipment"]}
    valid = {"ingredient": line_ids, "group": grp_ids, "equipment": eq_ids}
    bad_targets = [f"{x['id']} ({x['kind']}→{x['target']})" for x in r["refs"] if x["kind"] in valid and x["target"] not in valid[x["kind"]]]
    bad_targets += [f"{x['id']} fraction {x['fraction']}" for x in r["refs"] if x["kind"] == "ingredient" and not (0 < x["fraction"] <= 1)]
    bad_units = [f"{x['id']} {x['kind']} unit {x['unit']!r}" for x in r["refs"]
                 if (x["kind"] == "temperature" and x["unit"] != "F") or (x["kind"] == "size" and x["unit"] != "inch")
                 or (x["kind"] == "duration" and x["unit"] != "min")]
    article_before_duration = [w for w, t in texts for m in re.finditer(r"\b(a|an|the)\s+\{(r\d+)\}", t, re.I)
                               if refs.get(m[2], {}).get("kind") == "duration"]
    stray = [f"{w}: {t}" for w, t in texts if re.search(r"\d", PH.sub("", t))]
    vols = [l["item"] for l in lines_of(r) if sum(m["kind"] == "volume" for m in l["measures"]) > 1]
    ml = [l["item"] for l in lines_of(r) for m in l["measures"] if m["unit"].lower() in ("ml", "l", "liter", "litre")]
    bad_item = [l["item"] for l in lines_of(r)
                if re.search(r"[^\x00-\x7F’'éèêàâçñüöäîïôûÉ%\-]", l["item"]) or "(" in l["item"]
                or any(re.search(rf"(?<![\w-]){w}(?![\w-])", l["item"], re.I) for w in STATE_WORDS)]
    emphasis = [w for w, t in texts if re.search(r"\*\*|__|(?<![\w\\])[*_](?=\w)", t)]
    headnote_ok = (r["headnote"] == "") or (r["headnote"] in source)
    eq_bad_size = [f"{e['name']} {e['size']!r}" for e in r["equipment"]
                   if e["size"] and e["name"] in PANS and PANS[e["name"]] and e["size"] not in PANS[e["name"]]]
    eq_not_listed = [e["name"] for e in r["equipment"] if e["name"] not in EQUIPMENT_NAMES]
    n = len(r["method"])
    bad_moves = [m["source_text"] for m in r["moved_actions"] if not (1 <= m["step_number"] <= n)]
    return {
        "undefined_placeholders": sorted(used - set(refs)),
        "unused_refs": sorted(set(refs) - used),
        "bad_targets": bad_targets,
        "bad_ref_units": bad_units,
        "article_before_duration": article_before_duration,
        "stray_digits": stray,
        "two_volume_measures": vols,
        "ml_measures": ml,
        "item_names_not_clean": bad_item,
        "markdown_emphasis": emphasis,
        "headnote_not_exact": [] if headnote_ok else [r["headnote"][:120]],
        "pan_size_not_standard": eq_bad_size,
        "moved_action_bad_step": bad_moves,
        "equipment_name_not_in_list": eq_not_listed,
        "ingredient_named_without_reference": unreferenced_names(r),  # heuristic; what survives the retry goes to Check
    }

ADJ = {"all-purpose", "whole", "fine", "dark", "light", "brown", "powdered", "granulated", "unsalted", "salted", "instant",
       "dry", "low-moisture", "black", "kosher", "baking", "fresh", "large", "cold-pressed", "dutch-process", "sea", "pure", "ground"}
def name_variants(r):
    """Names an ingredient line can be mentioned by: full name, plural, and its head noun / first word when that word
    belongs to no other line (so "sugar" is skipped when there are three sugars)."""
    ls = lines_of(r)
    words = lambda l: [w for w in re.split(r"\s+", l["item"].lower()) if w]
    count = {}
    for l in ls:
        for w in set(words(l)): count[w] = count.get(w, 0) + 1
    out = {}
    for l in ls:
        ws = words(l); v = {l["item"].lower(), l["item_plural"].lower()}
        for w in (ws[-1], ws[0]) if ws else ():
            if w not in ADJ and len(w) >= 3 and count.get(w) == 1 and not re.search(r"\d", w): v |= {w, w + "s"}
        out[l["id"]] = v
    return out

def unreferenced_names(r):
    """Ingredient named in a Step or note as plain words (placeholders removed). Goes to the Check list.
    Skips Method headings (a Step with Sub-steps whose text is a short title) and the words right after a
    fixed amount ("{r9} of water" names that amount, not the Water line)."""
    refs = {x["id"]: x for x in r["refs"]}
    variants = name_variants(r); out = []
    heads = {s["text"] for s in r["method"] if s["substeps"] and len(s["text"].split()) <= 5 and not PH.search(s["text"])}
    for w, t in all_texts(r):
        if t in heads: continue
        t = re.sub(r"\{(r\d+)\}\s+of\s+[\w-]+", lambda m: " " if refs.get(m[1], {}).get("kind") == "fixed_amount" else m[0], t)
        plain = PH.sub(" ", t).lower()
        own = w.split()[0]
        for lid, names in variants.items():
            if lid == own: continue
            for name in sorted(names, key=len, reverse=True):
                if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", plain):
                    out.append(f"{w}: “{name}” without a reference"); break
    return sorted(set(out))

def step_order(r):
    """Position of every placeholder's first use in the Method (step, sub-step), for the group-coverage rule."""
    first = {}
    for i, s in enumerate(r["method"]):
        for j, t in enumerate([s["text"]] + s["substeps"]):
            for m in PH.findall(t): first.setdefault(m, (i, j))
    return first

def review_issues(r):
    refs = {x["id"]: x for x in r["refs"]}
    eq = {e["id"]: e for e in r["equipment"]}
    must, chk = [], []
    # Must fix
    y = r["yield"]
    if not y["quantity"] or not y["unit"]: must.append("Missing yield")
    bp = r["base_pan"]["equipment_id"]
    if bp != "none":
        e = eq.get(bp)
        if not e: must.append(f"Base pan id {bp!r} is not in the Equipment list")
        elif eq_type(e["name"]) == "other": must.append(f"Base pan is not a pan: {e['name']}")
        elif not e["size"]: must.append(f"Base pan has no size: {e['name']}")
    oven_steps = [w for w, t in step_texts(r) if OVEN.search(PH.sub(" ", t))]
    if bp == "none" and oven_steps: must.append(f"Oven step but no Base pan ({', '.join(oven_steps)})")
    # An ingredient line is used if a Step references it (whole or a fraction), or references its group at or before
    # the first direct reference to any line of that group. A group mentioned only AFTER its lines were used one by
    # one ("add the sticky caramel glaze" after "combine butter, sugar and honey") names the mixture made from them,
    # so it does not cover the lines no step used (the glaze's peaches).
    first = step_order(r)
    pos = lambda target, kind: min((first[i] for i, x in refs.items() if x["kind"] == kind and x["target"] == target and i in first), default=None)
    used_lines = {x["target"] for i, x in refs.items() if x["kind"] == "ingredient" and i in first}
    for g in r["groups"]:
        gpos = pos(g["id"], "group")
        direct = [p for p in (pos(l["id"], "ingredient") for l in g["lines"]) if p is not None]
        if gpos is not None and (not direct or gpos <= min(direct)): continue
        for l in g["lines"]:
            if l["id"] not in used_lines:
                where = f" ({g['name']})" if g["name"] else ""
                must.append(f"{l['item_plural'] if l['primary'] == 'count' else l['item']}{where} listed but no step uses it")
    # Check
    for m in r["missing"]:
        if m.lower().startswith("equipment not in list"): chk.append(m[0].upper() + m[1:])
    for m in r["moved_actions"]:
        chk.append(f"Moved from the ingredient list to step {m['step_number']:g}: “{m['source_text']}”")
    if r["base_pan"]["proposed_reason"]:
        e = eq.get(bp, {"name": "?", "size": ""})
        chk.append(f"Base pan proposed (none named): {e['name']} {e['size']} — {r['base_pan']['proposed_reason']}")
    for l in lines_of(r):
        kinds = {m["kind"] for m in l["measures"]}
        if l["liquid"] and "volume" in kinds and "weight" not in kinds:
            if l["item"].lower() == "water": chk.append(f"Weight by arithmetic (1 ml = 1 g): {l['item']}")
            else: chk.append(f"Weight lookup needed: {l['item']}")
    chk += [f"Ingredient named without a reference — {x}" for x in unreferenced_names(r)]
    if r["category"]["is_new"]: chk.append(f"New Category proposed: {r['category']['name']}")
    return must, chk

def total_times(r):
    t = {k: [0, 0] for k in ("prep", "bake", "rest", "proof", "chill")}
    for x in r["times"]: t[x["kind"]][0] += x["min_minutes"]; t[x["kind"]][1] += x["max_minutes"]
    tot = [sum(v[i] for v in t.values()) for i in (0, 1)]
    act = [sum(t[k][i] for k in ("prep", "bake")) for i in (0, 1)]
    return tot, act

def fmt_minutes(lo, hi=None):
    def one(m):
        m = round(m); h, mm = divmod(m, 60)
        return f"{h} hr {mm} min" if h and mm else f"{h} hr" if h else f"{mm} min"
    return one(lo) if hi is None or round(hi) == round(lo) else f"{one(lo)}–{one(hi)}"

def ok(c): return not any(c.values())
# Heuristic checks that go to the Review "Check" list but never trigger the retry (false positives on mixtures,
# e.g. "the pistachio and cardamom mix", made a retry worse in run 2).
SOFT = {"ingredient_named_without_reference"}

# ---------- rendering ----------
def frac_str(x):
    whole = int(x); f = Fraction(x - whole).limit_denominator(8)
    nice = {Fraction(1, 8): "⅛", Fraction(1, 4): "¼", Fraction(1, 3): "⅓", Fraction(1, 2): "½", Fraction(2, 3): "⅔", Fraction(3, 4): "¾",
            Fraction(3, 8): "⅜", Fraction(5, 8): "⅝", Fraction(7, 8): "⅞"}
    if f and f in nice: return (str(whole) if whole else "") + nice[f]
    return f"{x:g}"

def amount(l, mult=1.0):
    """Primary measure plus a hint, rounded like spec §5: cups to ¼ or ⅓, under ¼ cup in tbsp/tsp, grams whole."""
    ms = {m["kind"]: m for m in l["measures"]}
    p = ms.get(l["primary"]) or (l["measures"][0] if l["measures"] else None)
    if not p: return l["no_measure_phrase"]
    def vol(m):
        lo, hi = m["min"] * mult, m["max"] * mult
        tsp = {"cup": 48, "tbsp": 3, "tsp": 1}.get(m["unit"], 1)
        def one(v):
            t = v * tsp
            if t >= 12:  # >= 1/4 cup
                c = t / 48; best = min([round(c * 4) / 4, round(c * 3) / 3], key=lambda q: abs(q - c))
                return frac_str(best), "cup" if best <= 1 else "cups"
            if t >= 3 and abs(t / 3 * 4 - round(t / 3 * 4)) < 0.15: return frac_str(round(t / 3 * 4) / 4), "tbsp"
            return frac_str(round(t * 8) / 8), "tsp"
        a, u = one(lo); b, u2 = one(hi)
        return f"{a}–{b} {u2}" if b != a else f"{a} {u}"
    def wt(m):
        f = lambda v: f"{round(v)}" if v >= 10 else f"{round(v, 1):g}"
        lo, hi = m["min"] * mult, m["max"] * mult
        return f"{f(lo)}" + (f"–{f(hi)}" if hi > lo else "") + " g"
    def cnt(m):
        lo, hi = m["min"] * mult, m["max"] * mult
        return frac_str(lo) + (f"–{frac_str(hi)}" if hi > lo else "") + " " + (m["unit_plural"] if hi > 1 else m["unit"])
    show = {"weight": wt, "volume": vol, "count": cnt}
    out = show[p["kind"]](p)
    if p["kind"] == "weight" and "volume" in ms: out += f" (~{vol(ms['volume'])})"
    if p["kind"] in ("volume", "count") and "weight" in ms: out += f" ({wt(ms['weight'])})"
    return out

def renderer(r):
    lines = {l["id"]: l for l in lines_of(r)}; groups = {g["id"]: g for g in r["groups"]}; eq = {e["id"]: e for e in r["equipment"]}
    refs = {x["id"]: x for x in r["refs"]}
    def rng(x, f=lambda v: f"{v:g}"): return f(x["min"]) + (f"–{f(x['max'])}" if x["max"] > x["min"] else "")
    def one(rid):
        x = refs.get(rid)
        if not x: return f"⚠{rid}"
        k = x["kind"]
        if k == "ingredient":
            l = lines.get(x["target"])
            if not l: return "?"
            whole = abs(x["fraction"] - 1) < 1e-9
            cnt = next((m for m in l["measures"] if m["kind"] == "count"), None)
            plural = cnt and cnt["max"] * x["fraction"] > 1
            name = (l["item_plural"] if plural else l["item"]).lower()
            return name if whole else f"{name} ({amount(l, x['fraction'])})"
        if k == "group": g = groups.get(x["target"]); return (g["name"] or "ingredients").lower() if g else "?"
        if k == "equipment": e = eq.get(x["target"]); return e["name"] if e else "?"
        if k == "temperature":
            return rng(x) + "°F" + (f" ({x['convection']:g}°F convection)" if x["convection"] else "")
        if k == "duration":
            if x["min"] >= 60:
                return rng(x, lambda v: frac_str(v / 60)) + (" hour" if x["max"] <= 60 else " hours")
            return rng(x) + (" minute" if x["max"] <= 1 else " minutes")
        if k == "size": return rng(x, frac_str) + "″"
        if k == "fixed_amount":
            u = x["unit"]
            if u == "%": return rng(x) + "%"
            if u in ("cup", "quart") and x["max"] > 1: u += "s"
            return rng(x, frac_str) + (f" {u}" if u and u != "g" else u)
        return rid
    def text(t, raw=False):
        t = html.escape(t)
        def sub(m):
            rid = m[2]
            v = "{" + rid + "}" if raw else one(rid)
            if not raw and (m.start() == 0 or re.search(r"[.!?]\s+$", t[:m.start()])):  # sentence start: capitalise
                v = v[:1].upper() + v[1:]
            return m[1] + f'<span class="ref k-{refs.get(rid, {}).get("kind", "x")}" title="{rid}">{html.escape(v)}</span>'
        return re.sub(r"()\{(r\d+)\}", sub, t)
    return text, one

# ---------- run ----------
def source_text(p):
    if p.suffix == ".rtf":
        t = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(p)], capture_output=True, text=True, check=True).stdout
    else:
        t = p.read_text()
    return re.sub(r"\[([^\]]+)\]\(x-apple-data-detectors://[^)]*\)", r"\1", t)

def user_msg(src): return f"Existing Categories: {', '.join(CATEGORIES)}\n\nPasted recipe:\n\n{src}"

def call(user):
    rec, m = old._call(PROCESSING_SYSTEM, user, RECIPE_SCHEMA, EFFORT, MAX_TOKENS)
    if m["stop"] != "end_turn": print(f"  !! stop_reason {m['stop']}", flush=True)
    return rec, m

def run(path):
    name = path.stem; src = source_text(path)
    print(f"[{name}] processing…", flush=True)
    rec, m = call(user_msg(src)); m["label"] = "processing"; metas = [m]
    c = check_processing(rec, src)
    first = c
    hard = lambda c: {k: v for k, v in c.items() if v and k not in SOFT}
    used = "first"
    if hard(c):
        errs = hard(c)
        print(f"[{name}] checks failed, retrying once: {list(errs)}", flush=True)
        rec2, m2 = call(user_msg(src) + "\n\n---\nYour previous attempt failed these checks; fix them:\n" + json.dumps(errs, ensure_ascii=False))
        m2["label"] = "retry"; metas.append(m2); c2 = check_processing(rec2, src)
        n = lambda c: sum(len(v) for v in hard(c).values())
        if n(c2) <= n(c): rec, c, used = rec2, c2, "retry"   # keep the retry only if it is no worse
    must, chk = review_issues(rec)
    still = list(hard(c))
    if still: chk.append("Check still failing after the retry: " + ", ".join(still))
    tot, act = total_times(rec)
    res = {"name": name, "source_file": str(path), "recipe": rec, "checks": c, "first_try_checks": first,
           "must_fix": must, "check": chk, "total_time": tot, "active_time": act,
           "kept": used, "metas": metas, "cost": sum(x["cost"] for x in metas)}
    (OUT / f"{name}.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    print(f"[{name}] done ${res['cost']:.4f}; kept {used}; checks {'OK' if not hard(c) else 'FAIL'}; must fix {len(must)}; check {len(chk)}", flush=True)
    return res

# ---------- report ----------
KINDS = ["ingredient", "group", "equipment", "temperature", "duration", "fixed_amount", "size"]
def esc(s): return html.escape(str(s))

def section(res):
    r = res["recipe"]; text, one = renderer(r)
    eq_html = []
    for e in r["equipment"]:
        base = r["base_pan"]["equipment_id"] == e["id"]
        tag = ' <b class="base">Base pan' + (" (proposed)" if base and r["base_pan"]["proposed_reason"] else "") + "</b>" if base else ""
        eq_html.append(f"<li>{esc(e['name'])}{' — ' + esc(e['size']) if e['size'] else ''} <small>{e['id']} · {eq_type(e['name'])}</small>{tag}</li>")
    if r["base_pan"]["equipment_id"] == "none": eq_html.append('<li><b class="base">No pan</b></li>')
    ing = []
    for g in r["groups"]:
        ing.append(f"<h4>{esc(g['name'] or '(unnamed group)')} <small>{g['id']}</small></h4><ul>")
        for l in g["lines"]:
            amt = amount(l) if l["measures"] else l["no_measure_phrase"]
            extra = "".join(f'<div class="note">{lbl}: {text(l[k])}</div>' for k, lbl in (("prep_note", "prep"), ("substitution_note", "substitution")) if l[k])
            brand = f' <span class="brand">({esc(l["brand"])})</span>' if l["brand"] else ""
            flags = " · ".join(x for x in [f"primary {l['primary']}", "liquid" if l["liquid"] else "", "optional" if l["optional"] else "",
                                            "measures: " + ", ".join(f"{m['min']:g}{'–' + format(m['max'], 'g') if m['max'] > m['min'] else ''} {m['unit']}" for m in l["measures"])] if x)
            ing.append(f"<li><b>{esc(amt)}</b> {esc(l['item'])}{brand} <small>{l['id']} · plural “{esc(l['item_plural'])}” · {esc(flags)}</small>{extra}</li>")
        ing.append("</ul>")
    times = "".join(f"<li>{x['kind']}: {fmt_minutes(x['min_minutes'], x['max_minutes'])}</li>" for x in r["times"])
    tot, act = res["total_time"], res["active_time"]
    total = f"About {fmt_minutes(*tot)}" + (f" ({fmt_minutes(*act)} active)" if tot != act else "")
    method = ["<ol>"]
    for s in r["method"]:
        method.append(f"<li>{text(s['text'])}")
        if s["substeps"]: method.append("<ol>" + "".join(f"<li>{text(x)}</li>" for x in s["substeps"]) + "</ol>")
        method.append("</li>")
    method.append("</ol>")
    raw = ["<ol>"] + [f"<li>{text(s['text'], True)}" + ("<ol>" + "".join(f"<li>{text(x, True)}</li>" for x in s["substeps"]) + "</ol>" if s["substeps"] else "") + "</li>" for s in r["method"]] + ["</ol>"]
    reftable = "".join(f"<tr><td>{x['id']}</td><td><span class='ref k-{x['kind']}'>{x['kind']}</span></td><td>{esc(one(x['id']))}</td>"
                       f"<td><small>target {esc(x['target'])} · fraction {x['fraction']:g} · {x['min']:g}–{x['max']:g} {esc(x['unit'])}"
                       f"{' · conv ' + format(x['convection'], 'g') if x['convection'] else ''}</small></td></tr>" for x in r["refs"])
    chk_html = "".join(f'<div class="chk {"bad" if v else "good"}">{"✗" if v else "✓"} {k.replace("_", " ")}'
                       + (": " + esc("; ".join(map(str, v))) if v else "") + "</div>" for k, v in res["checks"].items())
    first_fail = [k for k, v in res["first_try_checks"].items() if v]
    lst = lambda xs, cls: "".join(f'<li class="{cls}">{esc(x)}</li>' for x in xs) or "<li><i>none</i></li>"
    metas = " · ".join(f"{m['label']}: {m['seconds']}s, {m['in']} in / {m['out']} out, ${m['cost']:.4f}" for m in res["metas"])
    y = r["yield"]
    yld = f"{y['quantity']:g} {esc(y['unit'] if y['quantity'] == 1 else y['unit_plural'])} <small>({y['kind']})</small>" if y["quantity"] else '<b class="bad">missing</b>'
    cat = esc(r["category"]["name"]) + (' <small>(new — proposed)</small>' if r["category"]["is_new"] else "")
    return f"""<section><h2>{esc(r['title'])} <small>— {esc(Path(res['source_file']).name)}</small></h2>
<p class="meta">{metas} · <b>recipe cost ${res['cost']:.4f}</b>{' · first try failed: ' + esc(', '.join(first_fail)) if first_fail else ''}</p>
<div class="issues"><div><h3>Must fix</h3><ul>{lst(res['must_fix'], 'must')}</ul></div><div><h3>Check</h3><ul>{lst(res['check'], 'check')}</ul></div>
<div><h3>Processing checks</h3>{chk_html}</div></div>
<div class="grid"><div>
<p><b>Category:</b> {cat}<br><b>Yield:</b> {yld}<br><b>Total time:</b> {esc(total)}</p>
<ul class="times">{times}</ul>
<h4>Headnote</h4><p class="headnote">{esc(r['headnote']) or '<i>(none)</i>'}</p>
<h4>Equipment</h4><ul>{''.join(eq_html)}</ul>
<h3>Ingredients</h3>{''.join(ing)}
<p><small>missing: {esc(', '.join(r['missing']) or 'none')}</small></p>
</div><div><h3>Method (Hobbyist, References rendered)</h3>{''.join(method)}
<details><summary>Method with raw placeholders</summary>{''.join(raw)}</details>
<details><summary>References ({len(r['refs'])})</summary><table>{reftable}</table></details>
</div></div></section>"""

CSS = """body{font:15px/1.5 system-ui,sans-serif;margin:24px;color:#222;background:#fafaf7;max-width:1400px}h2{border-top:3px solid #222;padding-top:12px}
.meta{font-size:13px;color:#555}.grid{display:grid;grid-template-columns:420px 1fr;gap:28px}
.issues{display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;background:#fff;border:1px solid #ddd;border-radius:8px;padding:8px 16px;margin-bottom:16px}
.issues h3{margin:6px 0}.must{color:#b3261e}.check{color:#8a5a00}.ref{border-radius:4px;padding:0 3px}
.k-ingredient{background:#fde8c8}.k-group{background:#e3d9f7}.k-equipment{background:#d9ecf7}.k-temperature{background:#f9d4d4}
.k-duration{background:#d6f2dc}.k-fixed_amount{background:#e6e6e6}.k-size{background:#fff3a0;outline:1px dashed #b59b00}
.chk{font-size:12px}.good{color:#2a7a3a}.bad{color:#b3261e;font-weight:600}small{color:#888}.note{font-size:12px;color:#666;margin-left:12px}
.brand{color:#777}.base{color:#fff;background:#2a5d8a;border-radius:4px;padding:0 5px;font-size:12px}.headnote{white-space:pre-wrap;font-style:italic}
table{font-size:12px;border-collapse:collapse}td{border-bottom:1px solid #eee;padding:2px 6px}li{margin:3px 0}"""

def report(results):
    legend = "".join(f'<span class="ref k-{k}">{k.replace("_", " ")}</span> ' for k in KINDS)
    total = sum(r["cost"] for r in results)
    rows = "".join(f"<tr><td>{esc(r['recipe']['title'])}</td><td>{'✓' if not any(v for k, v in r['checks'].items() if k not in SOFT) else '✗'}</td><td>{len(r['must_fix'])}</td><td>{len(r['check'])}</td>"
                   f"<td>{len(r['metas'])}</td><td>${r['cost']:.4f}</td></tr>" for r in results)
    (HERE / "report.html").write_text(
        f"<!doctype html><meta charset=utf-8><title>PROTOTYPE — Processing v2</title><style>{CSS}</style>"
        f"<h1>PROTOTYPE — Processing v2 (Haiku 5.5, low effort, via AI Gateway)</h1>"
        f"<p>Highlighted text = References rendered by the app. Legend: {legend}</p>"
        f"<table><tr><th>Recipe</th><th>Checks</th><th>Must fix</th><th>Check</th><th>Calls</th><th>Cost</th></tr>{rows}"
        f"<tr><td><b>Total</b></td><td></td><td></td><td></td><td></td><td><b>${total:.4f}</b></td></tr></table>"
        + "".join(section(r) for r in results))
    return total

if __name__ == "__main__":
    pick = [p for p in RECIPES if not sys.argv[1:] or any(a.lower() in p.stem.lower() for a in sys.argv[1:])]
    t = time.time()
    with ThreadPoolExecutor(len(pick)) as ex: new = list(ex.map(run, pick))
    # keep earlier results for recipes not rerun this time, so the report always covers all four
    allres = []
    for p in RECIPES:
        f = OUT / f"{p.stem}.json"
        if f.exists(): allres.append(json.loads(f.read_text()))
    total = report(allres)
    print(f"this run ${sum(r['cost'] for r in new):.4f} in {time.time() - t:.0f}s; report total ${total:.4f}; {HERE / 'report.html'}")
