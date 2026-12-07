"""Which database URL FastAPI connects with, and the health endpoint against a real database."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recipes_api.db import Database, DatabaseUrl, database_url
from recipes_api.main import create_app

DIRECT = "postgresql://postgres:direct-secret@db.example.test:5432/postgres"
POOLER = "postgresql://postgres.ref:pooler-secret@pooler.example.test:5432/postgres"
# Nothing listens on port 1, so connecting fails at once.
UNREACHABLE = "postgresql://postgres@127.0.0.1:1/postgres"


def test_prefers_the_direct_connection() -> None:
    env = {"SUPABASE_DIRECT_DB_URL": DIRECT, "SUPABASE_SESSION_POOLER_DB_URL": POOLER}

    assert database_url(env) == DIRECT


def test_falls_back_to_the_session_pooler_when_direct_is_empty() -> None:
    env = {"SUPABASE_DIRECT_DB_URL": "", "SUPABASE_SESSION_POOLER_DB_URL": POOLER}

    assert database_url(env) == POOLER


def test_use_session_pooler_picks_the_pooler() -> None:
    env = {
        "SUPABASE_DIRECT_DB_URL": DIRECT,
        "SUPABASE_SESSION_POOLER_DB_URL": POOLER,
        "USE_SESSION_POOLER": "1",
    }

    assert database_url(env) == POOLER


def test_no_url_set() -> None:
    assert database_url({}) is None


def test_the_url_never_shows_in_a_repr() -> None:
    url = database_url({"SUPABASE_DIRECT_DB_URL": DIRECT})

    assert "secret" not in repr(url)
    assert "secret" not in repr([url])


def health(database: Database, tmp_path: Path, method: str = "GET") -> tuple[int, object]:
    # `with` runs the app's lifespan, which opens and closes the pool.
    with TestClient(create_app(web_dist=tmp_path, database=database)) as client:
        response = client.request(method, "/recipes/api/health")
    return response.status_code, response.json() if method == "GET" else None


def test_health_is_503_when_the_database_is_unreachable(tmp_path: Path) -> None:
    status, body = health(Database(UNREACHABLE), tmp_path)

    assert status == 503
    assert body == {"status": "unavailable", "database": "unreachable", "renderer": "off"}


def test_health_is_503_when_no_database_is_configured(tmp_path: Path) -> None:
    status, body = health(Database(None), tmp_path)

    assert status == 503
    assert body == {"status": "unavailable", "database": "unreachable", "renderer": "off"}


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_health_reports_recipes_dev_reachable(
    db_url: DatabaseUrl, tmp_path: Path, method: str
) -> None:
    status, body = health(Database(db_url), tmp_path, method)

    assert status == 200
    if method == "GET":
        assert body == {"status": "ok", "database": "reachable", "renderer": "off"}
