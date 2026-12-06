"""PROTOTYPE — throwaway. Builds beginner-models.html from out/*.json: Hobbyist | Haiku | Sonnet per recipe.
Run: python3 -I PROTOTYPE_report.py"""
import json, re, sys, html, copy
from pathlib import Path
HERE = Path(__file__).parent
REV = HERE.parent / "revision-prompts"
sys.path.insert(0, str(REV))
import PROTOTYPE_revision_prompts as P
P.PH = re.compile(r"\{([rn]\d+)\}")  # also render the Beginner-only new refs

NAMES = {"haiku": "Claude Haiku 5.5", "sonnet": "Claude Sonnet 5.5", "opus": "Claude Opus 5.5", "sol": "GPT-6.2 Sol",
         "astra": "GPT-6.2 Astra", "neon": "Gemini 4 Neon", "carbon": "Gemini 4 Carbon"}
TITLES = {"brownie": "Brownies", "paodequeijo": "Pão de Queijo"}
RECIPES = {"brownie": REV / "out/low.json", "paodequeijo": REV / "out/paodequeijo-low.json"}

def with_new(recipe, new_refs):
    r = copy.deepcopy(recipe)
    for x in new_refs:
        r["refs"].append({"id": x["id"], "kind": "duration" if x["kind"] == "duration" else "amount", "target": "", "fraction": 0,
                          "min": x["min"], "max": x["max"], "unit": "inch" if x["kind"] == "size" else "min", "convection": 0})
    return r

def method(m, text):
    out = ["<ol class=steps>"]
    for s in m:
        out.append(f"<li>{text(s['text'])}")
        if s["substeps"]: out.append("<ol class=sub>" + "".join(f"<li>{text(x)}</li>" for x in s["substeps"]) + "</ol>")
        out.append("</li>")
    return "".join(out) + "</ol>"

def words(m): return sum(len((s["text"] + " " + " ".join(s["substeps"])).split()) for s in m)

def column(name, d, recipe):
    b = d["beginner"]; r = with_new(recipe, b["new_refs"]); text = P.renderer(r)
    text2 = lambda t: re.sub(r'(<span class="ref k-\w+" title="n\d+">)', r'<span class="ref new" title="new">', text(t))
    ok = not any(d["checks"].values())
    srcs = "".join(f'<li><a href="{html.escape(s["url"])}">{html.escape(s["title"] or s["url"])}</a></li>' for s in b["sources"])
    notes = "".join(f'<li><b>{n["kind"].replace("_", " ")}</b>: {html.escape(n["point"])} <a href="{html.escape(n["url"])}">source</a></li>' for n in d["notes"])
    therm = ('<p class=warn>This recipe uses a food thermometer. You can still make it using the cues in each step.</p>'
             if any(e["name"] == "food thermometer" for e in recipe["equipment"]) else "")
    meta = " · ".join(f"{m['label']} {m['seconds']}s ${m['cost']:.4f}" for m in d["metas"])
    return (f'<div class="col m" data-m="{d["model"]}"><h3>{name}</h3><p class=meta>{len(b["method"])} steps · {words(b["method"])} words · '
            f'${d["cost"]:.3f} · {d["seconds"]:.0f}s<br>{meta}<br>checks: {"all passed" if ok else html.escape(json.dumps(d["checks"]))}</p>'
            f'{therm}<p class=disc>AI-written from the Hobbyist version. Amounts, times and temperatures are unchanged.</p>'
            f'{method(b["method"], text2)}<h4>Sources</h4><ol class=src>{srcs or "<li>none</li>"}</ol>'
            f'<details><summary>Research notes it searched for ({len(d["notes"])})</summary><ul class=notes>{notes}</ul></details></div>')

body = []
for tag, path in RECIPES.items():
    stored = json.loads(path.read_text()); recipe = stored["recipe"]; text = P.renderer(recipe)
    cols = [f'<div class=col><h3>Hobbyist (the Author\'s)</h3><p class=meta>{len(recipe["method"])} steps · {words(recipe["method"])} words</p>{method(recipe["method"], text)}'
            f'<details><summary>Old Beginner prompt (Haiku, before this change)</summary>{method(stored["revisions"]["beginner"]["method"], text)}</details></div>']
    for m in NAMES:
        cols.append(column(NAMES[m], json.loads((HERE / f"out/{tag}-{m}.json").read_text()), recipe))
    body.append(f"<section><h2>{TITLES[tag]}</h2><div class=cols>{''.join(cols)}</div></section>")

def summary():
    rows = []
    for m, name in NAMES.items():
        ds = [json.loads((HERE / f"out/{t}-{m}.json").read_text()) for t in RECIPES]
        def w(d): return sum(len((s["text"] + " " + " ".join(s["substeps"])).split()) for s in d["beginner"]["method"])
        rows.append(f"<tr><td>{name}</td>" + "".join(f"<td>${d['cost']:.3f}</td><td>{d['seconds']:.0f}s</td><td>{w(d)}</td><td>{len(d['beginner']['sources'])}</td>" for d in ds) + "</tr>")
    head = "".join(f"<th>{TITLES[t]} cost</th><th>time</th><th>words</th><th>sources</th>" for t in RECIPES)
    return f"<table class=sum><tr><th>Model (each with web search)</th>{head}</tr>{''.join(rows)}</table>"
OPTS = lambda sel: "".join(f'<option value="{m}"{" selected" if m == sel else ""}>{n}</option>' for m, n in NAMES.items())
PICK = f'<div class=pick>Compare <select id=a>{OPTS("haiku")}</select> with <select id=b>{OPTS("opus")}</select> beside the Hobbyist version</div>'
SCRIPT = """<script>function show(){const a=document.getElementById('a').value,b=document.getElementById('b').value;
document.querySelectorAll('.cols').forEach(c=>{const ms=[...c.querySelectorAll('.col.m')];ms.forEach(x=>x.classList.remove('on'));
[a,b].forEach(v=>{const el=ms.find(x=>x.dataset.m===v);if(el){el.classList.add('on');c.appendChild(el)}})})}
document.getElementById('a').onchange=show;document.getElementById('b').onchange=show;show()</script>"""
CSS = """body{font:15px/1.55 Georgia,serif;margin:0;padding:24px;color:#2b2118;background:#fbf8f2}
h1{font:600 22px system-ui,sans-serif;margin:0 0 4px}.lede{font:14px system-ui,sans-serif;color:#5b4c3c;max-width:70ch}
h2{font:600 20px system-ui,sans-serif;border-top:2px solid #2b2118;padding-top:12px;margin-top:32px}
.cols{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;align-items:start}.col.m{display:none}.col.m.on{display:block}
.pick{position:sticky;top:0;background:#fbf8f2;padding:10px 0;border-bottom:1px solid #e4dccf;font:14px system-ui,sans-serif;z-index:2}
select{font:14px system-ui,sans-serif;padding:3px 6px}table.sum{font:13px system-ui,sans-serif;border-collapse:collapse;margin:12px 0}
.sum td,.sum th{border-bottom:1px solid #e4dccf;padding:4px 10px;text-align:right}.sum th:first-child,.sum td:first-child{text-align:left}
.col{background:#fff;border:1px solid #e4dccf;border-radius:10px;padding:14px 16px}
h3{font:600 16px system-ui,sans-serif;margin:0 0 4px}h4{font:600 13px system-ui,sans-serif;margin:14px 0 4px}
.meta{font:12px system-ui,sans-serif;color:#7a6a58;margin:0 0 10px}
.disc{font:12px system-ui,sans-serif;color:#5b4c3c;background:#f3eee5;border-radius:6px;padding:6px 8px}
.warn{font:12px system-ui,sans-serif;background:#fff3cd;border:1px solid #f0d58a;border-radius:6px;padding:6px 8px}
.steps>li{margin:8px 0}.sub li{margin:3px 0}.ref{border-radius:4px;padding:0 3px;background:#f1e6d4}
.ref.new{background:#cfe9d6;outline:1px dashed #3d8a55}.k-temperature{background:#f6d6d0}.k-duration{background:#dcefe0}
.src,.notes{font:12px system-ui,sans-serif;color:#5b4c3c;padding-left:18px}a{color:#8a4b14}
details{font:13px system-ui,sans-serif;margin-top:10px}summary{cursor:pointer;color:#5b4c3c}
@media (max-width:1000px){.cols{grid-template-columns:1fr}}"""
(HERE / "beginner-models.html").write_text(
    f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>PROTOTYPE — Beginner: Haiku vs Sonnet</title><style>{CSS}</style>"
    f"<h1>PROTOTYPE — Beginner Revision: seven models, each with web search</h1>"
    f"<p class=lede>Same new Beginner prompt and the same stored Hobbyist parse. Each model searched the web for common mistakes and doneness cues, then rewrote the Method. "
    f"Shaded words are References the app renders; <span class='ref new'>green dashed</span> ones are new times or sizes Beginner added. Judge each against a reader who bakes once a year and has never made this item.</p>"
    + summary() + PICK + "".join(body) + SCRIPT)
print("wrote", HERE / "beginner-models.html")
