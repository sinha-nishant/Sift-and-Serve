"""PROTOTYPE — throwaway. Answers: with the new Beginner prompt and a web search for common
mistakes, is Haiku 5.5 good enough, or does Sonnet 5.5 write a clearly better Beginner Revision?

Each model does its own two calls per recipe:
  1. research: Chat Completions + Gateway vercel:parallel_search -> pitfalls and doneness cues, with URLs
  2. write: Messages API, strict JSON, adaptive thinking, low effort -> Beginner method + new refs + sources
Input: the parsed Recipes already stored by ../revision-prompts (brownie, pão de queijo).
Run:  python3 -I PROTOTYPE_beginner_models.py      (writes out/*.json and beginner-models.html)
"""
import json, re, ssl, sys, time, html, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "out"; OUT.mkdir(exist_ok=True)
REV = HERE.parent / "revision-prompts"
sys.path.insert(0, str(REV))
import PROTOTYPE_revision_prompts as P  # reuse key loading, renderer, step helpers

CTX = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
MODELS = {  # USD per token, from the Gateway model pages
    "haiku": ("anthropic/claude-haiku-5.5", P.PRICE_IN, P.PRICE_OUT),
    "sonnet": ("anthropic/claude-sonnet-5.5", 2.0 / 1e6, 10.0 / 1e6),
    "opus": ("anthropic/claude-opus-5.5", 4.0 / 1e6, 20.0 / 1e6),
    "sol": ("openai/gpt-6.2-sol", 2.0 / 1e6, 10.0 / 1e6),
    "astra": ("openai/gpt-6.2-astra", 8.0 / 1e6, 40.0 / 1e6),
    "neon": ("google/gemini-4-neon", 3.0 / 1e6, 15.0 / 1e6),
    "carbon": ("google/gemini-4-carbon", 4.0 / 1e6, 20.0 / 1e6),
}
RECIPES = {"brownie": REV / "out/low.json", "paodequeijo": REV / "out/paodequeijo-low.json"}

def post(path, body, headers, timeout=280):
    req = urllib.request.Request("https://ai-gateway.vercel.sh" + path, data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", **headers})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r: resp = json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"HTTP {e.code} on {path}: {e.read().decode()[:800]}")
    return resp, round(time.time() - t, 1)

# ---------- 1. research ----------
RESEARCH_SCHEMA = P.obj({"points": P.arr(P.obj({"kind": {"type": "string", "enum": ["mistake", "doneness_cue", "technique"]},
                                                 "point": P.S(), "url": P.S(), "title": P.S()}))})
RESEARCH_SYSTEM = """You prepare notes for rewriting a baking recipe for a true beginner: someone who bakes about once a year, has never made this item, and owns no food thermometer.
Search the web (prefer King Arthur Baking, Serious Eats, America's Test Kitchen, BBC Good Food, Sally's Baking Addiction, and reputable recipe-specific sources).
Find, for THIS item and its techniques:
- the most common beginner mistakes and how to avoid them (e.g. overmixing, overwhipping, frosting before cooling, softening butter wrongly, a splitting ganache, overbaking);
- doneness cues a beginner can SEE, FEEL or TIME without a thermometer;
- short explanations of techniques the recipe uses.
Return 6-12 concise points. Each must carry the URL and page title you got it from. Only include points relevant to this recipe."""

def research(model_key, recipe):
    model, pin, pout = MODELS[model_key]
    text = P.renderer(recipe)
    hobby = "\n".join(re.sub("<[^>]+>", "", text(t)) for t in P.step_texts(recipe["method"]))
    body = {"model": model, "max_tokens": 16000,
            "messages": [{"role": "system", "content": RESEARCH_SYSTEM},
                         {"role": "user", "content": f"Recipe: {recipe['title']}\nEquipment: {', '.join(e['name'] for e in recipe['equipment'])}\nMethod:\n{hobby}"}],
            "tools": [{"type": "vercel:parallel_search", "config": {"mode": "fast"}}], "tool_choice": "required",
            "response_format": {"type": "json_schema", "json_schema": {"name": "notes", "strict": True, "schema": RESEARCH_SCHEMA}}}
    if model.startswith("google/"):  # Gemini can't force a tool call and strict JSON together: ask for JSON text instead
        del body["response_format"]
        body["messages"][0]["content"] += '\n\nAnswer with ONLY a JSON object, no prose: {"points": [{"kind": "mistake|doneness_cue|technique", "point": "...", "url": "...", "title": "..."}]}'
    resp, s = post("/v1/chat/completions", body, {"authorization": "Bearer " + P.KEY}, timeout=180)
    u = resp.get("usage") or {}
    content = resp["choices"][0]["message"]["content"]
    pts = json.loads(content[content.index("{"):content.rindex("}") + 1])["points"]
    return pts, {"label": "research", "seconds": s, "in": u.get("prompt_tokens", 0), "out": u.get("completion_tokens", 0),
                 "cost": u.get("prompt_tokens", 0) * pin + u.get("completion_tokens", 0) * pout}

# ---------- 2. write ----------
NEW_REF = P.obj({"id": P.S(), "kind": {"type": "string", "enum": ["duration", "size"]}, "min": P.N(), "max": P.N(), "unit": P.S()})
BEGINNER_SCHEMA = P.obj({"method": P.arr(P.STEP), "new_refs": P.arr(NEW_REF), "sources": P.arr(P.obj({"url": P.S(), "title": P.S()}))})
BEGINNER_RULES_V1 = """Rewrite for a BEGINNER: someone who bakes about once a year and has never made this item before. They own no food thermometer.
- Plain everyday words. Explain each technique and term the first time it appears, and say briefly why it matters.
- Add doneness cues wherever the original's are missing or vague: what to SEE, FEEL or TIME ("glossy and smooth", "springs back when pressed", "edges set, centre still soft"). Never rely on a thermometer. If the original gives a thermometer reading, keep its placeholder and add a cue to use without one.
- Warn about the common beginner mistakes that apply to THIS recipe (overmixing, overwhipping, frosting before it has cooled, how far and how to soften butter, telling when a ganache is splitting and how to rescue it, overbaking…), at the step where they happen. Use the research notes, and only what is relevant.
- Split long steps; use substeps for sequences. Warm and practical, not padded."""

# v3: v2 (tuned from the seven-model comparison) plus the Author's blind ratings of v2 (2026-12-06)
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
- Never tell the reader to touch the food to their skin (wrist, lip, finger) or taste it to judge temperature. Feeling the outside of a bowl or pan is fine.
- If the original gives a thermometer reading, keep its placeholder and add a cue to use without one.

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

EQUIPMENT
- For small tools a beginner may not own, say how to manage without them using everyday items: no parchment paper, grease the pan with oil or butter; no sieve, whisk the flour in the bowl to break up lumps; no cooling rack, set the pan on a heat-safe surface. Don't offer alternatives for appliances (stand mixer, food processor).
- Never suggest a tool, appliance or method the recipe doesn't already use, with one exception: where the recipe melts chocolate or butter over a double boiler or on the stove, always add one short "Tip:" offering the microwave instead (short bursts, stirring between each, stop while a few bits remain).

NEVER ADD
- Steps or actions the Author didn't ask for: no chilling, refrigerating or freezing, no resting, cooling or waiting periods the original doesn't have (e.g. "leave them on the tray for a few minutes"), no decorating. Advice on HOW to do the Author's own steps is welcome.
- Ingredients or amounts, including "fixes" like "add a little more flour" or "a splash of milk".
- Claims about how this item behaves (it spreads, rises, cracks, puffs) or instructions that follow from them ("space them well apart"), unless the ORIGINAL says so. Research notes describe other people's versions of this item, not the Author's; never use them for claims like these.
- Never change what a step does or what an ingredient is for. Read each step closely: "set aside 1 tablespoon of the pistachios, then pulse those with the cardamom" means the set-aside pistachios ARE the ones pulsed.

STYLE
- Short sentences: about 15 words, never more than 25. One idea per sentence.
- Plain, friendly and direct, never formal. Split long steps; use substeps for sequences. Don't pad."""
REVISION_SYSTEM = """You rewrite the METHOD of a baking recipe for a different reader. Ingredients, amounts, oven temperatures, bake times and equipment are fixed and are NOT yours to change.

The method contains reference placeholders like {r7}. Each stands for a fixed value or name that the app renders (the table shows what each renders as).
Hard rules:
1. Every placeholder in the original must appear in your rewrite at least once. Never invent {rN} placeholders.
2. Write NO digits anywhere outside placeholders, and never write amounts, times, temperatures or sizes as words ("three", "half an hour").
3. Use the placeholder where the rendered words go: "add the {r3}", not "add the sugar {r3}".
4. You may split, merge, nest (one level of substeps) and lightly reorder, but the baking process must stay the same.
5. Never add an ingredient, an amount, a tool or piece of equipment, an oven temperature or a new baking action (chilling, freezing, resting, decorating). Never drop or weaken an instruction, warning or target from the original. You MAY add explanations, doneness cues and warnings.
6. If a cue or warning needs a NEW time or size (e.g. "rest about 5 minutes", "roll to about ¼ inch"), declare it in new_refs with id n1, n2, … (kind "duration" in minutes, or "size" in inches, min/max, unit "min" or "inch") and write {n1} in the text. No new temperatures.
7. sources: the research-note URLs you actually drew on (copy url and title exactly). Empty if none.
8. Output only the JSON."""

def write(model_key, recipe, notes):
    model, pin, pout = MODELS[model_key]
    text = P.renderer(recipe)
    table = "\n".join(f"{{{x['id']}}} = {re.sub('<[^>]+>', '', text('{' + x['id'] + '}'))}  [{x['kind']}]" for x in recipe["refs"])
    user = (f"{BEGINNER_RULES}\n\nRecipe: {recipe['title']}\nEquipment: {', '.join(e['name'] for e in recipe['equipment'])}\n\n"
            f"Research notes:\n{json.dumps(notes, ensure_ascii=False, indent=1)}\n\nWhat each placeholder renders as:\n{table}\n\n"
            f"Original method (Hobbyist):\n{json.dumps({'method': recipe['method']}, ensure_ascii=False)}")
    def once(u):
        if not model.startswith("anthropic/"): return once_chat(u)
        body = {"model": model, "max_tokens": 32000, "system": REVISION_SYSTEM, "messages": [{"role": "user", "content": u}],
                "thinking": {"type": "adaptive"}, "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": BEGINNER_SCHEMA}}}
        resp, s = post("/v1/messages", body, {"x-api-key": P.KEY, "anthropic-version": "2023-06-01"})
        usage = resp["usage"]
        out = json.loads(next(b["text"] for b in resp["content"] if b["type"] == "text"))
        return out, {"seconds": s, "stop": resp.get("stop_reason"), "in": usage["input_tokens"], "out": usage["output_tokens"],
                     "cost": usage["input_tokens"] * pin + usage["output_tokens"] * pout}
    def once_chat(u):
        body = {"model": model, "max_tokens": 32000, "reasoning": {"effort": "low"},
                "messages": [{"role": "system", "content": REVISION_SYSTEM}, {"role": "user", "content": u}],
                "response_format": {"type": "json_schema", "json_schema": {"name": "beginner", "strict": True, "schema": BEGINNER_SCHEMA}}}
        resp, s = post("/v1/chat/completions", body, {"authorization": "Bearer " + P.KEY})
        usage = resp.get("usage") or {}
        out = json.loads(resp["choices"][0]["message"]["content"])
        i, o = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        return out, {"seconds": s, "stop": resp["choices"][0].get("finish_reason"), "in": i, "out": o, "cost": i * pin + o * pout}
    rev, m = once(user); m["label"] = "write"; metas = [m]
    c = check(rev, recipe, notes)
    if any(c.values()):
        rev, m2 = once(user + "\n\nYour previous attempt failed these checks; fix them:\n" + json.dumps(c)); m2["label"] = "write retry"; metas.append(m2)
        c = check(rev, recipe, notes)
    return rev, c, metas

PH = re.compile(r"\{([rn]\d+)\}")
def check(rev, recipe, notes):
    texts = list(P.step_texts(rev["method"])); used = {p for t in texts for p in PH.findall(t)}
    want = set(P.placeholders(recipe["method"])); new_ids = {x["id"] for x in rev["new_refs"]}
    note_urls = {n["url"] for n in notes}
    eq = {e["name"] for e in recipe["equipment"]}
    return {"missing_refs": sorted(want - used),
            "invented_refs": sorted(p for p in used if p.startswith("r") and p not in want),
            "new_refs_undeclared": sorted(p for p in used if p.startswith("n") and p not in new_ids),
            "new_refs_unused": sorted(new_ids - used),
            "stray_digits": [t for t in texts if re.search(r"\d", PH.sub("", t))],
            "thermometer_without_one": [t for t in texts if "thermometer" in t.lower()] if "food thermometer" not in eq else [],
            "sources_not_in_notes": [s["url"] for s in rev["sources"] if s["url"] not in note_urls]}

def run(model_key, tag):
    recipe = json.loads(RECIPES[tag].read_text())["recipe"]
    print(f"[{model_key}/{tag}] research…", flush=True)
    notes, rm = research(model_key, recipe)
    print(f"[{model_key}/{tag}] write… ({len(notes)} notes)", flush=True)
    rev, c, wm = write(model_key, recipe, notes)
    res = {"model": model_key, "tag": tag, "notes": notes, "beginner": rev, "checks": c, "metas": [rm] + wm,
           "cost": sum(m["cost"] for m in [rm] + wm), "seconds": sum(m["seconds"] for m in [rm] + wm)}
    (OUT / f"{tag}-{model_key}.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    print(f"[{model_key}/{tag}] done ${res['cost']:.4f} {res['seconds']}s checks_ok={not any(c.values())}", flush=True)
    return res

if __name__ == "__main__":
    chosen = sys.argv[1:] or list(MODELS)
    jobs = [tuple(c.split(":")) if ":" in c else None for c in chosen]  # "model:recipe" runs one pair
    jobs = [j for j in jobs if j] or [(m, t) for t in RECIPES for m in chosen]
    def safe(j):
        try: return run(*j)
        except BaseException as e: print(f"[{j[0]}/{j[1]}] FAILED: {e}"[:600], flush=True)
    with ThreadPoolExecutor(5) as ex: list(ex.map(safe, jobs))
