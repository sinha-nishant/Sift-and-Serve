"""Fixtures for tests that use recipes-dev (never production): its database and its Auth.

The URLs come from the environment, or else from the repo's `.env` (read here, not put in
os.environ, so other tests and the servers they start don't see them). Without either, the
database tests are skipped. Each test runs in one transaction that is rolled back, so nothing
it writes is kept.
"""

import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import psycopg
import pytest
from dotenv import dotenv_values

from recipes_api.db import DIRECT_URL, POOLER_URL, DatabaseUrl, database_url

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
    names = ["SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "AUTHOR_USER_ID"]
    missing = [name for name in names if not env.get(name)]
    if missing:
        pytest.skip(f"set {', '.join(missing)} (recipes-dev) in .env")
    return {name: env[name] for name in names}
