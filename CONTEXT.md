# Recipes

A personal baking-recipe site: one Author publishes their own recipes; anyone can read them, with AI help layered on top.

## Glossary

**Author**
The single person who publishes recipes (the site owner). The only role that signs in.

**Admin area**
The signed-in part of the site (under `/recipes/admin`) where the Author publishes and edits Recipes. Never linked from Reader pages.

**Reader**
Anyone viewing the site. Reads published Recipes and picks the Expertise Level, Scaling and grams; never signs in.

**Recipe**
A baking recipe of the Author's, in one of four states: draft, published, unpublished or archived. Readers see it only while it is published. Draft → published ⇄ unpublished → archived, and draft ⇄ archived; nothing reaches published except by a Publish from draft or a republish from unpublished.

**Yield**
What a Recipe makes: a number and a unit word with its plural. The unit is pieces (30 cookies), servings (serves 8), an amount (2 cups) or whole items (1 loaf). Pieces, servings and amounts scale by the factor; a whole item stays 1 when the scale picks a different pan, and becomes 2 when the scale uses two pans.

**Category**
The one grouping a Recipe belongs to on the home page (e.g. "Cookies", "Breads"). The list starts with Cookies, Cakes, Breads, Pies and pastries, Bars and brownies, Desserts, Candy, Indian sweets (mithai: barfi, halwa, ladoo; never Candy), Savory snacks, and Frostings and fillings. The Author grows the list and can rename a Category; none is ever removed. AI proposes one during Processing, preferring an existing Category; a new one joins the list only when the Recipe is published. Readers see only Categories that have a published Recipe. A renamed Category shows its new name everywhere, including in Milestones.
_Avoid_: "tag", "type".

**Ingredient group**
A named grouping of Ingredient lines (e.g. "Ganache", "Dry ingredients"). Groups organise the ingredient list only; they have no steps of their own. A simple Recipe has one unnamed group.
_Avoid_: "component", "section".

**Ingredient line**
One ingredient within an Ingredient group: item (named in English; a term from another language stays only when it is the established baking name, like ganache or tangzhong), optional brand (kept separate so items can be searched by name), measures (or none, with a short phrase like "to taste" or "for dusting", which never scales), prep note, optional Substitution note, and whether it is optional.

**Substitution note**
The Author's own swap advice on an Ingredient line (e.g. "can also use vanilla extract"). Lives in the ingredient list, never in the steps. Not AI-generated. Like a prep note, it can hold References, so its amounts scale.

**Method**
The single ordered list of Steps for a Recipe. Steps may act on any Ingredient group or line.

**Step**
One instruction in the Method. A Step may have one level of Sub-steps; no deeper nesting. Tips and notes live inside Steps.

**Reference**
A structured value embedded in Step text, rendered by the app rather than typed as prose. Every number and every mention of an ingredient, Ingredient group or piece of Equipment in a Step, a prep note or a Substitution note is a Reference (everyday items that aren't Equipment stay plain words). Kinds: ingredient (whole line, or a fraction of it shown as an amount), group, equipment, temperature, duration, scaled amount (a measured or counted quantity that isn't an ingredient line but scales with the Recipe, e.g. "9 buns" or "(2 tbsp)" in a Substitution note; counts round to whole numbers), fixed amount (a measured quantity that isn't an ingredient and never scales, e.g. "1–2 cups of water" for a double boiler, the words included), and size (a length in inches that never scales, e.g. "1-inch cubes", "roll to ¼ inch").

**Equipment**
Tools from a predefined list only: baking pans (the Standard pans, muffin tin, cookie sheet, bundt, tube, springform) and tools (food scale, stand mixer, hand mixer, food processor, food thermometer, sieve, cooling rack, parchment paper, rolling pin, pastry brush). Each has an optional size. Steps refer to Equipment by name; the size lives only in the list. When a scale uses two of an item, its References read in the plural ("the two 9×13 pans"). Everyday items (bowls, pots, saucepans, whisks) are not Equipment: they're plain words in Steps. The list grows only when the Author adds to it, choosing whether the new item is a pan, a counted item (like a muffin tin) or another tool.

**Base pan**
The pan a Recipe bakes in, with its size: a shaped pan, or a counted pan such as a muffin tin (sized in cups). A Recipe cooked on the stove names the saucepan or pot it cooks in, which needs no size and is the same at every scale. A Recipe with no pan or pot (frosting, a no-bake mix) is marked "No pan" and its pan is never scaled. A Recipe that puts anything in the oven must name its Base pan.
_Avoid_: "the pan" on its own when the Base pan is meant.

**Headnote**
Optional introductory paragraph by the Author at the top of a Recipe. Free text, kept exactly as the Author wrote it: AI never corrects, rewrites or converts it, and its numbers never scale. Not a Step. Hidden at Expert level; shown unchanged at Hobbyist and Beginner.

**Total time**
How long a Recipe takes from start to finish, including proofing and chilling, but not the final cooling once it is out of the oven or off the heat. The Author fills it in, with the **active time** (the hands-on part, without proofing, chilling and resting when the baker is free); Processing estimates them when the recipe doesn't say (a Check item until the Author accepts or changes the estimate), and either is a Must fix while blank. Shown with the active time in brackets when the two differ, e.g. "About 4 hr (1 hr 15 min active)". Bake and cook times and oven temperatures are not Recipe-level: they live only in the Steps, as References.

**Expertise Level**
The Reader-selected setting that controls how a Recipe's steps are worded. Same recipe, different verbosity — not a change in difficulty. One of:
- **Hobbyist** — the default; the Author's own wording.
- **Beginner** — an AI rewrite of Hobbyist for someone who bakes about once a year and has never made this item: plainer language, more thorough steps, doneness cues where Hobbyist's are missing or vague, and warnings about common beginner mistakes (overmixing, frosting before it has cooled, overwhipping, how far and how to soften butter, telling when a ganache is splitting). It assumes the Reader has no food thermometer, so its cues are things to see, feel or time.
- **Expert** — an AI rewrite of Hobbyist with concise steps that skip what an expert already knows. It never drops a safety warning or a doneness cue.

_Avoid_: "difficulty", "difficulty selector", "skill level", "hobby/pro".

**Revision**
The Beginner or Expert rewording of a Recipe's Method, produced by AI from the Hobbyist version when the Recipe is published, and stored with it. Only the Method changes; a Revision may split, merge, or re-nest Steps (e.g. add Sub-steps for Beginner, flatten them for Expert) but must keep every reference intact. Everything else is shared. A Revision is rewritten only when the Hobbyist Steps change; edits to ingredients and their amounts reach it through References, so its text stays the same.

**Revision note**
The Author's saved instruction for one Revision level (e.g. "don't tell them to sift the flour"). Kept across later edits and sent with every rewrite of that level, so the Author never has to repeat it. The Author shapes a Revision only through Revision notes, never by typing its text.
_Avoid_: "difficulty revision", "version".

**Processing**
The AI's first pass over the Author's pasted text: it turns the free text into a structured Recipe (Ingredient groups, Steps, References, Equipment, Category) and looks up missing weights. The Author then reviews the result.
_Avoid_: "reviewing" (that is the Author's job), "reading"; "parse" only in code.

**Review**
The Author's check of a draft Recipe or of pending changes: the processed Recipe, the Revisions and the scales, before a Publish. Only the Author reviews; the AI processes.

**Publish**
Make a draft Recipe, or a Recipe's pending changes, live for Readers. The first Publish moves a Recipe from draft to published; later ones replace what Readers see. A Publish that changes the Recipe saves a Milestone. Nothing goes live unless every Revision matches the Hobbyist version and passes its checks.

**Publishing flow**
The Author's step-by-step path in the Admin area from pasted text to a Publish: Processing, reviewing the result, comparing the Revisions, setting the scales, adding a photo.

**Publishing stage**
One AI step of the Publishing flow whose progress the Author watches: Processing, the weight lookups, the Beginner Revision or the Expert Revision. Each is waiting, running, done or failed.

**Draft**
The state of a Recipe that isn't live and isn't one click from live: it must be reviewed and published. A new Recipe starts as a draft, and an unarchived Recipe returns to draft, keeping its slug, Milestones and photos. Readers never see it.
_Avoid_: "draft" for edits to a published Recipe; those are pending changes.

**Pending changes**
Edits to a published or unpublished Recipe that aren't live yet. Readers keep seeing the last published content until the Author publishes the changes; the Author can also discard them.

**Milestone**
A saved copy of a Recipe exactly as it was at one Publish that changed it, kept as its history. The Author can view a Milestone and restore it as pending changes (replacing any existing pending changes, after a warning); nothing goes live until those are published, which saves a new Milestone.
_Avoid_: "version" (confused with Revision), "snapshot", "backup".

**Unpublish**
Hide a published Recipe from Readers while keeping it, its Milestones and its photos. Republishing it brings back what was last live and saves no Milestone; it keeps its original place in "newest first". If it has pending changes, the Author chooses whether to republish with them or the last live version. Recipes are never deleted.

**Archive**
Put a draft or unpublished Recipe away: hidden from Readers and, by default, from the Admin area's recipe list, but kept whole. A published Recipe must be unpublished first. Unarchiving always returns it to draft, never straight to published.
_Avoid_: "delete", "trash".

**Scaling**
Reader-selected ½× or 2× version of a Recipe (no other factors). Scaled versions are computed at publish by arithmetic, never AI, and stored. Amounts, yield, and Equipment change; temperatures and durations don't (unless the Author overrides them for that scale).

**Standard pan**
One of a fixed set of pan sizes Scaling may pick from: 9×7 (a Base pan only: Scaling never picks it for another pan), 8×8, 9×9, 9×13, 13×18 half sheet (a cookie sheet or baking sheet is a half sheet) (rectangular family); 8" and 9" round (round family); 9×5 loaf (loaf family). A scaled Recipe never changes pan family. A pan is known by its shape and size, never its material: a 9×7 glass baking dish is the 9×7 rectangular pan. A pan the Author adds to the Equipment list is a family of its own, with one size.

**Untested-scale warning**
Notice shown to Readers on a scaled version whose pan changed, saying the Recipe wasn't tested at that scale. Suppressed when the Author has overridden that scale.

**Thermometer warning**
Notice shown to a Reader who picks Beginner on a Recipe whose Equipment includes a food thermometer, saying the Recipe needs one. It doesn't block anything.

**Sources**
The list of citations a Reader sees for values or tips the Author didn't write: looked-up weights, and the pages Beginner tips drew on.

**AI-generated disclaimer**
Notice shown beside the Expertise Level control when Beginner or Expert is selected, stating the text was AI-generated from the Hobbyist version.
