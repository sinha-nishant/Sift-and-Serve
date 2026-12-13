# Recipe chat: build spec

Status: decided, 2026-12-12. Every item below was settled with the user in the Recipe chat planning (tickets 01 to 15 and the round of 2026-12-12), and the panel follows the user's own changes on the Claude Design canvas (page "Recipe chat"). The 19 points no source settled were put to the user with a recommendation each and all accepted on 2026-12-12; they are written into the body below as decided, and §17 lists where each one now lives. Domain terms are defined in [CONTEXT.md](../CONTEXT.md) and used exactly. This spec adds to [spec-v1.md](spec-v1.md); where it differs (§4's `max_tokens` rule, §12's chat limits), this one wins for Recipe chat.

## 1. What Recipe chat is

On a published Recipe's page, a Reader chats with AI about the equipment and ingredients they have. The chat answers, and can change the Recipe to fit their kitchen. The changes show on the page in sage green, with an "Original / With my changes" toggle. The Recipe itself never changes.

- **Who:** everyone who views a published Recipe, signed in or not, the Recipe's own Author included.
- **Saved or not:** a signed-in person's chat is saved and comes back on a return visit. An anonymous Reader's chat lives only in that browser tab and is gone when the tab closes.
- **What a chat may change:** Ingredient lines (swap, drop, new amounts), Equipment (swap, drop, add), and the Method words that follow from those changes, times and temperatures included. Nothing else.
- **What it answers without changes:** plain questions about the Recipe ("Can I make these a day ahead?"). Unrelated topics get a polite refusal.
- **Model:** Sonnet 5.5 at low effort for every chat call, through OpenRouter.

Terms (added to `CONTEXT.md`):

- **Recipe chat**: a person's conversation with AI about one Recipe, at the Version that was live when it started.
- **Chat edits**: the changes a Recipe chat makes to a Recipe as it was at one Version: Ingredient lines and Equipment swapped, dropped or added, and Step words at one Level. The Recipe itself never changes.
- **Option**: a tappable answer the chat offers in its reply; a tap is sent as the Reader's next message and counts as one.
- "Original" in this spec means the Recipe as it was at the chat's Version, at the Level shown. "The copy" means the chat's stored edited copy (§4).

## 2. User stories

1. As a Reader without a sieve, I type "I don't have a sieve." The reply explains and offers 2 Options. I tap "Use a whisk instead". The sieve tile is struck through, a whisk tile appears in sage, and the Sub-step that sifted now says to whisk, with the changed words in sage.
2. As a Reader with only a 9×13 pan, I'm told the 2× Scale bakes in a 9×13 and get a "Switch to 2×" button. Tapping it moves the Scale control. It doesn't use a message.
3. As a Reader who asks to swap butter for coconut oil, the line changes in place, every Step that names it follows, and the time or temperature changes if the swap needs it.
4. As a Reader who switches to Beginner after making changes at Hobbyist, I see my ingredient and equipment changes at once, and a sage bar offers to rewrite the Beginner Steps for 1 of my 10 messages.
5. As a signed-in person who comes back the next day, the page opens "With my changes" at the Level I chatted at, with a bar saying I have changes from a chat. The panel stays closed until I open it.
6. As a signed-in person whose Recipe the Author republished, I see that the Author updated it after my chat, my changes stay on the Recipe as it was then, and I can start over on the updated Recipe.
7. As a Reader who reaches a limit, I see a plain message where the message box was, and my changes stay.
8. As the Admin, I can turn chat off without a deploy, and I get at most one email a day when OpenRouter credits run out.

## 3. Page UI

### 3.1 Layouts

The panel is the canvas's layout A.

- **Laptop, 1024 px and wider:** a floating card in the bottom-right corner (the canvas's ChatLaptopCorner board). While closed, a pill button 24 px from the right and bottom edges reads "Ask about the recipe" (chat glyph, 48 px tall, `bg-card`, `border-line-strong`, `text-accent`, `shadow-lg`, `hover:bg-accent-soft`), with a small sage dot (`aria-label` "Has a chat") when a chat exists. It opens a card 304 px wide, up to 600 px tall and never taller than the window less 48 px, 24 px from the right and bottom edges (rounded 20 px, `shadow-2xl`). While timers run, the button and the card sit 24 px above the Step timer bar and the card's height also leaves out the bar. The card rises out of the button (about 200 ms, ease-out, fading in and growing from 96% from the bottom-right corner); with reduced motion it just appears. It closes instantly: no playback into the button (an exit animation would need the card kept mounted while it plays, or a motion library, for little gain). The button hides while the card is open; Esc or Close chat returns focus to it. The card's content is 270 px wide, so the Turnstile widget (300 px when Cloudflare draws it) takes the card's side padding there, centred. On these widths the page leaves 72 px after its footer (the button's 48 px and its 24 px gap, after the Step timer bar's own spacer) so the button never covers the footer's end. The card is not modal: the page keeps its full width (no docking, it never narrows) and stays scrollable and usable behind it, so the card covers the right of the Method column at narrower laptop widths (about 129 px at a 13-inch MacBook Air's 1470 px window). The open panel is an `<aside aria-label="Recipe chat">`. While chat is off (§10.6) there is no corner button, peek bar or panel.
- **Under 1024 px (phones and narrow windows):** a peek bar pinned just above the Step timer bar, with a grab handle, the chat glyph and "Ask about the recipe", and, once there is a chat, the last reply truncated to one line. Tapping it opens a bottom sheet (rounded top corners 20 px, grab handle). The sheet is **not modal**: the timer bar under it stays usable, so it is not Headless UI's `Dialog` (whose modal makes the rest inert). A spacer lets the page's end scroll clear of the peek bar. On the canvas the sheet is 717 px tall on an 844 px phone.
- **Text sizes in the panel:** title 17 px bold display font (16 px on phone); everything read or tapped 15 px (14 px on phone); fine print 13 px (12 px on phone); the message box 15 px (16 px on phone, so iOS doesn't zoom).
- The panel's code (`useChat` and the panel) is lazy-loaded: only when the Reader opens chat or a signed-in session exists. Whether the corner button or peek bar shows at all comes from `GET .../chat/config` (§5.2), fetched after hydration. The server-rendered page is unchanged (§3.10).

### 3.2 The panel

Top to bottom (`ChatPanel` board):

1. **Header:** chat glyph, the title "Ask about the recipe", a Start over icon button (counter-clockwise arrow, `aria-label` and `title` "Start over", shown only once the chat has a message), and a Close button (`aria-label` "Close chat").
2. **Start over confirmation**, under the header when Start over is pressed (`role="alertdialog"`, `aria-label` "Start over"): "Start over? This clears the chat and your changes to the recipe." with "Clear chat and changes" (filled) and "Keep".
3. **The log** (`role="log"`, `aria-label` "Chat", `aria-live="polite"`), scrolled to the newest message.
4. **The composer area**, under a rule: the message box or a limit refusal, then two fine-print lines: "AI suggestions" and the counter.

There is no AI-service notice in the panel. Those facts go to the privacy page only (§11).

### 3.3 Panel states and copy

- **First open.** If signed out, a grey box first: **"This chat isn't saved."** "It's gone when you close this tab." (Signed in: no box.) Then the intro: "Tell me what you don't have, or ask about the recipe. I can swap equipment and ingredients and change the steps to match." Then suggestion chips (the canvas shows the brownie's: "I don't have a sieve.", "I only have a 9x13 pan.", "Can I use butter instead of the coconut oil?", "I don't have espresso powder."). A chip sends its text as a message. Chips are built in code from the Recipe at the chat's Version, with no AI call: one about its Base pan, and one for each of two or three lines the Author gave substitution notes for (the brownie's chips above show the wording).
- **Reader messages:** right-aligned bubbles on `--accent-soft`. A tapped Option shows as the Reader's bubble with a visually hidden "Chose: " before it.
- **Thinking:** after sending, three bouncing dots and "Thinking…" (`aria-label` "Thinking") until the first word arrives. No thinking summaries are shown; ask the AI SDK for no reasoning parts.
- **Streaming reply:** left-aligned plain text, growing word by word, with a blinking caret.
- **Options:** under the reply, in a `role="group"` `aria-label` "Options": outlined pill buttons (min height 40 px, accent border). Once one is tapped, it is filled (`aria-pressed="true"`) and the others are disabled and faint. Options are disabled while any reply streams, and at either limit (below). Only the latest reply's untapped Options are enabled; Options under older replies are disabled, and the server refuses a tap on any other label (400 "unknown Option", §5.5).
- **Updating the recipe:** after the reply text ends and while the edits are checked and applied: a small sage spinner and "Updating the recipe…" (`role="status"`).
- **Edits landed:** a sage line under the reply (sage-soft fill, sage-line border, sage dot): "Changes and additions are in sage green on the recipe." On phone it ends with a "Show me" link that closes the sheet and scrolls to the first mark. The app adds this line itself whenever a message carries `data-chat-edits`, which is sent only when applied edits changed something (a turn of only `keep`s and Steps written out word for word changes nothing, so it gets no line and leaves the Level states as they were); the model never writes it.
- **Switch to 2×:** when the reply points at another Scale (§9), a filled "Switch to 2×" button with "Doesn't use a message" beside it in fine print. It comes from its own `data-switch-scale` part (§5.3), sent from the schema's `switch_scale` field (§6.2), never from `data-chat-edits`, since it makes no Chat edit. After switching: "Switched to 2× · 9×13 rectangular pan" (the pan as the Scale control shows it: the Version's stored Scale through `recipe_view.scale_view`, so an Author's pan override is included). It only moves the Scale control.
- **Edits failed checks** (§7.5): the reply stays, then a grey box (from the `data-edits-failed` part, §5.3): **"I couldn't make that change to the recipe."** "Nothing on the page changed." with an outlined "Try again" button and, under it in fine print, "Trying again doesn't use a message." (The failed call is not counted, §10.3, so the Reader's message costs one in all however many times it is tried.) Try again is `useChat`'s `regenerate()`: it resends the same text or Option as a new call, and the new reply replaces the failed one in the panel. A signed-in chat keeps the failed turn in `chat_turns` with its note (§6.5), and an anonymous one in the blob's `turns`, so the model's history stays true.
- **Interrupted reply** (the connection or a deploy cut it): the partial reply is dropped and a grey box says **"The reply was interrupted."** with an outlined "Try again" button; nothing was saved or applied, and the cut call is not counted (§10.3). Try again works as for failed edits: `regenerate()` resends the same text or Option, and the new reply takes the dropped one's place. An AI error ends the same way.
- **Out of credits (402):** a grey box in the log: **"Recipe chat is resting for now."** "Try again later." No "didn't use a message" line.
- **Busy (429 from OpenRouter):** **"The chat is busy."** "Try again in a minute."
- **Chat limit reached:** the message box is replaced by: **"This chat has used its 10 messages."** "Your changes stay. Start over to begin a new chat." Every Option button is disabled too, as is the rewrite bar (§3.7).
- **Day limit reached:** **"You've used all 15 chat messages for today."** "The next one is free in about N hours. Your changes stay." N is the time until the oldest counted call in the window is 24 hours old, in hours rounded to the nearest hour and at least 1, worded "about an hour" for 1, as the Demo does (`demo.py` `_check_cap`). Every Option button and the rewrite bar are disabled too.
- **Turnstile failed:** the Demo's `demo.CAPTCHA_FAILED`: "The check that you're not a bot didn't pass. Try it again."
- **Anonymous chat expired** (400 `code: "chat_expired"`, §5.4): the message box is replaced by **"This chat has ended."** "Start over to begin a new one." The old messages stay, read-only (Options disabled), and "With my changes" stays until Start over.
- **Signed-in check refused** (a 401 or 403 on `GET .../chat` after hydration, §5.1, for example the Admin before TOTP): the page stays on the Original, and the panel shows the response's `detail` in place of the message box.
- **Counter**, always shown under "AI suggestions": "3 of 10 in this chat · 5 of 15 today". It comes from the stream's message metadata (on `start`, and corrected before `finish` or `error` once a call turns out free, §5.3) and the GET response; before a chat's first message (anonymous, or signed in with no open chat) it comes from `GET .../chat/config` (§5.2), which gives the day count, so the chat part reads "0 of 10 in this chat". The Admin, who is exempt from both limits (§10.1), sees no counter.
- **While a reply streams:** the composer and every Option are disabled (the composer at half opacity).
- **Message box:** `<input>` with a hidden label "Message", placeholder "I don't have a…", min height 44 px; a round Send button (`aria-label` "Send") disabled while empty. At most 500 characters, enforced in code on both sides (§11).
- **Dark mode:** the same panel with the dark sage tokens (§3.5).

### 3.4 The toggle

A segmented control labelled "Recipe" in the Ingredients card, directly under "Batch size": **Original** and **With my changes** (with a small sage dot), `role="radiogroup"` with `role="radio"` buttons. It shows only when the chat has Chat edits. "Original" shows the chat's Version (not the live Recipe) with no marks. "With my changes" shows the copy with marks. It goes in `RecipePage.tsx`'s `Recipe`, inside the Ingredients card `<section>`, right after `<ScaleControl>` (which renders "Batch size") and before the Measurements row. (The `Ingredients` component itself renders only the groups.)

### 3.5 Marks (sage ink)

New tokens in `web/src/index.css`, light and dark:

| Token | Light | Dark | Use |
|---|---|---|---|
| `--sage` | #3b6a45 (6.3:1 on the card) | #a3d1a6 (9.2:1) | changed words, added tile label |
| `--sage-soft` | #dcebd6 | #2a4232 | added tile and chip fill, the sage line and bars |
| `--sage-line` | #66936d | #5a8a62 | added tile and chip border |

- **Changed or added words** in a Step or an Ingredient line: sage text, medium weight, no underline. Bold amounts stay bold, so a changed amount is bold sage. A Reference is marked as a whole atom. A whole line is sage only when no word of it survives.
- **Removed words** inside a Step get no mark (the Original toggle shows them). No op removes a whole Step or Sub-step (§6.3), so there is no mark for one.
- **Removed Ingredient line:** 55% opacity, thin strikethrough. It also leaves the Steps' "You'll need" chips. A Step that still names a dropped line or Equipment item through its Reference (at a Level the chat didn't rewrite, since `reader.labels_at` still finds the target in the Original) shows the Reference's Original label in the same style, struck through at 55% opacity, from the Part's `removed` flag (§5.2); that Level gets the rewrite bar (§3.7, §9.2).
- **Sources:** under "With my changes", a line the chat changed or added has no "*" and no Sources entry, since its measures carry no `source` (§4). There is no "AI-estimated" mark: the sage already says the chat wrote the value. The Original toggle still shows the "*" and the Sources.
- **Equipment swap:** two tiles. The removed tile: neutral fill, greyscale, 45% opacity, label struck through. The added tile: `--sage-soft` fill, `--sage-line` border, label sage semibold.
- **"You'll need" chips** for a changed or added ingredient take the added-tile look.
- **Screen readers:** each changed run is an `<ins>` with visually hidden "changed: " before and " end of change" after. A struck-through Reference in a Step has visually hidden "removed: " before it. Lines and tiles start with hidden "Added:", "Changed:" or "Removed:". No "Removed" tag or gutter bar is drawn.
- `StepText` only adds the sage class to Parts the API marked `changed`, and the struck-through style to Parts it marked `removed` (§8); the web page computes no diff.

### 3.6 Step timers

- A time the chat changed is still a duration Reference (§6.4), so its timer pill comes from today's `reader.labels_at` and `reader.parts` wait rules with no new timer code.
- In "With my changes", the Method's timer key gets a marker: `` `${recipe.slug}~chat#${recipe.level}` `` (today `RecipePage.tsx` passes `` `${recipe.slug}#${recipe.level}` ``). The marker goes before the `#` because `Timers.tsx`'s `TimerPill` reads the Level from between `#` and `/`. A running Original timer never shows on a changed pill. Unchanged waits still match by `Timers.tsx`'s `sameWait` rule (same Step and length).
- A changed pill keeps today's butter pill look; its time text is sage.

### 3.7 The Level rewrite bar

When "With my changes" is on and the shown Level's state (§9.2) is `none` (no Step edits or rewrite of its own) or `stale`, a sage bar sits above the Method. It never shows at a Level in state `own_edits` (the Reader chatted there directly) or `rewritten`:

- "Your ingredient and equipment changes are shown. These Beginner steps don't have your other changes yet."
- Button (sage-line border, sage text): "Rewrite the steps for Beginner (1 of your 10 messages)".
- While it runs: a sage spinner and "Rewriting the steps for Beginner…" (`role="status"`).
- With no messages left: "No messages left to rewrite these steps." The Level stays as it is.
- When a rewrite fails twice (§6.8): the bar stays, with "Couldn't rewrite these steps. Try again." and the button; the failed call is not counted.
- A rewrite is not shown in the chat log; it shows on the page and in the counter only.
- The Level name follows the shown Level. Switching Level is immediate; there is no dialog.

### 3.8 The Republish bar

When the Author published a new Version after the chat's Version (any new Version; an Unpublish and Republish saves none and triggers nothing), a neutral bar (not sage, not a warning) at the top of the recipe:

- "The Author updated this recipe on 14 Dec, after your chat. Your changes are on the recipe as it was then." (the new Version's publish date, `D Mon`).
- An outlined "Start over on the updated recipe" button, and an "Open the chat" link.
- The chat can continue on its own Version. The Original toggle shows the chat's Version.
- This bar replaces the return-visit bar when both apply.

### 3.9 Return visit

A signed-in person with an open chat on this Recipe:

- The page opens in "With my changes", at the Level where the edits were made (the chat's last turn with edits; else its starting Level), with the panel closed.
- A sage bar: **"You have changes from a chat."** "Changes and additions are in sage green." and an "Open the chat" link.
- Anonymous tabs restore their chat from `sessionStorage` after mount (a reload in the same tab), with the same bar.

### 3.10 Server render and hydration

- The server render (`web/src/server`, `renderToString`) stays the live Original for everyone, so anonymous Readers and search engines see today's page.
- After hydration, if `hasAuthorSession()` (`web/src/account.ts`) is true, the page GETs the chat and, if it has Chat edits, flips to "With my changes" and shows the bar. This is the `AuthorEdit` pattern. The flip is animated no more than the toggle.
- `useChat` gets an explicit chat `id`, so it is safe in the server render path.
- On `SIGNED_OUT_EVENT` the panel resets to an empty anonymous chat and the page returns to the Original.
- No carry-over at sign-in: an anonymous tab's chat is not attached to the account when the person signs in.

## 4. Data model

Three new tables, through `supabase/apply-migrations.sh` (dry run first). Each enables RLS and runs `revoke all ... from anon, authenticated`, as the `authors` migration does; the API reads them over its own connection.

**`recipe_chats`**: one row per signed-in chat.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint identity | primary key |
| `account_id` | uuid null | the account's Supabase Auth user id, with no foreign key to `auth.users` (the authors migration's rule: app tables never depend on Supabase's own schema). Whatever deletes an account sets it null, so its chats stay, unlinked (no account deletion exists today) |
| `recipe_id` | bigint | `recipes` |
| `version_id` | bigint | `recipe_versions`, the Version live when the chat started. Every published Recipe has one once the Version backfill has run (§12) |
| `started_level` | text | `hobbyist`, `beginner` or `expert` |
| `started_at` | timestamptz | default now() |
| `cleared_at` | timestamptz null | set by Start over; the old chat is kept |
| `copy` | jsonb | the edited copy (below) |
| `level_states` | jsonb | per Level, one state: `none`, `own_edits`, `rewritten` or `stale` (§9.2) |
| `revision` | int | bumped on each copy write; a write checks it (`where revision = $n`) as a guard |

Partial unique index on `(account_id, recipe_id) where cleared_at is null`: one open chat per person per Recipe.

**The copy** has the shape of a Version's content (`publish.snapshot`) but holds only what a chat can change:

- Ingredient groups and lines, and Equipment, in the stored shapes (`working_copy` lines and measures). Amounts are stored at 1×, unrounded. A line the chat changes or adds gets the model's measures with `source` and `source_note` empty (they belong to each measure), `unit_plural` derived from the unit, and `primary` set from the first measure, as the prototype's applier does; `liquid` comes from the op. Added lines carry `item_plural` and `no_measure_phrase` empty and their spare ids (§6.3). Added Equipment gets `size` "" and no `type` (`scaling._equipment_type` infers it from the name).
- `refs`: the Version's Hobbyist References with the chat's changes. A `change_time` rewrites a duration or temperature Reference's `min` and `max` in place. A chat-added Reference (an added line's or Equipment item's, or a new time, temperature or size) is added here with its renumbered id (§6.4): an added line's or Equipment item's is kind `ingredient` or `equipment`, its `target` the spare id, `fraction` 1.
- `changed_times`: the ids `change_time` touched, so the Author's per-Scale overrides skip them (§9.1).
- The Method of each Level that has Step edits or a rewrite.

**`chat_turns`**: one row per completed turn of a signed-in chat.

| Column | Notes |
|---|---|
| `chat_id`, `n` | primary key `(chat_id, n)` |
| `kind` | `message`, `tap` or `rewrite` |
| `level`, `scale` | the Level and Scale the turn was made at (amounts are read against the Scale) |
| `reader_text` / `option` | the typed text or the tapped Option's label |
| `could_mean` | jsonb, the ids the model listed (logged only) |
| `reply_raw`, `reply_clean` | before and after the id filter (§6.7) |
| `options` | jsonb, the Options offered |
| `edits`, `retry_edits` | jsonb, the op lists of the first answer and the retry |
| `findings` | jsonb, check findings (§7) |
| `applied` | bool |
| `call_id` | `chat_calls.id` |

**`chat_calls`**: one row per AI call started, signed in or anonymous. It is the limits counter and holds no message content.

| Column | Notes |
|---|---|
| `id` | bigint identity |
| `chat_key` | text: `recipe_chats.id` for signed-in chats; the minted key for anonymous ones |
| `account_id` | uuid null (signed in) |
| `client_key` | text null: HMAC-SHA256 of `rate_limit.client_key(ip)` (IPv4, or the IPv6 /64), anonymous only |
| `kind` | `message`, `tap` or `rewrite` |
| `parent` | bigint null: the call a retry repeats |
| `started_at`, `ended_at` | |
| `outcome` | `running`, `done`, `failed`, `aborted` or `interrupted` |
| `counted` | bool |
| `cost` | numeric null: `usage.cost` from the last `message_delta`; null for an aborted call |
| `output_tokens` | int null: tokens so far for an aborted call |

Indexes: `(account_id, started_at)`, `(client_key, started_at)`, `(chat_key)`. Anonymous rows are deleted after 30 days, at startup (§12).

On startup, beside `processing.interrupt_unfinished()` in `main.py`'s lifespan, every row still `running` becomes `outcome = interrupted`, `counted = false`: no call of an earlier process is still running, as Publishing stages are marked. A row is **stuck** when it is still `running` more than about 2 minutes after `started_at` (the round's figure for `stage_check`); the one-call-in-flight rule (§10.2) and `stage_check` (§10.5) ignore stuck rows.

**Kill switch:** a one-row settings table (for example `chat_settings` with an `enabled` boolean), read on every chat request and set from a toggle in the Admin area (§10.6). Like the other new tables, RLS on and `anon` and `authenticated` revoked.

**Out-of-credits email state:** a one-row Postgres table holding the time the last out-of-credits email was sent (§10.4). It is in the database, not in memory, since every push to main deploys and an in-memory time would reset each time.

**Technique spans** (`techniques.py`, CONTEXT.md) are kept in the Version's own JSON, no new table or column: `recipe_versions.content.techniques` is `{level: {method_hash, model, effort, spans: [{id, name, how, places, relies_on: [{tool, job}]}]}}`. Each tool a technique relies on (the ones the recipe never lists as Equipment included) comes with its job in that technique, a few words: in "melt chocolate over a water bath", saucepan "holds the simmering water", heat-proof bowl "sits over simmering water", stove "heats the water". The same tool may have another job in another technique. Only the chat's model reads the jobs (§6.5); the Reader never sees them. `method_hash` is the hash of the Level's Method they were labelled from (texts and Sub-steps, stripped) and of the spans' shape (`techniques.SPANS_SHAPE`, 2 since tools carry jobs); spans are read only while it still matches (`techniques.spans_at`), so a Level with none, labelled from another Method, or stored in an older shape (tools without jobs) simply has none, and is labelled again like a Version from before spans. `publish._canonical` ignores the key, so a Publish that changes nothing still saves no new Version.

**Places are whole Steps.** A span's `places` are Steps ("3"), never Sub-steps: a technique carried out in any of a Step's Sub-steps takes the whole Step, and the chat changes that Step only as a whole (§6.3 `step`). Code normalizes wherever spans are made or read (`techniques.whole_steps`, `whole_step_spans`): "3.2" is "3", deduped, in Step order, unknown Steps dropped. So spans stored before, labelled by Sub-step, read as whole Steps with the same ids and need no relabel (`SPANS_SHAPE` stays 2).

- **The call:** one structured-output call per Method, Sonnet 5.5 at low effort (`TECHNIQUE_MODEL`, `TECHNIQUE_EFFORT`), with `max_tokens` 4000 (`TECHNIQUE_MAX_TOKENS`; an answer is about 500 to 900 tokens), so OpenRouter reserves little credit for it. The schema stays small: `{techniques: [{name, how, places (an enum of the Method's Steps, "1" to "n"), relies_on: [{tool, job}]}]}`, and the prompt asks for whole Steps. Code checks the answer (`valid_spans`): places made whole Steps (a "3.1" the model sends anyway is "3"), unknown ones dropped, tools deduped by name, two spans with the same places joined (their tools merged), ids `t1`, `t2`... in document order. Chosen by the technique eval (`api/evals/technique_eval.py`, five recipes against a blind gold key).
- **When they are labelled:** after each Publish is saved (`PublishChanges.on_published`, in the background on its own thread, so a Publish never waits for the pass or fails with it), for each Level of the new Version whose Method has no spans yet. A Level whose Method matches one already labelled (an earlier Version's, or another Level's) reuses those spans with no call, so only a changed Method costs anything. A failed pass stores nothing for that Level.
- **Lazily:** a chat turn on a Version that lacks spans for a Level (from before, or whose pass failed) starts the pass in the background (`TechniqueLabeller.ensure`; once per Version at a time, then not again for 10 minutes). The turn never waits; later turns read the spans.
- **By hand:** `uv run python -m recipes_api.techniques backfill` from `api/` labels each published Recipe's latest Version and any Version an open signed-in chat is on (`--dry-run` lists them). Not at app startup.
- Labelled when published, not during Processing: Processing has only the Working copy's Hobbyist Method (Beginner's and Expert's are written later and can change until Publish), and the Working copy has no JSON to hold spans. Labelling the Version keeps the spans next to the exact Methods a chat reads.

**Anonymous chats** store nothing on the server but their `chat_calls` rows. The tab keeps the signed blob (§5.4) and the messages in `sessionStorage`.

## 5. API

All routes are under `/recipes/api/recipes/{slug}/chat`, for published Recipes only (`reader.published_recipe_id`). The Reader API's existing 60 requests a minute per IP (`rate_limit.ReaderLimit`) covers them all; streams pass through it as today.

### 5.1 Who is calling: `optional_author`

A new FastAPI dependency in `auth.py`, built on `require_author`'s checks:

- No `Authorization` header: anonymous. This is checked first, so anonymous chat works even on a server where sign-in isn't configured (`require_author` checks the verifier before the header).
- A valid token for an account: signed in, with `Author.user_id` and `Author.is_admin`. As in `require_author`, the lookup (`DatabaseAuthors.find`) also accepts an open Invitation.
- A bad or expired token: 401. A refused token (no Author row, a removed Author, an Admin before TOTP): 403 with `require_author`'s message. Never silently anonymous.
- With a header, `require_author`'s 503s pass through: sign-in not configured, the JWKS unreachable, the `authors` table unreadable.
- A 401 or 403 on `GET .../chat` after hydration leaves the page on the Original, and the panel shows the `detail` in place of the message box (§3.3).

### 5.2 Routes

- **`POST .../chat`**: one AI call. JSON body:
  - `kind`: `message`, `tap` or `rewrite`.
  - `text` (message, at most 500 characters), `option` (tap: the label), or `target_level` (rewrite: the Level to rewrite).
  - `level`, `scale` (`0.5`, `1`, `2`): what the Reader is looking at.
  - `turnstile`: the token, on a chat's first message only (signed in or not, §10.1).
  - Anonymous chats after their first call: `blob` once the chat has one (§5.4), else the `chat_key` from the first call's `start` metadata.
  Answers with the stream (§5.3), or a JSON error before it.
- **`GET .../chat/config`** (everyone, signed in or not, as `demo.config` does): `{available, siteKey, day_used, day_limit, next_free_in_hours}`. `available` is false while the kill switch is off or chat's configuration is missing (§10.6), and the page then shows no corner button or peek bar. `siteKey` is the Turnstile site key. The day count is the account's when signed in, else the IP's; for the Admin the counts are null and no counter shows. Sent with `NO_STORE`.
- **`GET .../chat`** (signed in): the open chat, as `{messages: UIMessage[], version: {number, published_at}, live_version: {number, published_at}, state: {level, has_edits, level_states, counts: {chat_used, chat_limit, day_used, day_limit, next_free_in_hours}}}`. 404 if there is none, and also for an open chat whose first call failed so it has no turn (§10.2). `UIMessage` is the AI SDK shape, rebuilt from `chat_turns`, so `useChat`'s initial `messages` restores it: each Reader turn as a user message (a tap as its Option label), each assistant turn as a text part (`reply_clean`) plus the same data parts the live stream sent: `data-options` (with the tapped one, from the next turn), `data-chat-edits` when `applied`, `data-edits-failed` when the edits failed hard. Rewrite turns are left out: a rewrite doesn't show in the log (§3.7).
- **`DELETE .../chat`** (signed in): Start over. Sets `cleared_at`; the next message starts a new chat at the live Version. Anonymous Start over is done in the tab (drop the blob and messages).
- **`GET .../chat/page?level&scale&grams&view=original|changed`** (signed in): the Recipe page JSON, the same shape as `GET /recipes/api/recipes/{slug}` (`main.published_recipe`), built from the chat's Version and copy, plus these fields (a chat page response model extending `replies.ReaderRecipe`; `published_recipe` is unchanged):
  - `changed: true` on a Step `Part` the diff marked (§8); absent otherwise.
  - `removed: true` on a Step `Part` that is a Reference to a dropped line or Equipment item (§3.5, §8); absent otherwise.
  - `chat: "added" | "changed" | "removed" | null` on each Ingredient line and each "You'll need" chip.
  - `equipment_chat`: a list parallel to `equipment` (which stays `list[str]`), with the same values per tile.
  - `version` and `live_version` (`{number, published_at}`), so an anonymous tab, which has no GET, can show the Republish bar (§3.8).
  Sent with `NO_STORE`.
- **`POST .../chat/page`** (anonymous): the same, with the signed blob in the body (a GET can't carry it).

The page re-fetches `chat/page` in `useChat`'s `onFinish` and on every Level, Scale or grams change while "With my changes" is on.

### 5.3 The stream

FastAPI speaks the AI SDK UI message stream (`ai` 7.1.4 and `@ai-sdk/react` 4.0.200, pinned exactly; they release almost daily). Header `x-vercel-ai-ui-message-stream: v1`, SSE of JSON parts, ending in `data: [DONE]`. FastAPI's own SSE (`EventSourceResponse`) sends its 15 s `: ping` comments, which the client must skip: check in the build that `ai`'s `parseJsonEventStream` ignores SSE comment lines (the stream-contract test, §14.1, covers it). Do not copy vercel/ai's `next-fastapi` example: it emits the old `0:` format.

The metadata, used on `start` and on `message-metadata` parts: `{"chat_used":3,"chat_limit":10,"day_used":5,"day_limit":15,"next_free_in_hours":null}`, plus `"chat_key":"…"` on an anonymous chat's first call.

A message or tap, in order:

1. `{"type":"start","messageId":…,"messageMetadata":{…}}`, the counts with this call counted.
2. `text-start`, then `text-delta` parts with the reply's new words (after the id filter), then `text-end`.
3. `{"type":"data-options","data":{"options":["Skip the sieve","Use a whisk instead"]}}`, when there are Options.
4. `{"type":"data-switch-scale","data":{"scale":2}}`, when the answer's `switch_scale` (§6.2) names a Scale other than the one the Reader is at and the Version offers it (§9.3).
5. One of, when the answer had edits: `{"type":"data-chat-edits","data":{"lines":{"changed":1,"added":0,"removed":0},"equipment":{"added":1,"removed":1},"levels":["hobbyist"]}}` when they were applied, or `{"type":"data-edits-failed","data":{}}` when they failed hard after the retry (§7.5).
6. `{"type":"data-chat-state","data":{"blob":"…"}}` on every completed turn of an anonymous chat, edits or not, and also when the edits failed (§5.4).
7. `{"type":"message-metadata","messageMetadata":{…}}` with the final counts, when the call turned out free (§10.3), then `{"type":"finish"}`, then `data: [DONE]`.

A Level rewrite sends only `start`, `data-chat-edits` (or `data-edits-failed`), `data-chat-state` for an anonymous chat, and `finish`. A failure during the stream sends a `message-metadata` part with the corrected counts, then `{"type":"error","errorText":"…"}` (the panel's copy from §3.3), then ends. Check the part names against the pinned `ai` version in the stream-contract test.

### 5.4 Anonymous chats: the signed blob

- On an anonymous chat's first message, after Turnstile passes, the server mints a chat key (`secrets.token_urlsafe`), records it with the first `chat_calls` row, and returns it in `start`'s metadata.
- Each completed turn returns a blob in a `data-chat-state` part (§5.3), whether or not it had edits and also when its edits failed: `{chat_key, version_id, copy, turns, level_states, issued_at}`, signed with HMAC-SHA256 (stdlib `hmac`). `turns` holds what the model's history needs, a failed turn's note included (§6.5), and each turn's Options. A tap is checked against the latest turn's untapped Options only (§3.3).
- The tab keeps the blob in `sessionStorage` and posts it with every later call and `chat/page` request. The server verifies the signature and rebuilds the history from it. A reload needs no new Turnstile.
- The per-chat count is read from `chat_calls` by `chat_key`, never from the blob, so replaying an older blob can't reset it.
- A chat key expires 24 hours after it was minted (the `started_at` of its first `chat_calls` row, not the blob's `issued_at`); after that the tab starts a new chat (with Turnstile). A call with an expired blob or chat key gets a 400 with `code: "chat_expired"` (§5.5), and the panel says the chat has ended and keeps the old messages read-only (§3.3). `chat/page` still renders an expired blob (its signature must still be good), so "With my changes" stays until Start over.
- One HMAC key per environment in Parameter Store, `/recipes/<env>/CHAT_SIGNING_KEY`, used for both the blob and `client_key`.

### 5.5 Errors before the stream

All JSON, `{"detail": …}`, as the Demo's are:

| Status | When | Body |
|---|---|---|
| 400 | Turnstile failed (as the Demo answers it) | `detail`: `demo.CAPTCHA_FAILED` |
| 400 | blob signature bad, message over 500 characters, unknown Option (any label but the latest reply's untapped Options) | plain `detail` |
| 400 | anonymous chat key expired (§5.4) | `detail`: "This chat has ended. Start over to begin a new one.", `code`: `"chat_expired"` |
| 401 / 403 | bad, expired or refused token (§5.1) | `auth.py`'s messages |
| 404 | Recipe not published | |
| 409 | a call is already in flight on this chat (stuck rows ignored, §4) | `detail`: "Wait for the reply to finish" |
| 429 | day or chat limit | `detail` (the copy in §3.3), `limit_kind`: `"chat"` or `"day"`, `used`, `limit`; `Retry-After` for the day limit only (a chat limit never clears with time) |
| 429 | OpenRouter's rate limit, after the retries (§6.1) | `detail`: "The chat is busy. Try again in a minute." |
| 503 | OpenRouter out of credits, or remembered as such for 5 minutes (§10.4) | `detail`: "Recipe chat is resting for now. Try again later." (the round's draft: a 402 before the stream becomes a JSON 503) |
| 503 | the database is down | plain `detail`, as `admin.py`'s `_database_unavailable` |
| 503 | sign-in checks unavailable, with a token (§5.1) | `auth.py`'s messages |

## 6. AI pipeline

### 6.1 The call

- Model `anthropic/claude-sonnet-5.5` (`ai.EXPERT_MODEL`), through OpenRouter only (`ai.OPENROUTER_BASE_URL`, `ai.PROVIDER`: pinned to Anthropic, no fallbacks).
- **`AsyncAnthropic`** in an async generator, so when the Reader leaves, Starlette cancels the generator, the SDK closes the OpenRouter connection, and OpenRouter stops the Anthropic call and its billing. Not `ai.with_retries` (a sync `time.sleep` loop) and not a sync client in a thread.
- **Retries, async:** an async version of `with_retries`, with its schedule (`ai.RETRY_DELAYS`: about 2 s, then 8 s, or `retry-after` capped at 30 s) and `asyncio.sleep`, retries 429, 5xx, connection errors and mid-stream overloaded errors, but only before the first `text-delta` is sent; after that a failure ends the stream with an `error` part, since a retry would repeat words already shown. "The chat is busy" shows only once the retries run out on a 429.
- **Sorting errors is new code:** `ai._attempt_once` maps 402 and billing errors to `AIBudgetReached`, but a 429 to its private `_Retryable` and, once retries run out, to `AIUnavailable`, like a 5xx. The async path needs its own sorting that keeps an exhausted 429 apart (for example a new `AIRateLimited`), sharing the 402 mapping. The 5-minute memory of a 402 (§10.4) is new in-process state.
- Adaptive thinking, effort low (`ai.EFFORT`), no `temperature`, no thinking display.
- **`max_tokens` 8,000**, an exception to spec-v1 §4's "≥ 32k" rule. With no spend cap it is the only per-call bound. The largest output measured on Sonnet in the prototype runs was 2,325 tokens. A `max_tokens` stop is an uncounted error.
- Strict `output_config.format` JSON schema, every property required, `additionalProperties: false`.
- `usage.cost` read from the last `message_delta`, as `ai.usage_cost` does.
- One streamed call per message or tap. No resume.

### 6.2 The schema

```
{ could_mean: [id],            // enum: every line id and Equipment id
  reply: string,
  techniques: [span_id],                    // only when the chat has Technique spans; may be empty
  edits: [op],                 // one anyOf of the ops below
  new_refs: [{ id, kind, min, max, unit }],   // new times, temperatures or sizes in Step text; often empty
  options: [{ label: string }],
  switch_scale: "none" | scale } // enum: "none" and each Scale the Version offers
```

Property order is fixed and required: `could_mean` first (about 0.4 s), then `reply` (streams), then `techniques`, `edits`, `new_refs`, `options` and `switch_scale`. `techniques` names the Technique spans (§4) the turn's change affects, before the edits are written, as a plain list of ids (an enum of the Level's span ids). Not objects: an array of objects with its own enums (say each span's tools it no longer uses) makes the compiled grammar too large, and the provider refuses every turn. A chat uses spans only if its Version had them when the chat began: the Technique pass may label the Version during the chat (§4), and that chat keeps going without them, so the field, its enum and the cached Original block (which lists the spans) are fixed for the chat. Code tells from the chat's first answer, which has `techniques` only if its schema did. The edits-only retry keeps the first answer's `techniques`. `switch_scale` is how the server knows to send `data-switch-scale` (§5.3): its enum holds `"none"` and every Scale the Version offers (fixed for the chat, so the grammar stays cached), and code sends the part only when the value is not `"none"`, not the Reader's current Scale, and offered by the Version's stored Scales. This is schema design, not a prompt rule. `new_refs` has `revision_prompt.NEW_REF`'s shape with `kind` one of `duration`, `temperature` or `size` and `unit` one of `min`, `F` or `inch` (`chat_edits.NEW_REF_KINDS`, `NEW_REF_UNITS`): a brand-new time, temperature or size is declared as `{nN}`; a changed one is `change_time`. Beginner's Revisions still take only duration and size (`revision_store.valid_new_ref`'s default kinds). The Level rewrite uses `{edits: [op], new_refs: [...]}` with the Step ops only (`step_text`, `step`, `change_time`; no `keep`). A turn's ops include `keep` (§6.3), as small as a drop op (`op` and `place` only), so the union's grammar stays small.

Id fields are enums of the Recipe's own ids, fixed for the whole chat so the compiled grammar stays cached: line ids `iN`, group ids `gN`, Equipment ids `eN`, the spare ids (§6.3), the duration and temperature Reference ids, and the Step places. The schema has 1 union parameter (the ops' `anyOf`) and no optional ones, under Anthropic's limits of 16 and 24. Pydantic checks the shape again on arrival.

### 6.3 The ops

Every op has an `op` const and all its fields required. `measures` is `[{kind: weight|volume|count, min, max, unit}]` (weight in g, volume in cup/tbsp/tsp, count with unit "" or "large"; min = max unless it's a range).

| Op | Fields | What it does |
|---|---|---|
| `change_line` | `line`, `item`, `prep_note`, `measures`, `liquid` | rewrites a line in place: same line, same Reference, so every Step naming it follows. Covers a swap and a new amount |
| `drop_line` | `line` | removes a line |
| `add_line` | `line` (a spare id), `group`, `item`, `prep_note`, `measures`, `liquid`, `ref` | adds a line. `ref` is a new placeholder id (`"n1"`, `"n2"`…) that Step text may use as `{n1}`, as the prototype's `add_line` did; it becomes the line's ingredient Reference (fraction 1) |
| `restore_line` | `line` | undoes a change or drop: back to the Original line |
| `drop_equipment` | `equipment` | removes an Equipment item |
| `add_equipment` | `equipment` (a spare id), `name`, `ref` | adds an Equipment item; `ref` as for `add_line`, becoming its equipment Reference |
| `restore_equipment` | `equipment` | undoes a drop |
| `step_text` | `place`, `text` | the new full text of one Step or Sub-step at the turn's Level (never empty: `blank_text` is a hard check). Keeps every `{rN}` that still applies; a new Reference is written as `{nN}`, declared by an add op's `ref` or in `new_refs`. A place written out word for word is allowed (it addresses the place for the coverage check, §7.2, like a `keep`) and is a no-op: it shows no change on the page, copies no Method and counts as no Step edit (Level states, `data-chat-edits`) |
| `change_time` | `ref`, `min`, `max` | changes a duration or temperature Reference in place, so every Step at every Level and every Scale that uses it follows. It overrides the Author's per-Scale override for that value |
| `step` | `place`, `text` (kept as `place`, `text`, `substeps`) | a whole Step rewritten as one unit: `place` is the Step ("3"), `text` the whole new Step, its own text on the first line, then each Sub-step on a line of its own, in order, as the cook will do them (none, fewer, more or reordered; one that stays is written out as it is). Code splits it on arrival (`chat_edits.whole_step`, blank lines dropped, and a number or bullet copied in front of a line taken off: "Step 3:", "3.", "3.1:", "3.1)", "- ", "* "; a number that is the text's own, "2 eggs" or "1.5 cups", stays, and "Step N" only goes with its mark or alone on its line, so "Step 2 minutes later stir" stays) and keeps, stores and reviews it as `{op: "step", place, text, substeps: [...]}`. In the schema it shares `step_text`'s branch (`op` an enum of `"step_text"` and `"step"`): a branch of its own, even a bare one, or a `substeps` array made the compiled grammar too large, and the provider refused every turn (measured 2026-12-13). Placeholders as for `step_text`, a new `{nN}` in any of them. The Steps of an affected Technique span (§4, §7.2) change only this way. Written out as it was, it is a no-op that still addresses the Step. Allowed on any Step, at the turn's Level and in a Level rewrite (§6.8) |
| `keep` | `place` | changes nothing: says the place was read and stays right for the change, for the coverage check (§7.2). A place at the turn's Level, one op per place as for `step_text`. A turn whose ops change nothing (only `keep`s and `step_text`s written out word for word, `chat_edits.written_ops` empty) changes nothing on the page: no `data-chat-edits`, no Level state set. Not a Level rewrite op |

- **Places:** `place` is an enum of the union of every Level's Step and Sub-step places (for example `"5"` for Step 5's own text and `"5.1"` for its first Sub-step), numbered as in the Original; a `step` op's `place` an enum of the Steps. The applier refuses a place that doesn't exist at the turn's Level as the copy has it now (after a `step` op, Step 3's Sub-steps are its new ones).
- **Technique Steps change whole:** in a chat with spans, every Step in one of the Level's spans is addressed only by a `step` op or a `keep` of the Step ("3"). A `step_text` on it or on one of its Sub-steps, or a `keep` of a Sub-step, is refused (`technique_step`, hard): "step_text 3.2: Step 3 is part of a technique, so it changes only whole: rewrite Step 3 with a step op (its text and all its Sub-steps), or keep "3" if it stays right for the change." `step_text` stays for Steps outside every span and for chats without spans. A `step` op and a `step_text` or `keep` inside the same Step is `two_ops_on_one`.
- **Spare ids:** the enums carry a few spare line and Equipment ids beyond the Original's. Code assigns them to additions in order, and refuses a spare that hasn't been added yet, so "actually, remove that whisk" works later in the chat. There are 5 spare line ids and 3 spare Equipment ids.
- **New References in Step text:** a `{nN}` is declared either by an `add_line` or `add_equipment` `ref`, or, for a brand-new time, temperature or size, in `new_refs` (a duration in minutes, a temperature in °F, a size in inches, each with `min` and `max`). Most new numbers come from the number review instead (§7.6), which declares them the same way. The applier numbers them (§6.4).
- **Amounts:** the model writes measures at the Reader's current Scale; code divides by the factor (`scaling.FACTORS`) and stores 1× unrounded. The model never does Scale arithmetic. Weight lookups never run in chat.
- No `add_substep`: a Sub-step is added, dropped or moved only by rewriting its Step whole (`step`), so the page numbers that Step's Sub-steps anew (`reader`, from their order) and the other Steps keep the Original's numbering. `step_text` can add a sentence to an existing Sub-step.

### 6.4 The applier

A new module on the `edits.py` pattern (`OPERATIONS` dispatch, `apply_edit`): deep-copy the copy, run each op from a dispatch table, number the turn's new References, run the checks (§7), and return the new copy or refuse with reasons. A turn is all-or-nothing: the stored copy changes only when every op applied and no hard check failed.

**Numbering new References**, before the checks, as `revisions.py` numbers Beginner's before `check_revision` (`revision_store.numbered`): each `{nN}` that is declared (by an add op's `ref`, or in `new_refs` and passing `revision_store.valid_new_ref`) and used gets the next free `rK` after every id in the copy's `refs` and in the Version's Revisions' own References (Beginner's are numbered after Hobbyist's, so they would otherwise collide), its text is rewritten to `{rK}`, and the Reference is added to the copy's `refs` (§4), as an imported one would be: a duration, temperature or size Reference is `number_refs.number_ref`'s (target empty, fraction 0, convection 0, a temperature in °F). Anything still written `{nN}` afterwards was not declared, and `check_revision`'s `undeclared_links` (which flags every `{nN}` left in the text) then catches it. The numbered Reference is a Hobbyist-shaped Reference in the copy, so it renders at every Level (§8).

It refuses:

- an unknown id or place, or a place not at the turn's Level;
- a `{rN}` in Step text that is not in the copy's `refs`: the applier's own check (`check_revision` reports it only as `invented_links`, which is not used);
- an undeclared `{nN}` (`undeclared_links`, after numbering);
- two ops on one place or one line or Equipment item;
- an op on a dropped item (other than `restore_*`);
- a spare id not yet added;
- a `change_line` or `add_line` whose measure kinds differ from the Original line's (an added weighed item must carry a weight);
- any op on the Base pan's Equipment tile.

Every refusal is a finding that feeds the one retry (§7.5).

### 6.5 The prompt

Laid out for the cache: the system prompt (cached), then the Original Recipe block (cached), then the chat as append-only turns, with one moving cache breakpoint on the newest user turn (`ai.CACHE_CONTROL`, 5 minutes, refreshed free on each hit; no 1-hour cache). Changing Scale mid-chat costs one cache miss.

- **System prompt:** the kitchen helper's job; what it may change; how to answer (a plain question: answer, no edits; an unrelated topic: decline politely; a lack with no alternative named: explain and offer exactly 2 Options, no edits; a badly unsuited alternative: say why and offer 2 others; a workable alternative or a tapped Option: make the change, editing every line, Equipment item and Method sentence it touches and only those; when `could_mean` has more than one item and the fix differs by item, ask which, one Option per item plus "Both", or "All of them" for more than 2; keep replies short, plain, no markdown, and don't describe edits line by line); the ops; a pan only another Scale uses is answered by pointing at that Scale, never edited.
- **The Original Recipe block**, at the Reader's Level and Scale: groups with ids and the Author's substitution notes, Equipment with ids, the Base pan, a Scales line (each Scale's pan or "not offered", from the Version's stored Scales as the Scale control shows them, `recipe_view.scale_view`, so an Author's pan override is included), the Method with places, the Level's Technique spans when it has them, one a line, each tool with its job (`t1: melt chocolate over a water bath; Steps 3; relies on: saucepan (holds the simmering water), heat-proof bowl (sits over simmering water), stove (heats the water)`); the system prompt says, once and in general, that when a change alters how a technique is done a tool's job may change with it, so the edit says what the new way needs from that tool (a microwave melt needs a microwave-safe bowl, not a heat-proof one), and the placeholder table `{rN} = label (kind)` from `reader.labels_at`.
- **Each user turn:** "Recipe now" (the changes so far, as the copy renders), then the Reader's text, or "Reader tapped your option: …" for a tap.
- A turn whose edits failed is stored with a history note, so the model doesn't think a change happened that "Recipe now" doesn't show.

Improve output through this pipeline design, the model and effort, never by adding prompt rules for specific cases.

### 6.6 Streaming the reply

FastAPI decodes the growing JSON with `jiter` (`partial_mode="trailing-strings"`, installed with `anthropic`) and sends only the new words of `reply` as `text-delta`. `edits` and `options` are read when the JSON closes.

### 6.7 The id filter

Ids must never reach the Reader. A small streaming filter on the reply:

- holds back a trailing fragment that could still grow into an id (`i1` could become `i12`; an unclosed `{r`) and releases it at the end;
- removes a parenthesised id with its brackets and the space before ("the dark chocolate (i4) makes" → "the dark chocolate makes");
- replaces a bare id or `{rN}`/`{nN}` with the item's display words (the labels the page renders).

The same function runs on the stored reply and on Option labels. The raw reply is kept on the turn; removals are counted in the server log.

### 6.8 The Level rewrite call

A separate call (`kind: rewrite`), only when the Reader presses the rewrite bar. Input: the target Level's Original Method (with its placeholder table), the shared Ingredient and Equipment changes, and the before and after of the Steps at the Level where the chat's edits were made (not always Hobbyist). Output: Step ops for the target Level only, in that Level's own voice. When the Reader made Step edits at more than one Level, the source is the Level of the latest turn with Step edits. It runs the Revision checks (ticket 07: every Reference kept, none invented), adapted to the chat: `check_revision`'s `missing_links` and `invented_links` compare against the target Level's Original Method, but the expected set is that Method's References, plus the chat-added References the source Level's edited Steps use, minus those of dropped lines and Equipment, and minus those the source Level's own edits left out on purpose (in its Original Method but not its edited one: the water's amount and the glass-bowl time of a water bath swapped for the microwave); any other loss still fails; the target Level's own Beginner References still count as allowed. A failure retries once; if it fails again the rewrite is dropped, the Level shows its Original Steps with the shared changes and the bar's "Couldn't rewrite these steps. Try again." (§3.7), and the call does not count. A rewrite that passes sets the target Level's state to `rewritten` (§9.2).

## 7. Checks and the retry

### 7.1 Hard checks (refuse the turn's edits)

- Every applier refusal (§6.4).
- `revision_checks.check_revision` on each edited Step, after the new References are numbered (§6.4): `blank_text` and `undeclared_links`.
- `dropped_refs`: a Step of the turn's Level that still uses the Reference of a line or Equipment item the chat dropped, after the turn's edits: "Step 4 still uses {r15} (stand mixer), which is dropped: rewrite Step 4 with a step op, or don't drop it". One dropped in this turn counts in any Step; one dropped earlier only in a Step this turn wrote or kept, so a turn at a Level the chat hasn't rewritten (its Original Steps, with the rewrite bar, §9.2) isn't held to it. A `keep` never excuses it, and a `keep` of such a Step doesn't address it for coverage (§7.2). As a safety net the page never renders a dropped item's Reference as an empty name (`chat_page.named_removed`: the Original's name, then the copy's).

### 7.2 Soft checks (feed the retry, applied anyway if still failing; numbers go to the number review instead)

"New" means found in the edited text of a place but not in the Original text of the same place at that Level; in a Step a `step` op rewrote, not in any of that Step's texts before (`chat_checks.baselines`), so a Sub-step that only moved, with its numbers and placeholders, brings nothing new, and a placeholder written out is looked for in the Step's other texts too. `check_revision` reports every digit and number word with no baseline, so the chat runs it on both texts and keeps only the new findings.

- **A placeholder written out as its own words** (new code; `revision_checks` has no such check): a `{rN}` in the Original text of a place that is gone from the edited text while its label (from `reader.labels_at`, the words the page would render) now appears in that text outside any placeholder, as in "combine the {r7} and the butter" ({r8}, the butter, written out). A time rewritten as digits ("Bake 30–34 minutes") is caught by the next check.
- New `stray_digits` or `number_words` (`revision_checks`). These never cause the retry: they go to the number review (§7.6), and a number it judges not an amount is not found again at its place. A number it judges an ingredient's amount ("beat in 2 eggs") adds `ingredient_amounts`, which does cause the retry.
- **Stale words**, aimed by the turn's ops: after a `change_line` or `drop_line`, the old item's words outside placeholders in that Level's Steps ("chocolate-coconut oil mixture"). And on Technique spans: in each affected span (as for coverage, below), a tool it relies on (its `tool`; the job isn't read) that is gone (named by an Equipment item the chat has dropped, this turn or earlier, and by no item still in use; never from the Reader's words, which as often name the replacement or a tool found again) still written outside placeholders in any text of the span's Steps (each Step's own text and every Sub-step it has after the turn), in any case, with or without a hyphen, singular or plural ("step 3.4: still says “stove”, which this change no longer uses"). "Pot or saucepan" and "sieve/sifter" count as two tools each. A tool the text sets aside is not stale (`chat_checks.set_aside`, by the words around it, not by recipe), read on the tool's own phrase: right before it, with only its determiners and adjectives between ("a", "the", "your", "any", "fine-mesh", "large"...; or another tool set aside with it: "no pot or water", "no pot of water"), a word says it is absent, replaced or compared ("without", "instead of", "rather than", "in place of", "replaces", "stands in for", "skip", "missing", "forget" but not "don't forget", "no", "no need for", "no call for", "saves you from using"; a replacement may take one way of doing it between: "instead of using a double boiler", "rather than pushing it through a sieve", "instead of reaching for the sieve"; a bare "than" only with one: "longer than with a mixer", while "wider than the saucepan" uses it; "like" and "than" otherwise only before a way of doing it: "just like sifting"; the imperative "replace" puts a thing back: "Replace the saucepan's lid"), or having, needing or using it is negated with nothing after it in its clause but filler ("don't have a sieve", "you don't need a sieve for this recipe", "don't need to sift the flour"; "don't use the sieve yet", "for the sugar", "until Step 5", "on high heat" say how or when it's used), or right after it the words say it isn't needed or essential ("the sieve isn't needed"), what it would do in a comparison ("the job a sifter would do", "the way a sieve would") or its job done ("doing the sieve's job"). Anything else between keeps it used: "without stirring over the saucepan", "no lumps in the sieve", "looks like syrup in the saucepan", "no longer than {r10} over the pot" (a placeholder reads as a word), and "then the sieve would do the rest" (the tool doing the work). A bare negation doesn't count ("don't let the bowl touch the water" is still the old way's instruction). The chat eval's leftover check reads the same helper.
- **Lost References** (`lost_refs`): a `step` op that lost a Reference the Step had, now nowhere in the Level's Method (another Reference to the same line counts as it), when it is an ingredient's or group's whose line is still in the recipe, or when the Step had Sub-steps and every Reference they held (whose line or item is still in the recipe) is lost: "Step 3 lost {r8} (cold-pressed coconut oil): keep it, or drop what it belongs to". A time, temperature, fixed amount or tool that served only the way of doing it the turn replaced may go (the water of a water bath swapped for the microwave), and so may one whose line or Equipment item the chat dropped; a Step cut to no Sub-steps that loses nothing the Reader buys is fine. It feeds the retry like the other soft findings.
- **Coverage:** a Technique span is affected when the answer names it in `techniques`, or when one of its Steps really changes in this turn (an op that changes its words; a `keep` or a Step written out word for word is no change). Every Step of each affected span needs a `step` op (one that writes it out as it was counts too) or a `keep` of the Step (`chat_checks.ADDRESS_OPS`); a `keep` of a Step that still uses a dropped line's or item's Reference doesn't count (§7.1 `dropped_refs`). A Step the turn edits outside every span asks nothing more, and a turn that names no span and changes no span's Step (or a Version without spans) has no coverage requirement. Each Step missed is named: "Step 5 wasn't addressed: rewrite it whole with a step op, or keep it if it stays right for the change". Like the other soft findings it feeds the retry and is applied anyway after it.
- Not used: `missing_links`, `invented_links`, `long_sentences`, `banned_words`, `microwave_outside_tip`.

### 7.3 Not checked

- `could_mean` is only logged.
- A tap that returns no edits gets no check; it is logged.
- No safety or doneness check in v1. Turns that rewrote a Sub-step holding a temperature or a warning are logged for review.

### 7.4 Order

Reply streams; `text-end`; "Updating the recipe…"; Pydantic shape; applier; checks; on any `stray_digits` or `number_words`, the number review and the checks again (§7.6); on any hard finding or other soft finding, the one retry, its answer through the same number review; apply the better answer (§7.5) and send `data-chat-edits`, or, when both failed hard, send `data-edits-failed`; `data-chat-state` (anonymous); `finish`.

### 7.5 The retry

One retry, edits only, only for a hard finding or a soft finding other than the numbers ones (`ingredient_amounts` included, §7.6): a call with the `{edits}` schema, given the streamed reply, the failed edits and the findings except the numbers ones (one line each, `- coverage: Step 5 wasn't addressed: rewrite it whole with a step op, or keep it if it stays right for the change`), and checked against the Technique spans the first answer named. The streamed reply stays; it is never unsaid. The retry is an uncounted `chat_calls` row with `parent` set; a retry that fails to answer, or answers JSON not in the `{edits}` form, ends that row `failed` and counts as no retry (the turn's `findings.retried` still says it was asked). If both answers pass the hard checks, the one with fewer soft findings is applied (the first on a tie), as `revisions.write_revision` keeps the better of two; if only one passes, that one is applied. If the retry still fails a hard check, nothing is applied, the call is not counted, the panel shows "I couldn't make that change to the recipe." with Try again, and the turn is stored with its note (§6.5).

### 7.6 The number review

A number the answer wrote plainly in a Step ("in 20-30 second bursts") is code's to fix, not a reason to ask the whole answer again: Processing's review already does this for imports, and the chat reuses its numbers part (`number_refs`: the NUMBERS LEFT PLAIN wording, the per-number schema, `number_ref`'s units and the exact-match slots, `slot_span` and `fill_all`; `parse_split`'s review uses the same slots, so several fixes in one Step hold there too).

- **When:** after an answer (the first or the retry) is applied and checked, if it has new `stray_digits` or `number_words`. Each number in digits (a range "20-30", "20 to 30" is one) or number words that is new at its place is asked about, nothing else; the same number written twice ("30 seconds, stir, then 30 seconds more") is asked about twice (`2. step 3.2: “30” (the second)`).
- **The call:** the chat's model at low effort through the same client (`ChatAI.stream`), system `chat_numbers.REVIEW_SYSTEM`, max 2,000 tokens. It reads only the flagged places' Step text as the answer wrote it, the numbers (`1. step 3.2: “20-30”`) and the time, temperature and size References on the page that may be reused (`{r11} = 95–115°F (35–46°C) (temperature)`). Per number: `is_amount`, `kind` (duration, temperature or size, or `ingredient_amount` for an amount of an ingredient: "beat in 2 eggs", "add 2 tbsp more water"), `min`, `max`, `unit` (min or sec, F or C, inch), `existing` (an enum of those References' ids, or empty) and `fixed_text` (the Step's text with `{new}` in place of the number's words). A placeholder renders with its unit ("30 seconds"), so the prompt asks for a slot that takes the number and its unit words together ("in {new} bursts" for "in 30-second bursts") and rephrases nothing. Like the retry it is an uncounted `chat_calls` row with `parent` set, so its cost is recorded.
- **Applied by code:** an amount with `existing` set becomes that `{rK}` only when the Reference's kind, `min` and `max` at the copy's Scale are the number's (converted by `number_ref`; a °C value also matches the °C the page writes for it); otherwise, and for any other amount, it becomes a new `{nN}` declared in `new_refs` (converted by `number_ref`: seconds and hours to minutes, °C to °F) and numbered with the turn's own (§6.4). Each fix is made only when `fixed_text` is the Step's text as the answer wrote it, exactly, with one slot holding the number's words (`slot_span`), no unit word right after the slot ("{new} seconds", "{new}-second", `unit_follows`: the placeholder renders its own unit), and no overlap with another fix in that place; the fixes of a place are all matched against the text as written and made together, right to left (`fill_all`), so "Bake at 180°C for 20 minutes." gets both. Otherwise the text stays as written. A number judged not an amount ("50% power", "in 3 batches", "fold 10 times") stays as text and is not found again at its place. A number judged an ingredient's amount isn't placed: it stays as written and becomes an `ingredient_amounts` finding (§7.2). The kind is read first: `kind: ingredient_amount` with `is_amount: false` ("beat in 2 eggs" judged so) is still an ingredient's amount, never words. Then the checks run again; if the fixed edits fail a hard check, the answer's own edits are kept.
- **A retry only for ingredient amounts:** what else the review leaves (a fix that didn't match, a slot without its unit, a value it can't store, a failed or unparseable call) is kept as written, logged in the turn's `findings.numbers` (`asked`, `failed`, `placed`, `words`, `kept`, `amounts`) and still counted as a soft finding when choosing the better answer, but it never causes the retry. An `ingredient_amounts` finding does, as before the number review: the chat writes ingredient amounts through their lines. A turn makes at most four calls: the answer, its number review, the retry, the retry's number review.

## 8. Marks and the word diff

- In the API, never in the browser: one implementation for the web page, the server render and a later app.
- For each Step and Sub-step shown, resolve the Original's and the copy's text with `reader.labels_at` and `reader.parts`, then diff the two Part lists. In a Step whose Sub-steps a `step` op added, dropped or moved, each of the copy's texts is diffed against the Step's text before that it matches (`chat_page._match`: the same words anywhere in the Step first, then the one it keeps the most of its words from, in order, when that is at least half of them and clearly more than the same place's, else the one at the same place when it keeps at least a quarter of its words, else none and it is marked whole: a brand-new Sub-step shares a few small words with any), so a Sub-step that only moved shows no marks with stdlib `difflib.SequenceMatcher(autojunk=False)`. Words are tokens; each Reference is one atom compared by kind and label. Placeholder text alone is not enough: a swap leaves `{r8}` unchanged while its label changes.
- Each inserted or replaced Part gets `changed: true`. A Part list with no surviving word is marked whole.
- Lines and Equipment take their state from the ops (Added, Changed, Removed), not a diff; a changed line's words are diffed the same way.
- A Reference Part whose line or Equipment item the copy drops renders with its Original label and gets `removed: true` instead of `changed` (§3.5).
- The diff is always Original against the copy, never against the previous turn, so a change undone later ("I found my sieve", `restore_*`) simply loses its sage.
- At a rewritten Level, the diff runs against that Level's own Original (the Revision at the chat's Version, from `recipe_versions.content`).

## 9. Scaling, Levels and the Base pan

### 9.1 Scales

- "With my changes" computes every Scale it shows from the copy, 1× included, each time it is loaded: the page reads every amount, duration and temperature from the Scale (`scale.measures`, `scale.references`), so the stored 1× Scale would show the Original's values for changed lines and times. Scales of the copy are computed, never stored.
- Pan, availability, the yield's pan and the Untested-scale warning come from the Version's stored Scale, since the chat never changes the Base pan. The stored Scale is rebuilt from `recipe_versions.content` by `versions._scale` and `_overrides` (to be made public, or a new Version loader); `versions.version_view` is the Admin area's view (it needs a `PhotoStore` and returns view dicts). The chat page takes its title, photo, Levels and Revisions from the Version's content too, not from `reader.reader_recipe` or `written_levels`, which read the live content.
- An Author's override (bake time, oven temperature) applies only where the chat left that value unchanged (ticket 07). A time or temperature changed by `change_time` is used as written at every Scale. This needs a new step around `scaling.scale_recipe`, which cannot do it today: it finds the bake time and oven temperatures (`bake_refs`, `oven_refs`) from the Method and Reference values it is given and applies the overrides to every Reference that matches. So the chat's version must (a) take `bake_refs` and `oven_refs` from the Version's Original Hobbyist Method and References, not the copy's (a chat `step_text` at Hobbyist could otherwise change which Reference counts as the bake time), and (b) skip both overrides for every Reference in the copy's `changed_times` (§4), for example by passing an exclusion set into `scale_recipe`.

### 9.2 Levels

- Ingredient and Equipment changes are shared by every Level. Step changes belong to one Level.
- A Level with no rewrite shows its Original Steps with the shared changes, which reach the Steps through References (a swapped ingredient's name and amount, in sage), plus the rewrite bar (§3.7).
- Each Level has one state, stored in `level_states` (§4): `none` (no Step edits of its own), `own_edits` (the Reader chatted at this Level and a turn made Step edits here), `rewritten` (a Level rewrite, §6.8) or `stale`.
- A turn with Step edits sets its own Level to `own_edits`. A rewrite sets the target Level to `rewritten`.
- A rewrite is kept, so switching back is free, until it goes stale: a later Step edit at another Level (ticket 07), or a later `drop_line` or `drop_equipment` (a rewritten Level may still use the dropped item's Reference), turns every `rewritten` Level `stale`. An `own_edits` Level does not go stale. A stale Level shows its Original Steps with the shared changes and the rewrite bar again. Nothing is rewritten automatically.
- The rewrite bar (§3.7) shows only at `none` and `stale`.
- References reach every Level the same way: the page builder renders each Level's Steps with the copy's `refs` (chat-changed values and chat-added References alike) as the recipe's References, and passes a Beginner Revision's own References as `added` as today. Without that, `reader.parts` would show a chat-added Reference at Hobbyist as its raw `{rN}` text.
- A rewrite counts toward both limits.

### 9.3 The Base pan

- The Base pan's Equipment tile never gets a Chat edit.
- When a Scale already uses the pan the Reader has ("I only have a 9×13 pan" and 2× bakes in a 9×13), the reply says so and the panel shows "Switch to 2×" (§3.3): a page control, not an Option, no AI call, not counted. The page then shows the stored 2× pan, yield and warning.
- A pan no Scale uses (a 9-inch round), or "a 9×13 but the normal amount", gets an explanation and no edit.

## 10. Limits

### 10.1 The numbers

- **15 AI calls a day** per account (signed in) or per IP (anonymous), never both. A day is a rolling 24 hours, as the Demo and Waitlist count.
- **10 per chat.** Start over gives a new chat with 10 more, still within 15 a day.
- Every AI call the Reader starts counts: a message, an Option tap, a Level rewrite.
- **The Admin is exempt** from both limits (as `allowance.py` exempts them).
- **Turnstile** on each chat's first message, signed in or not (`demo.TurnstileVerifier.verify(token, remote_ip)`; any network failure counts as not passed). For a signed-in person, Start over makes a new chat, so its first message needs Turnstile again (the round's draft for ticket 10, question 6). Not on later messages or after a reload.
- **No app-level daily spend cap.** Chat shares Processing's OpenRouter key with no limit of its own, so prepaid credits are the only stop.

### 10.2 Counting

In the Demo's order (`demo._counted`: check the cap, verify Turnstile, then count, re-checking), so no database lock is held across a network call:

1. Check the kill switch and the day and chat counts (a refusal counts nothing).
2. On a first message, verify Turnstile in a thread (`verify` is a blocking `httpx2` call with a 10 s timeout; in the async route it would block the event loop).
3. Under `pg_advisory_xact_lock(hashtext(...))` on the account or `client_key`, as `allowance.use_a_run` does: check the kill switch, the one-call-in-flight rule (409, stuck rows ignored), the day and chat counts again; for a signed-in first message with no open chat, insert the `recipe_chats` row (its id is the `chat_key`); then insert the `chat_calls` row with `outcome = running`, `counted = true`. The call starts after the commit.

An open signed-in chat whose first call failed has its `recipe_chats` row but no turn: `GET .../chat` answers 404 as for no chat, and the next message reuses the row (no new row, the unique index allows only one open chat).

### 10.3 What counts

- A Reader action counts once, when its call starts. A Reader who leaves mid-reply (`outcome = aborted`) still used it; its cost is null, with the output tokens so far.
- Free (the row's `counted` is set false when the call ends): server errors, AI errors (`AIError`, `max_tokens` stop), 402 and 429 from OpenRouter, and a turn whose edits failed hard after the retry. A deploy or crash that cuts the stream never lets the call end, so the startup sweep (§4) marks its row `interrupted` and uncounted. Try again needs no special case: it is a new call, counted like any other and checked against the limits, and the failed one simply didn't count (the round's draft for ticket 10, question 5).
- Retries (§7.5, §6.8) are their own uncounted rows with `parent` set.
- One call in flight per chat: a second gets 409, ignoring stuck rows (§4). The composer and Options are disabled while a reply streams. The copy write also checks `recipe_chats.revision`.

### 10.4 OpenRouter's limits

- **402 (out of credits, `ai.AIBudgetReached`):** the panel shows "Recipe chat is resting for now. Try again later." Not counted. Before the stream it is a JSON 503 (§5.5); during it, an `error` part. The server remembers it in memory for 5 minutes and answers the 503 at once meanwhile. This is every 402 except OpenRouter's in-flight hold, next.
- **402 from the in-flight hold (`ai.is_in_flight_budget`):** OpenRouter holds each running request's estimated cost (input plus up to `max_tokens`) against the balance, and a request that doesn't fit beside the ones already running gets a 402 even with credits left. Its `error.metadata.limit_source` is "openrouter_in_flight_budget" (or, with no `limit_source`, its `reason` is "in_flight_budget_exhausted"); the code branches on `limit_source`, never the message text. It is transient: retried like a 429 (after its `retry-after`, capped at 30 s, only before the first text), and once the retries run out it is "The chat is busy. Try again in a minute." (`AIRateLimited`). Not counted, never remembered as resting, no Admin email. A 402 whose `limit_source` is "openrouter_credits" or "openrouter_key_limit", or that has no usable metadata, is the out-of-credits case above.
- **The Admin's email:** at most one Resend email a day from any 402 (chat, Processing or the Demo), sent in the background through `notify`'s `ResendNotifier`, with the Admin's address read from the database (as `notify.announcement`'s query does, so no address is configured). All of it is new: `Announcements` has only `published()`, so it needs an out-of-credits method (for example `Announcements.out_of_credits()`), the Admin-address query pulled out of `announcement()` (which is tied to a `recipe_id`), a once-a-day guard, and a call from each place that catches `AIBudgetReached` (Processing's stages, the Demo, chat). The once-a-day state is a Postgres row holding the last sent time (§4), updated with a conditional write (only when the last send is more than 24 hours old) so two processes can't both send. The email is the only alert.
- **429 (provider rate limit):** retried first (§6.1); once the retries run out, "The chat is busy. Try again in a minute." Not counted. New OpenRouter accounts are limited to 20 requests a minute on Sonnet 5.5.
- **Logs:** each failed call logs its status, error types, and from `error.metadata` its `limit_source`, `reason` and `provider_code` when sent, plus whether OpenRouter's own `X-RateLimit-*` headers came with it, so a 429 or 402 shows who sent it (OpenRouter, the key's limit, the in-flight hold, or the upstream provider). Never the request or its headers (they hold the key).

### 10.5 Deploys

A deploy waits for running chat calls as it waits for Publishing stages: `stage_check` (`stage_check.main`) also counts `chat_calls` rows with `outcome = running` that are not stuck (§4: started within about the last 2 minutes), under `ops/restart.sh`'s 180 s ceiling. A reply a deploy still cuts (`docker rm -f` after the ceiling) is marked `interrupted` and uncounted by the next process's startup sweep (§4), so trying again is free.

### 10.6 The kill switch

A toggle in the Admin area, stored in a one-row settings table (§4) and read on every chat request. Chat is also on only when its configuration (the signing key, Turnstile keys) is set, as the Demo is. When off, `GET .../chat/config` answers `available: false` and the panel is hidden: no corner button, no peek bar. The routes refuse new calls. Chat shows on every published Recipe for everyone, the Recipe's own Author included.

## 11. Safety and privacy

- Reader messages are at most 500 characters, checked in code. Nothing else is added for prompt injection: the strict schema with enum ids, the code checks, the limits and `max_tokens` bound it, the reply is shown only to its writer, and shared links show the Original. Injection probes join the live eval (§14.2).
- Nobody sees chats in the app, not Authors and not the Admin. The Admin debugs through OpenRouter's logs and the `chat_turns` rows.
- Facts for the privacy page (the page itself is owned by the parked app-and-website work, ticket 16); no consent checkbox, and no notice in the panel:
  - Chats go to OpenRouter and Anthropic and stay in OpenRouter's logs, anonymous ones too.
  - Signed-in chats are stored in the database. When the account is deleted they are kept, unlinked from it.
  - IP addresses, as an HMAC, are used for the daily limit. Anonymous call rows hold no content and are deleted after 30 days.
  - The bot check is Cloudflare Turnstile.

## 12. Operations

- The deleting of anonymous `chat_calls` rows older than 30 days runs at startup, beside the interrupted sweep below. Deploys run on every push to main, so it runs often enough.
- At startup, `chat_calls` rows still `running` are marked `interrupted` and uncounted (§4), beside `processing.interrupt_unfinished()`; a database that doesn't answer is logged, not fatal, as there.
- The signing key is a new Parameter Store parameter per environment, `/recipes/<env>/CHAT_SIGNING_KEY`, written from `.env` like the others (never printed).
- **Version backfill**, once, before chat ships: a Recipe published before Versions existed (2026-12-07; the table had no backfill and only a Publish writes one) and not republished since has no `recipe_versions` row (`share.sitemap_entries` already allows for this). A one-off backfill saves a Version for each from LIVE through `publish.snapshot`, with `published_at` set to the Recipe's `first_published_at`, so no Republish bar appears. A Version is never saved lazily at chat start, which would date it to the chat and show the Republish bar wrongly.
- New Python dependencies: none beyond `anthropic` (which brings `jiter`). New web dependencies: `ai` and `@ai-sdk/react`, pinned exactly.
- The server log counts: replies with ids removed, soft findings applied anyway, turns that rewrote a Sub-step with a temperature or warning, taps with no edits.

## 13. Costs

Measured on the brownie with Sonnet 5.5 low (ticket 06):

- A typed message about $0.001 to $0.013 (the first one writes the cache); a tap that edits about $0.005 to $0.023; a Level rewrite about $0.008.
- The 9-call charting chat: about $0.036.
- At most about $0.35 a day per account or IP (15 calls).
- The number review (§7.6): only on a turn whose answer wrote a number plainly, a short uncached call at low effort; recorded as its own uncounted `chat_calls` row and included in the eval's per-tap seconds and cost.
- First word 0.7 to 0.9 s after a typed message (about 0.4 s more with `could_mean`); after a tap that edits, typically 6.5 s, up to 15 s.
- Shared prepaid OpenRouter key; the 402 email is the only alert. A heavy chat day can leave Processing failing until credits are added.
- The Technique pass (§4): one Sonnet 5.5 call at low effort per Level whose Method changed at a Publish (or per Version the backfill or a chat labels), about $0.009 each with a median of about 3.8 s (measured by the technique eval over 5 recipes x 2 runs); a Publish that changes no Method costs nothing. The `techniques` field adds a few output tokens to an editing turn, the `keep`s and Sub-steps written out for coverage a few dozen more, and the Techniques lines with their jobs a few hundred cached input tokens.

This row joins spec-v1 §15.

## 14. Tests

### 14.1 In CI, with fakes

On the `api/tests/fakes.py` pattern, with a fake `AsyncAnthropic` stream. Run only the tests relevant to a change; the full suite is CI's.

- **Applier:** each op and each refusal on the brownie fixture; spare ids; `restore_*`; measure kinds; Base pan refusal; places not at the Level; the `step` op dropping, adding and reordering Sub-steps with a new `{nN}` in a new one, and the places after it; `step_text` and Sub-step `keep`s refused inside a Technique's Step.
- **Checks:** each hard and soft finding; the edits-only retry; a second hard failure stores the note and applies nothing; coverage with and without spans and its retry message; a gone tool left in an affected span; the number review (a new Reference at the next free id, a reused one and one whose value differs, a number left as words, an ingredient's amount that gets the retry, two numbers in one Step, the same number twice, a slot without its unit, a fix that does not match, a failed review: none of those but the ingredient's amount retries; a retry's numbers reviewed too) and its shared `number_refs` (exact-match slots filled right to left, the unit after a slot, units); a turn of only `keep`s and word-for-word Steps landing no edits; a span affected by a changed Step; coverage by whole Step; numbers and placeholders that only moved in a reordered Step finding nothing, and the number review fixing a new Sub-step of a `step` op; a tool set aside ("without a sieve", "a sifter would do") not stale while one still used is; a `step` op losing an ingredient still in the recipe, or every Reference of its Sub-steps, found, and the microwave's dropped water Sub-steps not; a `step` op's copied numbering taken off. **Rewrite:** References the source Level left out on purpose not expected at the target, any other loss still failing. **Page:** a reordered Step's marks and numbering, a placeholder moved to another Sub-step, a brand-new Sub-step at an old place marked whole, a whole-Step copy through storage and the signed blob, a Level rewrite after a whole-Step edit.
- **Technique spans** (`test_techniques.py`): the pass's schema and input; its answer checked (places made whole Steps, unknown ones dropped, deduped, tools deduped by name with their jobs, document order); spans of an older shape labelled again; a failed pass storing nothing and never failing a Publish; spans read only for the Method they were labelled from; reuse by Method hash; the backfill's list.
- **Diff and marks:** the resolved-parts diff (`[Whisk] the «flour» […]`, `Bake [«18–22 minutes»]`, a swapped `«butter»`); whole-line marks; undo loses the sage; rewritten-Level diffs against its own Revision.
- **Scaling:** amounts written at 2× stored at 1×; every Scale, 1× included, computed from the copy; overrides only on unchanged values, with the bake and oven References found from the Original; `change_time` at every Scale; a chat-added Reference renders at every Level.
- **Stream contract:** AI SDK part order for a message, a tap and a rewrite, against the pinned `ai`; `: ping` comments skipped by `parseJsonEventStream`; `data-switch-scale`, `data-edits-failed`, `data-chat-state` on turns with and without edits; corrected counts in `message-metadata`; JSON errors before the stream; `error` parts during it; a 429 retried before the first `text-delta` and not after.
- **Startup sweep:** `running` rows become `interrupted` and uncounted; stuck rows ignored by the 409 and `stage_check`.
- **Id filter:** ids split across deltas; parenthesised ids; `{rN}` replaced by labels; Option labels.
- **Limits under concurrency**, against Postgres: two tabs at the 15th call; 409 on a second call in flight; what counts and what doesn't; rolling window; Admin exempt; account or IP, not both.
- **Signed blob:** tampered, expired, replayed (the count still comes from `chat_calls`).
- **`optional_author`:** no header, bad token, refused token.
- **Routes:** `chat/config` for anonymous, signed-in and Admin callers and with chat off; `chat_expired` on an expired key, while `chat/page` still renders the blob; a tap on an older or other Option refused; GET 404 for a chat whose first call failed, and the next message reusing its row.
- **`switch_scale`:** the part sent only for an offered Scale other than the current one.
- **Level states:** `own_edits` on a Step edit; `rewritten` after a rewrite; `stale` after a Step edit at another Level or a `drop_line` or `drop_equipment`; the bar only at `none` and `stale`; a dropped item's Reference marked `removed` at an unrewritten Level.
- **Out-of-credits email:** at most one a day across two processes.
- **Version backfill:** a Version saved from LIVE with `published_at` = `first_published_at`, and no Republish bar.
- **Web:** the panel with a mocked transport (every state in §3.3, including interrupted, expired and refused); Try again through `regenerate()`; chips built from the Recipe; the toggle; the bars; timer key suffix; the server render unchanged for anonymous Readers.

### 14.2 The live eval, by hand

Like the Expert eval (`api/evals/expert_eval.py`), run by hand and never in CI: the prototype's probes against the real model, with outputs saved per prompt version. Probes: no sieve, "I don't have chocolate" (which one?), butter for coconut oil (stale words), only a 9×13, ketchup for date syrup (refused), a movie question (declined), a day-ahead question (no edits), and prompt-injection attempts.

## 15. Out of scope

- Separate Reader accounts or open sign-up: a signed-in person is an Author account made as today.
- Showing chats to Authors or the Admin in the app.
- New Scales, pans outside the three Scales, or changing Scaling's stored amounts.
- Sharing a chat-edited Recipe by link: shared links show the Original.
- Chat on the Demo, in the Kitchen, or for an Author editing their own Recipe.
- "Apply my changes to the updated recipe" after a Republish: a chat stays on its Version.
- The iOS app: all chat logic stays in the API, so a later app can use it.
- Options that carry their own edits (a tap with no call): the grammar was too large.

## 16. Where the code goes

Existing code this builds on: `reader.py` (`recipe_page`, `labels_at`, `parts`, `shown_kinds`, `line_amount`), `versions.py` (`_scale` and `_overrides`, to be made public), `revision_store.py` (`numbered`, `valid_new_ref`), `replies.py` (`ReaderRecipe`, extended for the chat page), `publish.py` (`snapshot`), `scaling.py`, `recipe_view.py`, `edits.py`, `revision_checks.py`, `ai.py`, `auth.py`, `allowance.py`, `demo.py`, `rate_limit.py`, `notify.py`, `stage_check.py`, `working_copy.py`; on the web, `RecipePage.tsx` (`Ingredients`, `StepText`, the Method's `timerKey`), `Timers.tsx`, `account.ts`. Also update `rate_limit.py`'s docstring, which still describes the old chat plan (30 messages per IP a day with `Limit`, and a spend cap): chat's limits are counted in Postgres (§10), not with `rate_limit.Limit`. New code is free to be split as the implementer sees fit; the throwaway prototypes (`prototype-chat-panel`, `prototype-sage-marks` branches, `.scratch/recipe-chat/prototypes/chat-pipeline/`) are references, never copied in as they are.

## Sources

The planning record is in the project folder at `.scratch/recipe-chat/`, outside this repo:

- `map.md`: the standing decisions and out-of-scope list.
- `round-2026-12-12.md`: the 49 decisions of the round (with evidence in `round-2026-12-12-drafts.md`).
- `issues/01` to `issues/15`: one file per decision, with answers. `research/` holds the findings behind them.
- `prototypes/chat-pipeline/`: the pipeline prototype (`chat.py`, `probe.py`, `runs/`).
- The Claude Design canvas, page "Recipe chat": boards ChatLaptop, ChatPhonePeek, ChatPhoneSheet, ChatStates, ChatPageBars and ChatPanel, which carry the user's design changes.
- Branches `prototype-chat-panel` (e911f72) and `prototype-sage-marks` (75aeaeb), never merged.

## 17. Decided after review (2026-12-12)

These 19 points were left open by the planning sources and put to the user with a recommendation each; the user accepted all of them ("agree"). Each is now in the body:

1. How the server knows to send `data-switch-scale`: the `switch_scale` schema field (§6.2, §5.3, §3.3).
2. Suggestion chips: built in code from the Recipe, no AI call (§3.3).
3. Spare ids: 5 lines and 3 Equipment (§6.3).
4. Kill switch: a one-row settings table, an Admin-area toggle, panel hidden while off (§4, §10.6, §3.1, §5.2).
5. Signing key name: `/recipes/<env>/CHAT_SIGNING_KEY` (§5.4, §12).
6. Deleting anonymous `chat_calls` rows: at startup (§4, §12).
7. "The reply was interrupted." with Try again; no counter for the Admin (§3.3, §5.2).
8. Width thresholds: the corner card from 1024 px up (the docked panel above 1180 px and the edge tab were replaced by it); the bottom sheet under 1024 px (§3.1).
9. "Ask about the recipe" everywhere (§3.1, §3.2).
10. Published Recipes with no Version: a one-off backfill (§4, §12, §14.1).
11. Out-of-credits email state: a Postgres row (§4, §10.4, §14.1).
12. `GET .../chat/config` for everyone (§5.2, §3.1, §3.3, §10.6).
13. Try again is `regenerate()`; failed turns kept with their note (§3.3).
14. Per-Level state of Step edits: `level_states` (§4, §9.2, §3.7, §6.8, §5.2, §5.4, §14.1).
15. A dropped item's Reference in a Step: Original label struck through, `removed` Part (§3.5, §5.2, §8).
16. Expired anonymous chat key: 400 `chat_expired`, read-only log, `chat/page` still renders (§5.4, §5.5, §3.3).
17. A 401 or 403 after hydration: Original page, `detail` in the panel (§5.1, §3.3).
18. Only the latest reply's untapped Options are tappable (§3.3, §5.4, §5.5).
19. An open chat whose first call failed: GET 404, next message reuses the row (§10.2, §5.2).
