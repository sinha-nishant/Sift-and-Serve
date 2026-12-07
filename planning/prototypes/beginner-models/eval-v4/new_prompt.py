"""The updated Beginner instructions (v4), applied as text edits to the app's current ones."""
from recipes_api import revision_prompt as rp

OLD5 = "5. Never add an ingredient, an amount, a tool or piece of equipment, an oven temperature or a new baking action (chilling, freezing, resting, decorating). Never drop or weaken an instruction, warning or target from the original. You MAY add explanations, doneness cues and warnings."
NEW5 = "5. Never add an ingredient, an amount, an appliance, an oven temperature or a new baking action (chilling, freezing, resting, decorating). Never drop or weaken an instruction, warning or target from the original. You MAY add explanations, doneness cues, warnings, measuring tips and ways to manage without a small tool."

OLD_CUES = "- If the original gives a thermometer reading, keep its placeholder and add a cue to use without one."
NEW_CUES = OLD_CUES + """
- Where the original gives a rise as an amount ("doubled"), keep it, and you may add how it looks: how much taller it stands in its bowl or pan, or that it looks puffy and holds a dent when poked."""

OLD_EQUIP = """EQUIPMENT
- For small tools a beginner may not own, say how to manage without them using everyday items: no parchment paper, grease the pan with oil or butter; no sieve, whisk the flour in the bowl to break up lumps; no cooling rack, set the pan on a heat-safe surface. Don't offer alternatives for appliances (stand mixer, food processor).
- Never suggest a tool, appliance or method the recipe doesn't already use, with one exception:"""
NEW_EQUIP = """MEASURING AND EQUIPMENT
- Measuring tips are welcome where they matter: spoon flour into the cup and level it; level spoons with the back of a knife; read a liquid measure at eye level.
- For small tools a beginner may not own, say how to manage without them using everyday items: no parchment paper, grease the pan with oil or butter; no sieve, whisk the flour in the bowl or break up lumps with a fork; no cooling rack, set the pan on a heat-safe surface; no grater with a large side, use the coarsest side you have. Don't offer alternatives for appliances (stand mixer, food processor).
- Never suggest an appliance or cooking method the recipe doesn't already use, with one exception:"""

def v3():
    s, r = rp.BEGINNER_SYSTEM, rp.BEGINNER_RULES
    if NEW5 not in s: return s, r
    return s.replace(NEW5, OLD5), r.replace(NEW_CUES, OLD_CUES).replace(NEW_EQUIP, OLD_EQUIP)

def v4():
    s, r = v3()
    assert OLD5 in s and OLD_CUES in r and OLD_EQUIP in r
    return s.replace(OLD5, NEW5), r.replace(OLD_CUES, NEW_CUES).replace(OLD_EQUIP, NEW_EQUIP)
