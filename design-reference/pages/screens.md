# Recipes: screens, structure and fields

A personal recipe site. **Readers** browse and cook from published recipes. The **Author** (one
signed-in person) pastes recipe text, which an AI processes into a structured recipe. The Author
reviews it, and the AI writes Beginner and Expert versions of the steps. Then the Author
publishes it.

Each `.html` file here is a static snapshot of one screen, filled with sample data. Every page
uses `styles.css`, the site's real stylesheet. `index.html` lists them all.

## Look

- **Reader pages:** warm and editorial. Cream background (`#fafaf7`), cocoa text (`#3a2620`),
  muted crumb (`#7a6a63`) for metadata, pistachio green (`#6f8a4a`) accents, butter (`#f7e7a8`)
  highlights, berry (`#a8324a`) for errors. Headings in a serif (Young Serif, falling back to
  Georgia).
- **Admin pages:** plain. White, stone greys, system sans, black primary buttons, outlined
  secondary buttons.

## Reader pages

| Route | Snapshot | What's on it |
|---|---|---|
| `/` | `reader-home`, `reader-home-category` | Title and tagline. Category filter chips with counts (All, Bars & brownies, Breads, Cookies). Sort toggle (Newest, A–Z). Grid of recipe cards: photo or title tile, title, yield ("Makes 16 brownies"), time ("About 4 hr (1 hr 15 min active)"). |
| `/:slug` | `reader-recipe` | Title, headnote, yield and pan. "Jump to method" and "Keep screen on". Equipment chips. Ingredients grouped by component ("Ganache"), with amounts. A "Show grams" checkbox and a scale toggle (½×, 1×, 2×; a scale with no pan to fit is struck out). Sources for looked-up weights. Method, with a level toggle (Beginner, Hobbyist, Expert); ingredients, pans, times and temperatures in the steps are highlighted. |
| `/:slug` (missing) | `reader-recipe-missing` | "Recipe not found", link to all recipes. |
| `/demo` | `reader-demo`, `reader-demo-ready`, `reader-demo-used-up` | A public demo of the editor. Intro text, a notice that nothing is saved, a "Your recipe" textarea, a runs-used counter ("1 of 5") and "Run the demo". When the runs are used up, the button is disabled and a message says to come back tomorrow. |
| anything else | `page-not-found` | "Page not found", link home. |

## Admin pages (Author only)

| Route | Snapshot | What's on it |
|---|---|---|
| `/admin/login` | `admin-login`, `admin-login-code`, `admin-login-forgot` | Sign-in in steps. First email and password (with "Forgot your password?", and "Request an account" below, which opens `/join`). Then a 6-digit authenticator code. "Forgot" asks for an email and sends a reset link. |
| `/admin/reset-password` | `admin-reset-password` | First the authenticator code, then a new password. |
| `/admin` | `admin-home` | "Signed in as…". "New recipe" and "Categories" buttons. Recipe list: each row has a title link, state badges (Draft, Published, Unpublished, Pending changes), a status ("Processing…", "Ready to review", "Ready to publish"), and actions (Archive, Unpublish, Republish). An "Archived (n)" toggle. Storage used. Sign out. |
| `/admin/new` | `admin-new` | One large textarea for the recipe as written, and "Process my recipe". |
| `/admin/recipes/:id` | `admin-draft-processing`, `admin-draft-review`, `admin-draft-pending` | The draft, as a column of step cards. (1) Processing, with live progress. (2) Looking up missing weights. (3) Review: an Issues list ("Must fix" blocks Publish, "Check" to confirm), then Basics (title, makes, total and active time, headnote, Category, slug: each editable), Equipment (chips plus base pan and add-equipment selects), Ingredients (amount, unit, name, brand, prep; editable rows), and the Author's own steps. In the steps, references to ingredients, pans, times and temperatures are highlighted and editable. (4) Compare versions: the AI writes Beginner and Expert steps, side by side with the Author's (Hobbyist), each with an optional rewrite instruction. (5) Scales: ½×, 1× and 2× cards with pan, yield, bake time, oven temperature and overrides. (6) Photo upload. (7) Publish, disabled while anything must be fixed. A published recipe with unsaved edits shows a "Pending changes" banner (Discard changes, Paste new text). |
| `/admin/edit/:slug` | `admin-edit` | Opens the draft of a published recipe, then goes to its draft page. |
| `/admin/categories` | `admin-categories` | List of Categories with recipe and published counts, and Rename on each. |
| `/admin/recipes/:id/milestones` | `admin-milestones` | Each Publish that changed the recipe: number, date, title. |
| `/admin/recipes/:id/milestones/:number` | `admin-milestone` | One past version in full (photo, equipment, ingredients, all three step levels, scales), with "Restore as pending changes". |

## Data, briefly

- **Recipe:** title, slug, Category, headnote, yield (number and unit), total and active time,
  equipment, a base pan, and ingredients. Each ingredient has an amount, unit, name, optional
  brand and prep, and grams, which are looked up with a source when the Author didn't weigh it.
  Steps, which may have sub-steps, come at three levels (Beginner, Hobbyist, Expert). Also scales
  (½×, 1×, 2×) and a photo.
- **States:** draft, published, unpublished, archived. A published recipe can carry pending
  changes.
