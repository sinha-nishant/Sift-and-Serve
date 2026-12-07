"""The Categories list (#59): the Author renames a Category in the Admin area; none is ever
deleted. recipes-dev's database in a rolled-back transaction, the Author's check overridden."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import OneConnectionDatabase
from fastapi.testclient import TestClient
from test_admin_recipes import app_client
from test_publish import draft, milestones

from recipes_api.categories import CategoryError, list_categories, rename_category
from recipes_api.processing import Processing
from recipes_api.publish import publish
from recipes_api.revisions import Revisions
from recipes_api.working_copy import LIVE, load_parsed

Conn = psycopg.Connection[Any]
URL = "/recipes/api/admin/categories"


@pytest.fixture
def client(conn: Conn, tmp_path: Path) -> TestClient:
    database = OneConnectionDatabase(conn)
    return app_client(
        tmp_path,
        database,
        Processing(database, None, submit=lambda t: t()),
        Revisions(database, None, None, None, submit=lambda t: t()),
    )


def add_category(conn: Conn, name: str) -> int:
    row = conn.execute("insert into categories (name) values (%s) returning id", (name,)).fetchone()
    assert row is not None
    return int(row[0])


def use_category(conn: Conn, recipe_id: int, category_id: int) -> None:
    """The Author picks a Category from the list for a draft in Review."""
    conn.execute(
        "update recipe_contents set category_id = %s, proposed_category = null"
        " where recipe_id = %s and role = 'working_copy'",
        (category_id, recipe_id),
    )


def published_draft(conn: Conn) -> tuple[int, int]:
    """The brownie, published: its proposed Category joined the list. (Recipe id, Category id.)"""
    recipe_id = draft(conn)
    publish(conn, recipe_id)
    row = conn.execute("select category_id from recipes where id = %s", (recipe_id,)).fetchone()
    assert row is not None and row[0] is not None
    return recipe_id, int(row[0])


def test_the_list_shows_every_category_a_to_z_with_its_recipes(conn: Conn, client: TestClient) -> None:
    empty = add_category(conn, "Zz test empty category")
    recipe_id, used = published_draft(conn)
    # A draft the Author put in the same Category in Review counts too, but isn't published.
    use_category(conn, draft(conn), used)

    response = client.get(URL)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    listed = response.json()["categories"]
    assert listed == list_categories(conn)
    names = [c["name"].lower() for c in listed]
    assert names == sorted(names)
    by_id = {c["id"]: c for c in listed}
    assert by_id[empty] == {"id": empty, "name": "Zz test empty category", "recipes": 0, "published": 0}
    assert by_id[used] == {"id": used, "name": f"Test category {recipe_id}", "recipes": 2, "published": 1}


def test_a_category_proposed_by_processing_joins_the_list_only_at_publish(
    conn: Conn, client: TestClient
) -> None:
    recipe_id = draft(conn)
    name = f"Test category {recipe_id}"
    assert name not in [c["name"] for c in client.get(URL).json()["categories"]]

    publish(conn, recipe_id)

    assert name in [c["name"] for c in client.get(URL).json()["categories"]]


def test_a_rename_shows_on_the_recipe_its_working_copy_and_its_milestones(
    conn: Conn, client: TestClient
) -> None:
    recipe_id, category_id = published_draft(conn)

    response = client.put(f"{URL}/{category_id}", json={"name": "  Bar   cookies "})

    assert response.status_code == 200
    assert response.json()["category"] == {"id": category_id, "name": "Bar cookies", "recipes": 1, "published": 1}
    live = load_parsed(conn, recipe_id, LIVE)
    assert live is not None and live["category"] == {"name": "Bar cookies", "is_new": False}
    # The home page's card (its chip comes from the cards' Categories).
    cards = client.get("/recipes/api/recipes").json()["recipes"]
    slug = conn.execute("select slug from recipes where id = %s", (recipe_id,)).fetchone()
    assert slug is not None
    assert [c["category"] for c in cards if c["slug"] == slug[0]] == ["Bar cookies"]
    # Another draft's Working copy in the same Category, as Review shows it.
    other = draft(conn)
    use_category(conn, other, category_id)
    working = load_parsed(conn, other)
    assert working is not None and working["category"] == {"name": "Bar cookies", "is_new": False}
    # A Milestone holds the Category by id, so it shows the new name and a restore keeps it.
    [(_, _, content)] = milestones(conn, recipe_id)
    shown = conn.execute("select name from categories where id = %s", (content["category_id"],)).fetchone()
    assert shown is not None and shown[0] == "Bar cookies"


def test_a_rename_to_another_categorys_name_is_refused(conn: Conn, client: TestClient) -> None:
    first = add_category(conn, "Zz test first")
    add_category(conn, "Zz test second")

    response = client.put(f"{URL}/{first}", json={"name": "ZZ TEST SECOND"})

    assert response.status_code == 409
    assert response.json()["detail"] == "There's already a Category named “Zz test second”."
    assert conn.execute("select name from categories where id = %s", (first,)).fetchone() == ("Zz test first",)


def test_a_change_of_case_alone_is_a_rename(conn: Conn) -> None:
    category_id = add_category(conn, "zz test cookies")
    assert rename_category(conn, category_id, "Zz Test Cookies")["name"] == "Zz Test Cookies"


@pytest.mark.parametrize(
    ("name", "status", "detail"),
    [("   ", 422, "Name the Category."), ("x" * 61, 422, "Keep the name to 60 characters.")],
)
def test_a_blank_or_long_name_is_refused(conn: Conn, name: str, status: int, detail: str) -> None:
    category_id = add_category(conn, "Zz test unchanged")
    with pytest.raises(CategoryError) as refused:
        rename_category(conn, category_id, name)
    assert (refused.value.status, refused.value.detail) == (status, detail)


def test_a_name_already_over_the_limit_may_be_kept_but_not_lengthened(conn: Conn) -> None:
    long_name = "zz test " + "x" * 70
    category_id = add_category(conn, long_name)
    assert rename_category(conn, category_id, long_name.upper())["name"] == long_name.upper()
    with pytest.raises(CategoryError):
        rename_category(conn, category_id, long_name + "y")


def test_an_unknown_category_is_not_found(client: TestClient) -> None:
    response = client.put(f"{URL}/999999999", json={"name": "Anything"})
    assert response.status_code == 404
    assert response.json()["detail"] == "No such Category."


def test_there_is_no_delete(conn: Conn, client: TestClient) -> None:
    category_id = add_category(conn, "Zz test kept")
    assert client.delete(f"{URL}/{category_id}").status_code in (404, 405)
    assert conn.execute("select 1 from categories where id = %s", (category_id,)).fetchone() is not None
