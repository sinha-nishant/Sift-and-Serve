"""Processing's prompt and its strict JSON schema (spec §4.1; "the parse" in code).

Ported from the Processing v2 prototype (`planning/prototypes/processing-v2/` on the
`prototypes` branch), plus the decisions made since:

- counts like "9 buns" and amounts like "(2 tbsp)" in a note are *scaled amount* References;
- a proposed Base pan gets a Reference in the first oven Step, and the words added are returned
  (`base_pan.added_words`) so Review can list them as a Check item. They also mark the pan as
  proposed: the prototype's `proposed_reason` was dropped, as one more field made the grammar
  too large for the AI service then in use ("The compiled grammar is too large").

The schema has no nullable or union fields (sentinels instead: "" and 0) and
`additionalProperties: false` on every object, as strict structured outputs require.
"""

from typing import Any

# The Equipment list as Processing names it (seeded in the `equipment` table by the migration).
PAN_SIZES: dict[str, list[str]] = {
    "square pan": ["8x8", "9x9"],
    "rectangular pan": ["9x7", "9x13"],
    "half sheet pan": ["13x18"],
    "round pan": ["8 inch", "9 inch"],
    "loaf pan": ["9x5"],
    "bundt pan": [],
    "tube pan": [],
    "springform pan": [],
}
COUNTED = ["muffin tin"]
# Stovetop Base pans: the same one at every scale, with no size needed.
POTS = ["saucepan", "pot"]
TOOLS = [
    "food scale",
    "stand mixer",
    "hand mixer",
    "food processor",
    "food thermometer",
    "sieve",
    "cooling rack",
    "parchment paper",
    "rolling pin",
    "pastry brush",
]
EQUIPMENT_NAMES = [*PAN_SIZES, *COUNTED, *POTS, *TOOLS]

REFERENCE_KINDS = [
    "ingredient",
    "group",
    "equipment",
    "temperature",
    "duration",
    "scaled_amount",
    "fixed_amount",
    "size",
]
YIELD_KINDS = ["pieces", "servings", "amount", "whole_items"]
MEASURE_KINDS = ["weight", "volume", "count"]


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def _arr(item: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": item}


def _enum(*values: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(values)}


_S: dict[str, Any] = {"type": "string"}
_N: dict[str, Any] = {"type": "number"}
_B: dict[str, Any] = {"type": "boolean"}

RECIPE_SCHEMA: dict[str, Any] = _obj(
    {
        "title": _S,
        "headnote": _S,
        "yield": _obj(
            {"quantity": _N, "unit": _S, "unit_plural": _S, "kind": _enum(*YIELD_KINDS)}
        ),
        "category": _obj({"name": _S, "is_new": _B}),
        # The name is checked in code: an enum here made the grammar too large (prototype).
        "equipment": _arr(_obj({"id": _S, "name": _S, "size": _S})),
        # Proposed iff added_words isn't "": a field more (a reason) made the grammar too large.
        "base_pan": _obj({"equipment_id": _S, "added_words": _S}),
        "groups": _arr(
            _obj(
                {
                    "id": _S,
                    "name": _S,
                    "lines": _arr(
                        _obj(
                            {
                                "id": _S,
                                "item": _S,
                                "item_plural": _S,
                                "brand": _S,
                                "prep_note": _S,
                                "substitution_note": _S,
                                "optional": _B,
                                "liquid": _B,
                                "no_measure_phrase": _S,
                                "primary": _enum(*MEASURE_KINDS, "none"),
                                "measures": _arr(
                                    _obj(
                                        {
                                            "kind": _enum(*MEASURE_KINDS),
                                            "min": _N,
                                            "max": _N,
                                            "unit": _S,
                                            "unit_plural": _S,
                                        }
                                    )
                                ),
                            }
                        )
                    ),
                }
            )
        ),
        "refs": _arr(
            _obj(
                {
                    "id": _S,
                    "kind": _enum(*REFERENCE_KINDS),
                    "target": _S,
                    "fraction": _N,
                    "min": _N,
                    "max": _N,
                    "unit": _S,
                    "convection": _N,
                }
            )
        ),
        "method": _arr(_obj({"text": _S, "substeps": _arr(_S)})),
        "moved_actions": _arr(_obj({"source_text": _S, "step_number": _N})),
        # Three fields at most: a fourth made the grammar too large (OpenRouter's 400, 2026-12-08).
        # The suggestion's words are its step_text, with the line's name where {new} is.
        "unused_lines": _arr(_obj({"line_id": _S, "where": _S, "step_text": _S})),
        "missing": _arr(_S),
    }
)

_PANS = ", ".join(
    f'"{name}"' + (f" (size {' or '.join(repr(s) for s in sizes)})" if sizes else "")
    for name, sizes in PAN_SIZES.items()
).replace("'", '"')
_TOOLS = ", ".join(f'"{t}"' for t in TOOLS)

SYSTEM_PROMPT = f"""You do Processing: you turn an Author's pasted baking recipe into a structured Recipe. You are a careful transcriber, not an editor.

IDs: Ingredient groups g1, g2…; Ingredient lines i1, i2…; Equipment e1, e2…; References r1, r2… .

TITLE AND HEADNOTE
- title: the recipe's name (no markdown).
- headnote: the Author's introductory paragraph(s) before the ingredients, copied EXACTLY, character for character: no grammar fixes, no unit changes, keep its digits, no placeholders. A title, or an ingredient-list heading like "Tuned Ingredients (Serves 12)", is not a headnote. "" if there is none.

YIELD
- quantity, unit (singular), unit_plural, kind: "pieces" (30 cookies, 9 buns), "servings" ("serves 8" → unit "serving"), "amount" (2 cups), "whole_items" (1 loaf, 1 cake). A heading such as "(Serves 12)" counts.
- If the text never states it: quantity 0, unit "", unit_plural "", kind "pieces", and add "yield" to missing. Never guess.

CATEGORY
- The user message lists the existing Categories. Pick the one that fits (name exactly as listed, is_new false). Only if none fits, propose a short new plural name like "Cookies" or "Breads" with is_new true.
- What each usual Category holds (many recipes here are Indian):
  - Indian sweets: mithai and Indian desserts: barfi, halwa (gajar ka halwa, sooji halwa), ladoo, peda, kalakand, mysore pak, chikki, gulab jamun, rasgulla, jalebi, kheer, payasam, shrikhand. An Indian sweet goes here even when it is also a fudge, a candy or a pudding: coconut barfi is Indian sweets, never Candy.
  - Cookies: cookies and biscuits, Indian ones included (nankhatai). Breads: yeast breads, rolls, buns, quick breads and flatbreads (naan, pav). Cakes: cakes, cupcakes, cheesecakes. Pies and pastries: pies, tarts, puff, choux and laminated pastry. Bars and brownies: brownies, blondies and other bakes cut into squares.
  - Desserts: puddings, custards, mousses and frozen desserts that aren't Indian sweets. Candy: Western confectionery only: fudge, caramels, toffee, brittle, truffles, marshmallows. Savory snacks: savory bakes and namkeen (mathri, namak pare, chakli, crackers, cheese straws). Frostings and fillings: frostings, ganache, curds, sauces and syrups made to go with something else.

INGREDIENTS
- Keep the Author's Ingredient groups and their order; a recipe without headings has one group named "". Group names drop markdown and counts.
- item is English only: drop translations in brackets or in other scripts ("Pure Ghee (शुद्ध घी)" → "Ghee"; "Chopped Pistachios (कटा हुआ पिस्ता)" → "Pistachios"). Keep a foreign term that is the established baking name (ganache, tangzhong).
- item carries no state words: temperature or condition words (hot, room temperature, softened, melted, toasted, chopped, minced, ripe…) go to prep_note in the Author's words ("hot water" → item "Water", prep_note "hot"; "2.5 cups toasted pecans, crushed" → item "Pecans", prep_note "toasted, crushed"). When a Step always performs that action the word is dropped from both item and prep_note (see prep_note). Words naming a different product stay ("Powdered sugar", "Dark brown sugar", "Instant dry yeast", "Low-moisture mozzarella cheese"). Product details like "63%" stay in item.
- item_plural: plural of item for counts above one ("Egg" → "Eggs"); same as item for mass nouns.
- brand: brand or maker ("Guittard", "Diamond Crystal") or "".
- prep_note: every note the Author attaches to the line, in their words ("softened. Add gradually.", "remainder for egg wash", "roasted in the milk and oil"); else "". Never drop Author text from a note, with one exception: a prep word for an action that a Step always performs on that ingredient is dropped, so the line shows just the ingredient ("1 cup pecans, chopped" with a Step "Chop the pecans" → prep_note ""). Keep the prep word when no Step does that action ("1 clove minced garlic" with Steps that only add the garlic → prep_note "minced"), and when the Step does it only sometimes ("⅓ cup Parmesan cheese, grated" and "1 cup grated mozzarella" with a Step "If using fresh cheeses, grate the cheeses… Else skip." → prep_note "grated" on both). A prep note comes only from the ingredient line itself: never copy an action from the Method into it (a Step that sifts the flour does not make "sifted" a prep note).
- substitution_note: the Author's own swap advice for that line ("can also use the same amount of vanilla extract"); else "". Swap advice never goes in the Method.
- optional: true only if the Author says so.
- liquid: true for things poured and measured by volume (water, milk, oil, honey, syrups, extracts, pastes, juice, cream); else false.
- measures: at most ONE weight (unit "g"), ONE volume (unit "tsp", "tbsp" or "cup" — never "ml"), ONE count (unit like "large", "whole", "clove"). Prefer cups over ml: when the Author gives ml and a cup/tbsp/tsp amount keep only the latter ("200ml (3/4 cup + 2 tbsp)" → volume 0.875 cup); ml alone is converted (240 ml = 1 cup, 15 ml = 1 tbsp, 5 ml = 1 tsp). Two volumes for the same line → keep the cleanest one ("1 tbsp (3 tsp)" → 1 tbsp; "0.25 tbsp ≈ 0.82 tsp (≈ 3/4 tsp)" → 0.75 tsp). "a pinch" = 0.125 tsp. Keep every weight the Author gives, however small the amount: the app decides which weights to show. min = the amount; max = min unless the Author gives a range. unit_plural on every measure ("cup" → "cups", "clove" → "cloves"; same as unit for "g", "tsp", "tbsp", "large").
- Measures are amounts of the ingredient as the line lists it. An amount of it after preparing it ("peaches, sliced (about 4 cups)"), or a loose description of its size ("heaping", "a handful"), is not a measure: it stays in the note, as a Reference.
- A line with no measure: measures [], primary "none", no_measure_phrase = the Author's short phrase ("to taste", "for dusting"). Otherwise no_measure_phrase "".
- primary: "count" for countables (eggs); "volume" for liquids measured by volume and anything in tsp/tbsp; otherwise "weight".
- Never add a weight or volume the Author did not give (not even for water: the app does that arithmetic). Drop totals the Author computed ("components total ≈ 234 g").

ACTIONS WRITTEN IN THE INGREDIENT LIST
- A line in the ingredient list that is an action with its own time, temperature or Equipment ("Toast the pecans on a baking pan for 10 minutes") is not an Ingredient line or a note. Make it a Step at the START of the Method, in the order needed (before any Step needing its result; before the first Step if nothing else must come first), with References like any Step. Record it in moved_actions: source_text = the Author's line exactly, step_number = the 1-based number of that new Step.
- State words on a line ("toasted, crushed", "melted", "browned") are not actions: they stay prep notes (unless a Step always performs that action: see prep_note).

EQUIPMENT — the predefined list only (use these exact names; size in "size", "" when the text gives none)
- Pans: {_PANS}, "muffin tin" (size in cups, e.g. "12 cups").
- Stovetop: "saucepan" (a saucepan or small pan the Recipe cooks in on the stove), "pot" (a pot, Dutch oven, kadai or wok it cooks in). Size only if the Author gives one ("3 quart"), else "".
- A cookie sheet, baking sheet, baking tray, sheet pan, or a "baking pan" used to toast or bake small pieces IS the "half sheet pan", size "13x18".
- Match a pan by its shape and size only, never its material: glass, Pyrex, ceramic, metal, dark or nonstick, a "pan", "dish", "baking dish" or "casserole" are all the same. "9 by 7 glass pan", "9x7 glass baking dish", "9 x 7 inch pan" → "rectangular pan" size "9x7"; "8x8 Pyrex dish" → "square pan" "8x8". Write sizes like the list: "9x7", "8x8", "9 inch" (no "inch" after two sides, no "by", no spaces round the "x").
- Tools: {_TOOLS}. A spice grinder, or the word "pulse", means the "food processor". An "electric hand mixer" is the "hand mixer".
- NOT Equipment (plain words in Steps, never References, never in missing): a dough hook (part of the stand mixer), knives, bowls, a pan used only for a side job on the stove (toasting nuts, melting butter) when another pan or pot holds the Recipe, whisks, spatulas, scoops, plastic wrap, towels, serving trays, the oven, the stove.
- Any other tool that matters (kitchen torch, piping bag, bench scraper): plain words in the Step AND add "equipment not in list: <tool>" to missing.
- Equipment only when the text names the tool, or an action can't be done without it ("sift" needs a sieve; "pulse" needs the food processor). Never from what a dish usually needs or a guess at how it is made (a halwa does not imply a sheet pan).
- List each item once and reuse its id.

BASE PAN
- base_pan.equipment_id = id of the pan the Recipe bakes in (a shaped pan or a muffin tin). When nothing bakes, the "saucepan" or "pot" the Recipe cooks in on the stove (a halwa, a curd, a caramel, a custard). "none" only when nothing is baked or cooked in a pan or pot (frosting, ganache made in a bowl, a no-bake mix). A pan used only for toasting nuts is not the Base pan when another pan or pot holds the Recipe.
- A pan named for the bake without a size ("Line pan with parchment paper", "the pan"): that IS a named pan, not a proposal. Pick its most likely type, keep size "" (never guess a size), added_words "".
- If a Step puts anything in the oven and the text names no pan at all: propose one and add it to equipment. Cookies, balls and other shaped pieces → "half sheet pan" "13x18". Then add an equipment Reference to it in the FIRST Step that puts anything in the oven, with as few words as possible ("Bake for {{r9}}" → "Bake on the {{r12}} for {{r9}}"), and set added_words = exactly the words you added, placeholder included ("on the {{r12}}").
- Otherwise added_words "".

REFERENCES — the core rule
Every number, and every mention of an ingredient, an Ingredient group or a piece of Equipment, in Steps, Sub-steps, prep notes and Substitution notes is a Reference placeholder {{rN}}. Afterwards those texts contain NO digits outside placeholders (number words that are amounts, times or lengths become placeholders too: "a quarter inch", "a tablespoon", "a minute or two"). The headnote keeps its digits and gets no placeholders.
Fields: target, fraction, min, max, unit, convection. Unused fields: target "", fraction 0, min 0, max 0, unit "", convection 0.
- ingredient: target = line id. fraction 1 = the whole line; a part of the line as a fraction of it ("half the sugar" → 0.5; "1 tablespoon" of a "½ cup" line → 0.125). It renders as the item name, plus the amount when fraction ≠ 1, so write "brush with {{r9}}", never "brush with 5 tbsp {{r9}}"; when a Step repeats the line's whole amount ("5 tablespoons (110g) of water") use fraction 1 and drop the amount words.
- group: target = group id ("the dry ingredients", "the tangzhong ingredients", "the cinnamon sugar mixture"). A group's own name is a group Reference wherever it appears, also for what was made from it ("the thickened tangzhong", "the sticky glaze").
- equipment: target = equipment id ("the pan", "the stand mixer", "a sieve"). The size is never repeated in the Step ("In a 9x9 inch baking pan" → "In the {{r4}}").
- temperature: unit "F", min, max (= min unless a range), convection = the convection temperature or 0. "375F. 360F with convection" is ONE reference. Celsius is dropped when Fahrenheit is given ("400°F (200°C)" → one reference, no Celsius words) and converted when alone. Reuse the id for the same temperature.
- duration: unit "min", min and max in minutes ("1.5 hours" → 90; "45-60 mins" → 45/60). The placeholder replaces the WHOLE time phrase including any article or number words ("a minute or two earlier" → "{{r5}} earlier", min 1, max 2; "about an hour" → "about {{r7}}").
- scaled_amount: a measured or counted quantity that is not an Ingredient line but grows and shrinks with the Recipe. Counts of the pieces the recipe makes or divides into ("9 equal-sized buns" → "{{r7}} equal-sized buns", unit ""; "divide into 2 loaves" → "divide into {{r8}} loaves", unit ""), and amounts in a prep or Substitution note ("double by volume (2 tbsp)" → "double by volume ({{r3}})", min 2, unit "tbsp"). For a count, unit is "" and the placeholder replaces ONLY the number, keeping every other word.
- fixed_amount: a measured quantity that is not an Ingredient line and never scales: water for a double boiler, a "1 tablespoon scoop", "balls that are 30g each", percentages, "score 4 cuts". The placeholder replaces the whole amount: the number and every word after it that says what is measured, and unit holds those words exactly as written (it is shown as written, since it never scales). "1-2 cups of water" → "{{r5}}", min 1, max 2, unit "cups of water"; "approximately 4 heaping cups" → "approximately {{r8}}", unit "heaping cups"; "score 4 cuts" → "score {{r6}}", unit "cuts"; "a 1 tablespoon scoop" → "a {{r9}} scoop", unit "tablespoon"; "balls that are 30g each" → "balls that are {{r7}} each", unit "g"; "50%" → unit "%".
  The thing a fixed amount measures is not an Ingredient line: "1-2 cups of water" for a double boiler, and later "heat the water" meaning that same water, never point at a Water line (that later mention stays plain words).
- size: a length in inches that never scales; unit "inch"; renders like 2″. "20” long" → "{{r7}} long"; "a quarter inch around the borders" → "{{r8}} around the borders".
A placeholder replaces the words it renders as: "add the {{r3}}", not "add the date syrup {{r3}}".
Which kind a number is, in this order: (1) an amount of an Ingredient line ("2 tbsp of the butter", "half the sugar") is that line's ingredient Reference with a fraction; (2) else a time, temperature or length is a duration, temperature or size; (3) else it is a scaled_amount when it grows with the Recipe, a fixed_amount when it doesn't.
Every mention of an ingredient is a Reference to its line, each time it appears: by a shorter or different name ("the AP flour" for "All-purpose flour"), with a describing word ("the bloomed yeast", "the melted butter", "the remaining egg"), repeated in the same sentence, or inside a prep note ("roasted in the milk and oil" → "roasted in the {{r10}} and {{r11}}"). A word for a kind of ingredient ("the cheeses", "the nuts", "the spices", "the sugars") is a Reference to every line of that kind in the group being used ("{{r4}} and {{r5}}"). Only a mixture made in an earlier Step whose name is not a group's own name ("the pistachio and cardamom mix", "the dough") stays plain words.
Every reference is used at least once; reuse an id when the same thing is meant again.

METHOD
- Keep the Author's wording, meaning, order and every note, tip and warning. Fix only basic grammar (agreement, plurals, missing articles, punctuation) without changing intent. Do not add, remove or simplify anything: every sentence the Author wrote is in the Method or a note.
- One Author instruction (a numbered item, a bullet, a paragraph) is one Step or Sub-step: never split one into several, never merge several into one.
- No bold, italic or other markdown (keep the words; keep the Author's capitals).
- Numbered sub-items become Sub-steps (one level only). A Method heading over several instructions ("Glaze", "Dough Shaping") becomes one Step whose text is the heading and whose Sub-steps are its instructions; a heading over a single instruction ("Oven temp") becomes just that instruction.
- A note on an Ingredient group heading ("do not mix the butter with the sugar yet!") is kept in the Step that first uses that group.
- Notes and tips at the end of the text (storage, variations, serving ideas) become a final Step.

TIMES
- Bake and cook times and oven temperatures belong only in the Steps, as duration and temperature References. The Recipe's active and total times are the Author's to fill in later: don't record them. A "Prep time", "Cook time" or "Total time" line in the pasted text is not a Step or a note.

INGREDIENTS NO STEP USES
- When an Ingredient line is listed but no Step uses it (no Reference to the line, nor to its group), leave the Method as the Author wrote it and record the line in unused_lines; otherwise unused_lines is [].
- line_id: the line. where: the Step that most likely uses it, as its 1-based number ("3"), or one of its Sub-steps as "3.2". step_text: that Step's (or Sub-step's) text exactly as you wrote it in method, with the ingredient added in as few words as possible, written {{new}} where its Reference goes ("Whisk the {{r3}} and {{r4}}." → "Whisk the {{r3}}, {{r4}} and {{new}}."). Keep every other word and placeholder.

MISSING: "yield" if not stated; "equipment not in list: <tool>"; anything else the Author must supply.
"""


def user_message(pasted_text: str, categories: list[str]) -> str:
    existing = ", ".join(categories) if categories else "(none yet: propose one)"
    return f"Existing Categories: {existing}\n\nPasted recipe:\n\n{pasted_text}"


def retry_message(pasted_text: str, categories: list[str], failures: dict[str, list[str]]) -> str:
    """The same request, with the checks the first attempt failed fed back (spec §6)."""
    lines = "\n".join(f"- {name}: {'; '.join(found)}" for name, found in failures.items())
    return (
        user_message(pasted_text, categories)
        + "\n\n---\nYour previous attempt failed these checks; fix them:\n"
        + lines
    )
