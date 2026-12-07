"""The Admin API's Processing routes: "Process my recipe" and the draft page's 5 s check.
recipes-dev's database in a rolled-back transaction, a fake AI, the Author's check overridden
(test_auth.py covers the check itself)."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import Answer, FakeAI, OneConnectionDatabase, parsed, source
from fastapi.testclient import TestClient

from recipes_api.auth import AdminAuth, Author, require_author
from recipes_api.db import Database
from recipes_api.main import create_app
from recipes_api.processing import Processing

Conn = psycopg.Connection[Any]


def app_client(tmp_path: Path, database: Database, processing: Processing) -> TestClient:
    app = create_app(
        web_dist=tmp_path,
        database=database,
        auth=AdminAuth(verifier=None, author_user_id=None),
        processing=processing,
    )
    app.dependency_overrides[require_author] = lambda: Author("author", "author@example.com")
    return TestClient(app)


@pytest.fixture
def queued() -> list[Any]:
    return []


@pytest.fixture
def client(conn: Conn, tmp_path: Path, queued: list[Any]) -> TestClient:
    database = OneConnectionDatabase(conn)
    ai = FakeAI([Answer.of(parsed("pao-de-queijo"))])
    return app_client(tmp_path, database, Processing(database, ai, submit=queued.append))


def test_processing_a_paste_answers_at_once_and_the_draft_page_follows_it(
    client: TestClient, queued: list[Any]
) -> None:
    started = client.post("/recipes/api/admin/recipes", json={"text": source("pao-de-queijo")})
    assert started.status_code == 202
    assert started.headers["cache-control"] == "no-store"
    recipe_id = started.json()["id"]

    waiting = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()
    assert waiting["recipe"]["state"] == "draft"
    assert waiting["processing"]["state"] == "waiting"
    assert waiting["processing"]["estimate_seconds"] == 60
    assert waiting["working_copy"] is None

    queued.pop()()  # the background task
    done = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()

    assert done["processing"]["state"] == "done"
    assert done["processing"]["progress"] == "Ingredients: 11 · Links: 18 · Steps: 8"
    assert done["recipe"]["title"] == "Pão de Queijo"
    assert done["recipe"]["slug"].startswith("pao-de-queijo")
    draft = done["working_copy"]
    assert draft["title"] == "Pão de Queijo"
    assert [e["name"] for e in draft["equipment"] if e["is_base_pan"]] == ["half sheet pan"]
    assert draft["groups"][0]["lines"][0] == {
        "item": "Tapioca flour",
        "brand": "",
        "amount": "260 g (2¼ cups)",
        "prep_note": "",
        "substitution_note": "",
        "optional": False,
    }
    assert draft["method"][0]["text"] == "Preheat oven to {r2}."
    assert draft["references"]["r2"] == {"kind": "temperature", "label": "400°F (200°C)"}
    assert draft["times"] == [
        {"kind": "prep", "text": "15–20 minutes"},
        {"kind": "bake", "text": "15–18 minutes"},
    ]
    assert "Missing yield" in draft["issues"]["must_fix"]


def test_an_empty_paste_is_refused(client: TestClient) -> None:
    response = client.post("/recipes/api/admin/recipes", json={"text": "  \n "})
    assert response.status_code == 422
    assert response.json() == {"detail": "Paste a recipe first."}


def test_a_huge_paste_is_refused(client: TestClient) -> None:
    response = client.post("/recipes/api/admin/recipes", json={"text": "x" * 50_001})
    assert response.status_code == 422


def test_an_unknown_recipe_is_404(client: TestClient) -> None:
    assert client.get("/recipes/api/admin/recipes/-1").status_code == 404


def test_without_an_ai_key_processing_is_503(conn: Conn, tmp_path: Path) -> None:
    database = OneConnectionDatabase(conn)
    client = app_client(tmp_path, database, Processing(database, None, submit=lambda t: t()))
    response = client.post("/recipes/api/admin/recipes", json={"text": "Brownies"})
    assert response.status_code == 503


def test_the_routes_need_the_author(tmp_path: Path) -> None:
    app = create_app(
        web_dist=tmp_path,
        database=Database(None),
        auth=AdminAuth(verifier=None, author_user_id=None),
        processing=Processing(Database(None), None, submit=lambda t: t()),
    )
    client = TestClient(app)
    # Not configured: refused before any route runs (503, never a pass).
    assert client.post("/recipes/api/admin/recipes", json={"text": "x"}).status_code == 503
    assert client.get("/recipes/api/admin/recipes/1").status_code == 503
