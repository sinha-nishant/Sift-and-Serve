# What do search engines and link previews see?

Type: grilling
Status: resolved
Blocked by: 19

## Question

Decide:

- Page titles and descriptions per Recipe, and Open Graph and Twitter tags for link previews (the photo, the title).
- Who writes the tags: FastAPI injecting them into the HTML for each recipe URL, since link-preview bots don't run JavaScript.
- Structured data (schema.org `Recipe`) for search results, and whether it uses the Hobbyist level.
- The canonical URL under www.sinhanishant.com/recipes. There's no separate origin hostname now; `www` points straight at Lightsail.
- Meta tags: FastAPI already serves `index.html` for recipe paths, so it can fill the tags in.
- The sitemap and robots rules, keeping `/recipes/admin` out (already noindex).

## Comments

**2026-12-06, round 1 (Author).** S1–S6 agreed as recommended:
- **S1:** titles like "Pão de Queijo · Recipes · Nishant Sinha"; the description is the headnote, or the first line.
- **S2:** FastAPI fills in the Open Graph and Twitter tags with the 1600 px photo, or a fixed site image when there's no photo.
- **S3:** schema.org `Recipe` JSON-LD built from the Hobbyist version.
- **S4:** FastAPI generates `sitemap.xml`; `robots.txt` disallows `/recipes/admin` and `/recipes/api`.
- **S5:** an unpublished or unknown recipe gets a friendly 404 linking back to `/recipes`.
- **S6:** levels and scales are on-page switches. Shared links open Hobbyist at 1×.

## Answer

FastAPI serves `index.html` for every recipe path with the tags filled in:
- **Title and description:** a title like "Pão de Queijo · Recipes · Nishant Sinha", and the headnote (or the first line) as the description.
- **Link previews:** Open Graph and Twitter tags with the 1600 px photo, or a fixed site image when there's no photo.
- **Search results:** schema.org `Recipe` JSON-LD built from the Hobbyist version (ingredients, yield, bake time, image).
- **Canonical URL:** `https://www.sinhanishant.com/recipes/<slug>`. There's no other hostname.
- **Sitemap and robots:** FastAPI generates `sitemap.xml` (home plus published Recipes). `robots.txt` disallows `/recipes/admin` and `/recipes/api`.
- **Not found:** unpublished or unknown slugs get a friendly 404 linking to `/recipes`.
- **Levels and scales:** on-page switches with no separate URLs. Shared links open Hobbyist at 1×.
