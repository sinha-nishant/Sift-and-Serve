# What is the structured shape of a Recipe?

Type: grilling
Status: resolved
Blocked by: 

## Question

Define the fully structured Recipe: fields (title, description, yield, times, equipment, photo, …), ingredient structure (quantity, unit, item, prep note, optional grams, grouping like 'for the ganache'), step structure, and how Revisions attach — which fields get rewritten per Expertise Level (steps only? notes? descriptions?) and which are shared. Must support Scaling and the free-text → AI parse target.

## Answer

Worked through with the Author against a real recipe (`/Brownie Recipe To Share.md`). Terms are in `/CONTEXT.md`.

**Recipe**
- Title (required); Headnote (optional, hidden at Expert, never rewritten).
- Yield (required): number + unit (e.g. `16` `squares`).
- Times (optional): prep, bake, rest/chill.
- Equipment list: name + optional size; the pan/vessel is required.
- Photo (optional, Supabase Storage).
- No separate notes/tips section: tips live in the Steps.
- Ordered **Ingredient groups** (one unnamed group for simple recipes). Groups have no steps of their own. Rejected the "Components with their own steps" shape: real recipes run one method across groups (see the Components rewrite discussed in-session).
- One **Method**: ordered Steps, each with at most one level of Sub-steps. Oven temperatures live in Steps.

**Ingredient line**
- Item + optional brand (separate, for search), prep note, Substitution note (the Author's own swaps; ingredient list only, never Steps), optional flag.
- Measures: at most one each of weight (g), volume (tsp/tbsp/cup/ml), count; all stored as decimals; one marked primary. Never two volume measures; never show more than two kinds.
- Display rules: weighed solids → grams first, volume in parens. Liquids → volume first, **always** grams in parens. tsp/tbsp → never shown with grams. Countables → count.
- Liquid grams: water by arithmetic (1 ml = 1 g); other liquids → the parse model looks up density via web search and computes grams (Author reviews).
- Named small amounts stored numerically, rendered by name: "pinch" = 0.125 tsp.
- Ranges: min with optional max; a range shows only when max exists and differs from min.

**References** — every number and every ingredient/group/equipment mention in Step text is a structured Reference, never plain text:
- ingredient (whole line → shows name only, e.g. "add the date syrup"; partial → stores a fraction of the line and shows the amount, e.g. "half the sugar (75g)")
- group (shows group name, e.g. "the dry ingredients")
- equipment (shows name only; size not repeated in Steps)
- temperature (min, optional max, optional convection value)
- duration (min, optional max)
- fixed amount (non-ingredient quantity, never scales, rendered as plain text, e.g. "1–2 cups of water")

**Revisions** rewrite only the Method. They may split, merge, and re-nest Steps (add Sub-steps for Beginner, flatten for Expert) but must preserve every Reference. Everything else is shared across Expertise Levels.

**Scaling** handoffs (to *How does Scaling behave?*): ½× and 2× only, precomputed; must account for Equipment; if a scale changes the pan size, show an explicit warning that the recipe wasn't tested at that scale.

## Amendments

**2026-12-05 (Reader page ticket, Pão de Queijo test).** Cookie sheet = 13×18 half sheet (rectangular family; 2× = two sheets). Volumes display in cups/tbsp/tsp, never ml (cups stored when the Author gives both). A weighed ingredient whose volume is below ¼ cup shows tbsp/tsp only. Temperatures stored in °F, °C computed by the app. Ingredient lines and count units carry plural forms from the parse.

**Amendment 2026-12-06 (browsing, editing tickets).**
- A Recipe has a `category`: one per Recipe, from a list the Author grows. Haiku proposes it during the parse, preferring existing Categories.
- A Recipe has a permanent `slug`.
- Published states are saved as Milestones in `recipe_milestones`, which hold full copies.
- Recipes are never deleted, only unpublished.
