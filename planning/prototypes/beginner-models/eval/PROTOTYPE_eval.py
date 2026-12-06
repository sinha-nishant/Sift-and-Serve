"""PROTOTYPE — throwaway. A small eval for the Beginner Revision prompt.

  python3 -I PROTOTYPE_eval.py process            # parse new recipe files in recipes/ into inputs/ (Haiku, cached)
  python3 -I PROTOTYPE_eval.py run haiku opus     # Beginner for every input x model with the current prompt (cached)
  python3 -I PROTOTYPE_eval.py review             # code checks + blind review page review-<version>.html
  python3 -I PROTOTYPE_eval.py score ratings.json # unblind the Author's ratings: per-model averages

Grading = automatic checks for the hard rules + the Author's own blind review (no AI judge).
The prompt version is a hash of the Beginner rules and system prompt, so every tweak gets its own run folder.
"""
import json, re, sys, html, hashlib, random, subprocess, textwrap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
import PROTOTYPE_beginner_models as B
P = B.P

RECIPES, INPUTS = HERE / "recipes", HERE / "inputs"
RECIPES.mkdir(exist_ok=True); INPUTS.mkdir(exist_ok=True)
VERSION = "v3-" + hashlib.sha256((B.BEGINNER_RULES + B.REVISION_SYSTEM).encode()).hexdigest()[:6]
RUNS = HERE / "runs" / VERSION

def slug(name): return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

# ---------- process: free text -> parsed Recipe (the app's Processing step), once per recipe ----------
def read_text(f):
    if f.suffix in (".rtf", ".doc", ".docx", ".html"):
        return subprocess.run(["textutil", "-convert", "txt", "-stdout", str(f)], capture_output=True, text=True).stdout
    return f.read_text()

def process():
    for name, src in (("brownies", B.RECIPES["brownie"]), ("pao-de-queijo", B.RECIPES["paodequeijo"])):
        dst = INPUTS / f"{name}.json"
        if not dst.exists(): dst.write_text(json.dumps({"source": src.name, "recipe": json.loads(src.read_text())["recipe"]}, indent=1, ensure_ascii=False))
    def one(f):
        dst = INPUTS / f"{slug(f.stem)}.json"
        if dst.exists(): return f"{f.name}: cached"
        text = read_text(f)
        recipe, pm = P._call(P.PARSE_SYSTEM, text, P.RECIPE_SCHEMA, "low", 48000); c = P.check_parse(recipe)
        if not P.ok(c):
            recipe, _ = P._call(P.PARSE_SYSTEM, text + "\n\n---\nYour previous attempt failed these checks; fix them:\n" + json.dumps(c), P.RECIPE_SCHEMA, "low", 48000)
            c = P.check_parse(recipe)
        dst.write_text(json.dumps({"source": f.name, "recipe": recipe, "parse_checks": c}, indent=1, ensure_ascii=False))
        return f"{f.name}: {recipe['title']} ({'checks ok' if P.ok(c) else 'CHECKS FAILED: ' + json.dumps(c)})"
    files = sorted(f for f in RECIPES.iterdir() if f.is_file() and not f.name.startswith("."))
    with ThreadPoolExecutor(4) as ex:
        for line in ex.map(one, files): print(line, flush=True)

def inputs(): return {f.stem: json.loads(f.read_text())["recipe"] for f in sorted(INPUTS.glob("*.json"))}

# ---------- run ----------
def run(models):
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / "prompt.txt").write_text(B.REVISION_SYSTEM + "\n\n-----\n\n" + B.BEGINNER_RULES)
    pairs = [tuple(x.split(":")) for x in models if ":" in x]  # "opus:brownies" runs one pair
    jobs = [(m, k, r) for k, r in inputs().items() for m in models if ":" not in m] + [(m, k, inputs()[k]) for m, k in pairs]
    jobs = [j for j in jobs if not (RUNS / f"{j[1]}--{j[0]}.json").exists()]
    def one(j):
        m, k, r = j
        try:
            notes, rm = B.research(m, r); rev, c, wm = B.write(m, r, notes)
            res = {"model": m, "input": k, "version": VERSION, "notes": notes, "beginner": rev, "checks": c, "metas": [rm] + wm,
                   "cost": sum(x["cost"] for x in [rm] + wm), "seconds": sum(x["seconds"] for x in [rm] + wm)}
            (RUNS / f"{k}--{m}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
            return f"{k} / {m}: ${res['cost']:.3f}, {res['seconds']:.0f}s"
        except BaseException as e:
            return f"{k} / {m}: FAILED {str(e)[:300]}"
    with ThreadPoolExecutor(5) as ex:
        for line in ex.map(one, jobs): print(line, flush=True)
    print("version", VERSION, "spent $%.2f" % sum(json.loads(f.read_text())["cost"] for f in RUNS.glob("*--*.json")))

# ---------- automatic checks (the hard rules) ----------
NUMBER_WORDS = re.compile(r"\b((one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|a couple of|a dozen)\s+(more\s+)?(seconds?|minutes?|hours?|cups?|tablespoons?|teaspoons?|inch(es)?|grams?|degrees?)|half an hour|an hour)\b", re.I)
BANNED = re.compile(r"\b(fridge|refrigerat\w*|freez\w*|chill\w*|wrist|lips?|taste it|tongue)\b", re.I)
MICROWAVE = re.compile(r"\bmicrowave", re.I)

def sentences(text): return [s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\{[rn]\d+\}", "X", text)) if s.strip()]

def auto_checks(run_, recipe):
    b = run_["beginner"]; texts = list(P.step_texts(b["method"]))
    long_s = [s for t in texts for s in sentences(t) if len(s.split()) > 25]
    words = [len(s.split()) for t in texts for s in sentences(t)]
    out = dict(run_["checks"])  # placeholders, stray digits, sources, thermometer
    out["number_words"] = sorted({m.group(0).lower() for t in texts for m in NUMBER_WORDS.finditer(t)})
    hobby = " ".join(P.step_texts(recipe["method"])).lower()  # the Author's own chilling etc. is allowed
    stem = lambda w: w.lower()[:5]
    out["banned_words"] = sorted({m.group(0).lower() for t in texts for m in BANNED.finditer(t) if stem(m.group(0)) not in hobby})
    out["microwave_outside_tip"] = [t[:120] for t in texts for s in sentences(t) if MICROWAVE.search(s) and not s.strip().lower().startswith("tip")]
    out["sentences_over_25_words"] = [s[:120] for s in long_s]
    stats = {"words": sum(words), "sentences": len(words), "avg_sentence": round(sum(words) / max(len(words), 1), 1)}
    return out, stats

# ---------- blind review page ----------
CRITERIA = [
    ("keeps", "Keeps every instruction, warning and target I wrote (nothing dropped, softened or changed)"),
    ("techniques", "Names and explains each technique (double boiler, blooming, folding…)"),
    ("cues", "Clear doneness cues a beginner can see, smell or time, without a thermometer"),
    ("mistakes", "Warns about the common mistakes that matter for this recipe"),
    ("no_additions", "Adds no steps, ingredients, tools or fixes I didn't write (a microwave tip is OK)"),
    ("style", "Short, plain, friendly sentences; not padded, not formal"),
]

def review():
    runs = [json.loads(f.read_text()) for f in sorted(RUNS.glob("*--*.json"))]
    ins = inputs(); rng = random.Random(VERSION)
    key, sections = {}, []
    for k, recipe in ins.items():
        rs = [r for r in runs if r["input"] == k]
        if not rs: continue
        rng.shuffle(rs)
        text = P.renderer(recipe)
        hobby = B_method(recipe["method"], text)
        cards = []
        for i, r in enumerate(rs):
            label = f"{k}:{chr(65 + i)}"; key[label] = r["model"]
            checks, stats = auto_checks(r, recipe)
            bad = {n: v for n, v in checks.items() if v}
            rtext = P.renderer(with_new(recipe, r["beginner"]["new_refs"]))
            crit = "".join(f'<label><input type=checkbox name="{c}"> {html.escape(t)}</label>' for c, t in CRITERIA)
            cards.append(f'''<div class=card data-id="{label}"><h3>Output {chr(65 + i)}</h3>
<p class=meta>{stats["words"]} words · {stats["sentences"]} sentences · average {stats["avg_sentence"]} words per sentence</p>
<div class="auto {'bad' if bad else 'good'}">{'Automatic checks: all passed' if not bad else 'Automatic checks failed: ' + html.escape(json.dumps(bad, ensure_ascii=False))}</div>
{B_method(r["beginner"]["method"], rtext)}
<fieldset><legend>Your review</legend>{crit}
<label class=overall>Overall <select name=overall><option value="">–</option>{"".join(f"<option>{n}</option>" for n in range(1, 6))}</select> (5 = I'd publish it as is)</label>
<textarea name=note placeholder="Notes: what's wrong or missing"></textarea></fieldset></div>''')
        sections.append(f'<section><h2>{html.escape(recipe["title"])}</h2><details><summary>Your Hobbyist version</summary>{hobby}</details><div class=cards>{"".join(cards)}</div></section>')
    (RUNS / "blind-key.json").write_text(json.dumps(key, indent=1))
    page = HERE / f"review-{VERSION}.html"
    page.write_text(PAGE.replace("%VERSION%", VERSION).replace("%BODY%", "".join(sections)))
    print("wrote", page)

def with_new(recipe, new_refs):
    import copy
    r = copy.deepcopy(recipe)
    for x in new_refs:
        r["refs"].append({"id": x["id"], "kind": "duration" if x["kind"] == "duration" else "amount", "target": "", "fraction": 0,
                          "min": x["min"], "max": x["max"], "unit": "inch" if x["kind"] == "size" else "min", "convection": 0})
    return r

def B_method(m, text):
    P.PH = re.compile(r"\{([rn]\d+)\}")
    out = ["<ol class=steps>"]
    for s in m:
        out.append(f"<li>{text(s['text'])}")
        if s["substeps"]: out.append("<ol class=sub>" + "".join(f"<li>{text(x)}</li>" for x in s["substeps"]) + "</ol>")
        out.append("</li>")
    return "".join(out) + "</ol>"

PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>PROTOTYPE — Beginner review %VERSION%</title><style>
body{font:15px/1.55 Georgia,serif;margin:0;padding:24px;color:#2b2118;background:#fbf8f2;max-width:1400px}
h1{font:600 22px system-ui,sans-serif;margin:0}.lede{font:14px system-ui,sans-serif;color:#5b4c3c;max-width:75ch}
h2{font:600 20px system-ui,sans-serif;border-top:2px solid #2b2118;padding-top:12px;margin-top:32px}h3{font:600 16px system-ui,sans-serif;margin:0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px;align-items:start}
.card{background:#fff;border:1px solid #e4dccf;border-radius:10px;padding:14px 16px}.meta{font:12px system-ui,sans-serif;color:#7a6a58;margin:2px 0 8px}
.auto{font:12px system-ui,sans-serif;border-radius:6px;padding:6px 8px}.good{background:#e6f2e8}.bad{background:#fbe3de}
.ref{border-radius:4px;padding:0 3px;background:#f1e6d4}.steps>li{margin:8px 0}
fieldset{font:13px system-ui,sans-serif;border:1px solid #e4dccf;border-radius:8px;margin-top:12px}fieldset label{display:block;margin:4px 0}
textarea{width:100%;min-height:60px;font:13px system-ui,sans-serif;margin-top:6px}.overall{margin-top:8px!important}
.bar{position:sticky;top:0;background:#fbf8f2;padding:10px 0;border-bottom:1px solid #e4dccf;font:14px system-ui,sans-serif;z-index:2}
button{font:600 14px system-ui,sans-serif;padding:6px 12px;border-radius:6px;border:1px solid #8a4b14;background:#8a4b14;color:#fff;cursor:pointer}
details{font:13px system-ui,sans-serif;margin:6px 0 12px}</style>
<h1>Beginner review — prompt %VERSION%</h1>
<p class=lede>Each output is labelled A, B… in a random order, so you don't know which model wrote it. Tick each statement that's true, give an overall score, and add notes. Your answers are saved in this browser as you go. When you're done, download them and tell me where the file is.</p>
<div class=bar><button id=dl>Download my ratings</button> <span id=count></span></div>
%BODY%
<script>
const KEY='beginner-review-%VERSION%';const saved=JSON.parse(localStorage.getItem(KEY)||'{}');
function collect(){const out={};document.querySelectorAll('.card').forEach(c=>{const r={};c.querySelectorAll('input[type=checkbox]').forEach(i=>r[i.name]=i.checked);
r.overall=c.querySelector('select').value;r.note=c.querySelector('textarea').value;out[c.dataset.id]=r});return out}
function save(){const d=collect();localStorage.setItem(KEY,JSON.stringify(d));document.getElementById('count').textContent=Object.values(d).filter(r=>r.overall).length+' of '+Object.keys(d).length+' rated'}
document.querySelectorAll('.card').forEach(c=>{const r=saved[c.dataset.id];if(r){c.querySelectorAll('input[type=checkbox]').forEach(i=>i.checked=!!r[i.name]);
c.querySelector('select').value=r.overall||'';c.querySelector('textarea').value=r.note||''}});
document.addEventListener('input',save);document.addEventListener('change',save);save();
document.getElementById('dl').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify({version:'%VERSION%',ratings:collect()},null,1)],{type:'application/json'}));
a.download='ratings-%VERSION%.json';a.click()};
</script>"""

# ---------- score ----------
def score(path):
    d = json.loads(Path(path).read_text()); runs_dir = HERE / "runs" / d["version"]
    key = json.loads((runs_dir / "blind-key.json").read_text()); agg = {}
    for label, r in d["ratings"].items():
        if not r.get("overall"): continue
        a = agg.setdefault(key[label], {"n": 0, "overall": 0, **{c: 0 for c, _ in CRITERIA}})
        a["n"] += 1; a["overall"] += int(r["overall"])
        for c, _ in CRITERIA: a[c] += bool(r.get(c))
    print(f"prompt {d['version']}")
    print(f"{'model':8} {'rated':>5} {'overall':>7} " + " ".join(f"{c:>12}" for c, _ in CRITERIA))
    for m, a in sorted(agg.items(), key=lambda x: -x[1]["overall"] / x[1]["n"]):
        print(f"{m:8} {a['n']:>5} {a['overall'] / a['n']:>7.2f} " + " ".join(f"{a[c] / a['n']:>11.0%} " for c, _ in CRITERIA))

if __name__ == "__main__":
    cmd, args = (sys.argv[1:2] or ["review"])[0], sys.argv[2:]
    {"process": lambda: process(), "run": lambda: run(args or ["haiku", "opus"]), "review": lambda: review(),
     "score": lambda: score(args[0])}[cmd]()
