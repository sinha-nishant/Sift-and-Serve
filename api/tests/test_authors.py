"""Several Authors (spec §17, #83): each Author's Recipes are their own, the Admin's reach is
everyone's. recipes-dev's database in a rolled-back transaction; the signed-in Author is set by
overriding `require_author` (test_auth.py covers the token check itself)."""

import re
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import Answer, FakeAI, FakeSearch, OneConnectionDatabase, admin_id, new_author, parsed, source, the_admin
from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from test_publish import draft
from test_share import INDEX_HTML, Head

from recipes_api.auth import AdminAuth, Author, require_author
from recipes_api.main import create_app
from recipes_api.processing import Processing
from recipes_api.publish import publish
from recipes_api.revisions import Revisions
from recipes_api.working_copy import create_from_paste

Conn = psycopg.Connection[Any]


class Kitchen:
    """The Kitchen API, signed in as whoever `as_` names."""

    def __init__(self, conn: Conn, tmp_path: Path, queued: list[Any]) -> None:
        (tmp_path / "index.html").write_text(INDEX_HTML)
        database = OneConnectionDatabase(conn)
        ai = FakeAI([Answer.of(parsed("pao-de-queijo"))])
        self.app = create_app(
            web_dist=tmp_path,
            database=database,
            auth=AdminAuth(verifier=None),
            processing=Processing(database, ai, FakeSearch({}), submit=queued.append),
            revisions=Revisions(database, None, None, None, submit=lambda t: t()),
        )
        self.client = TestClient(self.app)

    def as_(self, author: Author) -> TestClient:
        self.app.dependency_overrides[require_author] = lambda: author
        return self.client


@pytest.fixture
def kitchen(conn: Conn, tmp_path: Path) -> Kitchen:
    return Kitchen(conn, tmp_path, [])


@pytest.fixture
def cook(conn: Conn) -> Author:
    return new_author(conn, "A Cook")


@pytest.fixture
def baker(conn: Conn) -> Author:
    return new_author(conn, "A Baker")


def owner(conn: Conn, recipe_id: int) -> str:
    row = conn.execute("select author_id::text from recipes where id = %s", (recipe_id,)).fetchone()
    assert row is not None
    return str(row[0])


def test_a_pasted_recipe_belongs_to_whoever_pasted_it(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    started = kitchen.as_(cook).post("/recipes/api/admin/recipes", json={"text": source("pao-de-queijo")})

    assert started.status_code == 202
    assert owner(conn, started.json()["id"]) == cook.user_id


def test_an_author_can_open_their_own_recipe(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    recipe_id = create_from_paste(conn, "Brownies", cook.user_id)

    assert kitchen.as_(cook).get(f"/recipes/api/admin/recipes/{recipe_id}").status_code == 200


# Another Author's Recipe looks like no Recipe at all, on every router and method. The routes
# are walked from the app itself, so a new Kitchen route that names a Recipe is covered (and
# fails here if its router lacks `refuse_others_recipes`) without anyone adding it to a list.
KITCHEN = "/recipes/api/admin/"
RECIPE_PARAMS = {"recipe_id", "slug"}

# Every other path parameter, filled with a value its route accepts so only the guard decides.
FILLERS = {"stage": "processing", "level": "beginner", "note_id": "1", "scale": "half", "number": "1"}

# Kitchen routes naming a Recipe that are deliberately not Recipe-owned. Each needs a reason.
NOT_RECIPE_OWNED: set[tuple[str, str]] = set()


def recipe_routes(app: FastAPI) -> list[tuple[str, str]]:
    """(method, path) for every Kitchen route whose path names a Recipe by id or slug."""
    # `iter_route_contexts` flattens the included routers (app.routes holds only the routers).
    found = set()
    for route in iter_route_contexts(app.routes):
        path, methods = route.path, route.methods
        if path is None or methods is None or not path.startswith(KITCHEN):
            continue
        if not RECIPE_PARAMS & set(re.findall(r"{(\w+)", path)):
            continue
        found |= {(method, path) for method in methods if method not in {"HEAD", "OPTIONS"}}
    return sorted(found - NOT_RECIPE_OWNED)


def test_another_authors_recipe_is_404_on_every_route_that_names_it(
    conn: Conn, kitchen: Kitchen, cook: Author, baker: Author
) -> None:
    recipe_id = create_from_paste(conn, "Brownies", cook.user_id)
    slug = conn.execute("select slug from recipes where id = %s", (recipe_id,)).fetchone()[0]  # type: ignore[index]
    params = {**FILLERS, "recipe_id": str(recipe_id), "slug": slug}
    routes = recipe_routes(kitchen.app)
    client = kitchen.as_(baker)

    # Not vacuous: today's routers name a Recipe on 24 routes.
    assert len(routes) >= 20
    assert ("PUT", "/recipes/api/admin/recipes/{recipe_id}/photo") in routes
    assert ("POST", "/recipes/api/admin/slugs/{slug}/edit") in routes
    unguarded = []
    for method, path in routes:
        # A minimal body; the photo upload gets a (tiny) sized body so its 411 can't answer first.
        body = b"x" if path.endswith("/photo") else b"{}"
        headers = {"Content-Type": "application/json", "Content-Length": str(len(body))}
        response = client.request(method, path.format(**params), content=body, headers=headers)
        if response.status_code != 404 or response.json().get("detail") != "No such recipe.":
            unguarded.append(f"{method} {path} -> {response.status_code} {response.text[:120]}")

    assert unguarded == []
    assert owner(conn, recipe_id) == cook.user_id


def test_the_owner_and_the_admin_get_through_the_same_guard(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    recipe_id = create_from_paste(conn, "Brownies", cook.user_id)
    slug = conn.execute("select slug from recipes where id = %s", (recipe_id,)).fetchone()[0]  # type: ignore[index]

    for author in (cook, the_admin(conn)):
        client = kitchen.as_(author)
        assert client.get(f"/recipes/api/admin/recipes/{recipe_id}").status_code == 200
        assert client.get(f"/recipes/api/admin/recipes/{recipe_id}/milestones").status_code == 200
        assert client.get(f"/recipes/api/admin/slugs/{slug}").status_code == 200


def test_the_recipe_page_asks_whether_its_reader_may_edit_it(
    conn: Conn, kitchen: Kitchen, cook: Author, baker: Author
) -> None:
    recipe_id = create_from_paste(conn, "Brownies", cook.user_id)
    slug = conn.execute("select slug from recipes where id = %s", (recipe_id,)).fetchone()[0]  # type: ignore[index]

    assert kitchen.as_(cook).get(f"/recipes/api/admin/slugs/{slug}").json() == {"editable": True}
    assert kitchen.as_(the_admin(conn)).get(f"/recipes/api/admin/slugs/{slug}").json() == {"editable": True}
    assert kitchen.as_(baker).get(f"/recipes/api/admin/slugs/{slug}").status_code == 404
    assert kitchen.as_(cook).get("/recipes/api/admin/slugs/no-such-recipe").status_code == 404


def test_the_admin_can_open_anyones_recipe(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    recipe_id = create_from_paste(conn, "Brownies", cook.user_id)

    assert kitchen.as_(the_admin(conn)).get(f"/recipes/api/admin/recipes/{recipe_id}").status_code == 200


def test_the_list_shows_an_author_only_their_own_recipes(
    conn: Conn, kitchen: Kitchen, cook: Author, baker: Author
) -> None:
    mine = create_from_paste(conn, "Brownies", cook.user_id)
    theirs = create_from_paste(conn, "Blondies", baker.user_id)

    listed = kitchen.as_(cook).get("/recipes/api/admin/recipes").json()["recipes"]

    ids = {recipe["id"] for recipe in listed}
    assert mine in ids
    assert theirs not in ids
    assert {recipe["byline"] for recipe in listed} == {"A Cook"}


def test_the_admins_list_shows_everyones_recipes_with_bylines(
    conn: Conn, kitchen: Kitchen, cook: Author, baker: Author
) -> None:
    mine = create_from_paste(conn, "Brownies", cook.user_id)
    theirs = create_from_paste(conn, "Blondies", baker.user_id)

    listed = kitchen.as_(the_admin(conn)).get("/recipes/api/admin/recipes").json()["recipes"]

    bylines = {recipe["id"]: recipe["byline"] for recipe in listed}
    assert bylines[mine] == "A Cook"
    assert bylines[theirs] == "A Baker"


def test_only_the_admin_lists_the_categories(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    refused = kitchen.as_(cook).get("/recipes/api/admin/categories")

    assert refused.status_code == 403
    assert refused.json()["detail"] == "Only the Admin can do that."
    assert kitchen.as_(the_admin(conn)).get("/recipes/api/admin/categories").status_code == 200


def test_only_the_admin_renames_a_category(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    category = conn.execute("select id, name from categories order by id limit 1").fetchone()
    assert category is not None

    refused = kitchen.as_(cook).put(f"/recipes/api/admin/categories/{category[0]}", json={"name": "Renamed"})

    assert refused.status_code == 403
    assert refused.json()["detail"] == "Only the Admin can do that."
    renamed = kitchen.as_(the_admin(conn)).put(
        f"/recipes/api/admin/categories/{category[0]}", json={"name": f"{category[1]} renamed"}
    )
    assert renamed.status_code == 200


def test_storage_used_is_the_admins_only(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    assert kitchen.as_(cook).get("/recipes/api/admin/storage").status_code == 403


# ---------- Bylines (#85) ----------


def published_by(conn: Conn, author: Author) -> str:
    """The brownie, published, belonging to `author`. Returns its slug."""
    recipe_id = draft(conn)
    conn.execute("update recipes set author_id = %s where id = %s", (author.user_id, recipe_id))
    publish(conn, recipe_id)
    row = conn.execute("select slug from recipes where id = %s", (recipe_id,)).fetchone()
    assert row is not None
    return str(row[0])


def test_a_recipe_page_shows_its_authors_byline(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    slug = published_by(conn, cook)

    page = kitchen.client.get(f"/recipes/api/recipes/{slug}").json()

    assert page["byline"] == "A Cook"


def test_a_home_card_shows_its_authors_byline(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    slug = published_by(conn, cook)

    cards = kitchen.client.get("/recipes/api/recipes").json()["recipes"]

    assert next(card for card in cards if card["slug"] == slug)["byline"] == "A Cook"


def test_the_json_ld_names_the_recipes_author(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    slug = published_by(conn, cook)

    data = Head(kitchen.client.get(f"/recipes/{slug}").text).json_ld[0]

    # Only the Admin's Recipes link to the Admin's site.
    assert data["author"] == {"@type": "Person", "name": "A Cook"}


def test_the_admins_json_ld_links_to_their_site(conn: Conn, kitchen: Kitchen) -> None:
    slug = published_by(conn, the_admin(conn))

    data = Head(kitchen.client.get(f"/recipes/{slug}").text).json_ld[0]

    assert data["author"] == {"@type": "Person", "name": "Nishant Sinha", "url": "https://www.sinhanishant.com"}


# ---------- Processing allowance (#88) ----------


def use_runs(conn: Conn, author: Author, count: int, at: str = "now()") -> None:
    recipe_id = create_from_paste(conn, "Brownies", author.user_id)
    for _ in range(count):
        conn.execute(
            f"insert into processing_runs (author_id, recipe_id, started_at) values (%s, %s, {at})",  # noqa: S608
            (author.user_id, recipe_id),
        )


def runs(conn: Conn, author: Author) -> int:
    row = conn.execute("select count(*) from processing_runs where author_id = %s", (author.user_id,)).fetchone()
    assert row is not None
    return int(row[0])


def test_a_new_paste_uses_one_processing_run(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    started = kitchen.as_(cook).post("/recipes/api/admin/recipes", json={"text": source("pao-de-queijo")})

    assert started.status_code == 202
    assert runs(conn, cook) == 1
    assert kitchen.client.get("/recipes/api/admin/allowance").json() == {"used": 1, "allowance": 20}


def test_past_the_allowance_a_new_paste_is_refused_with_when_it_resets(
    conn: Conn, kitchen: Kitchen, cook: Author
) -> None:
    use_runs(conn, cook, 20)
    before = conn.execute("select count(*) from recipes where author_id = %s", (cook.user_id,)).fetchone()

    refused = kitchen.as_(cook).post("/recipes/api/admin/recipes", json={"text": source("pao-de-queijo")})

    assert refused.status_code == 429
    assert refused.json()["detail"].startswith("You've used this month's 20 Processing runs. More on ")
    assert refused.headers["retry-after"].isdigit()
    after = conn.execute("select count(*) from recipes where author_id = %s", (cook.user_id,)).fetchone()
    assert after == before
    assert runs(conn, cook) == 20


def test_last_months_runs_dont_count(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    use_runs(conn, cook, 20, at="date_trunc('month', now() at time zone 'utc') at time zone 'utc' - interval '1 second'")

    started = kitchen.as_(cook).post("/recipes/api/admin/recipes", json={"text": source("pao-de-queijo")})

    assert started.status_code == 202


def test_the_admin_has_no_allowance(conn: Conn, kitchen: Kitchen) -> None:
    admin = the_admin(conn)
    use_runs(conn, admin, 20)

    started = kitchen.as_(admin).post("/recipes/api/admin/recipes", json={"text": source("pao-de-queijo")})

    assert started.status_code == 202
    assert kitchen.client.get("/recipes/api/admin/allowance").json()["allowance"] is None


def test_retrying_failed_processing_uses_a_run_and_is_refused_past_the_allowance(
    conn: Conn, kitchen: Kitchen, cook: Author
) -> None:
    recipe_id = create_from_paste(conn, "Brownies", cook.user_id)
    failed = "update publishing_stages set state = 'failed', error = 'x' where recipe_id = %s and stage = 'processing'"
    conn.execute(failed, (recipe_id,))
    client = kitchen.as_(cook)

    assert client.post(f"/recipes/api/admin/recipes/{recipe_id}/stages/processing/retry").status_code == 202
    assert runs(conn, cook) == 1
    conn.execute(failed, (recipe_id,))
    use_runs(conn, cook, 19)

    refused = client.post(f"/recipes/api/admin/recipes/{recipe_id}/stages/processing/retry")

    assert refused.status_code == 429
    state = conn.execute(
        "select state::text from publishing_stages where recipe_id = %s and stage = 'processing'", (recipe_id,)
    ).fetchone()
    assert state == ("failed",)


def test_pasting_over_a_draft_uses_a_run_and_is_refused_past_the_allowance(
    conn: Conn, kitchen: Kitchen, cook: Author
) -> None:
    recipe_id = create_from_paste(conn, "Brownies", cook.user_id)
    conn.execute("delete from publishing_stages where recipe_id = %s", (recipe_id,))
    client = kitchen.as_(cook)

    assert client.post(f"/recipes/api/admin/recipes/{recipe_id}/paste", json={"text": "Blondies"}).status_code == 202
    assert runs(conn, cook) == 1
    conn.execute("delete from publishing_stages where recipe_id = %s", (recipe_id,))
    use_runs(conn, cook, 19)

    refused = client.post(f"/recipes/api/admin/recipes/{recipe_id}/paste", json={"text": "Cookies"})

    assert refused.status_code == 429
    pasted = conn.execute(
        "select pasted_text from recipe_contents where recipe_id = %s and role = 'working_copy'", (recipe_id,)
    ).fetchone()
    assert pasted == ("Blondies",)


# ---------- Admin moderation (#89) ----------


def published_by_column(conn: Conn, recipe_id: int) -> list[str]:
    rows = conn.execute(
        "select published_by::text from recipe_milestones where recipe_id = %s order by number", (recipe_id,)
    ).fetchall()
    return [row[0] for row in rows]


def a_reviewed_draft_of(conn: Conn, author: Author) -> int:
    recipe_id = draft(conn)
    conn.execute("update recipes set author_id = %s where id = %s", (author.user_id, recipe_id))
    return recipe_id


def test_a_milestone_records_that_its_author_published_it(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    recipe_id = a_reviewed_draft_of(conn, cook)

    assert kitchen.as_(cook).post(f"/recipes/api/admin/recipes/{recipe_id}/publish").status_code == 200

    assert published_by_column(conn, recipe_id) == [cook.user_id]
    listed = kitchen.client.get(f"/recipes/api/admin/recipes/{recipe_id}/milestones").json()["milestones"]
    assert listed[0]["by_the_admin"] is False


def test_a_milestone_the_admin_published_says_so(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    recipe_id = a_reviewed_draft_of(conn, cook)

    assert kitchen.as_(the_admin(conn)).post(f"/recipes/api/admin/recipes/{recipe_id}/publish").status_code == 200

    assert published_by_column(conn, recipe_id) == [admin_id(conn)]
    listed = kitchen.as_(cook).get(f"/recipes/api/admin/recipes/{recipe_id}/milestones").json()["milestones"]
    assert listed[0]["by_the_admin"] is True


def test_the_admins_edit_to_an_authors_draft_is_shown_until_published(
    conn: Conn, kitchen: Kitchen, cook: Author
) -> None:
    recipe_id = a_reviewed_draft_of(conn, cook)
    assert kitchen.as_(cook).get(f"/recipes/api/admin/recipes/{recipe_id}").json()["admin_changed"] is False

    edited = kitchen.as_(the_admin(conn)).post(
        f"/recipes/api/admin/recipes/{recipe_id}/edits", json={"op": "basics", "title": "Better Brownies"}
    )

    assert edited.status_code == 200
    assert kitchen.as_(cook).get(f"/recipes/api/admin/recipes/{recipe_id}").json()["admin_changed"] is True
    assert kitchen.client.post(f"/recipes/api/admin/recipes/{recipe_id}/publish").status_code == 200
    assert kitchen.client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["admin_changed"] is False


def test_the_authors_own_edit_isnt_flagged(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    recipe_id = a_reviewed_draft_of(conn, cook)
    client = kitchen.as_(cook)

    client.post(f"/recipes/api/admin/recipes/{recipe_id}/edits", json={"op": "basics", "title": "Better Brownies"})

    assert client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()["admin_changed"] is False


LOCKED = "The Admin unpublished this Recipe. It can't go live again until the Admin releases it."


def test_the_admins_unpublish_locks_an_authors_recipe_until_released(
    conn: Conn, kitchen: Kitchen, cook: Author
) -> None:
    slug = published_by(conn, cook)
    recipe_id = conn.execute("select id from recipes where slug = %s", (slug,)).fetchone()[0]  # type: ignore[index]
    admin = the_admin(conn)

    assert kitchen.as_(admin).post(f"/recipes/api/admin/recipes/{recipe_id}/unpublish").status_code == 200

    listed = kitchen.as_(cook).get("/recipes/api/admin/recipes").json()["recipes"]
    assert next(r for r in listed if r["id"] == recipe_id)["locked"] is True
    refused = kitchen.client.post(f"/recipes/api/admin/recipes/{recipe_id}/republish")
    assert refused.status_code == 409
    assert refused.json()["detail"] == LOCKED
    # Only the Admin releases it.
    assert kitchen.client.post(f"/recipes/api/admin/recipes/{recipe_id}/release").status_code == 403
    assert kitchen.as_(admin).post(f"/recipes/api/admin/recipes/{recipe_id}/release").status_code == 200
    assert kitchen.as_(cook).post(f"/recipes/api/admin/recipes/{recipe_id}/republish").status_code == 200


def test_a_locked_recipes_pending_changes_cant_be_published(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    recipe_id = a_reviewed_draft_of(conn, cook)
    conn.execute("update recipes set locked_at = now() where id = %s", (recipe_id,))

    refused = kitchen.as_(cook).post(f"/recipes/api/admin/recipes/{recipe_id}/publish")

    assert refused.status_code == 409
    assert refused.json()["detail"] == LOCKED
    assert kitchen.as_(the_admin(conn)).post(f"/recipes/api/admin/recipes/{recipe_id}/publish").status_code == 200


def test_an_authors_own_unpublish_doesnt_lock(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    slug = published_by(conn, cook)
    recipe_id = conn.execute("select id from recipes where slug = %s", (slug,)).fetchone()[0]  # type: ignore[index]
    client = kitchen.as_(cook)

    assert client.post(f"/recipes/api/admin/recipes/{recipe_id}/unpublish").status_code == 200
    assert client.post(f"/recipes/api/admin/recipes/{recipe_id}/republish").status_code == 200


# ---------- the Categories page's links (a Category's Recipes) ----------


def test_the_recipe_list_filters_by_category(conn: Conn, kitchen: Kitchen, cook: Author) -> None:
    mine = create_from_paste(conn, "Brownies", cook.user_id)
    other = create_from_paste(conn, "Blondies", cook.user_id)
    category = conn.execute("insert into categories (name) values ('Test bars filter') returning id").fetchone()
    assert category is not None
    conn.execute(
        "update recipe_contents set category_id = %s where recipe_id = %s and role = 'working_copy'",
        (category[0], mine),
    )

    listed = kitchen.as_(cook).get(f"/recipes/api/admin/recipes?category={category[0]}").json()["recipes"]

    assert [r["id"] for r in listed] == [mine]
    assert other not in [r["id"] for r in listed]
