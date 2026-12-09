"""Recipes in the database (spec §3, the `recipes` table).

Functions take a connection from `Database.connection()` and run in its transaction, which
the caller commits. There is no delete: Recipes are only unpublished or archived.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

import psycopg
from psycopg import errors
from psycopg.rows import dict_row

_COLUMNS = "id, title, slug, state, category_id, first_published_at, created_at"
_SLUG_CONSTRAINT = "recipes_slug_key"


class RecipeState(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    UNPUBLISHED = "unpublished"
    ARCHIVED = "archived"


@dataclass(frozen=True)
class Recipe:
    id: int
    title: str
    slug: str
    state: RecipeState
    category_id: int | None
    first_published_at: datetime | None
    created_at: datetime


class SlugTaken(Exception):
    """Another Recipe, in any state, already has this slug."""

    def __init__(self, slug: str) -> None:
        super().__init__(f"slug {slug!r} is taken")
        self.slug = slug


def _recipe(row: dict[str, Any]) -> Recipe:
    return Recipe(**{**row, "state": RecipeState(row["state"])})


def create_draft(conn: psycopg.Connection[Any], *, title: str, slug: str, author_id: str) -> Recipe:
    """A new draft Recipe of `author_id`'s. Raises SlugTaken if any Recipe has `slug`."""
    try:
        # A savepoint, so a clash leaves the caller's transaction usable.
        with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"insert into recipes (title, slug, author_id) values (%s, %s, %s) returning {_COLUMNS}",
                (title, slug, author_id),
            )
            row = cur.fetchone()
    except errors.UniqueViolation as exc:
        if exc.diag.constraint_name == _SLUG_CONSTRAINT:
            raise SlugTaken(slug) from exc
        raise
    assert row is not None
    return _recipe(row)


def get_recipe(conn: psycopg.Connection[Any], recipe_id: int) -> Recipe | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"select {_COLUMNS} from recipes where id = %s", (recipe_id,))
        row = cur.fetchone()
    return None if row is None else _recipe(row)
