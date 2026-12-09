from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recipes_api.db import Database
from recipes_api.main import create_app
from recipes_api.renderer import SocketRenderer

INDEX_HTML = '<!doctype html><html><body><div id="root"></div></body></html>'
ASSET_JS = "console.log('recipes')"
IMMUTABLE = "public, max-age=31536000, immutable"


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    """A stand-in for `web/dist`, the output of `npm run build`."""
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(INDEX_HTML)
    (tmp_path / "assets" / "index-abc123.js").write_text(ASSET_JS)
    return tmp_path


class ReachableDatabase(Database):
    """Stands in for recipes-dev; test_db.py checks the health endpoint against the real one."""

    def __init__(self) -> None:
        super().__init__(None)

    def is_reachable(self, timeout: float = 3.0) -> bool:
        return True


@pytest.fixture
def client(web_dist: Path) -> TestClient:
    return TestClient(create_app(web_dist=web_dist, database=ReachableDatabase()))


def test_health_returns_ok_json(client: TestClient) -> None:
    response = client.get("/recipes/api/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok", "database": "reachable", "renderer": "off"}


def test_health_says_whether_the_renderer_answers_but_isnt_failed_by_it(web_dist: Path, tmp_path: Path) -> None:
    # Recipe pages are served without the renderer (#82), so it never makes the health a 503;
    # the deploy checks the field.
    nobody = SocketRenderer(str(tmp_path / "nobody.sock"))
    client = TestClient(create_app(web_dist=web_dist, database=ReachableDatabase(), renderer=nobody))

    response = client.get("/recipes/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "reachable", "renderer": "unavailable"}


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_unknown_api_path_is_a_json_404_not_the_web_app(client: TestClient, method: str) -> None:
    response = client.request(method, "/recipes/api/nope")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"


@pytest.mark.parametrize(
    "path", ["/recipes", "/recipes/", "/recipes/kitchen/login"]
)
def test_web_app_paths_return_index_html_uncached(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == INDEX_HTML
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "path", ["/recipes", "/recipes/kitchen", "/recipes/brownies/more", "/recipes/api/health", "/robots.txt"]
)
def test_head_requests_work_like_get(client: TestClient, path: str) -> None:
    # `curl -I` and uptime monitors send HEAD.
    get = client.get(path)
    response = client.head(path)

    assert response.status_code == get.status_code
    assert response.headers["content-type"] == get.headers["content-type"]
    assert response.content == b""


def test_hashed_assets_are_cached_for_a_year(client: TestClient) -> None:
    response = client.get("/recipes/assets/index-abc123.js")

    assert response.status_code == 200
    assert response.text == ASSET_JS
    assert response.headers["cache-control"] == IMMUTABLE


def test_revalidated_assets_keep_their_cache_header(client: TestClient) -> None:
    etag = client.get("/recipes/assets/index-abc123.js").headers["etag"]

    response = client.get("/recipes/assets/index-abc123.js", headers={"If-None-Match": etag})

    assert response.status_code == 304
    assert response.headers["cache-control"] == IMMUTABLE


def test_missing_asset_is_a_404_not_index_html(client: TestClient) -> None:
    response = client.get("/recipes/assets/missing.js")

    assert response.status_code == 404
    assert "cache-control" not in response.headers


def test_assets_cannot_escape_the_assets_folder(client: TestClient) -> None:
    response = client.get("/recipes/assets/..%2Findex.html")

    assert response.status_code == 404


def test_web_app_paths_explain_a_missing_build(tmp_path: Path) -> None:
    client = TestClient(create_app(web_dist=tmp_path / "missing", database=ReachableDatabase()))

    response = client.get("/recipes")

    assert response.status_code == 503
    assert "npm run build" in response.text
    # The API works without a web build (local development uses the Vite dev server).
    assert client.get("/recipes/api/health").status_code == 200


@pytest.mark.parametrize("path", ["/recipes/kitchen", "/recipes/kitchen/", "/recipes/kitchen/login"])
def test_kitchen_pages_are_noindex(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex"


@pytest.mark.parametrize(
    ("path", "location"),
    [
        ("/recipes/admin", "/recipes/kitchen"),
        ("/recipes/admin/", "/recipes/kitchen/"),
        ("/recipes/admin/login", "/recipes/kitchen/login"),
        ("/recipes/admin/recipes/7?x=1", "/recipes/kitchen/recipes/7?x=1"),
    ],
)
def test_the_old_admin_area_redirects_to_the_kitchen(client: TestClient, path: str, location: str) -> None:
    # Spec §17: bookmarks and Supabase's password-reset link (/recipes/admin/reset-password#...)
    # keep working; the browser carries the fragment across the redirect.
    response = client.get(path, follow_redirects=False)

    assert response.status_code == 301
    assert response.headers["location"] == location
    assert response.headers["x-robots-tag"] == "noindex"


@pytest.mark.parametrize("path", ["/recipes", "/recipes/brownies", "/recipes/administer-cake"])
def test_reader_pages_are_indexable(client: TestClient, path: str) -> None:
    assert "x-robots-tag" not in client.get(path).headers


@pytest.mark.parametrize("path", ["/recipes/brownies/more", "/recipes/a/b/"])
def test_a_path_below_a_slug_is_the_friendly_404(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert '<a href="/recipes">' in response.text


def test_a_recipe_page_without_the_database_is_a_503_that_still_loads_the_web_app(client: TestClient) -> None:
    # ReachableDatabase has no connection to give, like a database that is down.
    response = client.get("/recipes/brownies")

    assert response.status_code == 503
    assert response.text == INDEX_HTML
    assert response.headers["cache-control"] == "no-store"
