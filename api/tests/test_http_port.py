"""Port 80: a 301 to HTTPS for everything except Let's Encrypt's challenge (spec §2)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recipes_api.main import create_app
from recipes_api.redirect import create_redirect_app

TOKEN = "Zm9vYmFy-_0123456789abcdefABCDEF"
KEY_AUTHORIZATION = f"{TOKEN}.thumbprint"


@pytest.fixture
def acme_webroot(tmp_path: Path) -> Path:
    """Certbot's webroot: it writes `<webroot>/.well-known/acme-challenge/<token>`."""
    challenges = tmp_path / ".well-known" / "acme-challenge"
    challenges.mkdir(parents=True)
    (challenges / TOKEN).write_text(KEY_AUTHORIZATION)
    (tmp_path / "secret.txt").write_text("not a challenge")
    return tmp_path


@pytest.fixture
def http(acme_webroot: Path) -> TestClient:
    return TestClient(
        create_redirect_app(acme_webroot=acme_webroot),
        base_url="http://next.sinhanishant.com",
        follow_redirects=False,
    )


@pytest.mark.parametrize(
    ("path", "location"),
    [
        ("/", "https://next.sinhanishant.com/"),
        ("/recipes", "https://next.sinhanishant.com/recipes"),
        ("/recipes/api/health", "https://next.sinhanishant.com/recipes/api/health"),
        ("/recipes/brownies?scale=2&pan=8x8", "https://next.sinhanishant.com/recipes/brownies?scale=2&pan=8x8"),
        ("/recipes/cr%C3%A8me%20br%C3%BBl%C3%A9e", "https://next.sinhanishant.com/recipes/cr%C3%A8me%20br%C3%BBl%C3%A9e"),
        ("/.well-known/other", "https://next.sinhanishant.com/.well-known/other"),
    ],
)
def test_http_requests_get_a_301_to_the_same_url_over_https(
    http: TestClient, path: str, location: str
) -> None:
    response = http.get(path)

    assert response.status_code == 301
    assert response.headers["location"] == location


@pytest.mark.parametrize("method", ["HEAD", "POST", "PUT", "DELETE"])
def test_every_method_is_redirected(http: TestClient, method: str) -> None:
    response = http.request(method, "/recipes")

    assert response.status_code == 301
    assert response.headers["location"] == "https://next.sinhanishant.com/recipes"


def test_the_redirect_drops_the_http_port_from_the_host(http: TestClient) -> None:
    response = http.get("/recipes", headers={"host": "next.sinhanishant.com:80"})

    assert response.headers["location"] == "https://next.sinhanishant.com/recipes"


def test_the_redirect_keeps_an_ipv6_literal_host(http: TestClient) -> None:
    response = http.get("/recipes", headers={"host": "[2600:1f18::1]:80"})

    assert response.headers["location"] == "https://[2600:1f18::1]/recipes"


def test_a_request_without_a_host_is_rejected(http: TestClient) -> None:
    response = http.get("/recipes", headers={"host": ""})

    assert response.status_code == 400


def test_acme_challenge_is_served_over_http_not_redirected(http: TestClient) -> None:
    response = http.get(f"/.well-known/acme-challenge/{TOKEN}")

    assert response.status_code == 200
    assert response.text == KEY_AUTHORIZATION
    assert response.headers["content-type"].startswith("text/plain")


def test_unknown_acme_challenge_is_a_404_not_a_redirect(http: TestClient) -> None:
    response = http.get("/.well-known/acme-challenge/unknown-token")

    assert response.status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/.well-known/acme-challenge/..%2F..%2Fsecret.txt",
        "/.well-known/acme-challenge/%2E%2E",
        "/.well-known/acme-challenge/.hidden",
    ],
)
def test_acme_challenge_cannot_escape_the_challenge_folder(http: TestClient, path: str) -> None:
    response = http.get(path)

    assert response.status_code == 404
    assert "not a challenge" not in response.text


def test_acme_challenge_works_before_certbot_has_made_its_folder(tmp_path: Path) -> None:
    http = TestClient(create_redirect_app(acme_webroot=tmp_path / "missing"))

    assert http.get(f"/.well-known/acme-challenge/{TOKEN}").status_code == 404


def test_the_https_app_also_serves_the_acme_challenge(acme_webroot: Path, tmp_path: Path) -> None:
    # Lets a redirect from elsewhere (cut-over step 2, spec §14) land on HTTPS too.
    https = TestClient(create_app(web_dist=tmp_path / "dist", acme_webroot=acme_webroot))

    response = https.get(f"/.well-known/acme-challenge/{TOKEN}")

    assert response.status_code == 200
    assert response.text == KEY_AUTHORIZATION
