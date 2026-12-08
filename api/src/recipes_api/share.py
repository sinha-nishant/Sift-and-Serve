"""Sharing and search (spec §11): what link previews and search engines see without running the
web app.

- `recipe_html` fills in the web app's `index.html` for a published Recipe's page: the title
  ("Pão de Queijo · Recipes · Nishant Sinha"), the description (the headnote, or the first
  Step when there's none), Open Graph and Twitter tags (the 1600 px photo when there is one,
  otherwise no image tag: the fixed site image is deferred, #54), schema.org `Recipe` JSON-LD
  from the Hobbyist version at 1×, and the canonical URL.
- `reader_page` and `with_rendered_page` (#82): the page's body from the renderer (renderer.py)
  in `#root`, and the Reader API's page it was rendered from as JSON for the web app to hydrate.
- `not_found_html`: the friendly 404 for an unknown or unpublished slug, with a link to
  `/recipes` that shows before (and without) the web app's own not-found page.
- `sitemap_xml` (the Recipes home plus published Recipes) and `robots_txt`.

The JSON-LD follows Google's recipe structured data guidelines: `name` and `image` are required
(a Recipe without a photo has no `image`, so it isn't eligible for the recipe rich result until
it gets one); `prepTime` and `cookTime` only together, `totalTime` always; ingredients and Steps
as plain text, with no "Step 1" labels.
"""

import html
import json
import re
from datetime import datetime
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from recipes_api.reader import reader_recipe
from recipes_api.working_copy import LIVE, Conn

SITE = "https://www.sinhanishant.com"
HOME = f"{SITE}/recipes"
AUTHOR = "Nishant Sinha"
SITE_NAME = f"Recipes · {AUTHOR}"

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
        "select r.first_published_at, cat.name, c.id from recipes r"
        " join recipe_contents c on c.recipe_id = r.id and c.role = %s"
        " left join categories cat on cat.id = r.category_id"
        " where r.slug = %s",
        (LIVE, slug),
    ).fetchone()
    assert row is not None
    first_published_at, category, content_id = row
    times = [
        {"kind": kind, "max_minutes": float(hi)}
        for kind, hi in conn.execute(
            "select kind::text, max_minutes from recipe_times where content_id = %s", (content_id,)
        )
    ]
    return {**page, "times": times, "category": category, "first_published_at": first_published_at}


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


def recipe_times(times: list[dict[str, Any]]) -> dict[str, str]:
    """`prepTime` and `cookTime` (bake) only together, as Google asks, and `totalTime` (every
    time, each at its longest, as the home page's card counts it)."""
    by_kind = {t["kind"]: t["max_minutes"] for t in times}
    total = sum(by_kind.values())
    out = {}
    if by_kind.get("prep") and by_kind.get("bake"):
        out["prepTime"] = iso_duration(by_kind["prep"])
        out["cookTime"] = iso_duration(by_kind["bake"])
    if total:
        out["totalTime"] = iso_duration(total)
    return out


def json_ld(recipe: dict[str, Any], photo: str | None) -> dict[str, Any]:
    """schema.org `Recipe` from the Hobbyist version at 1×."""
    data: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": recipe["title"],
        "url": canonical_url(recipe["slug"]),
        "author": {"@type": "Person", "name": AUTHOR, "url": SITE},
    }
    if photo:
        data["image"] = [photo]
    summary = description(recipe)
    if summary:
        data["description"] = summary
    published: datetime | None = recipe.get("first_published_at")
    if published is not None:
        data["datePublished"] = published.date().isoformat()
    data.update(recipe_times(recipe.get("times", [])))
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
    photo's URL, or None."""
    return _with_head(index_html, head_tags(recipe, photo))


# ---------- the page's body (#82) ----------

# What `share_recipe` adds to the Reader API's page for the tags.
_FOR_THE_TAGS = ("times", "category", "first_published_at")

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
    Milestone, else its first Publish)."""
    rows = conn.execute(
        "select r.slug, coalesce(max(m.published_at), r.first_published_at) from recipes r"
        " left join recipe_milestones m on m.recipe_id = r.id"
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
    """Keeps crawlers out of the Admin area and the API (spec §11), and AI crawlers out of the whole
    site. `/recipes/admin$` and `/recipes/admin/`, not the prefix `/recipes/admin`, so a Recipe
    like `administer-cake` stays crawlable (`$` ends a path in Google's and Bing's robots.txt)."""
    ai = "".join(f"User-agent: {name}\n" for name in AI_CRAWLERS)
    return (
        "User-agent: *\n"
        "Disallow: /recipes/admin$\n"
        "Disallow: /recipes/admin/\n"
        "Disallow: /recipes/api$\n"
        "Disallow: /recipes/api/\n"
        f"\n{ai}Disallow: /\n"
        f"\nSitemap: {SITE}/sitemap.xml\n"
    )
