"""The Admin's Authors page (spec §17, #86, #91): Invitations, accepting one on the first
request, revoking, and removing an Author. recipes-dev's database in a rolled-back transaction;
Supabase Auth's invite is a fake."""

import uuid
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from fakes import OneConnectionDatabase, new_author, the_admin
from fastapi.testclient import TestClient
from test_publish import draft
from test_share import INDEX_HTML

from recipes_api.auth import AdminAuth, Author, DatabaseAuthors, require_author
from recipes_api.invitations import WELCOME_URL, InviteFailed, SupabaseInviter
from recipes_api.main import create_app
from recipes_api.publish import publish
from recipes_api.working_copy import create_from_paste

Conn = psycopg.Connection[Any]

API = "/recipes/api/admin"


class FakeInviter:
    def __init__(self, fails: InviteFailed | None = None) -> None:
        self.sent: list[tuple[str, str]] = []
        self.links: list[tuple[str, str]] = []
        self.user_ids: list[str] = []
        self.fails = fails

    def invite(self, email: str, redirect_to: str) -> str:
        if self.fails is not None:
            raise self.fails
        self.sent.append((email, redirect_to))
        user_id = str(uuid.uuid4())
        self.user_ids.append(user_id)
        return user_id

    def send_link(self, email: str, redirect_to: str) -> None:
        if self.fails is not None:
            raise self.fails
        self.links.append((email, redirect_to))


class Page:
    def __init__(self, conn: Conn, tmp_path: Path, inviter: FakeInviter) -> None:
        (tmp_path / "index.html").write_text(INDEX_HTML)
        self.database = OneConnectionDatabase(conn)
        self.app = create_app(
            web_dist=tmp_path, database=self.database, auth=AdminAuth(verifier=None), inviter=inviter
        )
        self.client = TestClient(self.app)

    def as_(self, author: Author) -> TestClient:
        self.app.dependency_overrides[require_author] = lambda: author
        return self.client


@pytest.fixture
def inviter() -> FakeInviter:
    return FakeInviter()


@pytest.fixture
def page(conn: Conn, tmp_path: Path, inviter: FakeInviter) -> Page:
    return Page(conn, tmp_path, inviter)


@pytest.fixture
def admin(conn: Conn) -> Author:
    return the_admin(conn)


def test_the_admin_invites_someone_with_a_byline(page: Page, inviter: FakeInviter, admin: Author) -> None:
    sent = page.as_(admin).post(f"{API}/invitations", json={"email": " new@example.com ", "byline": "A Newcomer"})

    assert sent.status_code == 201
    assert sent.json()["invitation"]["byline"] == "A Newcomer"
    assert inviter.sent == [("new@example.com", WELCOME_URL)]
    listed = page.as_(admin).get(f"{API}/authors").json()
    assert [(i["email"], i["byline"]) for i in listed["invitations"]] == [("new@example.com", "A Newcomer")]


def test_an_invited_user_becomes_an_author_on_their_first_request(page: Page, inviter: FakeInviter, admin: Author) -> None:
    page.as_(admin).post(f"{API}/invitations", json={"email": "new@example.com", "byline": "A Newcomer"})

    found = DatabaseAuthors(page.database).find(inviter.user_ids[0])

    assert found is not None and found.byline == "A Newcomer" and not found.is_admin
    listed = page.as_(admin).get(f"{API}/authors").json()
    assert listed["invitations"] == []
    assert "A Newcomer" in [a["byline"] for a in listed["authors"]]


def test_a_revoked_invitation_makes_no_author(page: Page, inviter: FakeInviter, admin: Author) -> None:
    sent = page.as_(admin).post(f"{API}/invitations", json={"email": "new@example.com", "byline": "A Newcomer"})

    revoked = page.as_(admin).post(f"{API}/invitations/{sent.json()['invitation']['id']}/revoke")

    assert revoked.status_code == 200
    assert DatabaseAuthors(page.database).find(inviter.user_ids[0]) is None
    assert page.as_(admin).post(f"{API}/invitations/{sent.json()['invitation']['id']}/revoke").status_code == 404


def test_one_open_invitation_per_address(page: Page, admin: Author) -> None:
    page.as_(admin).post(f"{API}/invitations", json={"email": "new@example.com", "byline": "A Newcomer"})

    again = page.as_(admin).post(f"{API}/invitations", json={"email": "NEW@example.com", "byline": "Again"})

    assert again.status_code == 409


def test_a_failed_invite_leaves_no_invitation(conn: Conn, tmp_path: Path, admin: Author) -> None:
    page = Page(conn, tmp_path, FakeInviter(InviteFailed(409, "That address already has an account.")))

    sent = page.as_(admin).post(f"{API}/invitations", json={"email": "taken@example.com", "byline": "Taken"})

    assert sent.status_code == 409
    assert sent.json()["detail"] == "That address already has an account."
    assert page.as_(admin).get(f"{API}/authors").json()["invitations"] == []


def test_a_bad_address_is_refused(page: Page, admin: Author) -> None:
    sent = page.as_(admin).post(f"{API}/invitations", json={"email": "not an address", "byline": "X"})

    assert sent.status_code == 422


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/authors"),
        ("post", "/invitations"),
        ("post", "/invitations/1/revoke"),
        ("post", "/authors/00000000-0000-0000-0000-000000000000/remove"),
        ("post", "/waitlist/1/approve"),
        ("post", "/waitlist/1/decline"),
    ],
)
def test_only_the_admin_manages_authors(conn: Conn, page: Page, method: str, path: str) -> None:
    cook = new_author(conn, "A Cook")

    client = page.as_(cook)
    answer = client.get(f"{API}{path}") if method == "get" else client.post(f"{API}{path}", json={"email": "x@example.com", "byline": "X"})

    assert answer.status_code == 403


def waiting_request(conn: Conn, email: str = "keen@example.com", name: str = "Keen Cook") -> int:
    row = conn.execute(
        "insert into waitlist_requests (email, name) values (%s, %s) returning id", (email, name)
    ).fetchone()
    assert row is not None
    request_id: int = row[0]
    return request_id


def decision(conn: Conn, request_id: int) -> tuple[bool, bool | None]:
    row = conn.execute(
        "select decided_at is not null, approved from waitlist_requests where id = %s", (request_id,)
    ).fetchone()
    assert row is not None
    return row[0], row[1]


def test_approving_a_waitlist_request_invites_them_with_their_name(
    conn: Conn, page: Page, inviter: FakeInviter, admin: Author
) -> None:
    request_id = waiting_request(conn)

    approved = page.as_(admin).post(f"{API}/waitlist/{request_id}/approve")

    assert approved.status_code == 201
    assert inviter.sent == [("keen@example.com", WELCOME_URL)]
    assert decision(conn, request_id) == (True, True)
    listed = page.as_(admin).get(f"{API}/authors").json()
    assert [(i["email"], i["byline"]) for i in listed["invitations"]] == [("keen@example.com", "Keen Cook")]


def test_the_admin_can_change_the_byline_when_approving(conn: Conn, page: Page, admin: Author) -> None:
    request_id = waiting_request(conn)

    approved = page.as_(admin).post(f"{API}/waitlist/{request_id}/approve", json={"byline": "K. Cook"})

    assert approved.json()["invitation"]["byline"] == "K. Cook"


def test_declining_a_waitlist_request_sends_nothing(
    conn: Conn, page: Page, inviter: FakeInviter, admin: Author
) -> None:
    request_id = waiting_request(conn)

    declined = page.as_(admin).post(f"{API}/waitlist/{request_id}/decline")

    assert declined.status_code == 200
    assert inviter.sent == [] and inviter.links == []
    assert decision(conn, request_id) == (True, False)
    assert page.as_(admin).get(f"{API}/authors").json()["invitations"] == []


def test_a_decided_request_cant_be_decided_again(conn: Conn, page: Page, admin: Author) -> None:
    request_id = waiting_request(conn)
    page.as_(admin).post(f"{API}/waitlist/{request_id}/decline")

    assert page.as_(admin).post(f"{API}/waitlist/{request_id}/approve").status_code == 404
    assert page.as_(admin).post(f"{API}/waitlist/{request_id}/decline").status_code == 404


def test_removing_an_author_puts_their_recipes_away(conn: Conn, page: Page, admin: Author) -> None:
    cook = new_author(conn, "A Cook")
    live = draft(conn)
    publish(conn, live)
    conn.execute("update recipes set author_id = %s where id = %s", (cook.user_id, live))
    waiting = create_from_paste(conn, "Second", cook.user_id)

    removed = page.as_(admin).post(f"{API}/authors/{cook.user_id}/remove")

    assert removed.status_code == 200
    states = conn.execute(
        "select state from recipes where id = any(%s)", ([live, waiting],)
    ).fetchall()
    assert {s for (s,) in states} == {"archived"}
    found = DatabaseAuthors(page.database).find(cook.user_id)
    assert found is not None and found.removed
    listed = page.as_(admin).get(f"{API}/authors").json()["authors"]
    assert next(a for a in listed if a["user_id"] == cook.user_id)["removed_at"] is not None


def test_the_admin_cant_remove_themself(page: Page, admin: Author) -> None:
    assert page.as_(admin).post(f"{API}/authors/{admin.user_id}/remove").status_code == 409


def test_removing_no_one(page: Page, admin: Author) -> None:
    assert page.as_(admin).post(f"{API}/authors/{uuid.uuid4()}/remove").status_code == 404
    assert page.as_(admin).post(f"{API}/authors/not-a-uuid/remove").status_code == 404


def _inviter(status: int, body: dict[str, Any] | None = None) -> tuple[SupabaseInviter, list[httpx2.Request]]:
    seen: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(status, json=body or {})

    http = httpx2.Client(transport=httpx2.MockTransport(answer))
    return SupabaseInviter("https://project.supabase.co/", "secret", http), seen


def test_supabase_invite_sends_the_welcome_link() -> None:
    inviter, seen = _inviter(200, {"id": "user-1"})

    assert inviter.invite("new@example.com", WELCOME_URL) == "user-1"
    assert str(seen[0].url).startswith("https://project.supabase.co/auth/v1/invite?redirect_to=")
    assert seen[0].headers["apikey"] == "secret"


def test_supabase_invite_of_an_existing_account_is_a_conflict() -> None:
    inviter, _ = _inviter(422)

    with pytest.raises(InviteFailed) as failed:
        inviter.invite("old@example.com", WELCOME_URL)
    assert failed.value.status == 409


def test_invitations_need_the_secret_key() -> None:
    with pytest.raises(InviteFailed) as failed:
        SupabaseInviter(None, None).invite("new@example.com", WELCOME_URL)
    assert failed.value.status == 503


# ---------- re-inviting an address that already has a Supabase user ----------


def _supabase_user(conn: Conn, email: str) -> str:
    user_id = str(uuid.uuid4())
    conn.execute(
        "insert into auth.users (id, email, aud, role) values (%s, %s, 'authenticated', 'authenticated')",
        (user_id, email),
    )
    return user_id


def test_a_removed_author_is_reinvited_with_a_set_password_link(
    conn: Conn, page: Page, inviter: FakeInviter, admin: Author
) -> None:
    user_id = _supabase_user(conn, "back@example.com")
    conn.execute("insert into authors (user_id, byline, removed_at) values (%s, 'Old Name', now())", (user_id,))

    sent = page.as_(admin).post(f"{API}/invitations", json={"email": "Back@example.com", "byline": "New Name"})

    assert sent.status_code == 201
    assert inviter.sent == []
    assert inviter.links == [("Back@example.com", WELCOME_URL)]
    found = DatabaseAuthors(page.database).find(user_id)
    assert found is not None and found.byline == "New Name" and not found.removed


def test_a_current_author_isnt_invited_again(conn: Conn, page: Page, inviter: FakeInviter, admin: Author) -> None:
    user_id = _supabase_user(conn, "here@example.com")
    conn.execute("insert into authors (user_id, byline) values (%s, 'Here Already')", (user_id,))

    sent = page.as_(admin).post(f"{API}/invitations", json={"email": "here@example.com", "byline": "Again"})

    assert sent.status_code == 409
    assert sent.json()["detail"] == "That address is already an Author."
    assert inviter.sent == [] and inviter.links == []


def test_supabase_send_link_uses_the_password_email() -> None:
    inviter, seen = _inviter(200)

    inviter.send_link("old@example.com", WELCOME_URL)

    assert str(seen[0].url).startswith("https://project.supabase.co/auth/v1/recover?redirect_to=")
