"""PROTOTYPE — throwaway. Builds the Author's Publishing flow prototype, one page per test recipe:
publishing-paodequeijo.html and publishing-brownie.html. Three review variants on each (?variant=A|B|C or the bar).
Uses the real parse + Revision output from ../revision-prompts/out and the liquid-lookup results measured on
2026-12-05. Model calls are simulated with timers (real durations shown). Run: python3 -I PROTOTYPE_build.py"""
import json, subprocess
from pathlib import Path
HERE = Path(__file__).parent
ROOT = HERE.parents[3]
OUT = HERE.parent / "revision-prompts/out"

LOOKUPS = {  # measured with ../liquid-lookup (web search first, King Arthur row as fallback)
    "Whole milk": {"g_per_cup": 244, "source": "Web: USDA FoodData Central (whole milk, 1 cup = 244 g)", "url": "https://fdc.nal.usda.gov/fdc-app.html#/food-details/171265/nutrients", "seconds": 5.6},
    "Olive oil": {"g_per_cup": 200, "source": "Web: King Arthur ingredient weight chart (50 g per ¼ cup)", "url": "https://www.kingarthurbaking.com/learn/ingredient-weight-chart", "seconds": 4.7},
    "Dark chocolate": {"g_per_cup": 170, "source": "King Arthur table: Chocolate (chopped)", "url": "", "seconds": 0.6, "reverse": True},
}

def load(tag, src_file, raw_path):
    d = json.loads((OUT / src_file).read_text())
    raw = (subprocess.run(["textutil", "-convert", "txt", "-stdout", str(raw_path)], capture_output=True, text=True).stdout
           if raw_path.suffix == ".rtf" else raw_path.read_text())
    return {"tag": tag, "raw": raw, "recipe": d["recipe"], "metas": d["metas"],
            "methods": {"hobbyist": d["recipe"]["method"], "beginner": d["revisions"]["beginner"]["method"], "expert": d["revisions"]["expert"]["method"]},
            "lookups": {k: v for k, v in LOOKUPS.items() if any(l["item"] == k for g in d["recipe"]["groups"] for l in g["lines"])},
            "parseLog": parse_log(raw_path)}

def parse_log(raw_path):  # recorded by ../parse-streaming: summarized thinking + when each part of the JSON arrived
    import re
    stem = raw_path.stem.replace(" ", "_"); base = HERE.parent / "parse-streaming"
    tl, th = base / f"timeline-{stem}.json", base / f"thinking-summary-{stem}.txt"
    if not tl.exists(): return None
    events = json.loads(tl.read_text())
    thoughts = [[float(m.group(1)), m.group(2).strip()] for m in re.finditer(r"\[([\d.]+)s\] (.*?)(?=\n\[[\d.]+s\]|\Z)", th.read_text(), re.S) if len(m.group(2).strip()) > 2] if th.exists() else []
    return {"total": next(e[0] for e in events if e[1].startswith("stop")), "events": events, "thoughts": thoughts}

helpers = (HERE / "_helpers.js").read_text()
tw = (HERE / "tailwind-play.js").read_text().replace("</script", "<\\/script")
tpl = (HERE / "PROTOTYPE_template.html").read_text()
for tag, f, raw in [("paodequeijo", "paodequeijo-low.json", ROOT / "Pao de Queijo.rtf"), ("brownie", "low.json", ROOT / "Brownie Recipe To Share.md")]:
    data = load(tag, f, raw)
    html = (tpl.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False))
               .replace("/*HELPERS*/", helpers)
               .replace('<script src="tailwind-play.js"></script>', "<script>" + tw + "</script>"))
    (HERE / f"publishing-{tag}.html").write_text(html)
    print("wrote", HERE / f"publishing-{tag}.html")
