"""Sharing and search (spec §11): what link previews and search engines see without running the
web app.

- `recipe_html` fills in the web app's `index.html` for a published Recipe's page: the title
  ("Pão de Queijo · Sift & Serve · Nishant Sinha"), the description (the headnote, or the first
  Step when there's none), Open Graph and Twitter tags (the 1600 px photo when there is one,
  otherwise no image tag: the fixed site image is deferred, #54), schema.org `Recipe` JSON-LD
  from the Hobbyist Method at 1×, and the canonical URL.
- `reader_page` and `with_rendered_page` (#82): the page's body from the renderer (renderer.py)
  in `#root`, and the Reader API's page it was rendered from as JSON for the web app to hydrate.
- `not_found_html`: the friendly 404 for an unknown or unpublished slug, with a link to
  `/recipes` that shows before (and without) the web app's own not-found page.
- `sitemap_xml` (the Recipes home plus published Recipes) and `robots_txt`.

The JSON-LD follows Google's recipe structured data guidelines: `name` and `image` are required
(a Recipe without a photo has no `image`, so it isn't eligible for the recipe rich result until
it gets one); `totalTime` from the Author's Total time (no `prepTime` or `cookTime`); ingredients and Steps
as plain text, with no "Step 1" labels.
"""

import html
import json
import re
from datetime import datetime
from typing import Any, NamedTuple
from xml.sax.saxutils import escape as xml_escape

from recipes_api.reader import reader_recipe
from recipes_api.working_copy import LIVE, Conn

SITE = "https://www.sinhanishant.com"
HOME = f"{SITE}/recipes"
AUTHOR = "Nishant Sinha"
SITE_NAME = f"Sift & Serve · {AUTHOR}"

TITLE = re.compile(r"<title>.*?</title>", re.DOTALL)
ROOT = '<div id="root"></div>'


def canonical_url(slug: str) -> str:
    return f"{HOME}/{slug}"


# ---------- reading the Recipe ----------


def share_recipe(conn: Conn, slug: str) -> dict[str, Any] | None:
    """What the tags need of the published Recipe at `slug`: its Hobbyist page at 1× (with the
    photo's file names), its times, Category and first Publish. None unless it is published."""
    page = reader_recipe(conn, slug)
    if page is None:
        return None
    row = conn.execute(
        "select r.first_published_at, c.total_minutes, a.is_admin from recipes r"
        " join recipe_contents c on c.recipe_id = r.id and c.role = %s"
        " join authors a on a.user_id = r.author_id"
        " where r.slug = %s",
        (LIVE, slug),
    ).fetchone()
    assert row is not None
    first_published_at, total, by_the_admin = row
    return {
        **page,
        "total_minutes": None if total is None else float(total),
        "first_published_at": first_published_at,
        "by_the_admin": by_the_admin,
    }


# ---------- the page's head ----------


def _collapse(text: str) -> str:
    return " ".join(text.split())


def step_text(step: dict[str, Any]) -> str:
    """A Step as plain text, its Sub-steps after it."""
    texts = ["".join(p["text"] for p in step["parts"])]
    texts += ["".join(p["text"] for p in sub["parts"]) for sub in step["substeps"]]
    return _collapse(" ".join(texts))


def description(recipe: dict[str, Any]) -> str:
    """The headnote, or the first Step when there's none (spec §11)."""
    headnote = _collapse(recipe["headnote"] or "")
    if headnote:
        return headnote
    return step_text(recipe["method"][0]) if recipe["method"] else ""


def ingredient_text(line: dict[str, Any]) -> str:
    """"260 g (2¼ cups) all-purpose flour, sifted"; "Salt, to taste"."""
    text = f"{line['amount']} {line['item'].lower()}" if line["amount"] else line["item"]
    if line["prep_note"]:
        text += f", {line['prep_note']}"
    if line["optional"]:
        text += " (optional)"
    return _collapse(text)


def iso_duration(minutes: float) -> str:
    """ISO 8601, as schema.org's Duration: "PT45M", "PT1H15M", "PT2H"."""
    hours, mins = divmod(round(minutes), 60)
    return "PT" + (f"{hours}H" if hours else "") + (f"{mins}M" if mins or not hours else "")


def recipe_times(total_minutes: float | None) -> dict[str, str]:
    """`totalTime`, the Author's Total time. A Recipe has no Recipe-level prep or cook time
    (those live in its Steps), and Google takes `prepTime` and `cookTime` only together, so
    neither is sent."""
    return {"totalTime": iso_duration(total_minutes)} if total_minutes else {}


def json_ld(recipe: dict[str, Any], photo: str | None) -> dict[str, Any]:
    """schema.org `Recipe` from the Hobbyist Method at 1×."""
    data: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": recipe["title"],
        "url": canonical_url(recipe["slug"]),
        # The Recipe's Author (spec §17); only the Admin's links to the Admin's site.
        "author": {"@type": "Person", "name": recipe["byline"]}
        | ({"url": SITE} if recipe["by_the_admin"] else {}),
    }
    if photo:
        data["image"] = [photo]
    summary = description(recipe)
    if summary:
        data["description"] = summary
    published: datetime | None = recipe.get("first_published_at")
    if published is not None:
        data["datePublished"] = published.date().isoformat()
    data.update(recipe_times(recipe.get("total_minutes")))
    if recipe["makes"]:
        data["recipeYield"] = recipe["makes"]
    if recipe.get("category"):
        data["recipeCategory"] = recipe["category"]
    data["recipeIngredient"] = [ingredient_text(line) for g in recipe["groups"] for line in g["lines"]]
    data["recipeInstructions"] = [{"@type": "HowToStep", "text": step_text(step)} for step in recipe["method"]]
    return data


def _script_json(data: dict[str, Any]) -> str:
    """JSON safe inside a <script> element: no "</script>" or "<!--" can close it early."""
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def head_tags(recipe: dict[str, Any], photo: str | None) -> str:
    """The <title> and the tags after it, for a published Recipe."""
    e = html.escape
    title = f"{recipe['title']} · {SITE_NAME}"
    url = canonical_url(recipe["slug"])
    summary = description(recipe)
    tags = [
        f"<title>{e(title)}</title>",
        f'<link rel="canonical" href="{e(url)}" />',
    ]
    if summary:
        tags.append(f'<meta name="description" content="{e(summary)}" />')
    tags += [
        '<meta property="og:type" content="article" />',
        f'<meta property="og:site_name" content="{e(SITE_NAME)}" />',
        f'<meta property="og:title" content="{e(recipe["title"])}" />',
        f'<meta property="og:url" content="{e(url)}" />',
    ]
    if summary:
        tags.append(f'<meta property="og:description" content="{e(summary)}" />')
    if photo:
        tags.append(f'<meta property="og:image" content="{e(photo)}" />')
    tags += [
        f'<meta name="twitter:card" content="{"summary_large_image" if photo else "summary"}" />',
        f'<meta name="twitter:title" content="{e(recipe["title"])}" />',
    ]
    if summary:
        tags.append(f'<meta name="twitter:description" content="{e(summary)}" />')
    if photo:
        tags.append(f'<meta name="twitter:image" content="{e(photo)}" />')
    tags.append(f'<script type="application/ld+json">{_script_json(json_ld(recipe, photo))}</script>')
    return "\n    ".join(tags)


def _with_head(index_html: str, tags: str) -> str:
    """`index_html` with its <title> replaced by `tags` (added before </head> if it has none).
    A function as the replacement, so nothing in `tags` is read as a backreference."""
    if TITLE.search(index_html):
        return TITLE.sub(lambda _: tags, index_html, count=1)
    return index_html.replace("</head>", f"    {tags}\n  </head>", 1)


def recipe_html(index_html: str, recipe: dict[str, Any], photo: str | None) -> str:
    """The web app's page for a published Recipe, with its tags filled in. `photo` is the 1600 px
    photo's URL, or None; a path on this site becomes a full URL, which sharing tags need."""
    if photo and photo.startswith("/"):
        photo = SITE + photo
    return _with_head(index_html, head_tags(recipe, photo))


# ---------- the home, demo and join pages ----------


class SharedPage(NamedTuple):
    """What a link to one of the web app's own pages shows: `title` and `description` under the
    picture, which is that page's ShareCard (web/src/share/ShareCard.tsx), saved by
    `npm run share-cards` as web/public/share/<image>.png."""

    path: str  # under /recipes, without a trailing slash
    title: str
    description: str
    image: str


# Keyed by the path main.py's web_app gets; none can be a Recipe's slug (RESERVED_SLUGS). The
# descriptions are each page's own first words.
PAGES = {
    "": SharedPage(
        "",
        "Sift & Serve",
        "Clear, tested recipes with every step explained. Mostly baking, with a little everyday cooking.",
        "home",
    ),
    "demo": SharedPage(
        "/demo",
        "Your recipe, written for beginners and experts",
        "Beginners get simpler words and techniques explained; experts get just the essentials."
        " Every step shows its ingredients, times and temps.",
        "demo",
    ),
    "join": SharedPage(
        "/join",
        "Publish your own Recipes",
        "Authors are invited. Ask here, and if there’s room you’ll get an email to set up your account.",
        "join",
    ),
}
SHARE_IMAGE_WIDTH, SHARE_IMAGE_HEIGHT = 1200, 630


def page_tags(page: SharedPage) -> str:
    """The tags for one of PAGES, after the build's <title>, which stays: the web app keeps the
    title it was loaded with as the Reader moves between these pages."""
    e = html.escape
    url = HOME + page.path
    image = f"{HOME}/share/{page.image}.png"
    tags = [
        f'<link rel="canonical" href="{e(url)}" />',
        f'<meta name="description" content="{e(page.description)}" />',
        '<meta property="og:type" content="website" />',
        f'<meta property="og:site_name" content="{e(SITE_NAME)}" />',
        f'<meta property="og:title" content="{e(page.title)}" />',
        f'<meta property="og:description" content="{e(page.description)}" />',
        f'<meta property="og:url" content="{e(url)}" />',
        f'<meta property="og:image" content="{e(image)}" />',
        f'<meta property="og:image:width" content="{SHARE_IMAGE_WIDTH}" />',
        f'<meta property="og:image:height" content="{SHARE_IMAGE_HEIGHT}" />',
        f'<meta property="og:image:alt" content="{e(page.title)}" />',
        '<meta name="twitter:card" content="summary_large_image" />',
        f'<meta name="twitter:title" content="{e(page.title)}" />',
        f'<meta name="twitter:description" content="{e(page.description)}" />',
        f'<meta name="twitter:image" content="{e(image)}" />',
    ]
    return "\n    ".join(tags)


def page_html(index_html: str, page: SharedPage) -> str:
    """The web app's index.html for one of PAGES, with its sharing tags after the <title>."""
    tags = page_tags(page)
    match = TITLE.search(index_html)
    if match:
        end = match.end()
        return f"{index_html[:end]}\n    {tags}{index_html[end:]}"
    return index_html.replace("</head>", f"    {tags}\n  </head>", 1)


# ---------- the page's body (#82) ----------

# What `share_recipe` adds to the Reader API's page for the tags (the category is in the page).
_FOR_THE_TAGS = ("total_minutes", "first_published_at", "by_the_admin")

# The <script> the web app reads the page from (web/src/reader/initialRecipe.ts).
INITIAL_RECIPE_ID = "reader-recipe"


def reader_page(recipe: dict[str, Any], photo: dict[str, str] | None) -> dict[str, Any]:
    """The Reader API's page (`GET /recipes/api/recipes/<slug>` at Hobbyist 1× with grams) from
    what `share_recipe` read, with the photo's URLs: what the renderer renders and the web app
    hydrates from."""
    page = {k: v for k, v in recipe.items() if k not in _FOR_THE_TAGS}
    page["photo"] = photo
    return page


def with_rendered_page(page_html: str, root_html: str, page: dict[str, Any]) -> str:
    """`page_html` with the renderer's HTML in `#root` and, after it, the page it was rendered
    from as JSON, so the web app hydrates it without asking the API again. The JSON can't close
    its <script> early (`_script_json`); React escaped the HTML's text."""
    data = f'<script id="{INITIAL_RECIPE_ID}" type="application/json">{_script_json(page)}</script>'
    return page_html.replace(ROOT, f'<div id="root">{root_html}</div>{data}', 1)


NOT_FOUND = (
    '<div id="root"><main style="max-width:42rem;margin:0 auto;padding:2.5rem 1.25rem;font-family:sans-serif">'
    "<h1>Recipe not found</h1>"
    "<p>There’s no published recipe at this address.</p>"
    '<p><a href="/recipes">All recipes</a></p>'
    "</main></div>"
)


def not_found_html(index_html: str) -> str:
    """The friendly 404: the web app (which shows its own not-found page), with the message and
    a link to `/recipes` already in the page for a browser without JavaScript. The web app
    replaces it when it starts."""
    tags = "\n    ".join(
        [f"<title>Recipe not found · {html.escape(SITE_NAME)}</title>", '<meta name="robots" content="noindex" />']
    )
    return _with_head(index_html, tags).replace(ROOT, NOT_FOUND, 1)


# ---------- sitemap.xml and robots.txt ----------


def sitemap_entries(conn: Conn) -> list[tuple[str, datetime | None]]:
    """The Recipes home, then each published Recipe with when it last went live (its latest
    Version, else its first Publish)."""
    rows = conn.execute(
        "select r.slug, coalesce(max(v.published_at), r.first_published_at) from recipes r"
        " left join recipe_versions v on v.recipe_id = r.id"
        " where r.state = 'published'"
        " group by r.id order by r.first_published_at desc, r.id desc"
    ).fetchall()
    return [(HOME, None), *((canonical_url(slug), at) for slug, at in rows)]


def sitemap_xml(entries: list[tuple[str, datetime | None]]) -> str:
    urls = []
    for loc, lastmod in entries:
        modified = f"<lastmod>{lastmod.date().isoformat()}</lastmod>" if lastmod else ""
        urls.append(f"  <url><loc>{xml_escape(loc)}</loc>{modified}</url>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(urls) + "\n</urlset>\n"
    )


# Crawlers that collect pages for AI training or AI answer engines. Search engines (Googlebot,
# Bingbot) and fetches a person asks an assistant to make (ChatGPT-User, Claude-User) stay
# allowed. Only crawlers that honour robots.txt are kept out by this.
AI_CRAWLERS = (
    "GPTBot",
    "OAI-SearchBot",
    "ClaudeBot",
    "anthropic-ai",
    "Claude-SearchBot",
    "CCBot",
    "Google-Extended",
    "Applebot-Extended",
    "PerplexityBot",
    "Bytespider",
    "Meta-ExternalAgent",
    "Amazonbot",
    "cohere-ai",
    "Diffbot",
)


def robots_txt() -> str:
    """Keeps crawlers out of the Kitchen, its old path and the API (spec §11, §17), and AI crawlers
    out of the whole site. `/recipes/kitchen$` and `/recipes/kitchen/`, not the prefix
    `/recipes/kitchen`, so a Recipe like `kitchen-sink-cookies` stays crawlable (`$` ends a path
    in Google's and Bing's robots.txt)."""
    ai = "".join(f"User-agent: {name}\n" for name in AI_CRAWLERS)
    return (
        "User-agent: *\n"
        "Disallow: /recipes/kitchen$\n"
        "Disallow: /recipes/kitchen/\n"
        "Disallow: /recipes/admin$\n"
        "Disallow: /recipes/admin/\n"
        "Disallow: /recipes/api$\n"
        "Disallow: /recipes/api/\n"
        f"\n{ai}Disallow: /\n"
        f"\nSitemap: {SITE}/sitemap.xml\n"
    )
