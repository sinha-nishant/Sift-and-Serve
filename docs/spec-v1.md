# Sift & Serve (Recipes v1) — build spec

Status: decided, 2026-12-06. Every item below was settled with the Author. Detail and reasoning live in the planning tickets (see [Sources](#sources)). Domain terms (Recipe, Revision, Expertise Level, Version…) are defined in [CONTEXT.md](../CONTEXT.md); this spec uses them exactly.

## 1. What v1 is

A personal baking-recipe site at **https://www.sinhanishant.com/recipes**.

- **The Author** pastes a recipe as free text. Haiku processes it into a structured Recipe (Processing) and looks up missing weights; Opus writes the Beginner Revision and Sonnet the Expert one. The Author reviews everything, adds an optional photo and publishes.
- **Readers** browse a photo grid. On a recipe page they switch Expertise Level (Hobbyist, Beginner, Expert), Scaling (½×, 1×, 2×) and grams on or off. It works on phones.

**In v1:** Author sign-in, Publishing, editing with pending changes and Versions, unpublishing, the home page, Reader recipe pages, step timers, the Expertise Level control with its disclaimer, Scaling, photos, sharing and search tags, monitoring.

**Not in v1 (later efforts):** Reader chat, now specified as Recipe chat in [spec-reader-chat.md](spec-reader-chat.md) (Sonnet 5.5; v1 must not block it, see §12), backups, AI substitutions, YouTube technique clips, metric/imperial conversion (grams are in scope), a full cook mode (step timers are in v1, §8), LLM cost tracking, "what can I make", evals, (multiple Authors by invitation are now §17), moving the bare `sinhanishant.com` off Squarespace.

## 2. Architecture

```
Reader / Author browser
        │  https://www.sinhanishant.com
        ▼
AWS Lightsail $24 instance (us-east-1, static IP, dual-stack)
  one FastAPI app (uvicorn, systemd), terminates HTTPS itself
    /                    → personal site static build (site/dist)
    /recipes/api/...     → API
    /recipes/assets/...  → React build, hashed files, cached 1 year
    /recipes/photos/...  → a Recipe photo, fetched from Supabase Storage, cached 1 year (§9)
    /recipes/...         → React index.html (never cached; recipe pages get meta tags filled in
                           and their body rendered on the server, §11)
    /sitemap.xml, /robots.txt, /.well-known/acme-challenge/
        │                         │                         │
        ▼                         ▼                         ▼
Supabase (free, us-east-1)   Supabase Storage          OpenRouter
Postgres + Auth              public photo bucket       Claude on Anthropic, web search
direct connection, IPv6      (FastAPI fetches photos   (FastAPI only; key never
                              from its CDN, §9)         reaches the browser)
```

- **Server:** Lightsail **$24** plan (`medium_3_0`: 4 GB RAM, 2 burstable vCPUs, 80 GB disk, dual-stack, static IP), us-east-1. Built from CloudFormation in `infra/`.
- **Hosting choice:** one always-on Lightsail server, not Vercel Functions or a Lightsail container service: no cold starts, no time limit on a request or job, and one process for in-memory state. The app runs as a Docker container on it.
- **Access:** AWS Systems Manager, not SSH. The server is a hybrid managed node (SSM Agent, registered with a hybrid activation). The Author connects with Session Manager (about $0.05 a session); deploys use Run Command (about $0.002 each). Once the agent is registered and working, port 22 is closed in the Lightsail firewall, leaving 80 and 443.
- **Domain:** `www` gets A and AAAA records pointing at the static IP. The bare domain keeps Squarespace's 301 to `www`. Vercel hosts nothing: the `baking-streak` project is retired after the cut-over (§14).
- **HTTPS without a web server:**
  - The app container runs FastAPI as a non-root user (uid 10001, all capabilities dropped, read-only filesystem). Uvicorn listens on 8443 with the Let's Encrypt certificate and on 8080 only to redirect to HTTPS and serve the ACME challenge; Docker publishes host 443 and 80 to them, over IPv4 and IPv6. Docker's `unless-stopped` restart policy starts it at boot and after a crash. Setup lives in `ops/`.
  - Certbot (Let's Encrypt) runs in webroot mode, with FastAPI serving `/.well-known/acme-challenge/`. Its timer renews automatically at 30 days left, and a deploy hook restarts FastAPI after renewal, following the restart rule in §7. No AWS Certificate Manager: it can't install a renewed certificate on the server by itself.
  - Accepted: any restart briefly takes down both sites, and static files share FastAPI's workers.
- **Database:**
  - Supabase's direct Postgres connection over IPv6, which the free plan allows. Fallback: the Supavisor session pooler over IPv4.
  - Supabase's public data API is **off**. Every read and write goes through FastAPI. Row-level security stays on as a backstop.
- **AI:** OpenRouter only (decided 2026-12-07, #74). Haiku (`anthropic/claude-haiku-5.5`) for Processing and weight lookups; Sonnet (`anthropic/claude-sonnet-5.5`) for Expert; Opus (`anthropic/claude-opus-5.5`) for Beginner, including its research. Every call, the web searches included, uses OpenRouter's Anthropic-compatible Messages API (`https://openrouter.ai/api/v1/messages`) through the `anthropic` SDK with `base_url` `https://openrouter.ai/api` and the key as a bearer token: OpenRouter's own Python SDK has no Messages resource, and the app needs Messages' adaptive thinking summaries and `output_config`. Every call is pinned to Anthropic (`provider: {order: ["anthropic"], allow_fallbacks: false}`), so prompt caching works: every call sends its system prompt as one block ending in a `cache_control: {type: "ephemeral"}` breakpoint (#77), so the stable prefix (system prompt, schema, tools) is cached for 5 minutes and repeat calls read it (§15). What each call cost is OpenRouter's `usage.cost` (on a stream, in the `message_delta`), which the logs record, and with each call's tokens and `stop_reason` the `ai_calls` table (§4, What AI calls use).
- **Secrets:** `.env` on the server, readable only by the app's user: the Supabase keys, `OPENROUTER_KEY` and `AUTHOR_USER_ID`. No SSH: the server is reached only through AWS Systems Manager (below).

## 3. Data model

Normalized Postgres tables. Every number a Reader sees is stored, never computed in the browser. The one exception is °C, which is never stored: FastAPI computes it from the stored °F when it renders a page.

- **Recipe:**
  - `title` (required)
  - `slug`: permanent, set at first publish and editable only before it; unique across every Recipe in every state (a clash suggests `brownies-2`)
  - `headnote` (optional free text, hidden at Expert; stored exactly as the Author wrote it, never touched by AI)
  - `yield` (required): quantity + unit word with plural; the unit is pieces, servings, an amount or whole items
  - `active_minutes` and `total_minutes`: the Recipe's active and Total time, entered by the Author (Processing leaves them empty; each is a Must fix until filled in, and active is at most total). Bake and cook times and oven temperatures are not Recipe-level fields: they live only in the Steps, as duration and temperature References.
  - `category` (one, from the Author's list)
  - `photo`: two file names
  - `state`: `draft | published | unpublished | archived`; Readers see only `published`
  - `first_published_at`: set once, at the first Publish; sorts "newest first" and survives unpublishing, archiving and unarchiving
- **Category:** a list the Author grows and can rename; no deletes. A new Category is saved only when the Recipe that proposed it is published. A migration seeds the starting list for a site with many Indian recipes: Cookies, Cakes, Breads, Pies and pastries, Bars and brownies, Desserts, Candy, Indian sweets, Savory snacks, Frostings and fillings. Processing's prompt says what each holds; an Indian sweet (barfi, halwa, ladoo) is Indian sweets even when it is also a fudge or a pudding, and nankhatai stays a cookie.
- **Equipment:**
  - The predefined list: the Standard pans, plus muffin tin, cookie sheet, bundt, tube, springform, food scale, stand mixer, hand mixer, food processor (covers a spice grinder), food thermometer, sieve, cooling rack, parchment paper, rolling pin and pastry brush. A dough hook (part of the stand mixer) and knives stay plain words. The Author can add new items to the list.
  - A pan is matched by its shape and size, never its material or the word for it: "9 by 7 glass pan", "9x7 glass baking dish" and "9 x 7 inch pan" are all the rectangular pan, size 9x7. The prompt says so, and code applies it to Processing's answer before the checks (`parse_cleanup.py`), writing sizes like the Standard sizes ("9x7", "9 inch").
  - Each item has a type: shaped pan, count-based or other.
  - A Recipe's items carry an optional size. A Recipe names one **Base pan** (a shaped pan, or a counted pan like a muffin tin, sized in cups) with a size; or, for a Recipe cooked on the stove (a halwa, a curd, a caramel), the **saucepan** or **pot** it cooks in, which needs no size; or is marked **No pan** (frosting, a no-bake mix).
  - A shaped pan the Author adds is its own one-size family for Scaling (§5).
  - Bowls, pots and whisks are plain words in steps, never references.
- **Ingredient groups:** ordered. A simple Recipe has one unnamed group. Groups have no steps of their own.
- **Ingredient lines:**
  - item (with plural), optional brand, prep note, Substitution note, optional flag. Notes use `{rN}` placeholders like Steps, so their amounts scale.
  - A line may have no measure, with a short phrase instead ("to taste", "for dusting"); it never scales and gets no weight lookup.
  - Measures: at most one each of weight (g), volume (tsp/tbsp/cup, never ml) and count (with plural unit). Stored as decimals, one marked primary.
  - Ranges: a min with an optional max.
  - Named small amounts are stored numerically ("pinch" = 0.125 tsp).
  - Each looked-up weight or volume stores its source.
- **Method:** Steps, each with at most one level of Sub-steps.
  - Stored **per Expertise Level**: Hobbyist, Beginner and Expert in one steps table with a level column.
  - Step text holds `{rN}` placeholders.
- **References:** a flat table: `id, kind, target, fraction, min, max, unit, convection`.
  - Kinds: ingredient (whole line, or a fraction of it), group, equipment, temperature (°F, optional max and convection), duration, scaled amount (scales by the factor; counts round to whole numbers, a half shown as a range such as "4–5 buns"), fixed amount (never scales; it holds the words after its number that say what it measures, shown as written, so "1–2 cups of water" is one Reference), and size (inches, never scales).
- **Scales:**
  - Scaled amounts are stored per scale (½×, 1×, 2×) on each measure.
  - A per-scale table holds the pan, yield, availability, its reason, and the Author's overrides (pan, bake time, oven temperature).
- **Recipe state:** draft → published ⇄ unpublished → archived, and draft ⇄ archived. Unarchive always goes to draft. Only a Publish (from draft) or a republish (from unpublished) reaches published.
- **Working copy:** one per Recipe that holds what isn't live: the whole content of a draft Recipe, or the pending changes of a published or unpublished one. Each Publishing stage has a state row:
  - `waiting | running | done | failed`
  - started and last-progress times
  - the latest progress text
- **Versions:** `recipe_versions` saves a full copy of the Recipe at each Publish that changed it (unpublishing and republishing alone saves none), with a number and date. That covers all levels, scales, overrides, Equipment, the photo reference and the Category, stored by id, so a renamed Category shows its new name and a restore never undoes a rename.
- **Authors** (§17): each Recipe has an Author; see §17 for the tables Several Authors add.
- **No deletes.** Recipes are only unpublished or archived. Removal, if ever needed, is a manual database job.

## 4. AI calls

All calls use low effort with adaptive thinking, generous `max_tokens` (≥ 32k), and a check of `stop_reason`. Never send `temperature`. The one exception is Recipe chat: its calls use `max_tokens` 8,000, the only per-call bound with no spend cap (the largest Sonnet output measured in its prototype was 2,325 tokens), and a `max_tokens` stop is an uncounted error ([spec-reader-chat.md](spec-reader-chat.md) §6.1).

1. **Processing** (free text → Recipe; called the parse in code):
   - One streamed Messages call with a strict `output_config.format` JSON schema. The schema has no nullable or union fields (sentinels instead) and sets `additionalProperties: false` everywhere.
   - `thinking: {type: "adaptive", display: "summarized"}`, so progress lines stream (§6).
   - Prompt rules:
     - Keep the Author's wording and every author note.
     - Fix basic grammar without changing intent, except in the Headnote, which is copied exactly.
     - Every number and ingredient, group or Equipment mention in Steps and notes becomes a placeholder; no digits outside placeholders. Sizes become size placeholders. The Headnote keeps its digits.
     - Prefer cups over ml.
     - One °F temperature reference.
     - A cookie or baking sheet maps to the 13×18 half sheet.
     - Item names carry no state words ("hot water" → Water, prep "hot").
     - Item names are English only: translations in brackets are dropped ("Pure Ghee (शुद्ध घी)" → Ghee). A foreign term stays when it is the established baking name (ganache, tangzhong).
     - An action written in the ingredient list with its own time, temperature or Equipment ("toast the pecans for 10 minutes") becomes a Step at the start of the Method, in the order needed, and is flagged for Review. State words ("toasted, crushed", "melted") stay prep notes. A prep word for an action a Step performs is dropped, so the line shows just the ingredient ("Parmesan cheese, grated" with a Step that grates the cheeses → "Parmesan cheese"); it stays when no Step does it, or when the Step does it only sometimes ("If using fresh cheeses, grate the cheeses… Else skip" keeps "grated").
     - Times: fill prep, bake, rest, proof and chill from the Steps' durations.
     - A bake with no pan named gets a proposed Base pan (cookies and other shaped pieces: the 13×18 half sheet), and Processing adds a Reference to it in the first oven Step ("Bake on the half sheet…"). The added words are listed as a Check item.
     - No bold or italic.
     - A duration placeholder replaces its whole phrase, article included.
     - Return plurals.
     - Notes and tips at the end of the pasted text (storage, variations) become a final Step, so Revisions reword them like any Step.
     - Pick a Category from the supplied existing list, and propose a new one only when none fits. A proposed Category is kept on the working copy and joins the list at Publish.
   - Takes about 40–80 s.
2. **Weight lookups**, one call per ingredient that needs one, run after the parse:
   - Which ingredients:
     - Liquids with a volume and no weight, from 1 tbsp up (smaller amounts never show grams). Water is arithmetic.
     - In reverse, weighed ingredients with no volume.
   - Never replaces a value the Author wrote.
   - Step 1, the bundled tables: King Arthur's weight chart and USDA FoodData Central's household measures (SR Legacy, public domain), both in the app. Haiku picks, by strict JSON, one row from the King Arthur chart and the USDA rows that share a word with the ingredient, or none. It prefers King Arthur, and takes USDA only when USDA's row is more specific for the same ingredient ("Milk, whole, 3.25% milkfat" for whole milk, where the chart has just "Milk"). It answers none when neither table lists the same ingredient. The source note names the table and the row, and a USDA row links its fdc.nal.usda.gov page.
   - Step 2, only when neither table has it: OpenRouter's `openrouter:web_search` server tool (`engine: "parallel"`, `mode: "fast"`) with `tool_choice: {type: "any"}`, so Haiku must search, and strict JSON `{grams_per_cup, usda_entry, source_url, basis}`. An answer with no search results fails the search. The search prefers USDA FoodData Central's entry for the exact ingredient, and uses another source only when USDA has none (`usda_entry` empty). A USDA answer must link that entry's own fdc.nal.usda.gov page. Parallel's fast mode costs $0.001 per search; with the model reading the results, one lookup cost about $0.005 (gochujang, 2026-12-07), so a lookup that reaches the search is still the expensive case.
   - Step 3, if search fails: the most similar King Arthur chart row (enum of row names). This never blocks publishing.
3. **Revisions:**
   - Beginner and Expert are two independent calls, **in parallel**.
   - Input: the Hobbyist method with placeholders, plus what each placeholder renders as. Output: `method: [{text, substeps[]}]`.
   - Rules: keep every placeholder, no digits, no new ingredients, Equipment or amounts (explain, clarify, split, merge or cut only).
   - **Beginner** writes for someone who bakes about once a year and has never made this item. It explains techniques and why, adds doneness cues where Hobbyist's are missing or vague (things to see, feel or time: it assumes no food thermometer), and warns about common beginner mistakes (overmixing, frosting before cooling, overwhipping, softening butter, a splitting ganache). It may add new duration and size References, never ingredient, amount, Equipment or temperature ones; the check allows those two kinds at Beginner only, and Compare Levels highlights each new one for the Author. It is given research on common mistakes for the item, and cites the pages it used. The research call uses OpenRouter's `openrouter:web_search` server tool (`engine: "parallel"`, its default mode), which replaced the deprecated web plugin (`plugins: [{id: "web"}]`, #78). Opus rejects a forced `tool_choice`, so the tool is offered with `tool_choice` auto, and the research prompt tells Opus to search before it answers and to take every point from the results: without that line Opus answered from memory with invented URLs (#73), with it it searched once in each of three real runs (brownie twice, nankhatai; 10–11 notes, every URL among the results, $0.086–0.100 each, 2026-12-07). A research answer with no search results, or one whose turn didn't end (`stop_reason` other than `end_turn`), is not used (Beginner is written without notes), and a note whose page isn't among the search results is dropped. Its prompt (v2, tuned from the Author's review) also:
     - keeps every instruction, warning and target the Author wrote, unchanged ("cool to room temperature or lukewarm" never becomes "cool completely");
     - names and explains every technique the first time it appears (double boiler, blooming, folding…), in everyday words rather than baking science ("overmixing makes it tough", not "gluten"), and never defines the obvious;
     - keeps simple steps on one line, using substeps only for several actions or a cue;
     - carries a standing list of beginner mistakes: scooping flour, overmixing, over-beating eggs, eggs into a hot mixture, water in melting chocolate, glass holding heat, frosting too early, overwhipping cream, softening butter, a splitting ganache, the oven door and overbaking;
     - never asks the Reader to touch food to their skin or taste it to judge temperature;
     - adds no steps (no chilling, freezing, resting or waiting the original lacks), ingredients, amounts, tools or fixes ("add more flour");
     - always adds a microwave "Tip:" where the recipe melts chocolate or butter;
     - says how to manage without small tools a beginner may lack (parchment: grease the pan; sieve: whisk; cooling rack: a heat-safe surface), never for appliances;
     - makes no claims about how the item behaves (spreads, rises, cracks) unless the Author's text says so, since web research describes other people's versions;
     - never changes what a step does or what an ingredient is for;
     - keeps sentences short (about 15 words, never over 25).
   - **Model: Opus 5.5.** In the Author's blind review of the v2 prompt it averaged 4.0 against Haiku's 2.0 (Haiku misread a Nankhatai step and missed the microwave tip). The prompt is now v4: the final v3 (`v3-36af42`, its eval runs in the prototypes branch) plus the Author's changes of 2026-12-07: measuring tips and ways to manage without a small tool are welcome, and a rise the Author gives as an amount ("doubled") may get a cue in visible height.
   - **Expert** is terse: each technique becomes one step of two or three short sentences, with no substeps. It drops the Author's reasons, the visual cues an experienced baker doesn't need, and the warnings against everyday mistakes (overmixing, overheating, lumps), but keeps every temperature, time and amount, the Author's doneness test and targets, and every real safety warning, and adds nothing. **Model: Sonnet 5.5**, to be confirmed by its own small eval (§16).
   - Each level's saved **Revision notes** are sent with every rewrite of that level.
4. **Checks** (code, not AI):
   - Parse: placeholders all defined and all used, targets valid, no stray digits (the Headnote excepted), the Headnote identical to the Author's text, at most one volume measure, and no ingredient named in a step without a reference.
   - Revisions: exactly the same placeholder set as Hobbyist (Beginner may add duration and size ones), no stray digits, no numbers written as words next to a unit ("two minutes", "half an hour"), no banned words (fridge, chill, freeze, wrist, lip, taste it), a microwave mention only inside a "Tip:", and sentences no longer than 25 words.

### What AI calls use (`ai_calls`, decided 2026-12-13)

Every OpenRouter call that gets an answer is one `ai_calls` row, so the `max_tokens` limits (Processing's 48,000, Beginner's research 16,000, the weight search 32,000, Recipe chat's 8,000, the technique pass's and the chat number review's own) can be sized from real output counts rather than guesses. It is recorded where every call ends (`ai.OpenRouterClient`'s stream, `ai.create_json`, and Recipe chat's stream), not by each caller (`api/src/recipes_api/ai_usage.py`).

- **A row:** when the answer ended (`at`), which call (`kind`), the model, its effort and `max_tokens`, the tokens OpenRouter reported (`output_tokens` includes thinking; `input_tokens` excludes the cached prefix, which is `cache_read_tokens` / `cache_write_tokens`), `stop_reason` ("max_tokens" for an answer cut off at the limit), OpenRouter's `usage.cost` (USD) when it sent one, and the Recipe (`recipe_id`) or `demo`. `version_id` is the published Version a technique pass or a Recipe chat call was made on. Never the prompt, the answer or who asked. An attempt refused before it started (a 429, a connect timeout) has no usage and no row; its retry that answers does. A stream that fails after it started (a dropped connection, a Reader who leaves mid-answer) is a row with `stop_reason` "error" and the usage OpenRouter had reported by then (its last `message_start` or `message_delta`).
- **Kinds:** `processing.parse` (one-call Processing), `processing.basics` / `.ingredients` / `.method` / `.review` (split Processing), `processing.estimates`, `weights.chart`, `weights.table`, `weights.search`, `revision.beginner`, `revision.expert`, `revision.research`, `techniques` (the technique pass, after a Publish, for a chat, or by the backfill command), `chat` (a message's or tap's answer), `chat.retry` (its edits retry), `chat.numbers` (the number review), `chat.rewrite` (a Level rewrite and its retry). Recipe chat's `chat_calls` (spec-reader-chat §4) keeps its own `output_tokens` and cost, its limits counter; its `ai_calls` rows add `stop_reason` and the input and cache counts.
- **Best effort:** the row is queued and a background thread inserts it; a full queue or a failed insert is logged and dropped, never raised, so recording can't fail or slow a call.
- **Storage and retention:** row-level security on, nothing granted to `anon` or `authenticated` (as `chat_calls`). Rows older than 180 days are deleted when the API starts, and only then: a server that runs for weeks keeps older rows until its next restart. No Admin page yet: read it in Supabase's SQL editor. The largest output per kind, and how many calls were cut off:

```sql
select kind, model, max_tokens,
       count(*) as calls,
       max(output_tokens) as max_output,
       percentile_disc(0.99) within group (order by output_tokens) as p99_output,
       count(*) filter (where stop_reason = 'max_tokens') as cut_off,
       round(sum(cost), 4) as cost_usd
from ai_calls
where at > now() - interval '30 days'
  and stop_reason is distinct from 'error'  -- a failed stream's output count is partial
group by kind, model, max_tokens
order by kind, model;
```

## 5. Scaling

Scaling is arithmetic at publish, never AI. Revisions use references, so all three levels show scaled numbers from the same stored scale.

- **Factors:** ½× and 2×, plus 1×. Every amount, fraction and scaled-amount reference scales evenly. Yield scales by the same factor, except a whole-item Yield ("1 loaf"), which stays 1 when the pan changes and becomes 2 with two pans. Fixed amounts, sizes, temperatures and durations don't scale unless the Author overrides them.
- **Rounding:**
  - Grams to whole grams, or one decimal under 10 g.
  - tsp/tbsp to the nearest ⅛ tsp, switching units when cleaner.
  - Cups to the nearest ¼ or ⅓, whichever is closer. Any volume of at least ¼ cup is shown in cups, whatever unit the Author wrote (7¼ tbsp → ½ cup), and so with grams when "Show grams" is on (decided 2026-12-09).
  - Under ¼ cup, spoons only, rounded to the nearest ¼ tbsp, with no grams.
  - Always fractions, never decimals.
- **Eggs:** a fractional count gets a hint ("1½ large eggs: whisk 2, use 75 g", about 50 g per egg). The hint is dropped when the Author's line already says what the rest is for.
- **Pans:**
  - Families never cross:
    - Rectangular: 9×7, 8×8, 9×9, 9×13, 13×18 half sheet. A 9×7 Base pan scales from its area like the others, but Scaling never picks a 9×7 for another pan (half a 9×13 takes the 8×8, the commoner pan).
    - Round: 8", 9".
    - Loaf: 9×5.
  - A pan the Author added to the Equipment list is its own family of one size: 2× uses two of it with no warning, and ½× is unavailable ("No smaller pan of this kind") unless the Author overrides it.
  - **Counted Base pan** (muffin tin): 2× uses two tins; ½× uses half the cups ("6 cups of a 12-cup tin"). No untested-scale warning.
  - **Saucepan or pot Base pan:** the same one at every scale, with no size needed and no untested-scale warning.
  - **No pan:** the pan part of Scaling is skipped; amounts and yield still scale, and there's no untested-scale warning.
  - Pick the same-family pan within ±10% of factor × base area.
  - At 2× with no single-pan match: two of the original pan, with no warning. Equipment References then read in the plural ("the two 9×13 pans"), and the Method opens with a note generated from the scale, not by AI: "Divide the batter evenly between the two pans." The same applies to two half sheets or two muffin tins.
  - At ½× with no match: that scale is unavailable, with a reason.
  - A half sheet keeps the same sheet at ½× with no warning; 2× uses two sheets.
  - Count-based items multiply; "other" items stay the same.
- **Untested-scale warning:** shown when a scale's pan changed. An Author override for that scale removes the warning, and an override can make an unavailable scale available.

## 6. Publishing (Author)

**Route:** `/recipes/admin/new` (`/recipes/kitchen/new`, §17), titled "Add a Recipe". The Edit button on a recipe page opens the same wizard for that Recipe.

**Wizard steps (the Publishing flow):** Paste → Review → Compare Levels → Scales → Photo & publish (prototype variant C). The AI *processes*; the Author *reviews*. Screen text follows that: the button is "Process my recipe", never "read" or "review" for the AI.

- **Phase 1** ("Process my recipe"): Processing, then the weight lookups. The Author then reviews the result.
- **Phase 2** (from "Review"):
  - Beginner and Expert are written in parallel, with checks. A failing check is retried once with its errors fed back, then shown to the Author.
  - ½× and 2× are computed.
  - The Author compares the Revisions, sets the scales, adds the photo and publishes.

**Running and progress:**
- A publish runs as **one background task in FastAPI**, so it keeps going when the tab closes.
- FastAPI streams the parse and, **every 5 s**, saves all of the summarized thinking that finished in that 5 s window (whole sentences, never cut short; it replaces the last window's) to the Publishing stage row.
- Once the JSON starts arriving, the progress shows counts in schema order: ingredients, links, steps.
- The browser checks the working copy **every 5 s** and shows each stage's state: waiting, running with an estimate, done, or needs attention. While a stage waits or runs it shows a spinner (not animated under reduced motion), and its seconds clock ticks every second on the client from the stage's start time.
- **One working copy, many devices:** the last save wins. If the 5 s check sees it was changed on another device, it shows "Changed on another device — reload". No merging.

**Review: what the Author can edit:**
- **Basics:** title, yield, headnote, Category (select, plus "New category…"), and the slug before first publish.
- **New equipment:** "New item for the list…" asks the item's type: pan (with size), counted item or other tool.
- **Equipment:**
  - Chips; pans have a size select.
  - "Add equipment…" offers the rest of the list, plus "New item for the list…".
  - × is disabled while any step at any level links to the item, and its tooltip names those steps.
  - The Base pan can be resized or switched to "No pan", but not removed otherwise.
- **Ingredients:** amount, item and notes. Looked-up values show their source and can be changed. Notes are edited like steps, with chips.
- **Hobbyist steps:**
  - Editable text, with references shown as coloured chips, also while typing: the Author never sees `{rN}`.
  - "@" or "/" (or "Add a link", for a phone) lists the Recipe's references by kind, in plain words ("260 g Tapioca flour", "9x13 pan", "350°F"); typing filters it, and Enter or a tap adds a chip. A chip is deleted whole, and clicking it says what it links to. Pasted text comes in plain. New references aren't made here.
  - A chip's target and fraction can be changed.
- **Every edit is checked on the server,** in plain Python on the recipe as read (`edits.py`), with a message saying what to fix: the target belongs to this Recipe, one Base pan, at most one weight, volume and count per line, ranges that go up, known units and kinds, no blank text, an active time no longer than the total, a yield filled in whole or not at all, an item from the list or proposed but not both. Only what changed is then written, so ids, References and a weight lookup still running survive the edit. The database's own constraints stay as a backstop: one firing means a rule is missing from `edits.py`, and is logged as an error (ADR 0001).
- **Beginner and Expert:** never typed by the Author. "Rewrite" asks that level's model again (Opus for Beginner, Sonnet for Expert), with an optional instruction, and reruns the checks. The instruction is saved as a **Revision note** for that level and shown as a list the Author can edit or remove; every later rewrite of that level includes them. Like writing both, a Rewrite is refused on the server while a Must fix remains.

**Issues panel:**
- **Must fix**, which blocks Publish:
  - missing yield;
  - a missing total time or active time;
  - (each of these three, and the Base pan's size, only when Processing's estimate couldn't fill it in: see Check)
  - a Base pan without a size (unless it is a saucepan or pot, or the Recipe is marked No pan);
  - a step that puts anything in the oven while no Base pan is named;
  - an ingredient listed but never used in a step: "Peaches are listed but no step uses them", with "Remove from list" and "Edit steps". A line only partly used (leftover butter) is fine and not flagged. The check is deterministic; Processing suggests which step should use it, with that step's text rewritten to include it, and the item shows that text ("Suggestion for step 5.1: In a small pot, combine butter, sugar, honey and peaches."). (A separate one-line "how" was dropped on 2026-12-08: a fourth field in Processing's schema made OpenRouter refuse it as too large a grammar.) "Accept" applies that text, linking the whole line; the suggestion is offered only while that step is as it was, and only if it keeps every other link and adds no digits.
  - a parse check that would put a Recipe live that can't be rendered or scaled: bad ids, blank text, undefined placeholders, bad reference targets or values, repeated or bad measures, and a bad Base pan (one that isn't a pan, or isn't in the Recipe's Equipment).
- No check is hidden: every failing parse check (§4.4) is in one of the three tiers.
- **Check:**
  - equipment not on the list (with "Add to list")
  - an action moved from the ingredient list into the steps
  - words Processing added to a Step for a proposed Base pan
  - an estimated value (decided 2026-12-09): after Processing, one Haiku call (`estimates.py`) estimates whatever the recipe leaves blank of the yield, the total time, the active time and the Base pan's size, from the pasted text, each with a few words of basis. Each estimate fills its field and is a Check item ("Estimated total time: 1 hr (prep 30 min + bake 30 min). Check it, or change it."; the total time never counts the final cooling) whose link goes to the field. "Accept" keeps it; changing the value makes it the Author's, and the item goes either way. A new paste never replaces times the Author already has. A failed or unusable estimate leaves the field blank, a Must fix as before. Estimates still unchecked are not part of a Version. Check items never block Publish, but while any is open the Publish button first warns, listing them, with "Review them" (to the Issues panel) and "Publish anyway" (decided 2026-12-09).
  - looked-up weights and volumes, as one item: "Review all ingredient conversions", which goes to the ingredients, where each looked-up value is marked. "Accept" confirms them all; "Edit" goes to the ingredients. A new looked-up value, or a new Processing result, asks again.
  - an ingredient named without a reference: in the editor, plain words matching an ingredient's name are underlined with a one-click "Link". Never a Must fix, and never a reason to retry Processing.
  - a new item for the Equipment list proposed in Review (it joins the list at Publish)
  - words Processing added for a proposed Base pan that are no longer in any Step
  - every other parse check still failing (unused references, an article before a duration, stray digits, a non-standard pan size, a moved action's bad step, item names not clean, Markdown emphasis), and a Revision check still failing after the retry
- **FYI:**
  - a Revision made stale by Hobbyist edits
  - a headnote that isn't word for word from the pasted recipe (the Author may write their own).

**Scales step:** the computed ½× and 2× with per-scale overrides for pan, bake time and oven temperature.

**Failures:**
- **Retries:**
  - Timeouts, 429 and 5xx: retried twice (about 2 s, then 8 s, or `retry-after`).
  - Schema-invalid output: retried once.
- **AI service outage:** calls are pinned to Anthropic with no fallback provider. If every attempt fails, the stage shows "Couldn't reach the AI service" with Retry, and the working copy keeps finished work. Errors after a stream starts arrive as an SSE `error` event and are retried the same way.
- **Credits used up:** a 402 from OpenRouter (or a `billing_error` mid-stream) is never retried; it shows "Out of AI credits: add credits on OpenRouter.", with a link to OpenRouter's credits page (`https://openrouter.ai/credits`).
- **OpenRouter's in-flight hold:** OpenRouter holds each running call's estimated cost (input plus up to `max_tokens`) against the balance, so a call that doesn't fit beside the running ones gets a 402 with credits left. When its `error.metadata.limit_source` is "openrouter_in_flight_budget" it is retried like a 429 (after its `retry-after`), and if it persists the stage shows "Couldn't reach the AI service" with Retry, never the credits message, and no Admin email. Every other 402 (`limit_source` "openrouter_credits" or "openrouter_key_limit", or no metadata) is credits used up.
- **One Revision fails:** the other is kept, and only the failed one gets "Retry Beginner" or "Retry Expert". Like a Rewrite, a Retry is refused on the server while a Must fix remains, and its button is disabled with the same hint (#80).
- **Stuck stage:** a `running` stage with no update for 60 s is marked failed and offers Retry.
- **On startup:** FastAPI marks every `running` stage interrupted (and every `waiting` one, whose queued task was lost), offering Retry.
- **Restarts wait:** deploys and certificate-renewal restarts wait up to about 3 min for running stages, with one shared check (`ops/restart.sh`, `python -m recipes_api.stage_check`).
- **Admin recipe list:** shows each Recipe's state (draft, published, unpublished; archived behind a filter), a "Pending changes" mark, and the Publishing flow's progress: "Processing…", "Ready to review", "Ready to publish" or "Needs attention". No emails.

**Expected cost and time:** about $0.15–0.25 per publish (Opus writing Beginner, with its search, is most of it; Expert on Sonnet adds about $0.03, and everything on Haiku about $0.01), and about 1.5–2 min. A rewrite of Beginner alone costs the same as its share.

### Demo mode (decided 2026-12-08)

`/recipes/demo` lets anyone, without signing in, paste a recipe, watch Processing and the two difficulty levels (Beginner and Expert) run on it, and try the Author's Review editor on the result. It is a look at the Publishing flow, not a way to add a Recipe:
- **It says it is a demo.** The page is titled "Demo: try the recipe editor", and a box at the top says "This is a demo. Nothing you paste or change is saved; it's gone when you leave or after 30 minutes." Under the results: "Publishing your own Recipes needs an account. Sign-up is coming." (no link until sign-up exists, v2).
- **Nothing persists.** A demo run lives only in the server's memory, keyed by a random id. It is kept for 30 minutes after the visitor last started, edited or rewrote it (reading it doesn't count), and never more than 2 hours in all, or until a restart. There is no timer: an expired run can't be opened from the moment its time is up, and its data leaves memory the next time the demo's run cache is touched. A run never writes to the database (it only reads the Category and Equipment lists, kept for 10 minutes), takes no photo, and has no weight lookups, Scales, Revision notes, slug or Publish.
- **What runs:** Processing (`parse_recipe`), then Beginner (with its research) and Expert (`write_revision`) in parallel, on the processed Method, whatever Must fix items remain. The page shows each stage's progress as the Author's page does (5 s windows), then the processed recipe in the Author's own Review editor (the same Issues panel, basics, equipment, ingredients and Hobbyist steps with chips and the "@" picker), and the levels' Steps, with References as words and Beginner's new ones marked.
- **Edits** are made by the same code and rules as the Author's (§6 Review), on the run in memory, and a refused edit gets the Author's message word for word. A demo recipe has no slug, so a slug edit is refused. Limits: 120 edits a minute per address, 20,000 characters per edit, and 200,000 for the recipe.
- **"Rewrite with my edits"** writes Beginner and Expert again from the edited recipe. Like the Author's, it is refused while a Must fix remains; it needs its own Turnstile check and counts as one of the day's 5 runs.
- **Limits:** Turnstile on every run and every rewrite (the token is checked server-side with Cloudflare's siteverify and the secret key `TURNSTILE_SECRET_KEY`); **5 runs per IP a day**, rewrites included (a sliding 24 h window, per IPv4 address or IPv6 /64, in memory like §12's limits). The page shows "Demo runs used today: x of 5"; past the cap the run is refused with a plain message saying when the next one is allowed. At most 2 demo runs process at once; more wait their turn. Paste up to 50,000 characters, as for the Author.
- **Off** unless both `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY` are set (and the AI key): then the page says the demo isn't available. Locally and on `recipes-dev`, Cloudflare's always-pass test keys turn it on.
- **Cost:** a run costs about what a publish does (above), all on the shared OpenRouter key and its hard limit.

## 7. Editing, unpublishing, Versions

- **Editing:**
  - Edit opens the wizard at "Review", filled from the stored Recipe.
  - Changes become **pending changes**. Readers see the live Recipe until "Publish changes", and pending changes can be discarded.
  - "Paste" starts over from new text and runs the parse again.
- **Rewrites:**
  - Amount, pan, time and temperature edits flow through references, so they need no rewrite.
  - Ingredient and amount edits never trigger a rewrite: Revisions keep their text and show the new values through References.
  - Swapping an ingredient's item (butter → coconut oil) is also no trigger; the Author edits the Hobbyist Steps if the wording should change, which makes the Revisions stale.
  - Hobbyist Step changes make Beginner and Expert stale. "Publish changes" **rewrites stale Revisions automatically**, with checks.
  - If a rewrite still fails its checks after the retry, **nothing goes live**: the Recipe shows "Needs attention", and Readers keep the previous live Recipe until the Author rewrites again and publishes.
- **Scales:** recomputed after every edit. Overrides are kept, and flagged on the Scales step when the base value they override changed.
- **Unpublish:** sets `state` to `unpublished`. Everything is kept, and one click republishes what was last live, saving no Version; the Recipe keeps its `first_published_at` place in "newest first". If it has pending changes, Republish says "This Recipe has pending changes" and asks whether to publish them or what was last live. **No delete in the app.**
- **Archive:** from draft or unpublished (a published Recipe is unpublished first). Archived Recipes are hidden from the Admin recipe list behind an "Archived" filter, and kept whole. Nothing about an archived Recipe can be changed (the API answers 409 "This Recipe is archived. Unarchive it first.") until it is unarchived.
- **Unarchive:** always returns the Recipe to draft, keeping its slug, Versions, photos and `first_published_at`. Making it live again means Review and Publish.
- **Versions:**
  - Every Publish that changed the Recipe saves one.
  - After it is saved, Technique spans are labelled on it in the background for Recipe chat ([spec-reader-chat.md](spec-reader-chat.md) §4), kept in its own JSON. They aren't part of what was published: a Publish never waits for them or fails with them, and they never count as a change.
  - The Admin area lists a Recipe's Versions; each can be viewed and restored as pending changes. A restore never goes live by itself. If there are already pending changes, it first warns "This replaces your pending changes" and then replaces them; those changes are lost. When the Author publishes the restored changes, that Publish saves a new Version.
  - Replaced photos are kept for this.
  - Supabase has no native version history, so this is built in the app.

## 8. Reader pages

**Site header** (every Reader page; the Kitchen's too, §17):
- Signed out: All Recipes, Demo, Dark mode, Sign in.
- A signed-in Author: All Recipes, Dark mode, "Add a Recipe" (opens `/recipes/kitchen/new`) and their first name, which opens a menu: "Your Kitchen", then for the Admin "Categories" and "Authors", then "Sign out", with a footer "Signed in as <email>" (plus " · Admin" for the Admin). No Demo.
- Sign out on a Reader page stays on that page, signed out; in the Kitchen it goes to `/recipes`.

**Home page, `/recipes`** (layout A):
- A photo grid of published Recipes.
- Cards show the photo, title, yield ("Makes 30") and Total time, with active time in brackets when they differ ("About 4 hr (1 hr 15 min active)"). A card without a photo shows a coloured block with the recipe's title.
- Newest first, with an A–Z toggle.
- Category chips filter the grid. Only Categories with a published Recipe get a chip.
- No search or tags in v1.
- Responsive from 375 px to desktop, in the recipe page's style.

**Recipe page, `/recipes/<slug>`** (layout D), one column on every screen:
- Photo, title, headnote (hidden at Expert), and Makes, Time and Pan. Time is as on the cards ("About 1 hr (25 min active)"), the Author's, never scaled.
- Jump to method, Keep screen on, and Edit, shown only to the Recipe's Author and the Admin (§17). No Print button.
- Three sections, open by default:
  - **Equipment.**
  - **Ingredients:**
    - The ½×/1×/2× control. An unavailable scale is disabled, with its reason on hover or tap.
    - "Show grams", on by default. Off hides grams everywhere on the page.
    - The untested-scale warning above the list.
    - **Sources** under the list: each looked-up gram value has a small marker, and the line names and links each source ("Weights for whole milk: USDA FoodData Central"). Values the Author wrote get none.
  - **Method:**
    - At Beginner, no thermometer notice (dropped 2026-12-09: its steps already give cues to see, feel or time in place of a temperature), and a **Sources** line under the Method listing the pages Beginner's tips drew on.
    - The Expertise Level control, with an "AI" badge on the Beginner and Expert buttons and, at those levels, a tinted callout: "AI-written. Rewritten from the Hobbyist Method. Amounts, times and temperatures are unchanged."
    - Step cards "N of M", with sub-steps N.1 and N.2.
    - Each card has "You'll need" chips at full ingredient-list detail:
      - An ingredient appears once, on the first step that names it.
      - An ingredient never named in a step appears on the first step that names its group.
      - Group names never appear.
      - Fractional uses appear at every step with their own amount.
    - **Step timers** (decided 2026-12-11). A duration in a Step that is a wait is a button: a butter pill with a clock and the time. Tapping it starts a timer for that Step and doesn't cross the Step off (tapping elsewhere on the Step still does). Plain bold text, no timer: offsets (followed by "earlier", "early", "sooner", "less", "fewer", "shorter", "ahead", "beforehand", "in advance" or "ago", as in "take it off the stove 1–2 minutes earlier"), storage times and repeats (after "keeps (for, up to)", "store (up to)", "lasts", "will last", "every" or "within"; a bare "up to", as in "simmer for up to 20 minutes", is a wait), and times over 24 hours. The API decides which durations get a timer.
      - A range counts down to its low end, then rings "Check now" and "Up to N more min", with "+N min" (runs on to the high end) and Stop. A single time rings "Time's up", with "+1 min" and Stop.
      - While a timer runs, its pill turns blueberry and counts down ("27–30 minutes · 18:42"). The same wait at another Level (same Step and length) shows that timer rather than starting a second one.
      - A bar pinned to the bottom of the window lists every running timer, this Recipe's first (another Recipe's rows name it, linked; the bar shows on Home too): "Step 4 · 27–30 minutes", time left, +1 min, Pause/Resume and Stop. Rows stack on phones; on a laptop they sit side by side, with "Screen stays on while timers run" on the left (where the browser can't keep the screen on: "Keep this page open with the screen on so timers can ring").
      - Starting a timer turns on Keep screen on. A short generated chime plays on start; at the end it repeats for up to 1 minute, until +N or Stop.
      - Timers run from their end time, are kept in this browser, survive a reload and catch up when the page comes back from the background. Sound needs a tap first: the tap that starts a timer, or after a reload any tap on the page. It lowers other audio rather than stopping it. On iPhones the sound needs the page open and the volume up, and the ring switch may silence it. A screen reader hears "Step 4 timer: time's up" when one ends.

**Display rules:**
- **Weighed solids:** grams first, volume in parentheses.
- **Liquids:** volume first, grams in parentheses.
- **tsp and tbsp:** never shown with grams (from ¼ cup up an amount is in cups, which are).
- **Under 1 tbsp** (tsp, ½ tbsp, a pinch): never has grams at all, anywhere (Reader pages and the Admin area). Processing drops grams the Author or the model gave for such an amount, and the weight lookups don't add them.
- **Countables:** shown as a count.
- **Volumes:** cups, tbsp and tsp, never ml.
- **Temperatures:** stored in °F and always shown with °C, e.g. "350°F (180°C)". °C is not stored; FastAPI computes it from °F, with oven temperatures rounded to the nearest 10. No °F/°C switch.
- **No-measure lines:** the item and its phrase ("Salt, to taste").
- **Ranges:** shown only when the max differs from the min.
- **No more than two kinds of measure** on one line.

**Reader choices** (level, scale, grams) aren't remembered. Shared links open Hobbyist at 1×.

## 9. Photos

- **Upload:** browser → FastAPI → a public Supabase Storage bucket. Only the Author uploads.
  - Accepts JPEG, PNG, WebP and HEIC, up to 20 MB. Larger uploads are rejected before the body is read.
- **Processing:** Pillow plus a HEIC plugin, run off the request loop.
  - Every photo is a square. After choosing a file, the Author drags and zooms it in a square frame that it always fills (no empty edges), and the upload sends that square as fractions of the upright photo. Without one (a browser that can't preview the file, such as HEIC in Chrome), the middle square is kept.
  - Saves two square WebP files: 1600 px for the recipe page, and 600 px for cards. A smaller square keeps its own size; nothing is enlarged.
  - No original is kept.
  - Pages show the photo as a rounded square, filled, so an older non-square photo is shown cropped to its middle.
- **Serving:** the browser loads a photo from this site, `/recipes/photos/<name>`, which FastAPI fetches from Supabase's CDN, not from Supabase's own host: the page and its photo share one connection, so there's no second connection that can stall (Safari behind iCloud Private Relay once waited 60 s for one). Only names as uploads make them are answered.
- **Names and caching:** a random file name per upload, with `Cache-Control: public, max-age=31536000, immutable`. A replaced photo always gets a new name; old files stay for Versions.
- **Storage limit:** the Admin area shows Storage used and warns at 80% of 1 GB, about 2,800 photos at an estimated 360 KB each.

## 10. Author sign-in and Admin

_Several Authors (§17) replace the single-Author check below and rename the Admin area to the Kitchen._

- **Sign-in:** Supabase Auth, email and password, **plus TOTP**.
  - Sign-ups are off; the Author's user is created by hand.
  - The session lasts until sign-out, and MFA is required on each new sign-in.
- **Admin area:** `/recipes/admin`, with sign-in at `/recipes/admin/login`. It holds the recipe list, the Publishing flow, Versions, and a Categories list where the Author renames Categories. It's `noindex`; Reader pages link it only for a signed-in Author (§8 header).
- **FastAPI token check:**
  - The Bearer token is verified locally against the project JWKS: ES256, `iss`, `aud = authenticated`, `exp`.
  - It requires `aal2` and `sub == AUTHOR_USER_ID`.
  - No token or an invalid one gets 401; a valid `aal1` token or another user's gets 403.
- **Web app:** supabase-js, loaded only by Admin pages. It gets the project URL and publishable key from `/recipes/api/auth-config` at run time, so one build serves `recipes-dev` and production.
- **Supabase settings:** the Site URL is `https://www.sinhanishant.com/recipes`. Password reset uses Supabase's built-in email.
- **CAPTCHA:** Supabase Auth's built-in CAPTCHA with Cloudflare Turnstile (managed mode) on the sign-in and forgot-password forms. The public site key comes from `/recipes/api/auth-config` (`turnstileSiteKey`, from the optional `TURNSTILE_SITE_KEY`); without one, as on `recipes-dev`, the forms show no widget and send no token. Cloudflare's script loads only on the sign-in page. Setup order: `ops/README.md`.

## 11. Sharing and search

FastAPI serves `index.html` for recipe paths with these filled in:
- **Title:** for example "Pão de Queijo · Sift & Serve · Nishant Sinha".
- **Description:** the headnote, or the first line when there's no headnote.
- **Open Graph and Twitter tags:** the 1600 px photo when the Recipe has one; otherwise no image tag (no fixed site image for now, deferred).
- **schema.org `Recipe` JSON-LD**, from the Hobbyist Method.
- **Canonical URL:** `https://www.sinhanishant.com/recipes/<slug>`.

**Server rendering** (decided 2026-12-07, #82): a published Recipe's page arrives with the recipe itself in it, rendered from the same React components the browser runs, not an empty shell. Chosen over a Python template or HTML saved at Publish: one layout, the standard pattern.
- **Renderer:** a small Node process (`web/src/server`, a Vite SSR build of `web/`: `renderToString` with `StaticRouter`) that turns a Reader page into HTML. It listens on a Unix socket in the app's container (§14) and holds no state.
- **FastAPI stays in front:** TLS, routing, the database read, the tags above and the status codes (404, 503) are unchanged. For a published Recipe it posts the Reader page (the same JSON as `GET /recipes/api/recipes/<slug>` at Hobbyist 1× with grams) to the renderer, puts the HTML into `#root`, and adds that JSON to the page in `<script id="reader-recipe" type="application/json">`, escaped so it can't close its tag. React escapes the HTML's text. A `HEAD` request isn't rendered.
- **Browser:** recipe pages are hydrated (`hydrateRoot`) from the embedded JSON, so the first view makes no API call; Level, scale and grams still use the API, and so does any later visit (the embedded JSON is for the first view only). Within a visit each page loaded is kept, so switching back to a Level, scale or grams already seen asks nothing. A later visit in the same tab shows the page it had at once and asks the API again behind it. Every other page starts with `createRoot`. Values only the browser knows (the Author's Edit link, Keep screen on) appear just after hydration.
- **Fallback:** if the renderer is down, slow (0.3 s timeout) or fails, FastAPI logs a warning and serves the page as before: the tags and the empty shell, which the web app fills in from the API. A renderer failure never answers 5xx.

FastAPI also generates `sitemap.xml` (home plus published Recipes). `robots.txt` disallows `/recipes/admin` and `/recipes/api`. Unknown or unpublished slugs get a friendly 404 with a link to `/recipes`.

## 12. Abuse protection

Everything is enforced in FastAPI:
- **Reader API:** about 60 requests a minute per IP, with 429 beyond. Static files and photos aren't counted.
- **Admin:**
  - Auth plus TOTP, with Supabase's built-in sign-in limits and CAPTCHA (Turnstile, §10).
  - Publishing capped at about 10 runs an hour per Author.
  - Uploads capped as in §9.
- **Demo mode** (§6): Turnstile on every run and rewrite, 5 runs (rewrites included) per IP a day, 2 at once, 120 edits a minute.
- **Media input:** the Recipe photo (§9) is the only file, image, audio or video input anywhere on the site; a test guards it.
- **Large floods:** an accepted v1 risk. The CPU-credit alarm (§13) flags them, and a CDN in front is the later fix.
- **For the future Reader chat** (not built in v1; designs must not prevent it; specified in [spec-reader-chat.md](spec-reader-chat.md) §10):
  - 15 messages a day per account (signed in) and per IP (anonymous), over a rolling 24 hours. Every AI call counts: a message, an Option tap, a Level rewrite.
  - 10 messages per chat.
  - No app-level daily spend cap: chat shares Processing's prepaid OpenRouter key, so the credits are the only stop.
  - A plain message when a limit is hit.
  - It will need streaming from FastAPI, which this setup allows.

## 13. Operations

- **Supabase pause:** no keep-alive job. A quiet week may pause the project, which is accepted.
- **Backups:** none in v1 (deferred). Supabase's free plan has none, so **there is no copy of the data outside Supabase.** The later options were costed: our own dumps plus Lightsail snapshots at under about $1/month, or Supabase Pro at about $25/month.
- **Updates:** `unattended-upgrades` for security patches, with no automatic reboot; the Author reboots by hand.
- **Monitoring:**
  - An AWS Route 53 HTTPS health check (about $1–2.75 a month) checks the FastAPI health endpoint from outside; a CloudWatch alarm on it emails the Author through SNS. One check covers both sites, since FastAPI serves both.
  - A daily job publishes the days left on the certificate as a custom CloudWatch metric; a CloudWatch alarm emails the Author only when 7 days or fewer remain (renewal normally happens at 30, so this means renewal has failed), or when the job has not reported for 2 days.
  - A Lightsail alarm emails the Author (through a Lightsail contact method) on low CPU burst capacity.
- **Logs:**
  - journald on the server, plus the **CloudWatch agent** reading journald and shipping the app's and the deploy scripts' entries to CloudWatch Logs (`/recipes/app`, us-east-1).
  - The agent uses the Systems Manager hybrid role's temporary credentials, which the SSM Agent refreshes; no IAM user or access key. Not Docker's `awslogs` driver, which keeps expired credentials.
  - Retention: about 30 days, set at build time.
- **AI spend:** prepaid OpenRouter credits, with the limit the Author set on OpenRouter. When they run out, calls fail with 402 (§6, Failures) until credits are added. OpenRouter's logs show each call's prompt, output and cost. The app's logs record each call's cost and, when the prompt cache was used, the tokens read from and written to it (`cache_read_input_tokens`, `cache_creation_input_tokens`). Each call's tokens, `stop_reason` and cost are also kept in the database for 180 days (`ai_calls`, §4, What AI calls use).

## 14. Repo, development, deploys

- **Repo:** **Recipes**, a private GitHub monorepo:
  - `api/`: FastAPI, which serves everything.
  - `web/`: the React + TypeScript recipes app, with Tailwind CSS, Vite `base: '/recipes/'` and router basename `/recipes`.
  - `site/`: the personal site, moved from `baking-streak`.
  - `docs/`: this spec.
  - `CONTEXT.md`: the glossary.
- **Local development:**
  - No Docker on the Mac: Docker is for production only. GitHub Actions builds and starts the image on every push, which is where Dockerfile problems show up.
  - The Vite dev server proxies `/recipes/api` to a local uvicorn.
  - A second free Supabase project, `recipes-dev`.
  - `.env` is gitignored.
  - Fix python.org Python's TLS certificates.
- **Releases:**
  - No staging. GitHub Actions deploys on every push to `main` through Systems Manager Run Command, signing in to AWS with GitHub's OIDC and a narrow IAM role (no stored AWS keys, no SSH).
  - The workflow builds one Docker image per commit on GitHub's runner: FastAPI, the built `web` and `site`, Node with the recipe page renderer (§11), and the Supabase migrations with the command that applies them.
  - The container runs two processes: `python -m recipes_api.serve` (uvicorn) starts the renderer (`node`, on a Unix socket in its `/tmp`), starts it again if it exits, and stops it on the way out. The renderer gets only the environment it needs, none of `.env`'s secrets, and a 128 MB heap cap. `/recipes/api/health` says whether it answers (`"renderer": "ok"`) without failing on it; the deploy's health check and the workflow's check from outside require it. The server never builds anything. Images go to a private Amazon ECR repository (keep the last 10); Actions pushes with its OIDC role and the server pulls with its Systems Manager role, so no registry credentials are stored anywhere.
  - On the server, outside the image: Docker, certbot (the certificate is mounted into the container read-only), `.env` (built from Parameter Store at deploy: `/recipes/prod/` since launch on 2026-12-07; `/recipes/dev/` before it, while everything was developed and tested end to end against `recipes-dev`), the SSM Agent and the daily certificate check.
  - Deploy steps on the server, run by Run Command:
    1. Pull the commit's image.
    2. Apply migrations in a one-off container from that image, tested on `recipes-dev` first.
    3. Wait up to about 3 min for running publishes.
    4. Restart the app container on the new image (it binds 80 and 443 as a non-root user).
  - Rollback means running the previous commit's image.
- **Cut-over:**
  1. The server serves both sites, tested on the temporary hostname `next.sinhanishant.com`.
  2. Done 2026-12-07, with DNS first: a Vercel project route for `www`'s `/.well-known/acme-challenge/*` never reached the November 2025 deployment, so `www`'s A/AAAA records were pointed at the static IP and certbot then added `www` to the `next` certificate (one certificate for both names), leaving a few minutes of certificate errors on `www`.
  3. Later: remove the `next` records and that name from the certificate.
  4. Retire the Vercel project `baking-streak` (the Author does this).
- **Tracker:** the planning tickets move to GitHub Issues.

## 15. Costs

| Item | Monthly |
|---|---|
| Lightsail $24 instance (static IP free while attached) | $24 |
| Amazon ECR (last 10 images, about 130 MB each) | About $0.13 |
| Systems Manager (Run Command about $0.002 per deploy, Session Manager about $0.05 per session) | Cents |
| Supabase (free plan) | $0 |
| OpenRouter: about $0.15–0.25 per publish (Beginner on Opus with its research, about $0.14 measured on 2026-12-07), plus about $0.002 per weight lookup from the tables and about $0.005 per one that needs the web search; about 40 publishes or Beginner rewrites a month fit in $10 | Prepaid credits, with the limit set on OpenRouter |
| OpenRouter prompt caching (#77): each call's system prompt, with its schema and tools, is cached for 5 minutes. The first call writes it at 1.25x the input price; a repeat within 5 minutes (the next Recipe's Processing, a Revision's retry or Rewrite, an attempt after a 429) reads it at 0.1x. Measured 2026-12-07 with a one-line request: the Processing prefix (5,468 tokens on Haiku) cost $0.00069 written and $0.00006 read; Expert's (559 tokens on Sonnet) $0.00158 and $0.00024. A table pick's schema lists that ingredient's USDA rows, so only the same ingredient again reads it (whole milk: $0.00195, then $0.00093); a new ingredient pays the write, about $0.0002 more than uncached. The weight search was already cached by OpenRouter's tool loop, so it is unchanged. A prefix under 512 tokens isn't cached | Included above |
| OpenRouter, Recipe chat ([spec-reader-chat.md](spec-reader-chat.md) §13): Sonnet 5.5 low, about $0.001–0.023 a call (a typed message $0.001–0.013, an editing tap $0.005–0.023, a Level rewrite about $0.008), a 9-call chat about $0.036, at most about $0.35 a day per account or IP. It shares the prepaid key with Processing and has no cap of its own; the out-of-credits (402) email to the Admin is the only alert | Prepaid credits, shared with Processing |
| OpenRouter, Technique spans ([spec-reader-chat.md](spec-reader-chat.md) §4): one Sonnet 5.5 call at low effort (`max_tokens` 4000) per Level whose Method changed at a Publish, run in the background after it; an unchanged Method reuses its spans for nothing. Each span lists the tools its technique relies on, each with its job there (`relies_on: [{tool, job}]`), for the chat's model only. About $0.009 a labelling, median about 3.8 s, measured over 5 recipes x 2 runs (the technique eval) | Prepaid credits, shared with Processing |
| OpenRouter web search (Parallel) | About $0.001 per search (fast mode, the weight lookups) or $0.005 (the research's search tool, default mode) |
| Route 53 HTTPS health check (uptime) | About $1–2.75 |
| CloudWatch Logs | Likely $0 (expected well under the free tier; unconfirmed) |
| CloudWatch alarms (2), custom metric (1), SNS email | $0 within the always-free tier (else about $0.50) |

An AWS Budget, `recipes-monthly` (`infra/budget.yaml`), emails the Author when the whole account's actual spend passes 80% or 100% of $40 a month, or is forecast to pass $40. AWS has no hard cap; the budget only warns.

## 16. Check first during the build

These are unconfirmed and can only be tested on the real setup:

1. FastAPI on Lightsail reaches Supabase's direct connection over IPv6. If it doesn't, use the session pooler.
2. A publish keeps running after the tab closes, and the 5 s progress batches arrive as designed.
3. Uvicorn TLS plus certbot webroot renewal, and the deploy hook restart, work together.
4. The Lightsail instance registers as a Systems Manager hybrid node, and Run Command from GitHub Actions (OIDC role) runs the deploy script.
5. Whether normal traffic is enough to stop Supabase pausing the project. Watch for its warning email.
6. The parse prompt fix for duration references (the whole phrase, article included) hasn't been re-run.
7. The Expert eval: the same blind review on the Author's recipes with a shorter checklist (keeps every warning, cue and target; adds nothing; terse; would publish), run on Sonnet 5.5. Deferred by the Author (2026-12-06): run it later, and after any Expert prompt change.
8. The Beginner eval (prototype `beginner-models/eval/` on the `prototypes` branch) has 4 of the Author's recipes and 4 of 8 v2 outputs rated. Grow it to 6–10 recipes (whipped cream, frosting, a creamed cake) and rate v3 before trusting it fully. Its parts: automatic rule checks plus the Author's blind review; rerun after any prompt change.

## 17. Several Authors (decided 2026-12-09, [ADR 0002](adr/0002-multiple-authors-by-invitation.md))

v1 had one Author. Now any number of Authors publish, each owning their own Recipes; the site owner is the **Admin**. Terms are in CONTEXT.md (Author, Admin, Invitation, Waitlist request, Byline, Kitchen, Processing allowance). Where this section and earlier ones differ, this one wins.

**Data** (one migration, `authors`):
- `authors`: `user_id` (the Supabase user), `byline` (1–60 characters), `is_admin` (at most one), `removed_at`, `created_at`. The migration makes the one user with a verified TOTP factor the Admin, with the byline "Nishant Sinha"; if Recipes exist and there is no such user, it fails.
- `recipes.author_id` (required; existing Recipes go to the Admin) and `recipes.locked_at` (the Admin's Unpublish lock).
- `recipe_versions.published_by` (the Author or the Admin; existing Versions get the Recipe's Author).
- `recipes.admin_changed_at`: set when the Admin changes another Author's working copy, so the Author sees it; cleared when the working copy is published or discarded.
- `invitations`: email (unique while open), byline, `user_id` once sent, `invited_at`, `accepted_at`, `revoked_at`.
- `waitlist_requests`: email, name, `requested_at`, `decided_at`, `approved`.
- `processing_runs`: `author_id`, `recipe_id`, `started_at`; an Author's allowance counts this month's rows.

**Sign-in** (replaces §10's single-user check; `AUTHOR_USER_ID` is retired):
- The token is verified as before. Its `sub` must be an Author who isn't removed (else 403 "This account isn't an Author on this site."). The Admin must be at `aal2`; other Authors sign in with email and password only, so `aal1` is enough.
- An invited user who has set a password becomes an Author on their first request: their open Invitation is marked accepted and the `authors` row is created with its byline.
- Supabase sign-ups stay off. Invitations use Supabase Auth's admin invite (the server's `SUPABASE_SECRET_KEY`), whose email goes through the same Resend SMTP as password resets; its link opens `/recipes/kitchen/welcome`, where the new Author sets a password. An address that already has a Supabase user (a removed Author, a revoked Invitation) gets Supabase's password email to the same page instead; accepting brings a removed Author back with the new Byline (their archived Recipes stay archived). A current Author can't be invited (409).

**Ownership:** a router dependency (like the archived check, #81) refuses any Kitchen API path with a `recipe_id` or `slug` whose Recipe belongs to someone else, with 404, unless the caller is the Admin. The recipe list, photo storage total and Versions follow the same rule. Only the Admin renames a Category (403 for others); any Author's Publish can add one. Only the Admin sees the Categories page, and only the Admin's Kitchen and header menu link to it; any other Author who opens it is told it's the Admin's. Each Category opens the Kitchen's recipe list filtered to it (`?category=<id>`). A recipe page asks `GET /recipes/api/admin/slugs/{slug}` whether to show Edit: 200 `{"editable": true}` for the Recipe's Author and the Admin, 404 otherwise.

**The Kitchen** (renames the Admin area): `/recipes/kitchen`, sign-in at `/recipes/kitchen/login`; `/recipes/admin/...` redirects there. The API stays at `/recipes/api/admin/...`. `robots.txt` disallows both paths. Every Author's Kitchen shows their own Recipes and "Processing runs this month: x of 20"; a Recipe the Admin locked says so. The Admin's Kitchen adds every Author's Recipes (with Bylines), Authors, Invitations and Waitlist requests.
- It has the Reader pages' header (§8) with a filled "Kitchen" link (to the Kitchen's home) beside the logo and no Demo; its sign-in pages show only the logo, the word "Kitchen" (not a link, which would only lead back to sign-in) and Dark mode.
- The Kitchen page has no New recipe or Sign out buttons of its own (the header has them); a refused sign-in still gets a Sign out button. The Admin's Kitchen page keeps Categories and Authors buttons.

**Byline:** each Recipe page and home card shows "By <byline>". There are no Author pages.

**Processing allowance:** 20 Processing runs per Author per calendar month (UTC). A new paste, a replaced draft text and a retry after a failed Processing run each count; the weight lookups and the Revisions don't. Past the allowance the run is refused (429) with when it resets. The Admin has none. The §12 hourly Publishing cap still applies to everyone.

**Admin moderation:**
- The Admin can open, edit, Publish, Unpublish, Archive and restore Versions on any Recipe. Each Version records who published it; the Versions list says "Published by the Admin" on the Admin's. When the Admin changes another Author's pending changes, that Author's Recipe page says "The Admin changed these pending changes."
- When the Admin Unpublishes another Author's Recipe it is locked: its Author can't republish it or publish its pending changes (409 "The Admin unpublished this Recipe. It can't go live again until the Admin releases it.") until the Admin releases it. The Author's Kitchen shows the lock; no email is sent.
- **Removing an Author:** sets `removed_at` (they can no longer sign in to the Kitchen), Unpublishes their published Recipes and Archives all their Recipes. The Admin can't remove themself.

**Waitlist requests:** `/recipes/join` (linked from the demo page in place of "Sign-up is coming") takes an email and the name for the Byline, with Turnstile (as the demo, off without its keys) and at most 3 requests per address a day. It creates no account. The Admin approves one (which sends an Invitation with that name) or declines it; nothing is emailed on a decline.

**Emails to the Admin:** whenever another Author Publishes or republishes, the server emails the Admin the Recipe's title, Byline and link, through Resend's API with `RESEND_API_KEY` and `NOTIFY_FROM` (both optional: without them it logs instead). A failed email is logged and never blocks the Publish.

## Sources

The planning record: tickets, research and prototypes. It is currently in the project folder at `.scratch/recipes-v1/`, outside this repo:

- `map.md`: the decision index.
- `issues/`: one file per decision, with reasoning and answers.
- `research/`: AI gateways, Supabase, Lightsail, liquid densities, and the King Arthur weight chart (`king-arthur-weight-chart.json`, bundled for the lookups).
- USDA FoodData Central's SR Legacy release (April 2018, CSV, public domain) from https://fdc.nal.usda.gov/download-datasets: its household portions (cup, tbsp, tsp, fl oz) are bundled as `api/src/recipes_api/usda_household_measures.json`, one row per food with its FDC id, description and grams per cup.
- `prototypes/`:
  - `revision-prompts/`: parse and Revision prompts and schemas.
  - `parse-streaming/`: progress timing.
  - `liquid-lookup/`
  - `reader-page/`: layout D.
  - `publishing-flow/`: variant C.
  - `browsing/`: layout A.

The prompts and schemas in `prototypes/revision-prompts/PROTOTYPE_revision_prompts.py`, and the King Arthur JSON, are the starting point for `api/`.
