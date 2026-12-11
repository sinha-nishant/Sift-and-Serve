"""The personal site at `/`, next to the recipes app at `/recipes` (spec §2)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recipes_api.db import Database
from recipes_api.main import create_app
from recipes_api.site import DEFAULT_SITE_DIST, site_dist_from_env

INDEX_HTML = '<!doctype html><html><body><div id="root"></div></body></html>'
SITE_HTML = '<!doctype html><html><head><title>Nishant Sinha</title></head></html>'
SITE_JS = "console.log('site')"
SITE_SVG = '<svg xmlns="http://www.w3.org/2000/svg"></svg>'
IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"


class ReachableDatabase(Database):
    def __init__(self) -> None:
        super().__init__(None)

    def is_reachable(self, timeout: float = 3.0) -> bool:
        return True


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text(INDEX_HTML)
    return web


@pytest.fixture
def site_dist(tmp_path: Path) -> Path:
    """A stand-in for `site/dist`, the personal site's `npm run build`."""
    site = tmp_path / "site"
    (site / "assets").mkdir(parents=True)
    (site / "index.html").write_text(SITE_HTML)
    (site / "assets" / "index-xyz789.js").write_text(SITE_JS)
    (site / "vite.svg").write_text(SITE_SVG)
    # Names the app reserves for itself: a file of the same name in the build is never served.
    (site / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
    (site / "sitemap.xml").write_text("<urlset/>")
    return site


@pytest.fixture
def acme_webroot(tmp_path: Path) -> Path:
    challenges = tmp_path / "acme" / ".well-known" / "acme-challenge"
    challenges.mkdir(parents=True)
    (challenges / "tok-en_1").write_text("tok-en_1.thumbprint")
    return tmp_path / "acme"


@pytest.fixture
def client(web_dist: Path, site_dist: Path, acme_webroot: Path) -> TestClient:
    app = create_app(
        web_dist=web_dist,
        site_dist=site_dist,
        acme_webroot=acme_webroot,
        database=ReachableDatabase(),
    )
    return TestClient(app)


@pytest.mark.parametrize("path", ["/", "/index.html"])
def test_root_serves_the_personal_site(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == SITE_HTML
    # Like Vercel's `public, max-age=0, must-revalidate`: a new deploy shows at once.
    assert response.headers["cache-control"] == REVALIDATE


def test_head_on_root_works_like_get(client: TestClient) -> None:
    response = client.head("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.content == b""


def test_site_hashed_assets_are_cached_for_a_year(client: TestClient) -> None:
    response = client.get("/assets/index-xyz789.js")

    assert response.status_code == 200
    assert response.text == SITE_JS
    assert response.headers["cache-control"] == IMMUTABLE


def test_site_public_files_are_served_and_revalidated(client: TestClient) -> None:
    response = client.get("/vite.svg")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/svg+xml"
    assert response.headers["cache-control"] == REVALIDATE


@pytest.mark.parametrize("path", ["/nope", "/about", "/old/page?x=1", "/vite.svg/extra"])
def test_unknown_site_paths_go_back_to_the_root_page(client: TestClient, path: str) -> None:
    response = client.get(path, follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "/"
    assert SITE_HTML not in response.text


def test_head_on_an_unknown_path_also_goes_back_to_the_root_page(client: TestClient) -> None:
    response = client.head("/nope", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "/"


def test_a_missing_site_asset_is_still_a_404(client: TestClient) -> None:
    # A script or stylesheet that isn't there must fail, not quietly load the home page.
    response = client.get("/assets/missing.js", follow_redirects=False)

    assert response.status_code == 404
    assert "cache-control" not in response.headers


def test_site_cannot_escape_its_folder(client: TestClient) -> None:
    for path in ["/..%2Fweb%2Findex.html", "/assets/..%2F..%2Fweb%2Findex.html"]:
        response = client.get(path, follow_redirects=False)
        assert response.status_code in (302, 404)
        assert INDEX_HTML not in response.text


def test_unknown_recipes_paths_keep_the_recipes_apps_own_handling(client: TestClient) -> None:
    # /recipes/... is the recipes app's (its Recipe-not-found page, the API's JSON 404).
    assert client.get("/recipes/api/nope", follow_redirects=False).status_code == 404


def test_robots_and_sitemap_never_come_from_the_site_build(client: TestClient) -> None:
    # They belong to the app (spec §2, §11); share.py and test_share.py.
    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Disallow: /recipes/admin/" in robots.text
    # No database here, so the app's sitemap is a 503, not the site's file.
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 503
    assert "<urlset/>" not in sitemap.text


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("/recipes", INDEX_HTML),
        ("/recipes/", INDEX_HTML),
        ("/recipes/admin", INDEX_HTML),
        ("/.well-known/acme-challenge/tok-en_1", "tok-en_1.thumbprint"),
    ],
)
def test_app_paths_keep_their_routing(client: TestClient, path: str, text: str) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.text == text


def test_recipes_api_keeps_its_routing(client: TestClient) -> None:
    assert client.get("/recipes/api/health").json() == {"status": "ok", "database": "reachable", "renderer": "off"}
    unknown = client.get("/recipes/api/nope")
    assert unknown.status_code == 404
    assert unknown.headers["content-type"] == "application/json"


def test_unknown_acme_token_is_not_served_by_the_site(client: TestClient) -> None:
    response = client.get("/.well-known/acme-challenge/missing")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/plain")


def test_missing_site_build_is_explained_and_the_rest_still_works(
    web_dist: Path, tmp_path: Path
) -> None:
    app = create_app(
        web_dist=web_dist, site_dist=tmp_path / "missing", database=ReachableDatabase()
    )
    client = TestClient(app)

    response = client.get("/")

    assert response.status_code == 503
    assert "npm run build" in response.text
    assert client.get("/recipes").status_code == 200
    assert client.get("/recipes/api/health").status_code == 200


def test_an_empty_site_dist_setting_means_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    # Not Path(""), the working directory, which would then be served at /.
    monkeypatch.setenv("SITE_DIST_DIR", "")

    assert site_dist_from_env() == DEFAULT_SITE_DIST
