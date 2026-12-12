"""Recipe chat's switch and config (spec-reader-chat §5.2 `chat/config`, §4 Kill switch, §10.1,
§10.6): who sees chat, with what counts, and the Admin's switch in the Kitchen.
recipes-dev's database in a rolled-back transaction, the sign-in check overridden, no AI."""

import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import OneConnectionDatabase, new_author, the_admin
from fastapi.testclient import TestClient
from test_pending import published
from test_publish import recipe_row

from recipes_api import chat_limits, chat_settings
from recipes_api.auth import AdminAuth, Author, optional_author, require_author
from recipes_api.chat_settings import ChatConfig
from recipes_api.db import Database
from recipes_api.main import create_app
from recipes_api.processing import Processing
from recipes_api.revisions import Revisions

Conn = psycopg.Connection[Any]

KEY = f"test-signing-key-{uuid.uuid4()}"
CONFIGURED = ChatConfig(signing_key=KEY, site_key="site-key", secret_key="secret", has_ai_key=True)
NOT_CONFIGURED = ChatConfig(signing_key=KEY, site_key="site-key", secret_key=None, has_ai_key=True)
# The TestClient's peer address.
TEST_HOST = "testclient"


def client_for(
    database: Database, tmp_path: Path, caller: Author | None, config: ChatConfig = CONFIGURED
) -> TestClient:
    app = create_app(
        web_dist=tmp_path,
        database=database,
        auth=AdminAuth(verifier=None),
        processing=Processing(database, None, None),
        revisions=Revisions(database, None, None, None, submit=lambda t: t()),
        chat_config=config,
    )
    app.dependency_overrides[optional_author] = lambda: caller
    if caller is not None:
        app.dependency_overrides[require_author] = lambda: caller
    return TestClient(app)


def config_of(client: TestClient, slug: str) -> Any:
    response = client.get(f"/recipes/api/recipes/{slug}/chat/config")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def published_slug(conn: Conn) -> str:
    slug: str = recipe_row(conn, published(conn))[1]
    return slug


def calls(conn: Conn, count: int, *, account_id: str | None = None, client: str | None = None, hours_ago: float = 1) -> None:
    for _ in range(count):
        conn.execute(
            "insert into chat_calls (chat_key, account_id, client_key, kind, outcome, started_at)"
            " values (%s, %s, %s, 'message', 'done', now() - make_interval(secs => %s))",
            (f"test-{uuid.uuid4()}", account_id, client, hours_ago * 3600),
        )


@pytest.fixture
def database(conn: Conn) -> Database:
    return OneConnectionDatabase(conn)


# ---------- chat/config ----------


def test_an_unpublished_slug_is_404(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)
    client = client_for(database, tmp_path, None)

    assert client.get(f"/recipes/api/recipes/no-such-{uuid.uuid4()}/chat/config").status_code == 404


def test_with_the_switch_off_chat_is_not_available(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, False)

    body = config_of(client_for(database, tmp_path, None), published_slug(conn))

    assert (body["available"], body["siteKey"]) == (False, None)


def test_on_but_not_configured_is_not_available(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)

    body = config_of(client_for(database, tmp_path, None, NOT_CONFIGURED), published_slug(conn))

    assert (body["available"], body["siteKey"]) == (False, None)


def test_on_and_configured_is_available_with_the_site_key(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)

    body = config_of(client_for(database, tmp_path, None), published_slug(conn))

    assert body == {
        "available": True,
        "siteKey": "site-key",
        "day_used": 0,
        "day_limit": chat_limits.DAY_LIMIT,
        "next_free_in_hours": None,
    }


def test_anonymous_callers_are_counted_by_their_ips_hmac(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)
    calls(conn, 3, client=chat_limits.client_hmac(KEY, TEST_HOST))
    calls(conn, 2, client=chat_limits.client_hmac(KEY, "203.0.113.9"))
    # Older than a day, or free: not counted.
    calls(conn, 1, client=chat_limits.client_hmac(KEY, TEST_HOST), hours_ago=25)

    body = config_of(client_for(database, tmp_path, None), published_slug(conn))

    assert body["day_used"] == 3


def test_signed_in_callers_are_counted_by_account(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)
    cook = new_author(conn)
    calls(conn, 4, account_id=cook.user_id)
    calls(conn, 2, client=chat_limits.client_hmac(KEY, TEST_HOST))

    body = config_of(client_for(database, tmp_path, cook), published_slug(conn))

    assert body["day_used"] == 4


def test_the_admin_gets_no_counts(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)
    admin = the_admin(conn)
    calls(conn, 2, account_id=admin.user_id)

    body = config_of(client_for(database, tmp_path, admin), published_slug(conn))

    assert body["available"] is True
    assert (body["day_used"], body["day_limit"], body["next_free_in_hours"]) == (None, None, None)


def test_at_the_limit_it_says_when_the_next_call_is_free(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, True)
    cook = new_author(conn)
    calls(conn, 1, account_id=cook.user_id, hours_ago=20.2)
    calls(conn, chat_limits.DAY_LIMIT - 1, account_id=cook.user_id, hours_ago=1)

    body = config_of(client_for(database, tmp_path, cook), published_slug(conn))

    assert body["day_used"] == chat_limits.DAY_LIMIT
    assert body["next_free_in_hours"] == 4


def test_under_the_limit_there_is_no_wait(conn: Conn) -> None:
    cook = str(uuid.uuid4())
    calls(conn, chat_limits.DAY_LIMIT - 1, account_id=cook)

    assert chat_limits.next_free_in_hours(conn, account_id=cook) is None


def test_uncounted_calls_dont_count(conn: Conn) -> None:
    cook = str(uuid.uuid4())
    calls(conn, 2, account_id=cook)
    conn.execute("update chat_calls set counted = false where account_id = %s", (cook,))

    assert chat_limits.day_used(conn, account_id=cook) == 0


# ---------- the Admin's switch ----------


def test_the_admin_reads_and_flips_the_switch(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, False)
    client = client_for(database, tmp_path, the_admin(conn))
    slug = published_slug(conn)

    assert client.get("/recipes/api/admin/chat").json() == {"enabled": False, "configured": True}

    turned_on = client.put("/recipes/api/admin/chat", json={"enabled": True})

    assert turned_on.status_code == 200
    assert turned_on.json() == {"enabled": True, "configured": True}
    assert chat_settings.enabled(conn) is True
    assert config_of(client, slug)["available"] is True

    client.put("/recipes/api/admin/chat", json={"enabled": False})
    assert config_of(client, slug)["available"] is False


def test_the_switch_says_when_chat_isnt_configured(conn: Conn, database: Database, tmp_path: Path) -> None:
    client = client_for(database, tmp_path, the_admin(conn), NOT_CONFIGURED)

    assert client.get("/recipes/api/admin/chat").json()["configured"] is False


def test_another_author_cant_see_or_flip_the_switch(conn: Conn, database: Database, tmp_path: Path) -> None:
    chat_settings.set_enabled(conn, False)
    client = client_for(database, tmp_path, new_author(conn))

    assert client.get("/recipes/api/admin/chat").status_code == 403
    assert client.put("/recipes/api/admin/chat", json={"enabled": True}).status_code == 403
    assert chat_settings.enabled(conn) is False


# ---------- without a database ----------


def test_a_database_that_doesnt_answer_is_503(tmp_path: Path) -> None:
    client = client_for(Database(None), tmp_path, None)

    response = client.get("/recipes/api/recipes/brownies/chat/config")

    assert response.status_code == 503
    assert response.json() == {"detail": "Can't reach the database. Try again shortly."}


def test_the_switch_is_503_without_a_database(tmp_path: Path) -> None:
    admin = Author(str(uuid.uuid4()), None, byline="Admin", is_admin=True)
    client = client_for(Database(None), tmp_path, admin)

    assert client.get("/recipes/api/admin/chat").status_code == 503
    assert client.put("/recipes/api/admin/chat", json={"enabled": True}).status_code == 503


def test_chat_is_configured_only_with_every_key() -> None:
    env = {
        "CHAT_SIGNING_KEY": "k",
        "TURNSTILE_SITE_KEY": "s",
        "TURNSTILE_SECRET_KEY": "t",
        "OPENROUTER_KEY": "o",
    }

    assert ChatConfig.from_env(env).configured
    for name in env:
        assert not ChatConfig.from_env({**env, name: ""}).configured
