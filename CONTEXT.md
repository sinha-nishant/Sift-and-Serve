# Sift & Serve

A baking-recipe site: Authors publish their own recipes; anyone can read them, with AI help layered on top.

## Glossary

**Author**
The role of a signed-in account: someone who publishes recipes on the site. There are no other accounts, so every signed-in person is an Author, whether or not they have published. All Authors are equal; each owns the recipes they publish. Accounts are only created from an Invitation or an approved Waitlist request. An Author's Publish needs no approval. Each Author has a monthly Processing allowance. When the Admin removes an Author, their Recipes are Unpublished and Archived.
_Avoid_: user, member, contributor

**Admin**
The site owner. An Author who can also edit, Publish, Unpublish or Archive any Author's recipe (the Author sees which unpublished changes and Versions are the Admin's, and can restore an earlier Version), is emailed whenever any recipe is Published or republished, has no Processing allowance, is the only one who signs in with TOTP, and lets new Authors in through Invitations and Waitlist requests.

**Invitation**
The Admin's offer of an account to a named email address. Needs no further approval: accepting it creates an Author.

**Waitlist request**
A visitor's ask to become an Author, giving an email and the name that becomes their Byline. Creates no account until the Admin approves it.

**Byline**
The Author's name shown on their Recipe and its card. There are no Author pages.

**Kitchen**
The signed-in part of the site, shared by every Author, where they publish and edit their own Recipes and see their Processing allowance and which of their Recipes the Admin has locked. The Admin's Kitchen also holds Waitlist requests, Invitations, the Authors, the Categories and every Author's Recipes. Linked from Reader pages only for a signed-in Author, who can sign out from any page.
_Avoid_: Admin area

**Reader**
Anyone viewing published Recipes, signed in or not: an Author reading the site is a Reader too. Picks the Expertise Level, Scaling and grams; needs no sign-in. The Recipe looks the same to everyone, except that an Author reading a Recipe they wrote, or the Admin reading any Recipe, can also open it for editing. The site's header is not part of that: a signed-in Author's header differs. A Reader can also hold a Recipe chat, which shows that Reader alone their Chat edits; a signed-in person's chats are saved, an anonymous Reader's live only in that browser tab.

**Recipe chat**
A Reader's conversation with AI about one published Recipe, tied to the Version that was live when it started. It answers questions and can make Chat edits; one per signed-in person per Recipe, which Start over clears.

**Chat edits**
The changes a Recipe chat makes to a Recipe as it was at one Version: Ingredient lines and Equipment swapped, dropped or added, and Step words at one Level. The Recipe itself never changes. The page shows them, marked in sage green, under the "Original / With my changes" toggle.
_Avoid_: calling the edited copy a "version": a Version is the whole Recipe at one Publish.

**Option**
A tappable answer the chat offers in its reply; a tap is sent as the Reader's next message and counts as one.

**Demo**
The page where anyone pastes a recipe to see it processed and rewritten at each Expertise Level, a few times a day; nothing is saved. It links the Showcase Recipe as a finished example.
_Avoid_: test drive (as a term), tryout

**Demo stage**
One AI step of a Demo run whose progress the visitor watches: Processing, the Beginner Revision or the Expert Revision. Each is waiting, running, done, failed or not run. "Processing" names only the first; the three together are the Demo stages.
_Avoid_: processing stage (for all three)

**Tour**
A short guided walk for Readers through the Demo and the Showcase Recipe at each Expertise Level, showing the ingredients listed with each step. Offered once per browser, on the home page or the Demo, never on a recipe page; it ends after the Demo when there is no Showcase Recipe.
_Avoid_: tutorial, onboarding

**Showcase Recipe**
The Admin's oldest Recipe still published, by its first Publish, which the Demo links (at Beginner) and the Tour walks through. There is none when the Admin has no published Recipe; another Author's Recipe is never the Showcase.

**Recipe**
A baking recipe of the Author's, in one of four states: draft, published, unpublished or archived. Readers see it only while it is published. Draft → published ⇄ unpublished → archived, and draft ⇄ archived; nothing reaches published except by a Publish from draft or a republish from unpublished.

**Yield**
What a Recipe makes: a number and a unit word with its plural. The unit is pieces (30 cookies), servings (serves 8), an amount (2 cups) or whole items (1 loaf). Pieces, servings and amounts scale by the factor; a whole item stays 1 when the scale picks a different pan, and becomes 2 when the scale uses two pans.

**Category**
The one grouping a Recipe belongs to on the home page (e.g. "Cookies", "Breads"). The list starts with Cookies, Cakes, Breads, Pies and pastries, Bars and brownies, Desserts, Candy, Indian sweets (mithai: barfi, halwa, ladoo; never Candy), Savory snacks, and Frostings and fillings. Any Author's Publish can grow the list; only the Admin renames a Category; none is ever removed. AI proposes one during Processing, preferring an existing Category; a new one joins the list only when the Recipe is published. Readers see only Categories that have a published Recipe. A renamed Category shows its new name everywhere, including in Versions.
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

**Technique span**
The whole Steps in one Level's Method (each with all its Sub-steps) that together carry out one technique, with a name ("melt chocolate over a water bath"), how it is done, and every tool it relies on with its job there (a saucepan "holds the simmering water"), including ones the Recipe never lists as Equipment (a saucepan, the stove). AI labels them on each Version after it is Published; Recipe chat reads them so a change to how a technique is done reaches every Step of it, each rewritten whole. Never shown to Authors or Readers.
_Avoid_: "technique group", "block". Not a Step: one span can run across Steps, and one Step can belong to several.

**Step timer**
A countdown a Reader starts by tapping a duration in a Step. Only waits get one: an offset ("1–2 minutes earlier"), a storage time or repeat ("keeps for 3 days", "every 10 minutes") or a time over 24 hours stays plain text. A range counts to its low end, then rings with the option to run on to the high end.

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
The Beginner or Expert rewording of a Recipe's Method, produced by AI from the Hobbyist Method when the Recipe is published, and stored with it. Only the Method changes; a Revision may split, merge, or re-nest Steps (e.g. add Sub-steps for Beginner, flatten them for Expert) but must keep every reference intact. Everything else is shared. A Revision is rewritten only when the Hobbyist Steps change; edits to ingredients and their amounts reach it through References, so its text stays the same.

**Revision note**
The Author's saved instruction for one Revision level (e.g. "don't tell them to sift the flour"). Kept across later edits and sent with every rewrite of that level, so the Author never has to repeat it. The Author shapes a Revision only through Revision notes, never by typing its text.
_Avoid_: "difficulty revision", "version".

**Processing**
The AI's first pass over the Author's pasted text: it turns the free text into a structured Recipe (Ingredient groups, Steps, References, Equipment, Category) and looks up missing weights. The Author then reviews the result.
_Avoid_: "reviewing" (that is the Author's job), "reading"; "parse" only in code.

**Processing allowance**
How many Processing runs an Author may start each month. Every run counts, including one started by replacing a draft's text; the Expertise Level rewrites that follow it don't count separately.

**Review**
The Author's check of a draft Recipe or of pending changes: the processed Recipe, the Revisions and the scales, before a Publish. Only the Author reviews; the AI processes.

**Publish**
Make a draft Recipe, or a Recipe's pending changes, live for Readers. The first Publish moves a Recipe from draft to published; later ones replace what Readers see. A Publish that changes the Recipe saves a Version. Nothing goes live unless every Revision matches the Hobbyist Method and passes its checks.

**Publishing flow**
The Author's step-by-step path in the Kitchen from pasted text to a Publish: Processing, reviewing the result, comparing the Revisions, setting the scales, adding a photo.

**Publishing stage**
One AI step of the Publishing flow whose progress the Author watches: Processing, the weight lookups, the Beginner Revision or the Expert Revision. Each is waiting, running, done or failed.

**Draft**
The state of a Recipe that isn't live and isn't one click from live: it must be reviewed and published. A new Recipe starts as a draft, and an unarchived Recipe returns to draft, keeping its slug, Versions and photos. Readers never see it.
_Avoid_: "draft" for edits to a published Recipe; those are pending changes.

**Pending changes**
Edits to a published or unpublished Recipe that aren't live yet. Readers keep seeing the last published content until the Author publishes the changes; the Author can also discard them.

**Version**
A saved copy of a Recipe exactly as it was at one Publish that changed it, kept as its history, with who Published it (its Author or the Admin). The Author can view a Version and restore it as pending changes (replacing any existing pending changes, after a warning); nothing goes live until those are published, which saves a new Version.
_Avoid_: "milestone" (its old name), "snapshot", "backup". Not a Revision: a Version is the whole Recipe at one Publish, a Revision is one Level's rewording within it.

**Unpublish**
Hide a published Recipe from Readers while keeping it, its Versions and its photos. Republishing it brings back what was last live and saves no Version; it keeps its original place in "newest first". If it has pending changes, the Author chooses whether to republish with them or with what was last live. Recipes are never deleted. When the Admin Unpublishes another Author's Recipe it is locked: its Author can't republish it until the Admin releases it.

**Archive**
Put a draft or unpublished Recipe away: hidden from Readers and, by default, from the Kitchen's recipe list, but kept whole. A published Recipe must be unpublished first. Unarchiving always returns it to draft, never straight to published.
_Avoid_: "delete", "trash".

**Scaling**
Reader-selected ½× or 2× of a Recipe (no other factors). Scaled Recipes are computed at publish by arithmetic, never AI, and stored. Amounts, yield, and Equipment change; temperatures and durations don't (unless the Author overrides them for that scale).

**Standard pan**
One of a fixed set of pan sizes Scaling may pick from: 9×7 (a Base pan only: Scaling never picks it for another pan), 8×8, 9×9, 9×13, 13×18 half sheet (a cookie sheet or baking sheet is a half sheet) (rectangular family); 8" and 9" round (round family); 9×5 loaf (loaf family). A scaled Recipe never changes pan family. A pan is known by its shape and size, never its material: a 9×7 glass baking dish is the 9×7 rectangular pan. A pan the Author adds to the Equipment list is a family of its own, with one size.

**Untested-scale warning**
Notice shown to Readers on a scaled Recipe whose pan changed, saying the Recipe wasn't tested at that scale. Suppressed when the Author has overridden that scale.

**Thermometer warning**
Dropped (2026-12-09). Beginner's steps give cues to see, feel or time in place of a temperature, so no notice says the Recipe needs a food thermometer.

**Sources**
The list of citations a Reader sees for values or tips the Author didn't write: looked-up weights, and the pages Beginner tips drew on.

**AI-generated disclaimer**
Notice shown beside the Expertise Level control when Beginner or Expert is selected, stating the text was AI-generated from the Hobbyist Method.
