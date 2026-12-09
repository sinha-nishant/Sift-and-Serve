# Building with RecipesWeb

RecipesWeb is a recipe site in two halves. **Reader** pages (`HomeView`, `RecipeView`, `DemoView`)
are warm and editorial: cream `flour` background, `cocoa` text, the `font-display` serif for
headings. The **Admin** area (`AdminView`, `DraftView`, `DraftStepsView` and the rest) is plain:
white, stone greys, system sans. Keep a new screen in the style of the half it belongs to.

## Wrap every screen in `RecipesRouter`

Views render `<Link>`s, so they must sit inside a router or they throw. Wrap the whole design once,
and never nest a second router:

```jsx
const { RecipesRouter, HomeView, samples } = window.RecipesWeb
<RecipesRouter path="/">
  <HomeView state={{ kind: 'found', cards: samples.CARDS }} category="" sort="newest" onChoose={() => {}} />
</RecipesRouter>
```

`path` sets the starting URL (`/recipes/<slug>`, `/admin`, `/admin/drafts/<id>`).

## Views take everything as props

Every `…View` is drawn only from its props: no fetching, no sign-in. Pass data and callbacks;
callbacks that return a Promise (`save`, `move`, `rename`, `onPaste`) can resolve with the value
given. Admin views take `author`, a sign-in state:
`{ kind: 'signed-in', email }`, `{ kind: 'loading' }` or `{ kind: 'refused', detail }`.

Realistic data ships as `window.RecipesWeb.samples`: `CARDS`, `BROWNIES` (a full recipe),
`RECIPE_LIST`, `CATEGORIES`, `DRAFT`, `REVIEWED`, `PROCESSING`, `PENDING`, `SCALES`,
`MILESTONE_LIST`, `MILESTONE`, `PHOTO`. Prefer these to invented data.

## Styling

The stylesheet is the app's **precompiled** Tailwind v4 build: it holds only the classes the app
already uses, so a utility class you invent may not exist. Before using a class, check it in
`components/bundle.css`. For your own layout glue, the theme tokens always work as CSS variables:

| Token | Use |
|---|---|
| `var(--color-flour)` / `bg-flour` | Reader page background |
| `var(--color-cocoa)` / `text-cocoa` | Reader text and headings |
| `var(--color-crumb)` / `text-crumb` | Secondary text, metadata |
| `var(--color-pistachio)`, `--color-pistachio-soft` / `text-pistachio`, `bg-pistachio-soft` | Accents, section labels |
| `var(--color-butter)` / `bg-butter` | Highlights, "pending" badges |
| `var(--color-berry)`, `--color-berry-soft` / `text-berry`, `bg-berry-soft` | Errors |
| `var(--color-line)` | Hairline borders |
| `var(--font-display)` / `font-display` | Reader headings (falls back to Georgia) |

Buttons: never style your own. Use the exported class strings on a `<button>` or `<Link>`:
`buttonClass` (primary, black), `secondaryButtonClass` (outlined), and inside a bordered card
`cardButtonClass` / `cardSecondaryButtonClass`. Text inputs use `inputClass`; errors use
`<ErrorText error="…" />`; a plain Admin page uses `<AdminFrame title="…" wide?>`.

```jsx
const { AdminFrame, buttonClass, secondaryButtonClass } = window.RecipesWeb
<AdminFrame title="Categories" wide>
  <div style={{ display: 'flex', gap: 8 }}>
    <button className={buttonClass}>Save</button>
    <button className={secondaryButtonClass}>Cancel</button>
  </div>
</AdminFrame>
```

## Where the truth lives

- `components/index.d.ts`: every component's props.
- `components/<Name>/README.md`: usage, with examples that render.
- `components/bundle.css`, `tokens.css`, `tokens.json`: the classes and tokens that exist.
