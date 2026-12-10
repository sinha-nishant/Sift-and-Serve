"""Waitlist requests (spec §17, #87) and emails to the Admin (#90). recipes-dev's database in a
rolled-back transaction; Turnstile and Resend are fakes."""

from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from fakes import OneConnectionDatabase, admin_id, new_author
from fastapi.testclient import TestClient
from test_publish import draft
from test_share import INDEX_HTML

from recipes_api.auth import AdminAuth
from recipes_api.main import create_app
from recipes_api.notify import Announcements, ResendNotifier, announcement
from recipes_api.publish import publish
from recipes_api.waitlist import Waitlist

Conn = psycopg.Connection[Any]


class FakeVerifier:
    def __init__(self, passes: bool = True) -> None:
        self.passes = passes

    def verify(self, token: str, remote_ip: str | None) -> bool:
        return self.passes and token == "good-token"


def client(conn: Conn, tmp_path: Path, waitlist: Waitlist) -> TestClient:
    (tmp_path / "index.html").write_text(INDEX_HTML)
    return TestClient(
        create_app(
            web_dist=tmp_path, database=OneConnectionDatabase(conn), auth=AdminAuth(verifier=None), waitlist=waitlist
        )
    )


@pytest.fixture
def join(conn: Conn, tmp_path: Path) -> TestClient:
    return client(conn, tmp_path, Waitlist(FakeVerifier(), "site-key"))


def ask(join: TestClient, email: str = "keen@example.com", token: str = "good-token") -> httpx2.Response:
    return join.post("/recipes/api/join", json={"email": email, "name": "Keen Cook", "captchaToken": token})


def test_a_visitor_asks_to_become_an_author(conn: Conn, join: TestClient) -> None:
    assert join.get("/recipes/api/join").json() == {"available": True, "siteKey": "site-key"}

    assert ask(join).status_code == 201

    rows = conn.execute("select name, decided_at from waitlist_requests where email = 'keen@example.com'").fetchall()
    assert rows == [("Keen Cook", None)]


def test_three_requests_a_day_per_address(join: TestClient) -> None:
    for _ in range(3):
        assert ask(join, "Keen@Example.com").status_code == 201

    assert ask(join, "keen@example.com").status_code == 429


def test_turnstile_must_pass(join: TestClient) -> None:
    assert ask(join, token="bad").status_code == 403


def test_off_without_the_turnstile_keys(conn: Conn, tmp_path: Path) -> None:
    off = client(conn, tmp_path, Waitlist(None, None))

    assert off.get("/recipes/api/join").json() == {"available": False, "siteKey": None}
    assert ask(off).status_code == 503


def test_a_bad_address_is_refused(join: TestClient) -> None:
    assert ask(join, "not an address").status_code == 422


def test_the_join_page_is_the_web_app(join: TestClient) -> None:
    page = join.get("/recipes/join")

    assert page.status_code == 200
    assert "<html" in page.text


# ---------- emails to the Admin ----------


class FakeNotifier:
    configured = True

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, to: str, subject: str, text: str) -> None:
        self.sent.append((to, subject, text))


def test_another_authors_publish_emails_the_admin(conn: Conn) -> None:
    cook = new_author(conn, "A Cook")
    recipe_id = draft(conn)
    conn.execute("update recipes set author_id = %s where id = %s", (cook.user_id, recipe_id))
    publish(conn, recipe_id)
    notifier = FakeNotifier()

    Announcements(OneConnectionDatabase(conn), notifier, submit=lambda task: task()).published(recipe_id)

    assert len(notifier.sent) == 1
    _, subject, text = notifier.sent[0]
    assert subject.startswith("Published: ")
    assert "A Cook published" in text and "/recipes/" in text


def test_the_admins_own_publish_sends_nothing(conn: Conn) -> None:
    recipe_id = draft(conn)
    publish(conn, recipe_id)

    assert announcement(conn, recipe_id) is None


def test_the_admins_publish_of_another_authors_recipe_sends_nothing(conn: Conn) -> None:
    cook = new_author(conn, "A Cook")
    recipe_id = draft(conn)
    conn.execute("update recipes set author_id = %s where id = %s", (cook.user_id, recipe_id))
    publish(conn, recipe_id)

    assert announcement(conn, recipe_id, by=admin_id(conn)) is None
    assert announcement(conn, recipe_id, by=cook.user_id) is not None


def test_a_failed_email_never_raises(conn: Conn) -> None:
    class Broken:
        configured = True

        def send(self, to: str, subject: str, text: str) -> None:
            raise RuntimeError("down")

    cook = new_author(conn, "A Cook")
    recipe_id = draft(conn)
    conn.execute("update recipes set author_id = %s where id = %s", (cook.user_id, recipe_id))
    publish(conn, recipe_id)

    Announcements(OneConnectionDatabase(conn), Broken(), submit=lambda task: task()).published(recipe_id)


def test_resend_sends_plain_text_with_the_key() -> None:
    seen: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"id": "email-1"})

    notifier = ResendNotifier("re_test", "Recipes <notify@example.com>", httpx2.Client(transport=httpx2.MockTransport(answer)))
    notifier.send("admin@example.com", "Published: Brownies", "A Cook published Brownies.")

    assert str(seen[0].url) == "https://api.resend.com/emails"
    assert seen[0].headers["Authorization"] == "Bearer re_test"


def test_without_resend_keys_it_logs_instead(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO", logger="uvicorn.error"):
        ResendNotifier(None, None).send("admin@example.com", "Published: Brownies", "text")

    assert "Email not sent" in caplog.text
