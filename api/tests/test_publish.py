"""Publish (#50): a reviewed draft goes live, and a Reader opens it at `/recipes/<slug>`.
recipes-dev's database in a rolled-back transaction, the Author's check overridden."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import OneConnectionDatabase, brownie_revision, parsed
from fastapi.testclient import TestClient
from test_admin_recipes import app_client

from recipes_api.processing import Processing
from recipes_api.publish import PublishRefused, publish
from recipes_api.review import ReviewError, apply_edit
from recipes_api.revision_store import Revision, hobbyist_hash, save_revision
from recipes_api.revisions import Revisions
from recipes_api.scales import load_scales, recompute_scales
from recipes_api.working_copy import (
    LIVE,
    RESERVED_SLUGS,
    create_from_paste,
    free_slug,
    load_parsed,
    save_parsed,
    stage_done,
    stage_queue,
    stage_running,
)

Conn = psycopg.Connection[Any]


def write_revision(conn: Conn, recipe_id: int, level: str, method: list[dict[str, Any]] | None = None) -> None:
    """A Revision written by its stage, which finished."""
    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    stage_queue(conn, recipe_id, level)
    run = stage_running(conn, recipe_id, level)
    save_revision(conn, recipe_id, level, Revision(method or brownie_revision(), hobbyist_hash(recipe["method"])))
    stage_done(conn, recipe_id, run, [], level)


def draft(conn: Conn, *, yield_: bool = True, revisions: bool = True) -> int:
    """The brownie, processed and reviewed: a Yield, the times and a Base pan size (its Must fix items),
    a proposed Category, and both Revisions."""
    recipe_id = create_from_paste(conn, "Brownies, pasted")
    recipe = parsed("brownie")
    recipe["category"] = {"name": f"Test category {recipe_id}", "is_new": True}
    recipe["equipment"][0]["size"] = "8x8"
    if yield_:
        recipe["yield"] = {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}
    # The Author's two times (Processing never fills them in).
    recipe["active_minutes"], recipe["total_minutes"] = 65, 65
    run = stage_running(conn, recipe_id)
    save_parsed(conn, recipe_id, recipe)
    stage_done(conn, recipe_id, run, [])
    recompute_scales(conn, recipe_id)
    if revisions:
        write_revision(conn, recipe_id, "beginner")
        write_revision(conn, recipe_id, "expert")
    return recipe_id


def recipe_row(conn: Conn, recipe_id: int) -> tuple[Any, ...]:
    row = conn.execute(
        "select state::text, slug, first_published_at, category_id from recipes where id = %s", (recipe_id,)
    ).fetchone()
    assert row is not None
    return tuple(row)


def milestones(conn: Conn, recipe_id: int) -> list[tuple[Any, ...]]:
    return [
        tuple(r)
        for r in conn.execute(
            "select number, published_at, content from recipe_milestones where recipe_id = %s order by number",
            (recipe_id,),
        )
    ]


def test_publishing_makes_the_draft_live_once_and_saves_milestone_1(conn: Conn) -> None:
    recipe_id = draft(conn)
    slug = recipe_row(conn, recipe_id)[1]

    published = publish(conn, recipe_id)

    state, slug_after, first, category_id = recipe_row(conn, recipe_id)
    assert (state, slug_after) == ("published", slug)
    assert first is not None and published.first_published_at == first
    # The Working copy is now the live content, with its Revisions and scales.
    assert load_parsed(conn, recipe_id) is None
    live = load_parsed(conn, recipe_id, LIVE)
    assert live is not None
    assert sorted(load_scales(conn, recipe_id, LIVE)) == [0.5, 1.0, 2.0]
    [(number, published_at, content)] = milestones(conn, recipe_id)
    assert number == published.milestone == 1
    assert published_at is not None
    assert content["category_id"] == category_id
    assert set(content["revisions"]) == {"beginner", "expert"}
    assert set(content["scales"]) == {"0.5", "1.0", "2.0"}
    assert content["recipe"]["title"] == live["title"]
    assert "pasted_text" not in content["recipe"]
    assert content["photo"] is None

    # Published once: it isn't a draft any more (review.py locks its slug).
    with pytest.raises(PublishRefused) as refused:
        publish(conn, recipe_id)
    assert refused.value.status == 409
    assert recipe_row(conn, recipe_id)[2] == first


def test_a_proposed_category_and_equipment_item_join_their_lists(conn: Conn) -> None:
    recipe_id = draft(conn)
    name = f"Test tool {recipe_id}"
    conn.execute(
        "update recipe_equipment set equipment_id = null, proposed_name = %s, proposed_type = 'other'"
        " where content_id = (select id from recipe_contents where recipe_id = %s) and position = 5",
        (name, recipe_id),
    )

    publish(conn, recipe_id)

    category = conn.execute("select id from categories where name = %s", (f"Test category {recipe_id}",)).fetchone()
    assert category is not None and recipe_row(conn, recipe_id)[3] == category[0]
    tool = conn.execute("select id, type::text from equipment where name = %s", (name,)).fetchone()
    assert tool is not None and tool[1] == "other"
    live = load_parsed(conn, recipe_id, LIVE)
    assert live is not None and live["category"] == {"name": f"Test category {recipe_id}", "is_new": False}
    assert [e["new"] for e in live["equipment"]] == [False] * 5
    # On the list, it has its scale rows now.
    assert name in [p.name for p in load_scales(conn, recipe_id, LIVE)[2.0].equipment.values()]


def test_a_must_fix_refuses_the_publish_and_changes_nothing(conn: Conn) -> None:
    recipe_id = draft(conn, yield_=False)
    with pytest.raises(PublishRefused) as refused:
        publish(conn, recipe_id)
    assert refused.value.status == 409
    assert refused.value.reasons == ["Missing yield"]
    assert recipe_row(conn, recipe_id)[0] == "draft"
    assert milestones(conn, recipe_id) == []


def test_revisions_not_written_refuse_the_publish(conn: Conn) -> None:
    recipe_id = draft(conn, revisions=False)
    with pytest.raises(PublishRefused) as refused:
        publish(conn, recipe_id)
    assert refused.value.reasons == [
        "The Beginner version hasn't been written",
        "The Expert version hasn't been written",
    ]


def test_a_revision_failing_its_checks_refuses_the_publish(conn: Conn) -> None:
    recipe_id = draft(conn, revisions=False)
    write_revision(conn, recipe_id, "beginner")
    bad = brownie_revision()
    bad[0]["text"] = "Line the {r4} with {r5}. Use 2 sheets."
    write_revision(conn, recipe_id, "expert", bad)
    with pytest.raises(PublishRefused) as refused:
        publish(conn, recipe_id)
    [reason] = refused.value.reasons
    assert reason.startswith("The Expert version fails its checks (")


def test_a_stale_or_running_revision_refuses_the_publish(conn: Conn) -> None:
    recipe_id = draft(conn)
    conn.execute(
        "update method_steps set text = 'Line the {r4} with {r5}, neatly.' where level = 'hobbyist'"
        " and position = 1 and content_id = (select id from recipe_contents where recipe_id = %s)",
        (recipe_id,),
    )
    stage_queue(conn, recipe_id, "expert")
    with pytest.raises(PublishRefused) as refused:
        publish(conn, recipe_id)
    assert refused.value.reasons == [
        "The Beginner version was written before your latest step edits",
        "The Expert version is still being written",
    ]


def test_weight_lookups_still_running_refuse_the_publish(conn: Conn) -> None:
    recipe_id = draft(conn)
    stage_queue(conn, recipe_id, "weight_lookups")
    with pytest.raises(PublishRefused) as refused:
        publish(conn, recipe_id)
    assert refused.value.reasons == ["The weight lookups are still running"]


def test_a_slug_the_site_keeps_is_never_a_recipes(conn: Conn) -> None:
    recipe_id = draft(conn, revisions=False)
    for reserved in RESERVED_SLUGS:
        assert free_slug(conn, reserved, recipe_id) == f"{reserved}-2"
    with pytest.raises(ReviewError) as refused:
        apply_edit(conn, recipe_id, {"op": "basics", "slug": "admin"})
    assert (refused.value.status, refused.value.detail) == (409, "“admin” is kept for the site.")
    assert refused.value.extra == {"suggestion": "admin-2"}


# ---------- over HTTP ----------


@pytest.fixture
def client(conn: Conn, tmp_path: Path) -> TestClient:
    database = OneConnectionDatabase(conn)
    return app_client(
        tmp_path,
        database,
        Processing(database, None, submit=lambda t: t()),
        Revisions(database, None, None, None, submit=lambda t: t()),
    )


def test_the_author_publishes_and_a_reader_opens_the_recipe(conn: Conn, client: TestClient) -> None:
    recipe_id = draft(conn)
    slug = recipe_row(conn, recipe_id)[1]
    # A draft is not found by Readers.
    assert client.get(f"/recipes/api/recipes/{slug}").status_code == 404

    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/publish")

    assert response.status_code == 200
    view = response.json()
    assert view["recipe"]["state"] == "published"
    assert view["recipe"]["slug_editable"] is False
    assert view["recipe"]["first_published_at"] is not None
    assert view["working_copy"] is None
    page = client.get(f"/recipes/api/recipes/{slug}")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    recipe = page.json()
    assert recipe["slug"] == slug
    assert recipe["makes"] == "16 brownies"
    assert recipe["pan"] == "8×8 square pan"
    assert len(recipe["method"]) == 12


def test_a_refused_publish_names_what_blocks_it(conn: Conn, client: TestClient) -> None:
    recipe_id = draft(conn, yield_=False)
    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/publish")
    assert response.status_code == 409
    assert response.json() == {"detail": "Fix these before publishing.", "reasons": ["Missing yield"]}
    assert client.post("/recipes/api/admin/recipes/999999999/publish").status_code == 404


def test_a_reader_picks_the_level_the_scale_and_grams(conn: Conn, client: TestClient) -> None:
    recipe_id = draft(conn)
    assert client.post(f"/recipes/api/admin/recipes/{recipe_id}/publish").status_code == 200
    slug = recipe_row(conn, recipe_id)[1]
    url = f"/recipes/api/recipes/{slug}"

    default = client.get(url).json()
    assert (default["level"], default["factor"], default["grams"]) == ("hobbyist", 1.0, True)
    assert [(s["label"], s["available"]) for s in default["scales"]] == [("½×", False), ("1×", True), ("2×", True)]
    assert default["levels"] == ["beginner", "hobbyist", "expert"]

    page = client.get(url, params={"level": "beginner", "scale": "2", "grams": "false"}).json()
    assert (page["level"], page["factor"], page["grams"]) == ("beginner", 2.0, False)
    assert page["makes"] == "32 brownies"
    assert page["untested_warning"].startswith("Not tested at double size.")
    assert page["thermometer_warning"] is True
    assert "This is called blooming" in "".join(p["text"] for p in page["method"][3]["parts"])
    assert client.get(url, params={"level": "expert"}).json()["level"] == "expert"

    # The unavailable ½× and anything not offered aren't served.
    assert client.get(url, params={"scale": "0.5"}).status_code == 404
    assert client.get(url, params={"scale": "3"}).status_code == 422
    assert client.get(url, params={"level": "pro"}).status_code == 422


def test_an_unknown_slug_is_not_found(client: TestClient) -> None:
    response = client.get("/recipes/api/recipes/no-such-recipe-anywhere")
    assert response.status_code == 404
    assert response.json() == {"detail": "No such recipe."}


def test_revisions_are_refused_on_the_server_while_a_must_fix_remains(conn: Conn, client: TestClient) -> None:
    recipe_id = draft(conn, yield_=False, revisions=False)
    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")
    assert response.status_code == 409
    assert response.json()["detail"] == "Fix the items marked “Must fix” first."
