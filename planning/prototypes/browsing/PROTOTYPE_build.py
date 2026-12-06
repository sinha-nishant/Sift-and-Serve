"""PROTOTYPE — throwaway. Builds browsing.html: 3 structurally different variants of the Reader home page at
/recipes (ticket 22), switchable with ?variant=A|B|C, the floating bar, or the arrow keys.
Run: python3 -I PROTOTYPE_build.py  then open browsing.html. No network: Tailwind is inlined from ../reader-page.
The two real recipes (brownie, pão de queijo) come from the Revision prototype output; the other 14 are made up.
Yields for the real recipes are the same stand-ins the reader-page prototype uses (16 squares / 30 pieces)."""
import json
from pathlib import Path
HERE = Path(__file__).parent
PROTOS = HERE.parent

def real(path, slug, yld, category, tags, added, photo, link):
    r = json.loads((PROTOS / path).read_text())["recipe"]
    bake = next((t for t in r["times"] if t["kind"] == "bake"), None)
    pan = next((e for e in r["equipment"] if "pan" in e["name"]), None)
    return {"slug": slug, "title": r["title"], "yield": yld, "bake": [bake["min_minutes"], bake["max_minutes"]],
            "pan": pan["name"] if pan else "", "category": category, "tags": tags, "added": added, "photo": photo,
            "ingredients": [l["item"] for g in r["groups"] for l in g["lines"]], "real": True, "link": link}

recipes = [
    real("revision-prompts/out/low.json", "brownie-recipe-to-share", "16 squares", "Bars & brownies", ["Chocolate"],
         "2026-11-28", ["#6b4a3c", "#2b1a15"], "../reader-page/reader-page.html?variant=D"),
    real("revision-prompts/out/paodequeijo-low.json", "pao-de-queijo", "30 pieces", "Breads", ["Gluten-free", "Savoury"],
         "2026-12-04", ["#f2d27a", "#c08a2e"], "../reader-page/reader-page-paodequeijo.html?variant=D"),
]
# Made-up fill. photo = two gradient stops for a placeholder block, or None (the Author hasn't added one).
FAKE = [
    ("Brown Butter Chocolate Chip Cookies", "24 cookies", [10, 12], "cookie sheet", "Cookies", ["Chocolate", "Make-ahead"], "2026-10-12", ["#d9a15b", "#7a4a22"], ["Butter", "Brown sugar", "Egg", "All-purpose flour", "Chocolate chips", "Flaky salt"]),
    ("Lemon Drizzle Loaf", "1 loaf (10 slices)", [50, 55], "loaf pan", "Cakes & loaves", ["Fruit"], "2026-09-20", None, ["Butter", "Granulated sugar", "Egg", "Self-raising flour", "Lemon", "Icing sugar"]),
    ("Cardamom Morning Buns", "12 buns", [22, 25], "muffin tin", "Pastry", ["Yeasted", "Weekend"], "2026-11-15", ["#e8c48a", "#9c6b3a"], ["Bread flour", "Instant yeast", "Milk", "Butter", "Cardamom", "Orange zest"]),
    ("Sourdough Sandwich Loaf", "1 loaf", [40, 45], "loaf pan", "Breads", ["Yeasted", "Weekend"], "2026-08-03", ["#caa27a", "#6e4b2e"], ["Bread flour", "Sourdough starter", "Water", "Honey", "Butter", "Salt"]),
    ("Olive Oil Banana Bread", "1 loaf (10 slices)", [55, 60], "loaf pan", "Cakes & loaves", ["Fruit"], "2026-07-19", None, ["Banana", "Olive oil", "Brown sugar", "Egg", "All-purpose flour", "Walnuts"]),
    ("Blueberry Crumb Bars", "16 bars", [40, 45], "square pan", "Bars & brownies", ["Fruit", "Make-ahead"], "2026-06-30", ["#8a7bb8", "#3e2f5c"], ["Blueberries", "Butter", "All-purpose flour", "Oats", "Lemon", "Cornstarch"]),
    ("Salted Oat Shortbread", "20 fingers", [25, 28], "square pan", "Cookies", ["Make-ahead"], "2026-05-11", None, ["Butter", "Oats", "All-purpose flour", "Granulated sugar", "Flaky salt"]),
    ("Victoria Sponge", "8 slices", [22, 25], "round pans", "Cakes & loaves", ["Fruit"], "2026-04-02", ["#f4d9c6", "#c9806b"], ["Butter", "Caster sugar", "Egg", "Self-raising flour", "Raspberry jam", "Heavy cream"]),
    ("Cheddar Scallion Scones", "8 scones", [18, 20], "half sheet pan", "Breads", ["Savoury"], "2026-03-14", None, ["All-purpose flour", "Cold butter", "Sharp cheddar", "Scallions", "Buttermilk", "Baking powder"]),
    ("Apple Galette", "6 slices", [40, 45], "half sheet pan", "Pastry", ["Fruit"], "2026-10-30", ["#e2b96b", "#a2552f"], ["All-purpose flour", "Cold butter", "Apples", "Brown sugar", "Cinnamon", "Egg"]),
    ("Molasses Ginger Cookies", "30 cookies", [9, 11], "cookie sheet", "Cookies", ["Make-ahead"], "2025-12-18", None, ["Molasses", "Butter", "Brown sugar", "Ground ginger", "Cinnamon", "Egg"]),
    ("Rosemary Focaccia", "12 pieces", [22, 25], "9×13 pan", "Breads", ["Yeasted", "Savoury"], "2026-02-08", ["#d8c27a", "#7d7a3a"], ["Bread flour", "Instant yeast", "Olive oil", "Rosemary", "Flaky salt"]),
    ("Coconut Macaroons", "20 macaroons", [18, 20], "half sheet pan", "Cookies", ["Gluten-free", "Chocolate"], "2026-01-20", None, ["Shredded coconut", "Egg white", "Granulated sugar", "Dark chocolate"]),
    ("Pumpkin Cheesecake Bars", "16 bars", [35, 40], "square pan", "Bars & brownies", ["Make-ahead"], "2026-11-02", ["#e59a52", "#8e4a1c"], ["Pumpkin purée", "Cream cheese", "Graham crackers", "Butter", "Egg", "Cinnamon"]),
]
import re
for t, y, b, pan, cat, tags, added, photo, ing in FAKE:
    recipes.append({"slug": re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-"), "title": t, "yield": y, "bake": b, "pan": pan,
                    "category": cat, "tags": tags, "added": added, "photo": photo, "ingredients": ing, "real": False, "link": "#"})

html = (HERE / "PROTOTYPE_template.html").read_text().replace("/*DATA*/null", json.dumps(recipes, ensure_ascii=False))
tw = (PROTOS / "reader-page/tailwind-play.js").read_text().replace("</script", "<\\/script")
html = html.replace('<script src="tailwind-play.js"></script>', "<script>" + tw + "</script>")
out = HERE / "browsing.html"; out.write_text(html)
print("wrote", out, f"({len(recipes)} recipes)")
