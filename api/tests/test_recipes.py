"""The Recipe data layer, against recipes-dev. Each test's writes are rolled back."""

from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from fakes import admin_id
from recipes_api.recipes import RecipeState, SlugTaken, create_draft, get_recipe

Conn = psycopg.Connection[Any]


def unique_slug() -> str:
    return f"test-brownies-{uuid4().hex[:12]}"


def insert_recipe(conn: Conn, slug: str, state: RecipeState) -> None:
    """A Recipe in any state, written directly (the data layer only creates drafts so far)."""
    published = state in (RecipeState.PUBLISHED, RecipeState.UNPUBLISHED)
    conn.execute(
        "insert into recipes (title, slug, state, first_published_at, author_id)"
        " values ('Brownies', %s, %s, case when %s then now() end, %s)",
        (slug, state.value, published, admin_id(conn)),
    )


def test_creates_and_reads_a_draft_recipe(conn: Conn) -> None:
    slug = unique_slug()

    created = create_draft(conn, title="Fudgy Brownies", slug=slug, author_id=admin_id(conn))
    read = get_recipe(conn, created.id)

    assert read == created
    assert read.title == "Fudgy Brownies"
    assert read.slug == slug
    assert read.state is RecipeState.DRAFT
    assert read.category_id is None
    assert read.first_published_at is None


def test_reading_a_missing_recipe_returns_none(conn: Conn) -> None:
    assert get_recipe(conn, -1) is None


@pytest.mark.parametrize("state", list(RecipeState))
def test_a_slug_is_unique_across_recipes_in_every_state(conn: Conn, state: RecipeState) -> None:
    slug = unique_slug()
    insert_recipe(conn, slug, state)

    with pytest.raises(SlugTaken):
        create_draft(conn, title="Brownies again", slug=slug, author_id=admin_id(conn))

    # The clash rolled back to a savepoint: the transaction is still usable.
    assert create_draft(conn, title="Brownies again", slug=f"{slug}-2", author_id=admin_id(conn)).slug == f"{slug}-2"


def test_the_database_itself_rejects_a_duplicate_slug(conn: Conn) -> None:
    slug = unique_slug()
    insert_recipe(conn, slug, RecipeState.ARCHIVED)

    with pytest.raises(errors.UniqueViolation), conn.transaction():
        insert_recipe(conn, slug, RecipeState.DRAFT)


@pytest.mark.parametrize("slug", ["Brownies", "brownies 2", "-brownies", "brownies--2", ""])
def test_a_slug_is_lowercase_words_joined_by_hyphens(conn: Conn, slug: str) -> None:
    with pytest.raises(errors.CheckViolation):
        create_draft(conn, title="Brownies", slug=slug, author_id=admin_id(conn))


@pytest.mark.parametrize("state", [RecipeState.PUBLISHED, RecipeState.UNPUBLISHED])
def test_a_published_or_unpublished_recipe_has_a_first_published_at(
    conn: Conn, state: RecipeState
) -> None:
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute(
            "insert into recipes (title, slug, state, author_id) values ('Brownies', %s, %s, %s)",
            (unique_slug(), state.value, admin_id(conn)),
        )
