# How do Readers find recipes?

Type: prototype
Status: resolved
Blocked by: 

## Question

Prototype the home page at `/recipes`, using the two test recipes plus made-up titles to fill a list:

- A list or a grid of cards, and what each card shows (photo, title, yield, time?).
- Whether v1 needs categories, tags or search, given a personal site with a few dozen recipes at most.
- The order: newest first or alphabetical.
- Mobile and desktop layouts in the same style as the Reader recipe page.

Thumbnail needs feed the photo handling ticket.

## Comments

**2026-12-06, prototype ready for review.** Prototype: `prototypes/browsing/` (PROTOTYPE, throwaway). Run `python3 -I PROTOTYPE_build.py` in that folder, then open `browsing.html`. It needs no network: Tailwind is inlined from `../reader-page/tailwind-play.js`, and the fonts fall back to system serif/sans if Google Fonts can't load. Switch variants with `?variant=A|B|C`, the black bar at the bottom, or the ← → keys. The bar also has "Phone frame" (375 px iframe), "Author signed in" (shows a "New recipe" button in the header) and "Photos: mixed / none / all" (to see how each layout copes if the Author rarely adds photos).

Data: 16 recipes. The brownie and Pão de Queijo come from the Revision prototype output (yields are the reader-page stand-ins, 16 squares and 30 pieces) and link to their reader-page prototypes. The other 14 are made up; 9 have placeholder photo blocks and 7 don't. Each entry shows "Makes …" and "Bake …" because bake time is the only time the parse stores (no total or active time). Recipes added in the last 14 days get a "New" badge.

- **A — Photo grid.** Cards are a 4:3 photo, title, yield and bake time, in 2 columns on a phone and 4 on desktop. A recipe with no photo gets a pale green block with its category name. Category chips (with counts) filter the grid, and a Newest / A–Z toggle sorts it. This variant needs a thumbnail for every recipe, which matters for the photo handling ticket.
- **B — Contents page.** A dense text list like a cookbook's contents, in the Reader page's single column. There are no photos. Rows show the title, with yield and bake time on a dotted leader (on a phone they wrap below the title). Grouping is By category (Newest / A–Z within each), A–Z (letter headings) or Newest (month headings).
- **C — Search index.** A sticky search box matches recipe names and ingredient names, and says which ingredient matched ("Uses egg"). Desktop has a filter sidebar with a category radio list and tags with AND logic (Chocolate, Fruit, Gluten-free, Make-ahead, Savoury, Weekend, Yeasted). On a phone the filters sit behind a "Filters" toggle. Rows show a small thumbnail, the title, yield and bake time, and tags. A–Z adds letter jump links. A search with no results shows a "Clear search and filters" button.

Questions for the Author: with a few dozen recipes, does v1 need categories, tags or search? Does a card need a photo (A), or should photos stay on the recipe page (B)? Should the default order be newest first or A–Z? Should "New" exist? Tags and categories would both have to be added to Publishing; neither is in the glossary yet.

**2026-12-06, Author.** Prefers **layout A, the photo grid**. Follow-up questions sent: categories in v1, sort default, card contents, cards without a photo.

**2026-12-06, Author, follow-ups.** Q8: (b), with the prompt asking Haiku to pick an existing Category when one fits and to create a new one only when necessary. Q9 and Q10 agreed. Q11: a card without a photo shows the recipe's **title**, not the Category.

## Answer

The home page at `/recipes` is **layout A, a photo grid** (`prototypes/browsing/`, variant A).

- **Cards:** photo, title, yield ("Makes 30") and bake time. The data stores no total time. A card without a photo shows a coloured block with the recipe's title.
- **Order:** newest first, with an A–Z toggle.
- **Category chips** filter the grid.
  - Each Recipe has one **Category**.
  - During the parse, Haiku is given the list of existing Categories. It picks one when it fits and proposes a new one only when none does.
  - The Author confirms or changes it in "Check the reading", and new Categories join the list.
- **Not in v1:** search and tags (variant C's ideas).
- **Same style as the Reader recipe page**, responsive at 375 px and desktop.
- Thumbnail sizes for the cards feed the photo handling ticket.
