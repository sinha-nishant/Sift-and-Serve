# design-sync notes (Recipes web)

Shape: package. The library is `web/src`, exported through the curated `.design-sync/entry.tsx`
(views, parts, button classes, `RecipesRouter`, `samples`). Pages (`*Page`), `App`, `Turnstile`
and `Noindex` are left out on purpose: they fetch, check sign-in or touch `document.head`.

## How the build works
- `build.sh` (config `buildCmd`): `npm --prefix web run build`, copies the hashed Tailwind CSS to
  `.cache/web.css` (`cssEntry`), emits `.d.ts` via `tsconfig.json`, then typechecks the previews and
  `samples.ts` via `tsconfig.previews.json` (so a prop change fails the build, not a preview).
- `tsconfig.json` maps `react-router` to `web/node_modules` (TS2307 otherwise).
- Provider is `RecipesRouter` (a MemoryRouter). Its own card is excluded
  (`componentSrcMap: {RecipesRouter: null}`): rendering it inside the provider nests routers.
- Groups come from `docsMap` stubs in `groups/` (Reader, Admin screens, Admin, Basics). The group
  slug must not be "admin-parts": the converter already groups the four `admin/` files as `admin`.
- Screen-sized components use `cardMode: column` (GRID_OVERFLOW otherwise).
- Previews use `samples.ts`, built on `web/src/admin/testDraft` and `web/src/reader/testRecipe`.

## Known warnings
- `[FONT_MISSING] "Young Serif"`: the live app never loads it either (it renders with Georgia),
  so the artifact matches the site. If the app starts loading it, add it via `extraFonts`.

## Re-sync risks
- A new view or a renamed prop: add or fix its preview; `tsconfig.previews.json` will fail first.
- The fixtures in `testDraft`/`testRecipe` changing shape breaks `samples.ts` the same way.
- The CSS is precompiled Tailwind: classes only exist if the app uses them (conventions.md says so).
