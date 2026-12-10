"""Spec §12, Abuse protection: the Reader API is limited per IP and Publishing per Author an hour.

The `limits` library reads `time.time()`: the `clock` fixture freezes it with time-machine (fakes.frozen_time)."""

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from recipes_api.auth import AdminAuth, Author, require_author
from recipes_api.db import Database
from recipes_api.main import create_app
from recipes_api.processing import Processing
from recipes_api.rate_limit import Limit, Limits, client_key
from recipes_api.revisions import Revisions

from fakes import Clock, OneConnectionDatabase, frozen_time, new_author, the_admin
from test_publish import draft

Conn = psycopg.Connection[Any]


# ---------- the limit ----------


@pytest.fixture
def clock() -> Iterator[Clock]:
    with frozen_time() as frozen:
        yield frozen


def test_a_limit_allows_its_count_in_any_window_then_refuses_until_the_oldest_hit_ages_out(clock: Clock) -> None:
    limit = Limit(3, 60)
    for second in (0, 10, 20):
        clock.now = second
        assert limit.hit("a").allowed
    clock.now = 30
    refused = limit.hit("a")
    assert not refused.allowed
    assert refused.retry_after == 30  # the hit at 0 ages out at 60
    assert limit.hit("b").allowed  # other keys are counted apart
    clock.now = 61
    assert limit.hit("a").allowed
    assert not limit.hit("a").allowed  # 10, 20, 61 are inside the window
    assert limit.used("a") == 3


def test_refused_hits_are_not_counted(clock: Clock) -> None:
    limit = Limit(1, 60)
    assert limit.hit("a").allowed
    for second in range(1, 60):
        clock.now = second
        assert not limit.hit("a").allowed
    clock.now = 61
    assert limit.hit("a").allowed


def test_check_does_not_count(clock: Clock) -> None:
    limit = Limit(1, 60)
    assert limit.check().allowed
    assert limit.check().allowed
    assert limit.hit().allowed
    assert not limit.check().allowed


@pytest.mark.parametrize(("count", "window"), [(0, 60), (1, 0)])
def test_a_limit_allows_at_least_one_hit(count: int, window: int) -> None:
    with pytest.raises(ValueError):
        Limit(count, window)


def test_a_day_long_limit_needs_no_other_design(clock: Clock) -> None:
    # The future Reader chat: 30 messages per IP a day (spec §12).
    chat = Limit(30, 24 * 60 * 60)
    for _ in range(30):
        assert chat.hit("203.0.113.7").allowed
    clock.now = 23 * 60 * 60
    refused = chat.hit("203.0.113.7")
    assert not refused.allowed
    assert refused.retry_after == 60 * 60


@pytest.mark.parametrize(
    ("host", "key"),
    [
        ("203.0.113.7", "203.0.113.7"),
        # IPv6 clients usually get a whole /64, so one is counted per /64.
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("testclient", "testclient"),
        (None, "unknown"),
    ],
)
def test_the_client_key(host: str | None, key: str) -> None:
    assert client_key(host) == key


# ---------- the Reader API over HTTP ----------


class ReachableDatabase(Database):
    def __init__(self) -> None:
        super().__init__(None)

    def is_reachable(self, timeout: float = 3.0) -> bool:
        return True

    @contextmanager
    def connection(self, timeout: float = 10.0) -> Iterator[psycopg.Connection[Any]]:
        # Only the health check reaches the database here.
        raise psycopg.OperationalError("no database in this test")
        yield


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html>")
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log('recipes')")
    return tmp_path


# A Reader API route that answers without the database (503 here: sign-in isn't configured).
READER = "/recipes/api/auth-config"


def app_client(web_dist: Path, host: str = "203.0.113.7", database: Database | None = None) -> TestClient:
    database = database or ReachableDatabase()
    app = create_app(
        web_dist=web_dist,
        site_dist=web_dist,
        database=database,
        auth=AdminAuth(verifier=None),
        processing=Processing(database, None, submit=lambda t: t()),
        revisions=Revisions(database, None, None, None, submit=lambda t: t()),
        limits=Limits.default(),
    )
    # On recipes-dev, the real Admin: a Publish records who published it (spec §17).
    admin = the_admin(database.conn) if isinstance(database, OneConnectionDatabase) else Author(
        "author", "author@example.com", is_admin=True
    )
    app.dependency_overrides[require_author] = lambda: admin
    return TestClient(app, client=(host, 50000))


def test_more_than_60_reader_api_requests_a_minute_from_one_ip_get_429(web_dist: Path, clock: Clock) -> None:
    client = app_client(web_dist)
    for n in range(60):
        clock.now = n * 0.5
        assert client.get(READER).status_code != 429

    clock.now = 30
    refused = client.get("/recipes/api/recipes/brownies")

    assert refused.status_code == 429
    assert refused.json() == {"detail": "Too many requests. Wait a minute and try again."}
    assert refused.headers["retry-after"] == "30"
    assert refused.headers["cache-control"] == "no-store"
    clock.now = 61
    assert client.get(READER).status_code != 429


def test_each_ip_has_its_own_minute(web_dist: Path, clock: Clock) -> None:
    first = app_client(web_dist, "203.0.113.7")
    for _ in range(60):
        first.get(READER)
    assert first.get(READER).status_code == 429
    # A client built on the same app, from another address.
    other = TestClient(first.app, client=("198.51.100.1", 50000))
    assert other.get(READER).status_code != 429


def test_ipv6_clients_in_one_64_share_a_minute(web_dist: Path, clock: Clock) -> None:
    first = app_client(web_dist, "2001:db8:1:2::1")
    for _ in range(60):
        first.get(READER)
    same_64 = TestClient(first.app, client=("2001:db8:1:2::ffff", 50000))
    assert same_64.get(READER).status_code == 429
    next_64 = TestClient(first.app, client=("2001:db8:1:3::1", 50000))
    assert next_64.get(READER).status_code != 429


def test_a_forwarded_header_does_not_change_who_is_counted(web_dist: Path, clock: Clock) -> None:
    client = app_client(web_dist)
    for n in range(60):
        client.get(READER, headers={"X-Forwarded-For": f"198.51.100.{n}"})
    assert client.get(READER, headers={"X-Forwarded-For": "192.0.2.1"}).status_code == 429


@pytest.mark.parametrize(
    "path",
    ["/recipes", "/recipes/brownies", "/recipes/assets/index-abc123.js", "/", "/recipes/admin"],
)
def test_static_files_and_pages_are_not_counted(web_dist: Path, clock: Clock, path: str) -> None:
    client = app_client(web_dist)
    first = client.get(path).status_code
    # A Recipe's page reads the database (share.py), which this app lacks: 503, never 429.
    assert first == (503 if path == "/recipes/brownies" else 200)
    for _ in range(100):
        assert client.get(path).status_code == first
    assert client.get(READER).status_code != 429


def test_the_health_check_is_not_counted(web_dist: Path, clock: Clock) -> None:
    # Route 53's checkers and ops/deploy.sh probe it; monitoring must never see a 429.
    client = app_client(web_dist)
    for _ in range(100):
        assert client.get("/recipes/api/health").status_code == 200
        assert client.head("/recipes/api/health").status_code == 200
    assert client.get(READER).status_code != 429
    for _ in range(60):
        client.get(READER)
    assert client.get(READER).status_code == 429
    assert client.get("/recipes/api/health").status_code == 200


def test_the_admin_api_is_not_counted_as_the_reader_api(web_dist: Path, clock: Clock) -> None:
    client = app_client(web_dist)
    for _ in range(100):
        assert client.get("/recipes/api/admin/me").status_code == 200
    assert client.get(READER).status_code != 429


def test_streamed_responses_pass_through_the_limit(web_dist: Path, clock: Clock) -> None:
    # The future Reader chat streams from FastAPI (spec §12).
    client = app_client(web_dist)

    async def chunks() -> AsyncIterator[bytes]:
        for chunk in (b"one ", b"two"):
            yield chunk

    @client.app.get("/recipes/api/stream-test")  # type: ignore[attr-defined, untyped-decorator]
    def stream() -> StreamingResponse:
        return StreamingResponse(chunks(), media_type="text/plain")

    # Added after the catch-all, so move it in front of it.
    routes = client.app.router.routes  # type: ignore[attr-defined]
    routes.insert(0, routes.pop())
    with client.stream("GET", "/recipes/api/stream-test") as response:
        assert list(response.iter_bytes()) in ([b"one two"], [b"one ", b"two"])


# ---------- Publishing over HTTP ----------
# recipes-dev's database in a rolled-back transaction (test_publish.py's drafts).


@pytest.fixture
def publishing(conn: Conn, web_dist: Path, clock: Clock) -> TestClient:
    return app_client(web_dist, database=OneConnectionDatabase(conn))


def test_more_than_10_publishing_runs_an_hour_are_refused_with_a_clear_message(
    conn: Conn, publishing: TestClient, clock: Clock
) -> None:
    for n in range(10):
        clock.now = n * 60
        assert publishing.post(f"/recipes/api/admin/recipes/{draft(conn)}/publish").status_code == 200

    clock.now = 20 * 60
    recipe_id = draft(conn)
    refused = publishing.post(f"/recipes/api/admin/recipes/{recipe_id}/publish")

    assert refused.status_code == 429
    assert refused.json() == {
        "detail": "Publishing is limited to 10 runs an hour. Try again in 40 minutes."
    }
    assert refused.headers["retry-after"] == str(40 * 60)
    # Refused before it ran: still a draft.
    assert conn.execute("select state from recipes where id = %s", (recipe_id,)).fetchone() == ("draft",)
    clock.now = 60 * 60 + 1
    assert publishing.post(f"/recipes/api/admin/recipes/{recipe_id}/publish").status_code == 200


def test_publishes_that_are_refused_or_fail_are_not_counted(
    conn: Conn, publishing: TestClient, web_dist: Path, clock: Clock
) -> None:
    blocked = draft(conn, yield_=False)
    for _ in range(12):
        assert publishing.post(f"/recipes/api/admin/recipes/{blocked}/publish").status_code == 409
        assert publishing.post("/recipes/api/admin/recipes/999999999/publish").status_code == 404
    unreachable = app_client(web_dist)
    for _ in range(12):
        assert unreachable.post("/recipes/api/admin/recipes/1/publish").status_code == 503
    assert publishing.post(f"/recipes/api/admin/recipes/{draft(conn)}/publish").status_code == 200


def test_publishing_is_counted_per_author_not_per_ip(conn: Conn, publishing: TestClient) -> None:
    for _ in range(10):
        publishing.post(f"/recipes/api/admin/recipes/{draft(conn)}/publish")
    other_ip = TestClient(publishing.app, client=("198.51.100.1", 50000))
    assert other_ip.post(f"/recipes/api/admin/recipes/{draft(conn)}/publish").status_code == 429

    # Another Author has their own 10, for their own Recipe.
    cook = new_author(conn)
    theirs = draft(conn)
    conn.execute("update recipes set author_id = %s where id = %s", (cook.user_id, theirs))
    publishing.app.dependency_overrides[require_author] = lambda: cook  # type: ignore[attr-defined]
    assert publishing.post(f"/recipes/api/admin/recipes/{theirs}/publish").status_code == 200
