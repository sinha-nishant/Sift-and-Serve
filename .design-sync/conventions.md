# Building with RecipesWeb

RecipesWeb is **Sift & Serve**, a recipe site in two halves that share one header, one palette
(blueberry, butter and cream) and one pair of fonts. The header (`SiteHeaderView`) sits on the butter
highlight (`bg-hl`), with the `Logo` (a sieve dusting sugar onto a brownie) on a matching tile. Keep a new screen in the style of the half it belongs to.

- **Reader** (`HomeView`, `RecipeView`, `DemoView`, `DemoFormView`, at `/recipes/...`): an airy
  cream page with big bold Plus Jakarta Sans headlines, a pill search box, Category chips and a
  photo grid of Recipe cards. A recipe sits in white rounded cards (`rounded-card`, hairline
  border) with butter tiles for tips and badges and blueberry pills for actions.
- **Kitchen**, the Author area (`AdminView`, `DraftView`, `DraftStepsView` and the rest, at
  `/recipes/kitchen/...`): the same cream page and butter header with a filled "Kitchen" link, a bold page
  title and denser working layouts (lists with hairline dividers, white panels, a progress rail
  beside a draft on wide screens). It is quieter than the Reader: smaller type, underlined text
  links, outlined pill buttons, butter notes for things that need attention.

## Wrap every screen in `RecipesRouter`

Views render `<Link>`s, so they must sit inside a router or they throw. Wrap the whole design once,
and never nest a second router:

```jsx
const { RecipesRouter, HomeView, samples } = window.RecipesWeb
<RecipesRouter path="/">
  <HomeView state={{ kind: 'found', cards: samples.CARDS }} category="" sort="newest" onChoose={() => {}} />
</RecipesRouter>
```

`path` sets the starting URL, without the `/recipes` base: `/` (home), `/<slug>` (a recipe),
`/demo`, `/join`, `/kitchen`, `/kitchen/new`, `/kitchen/recipes/<id>`,
`/kitchen/recipes/<id>/milestones`, `/kitchen/recipes/<id>/milestones/<number>`,
`/kitchen/categories`, `/kitchen/authors`, `/kitchen/edit/<slug>`, `/kitchen/login`,
`/kitchen/reset-password`, `/kitchen/welcome`. Old `/admin/...` links redirect to `/kitchen/...` in the app; do not design for
them.

## Views take everything as props

Every `...View` is drawn only from its props: no fetching, no sign-in. Pass data and callbacks;
callbacks that return a Promise (`save`, `move`, `rename`, `onPaste`) can resolve with the value
given (`samples.resolved(value)` makes one, `samples.noop` does nothing). Screens with the bot check
(`JoinView` open, `DemoView`) need `samples.stubTurnstile()` called once before rendering: it
draws a passed check instead of loading Cloudflare's script, which shows an error for sample keys. Kitchen views take
`author`, a sign-in state: `{ kind: 'signed-in', email, byline, isAdmin }`, `{ kind: 'loading' }`,
`{ kind: 'refused', detail }` or `{ kind: 'error', message }`. Pass `isAdmin: true` for the Admin:
without it `AuthorsView` shows only "Only the Admin can do that." and `AdminView` hides its
Admin-only links. `SiteHeaderView` takes `account`, the Reader's sign-in state:
`{ kind: 'signed-in', firstName, email, isAdmin }`, `{ kind: 'signed-out' }` or
`{ kind: 'unknown' }` (not checked yet).

The Kitchen dialogs (`CropDialog`, `PublishDialog`) cover the whole viewport. Wrap one in
`DialogFrame` (`height` in px) and pass it `inline` to show it inside a box instead, as the
previews do: without `inline` an open dialog locks the page's scrolling, makes everything else
inert and takes the focus.

Realistic data ships as `window.RecipesWeb.samples`: `CARDS`, `BROWNIES` (a full recipe),
`RECIPE_LIST`, `CATEGORIES`, `SCALES`, `BEGINNER` and `EXPERT` (revisions), `DRAFT`, `REVIEWED`,
`PROCESSING`, `PENDING`, `MILESTONE_LIST`, `MILESTONE`, `PHOTO`, `PHOTO_URL`, `AUTHORS` (Authors,
Invitations and Waitlist requests) and `ALLOWANCE` (processing used of the allowance), and others in
`samples`. Prefer these to invented data.

## Styling

The stylesheet is the app's **precompiled** Tailwind v4 build: it holds only the classes the app
already uses, so a utility class you invent may not exist. Before using a class, check it in
`components/bundle.css`. For your own layout glue, the tokens below always work as CSS variables
under their short names: a colour as `var(--<name>)` (`var(--accent)`, `var(--ink)`, `var(--card)`), a
size as `var(--fs-<role>)` (`var(--fs-body)`), a radius as `var(--r-<name>)` (`var(--r-card)`, `var(--r-chip)`,
`var(--r-field)`). Each switches with the theme.

### Colour

Use the Tailwind names (`bg-`, `text-`, `border-` plus the name), never raw hex values: each name
has a light and a dark value.

| Name | Use |
|---|---|
| `page` | The page background (cream); its variable is `var(--bg)` |
| `card` | Cards, panels, inputs, secondary buttons (white) |
| `ink` | Main text and headings |
| `muted` | Secondary text, intros, metadata |
| `faint` | The quietest text: footers, placeholders, small notes |
| `line`, `line-strong` | Hairline borders and dividers; `line-strong` for inputs and outlined buttons |
| `accent`, `accent-hover` | Blueberry: primary buttons, icons, links, the chosen chip |
| `accent-soft` | A pale blueberry fill, for accent badges and chosen rows |
| `on-accent` | Text and icons on an `accent` fill |
| `photo` | Behind a photo while it loads, or where there is none |
| `tile`, `tile-line` | Butter tiles and their border |
| `seg` | Segmented controls and plain badges, hover on quiet buttons |
| `edge` | A stronger outline, on hover |
| `done` | A step or item that is finished |
| `tip`, `tip-ink` | Tips and notes that need attention (butter fill, blueberry text) |
| `hl` | The logo's tile and highlight marks (butter; deep gold in dark mode). The header bar is butter in both themes: it carries the `light` class, which keeps the light colours inside it |
| `ul` | An underline mark |
| `eq` | An equipment mark |
| `tm` | A time mark |
| `warn`, `warn-soft`, `warn-line` | Errors and warnings: text, fill and border (red) |

### Type

Two self-hosted variable fonts: **Inter Variable** is the default for all body text (no class needed)
and `font-display` is **Plus Jakarta Sans Variable** (headlines, the site name; usually bold with
slightly tight tracking). Sizes are named by role with `text-<role>`; each sets the line height
too, and most grow at 40rem and wider (phone value first):

| Class | Phone / wide | Use |
|---|---|---|
| `text-fine` | 10 / 12px | Small faint notes |
| `text-caption` | 10 / 13px | Field names and captions |
| `text-small` | 12 / 14px | Secondary text |
| `text-control` | 12 / 15px | Control values and buttons |
| `text-body` | 12 / 16px | Main reading text |
| `text-body-lg` | 14 / 16px | Larger body text |
| `text-field` | 16 / 14px | Text inputs (16px on phones stops iOS zooming) |
| `text-read-s`, `-m`, `-l` | 14, 16, 18 / 15px | Ingredients and Method at the Reader's Text size |
| `sm:text-step-small` | 14px (only with `sm:`) | A step's "You'll need" pills and substeps |
| `text-lead`, `text-lead-lg` | 14 / 18, 19px | Headnotes and intros |
| `text-heading` | 16 / 20px | Card headings |
| `text-section`, `text-section-xl` | 18, 20 / 26px | Section headings |
| `text-title-sm` | 20 / 24px | Small page titles |
| `text-title` | 24 / 30px | Page titles |
| `text-page-title` | 32px | Kitchen page titles |
| `text-display-md` | 28 / 40px | The Join page title |
| `text-display` | 28 / 48px | Recipe titles |
| `text-hero` | 32 / 52px | The home page headline |
| `text-setting`, `text-setting-label`, `text-setting-value`, `text-fact-label`, `text-fact-value` | about 12 to 16px | The recipe page's settings (Measurements, Text size, Batch size) and facts (Category, time) |
| `text-picker-s`, `-m`, `-l` | 13, 17, 21px | The three "A"s of the Text size picker |

### Corners

| Class | Size | Use |
|---|---|---|
| `rounded-card` | 20px | Cards and panels |
| `rounded-field` | 10px | Inputs and small boxes |
| `rounded-chip` | 14px | Level choices |
| `rounded-full` | | Buttons, chips, badges, the search box |

### Buttons, boxes and fields

Never style your own buttons. Use the exported class strings on a `<button>` or `<Link>`. All are
rounded-full pills with the same padding, `text-sm` semibold type and no underline:

- `buttonClass`: primary, blueberry `accent` fill with `on-accent` text.
- `secondaryButtonClass`: white `card` fill with a quiet `line-strong` outline and `ink` text.
- `cardButtonClass`, `cardSecondaryButtonClass`: the same two inside a bordered card, nearly the
  card's full width and centred.
- `iconButtonClass`: a round 40px icon-only button (muted until hovered); give it an
  `aria-label`.

Boxes and fields (from `surfaces.ts`): `panelClass` is a Kitchen panel, `readerCardClass` a
Reader card, and `inputClass` a full-width text input or textarea under its label. If a class is
missing from the bundle, copy a field from one of the views instead of inventing one. Errors use
`<ErrorText error="..." />`; a plain Kitchen page uses `<AdminFrame title="..." wide?>` (narrow
for sign-in, `wide` for lists, `wide="full"` for a draft beside its rail).

```jsx
const { AdminFrame, buttonClass, secondaryButtonClass } = window.RecipesWeb
<AdminFrame title="Categories" wide>
  <div style={{ display: 'flex', gap: 8 }}>
    <button className={buttonClass}>Save</button>
    <button className={secondaryButtonClass}>Cancel</button>
  </div>
</AdminFrame>
```

## Dark mode

Every colour above has a dark value (deep navy page, light text, a pale blueberry accent). The app
switches it with a `dark` class on `<html>`: set before the first paint from the Reader's saved
choice, else the system's, and flipped by the moon button in the header. To preview a design in
dark mode, add the class yourself:

```js
document.documentElement.classList.add('dark')   // remove('dark') for light
```

## Where the truth lives

- `components/index.d.ts`: every component's props.
- `components/<Name>/README.md`: usage, with examples that render.
- `components/bundle.css`, `tokens.css`, `tokens.json`: the classes and tokens that exist.
- In the app: `web/src/index.css` (tokens), `web/src/buttons.ts` and `web/src/surfaces.ts`
  (shared classes), `web/src/routes.tsx` (URLs).
