"""PROTOTYPE — throwaway. Builds reader-page.html: 3 structurally different Reader recipe page variants
(switch with ?variant=A|B|C or the floating bar / arrow keys), using the real parsed brownie data from the
Revision prototype. Tailwind via CDN.  Run: python3 -I PROTOTYPE_build.py  then open reader-page.html.
Assumptions (flagged in the page): pan = 8×8 square, yield = 16 squares, placeholder headnote, no real photo."""
import json
from pathlib import Path
HERE = Path(__file__).parent
import sys
WHICH = sys.argv[1] if len(sys.argv) > 1 else "brownie"
src = json.loads((HERE.parent / ("revision-prompts/out/low.json" if WHICH == "brownie" else f"revision-prompts/out/{WHICH}-low.json")).read_text())
r = src["recipe"]
if WHICH == "brownie":
    for e in r["equipment"]:
        if e["type"] == "rect_pan" and not e["size"]: e["size"] = "8×8"
    r["yield"] = {"quantity": 16, "unit": "squares"}
else:  # PROTOTYPE stand-in for what Publishing would make the Author fill in (flagged in parse "missing")
    r["yield"] = {"quantity": 30, "unit": "pieces"}
# King Arthur chart lookups (stand-in for Publishing's matching step): liquid weights, and volumes for weight-only lines
KA = {e["item"]: e for e in json.loads((HERE.parents[1] / "research/king-arthur-weight-chart.json").read_text())}
MATCH = {"Whole milk": "Milk (fresh)", "Olive oil": "Olive oil", "Dark chocolate": "Chocolate (chopped)"}
from fractions import Fraction
def g_per_cup(e):
    q, u = e["volume"].split(" ", 1); q = float(Fraction(q)); per = {"cup": 1, "cups": 1, "tablespoons": 1/16, "tablespoon": 1/16, "teaspoon": 1/48, "teaspoons": 1/48}[u]
    return float(e["grams"].split(" ")[0]) / (q * per)
for g in r["groups"]:
    for l in g["lines"]:
        e = KA.get(MATCH.get(l["item"], ""))
        if not e: continue
        kinds = {m["kind"]: m for m in l["measures"]}
        if "volume" in kinds and "weight" not in kinds:
            v = kinds["volume"]; cups = v["min"] / {"ml": 236.6, "cup": 1, "tbsp": 1/16, "tsp": 1/48}[v["unit"]] if v["unit"] == "ml" else v["min"] * {"cup": 1, "tbsp": 1/16, "tsp": 1/48}[v["unit"]]
            w = round(cups * g_per_cup(e)); l["measures"].append({"kind": "weight", "min": w, "max": w, "unit": "g", "unit_plural": "g", "source": "King Arthur"})
        if "weight" in kinds and "volume" not in kinds:
            c = kinds["weight"]["min"] / g_per_cup(e); l["measures"].append({"kind": "volume", "min": c, "max": c, "unit": "cup", "unit_plural": "cups", "approx": True, "source": "King Arthur"})
if not r.get("headnote"): r["headnote"] = "[Placeholder headnote — the Author's intro would go here. Hidden at Expert.]"
data = {"recipe": r, "methods": {"hobbyist": r["method"], "beginner": src["revisions"]["beginner"]["method"], "expert": src["revisions"]["expert"]["method"]}}
html = (HERE / "PROTOTYPE_template.html").read_text().replace("/*DATA*/null", json.dumps(data, ensure_ascii=False))
# inline Tailwind (preview pane has no network and loads the page as a snapshot)
tw = (HERE / "tailwind-play.js").read_text().replace("</script", "<\\/script")
html = html.replace('<script src="tailwind-play.js"></script>', "<script>" + tw + "</script>")
outp = HERE / ("reader-page.html" if WHICH == "brownie" else f"reader-page-{WHICH}.html"); outp.write_text(html)
print("wrote", outp)
