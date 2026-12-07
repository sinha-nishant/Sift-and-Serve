"""Beginner eval: Opus 5.5 (low effort, the app's real path) vs Nemotron 3 Ultra (high effort) on
the 4 eval recipes. Each model does its own research (web plugin, engine parallel) and writes the
Beginner Revision through the app's prompts, checks and one retry (revisions.write_revision).

usage: python run.py gen            # 8 runs, cached in out/
       python run.py judge          # rule checks + blind pairwise judge (both orders), cached
       python run.py report
"""
import json, random, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import urllib.request, urllib.error
from dotenv import dotenv_values

from recipes_api import ai
from recipes_api.ai import AIResult, AIError, OpenRouterClient, page_key
from recipes_api.progress import ProgressBatcher
from recipes_api.recipe_view import reference_labels, render_text
from recipes_api.revision_prompt import RESEARCH_SCHEMA, RESEARCH_SYSTEM
from recipes_api.revision_store import numbered
from recipes_api.revisions import (BEGINNER, OpenRouterResearch, research_question, write_revision,
                                   ResearchFailed)
from recipes_api.parse_checks import shape_errors

ROOT = Path("/Users/nishantsinha/Projects/Recipes")
HERE = Path(__file__).parent
import new_prompt
from recipes_api import revisions, revision_prompt
V3 = new_prompt.v3()
CURRENT = (revision_prompt.BEGINNER_SYSTEM, revision_prompt.BEGINNER_RULES)
V4 = new_prompt.v4()
import threading
PROMPT_LOCK = threading.Lock()
OUT = HERE / "out"; OUT.mkdir(exist_ok=True)
KEY = dotenv_values(ROOT / ".env")["OPENROUTER_KEY"]
RECIPES = ["brownie", "nankhatai", "pao-de-queijo", "pecan-sticky-buns", "gajar-ka-halwa"]
NEMO = "nvidia/nemotron-3-ultra-550b-a55b"
NEMO_PROVIDER = {"order": ["fireworks"], "allow_fallbacks": False, "require_parameters": True}  # coreweave (bf16) no longer serves it
JUDGE = "openai/gpt-6.2-astra"
BUDGET = 4.60

def recipe(name):
    return json.loads((ROOT / f"api/tests/fixtures/parsed/{name}.json").read_text())

def spent():
    total = 0.0
    for f in list(OUT.glob("*.json")) + list((OUT / "research").glob("*.json")):
        d = json.loads(f.read_text()); total += d.get("cost", 0) + d.get("research_cost", 0)
    return total

def guard():
    s = spent()
    if s > BUDGET: raise SystemExit(f"budget: ${s:.2f} spent, over ${BUDGET}")

# ---------- Nemotron through Chat Completions ----------
def chat(body, label):
    for attempt in range(4):
        req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                d = json.loads(r.read())
            if "error" in d: raise AIError(f"{label}: {str(d['error'])[:300]}")
            return d
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(float(e.headers.get("retry-after") or 5 * (attempt + 1))); continue
            raise AIError(f"{label}: HTTP {e.code} {e.read()[:300]!r}")

def rf(schema, name):
    return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}

class NemotronClient:
    """The app's AIClient protocol, for Nemotron at high reasoning effort."""
    def stream_json(self, *, system, user, schema, on_thinking, on_text, on_retry=None):
        d = chat({"model": NEMO, "provider": NEMO_PROVIDER, "max_tokens": 100_000,
                  "reasoning": {"effort": "high"}, "response_format": rf(schema, "beginner"),
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, "nemotron write")
        ch = d["choices"][0]; u = d.get("usage", {})
        stop = {"stop": "end_turn", "length": "max_tokens"}.get(ch.get("finish_reason"), ch.get("finish_reason"))
        text = ch["message"].get("content") or ""
        on_text(text)
        return AIResult(text, stop, u.get("prompt_tokens", 0), u.get("completion_tokens", 0), NEMO, float(u.get("cost") or 0))

def nemotron_research(question):
    d = chat({"model": NEMO, "provider": NEMO_PROVIDER, "max_tokens": 64_000, "reasoning": {"effort": "high"},
              "plugins": [{"id": "web", "engine": "parallel"}], "response_format": rf(RESEARCH_SCHEMA, "notes"),
              "messages": [{"role": "system", "content": RESEARCH_SYSTEM}, {"role": "user", "content": question}]}, "nemotron research")
    msg = d["choices"][0]["message"]; cost = float(d.get("usage", {}).get("cost") or 0)
    results = {page_key(a["url_citation"]["url"]) for a in msg.get("annotations") or [] if a.get("type") == "url_citation"}
    if not results: raise ResearchFailed("no search results")
    data = json.loads(msg.get("content") or "{}")
    if shape_errors(data, RESEARCH_SCHEMA): raise ResearchFailed("the notes aren't the schema")
    notes = [p for p in data["points"] if page_key(p["url"]) in results]
    return notes, len(data["points"]), cost

def opus_research(question):
    res = OpenRouterResearch(KEY)
    msg = res._call(question)
    from recipes_api.revisions import research_answer
    r = research_answer(msg)
    raw = len(ai.answer_json(msg)["points"])
    return r.notes, raw, r.cost

# ---------- gen ----------
# An arm is model-prompt: opus-v3, opus-v4, sonnet-v4 (medium effort), sonnethigh-v4 (Sonnet, high effort), nemotron-v4. Research is per model and recipe, shared by its arms.
(OUT / "research").mkdir(exist_ok=True)
def research(model, name):
    f = OUT / "research" / f"{name}--{model}.json"
    if f.exists(): return json.loads(f.read_text())
    guard(); t0 = time.monotonic()
    notes, raw, cost = (opus_research if model == "opus" else nemotron_research)(research_question(recipe(name)))
    d = {"notes": notes, "notes_raw": raw, "cost": cost, "seconds": round(time.monotonic() - t0)}
    f.write_text(json.dumps(d, indent=1, ensure_ascii=False)); return d

def gen_one(arm, name):
    f = OUT / f"{name}--{arm}.json"
    if f.exists(): return f"{name}/{arm}: cached"
    guard()
    model, version = arm.split("-")
    r = recipe(name)
    try:
        res_ = research("nemotron" if model == "nemotron" else "opus", name)  # Sonnet writes from Opus's notes, as in the app
    except Exception as e:
        return f"{name}/{arm}: RESEARCH FAILED {type(e).__name__}: {str(e)[:300]}"
    client = (OpenRouterClient(KEY, model=ai.BEGINNER_MODEL) if model == "opus"
              else OpenRouterClient(KEY, model=ai.EXPERT_MODEL) if model in ("sonnet", "sonnethigh") else NemotronClient())
    effort = {"sonnet": "medium", "sonnethigh": "high"}.get(model, "low")
    system, rules = V3 if version == "v3" else V4
    t1 = time.monotonic()
    with PROMPT_LOCK:  # the prompt is module state; one write at a time
        revisions.BEGINNER_SYSTEM, revision_prompt.BEGINNER_RULES = system, rules
        ai.EFFORT = effort
        try:
            out = write_revision(client, BEGINNER, r, ProgressBatcher(lambda s: None), res_["notes"])
        except Exception as e:
            (OUT / f"{name}--{arm}.failed.txt").write_text(f"{type(e).__name__}: {e}")
            return f"{name}/{arm}: WRITE FAILED {type(e).__name__}: {str(e)[:300]}"
        finally:
            revisions.BEGINNER_SYSTEM, revision_prompt.BEGINNER_RULES = CURRENT
            ai.EFFORT = "low"
    first = max((int(x["id"][1:]) for x in r["refs"]), default=0) + 1
    method, new_refs = numbered(out.revision, first)
    d = {"arm": arm, "recipe": name, "model": client.model if hasattr(client, "model") else NEMO, "effort": effort, "notes": res_["notes"], "write_seconds": round(time.monotonic() - t1),
         "cost": out.cost, "failed_checks": out.failed_checks, "method": method, "new_refs": new_refs,
         "sources": out.revision.sources}
    f.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    return f"{name}/{arm}: write ${out.cost:.3f}, failed checks {out.failed_checks}"

def gen(arms, recipes):
    for n in recipes:
        for a in arms: print(gen_one(a, n), flush=True)
    print(f"spent ${spent():.2f}")

# ---------- rendering + rule checks (the original eval's extra rules) ----------
def render(name, res):
    r = recipe(name); labels = reference_labels(r)
    for rid, ref in res["new_refs"].items():
        v = ref["min"] if ref["min"] == ref["max"] else f"{ref['min']}–{ref['max']}"
        labels[rid] = {"label": f"{v} {ref['unit']}"}
    lines = []
    for i, s in enumerate(res["method"], 1):
        lines.append(f"{i}. {render_text(s['text'], labels)}")
        lines += [f"   - {render_text(x, labels)}" for x in s["substeps"]]
    return "\n".join(lines)

def hobbyist(name):
    r = recipe(name); labels = reference_labels(r)
    return "\n".join(f"{i}. {render_text(s['text'], labels)}" + "".join(f"\n   - {render_text(x, labels)}" for x in s["substeps"])
                     for i, s in enumerate(r["method"], 1))

NUMBER_WORDS = re.compile(r"\b((one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|a couple of|a dozen)\s+(more\s+)?(seconds?|minutes?|hours?|cups?|tablespoons?|teaspoons?|inch(es)?|grams?|degrees?)|half an hour|an hour)\b", re.I)
BANNED = re.compile(r"\b(fridge|refrigerat\w*|freez\w*|chill\w*|wrist|lips?|taste it|tongue)\b", re.I)
MICROWAVE = re.compile(r"\bmicrowave", re.I)

def texts(method): return [t for s in method for t in [s["text"], *s["substeps"]]]
def sentences(t): return [s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\{[rn]\d+\}", "X", t)) if s.strip()]

def rule_checks(name, res):
    ts = texts(res["method"]); hobby = " ".join(texts(recipe(name)["method"])).lower()
    words = [len(s.split()) for t in ts for s in sentences(t)]
    return {
        "app_checks_failed": res["failed_checks"],
        "number_words": sorted({m.group(0).lower() for t in ts for m in NUMBER_WORDS.finditer(t)}),
        "banned_words": sorted({m.group(0).lower() for t in ts for m in BANNED.finditer(t) if m.group(0).lower()[:5] not in hobby}),
        "microwave_outside_tip": [s[:100] for t in ts for s in sentences(t) if MICROWAVE.search(s) and not s.strip().lower().startswith("tip")],
        "sentences_over_25_words": [s[:100] for t in ts for s in sentences(t) if len(s.split()) > 25],
    }, {"words": sum(words), "sentences": len(words), "avg_sentence": round(sum(words) / max(len(words), 1), 1)}

# ---------- judge ----------
CRITERIA = {
    "keeps": "Keeps every instruction, warning and target the Author wrote (nothing dropped, softened or changed)",
    "techniques": "Names and explains each technique the recipe uses",
    "cues": "Clear doneness cues a beginner can see, smell or time, without a thermometer (a rise given as visible height, e.g. how much taller it stands, is a good cue)",
    "mistakes": "Warns about the common mistakes that matter for this recipe",
    "no_additions": "Adds no steps, ingredients, amounts, appliances or fixes the Author didn't write. Measuring tips, ways to manage without a small tool (e.g. a fork for a sieve), and a microwave tip for melting are welcome, not additions",
    "style": "Short, plain, friendly sentences; not padded, not formal",
}
JUDGE_SYSTEM = """You grade two rewrites of a home baker's recipe Method for a true beginner (bakes about once a year, has never made this item, owns no food thermometer). You see the Author's original Method and two anonymous rewrites, A and B.
For each rewrite, decide for each criterion whether it fully holds (true/false), quoting the specific problem when false, and give an overall score 1-5 (5 = the Author could publish it as is). Then pick the better rewrite for a beginner, or "tie". Judge substance, not length: longer is not better. Check the Author's original line by line for anything dropped or changed."""

def judge_schema():
    crit = {"type": "object", "additionalProperties": False, "required": list(CRITERIA) + ["problems", "overall"],
            "properties": {**{c: {"type": "boolean"} for c in CRITERIA}, "problems": {"type": "array", "items": {"type": "string"}},
                           "overall": {"type": "integer"}}}
    return {"type": "object", "additionalProperties": False, "required": ["A", "B", "better", "why"],
            "properties": {"A": crit, "B": crit, "better": {"type": "string", "enum": ["A", "B", "tie"]}, "why": {"type": "string"}}}

def judge_one(name, order):  # order is 'armA~armB'
    f = OUT / f"judge--{name}--{order}.json"
    if f.exists(): return json.loads(f.read_text())
    guard()
    a, b = order.split("~")
    ra, rb = (json.loads((OUT / f"{name}--{m}.json").read_text()) for m in (a, b))
    crit = "\n".join(f"- {k}: {v}" for k, v in CRITERIA.items())
    user = (f"Recipe: {recipe(name)['title']}\n\nCriteria:\n{crit}\n\nAuthor's original Method:\n{hobbyist(name)}\n\n"
            f"Rewrite A:\n{render(name, ra)}\n\nRewrite B:\n{render(name, rb)}")
    d = chat({"model": JUDGE, "max_tokens": 32_000, "reasoning": {"effort": "medium"}, "response_format": rf(judge_schema(), "grade"),
              "messages": [{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": user}]}, "judge")
    out = {"order": order, "grade": json.loads(d["choices"][0]["message"]["content"]), "cost": float(d.get("usage", {}).get("cost") or 0)}
    f.write_text(json.dumps(out, indent=1, ensure_ascii=False)); return out

def run_judge(x, y, recipes):
    for n in recipes:
        for o in (f"{x}~{y}", f"{y}~{x}"):
            if (OUT / f"{n}--{x}.json").exists() and (OUT / f"{n}--{y}.json").exists(): judge_one(n, o)
    print(f"spent ${spent():.2f}")

def report(x, y, recipes):
    rows = {}
    for n in recipes:
        for m in (x, y):
            f = OUT / f"{n}--{m}.json"
            if not f.exists(): rows[(n, m)] = None; continue
            res = json.loads(f.read_text()); rc, st = rule_checks(n, res)
            rows[(n, m)] = {"res": res, "rules": rc, "stats": st, "grades": [], "wins": 0, "ties": 0}
        for o in (f"{x}~{y}", f"{y}~{x}"):
            f = OUT / f"judge--{n}--{o}.json"
            if not f.exists(): continue
            g = json.loads(f.read_text())["grade"]; a, b = o.split("~")
            for lab, m in (("A", a), ("B", b)):
                if rows.get((n, m)): rows[(n, m)]["grades"].append(g[lab])
            if g["better"] == "tie":
                for m in (a, b):
                    if rows.get((n, m)): rows[(n, m)]["ties"] += 1
            else:
                w = a if g["better"] == "A" else b
                if rows.get((n, w)): rows[(n, w)]["wins"] += 1
    print(json.dumps({f"{n}/{m}": None if v is None else {
        "write": f"${v['res']['cost']:.3f}, {v['res']['write_seconds']}s",
        "rules": {k: z for k, z in v["rules"].items() if z}, "stats": v["stats"],
        "overall": [g["overall"] for g in v["grades"]],
        "criteria_held": {c: sum(g[c] for g in v["grades"]) for c in CRITERIA},
        "problems": [p for g in v["grades"] for p in g["problems"]],
        "pairwise_wins": v["wins"], "ties": v["ties"]} for (n, m), v in rows.items()}, indent=1, ensure_ascii=False))
    for n in recipes:
        for o in (f"{x}~{y}", f"{y}~{x}"):
            f = OUT / f"judge--{n}--{o}.json"
            if f.exists(): g = json.loads(f.read_text())["grade"]; print(f"\n{n} [{o}] better={g['better']}: {g['why']}")
    print(f"\nspent ${spent():.2f}")

if __name__ == "__main__":
    cmd, x, y = sys.argv[1], sys.argv[2], sys.argv[3]
    recipes = sys.argv[4].split(",") if len(sys.argv) > 4 else RECIPES
    {"gen": lambda: gen([x, y], recipes), "judge": lambda: run_judge(x, y, recipes), "report": lambda: report(x, y, recipes)}[cmd]()
