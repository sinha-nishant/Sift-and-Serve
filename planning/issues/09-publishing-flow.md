# What does the Publishing flow look like end to end?

Type: prototype
Status: resolved
Blocked by: 02, 05, 13, 14, 15

## Question

Prototype the Author's Publishing flow: paste free text → Haiku parses into the structured Recipe → Author reviews/edits the parsed fields → optional photo upload → fan-out Haiku calls generate Beginner and Expert Revisions → Author previews (and can regenerate) → publish. Decide: sync vs background job given Vercel limits, draft state, and what the Author can edit. The parse step also computes grams for liquids other than water via a web lookup of density (see the liquid-density ticket), and flags missing required fields (yield, pan) for the Author. The Author reviews the computed ½×/2× versions at publish and may override pan, bake time, and oven temperature per scale (see Scaling). Publishing lives in the Admin area at `/recipes/admin` (see Author sign-in). The UI must show the Author progress through each publishing stage as it happens (parse ~70s, then Revisions + fact-checks in parallel ~30s; total ~100s). From the Revision prototype: the review must make each Reference's target visible (wrong-target references pass automated checks); failed checks get one auto-retry, then are shown to the Author; tools not on the Equipment list are flagged for the Author to add.

## Comments

**2026-12-05, from the Pão de Queijo run.** The parse prompt now: maps cookie/baking sheets to the 13×18 half sheet pan; keeps cups over ml; one °F temperature reference (Celsius dropped from the step); stores `item_plural` and `unit_plural`; fixes basic grammar; keeps every author note. Review screen needs: yield is still often missing (flag); "equipment not in list: scoop" flagged; and a new failure to catch — after the grammar change the brownie parse wrote "enhances the chocolate" as plain words instead of a reference, which no current check detects (an ingredient name appearing outside a reference).

**2026-12-05, from the liquid-weights ticket.** After the parse, a lookup call runs for each liquid with no weight, in parallel with the Revisions: web search first, then the most similar King Arthur row. The review shows each looked-up weight with its source, and the Author can edit it. Progress UI: show the lookup as its own stage or inside the Revisions stage.

**2026-12-06, review round 1 (Author).** Prototype: `prototypes/publishing-flow/` (`PROTOTYPE_build.py` → `publishing-paodequeijo.html`, `publishing-brownie.html`; variants A one page, B preview + checklist, C two-phase wizard).
- Drafts: agreed. Each stage saves the draft as it finishes, so the Author can close the tab and come back.
- The weight lookup also runs in reverse for weight-only ingredients (see the liquid-weights ticket).
- Parse progress: measured with `prototypes/parse-streaming/` (streamed parse, brownie 76 s, Pão de Queijo 43 s). With the default thinking display, about 75% of the parse is silent thinking. With `thinking: {type: "adaptive", display: "summarized"}`, Haiku streams a readable progress line about every 1.3 s from the 2 s mark, at the same time and token cost. After thinking, the JSON arrives in schema order (ingredients, links, steps), so counts can be shown honestly. The prototype replays both recordings. Open: how progress reaches the browser (a streamed response through the www proxy, or the function writing progress to the draft while the browser polls), and whether the publish keeps running when the tab closes.

**2026-12-06, review round 2 (Author).**
- Layout: **C, the two-phase wizard.** Phase 1 runs the parse and the weight lookups; the Author checks the reading. Phase 2 runs the Revisions and checks; the Author compares versions, then sets scales, adds the photo and publishes. A and B are dropped.
- Who calls the AI Gateway: **FastAPI, always.** The browser never calls the Gateway and never sees the key. It talks only to FastAPI.
- Parse progress: FastAPI collects Haiku's summarized progress lines and saves one combined batch to the draft every 5 s. The browser checks the draft every 5 s and replaces the shown paragraph with the latest batch. A batch holds about four lines, which is enough time to read it. This settles the transport question as save-and-check polling, with no streamed response through the www proxy. Still to check before build: whether the publish keeps running on Vercel after the tab closes.
- Equipment editing, in "Check the reading":
  - Each item is a chip. A pan chip has a size select.
  - "Add equipment…" offers what's left of the predefined Equipment list, plus "New item for the list…", which adds the item to the list for every recipe.
  - × removes an item. It is disabled while any step, at any level, links to the item; the tooltip names those steps.
  - The recipe's base pan can't be removed, only resized.
  - The "isn't on your equipment list" issue's "Add to list" action does the same as "New item for the list".
- Prototype fixes: the page no longer skips redrawing while a dropdown has focus, and empty progress lines are dropped.

**2026-12-06, Author.** Confirmed the edit scope: in "Check the reading" the Author can edit everything except the Beginner and Expert text, which Haiku rewrites on request but the Author never types.

**2026-12-06, tab-close check.** Vercel's docs describe `waitUntil` (work after the response) only for Node.js and Edge. Nothing documented says a Python function keeps running after the browser disconnects. So the design doesn't depend on it (below). Max duration on Hobby is 300 s, and the longest stage measured is about 76 s.

## Answer

Prototype: `prototypes/publishing-flow/` (`PROTOTYPE_build.py` builds `publishing-paodequeijo.html` and `publishing-brownie.html`; variant C is the chosen one).

**Shape: a two-phase wizard in the Admin area** (`/recipes/admin/new`). Steps: Paste → Check the reading → Compare versions → Scales → Photo & publish.
- **Phase 1**, started by "Read my recipe":
  - Haiku parses the recipe (about 40–80 s).
  - The weight lookups run (search first, then a King Arthur row). They cover liquids with no weight and, in reverse, weight-only ingredients with no cup measure.
  - The Author then checks the reading.
- **Phase 2**, started from "Check the reading":
  - The Beginner and Expert Revisions are written in parallel, followed by their automated checks. A failing check is retried once, then shown to the Author.
  - Scales ½× and 2× are computed.
  - The Author compares the versions, sets the scales, adds an optional photo and publishes.

**Calls and progress**
- FastAPI makes every AI Gateway call; the key never reaches the browser.
- Each stage is its own FastAPI request and saves its result to the draft when it finishes.
- During the parse, FastAPI streams Haiku with `thinking: {type: "adaptive", display: "summarized"}`. It saves the progress lines to the draft as one combined batch every 5 s.
- Once the JSON starts arriving, the progress shows counts in schema order: ingredients, links, steps.
- The browser checks the draft every 5 s (save-and-check polling) and shows each stage's state: waiting, running with an estimate, done, or needs attention.
- There is no streamed response through the www proxy.

**Drafts and closing the tab**
- The draft is saved as each stage finishes, and the Author can close the tab.
- A stage that was running when the tab closed may or may not finish on Vercel; that isn't relied on. On reopening, the page reruns any stage that has no saved result.
- Build check: on the real deployment, start a publish, close the tab, and see whether the stage completes. This only decides whether the rerun is common or rare; it doesn't change the design.

**Check the reading: what the Author can edit**
- **Basics:** title, yield, headnote.
- **Equipment:**
  - Chips; pans have a size select.
  - "Add equipment…" offers the rest of the predefined list, plus "New item for the list…", which adds the item for every recipe.
  - × is disabled while any step links to the item, and its tooltip names those steps.
  - The base pan can be resized but not removed.
- **Ingredients:** each line's amount, item and notes. A looked-up weight shows its source and can be changed.
- **Hobbyist steps:**
  - The text is editable, and references show as coloured chips.
  - A chip's target and the fraction used can be changed.
- **Beginner and Expert text:** never typed by the Author. "Rewrite" asks Haiku again, and a rewritten level runs its checks again.

**Issues panel**
- **Must fix**, which blocks Publish: missing yield; missing pan size.
- **Check:** equipment not on the list; looked-up weights; an ingredient named in a step without a reference; a check still failing after the retry.
- **FYI:** a version that is stale after the Author edits the Hobbyist text.

**Scales:** the computed ½× and 2× are shown with per-scale overrides for pan, bake time and oven temperature.

**Photo:** optional and set on the last step. The upload path belongs to the photo-handling work.

**Amendment 2026-12-06 (browsing, editing tickets).**
- The parse also returns a Category: Haiku is given the existing list, picks one when it fits, and proposes a new one only when necessary. "Check the reading" shows it in Basics with a select plus "New category…".
- The slug is shown and editable before first publish.
- Editing reuses this wizard from "Check the reading", and "Publish changes" rewrites stale Revisions automatically.
