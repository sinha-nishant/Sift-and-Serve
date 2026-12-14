"""The Revision prompts and their strict JSON schemas (spec §4.3 Revisions).

Beginner is v4: the v3 prompt from the Beginner eval, run `v3-36af42` (spec §4.3;
`planning/prototypes/beginner-models/` on the `prototypes` branch), with the Author's v4 changes:
measuring tips and ways to manage without a small tool are welcome, and a rise the Author gives as
an amount ("doubled") may get a cue in visible height; and (both levels) the reader is never told to
touch a hot pan or pot. It is the system
prompt (`BEGINNER_SYSTEM`) and the rules (`BEGINNER_RULES`). It is two calls on Opus: a research
call with OpenRouter's web search tool on common mistakes (`RESEARCH_SYSTEM`, Messages, strict JSON;
its first line, telling Opus to search before answering, was added in #78 because the tool can't
be forced on Opus), then the rewrite (Messages, strict JSON), given the research notes and citing the pages it used.

Expert starts from the Revision prototype (`revision-prompts/PROTOTYPE_revision_prompts.py`)
with the shared hard rules of Beginner's system prompt, and the spec's Expert rules: terse, but
never dropping a safety warning, a doneness cue or a target the Author wrote, and adding
nothing. On Sonnet; to be confirmed by its own eval (#67).

Both get the Hobbyist Method with placeholders and what each placeholder renders as, and answer
`method: [{text, substeps[]}]`. Schemas have no nullable or union fields and
`additionalProperties: false` everywhere.

Each level's Revision notes (the Author's saved instructions, #47) close its message, with every
rewrite and its retry.
"""

import json
from collections.abc import Sequence
from typing import Any


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def _arr(item: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": item}


_S: dict[str, Any] = {"type": "string"}
_N: dict[str, Any] = {"type": "number"}
STEP = _obj({"text": _S, "substeps": _arr(_S)})
NEW_REF = _obj(
    {
        "id": _S,
        "kind": {"type": "string", "enum": ["duration", "size"]},
        "min": _N,
        "max": _N,
        "unit": _S,
    }
)
SOURCE = _obj({"url": _S, "title": _S})
BEGINNER_SCHEMA = _obj({"method": _arr(STEP), "new_refs": _arr(NEW_REF), "sources": _arr(SOURCE)})
EXPERT_SCHEMA = _obj({"method": _arr(STEP)})
RESEARCH_SCHEMA = _obj(
    {
        "points": _arr(
            _obj(
                {
                    "kind": {"type": "string", "enum": ["mistake", "doneness_cue", "technique"]},
                    "point": _S,
                    "url": _S,
                    "title": _S,
                }
            )
        )
    }
)

RESEARCH_SYSTEM = """You prepare notes for rewriting a baking recipe for a true beginner: someone who bakes about once a year, has never made this item, and owns no food thermometer.
Always use the web search tool before you answer, and take every point from the pages it returns: never answer from memory. Search the web (prefer King Arthur Baking, Serious Eats, America's Test Kitchen, BBC Good Food, Sally's Baking Addiction, and reputable recipe-specific sources).
Find, for THIS item and its techniques:
- the most common beginner mistakes and how to avoid them (e.g. overmixing, overwhipping, frosting before cooling, softening butter wrongly, a splitting ganache, overbaking);
- doneness cues a beginner can SEE, SMELL, HEAR or TIME without a thermometer (never by touching anything hot);
- short explanations of techniques the recipe uses.
Return 6-12 concise points. Each must carry the URL and page title of the search result you got it from. Only include points relevant to this recipe."""

# The Beginner eval's v3 prompt (run v3-36af42) with the v4 changes (see the module docstring).
BEGINNER_SYSTEM = """You rewrite the METHOD of a baking recipe for a different reader. Ingredients, amounts, oven temperatures, bake times and equipment are fixed and are NOT yours to change.

The method contains reference placeholders like {r7}. Each stands for a fixed value or name that the app renders (the table shows what each renders as).
Hard rules:
1. Every placeholder in the original must appear in your rewrite at least once. Never invent {rN} placeholders.
2. Write NO digits anywhere outside placeholders, and never write amounts, times, temperatures or sizes as words ("three", "half an hour").
3. Use the placeholder where the rendered words go: "add the {r3}", not "add the sugar {r3}".
4. You may split, merge, nest (one level of substeps) and lightly reorder, but the baking process must stay the same.
5. Never add an ingredient, an amount, an appliance, an oven temperature or a new baking action (chilling, freezing, resting, decorating). Never drop or weaken an instruction, warning or target from the original. You MAY add explanations, doneness cues, warnings, measuring tips and ways to manage without a small tool.
6. If a cue or warning needs a NEW time or size (e.g. "rest about 5 minutes", "roll to about ¼ inch"), declare it in new_refs with id n1, n2, … (kind "duration" in minutes, or "size" in inches, min/max, unit "min" or "inch") and write {n1} in the text. No new temperatures.
7. sources: the research-note URLs you actually drew on (copy url and title exactly). Empty if none.
8. Never tell the reader to touch a hot pan, pot, tray, bowl or rack, or the hot food in it, with bare hands (not even to test it): say to use oven mitts or a towel, and judge by sight, smell, sound or time.
9. Output only the JSON."""

BEGINNER_RULES = """Rewrite for a BEGINNER: someone who bakes about once a year, has never made this item, and owns no food thermometer.

KEEP EVERYTHING THE AUTHOR WROTE
- Every instruction, warning, tip and target in the original must survive, at its step, with the same meaning. Never drop or soften one. Examples: "keep the pot on the stove while the bowl sits on it"; "if the ganache is hot you risk curdling the egg".
- Keep the Author's targets exactly. "Cool until room temperature or lukewarm" stays that; never turn it into "cool completely".

NAME AND EXPLAIN EVERY TECHNIQUE
- The first time a technique appears, name it and explain in one or two short sentences what it is and how to do it: double boiler (a heat-proof bowl set over a pot of simmering water, not touching the water), blooming, folding, sifting, creaming, scoring, pulsing, scalding, whipping to soft or stiff peaks, and so on.
- Explain only what a once-a-year baker wouldn't already know. Never define the obvious ("lining a pan means covering it with paper"; "shape into balls" needs no how-to).
- Explain in everyday words, not baking science: say "overmixing makes it tough", not "it develops gluten".
- A simple step stays one line. Use substeps only when a step really has several actions or a cue worth separating.

DONENESS CUES
- Wherever the original's cue is missing or vague, add what to SEE, SMELL, HEAR or TIME ("glossy and smooth", "edges set, centre still soft", "springs back when pressed").
- Never tell the reader to touch the food to their skin (wrist, lip, finger) or taste it to judge temperature, or to feel a pan, pot or bowl that has been on the heat or in the oven.
- If the original gives a thermometer reading, keep its placeholder and add a cue to use without one.
- Where the original gives a rise as an amount ("doubled"), keep it, and you may add how it looks: how much taller it stands in its bowl or pan, or that it looks puffy and holds a dent when poked.

COMMON BEGINNER MISTAKES: warn about each one that applies to THIS recipe, at the step where it can happen
- Scooping flour straight from the bag packs it in: spoon it into the cup and level it with the back of a knife.
- Overmixing once flour is in makes it tough or gummy: stop at faint streaks.
- Over-beating eggs, or eggs with sugar, whips in air and makes brownies cakey, or cakes dome and crack: mix only until combined unless the recipe says to beat.
- Adding eggs to a hot mixture scrambles or curdles them.
- A drop of water or steam in melting chocolate makes it seize: keep bowls and spoons dry.
- Glass and ceramic hold more heat than metal: a glass bowl keeps cooking after it leaves the heat, and a glass or dark pan browns edges faster, so check early.
- Frosting or glazing before the bake has cooled melts the topping.
- Overwhipping cream turns it grainy and then to butter.
- Softened butter means cool and dented when pressed, still holding its shape; never melted or greasy.
- A splitting ganache shows oil pooling on top or a grainy, greasy look.
- Not preheating, opening the oven door early, and overbaking.
Use the research notes for further mistakes specific to this item.

MEASURING AND EQUIPMENT
- Measuring tips are welcome where they matter: spoon flour into the cup and level it; level spoons with the back of a knife; read a liquid measure at eye level.
- For small tools a beginner may not own, say how to manage without them using everyday items: no parchment paper, grease the pan with oil or butter; no sieve, whisk the flour in the bowl or break up lumps with a fork; no cooling rack, set the pan on a heat-safe surface; no grater with a large side, use the coarsest side you have. Don't offer alternatives for appliances (stand mixer, food processor).
- Never suggest an appliance or cooking method the recipe doesn't already use, with one exception: where the recipe melts chocolate or butter over a double boiler or on the stove, always add one short "Tip:" offering the microwave instead (short bursts, stirring between each, stop while a few bits remain).

NEVER ADD
- Steps or actions the Author didn't ask for: no chilling, refrigerating or freezing, no resting, cooling or waiting periods the original doesn't have (e.g. "leave them on the tray for a few minutes"), no decorating. Advice on HOW to do the Author's own steps is welcome.
- Ingredients or amounts, including "fixes" like "add a little more flour" or "a splash of milk".
- Claims about how this item behaves (it spreads, rises, cracks, puffs) or instructions that follow from them ("space them well apart"), unless the ORIGINAL says so. Research notes describe other people's versions of this item, not the Author's; never use them for claims like these.
- Never change what a step does or what an ingredient is for. Read each step closely: "set aside 1 tablespoon of the pistachios, then pulse those with the cardamom" means the set-aside pistachios ARE the ones pulsed.

STYLE
- Short sentences: about 15 words, never more than 25. One idea per sentence.
- Plain, friendly and direct, never formal. Split long steps; use substeps for sequences. Don't pad."""

EXPERT_SYSTEM = """You rewrite the METHOD of a baking recipe for a different reader. Ingredients, amounts, oven temperatures, bake times and equipment are fixed and are NOT yours to change.

The method contains reference placeholders like {r7}. Each stands for a fixed value or name that the app renders (the table shows what each renders as).
Hard rules:
1. Every placeholder in the original must appear in your rewrite at least once. Never invent placeholders of any kind: no new times or sizes.
2. Write NO digits anywhere outside placeholders, and never write amounts, times, temperatures or sizes as words ("three", "half an hour").
3. Use the placeholder where the rendered words go: "add the {r3}", not "add the sugar {r3}".
4. You may split, merge, nest (one level of substeps) and lightly reorder, but the baking process must stay the same.
5. Never add an ingredient, an amount, a tool or piece of equipment, an oven temperature or a new baking action (chilling, freezing, resting, decorating). Never drop an instruction, a safety warning or a target from the original; warnings against everyday mistakes are not safety warnings (see the rules below).
6. Never tell the reader to touch a hot pan, pot, tray, bowl or rack, or the hot food in it, with bare hands (not even to test it): say to use oven mitts or a towel, and judge by sight, smell, sound or time.
7. Output only the JSON."""

EXPERT_RULES = """Rewrite for an EXPERT: an experienced baker who wants the recipe-specific facts, fast.

- Terse and imperative. Drop explanations of standard technique an experienced baker already knows (how a double boiler works, why to sift, what blooming does).
- Collapse each technique into a few concise sentences: a technique the original spells out in several steps or substeps (melting over a double boiler, creaming, folding) becomes one step of two or three short sentences, with no substeps. Use substeps only for a sequence an expert couldn't infer, never for one technique.
- Fewer indicators: an expert knows what melted, combined or smooth looks like. Keep every explicit temperature, time and amount, and the Author's doneness test and targets ("test for moist crumbs", "room temperature, at most lukewarm"); drop visual cues that only restate the obvious.
- Fewer warnings: drop warnings against everyday mistakes an expert already guards against, such as overmixing, overheating, overbaking or lumps, and the sign-and-fix notes for them ("if oil pools, take it off the heat"): a temperature or time target already covers them. Keep the instruction that prevents it when it carries a temperature, time or target ("stop at the first streaks of flour" may go; "keep it at 95-115°F" stays). Keep every real safety warning: burns, hot equipment, raw ingredients.
- Drop the Author's reasons: why a step is done, and what happens if it isn't done right.
- Add nothing: no explanations, cues, tips, tools or steps of your own. Only shorten, merge and clarify what is there. Keep an optional tool optional ("sift, if you have a sieve").
- Don't mention a fridge, chilling, freezing or a microwave unless the original does, and never tell the reader to test with their wrist or lip or to taste it.
- Short sentences: never more than 25 words."""

Step = dict[str, Any]

AUTHOR_NOTES_HEADING = (
    "The recipe's author has these instructions for this version. Follow every one, as long as"
    " it doesn't break a hard rule above:"
)


def placeholder_table(labels: dict[str, dict[str, str]]) -> str:
    """"{r3} = kosher salt  [ingredient]", one line per Reference."""
    return "\n".join(f"{{{ref}}} = {v['label']}  [{v['kind']}]" for ref, v in labels.items())


def method_json(method: list[Step]) -> str:
    return json.dumps({"method": method}, ensure_ascii=False)


def research_message(title: str, equipment: list[str], rendered_steps: list[str]) -> str:
    """The research call's question: the Recipe with its References rendered as words."""
    steps = "\n".join(rendered_steps)
    return f"Recipe: {title}\nEquipment: {', '.join(equipment)}\nMethod:\n{steps}"


def beginner_message(
    title: str,
    equipment: list[str],
    notes: list[dict[str, str]],
    labels: dict[str, dict[str, str]],
    hobbyist: list[Step],
    author_notes: Sequence[str] = (),
) -> str:
    return (
        f"{BEGINNER_RULES}\n\nRecipe: {title}\nEquipment: {', '.join(equipment)}\n\n"
        f"Research notes:\n{json.dumps(notes, ensure_ascii=False, indent=1)}\n\n"
        f"What each placeholder renders as:\n{placeholder_table(labels)}\n\n"
        f"Original method (Hobbyist):\n{method_json(hobbyist)}"
        f"{author_notes_section(author_notes)}"
    )


def expert_message(
    title: str,
    equipment: list[str],
    labels: dict[str, dict[str, str]],
    hobbyist: list[Step],
    author_notes: Sequence[str] = (),
) -> str:
    return (
        f"{EXPERT_RULES}\n\nRecipe: {title}\nEquipment: {', '.join(equipment)}\n\n"
        f"What each placeholder renders as:\n{placeholder_table(labels)}\n\n"
        f"Original method (Hobbyist):\n{method_json(hobbyist)}"
        f"{author_notes_section(author_notes)}"
    )


def author_notes_section(author_notes: Sequence[str]) -> str:
    """The level's Revision notes (spec §4.3), last, so they read as the Author's word on this
    Revision; '' when there are none. The hard rules still win: the checks run either way."""
    if not author_notes:
        return ""
    # One line each, so a note written over several lines stays one bullet.
    lines = "\n".join("- " + " ".join(note.split()) for note in author_notes)
    return f"\n\n{AUTHOR_NOTES_HEADING}\n{lines}"


def retry_message(message: str, failures: dict[str, list[str]]) -> str:
    """The same request, with the checks the first attempt failed fed back (spec §6)."""
    lines = "\n".join(f"- {name}: {'; '.join(found)}" for name, found in failures.items())
    return f"{message}\n\n---\nYour previous attempt failed these checks; fix them:\n{lines}"

