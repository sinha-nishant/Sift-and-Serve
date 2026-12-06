"""PROTOTYPE — throwaway. Answers: can Haiku (via Vercel AI Gateway) parse free text into the
structured Recipe with References, and write faithful Beginner/Expert Revisions?

Run:  python3 -I PROTOTYPE_revision_prompts.py
Reads the key from /Users/nishantsinha/Projects/Recipes/.env, the recipe from the brownie .md,
writes out/*.json and report.html next to this file. Stdlib only.
"""
import os, json, re, ssl, sys, time, html, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).parent
ROOT = Path("/Users/nishantsinha/Projects/Recipes")
OUT = HERE / "out"; OUT.mkdir(exist_ok=True)
MODEL = "anthropic/claude-haiku-5.5"
PRICE_IN, PRICE_OUT = 0.10 / 1e6, 0.50 / 1e6
CTX = ssl.create_default_context(cafile="/etc/ssl/cert.pem")

def load_key():
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith("AI_GATEWAY_API_KEY="):
            return line.split("=", 1)[1].strip().strip("'\"")
KEY = load_key()

# ---------- schemas (no nullables/unions: sentinels instead, to stay under strict-output limits) ----------
S = lambda: {"type": "string"}
N = lambda: {"type": "number"}
def obj(props, ): return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
def arr(item): return {"type": "array", "items": item}

STEP = obj({"text": S(), "substeps": arr(S())})
RECIPE_SCHEMA = obj({
    "title": S(),
    "headnote": S(),
    "yield": obj({"quantity": N(), "unit": S()}),
    "times": arr(obj({"kind": {"type": "string", "enum": ["prep", "bake", "cook", "rest", "chill"]}, "min_minutes": N(), "max_minutes": N()})),
    "equipment": arr(obj({"id": S(), "name": S(), "size": S(),
                          "type": {"type": "string", "enum": ["rect_pan", "round_pan", "loaf_pan", "muffin_tin", "other"]}})),
    "groups": arr(obj({"id": S(), "name": S(), "lines": arr(obj({
        "id": S(), "item": S(), "item_plural": S(), "brand": S(), "prep_note": S(), "substitution_note": S(), "optional": {"type": "boolean"},
        "primary": {"type": "string", "enum": ["weight", "volume", "count"]},
        "measures": arr(obj({"kind": {"type": "string", "enum": ["weight", "volume", "count"]}, "min": N(), "max": N(), "unit": S(), "unit_plural": S()})),
    }))})),
    "refs": arr(obj({
        "id": S(),
        "kind": {"type": "string", "enum": ["ingredient", "group", "equipment", "temperature", "duration", "amount"]},
        "target": S(), "fraction": N(), "min": N(), "max": N(), "unit": S(), "convection": N(),
    })),
    "method": arr(STEP),
    "missing": arr(S()),
})
REVISION_SCHEMA = obj({"method": arr(STEP)})

PARSE_SYSTEM = """You convert a baker's free-text recipe into a structured Recipe. You are a careful transcriber, not an editor.

IDs: Ingredient groups g1,g2…; ingredient lines i1,i2…; equipment e1,e2…; references r1,r2… .

INGREDIENTS
- Keep the author's groups and their order. A recipe with no headings gets one group with name "".
- item_plural = the plural form of item for counts above one ("Egg" → "Eggs"); same as item for mass nouns ("Garlic", "Water").
- item = the ingredient without brand or temperature/state words ("Dark chocolate"; "hot water" → item "Water", prep_note "hot"); brand = brand/maker or "" ("Guittard"). Product details like "63%" stay in item.
- prep_note = e.g. "softened", "for melting", "add after the ganache is prepared"; else "". Keep every note the author attaches to the line, including parenthetical ones ("remainder for egg wash"); never drop author text.
- substitution_note = the author's own swap advice for that ingredient; else "". Swap advice never goes in the method.
- optional = true only if the author says so.
- unit_plural on every measure: the plural of unit for amounts above one ("clove" → "cloves", "cup" → "cups"); same as unit when it has no plural ("g", "large", "tsp").
- measures: at most ONE weight (unit "g"), ONE volume (unit tsp|tbsp|cup|ml), ONE count (unit like "large", "whole"). Never two volume measures: if the author gives ml and a tsp/tbsp/cup amount, keep the tsp/tbsp/cup one ("200ml (3/4 cup + 2 tbsp)" → volume 0.875 cup); otherwise keep the one given. Convert "0.25 tbsp ≈ 0.82 tsp (≈ 3/4 tsp)" to the cleanest single value (0.75 tsp). "a pinch" = 0.125 tsp. min = the amount; max = min unless the author gives a range.
- primary: "count" for countables (eggs); "volume" for liquids measured by volume and for anything measured in tsp/tbsp; otherwise "weight".
- Water by volume: also add a weight measure (1 ml = 1 g; 1 cup = 236.6 ml; 1 tbsp = 14.79 ml; 1 tsp = 4.93 ml), rounded to whole grams. Other liquids with no weight given: do NOT invent a weight; add "weight needed: <item>" to missing.
- Drop totals the author computed (e.g. "components total ≈ 234 g").

EQUIPMENT — a predefined list only
Allowed equipment (use these exact names; size goes in "size"):
- Pans: "square pan" (8x8 or 9x9), "rectangular pan" (9x13), "half sheet pan" (13x18; a cookie sheet, baking sheet or baking tray IS a half sheet pan, size "13x18"), "round pan" (8" or 9"), "loaf pan" (9x5), "muffin tin", "bundt pan", "tube pan", "springform pan". Type: square/rectangular/half sheet → rect_pan, round → round_pan, loaf → loaf_pan, muffin tin → muffin_tin, others → other. An unspecified "pan" for baking is still a pan: pick the most likely type and leave size "" (and add "pan size" to missing).
- Tools: "food scale", "stand mixer", "hand mixer", "food thermometer", "sieve", "cooling rack", "parchment paper". All type other.
Everything else (bowls, pots, saucepans, whisks, spatulas…) is NOT equipment: leave it as plain words in the step. If a tool outside this list seems important (kitchen torch, piping bag), leave it as plain words AND add "equipment not in list: <tool>" to missing.

REFERENCES — the core rule
Every number and every mention of an ingredient, an ingredient group, or a piece of equipment in the method is a reference placeholder {rN}. After you are done, method text must contain NO digits at all outside placeholders.
- ingredient: target = line id. fraction = 1 when the whole line is meant ("add the date syrup"); a fraction when part is meant ("half the sugar" → 0.5). min/max/unit/convection = 0/0/""/0.
- group: target = group id ("the dry ingredients", "the ganache"). Others zero/"".
- equipment: target = equipment id ("the pan", "a sieve"). Size is NOT repeated in the step.
- temperature: min, max (= min unless range), unit "F", convection = convection temp or 0. "375F. 360F with convection" is ONE temperature ref. The app shows Celsius itself: when the author also gives Celsius ("400°F (200°C)"), make one Fahrenheit ref and drop the Celsius words from the step. A Celsius-only temperature is converted to Fahrenheit. target "", fraction 0.
- duration: min, max in minutes (seconds as fractions of a minute). "a minute or two" = min 1, max 2. target "", fraction 0.
- amount: a measured quantity that is not an ingredient line (water for a double boiler): min, max, unit. Never scales. target "", fraction 0.
The placeholder replaces the words it renders as: "Add {r3} to {r4}" renders "Add date syrup to the pan" style text — so write "add the {r3}", not "add the date syrup {r3}". A fractional ingredient renders as "sugar (75g)", so write "half the {r5}".
Each reference id is used in at least one step; reuse an id when the same thing is mentioned again with the same meaning.

METHOD
- Preserve the author's wording, meaning and order, except for replacing words with placeholders. Fix only basic grammar (agreement, plurals, missing articles, punctuation) without changing intent. Do not add, remove or simplify anything. Tips and warnings stay inside their step.
- Numbered sub-items become substeps (one level only).
- Strip markdown emphasis (**bold**, *italic*); keep the words.

OTHER
- yield: quantity 0, unit "" and add "yield" to missing if not stated. headnote: the author's intro paragraph or "". times: only if stated.
"""

LEVEL_RULES = {
    "beginner": """Rewrite for a BEGINNER baker: plain everyday words, more thorough. Explain unfamiliar techniques and terms the first time (e.g. what a double boiler is, what "blooming" does), say why steps matter and what things should look/feel like when done. Split long steps; use substeps for sequences. Keep it warm and practical, not padded.""",
    "expert": """Rewrite for an EXPERT baker: terse, imperative, minimal. Drop explanations of standard technique an experienced baker already knows (how a double boiler works, why to sift). Keep recipe-specific warnings and targets that an expert still needs. Merge trivial steps; flatten substeps where possible.""",
}
REVISION_SYSTEM = """You rewrite the METHOD of a baking recipe for a different reader. Ingredients, amounts, temperatures, times and equipment are fixed and are NOT yours to change.

The method contains reference placeholders like {r7}. Each stands for a fixed value or name that the app renders (the table below shows what each renders as).
Hard rules:
1. Every placeholder in the original must appear in your rewrite at least once. Do not invent placeholders.
2. Write NO digits anywhere outside placeholders. Never restate an amount, temperature, time, or size in words either ("three", "half an hour") — use the placeholder.
3. Use the placeholder where the rendered words go: "add the {r3}", not "add the date syrup {r3}".
4. You may split, merge, reorder within reason, and nest steps (one level of substeps), but the baking process must stay the same.
5. Add NO new instructions, settings, ingredients, techniques, or claims that are not in the original (e.g. do not add a heat level, a leavening agent, a tool). You may only explain, clarify, reorder, split, merge, or cut what is already there.
6. Output only the method.
"""

# ---------- API ----------
def call(system, user, schema, effort, max_tokens=16000):
    try:
        return _call(system, user, schema, effort, max_tokens)
    except json.JSONDecodeError:
        first = dict(LAST)
        print(f"  !! truncated JSON at max_tokens={max_tokens} ({first}); retrying with 48000", flush=True)
        r, m = _call(system, user, schema, effort, 48000); m["truncated_first_try"] = first; return r, m

LAST = {}
def _call(system, user, schema, effort, max_tokens):
    global LAST
    body = {"model": MODEL, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": user}],
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}}}
    req = urllib.request.Request("https://ai-gateway.vercel.sh/v1/messages", data=json.dumps(body).encode(),
        headers={"content-type": "application/json", "x-api-key": KEY, "anthropic-version": "2023-06-01"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=280, context=CTX) as r: resp = json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"HTTP {e.code}: {e.read().decode()[:800]}")
    dt = time.time() - t
    text = next(b["text"] for b in resp["content"] if b["type"] == "text")
    u = resp["usage"]
    meta = {"seconds": round(dt, 1), "stop": resp.get("stop_reason"), "in": u["input_tokens"], "out": u["output_tokens"],
            "thinking": (u.get("output_tokens_details") or {}).get("thinking_tokens", 0),
            "cost": u["input_tokens"] * PRICE_IN + u["output_tokens"] * PRICE_OUT}
    LAST = meta
    return json.loads(text), meta

# ---------- checks ----------
PH = re.compile(r"\{(r\d+)\}")
def step_texts(method):
    for s in method:
        yield s["text"]; yield from s["substeps"]
def placeholders(method): return [m for t in step_texts(method) for m in PH.findall(t)]
def stray_digits(method):
    return [t for t in step_texts(method) if re.search(r"\d", PH.sub("", t))]

def check_parse(r):
    ids = {x["id"] for x in r["refs"]}; used = set(placeholders(r["method"]))
    line_ids = {l["id"] for g in r["groups"] for l in g["lines"]}; grp_ids = {g["id"] for g in r["groups"]}; eq_ids = {e["id"] for e in r["equipment"]}
    bad_targets = [x["id"] for x in r["refs"] if (x["kind"] == "ingredient" and x["target"] not in line_ids)
                   or (x["kind"] == "group" and x["target"] not in grp_ids) or (x["kind"] == "equipment" and x["target"] not in eq_ids)]
    two_vol = [l["item"] for g in r["groups"] for l in g["lines"] if sum(m["kind"] == "volume" for m in l["measures"]) > 1]
    return {"undefined_placeholders": sorted(used - ids), "unused_refs": sorted(ids - used),
            "bad_targets": bad_targets, "stray_digits": stray_digits(r["method"]), "two_volume_measures": two_vol}

def check_revision(rev, hobby_method):
    want, got = set(placeholders(hobby_method)), set(placeholders(rev["method"]))
    return {"missing_refs": sorted(want - got), "invented_refs": sorted(got - want), "stray_digits": stray_digits(rev["method"])}

def ok(c): return not any(c.values())

# ---------- rendering ----------
NICE = {Fraction(1, 8): "⅛", Fraction(1, 4): "¼", Fraction(1, 3): "⅓", Fraction(1, 2): "½", Fraction(2, 3): "⅔", Fraction(3, 4): "¾"}
def qty(x, unit):
    if unit == "g": return f"{round(x)}" if x >= 10 else f"{round(x, 1):g}"
    whole = int(x); frac = Fraction(x - whole).limit_denominator(8)
    best = min(NICE, key=lambda f: abs(f - frac)) if frac else None
    if best is not None and abs(best - frac) > 0.06: return f"{x:g}"
    if frac and best is not None and best == 1: whole, best = whole + 1, None
    return (f"{whole}" if whole else "") + (NICE[best] if frac and best is not None else "") or "0"
def measure(m, mult=1.0):
    lo, hi = m["min"] * mult, m["max"] * mult
    q = qty(lo, m["unit"]) + (f"–{qty(hi, m['unit'])}" if hi > lo else "")
    u = m["unit"] + ("s" if m["unit"] == "cup" and hi > 1 else "")
    return f"{q}g" if m["unit"] == "g" else f"{q} {u}"
def line_amount(l, mult=1.0):
    ms = {m["kind"]: m for m in l["measures"]}; p = ms.get(l["primary"]) or (l["measures"][0] if l["measures"] else None)
    if not p: return ""
    out = measure(p, mult)
    if p["kind"] == "weight" and "volume" in ms and ms["volume"]["unit"] not in ("tsp", "tbsp"): out += f" (~{measure(ms['volume'], mult)})"
    if p["kind"] == "volume" and p["unit"] not in ("tsp", "tbsp") and "weight" in ms: out += f" ({measure(ms['weight'], mult)})"
    return out

def renderer(r):
    lines = {l["id"]: l for g in r["groups"] for l in g["lines"]}; groups = {g["id"]: g for g in r["groups"]}; eq = {e["id"]: e for e in r["equipment"]}
    refs = {x["id"]: x for x in r["refs"]}
    def one(rid):
        x = refs.get(rid)
        if not x: return f"⚠{rid}"
        k = x["kind"]
        if k == "ingredient":
            l = lines.get(x["target"]); name = l["item"].lower() if l else "?"
            return name if abs(x["fraction"] - 1) < 1e-9 else f"{name} ({line_amount(l, x['fraction'])})"
        if k == "group": g = groups.get(x["target"]); return (g["name"] or "ingredients").lower() if g else "?"
        if k == "equipment": e = eq.get(x["target"]); return e["name"].lower() if e else "?"
        if k == "temperature":
            t = f"{x['min']:g}" + (f"–{x['max']:g}" if x["max"] > x["min"] else "") + f"°{x['unit']}"
            return t + (f" ({x['convection']:g}°{x['unit']} convection)" if x["convection"] else "")
        if k == "duration":
            u = "minute" if x["max"] <= 1 and x["min"] <= 1 else "minutes"
            return f"{x['min']:g}" + (f"–{x['max']:g}" if x["max"] > x["min"] else "") + f" {u}"
        if k == "amount":
            u = x["unit"]; u = u + "s" if (x["max"] > 1 or x["min"] > 1) and u in ("cup", "inch", "quart", "liter") else ("inches" if u == "inch" and x["max"] > 1 else u)
            return f"{x['min']:g}" + (f"–{x['max']:g}" if x["max"] > x["min"] else "") + f" {u}"
        return rid
    def text(t, raw=False):
        t = html.escape(t)
        return PH.sub(lambda m: f'<span class="ref k-{refs.get(m[1], {}).get("kind", "x")}" title="{m[1]}">'
                      + (m[0] if raw else html.escape(one(m[1]))) + "</span>", t)
    return text

def method_html(method, text):
    out = ["<ol>"]
    for s in method:
        out.append(f"<li>{text(s['text'])}")
        if s["substeps"]: out.append("<ol>" + "".join(f"<li>{text(x)}</li>" for x in s["substeps"]) + "</ol>")
        out.append("</li>")
    return "".join(out) + "</ol>"

def checks_html(c):
    return "".join(f'<div class="chk {"bad" if v else "good"}">{"✗" if v else "✓"} {k.replace("_", " ")}{": " + html.escape(str(v)) if v else ""}</div>' for k, v in c.items())

def meta_html(ms):
    return " · ".join(f"{m['label']}: {m['seconds']}s, {m['in']} in / {m['out']} out ({m['thinking']} thinking), ${m['cost']:.4f}" for m in ms)

# ---------- run ----------
def run(effort, free_text):
    print(f"[{effort}] parse…", flush=True)
    recipe, pm = call(PARSE_SYSTEM, free_text, RECIPE_SCHEMA, effort); pm["label"] = "parse"
    pc = check_parse(recipe); metas = [pm]
    if not ok(pc):
        print(f"[{effort}] parse check failed, retrying once: {pc}", flush=True)
        recipe, pm2 = call(PARSE_SYSTEM, free_text + "\n\n---\nYour previous attempt failed these checks; fix them:\n" + json.dumps(pc), RECIPE_SCHEMA, effort)
        pm2["label"] = "parse retry"; metas.append(pm2); pc = check_parse(recipe)
    text = renderer(recipe)
    table = "\n".join(f"{{{x['id']}}} = {re.sub('<[^>]+>', '', text('{' + x['id'] + '}'))}  [{x['kind']}]" for x in recipe["refs"])
    hobby = json.dumps({"method": recipe["method"]}, ensure_ascii=False)

    def revise(level):
        user = f"{LEVEL_RULES[level]}\n\nWhat each placeholder renders as:\n{table}\n\nOriginal method (Hobbyist):\n{hobby}"
        rev, m = call(REVISION_SYSTEM, user, REVISION_SCHEMA, effort); m["label"] = level; ms = [m]
        c = check_revision(rev, recipe["method"])
        if not ok(c):
            print(f"[{effort}] {level} check failed, retrying once: {c}", flush=True)
            rev, m2 = call(REVISION_SYSTEM, user + "\n\nYour previous attempt failed these checks; fix them:\n" + json.dumps(c), REVISION_SCHEMA, effort)
            m2["label"] = level + " retry"; ms.append(m2); c = check_revision(rev, recipe["method"])
        return level, rev, c, ms
    print(f"[{effort}] beginner + expert in parallel…", flush=True)
    t = time.time()
    with ThreadPoolExecutor(2) as ex: revs = {lvl: (rv, c, ms) for lvl, rv, c, ms in ex.map(revise, ["beginner", "expert"])}
    fan = round(time.time() - t, 1)
    for _, _, ms in revs.values(): metas += ms
    res = {"effort": effort, "recipe": recipe, "parse_checks": pc, "revisions": {k: {"method": v[0]["method"], "checks": v[1]} for k, v in revs.items()},
           "metas": metas, "fanout_seconds": fan, "total_cost": sum(m["cost"] for m in metas)}
    (OUT / f"{os.environ.get('TAG', '') and os.environ['TAG'] + '-'}{effort}.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    print(f"[{effort}] done: ${res['total_cost']:.4f}, fan-out {fan}s", flush=True)
    return res

def section(res):
    r = res["recipe"]; text = renderer(r)
    ing = []
    for g in r["groups"]:
        ing.append(f"<h4>{html.escape(g['name'] or '(ungrouped)')} <small>{g['id']}</small></h4><ul>")
        for l in g["lines"]:
            extra = "".join(f'<div class="note">{lbl}: {html.escape(l[k])}</div>' for k, lbl in (("prep_note", "prep"), ("substitution_note", "sub")) if l[k])
            brand = f' <span class="brand">({html.escape(l["brand"])})</span>' if l["brand"] else ""
            ing.append(f"<li><b>{html.escape(line_amount(l))}</b> {html.escape(l['item'])}{brand} <small>{l['id']} · primary {l['primary']}</small>{extra}</li>")
        ing.append("</ul>")
    eq = "".join(f"<li>{html.escape(e['name'])}{' — ' + html.escape(e['size']) if e['size'] else ''} <small>{e['id']} · {e['type']}</small></li>" for e in r["equipment"])
    cols = [("Hobbyist (parsed — should match your wording)", r["method"], res["parse_checks"])] + \
           [(lvl.title(), v["method"], v["checks"]) for lvl, v in res["revisions"].items()]
    colhtml = "".join(f'<div class="col"><h3>{t}</h3>{checks_html(c)}{method_html(m, text)}</div>' for t, m, c in cols)
    raw = renderer(r)
    rawhtml = "<ol>" + "".join(f"<li>{raw(s['text'], True)}" + ("<ol>" + "".join(f"<li>{raw(x, True)}</li>" for x in s["substeps"]) + "</ol>" if s["substeps"] else "") + "</li>" for s in r["method"]) + "</ol>"
    reftable = "".join(f"<tr><td>{x['id']}</td><td>{x['kind']}</td><td>{html.escape(re.sub('<[^>]+>', '', text('{' + x['id'] + '}')))}</td></tr>" for x in r["refs"])
    return f"""<section><h2>Effort: {res['effort']}</h2>
<p class="meta">{meta_html(res['metas'])}<br>Beginner+Expert fan-out wall time: {res['fanout_seconds']}s · total cost ${res['total_cost']:.4f}</p>
<div class="grid"><div><h3>{html.escape(r['title'])}</h3><p>{html.escape(r['headnote']) or '<i>(no headnote)</i>'}</p>
<p>Yield: {r['yield']['quantity']:g} {html.escape(r['yield']['unit'])} · Missing: <b>{html.escape(', '.join(r['missing'])) or 'none'}</b></p>
<h4>Equipment</h4><ul>{eq}</ul>{''.join(ing)}
<details><summary>References ({len(r['refs'])})</summary><table>{reftable}</table></details>
<details><summary>Hobbyist method with raw placeholders</summary>{rawhtml}</details></div>
<div class="cols">{colhtml}</div></div></section>"""

CSS = """body{font:15px/1.5 system-ui,sans-serif;margin:24px;color:#222;background:#fafaf7}h2{border-top:3px solid #222;padding-top:12px}
.meta{font-size:13px;color:#555}.grid{display:grid;grid-template-columns:320px 1fr;gap:24px}.cols{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.col{background:#fff;border:1px solid #ddd;border-radius:8px;padding:12px}.ref{border-radius:4px;padding:0 3px}
.k-ingredient{background:#fde8c8}.k-group{background:#e3d9f7}.k-equipment{background:#d9ecf7}.k-temperature{background:#f9d4d4}.k-duration{background:#d6f2dc}.k-amount{background:#eee}
.chk{font-size:12px}.good{color:#2a7a3a}.bad{color:#b3261e;font-weight:600}small{color:#888}.note{font-size:12px;color:#666;margin-left:12px}.brand{color:#777}
table{font-size:12px;border-collapse:collapse}td{border-bottom:1px solid #eee;padding:2px 6px}li{margin:4px 0}"""

if __name__ == "__main__":
    import os, subprocess
    src = Path(os.environ.get("RECIPE", ROOT / "Brownie Recipe To Share.md")); TAG = os.environ.get("TAG", "")
    free_text = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(src)], capture_output=True, text=True).stdout if src.suffix == ".rtf" else src.read_text()
    free_text = re.sub(r"\[([^\]]+)\]\(x-apple-data-detectors://[^)]*\)", r"\1", free_text)
    efforts = sys.argv[1:] or ["low", "medium"]
    results = [run(e, free_text) for e in efforts]
    legend = "".join(f'<span class="ref k-{k}">{k}</span> ' for k in ["ingredient", "group", "equipment", "temperature", "duration", "amount"])
    (HERE / f"report{TAG and '-' + TAG}.html").write_text(f"<!doctype html><meta charset=utf-8><title>PROTOTYPE — Revision prompts</title><style>{CSS}</style>"
        f"<h1>PROTOTYPE — parse + Revision prompts (Haiku 5.5 via AI Gateway)</h1><p>Highlighted text = References rendered by the app. Legend: {legend}</p>"
        + "".join(section(r) for r in results))
    print("report:", HERE / f"report{TAG and '-' + TAG}.html")
