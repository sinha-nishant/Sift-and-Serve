# design-sync notes (Recipes web)

Shape: package. The library is `web/src`, exported through the curated `.design-sync/entry.tsx`
(views, parts, button and surface classes, `RecipesRouter`, `DialogFrame`, `samples`).
Left out on purpose: pages (`*Page`), `App`, `Turnstile` and `Noindex` (they fetch, check
sign-in or touch `document.head`); `SiteHeader` (reads the session and mounts the tour: its
prop-driven `SiteHeaderView` is in); `Tour`, `TourOffer` and `TourOfferCard` (read and write the
tour's place in storage, run React Joyride: `TourOfferCardView`, `TourCard` and `EndButton`, as
`TourEndButton`, are in); `PhotoStep`, `ProcessingAllowance` (fetch: their views are in).
Extractions made for this: `SiteHeaderView` (SiteChrome.tsx) and `TourOfferCardView`
(tour/Tour.tsx); `AccountMenu`, `TourCard`, `EndButton`, `UnpublishedStep` and `ArchivedStep` are
exported for it.

Previews that can't show every state:
- `AccountMenu` is closed only: Headless UI's Menu opens only from its button, and AccountMenu
  passes no `static`/`__demoMode`, so there is no open state to mount from outside.
- `PublishDialog` has publishing and live (first publish, changes, no photo); a refused Publish
  closes it (the Publish step's `Refused` preview shows that), and "Couldn't copy" needs a click.
- `CropDialog` has cropping and no-preview; "Loading the photo…" lasts only while it decodes.
- `ThemeToggle` follows the page's own theme.
- Turnstile: `JoinView` and `DemoView` previews call `samples.stubTurnstile()` at module level, which
  sets `window.turnstile` to a stand-in drawing a passed check. Without it the real script loads
  and shows Cloudflare's "Invalid sitekey" box plus "The check that you're not a bot failed."; with
  Cloudflare's test keys (`1x000…AA`) `package-capture.mjs` times out (`page.goto` 20 s).

## How the build works
- Re-sync order: run `./.design-sync/build.sh` FIRST (the driver does not run `buildCmd`; a stale
  `web/dist` ships the old CSS, e.g. the Dec 10 rename showed a black logo tile until rebuilt), then
  `node .ds-sync/resync.mjs --config .design-sync/config.json --node-modules web/node_modules
  --entry .design-sync/entry.tsx --out ./ds-bundle --remote .design-sync/.cache/remote-sync.json`.
  Without `--entry` the build fails looking for `web/node_modules/recipes-web/package.json`.
- Grades key on the preview `.tsx` and config, not on `web/src`: a restyle of a component (the
  header, the logo) reports 0 changed. Look at the screenshots of the components the diff touched.
- `build.sh` (config `buildCmd`): `npm --prefix web run build`, copies the hashed Tailwind CSS to
  `.cache/web.css` (`cssEntry`), emits `.d.ts` via `tsconfig.json`, then typechecks the previews and
  `samples.ts` via `tsconfig.previews.json` (so a prop change fails the build, not a preview).
- `tsconfig.json` maps `react-router` to `web/node_modules` (TS2307 otherwise).
- Provider is `RecipesRouter` (a MemoryRouter). Its own card is excluded
  (`componentSrcMap: {RecipesRouter: null}`): rendering it inside the provider nests routers.
- Groups come from `docsMap` stubs in `groups/` (Reader, Admin screens, Admin, Site chrome,
  Tour, Basics). The group slug must not be "admin-parts": the converter already groups the four
  `admin/` files as `admin`.
- Screen-sized components use `cardMode: column` (GRID_OVERFLOW otherwise).
- Dialogs: Headless UI portals `CropDialog`/`PublishDialog` to <body>, fixed to the viewport.
  `DialogFrame` (entry.tsx, excluded from cards like RecipesRouter) renders them inside a
  transformed box, so they stay in their cell. A Dialog ignores `Portal.Group` (it forces the
  root portal) and portals into the element with id `headlessui-portal-root`, looked up once as
  it mounts; so while its children render, the frame's own root (a div in the box) carries that
  id, and after each commit gives it back to whichever element had it. Checked in jsdom: every
  dialog variant on one page lands in its own frame, including one that mounts later. The
  previews pass `inline` (forwarded as Headless UI's `__demoMode`): without it an open Dialog
  locks `<html>` scrolling, makes the rest of the page inert and traps focus, which DialogFrame
  can't stop from outside. `PublishDialog` also skips its own focus move when `inline`. Both
  tsconfigs still map `@headlessui/react` to `web/node_modules`, so there is one copy.
- Previews import only `recipes-web`, `react` and `../samples`: any other package (react-router
  included) would be a second copy, outside RecipesRouter's context.
- Fixed-position pieces (`TourOfferCardView`) sit in a `transform: translateZ(0)` box in their
  preview so they stay in the cell.
- A card lists its states in alphabetical order of their export names (Dec 11): name the main
  state so it sorts first. RecipeView's are `Brownies`/`BrowniesFailed` so the full Recipe, with
  its Expertise Levels and Method, comes before the empty `Loading`/`Missing` pages.
- `RunView` (Dec 17, DemoPage.tsx): the Demo's run below its form. Its preview has `AllDone`
  (sorts first) and `MidRun`. The rewriting state (editor kept, one "being written" line) can't be
  mounted from props: the editor shows only after the run has once finished, which a fresh mount
  hasn't seen. The "Demo run states" canvas draws it (slug d665de90-e293-4821-b8e9-15a22faac40e).
- Previews use `samples.ts`, built on `web/src/admin/testDraft` and `web/src/reader/testRecipe`.
- Step timers (Dec 11): `TimerPill` and `TimerBar` read the timers saved in localStorage
  (`recipes-timers`). Each preview file calls `saveTimers(...)` from `samples.ts` at module level, so every
  preview page gets exactly one set (`left` in minutes, negative = ringing). Their slugs are not
  `brownies`, so RecipeView's pills stay idle. `TimerBar` is `fixed` at the bottom: its story sits
  in a 420 px `translateZ(0)` box and the card is `cardMode: single`. `startTimer` is exported
  for designs but has no card (`componentSrcMap: null`).
- Share cards (Dec 11): `ShareCard` (web/src/share/) is the 1200×630 picture a link to the home,
  demo or join page shows; `npm run share-cards` saves the site's PNGs from it. Its preview shows
  each card at half size (a 600×315 overflow-hidden box, `transform: scale(0.5)`) so it fits the
  card. It carries the `light` class, so it stays butter yellow in dark mode. The review capture
  shows an empty cream band under each cell; the published card has none.

## Fonts
- The app self-hosts Inter Variable and Plus Jakarta Sans Variable (`@fontsource-variable`,
  imported in `web/src/main.tsx`). The compiled CSS's `@font-face` rules point at
  `/recipes/assets/*.woff2`, which only the live site serves (`[FONT_DANGLING]`), so `build.sh`
  strips them from `.cache/web.css` and `config.json` `extraFonts` ships both packages'
  `index.css` with their woff2 files (11 rules into `fonts/`).

## Card modes
- `CropDialog`, `PublishDialog`, `DemoView` and `TourOfferCardView` are `cardMode: single`
  (`[GRID_OVERFLOW]`, fixed/portal content): primary stories Cropping, Live, Available, Offer.

## Known render warns (grading sheets, not the cards)
- Per-cell grading captures are a fixed 900x700 viewport. A short component shows a large empty
  cream block below it: the app's `html` background, not part of the card. A tall one (AuthorsView
  Authors, BeforeAfter, DemoView, RecipeView) is cut at 700 px in the sheet while the published
  card sizes to its content (`.render-check.json` maxHeight). Graded on the component; the Dec 10
  sync recorded both as good with the user's approval.

- `Logo` trips `[RENDER_THIN]` ("mounts have no text and paint nothing"): it is an SVG with no
  text. The screenshot shows the logo on its butter tile at 53 px and 30 px. Benign.
- `AdminFrame` and `RecipeNotFound` flagged `[GRID_OVERFLOW]` wide on Dec 10 (after the
  Sift & Serve rename): set to `cardMode: column`.

## Re-sync risks
- A new view or a renamed prop: add or fix its preview; `tsconfig.previews.json` will fail first.
- The fixtures in `testDraft`/`testRecipe` changing shape breaks `samples.ts` the same way.
- The CSS is precompiled Tailwind: classes only exist if the app uses them (conventions.md says so).
