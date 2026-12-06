"""FastAPI's connection to Supabase Postgres (spec §2).

FastAPI is the only thing that reads or writes the database: it connects straight to Postgres
as `postgres`, which bypasses row-level security, while `anon` and `authenticated` (the data
API's roles) get nothing.

The driver is psycopg 3 with psycopg_pool: the routes are plain `def` functions that FastAPI
runs in its thread pool, so a synchronous driver fits without an event-loop rewrite, and its
`conn.transaction()` savepoints let tests run inside one transaction that is rolled back.

Which URL: SUPABASE_DIRECT_DB_URL (the direct connection, IPv6 only), or
SUPABASE_SESSION_POOLER_DB_URL (Supavisor's session pooler, the IPv4 fallback) when the direct
one is empty or USE_SESSION_POOLER=1. Both are session-level connections, so psycopg's
automatic prepared statements are safe. Supavisor's *transaction* pooler (port 6543) would need
`prepare_threshold=None`; don't use it.

The URLs hold the database password: never log them or put them in an error message.
"""

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

import psycopg
from psycopg_pool import ConnectionPool

logger = logging.getLogger("uvicorn.error")

DIRECT_URL = "SUPABASE_DIRECT_DB_URL"
POOLER_URL = "SUPABASE_SESSION_POOLER_DB_URL"
USE_POOLER = "USE_SESSION_POOLER"


class DatabaseUrl(str):
    """A database URL whose repr hides it, so tracebacks that show arguments don't print it."""

    def __repr__(self) -> str:
        return "DatabaseUrl('<redacted>')"


def database_url(env: Mapping[str, str]) -> DatabaseUrl | None:
    """The URL to connect with, or None if neither is set."""
    if env.get(USE_POOLER) == "1":
        url = env.get(POOLER_URL)
    else:
        url = env.get(DIRECT_URL) or env.get(POOLER_URL)
    return DatabaseUrl(url) if url else None


class DatabaseNotConfigured(psycopg.OperationalError):
    """Neither database URL is set."""


class Database:
    """A small pool of connections. `open()` at startup, `close()` at shutdown."""

    def __init__(self, url: str | None) -> None:
        self._pool = (
            ConnectionPool(
                url,
                open=False,
                min_size=1,
                max_size=4,
                # Supabase may drop idle connections (and pauses quiet projects, spec §13):
                # check each one before handing it out.
                check=ConnectionPool.check_connection,
                kwargs={"connect_timeout": 5, "sslmode": "require"},
                name="recipes",
            )
            if url
            else None
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Database":
        return cls(database_url(env))

    def open(self) -> None:
        # Don't wait for the first connection: the app starts (and its health endpoint says
        # 503) even when the database is down.
        if self._pool is not None:
            self._pool.open(wait=False)

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()

    @contextmanager
    def connection(self, timeout: float = 10.0) -> Iterator[psycopg.Connection]:
        """A connection in a transaction: committed if the block succeeds, else rolled back."""
        if self._pool is None:
            raise DatabaseNotConfigured(f"set {DIRECT_URL} or {POOLER_URL}")
        with self._pool.connection(timeout=timeout) as conn:
            yield conn

    def is_reachable(self, timeout: float = 3.0) -> bool:
        try:
            with self.connection(timeout=timeout) as conn:
                conn.execute("select 1")
        except psycopg.Error as exc:
            # The class name only: psycopg's messages can name the host.
            logger.warning("Database unreachable: %s", type(exc).__name__)
            return False
        return True
