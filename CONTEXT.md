# Recipes

A personal baking-recipe site: one Author publishes their own recipes; anyone can read them, with AI help layered on top.

## Glossary

**Author**
The single person who publishes recipes (the site owner). The only role that signs in.

**Admin area**
The signed-in part of the site (under `/recipes/admin`) where the Author publishes and edits Recipes. Never linked from Reader pages.

**Reader**
Anyone viewing the site. Reads recipes and uses the AI helpers; never signs in.

**Recipe**
A baking recipe published by the Author.

**Category**
The one grouping a Recipe belongs to on the home page (e.g. "Cookies", "Breads"). The Author grows the list and can rename a Category; none is ever removed. AI proposes one during Processing, preferring an existing Category; a new one joins the list only when the Recipe is published. Readers see only Categories that have a published Recipe. A renamed Category shows its new name everywhere, including in Milestones.
_Avoid_: "tag", "type".

**Ingredient group**
A named grouping of Ingredient lines (e.g. "Ganache", "Dry ingredients"). Groups organise the ingredient list only; they have no steps of their own. A simple Recipe has one unnamed group.
_Avoid_: "component", "section".

**Ingredient line**
One ingredient within an Ingredient group: item, optional brand (kept separate so items can be searched by name), measures, prep note, optional Substitution note, and whether it is optional.

**Substitution note**
The Author's own swap advice on an Ingredient line (e.g. "can also use vanilla extract"). Lives in the ingredient list, never in the steps. Not AI-generated.

**Method**
The single ordered list of Steps for a Recipe. Steps may act on any Ingredient group or line.

**Step**
One instruction in the Method. A Step may have one level of Sub-steps; no deeper nesting. Tips and notes live inside Steps.

**Reference**
A structured value embedded in Step text, rendered by the app rather than typed as prose. Every number and every mention of an ingredient, Ingredient group or piece of Equipment in a Step is a Reference (everyday items that aren't Equipment stay plain words). Kinds: ingredient (whole line, or a fraction of it shown as an amount), group, equipment, temperature, duration, and fixed amount (a measured quantity that isn't an ingredient and never scales, e.g. water for a double boiler).

**Equipment**
Tools from a predefined list only: baking pans (the Standard pans, muffin tin, cookie sheet, bundt, tube, springform) and tools (food scale, stand mixer, hand mixer, food thermometer, sieve, cooling rack, parchment paper). Each has an optional size. Steps refer to Equipment by name; the size lives only in the list. Everyday items (bowls, pots, saucepans, whisks) are not Equipment: they're plain words in Steps. The list grows only when the Author adds to it, choosing whether the new item is a pan, a counted item (like a muffin tin) or another tool.

**Base pan**
The pan a Recipe bakes in, with its size: a shaped pan, or a counted pan such as a muffin tin (sized in cups). Every Recipe that bakes in a pan names one; a Recipe with no pan (frosting, ganache, a sauce) is marked "No pan" and its pan is never scaled.
_Avoid_: "the pan" on its own when the Base pan is meant.

**Headnote**
Optional introductory paragraph by the Author at the top of a Recipe. Not a Step. Hidden at Expert level; shown unchanged at Hobbyist and Beginner.

**Expertise Level**
The Reader-selected setting that controls how a Recipe's steps are worded. Same recipe, different verbosity — not a change in difficulty. One of:
- **Hobbyist** — the default; the Author's own wording.
- **Beginner** — an AI rewrite of Hobbyist in plainer language with more thorough steps.
- **Expert** — an AI rewrite of Hobbyist with concise steps that skip what an expert already knows.

_Avoid_: "difficulty", "difficulty selector", "skill level", "hobby/pro".

**Revision**
The Beginner or Expert rewording of a Recipe's Method, produced by AI from the Hobbyist version when the Recipe is published, and stored with it. Only the Method changes; a Revision may split, merge, or re-nest Steps (e.g. add Sub-steps for Beginner, flatten them for Expert) but must keep every reference intact. Everything else is shared.
_Avoid_: "difficulty revision", "version".

**Processing**
The AI's first pass over the Author's pasted text: it turns the free text into a structured Recipe (Ingredient groups, Steps, References, Equipment, Category) and looks up missing weights. The Author then reviews the result.
_Avoid_: "reviewing" (that is the Author's job), "reading"; "parse" only in code.

**Review**
The Author's check of a Draft: the processed Recipe, the Revisions and the scales, before a Publish. Only the Author reviews; the AI processes.

**Publish**
Make a Draft live for Readers. The first Publish creates the Recipe for Readers; later ones replace what Readers see. A Publish that changes the Recipe saves a Milestone. Nothing goes live unless every Revision matches the Hobbyist version and passes its checks.

**Publishing flow**
The Author's step-by-step path in the Admin area from pasted text to a Publish: Processing, reviewing the result, comparing the Revisions, setting the scales, adding a photo.

**Draft stage**
One AI step of a Draft whose progress the Author watches: Processing, the weight lookups, the Beginner Revision or the Expert Revision. Each is waiting, running, done or failed.

**Draft**
An unpublished working copy of a Recipe in the Admin area: a new Recipe before its first publish, or changes to a published one. Readers never see a Draft.

**Milestone**
A saved copy of a Recipe exactly as it was at one Publish that changed it, kept as its history. The Author can view a Milestone and restore it into a Draft (replacing any unpublished changes, after a warning); nothing goes live until that Draft is published, which saves a new Milestone.
_Avoid_: "version" (confused with Revision), "snapshot", "backup".

**Unpublish**
Hide a published Recipe from Readers while keeping it, its Milestones and its photos. Republishing it brings back what was last live and saves no Milestone; it keeps its original place in "newest first". If a Draft is open, the Author chooses whether to republish the Draft or the last live version. Recipes are never deleted.

**Scaling**
Reader-selected ½× or 2× version of a Recipe (no other factors). Scaled versions are computed at publish by arithmetic, never AI, and stored. Amounts, yield, and Equipment change; temperatures and durations don't (unless the Author overrides them for that scale).

**Standard pan**
One of a fixed set of pan sizes Scaling may pick from: 8×8, 9×9, 9×13, 13×18 half sheet (a cookie sheet or baking sheet is a half sheet) (rectangular family); 8" and 9" round (round family); 9×5 loaf (loaf family). A scaled Recipe never changes pan family. A pan the Author adds to the Equipment list is a family of its own, with one size.

**Untested-scale warning**
Notice shown to Readers on a scaled version whose pan changed, saying the Recipe wasn't tested at that scale. Suppressed when the Author has overridden that scale.

**AI-generated disclaimer**
Notice shown beside the Expertise Level control when Beginner or Expert is selected, stating the text was AI-generated from the Hobbyist version.
