# What does a Reader's recipe page look like on mobile and desktop?

Type: prototype
Status: resolved
Blocked by: 05, 06

## Question

Prototype the Reader recipe page: layout on mobile and desktop, Expertise Level control (Hobbyist default) with the AI-generated disclaimer beside it for Beginner/Expert, Scaling control, photo placement, ingredient and step presentation. Scaling control is ½× / 1× / 2×; an unavailable scale is disabled with its reason on hover/tap; the untested-scale warning appears on a scaled version whose pan changed. When the Author is signed in, the page shows an Edit button (hidden from Readers).

## Comments

**2026-12-05, review round 1 (Author).** Prototype: `prototypes/reader-page/` (layout D, built by `PROTOTYPE_build.py [brownie|paodequeijo]`).
- Layout: C's step cards inside A's single column. Photo in the column (not full-bleed); Equipment and Ingredients as explicit sections, open by default; B's sub-step numbering (3.1, 3.2).
- Step cards show "you'll need" chips at the same detail as the ingredient list. A finished mix (e.g. Ganache) is never shown as a needed ingredient.
- Controls are separate: Scaling + "Show grams" with Ingredients; Expertise Level + disclaimer with the Method. Disclaimer wording kept.
- Extras: Jump to method, Print, Keep screen on.
- "Show grams" checkbox, on by default; off hides grams everywhere. A weight-only ingredient gets its volume from the King Arthur chart at publish so it still shows with grams off.
- Reader choices (grams, Expertise Level, scale) are not remembered between visits.

**2026-12-05, second recipe (Pão de Queijo).** Decisions from testing, applied in the prototype and parse prompt:
- A cookie sheet / baking sheet / baking tray is the 13×18 half sheet pan (rectangular family); 2× = two sheets.
- Volumes are shown in cups/tbsp/tsp, never ml. When the Author writes ml and cups, the cups are stored.
- A weighed ingredient whose volume is below ¼ cup shows tbsp/tsp only (no grams).
- Temperatures are stored in °F; the app works out °C (oven temps to the nearest 10).
- The parse fixes basic grammar and stores plural forms (item and unit) in the same prompt; author notes are never dropped.

Still open: the "you'll need" rule (first direct mention; group expands only for lines never named), the egg "whisk 2, use 75g" note when the Author already says what the rest is for, ½× of a half sheet (9×13 + warning) for shaped pieces, and spoon rounding for small weighed amounts.

**2026-12-05, review round 3 (Author).** The "you'll need" rule stands. When the Author's line already says what the leftover egg is for, the app drops its "whisk 2, use 75g" note. ½× of a half sheet keeps the same sheet with no warning. Weighed ingredients shown in spoons round to the nearest ¼ tbsp.

## Answer

The prototype is in `prototypes/reader-page/` (layout D), tested with the brownie and Pão de Queijo recipes.

**Layout (same on phone and desktop):** a single column with the photo, title, headnote (hidden at Expert) and Makes/Pan, then Jump to method, Print and Keep screen on. Edit appears beside the title when the Author is signed in. Below that come three sections, open by default:
- **Equipment.**
- **Ingredients**, with the ½×/1×/2× control and a "Show grams" checkbox that is on by default.
  - An unavailable scale is disabled, with its reason on hover or tap.
  - The untested-scale warning sits above the list.
- **Method**, with the Expertise Level control and the disclaimer ("AI-written from the Hobbyist version. Amounts, times and temperatures are unchanged.").
  - Steps are cards numbered "N of M", with sub-steps numbered N.1, N.2.
  - Each card has "you'll need" chips at full ingredient-list detail.

**"You'll need" rule:** an ingredient appears once, on the first step that names it. An ingredient never named in the steps appears on the first step that names its group. Group names, which are finished mixes like Ganache, never appear. Fractional uses appear at every step with their own amount.

**Display rules settled here:**
- Grams off hides grams everywhere. A weight-only ingredient gets its volume from the King Arthur chart at publish.
- Volumes are shown in cups, tbsp and tsp, never ml.
- A weighed ingredient below ¼ cup shows spoons only, rounded to the nearest ¼ tbsp, with no grams.
- Temperatures are stored in °F. The app adds °C, rounding oven temperatures to the nearest 10.
- Plurals come from the parse.
- The egg-splitting note is dropped when the Author says what the rest is for.

**Pans:** a cookie sheet, baking sheet or baking tray is the 13×18 half sheet. At ½× it stays the same sheet with no warning; 2× uses two sheets.

**Reader choices** (grams, Expertise Level, scale) are not remembered between visits.
