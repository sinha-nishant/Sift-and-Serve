"""Fixtures for tests that use recipes-dev (never production): its database and its Auth.

The URLs come from the environment, or else from the repo's `.env` (read here, not put in
os.environ, so other tests and the servers they start don't see them). Without either, the
database tests are skipped. Each test runs in one transaction that is rolled back, so nothing
it writes is kept.
"""

import os
import re
from collections.abc import Iterator, Mapping
from functools import cache
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from dotenv import dotenv_values
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from recipes_api.db import DIRECT_URL, POOLER_URL, DatabaseUrl, database_url
from recipes_api import replies

REPO_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def _env() -> Mapping[str, str]:
    from_file = {k: v for k, v in dotenv_values(REPO_ENV_FILE).items() if v is not None}
    return {**from_file, **os.environ}


@pytest.fixture(scope="session")
def db_url() -> DatabaseUrl:
    url = database_url(_env())
    if url is None:
        pytest.skip(f"no database URL: set {DIRECT_URL} or {POOLER_URL} (recipes-dev) in .env")
    return url


@pytest.fixture
def conn(db_url: DatabaseUrl) -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(db_url, connect_timeout=10, sslmode="require") as conn:
        with conn.transaction(force_rollback=True):
            yield conn


@pytest.fixture(scope="session")
def supabase_env() -> Mapping[str, str]:
    """recipes-dev's Supabase settings (test_auth_supabase.py), or skip."""
    env = _env()
    names = ["SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY"]
    missing = [name for name in names if not env.get(name)]
    if missing:
        pytest.skip(f"set {', '.join(missing)} (recipes-dev) in .env")
    return {name: env[name] for name in names}


# ---------- every JSON reply matches its route's model ----------


@cache
def _operations(app: FastAPI) -> list[tuple[re.Pattern[str], str, dict[str, Any]]]:
    """The app's operations as its OpenAPI document has them, in its routes' order: the path
    as a pattern, the method and what it answers."""
    found = []
    for path, operations in app.openapi()["paths"].items():
        pattern = re.compile("^" + re.sub(r"\\{[^}]+\\}", "[^/]+", re.escape(path)) + "$")
        found += [(pattern, method.upper(), op["responses"]) for method, op in operations.items()]
    return found


def _reply_model(app: FastAPI, method: str, path: str, status: int) -> Any:
    """The model the document says answers `status`, or None when the route isn't in it."""
    for pattern, op_method, responses in _operations(app):
        if op_method != method or not pattern.match(path):
            continue
        declared = responses.get(str(status)) or (responses.get("default") if status >= 400 else None)
        assert declared is not None, f"{method} {path} answered {status}, which its route doesn't declare"
        ref = declared["content"]["application/json"]["schema"].get("$ref", "")
        model = getattr(replies, ref.rsplit("/", 1)[-1], None)
        # FastAPI's own 422 (HTTPValidationError) is an ApiError too.
        return model if model is not None else replies.ApiError
    return None


@pytest.fixture(autouse=True)
def replies_match_their_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """The OpenAPI document (and so web/src/api-types.ts) says what each route answers
    (recipes_api/replies.py). The routes return their JSON as it is, so here every JSON reply a
    test gets from a route in the document is checked against the model for its status."""
    request = TestClient.request

    def checked(self: TestClient, method: str, url: Any, *args: Any, **kwargs: Any) -> httpx2.Response:
        response = request(self, method, url, *args, **kwargs)
        if isinstance(self.app, FastAPI) and response.headers.get("content-type") == "application/json":
            model = _reply_model(self.app, method.upper(), response.request.url.path, response.status_code)
            if model is not None:
                TypeAdapter(model).validate_python(response.json())
        return response

    monkeypatch.setattr(TestClient, "request", checked)
