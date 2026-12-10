"""The Expert eval (#67): does Expert on Sonnet 5.5 keep the Author's steps, add nothing, and
read tersely enough to publish, and could a cheaper model do as well?

Run from `api/`:

    .venv/bin/python -m evals.expert_eval run [sonnet haiku]   # Expert for each recipe x model (cached)
    .venv/bin/python -m evals.expert_eval review               # the blind review page
    .venv/bin/python -m evals.expert_eval score <ratings.json> # the Author's ratings, unblinded

It writes with the app's own `write_revision`, so the prompt, the checks and the one retry are
exactly what ships. The inputs are the Author's recipes as Processing parsed them
(`tests/fixtures/parsed/`). Grading is the Author's own blind review, as for Beginner: no AI
judge. Outputs go to `evals/expert/<version>/`; the version is a hash of the Expert prompt and
schema, so a prompt change gets a run of its own.
"""

import hashlib
import html
import inspect
import json
import random
import sys
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from recipes_api.ai import EXPERT_MODEL, PROCESSING_MODEL, AIClient, OpenRouterClient
from recipes_api.parse_checks import ParsedRecipe
from recipes_api.progress import ProgressBatcher
from recipes_api.recipe_view import reference_labels, render_text
from recipes_api import revision_prompt
from recipes_api.revision_prompt import EXPERT_SCHEMA, EXPERT_SYSTEM
from recipes_api.revisions import EXPERT, RevisionFailed, write_revision

HERE = Path(__file__).parent / "expert"
FIXTURES = Path(__file__).parents[1] / "tests" / "fixtures" / "parsed"
MODELS = {"sonnet": EXPERT_MODEL, "haiku": PROCESSING_MODEL}

# The Author's checklist (#67), shorter than Beginner's.
CRITERIA = [
    ("keeps", "Keeps every safety warning, cue and target I wrote (nothing dropped, softened or changed)"),
    ("no_additions", "Adds nothing I didn't write: no steps, tips, tools or explanations"),
    ("terse", "Terse: what an experienced baker needs, no padding"),
    ("would_publish", "I'd publish it as is"),
]


def prompt_version(system: str = EXPERT_SYSTEM) -> str:
    """A hash of everything Expert is told: the system prompt, the schema, and the code that
    builds its messages (the user message and the retry), so any change gets a run of its own."""
    text = system + json.dumps(EXPERT_SCHEMA, sort_keys=True) + inspect.getsource(revision_prompt)
    return "expert-" + hashlib.sha256(text.encode()).hexdigest()[:6]


def recipes() -> dict[str, ParsedRecipe]:
    return {f.stem: json.loads(f.read_text()) for f in sorted(FIXTURES.glob("*.json"))}


# ---------- run ----------


def run(clients: Mapping[str, AIClient], inputs: Mapping[str, ParsedRecipe], out: Path) -> list[str]:
    """Expert for every recipe x model not already in `out`, in parallel. One line per job."""
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(m, k) for k in inputs for m in clients if not (out / f"{k}--{m}.json").exists()]

    def one(job: tuple[str, str]) -> str:
        model, name = job
        started = time.monotonic()
        try:
            outcome = write_revision(clients[model], EXPERT, inputs[name], ProgressBatcher(lambda _: None))
        except RevisionFailed as exc:
            return f"{name} / {model}: FAILED {exc.message}"
        except Exception as exc:  # one bad job shouldn't hide the others' results
            return f"{name} / {model}: FAILED {type(exc).__name__}: {str(exc)[:300]}"
        saved = {
            "recipe": name,
            "model": model,
            "version": prompt_version(),
            "method": outcome.revision.method,
            "failed_checks": outcome.failed_checks,
            "cost": outcome.cost,
            "seconds": round(time.monotonic() - started, 1),
        }
        (out / f"{name}--{model}.json").write_text(json.dumps(saved, indent=1, ensure_ascii=False))
        return f"{name} / {model}: ${outcome.cost:.4f}, {saved['seconds']:.0f} s"

    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(one, jobs))


# ---------- the blind review page ----------


def _method_html(method: Sequence[Mapping[str, Any]], labels: dict[str, dict[str, str]]) -> str:
    def text(t: str) -> str:
        return html.escape(render_text(t, labels))

    items = []
    for step in method:
        sub = "".join(f"<li>{text(x)}</li>" for x in step["substeps"])
        items.append(f"<li>{text(step['text'])}" + (f"<ol class=sub>{sub}</ol>" if sub else "") + "</li>")
    return f"<ol class=steps>{''.join(items)}</ol>"


def _words(method: Sequence[Mapping[str, Any]], labels: dict[str, dict[str, str]]) -> int:
    """Words as the Reader sees them, with References rendered."""
    return sum(len(render_text(t, labels).split()) for s in method for t in [s["text"], *s["substeps"]])


def review_page(
    inputs: Mapping[str, ParsedRecipe], outputs: Sequence[Mapping[str, Any]], version: str
) -> tuple[str, dict[str, str]]:
    """The page, and the key from each card's label ("brownie:A") to the model that wrote it.
    The order is shuffled per recipe, the same every time for one version."""
    rng = random.Random(version)
    key: dict[str, str] = {}
    sections = []
    for name, recipe in inputs.items():
        mine = sorted((o for o in outputs if o["recipe"] == name), key=lambda o: str(o["model"]))
        if not mine:
            continue
        rng.shuffle(mine)
        labels = reference_labels(recipe)
        hobbyist_words = _words(recipe["method"], labels)
        cards = []
        for i, o in enumerate(mine):
            letter = chr(65 + i)
            key[f"{name}:{letter}"] = str(o["model"])
            failed = o["failed_checks"]
            checks = (
                f'<div class="auto bad">Automatic checks failed: {html.escape(", ".join(failed))}</div>'
                if failed
                else '<div class="auto good">Automatic checks: all passed</div>'
            )
            boxes = "".join(f'<label><input type=checkbox name="{c}"> {html.escape(t)}</label>' for c, t in CRITERIA)
            options = "".join(f"<option>{n}</option>" for n in range(1, 6))
            cards.append(
                f'<div class=card data-id="{name}:{letter}"><h3>Output {letter}</h3>'
                f"<p class=meta>{_words(o['method'], labels)} words (yours: {hobbyist_words})</p>{checks}"
                f"{_method_html(o['method'], labels)}"
                f"<fieldset><legend>Your review</legend>{boxes}"
                f'<label class=overall>Overall <select name=overall><option value="">–</option>{options}</select>'
                " (5 = best)</label>"
                '<textarea name=note placeholder="Notes: what\'s wrong or missing"></textarea></fieldset></div>'
            )
        sections.append(
            f"<section><h2>{html.escape(recipe['title'])}</h2>"
            f"<details><summary>Your Hobbyist version</summary>{_method_html(recipe['method'], labels)}</details>"
            f"<div class=cards>{''.join(cards)}</div></section>"
        )
    return PAGE.replace("%VERSION%", version).replace("%BODY%", "".join(sections)), key


PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Expert review %VERSION%</title><style>
body{font:15px/1.55 system-ui,sans-serif;margin:0;padding:24px;color:#222;background:#fafafa;max-width:1400px}
h1{font-size:22px;margin:0}.lede{color:#555;max-width:75ch}h2{font-size:20px;border-top:2px solid #222;padding-top:12px;margin-top:32px}
h3{font-size:16px;margin:0}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px;align-items:start}
.card{background:#fff;border:1px solid #ddd;border-radius:10px;padding:14px 16px}.meta{font-size:12px;color:#777;margin:2px 0 8px}
.auto{font-size:12px;border-radius:6px;padding:6px 8px}.good{background:#e6f2e8}.bad{background:#fbe3de}.steps>li{margin:8px 0}
fieldset{font-size:13px;border:1px solid #ddd;border-radius:8px;margin-top:12px}fieldset label{display:block;margin:4px 0}
textarea{width:100%;min-height:60px;font:inherit;margin-top:6px}.overall{margin-top:8px!important}details{font-size:13px;margin:6px 0 12px}
.bar{position:sticky;top:0;background:#fafafa;padding:10px 0;border-bottom:1px solid #ddd;z-index:2}
button{font:600 14px system-ui,sans-serif;padding:6px 12px;border-radius:6px;border:0;background:#333;color:#fff;cursor:pointer}</style>
<h1>Expert review: prompt %VERSION%</h1>
<p class=lede>Each output is labelled A or B in a random order, so you don't know which model wrote it. Tick each statement that's true, give an overall score, and add notes. Your answers are saved in this browser as you go. When you're done, download them and tell me where the file is.</p>
<div class=bar><button id=dl>Download my ratings</button> <span id=count></span></div>
%BODY%
<script>
const KEY='expert-review-%VERSION%';const saved=JSON.parse(localStorage.getItem(KEY)||'{}');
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


def score(ratings: Mapping[str, Mapping[str, Any]], key: Mapping[str, str]) -> dict[str, dict[str, float]]:
    """Per model: how many outputs were rated (an overall score given), their average overall
    score, and the share of them that meets each criterion."""
    totals: dict[str, dict[str, float]] = {}
    for label, r in ratings.items():
        if not r.get("overall"):
            continue
        t = totals.setdefault(key[label], {"rated": 0, "overall": 0.0, **{c: 0.0 for c, _ in CRITERIA}})
        t["rated"] += 1
        t["overall"] += int(r["overall"])
        for c, _ in CRITERIA:
            t[c] += bool(r.get(c))
    return {m: {k: (v if k == "rated" else v / t["rated"]) for k, v in t.items()} for m, t in totals.items()}


# ---------- command line ----------


def client_for(env: Mapping[str, str], model: str) -> AIClient:
    client = OpenRouterClient.from_env(env, model)
    if client is None:
        raise SystemExit("No OpenRouter key: set OPENROUTER_KEY in .env")
    return client


def main(argv: Sequence[str]) -> None:
    import os

    from dotenv import dotenv_values

    command, args = (list(argv) or ["review"])[0], list(argv)[1:]
    out = HERE / prompt_version()
    if command == "run":
        env = {**{k: v for k, v in dotenv_values(Path(__file__).parents[2] / ".env").items() if v}, **os.environ}
        if unknown := [m for m in args if m not in MODELS]:
            raise SystemExit(f"Unknown model {', '.join(unknown)}: choose from {', '.join(MODELS)}")
        clients = {name: client_for(env, MODELS[name]) for name in args or list(MODELS)}
        for line in run(clients, recipes(), out):
            print(line, flush=True)
        spent = sum(json.loads(f.read_text())["cost"] for f in out.glob("*--*.json"))
        print(f"version {out.name}: ${spent:.3f} spent on its outputs")
    elif command == "review":
        outputs = [json.loads(f.read_text()) for f in sorted(out.glob("*--*.json"))]
        page, key = review_page(recipes(), outputs, out.name)
        (out / "blind-key.json").write_text(json.dumps(key, indent=1))
        (HERE / f"review-{out.name}.html").write_text(page)
        print("wrote", HERE / f"review-{out.name}.html")
    elif command == "score" and args:
        data = json.loads(Path(args[0]).read_text())
        key = json.loads((HERE / data["version"] / "blind-key.json").read_text())
        result = score(data["ratings"], key)
        print(f"prompt {data['version']}")
        print(f"{'model':8} {'rated':>5} {'overall':>7} " + " ".join(f"{c:>14}" for c, _ in CRITERIA))
        for m, t in sorted(result.items(), key=lambda x: -x[1]["overall"]):
            print(f"{m:8} {t['rated']:>5.0f} {t['overall']:>7.2f} " + " ".join(f"{t[c]:>14.0%}" for c, _ in CRITERIA))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
