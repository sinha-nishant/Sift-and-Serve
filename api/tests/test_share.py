"""Sharing and search (#55, spec §11): a published Recipe's page carries its title, sharing tags,
JSON-LD and canonical URL in the HTML itself; an unknown or unpublished slug is a friendly 404;
sitemap.xml and robots.txt. The tags are pure; the routes use recipes-dev's database in a
rolled-back transaction."""

import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import OneConnectionDatabase
from fastapi.testclient import TestClient
from test_photos import FakeStore
from test_publish import draft, recipe_row
from test_reader import brownie, page

from recipes_api.auth import AdminAuth
from recipes_api.main import create_app
from recipes_api.processing import Processing
from recipes_api.publish import publish
from recipes_api.revisions import Revisions
from recipes_api.share import (
    description,
    ingredient_text,
    iso_duration,
    json_ld,
    not_found_html,
    recipe_html,
    recipe_times,
    robots_txt,
    sitemap_xml,
)

Conn = psycopg.Connection[Any]

INDEX_HTML = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <title>Recipes · Nishant Sinha</title>
    <script type="module" crossorigin src="/recipes/assets/index-abc.js"></script>
  </head>
  <body>
    <div id="root"></div>
  </body>
</html>
"""
PHOTO = "https://cdn.test/photos/large.webp"


class Head(HTMLParser):
    """The page's <title>, its meta tags by name or property, links by rel, and JSON-LD."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.title = ""
        self.titles = 0
        self.meta: dict[str, str] = {}
        self.links: dict[str, str] = {}
        self.json_ld: list[dict[str, Any]] = []
        self._in: str | None = None
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "title":
            self._in, self.titles = "title", self.titles + 1
        elif tag == "meta" and ("name" in a or "property" in a):
            self.meta[a.get("name") or a["property"]] = a["content"]
        elif tag == "link":
            self.links[a["rel"]] = a["href"]
        elif tag == "script" and a.get("type") == "application/ld+json":
            self._in = "ld"

    def handle_data(self, data: str) -> None:
        if self._in == "title":
            self.title += data
        elif self._in == "ld":
            self.json_ld.append(json.loads(data))

    def handle_endtag(self, tag: str) -> None:
        self._in = None


def shared(**changes: Any) -> dict[str, Any]:
    """The brownie as `share_recipe` reads it: the Hobbyist page at 1× and the rest."""
    recipe = {
        **page(brownie()),
        "times": [{"kind": "prep", "max_minutes": 35.0}, {"kind": "bake", "max_minutes": 30.0}],
        "category": "Brownies & Bars",
        "first_published_at": datetime(2026, 12, 7, 18, 30, tzinfo=timezone.utc),
    }
    return {**recipe, **changes}


# ---------- the tags ----------


def test_the_title_reads_recipe_then_recipes_then_the_author() -> None:
    head = Head(recipe_html(INDEX_HTML, shared(title="Pão de Queijo"), None))
    assert head.title == "Pão de Queijo · Recipes · Nishant Sinha"
    # The build's own <title> is replaced, never kept alongside.
    assert head.titles == 1


def test_the_description_is_the_headnote_or_the_first_step() -> None:
    assert description(shared(headnote="Crisp edges,\n\nfudgy middle.")) == "Crisp edges, fudgy middle."
    first_step = description(shared(headnote=""))
    assert first_step == "Line the square pan with parchment paper."
    head = Head(recipe_html(INDEX_HTML, shared(headnote="Crisp edges."), None))
    assert head.meta["description"] == head.meta["og:description"] == head.meta["twitter:description"] == "Crisp edges."


def test_the_canonical_url_is_on_www() -> None:
    head = Head(recipe_html(INDEX_HTML, shared(), None))
    assert head.links["canonical"] == "https://www.sinhanishant.com/recipes/brownies"
    assert head.meta["og:url"] == head.links["canonical"]


def test_open_graph_and_twitter_use_the_1600_px_photo() -> None:
    head = Head(recipe_html(INDEX_HTML, shared(), PHOTO))
    assert head.meta["og:image"] == head.meta["twitter:image"] == PHOTO
    assert head.meta["og:title"] == head.meta["twitter:title"] == "Brownie Recipe To Share"
    assert head.meta["twitter:card"] == "summary_large_image"
    assert head.json_ld[0]["image"] == [PHOTO]


def test_without_a_photo_there_is_no_image_tag_at_all() -> None:
    # No fixed site image for now (deferred, #54).
    text = recipe_html(INDEX_HTML, shared(), None)
    head = Head(text)
    assert "image" not in " ".join(head.meta)
    assert head.meta["twitter:card"] == "summary"
    assert "image" not in head.json_ld[0]


def test_the_web_app_still_loads() -> None:
    text = recipe_html(INDEX_HTML, shared(), None)
    assert '<script type="module" crossorigin src="/recipes/assets/index-abc.js"></script>' in text
    assert '<div id="root"></div>' in text


def test_the_recipes_words_are_escaped() -> None:
    nasty = 'Brownies "&" <b>bold</b> </script><script>alert(1)</script> \\1'
    text = recipe_html(INDEX_HTML, shared(title=nasty, headnote=nasty), PHOTO)
    assert "<b>" not in text and "<script>alert" not in text
    head = Head(text)
    assert head.title == f"{nasty} · Recipes · Nishant Sinha"
    assert head.meta["og:title"] == nasty
    assert head.json_ld[0]["name"] == nasty


# ---------- the JSON-LD ----------


def test_the_json_ld_is_a_schema_org_recipe_from_the_hobbyist_version() -> None:
    data = json_ld(shared(headnote="Crisp edges."), PHOTO)
    assert data["@context"] == "https://schema.org"
    assert data["@type"] == "Recipe"
    assert data["name"] == "Brownie Recipe To Share"
    assert data["image"] == [PHOTO]
    assert data["author"] == {"@type": "Person", "name": "Nishant Sinha", "url": "https://www.sinhanishant.com"}
    assert data["datePublished"] == "2026-12-07"
    assert data["description"] == "Crisp edges."
    assert data["recipeYield"] == "16 brownies"
    assert data["recipeCategory"] == "Brownies & Bars"
    assert data["url"] == "https://www.sinhanishant.com/recipes/brownies"
    # Every ingredient line, as the page shows it at 1×.
    assert len(data["recipeIngredient"]) == sum(len(g["lines"]) for g in page(brownie())["groups"])
    # Each Hobbyist Step as plain text: References filled in, no "Step 1" label.
    steps = data["recipeInstructions"]
    assert len(steps) == len(brownie()["method"])
    assert all(s["@type"] == "HowToStep" and "{r" not in s["text"] for s in steps)
    assert steps[0]["text"] == "Line the square pan with parchment paper."


def test_an_ingredient_reads_amount_item_and_prep_note() -> None:
    line = {"amount": "113 g (½ cup)", "item": "Unsalted butter", "prep_note": "melted", "optional": False}
    assert ingredient_text(line) == "113 g (½ cup) unsalted butter, melted"
    salt = {"amount": "", "item": "Salt, to taste", "prep_note": "", "optional": True}
    assert ingredient_text(salt) == "Salt, to taste (optional)"


def test_times_are_iso_8601_with_prep_and_cook_only_together() -> None:
    assert iso_duration(45) == "PT45M"
    assert iso_duration(75) == "PT1H15M"
    assert iso_duration(120) == "PT2H"
    assert iso_duration(0) == "PT0M"
    times = [{"kind": "prep", "max_minutes": 35.0}, {"kind": "bake", "max_minutes": 30.0}, {"kind": "chill", "max_minutes": 60.0}]
    assert recipe_times(times) == {"prepTime": "PT35M", "cookTime": "PT30M", "totalTime": "PT2H5M"}
    # Google: prepTime and cookTime always together, or totalTime alone.
    assert recipe_times([{"kind": "prep", "max_minutes": 20.0}, {"kind": "chill", "max_minutes": 60.0}]) == {"totalTime": "PT1H20M"}
    assert recipe_times([]) == {}


# ---------- 404, sitemap, robots ----------


def test_the_404_page_links_home_and_is_noindex_even_without_javascript() -> None:
    text = not_found_html(INDEX_HTML)
    head = Head(text)
    assert head.title == "Recipe not found · Recipes · Nishant Sinha"
    assert head.meta["robots"] == "noindex"
    assert '<a href="/recipes">All recipes</a>' in text
    # The web app still loads, and shows its own not-found page.
    assert "/recipes/assets/index-abc.js" in text


def test_the_sitemap_lists_each_url_with_when_it_last_went_live() -> None:
    xml = sitemap_xml(
        [("https://www.sinhanishant.com/recipes", None), ("https://www.sinhanishant.com/recipes/a&b", datetime(2026, 12, 7))]
    )
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert "<url><loc>https://www.sinhanishant.com/recipes</loc></url>" in xml
    assert "<url><loc>https://www.sinhanishant.com/recipes/a&amp;b</loc><lastmod>2026-12-07</lastmod></url>" in xml


def robots_allows(path: str) -> bool:
    """Google's matching: the longest matching rule wins; `$` ends the path."""
    rules = [line.split(": ", 1)[1] for line in robots_txt().splitlines() if line.startswith("Disallow: ")]
    for rule in rules:
        pattern = "^" + re.escape(rule.rstrip("$")) + ("$" if rule.endswith("$") else "")
        if re.match(pattern, path):
            return False
    return True


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        ("/recipes/admin", False),
        ("/recipes/admin/login", False),
        ("/recipes/api", False),
        ("/recipes/api/recipes/brownies", False),
        ("/recipes", True),
        ("/recipes/brownies", True),
        # A slug that only starts like the Admin area's is a Recipe.
        ("/recipes/administer-cake", True),
        ("/recipes/apis-honey-cake", True),
    ],
)
def test_robots_keeps_crawlers_out_of_the_admin_area_and_the_api(path: str, allowed: bool) -> None:
    assert robots_allows(path) is allowed
    assert "Sitemap: https://www.sinhanishant.com/sitemap.xml" in robots_txt()


# ---------- over HTTP ----------


@pytest.fixture
def client(conn: Conn, tmp_path: Path) -> TestClient:
    (tmp_path / "index.html").write_text(INDEX_HTML)
    database = OneConnectionDatabase(conn)
    return TestClient(
        create_app(
            web_dist=tmp_path,
            database=database,
            auth=AdminAuth(verifier=None, author_user_id=None),
            processing=Processing(database, None, submit=lambda t: t()),
            revisions=Revisions(database, None, None, None, submit=lambda t: t()),
            photo_store=FakeStore(),
        )
    )


def published(conn: Conn) -> tuple[int, str]:
    recipe_id = draft(conn)
    publish(conn, recipe_id)
    return recipe_id, recipe_row(conn, recipe_id)[1]


def test_a_published_recipes_page_carries_its_tags(conn: Conn, client: TestClient) -> None:
    recipe_id, slug = published(conn)

    response = client.get(f"/recipes/{slug}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "x-robots-tag" not in response.headers
    head = Head(response.text)
    assert head.title == "Brownie Recipe To Share · Recipes · Nishant Sinha"
    assert head.links["canonical"] == f"https://www.sinhanishant.com/recipes/{slug}"
    assert "og:image" not in head.meta
    data = head.json_ld[0]
    assert data["recipeCategory"] == f"Test category {recipe_id}"
    assert data["recipeYield"] == "16 brownies"
    assert data["prepTime"] == "PT35M" and data["cookTime"] == "PT30M" and data["totalTime"] == "PT1H5M"
    assert data["datePublished"] == recipe_row(conn, recipe_id)[2].date().isoformat()
    # A trailing slash is the same page.
    assert client.get(f"/recipes/{slug}/").status_code == 200


def test_the_page_shows_the_live_photo(conn: Conn, client: TestClient) -> None:
    recipe_id, slug = published(conn)
    conn.execute(
        "update recipe_contents set photo_large = 'large.webp', photo_small = 'small.webp'"
        " where recipe_id = %s and role = 'live'",
        (recipe_id,),
    )

    head = Head(client.get(f"/recipes/{slug}").text)

    assert head.meta["og:image"] == head.meta["twitter:image"] == PHOTO
    assert head.json_ld[0]["image"] == [PHOTO]


def test_unknown_draft_and_unpublished_slugs_are_the_friendly_404(conn: Conn, client: TestClient) -> None:
    draft_slug = recipe_row(conn, draft(conn))[1]
    _, unpublished = published(conn)
    conn.execute("update recipes set state = 'unpublished' where slug = %s", (unpublished,))

    for slug in ("no-such-recipe-55", draft_slug, unpublished):
        response = client.get(f"/recipes/{slug}")
        assert response.status_code == 404, slug
        assert response.headers["cache-control"] == "no-store"
        assert '<a href="/recipes">All recipes</a>' in response.text
        assert "application/ld+json" not in response.text


def test_the_sitemap_lists_the_home_page_and_published_recipes_only(conn: Conn, client: TestClient) -> None:
    _, slug = published(conn)
    draft_slug = recipe_row(conn, draft(conn))[1]

    response = client.get("/sitemap.xml")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    assert "<loc>https://www.sinhanishant.com/recipes</loc>" in response.text
    assert f"<loc>https://www.sinhanishant.com/recipes/{slug}</loc><lastmod>" in response.text
    assert f"/recipes/{draft_slug}<" not in response.text


def test_robots_txt_is_served(client: TestClient) -> None:
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text == robots_txt()
