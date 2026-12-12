"""Versions (#58; spec §7 Versions, §3 Data model, §9 Photos): the Admin area lists a
Recipe's Versions, shows one in full, and restores one as pending changes. A restore never goes
live by itself; publishing the restored changes saves a new Version.
recipes-dev's database in a rolled-back transaction, the Author's check overridden, no AI."""

import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import OneConnectionDatabase
from fastapi.testclient import TestClient
from test_admin_recipes import app_client
from test_pending import STEP_ONE, client_with, published, reader
from test_photos import FakeStore
from test_publish import draft, versions, recipe_row
from test_revisions import SIZE, with_new_size

from recipes_api.versions import backfill_versions, list_versions, restore_version
from recipes_api.pending import EditRefused, has_working_copy, start_editing
from recipes_api.photos import live_photo, set_photo, working_copy_photo
from recipes_api.processing import Processing
from recipes_api.publish import _canonical, publish, revision_problems, snapshot, stage_states
from recipes_api.review import apply_edit
from recipes_api.revision_store import Revision, hobbyist_hash, load_revisions, save_revision
from recipes_api.scales import OverrideInput, load_overrides, set_overrides
from recipes_api.working_copy import LIVE, WORKING_COPY, add_looked_up_measure, load_parsed, stage_queue

Conn = psycopg.Connection[Any]


def rich(conn: Conn) -> int:
    """The brownie, published with everything a Version keeps: a photo, a looked-up weight
    with its source, Beginner's own new Reference and sources, and an override at 2×."""
    recipe_id = draft(conn)
    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    save_revision(
        conn,
        recipe_id,
        "beginner",
        Revision(
            with_new_size(),
            hobbyist_hash(recipe["method"]),
            [SIZE],
            [{"url": "https://example.com/brownies", "title": "Brownie tips"}],
        ),
    )
    espresso = next(line for g in recipe["groups"] for line in g["lines"] if line["item"] == "Espresso powder")
    weight = {"kind": "weight", "min": 2, "max": 2, "unit": "g", "unit_plural": "g"}
    assert add_looked_up_measure(conn, espresso["id"], weight, "https://example.com/weights", "Weights chart")
    set_overrides(conn, recipe_id, 2, OverrideInput(bake_time=(35, 40)))
    set_photo(conn, recipe_id, "first-1600.webp", "first-600.webp")
    publish(conn, recipe_id)
    return recipe_id


def change_and_publish(conn: Conn, recipe_id: int, title: str, photo: str | None = None) -> None:
    start_editing(conn, recipe_id)
    apply_edit(conn, recipe_id, {"op": "basics", "title": title})
    if photo:
        set_photo(conn, recipe_id, f"{photo}-1600.webp", f"{photo}-600.webp")
    publish(conn, recipe_id)


def content_of(conn: Conn, recipe_id: int, number: int) -> Any:
    return next(m[2] for m in versions(conn, recipe_id) if m[0] == number)


# ---------- the list ----------


def test_versions_are_listed_with_number_and_date_newest_first(conn: Conn) -> None:
    recipe_id = published(conn)
    change_and_publish(conn, recipe_id, "Fudgier brownies")

    listed = list_versions(conn, recipe_id)

    assert [m["number"] for m in listed] == [2, 1]
    assert all(isinstance(m["published_at"], str) and m["published_at"] for m in listed)
    assert [m["title"] for m in listed] == ["Fudgier brownies", content_of(conn, recipe_id, 1)["recipe"]["title"]]
    assert list_versions(conn, draft(conn)) == []


# ---------- restore ----------


def test_restore_puts_the_version_back_whole_as_pending_changes(conn: Conn) -> None:
    recipe_id = rich(conn)
    first = content_of(conn, recipe_id, 1)
    change_and_publish(conn, recipe_id, "Fudgier brownies", photo="second")
    live_before = _canonical(snapshot(conn, recipe_id, LIVE))

    restore_version(conn, recipe_id, 1)

    # Everything Version 1 kept, as pending changes: Hobbyist, both Revisions with Beginner's
    # own Reference and sources, the looked-up weight's source, scales, overrides, the photo and
    # the Category by id.
    assert _canonical(snapshot(conn, recipe_id, WORKING_COPY)) == _canonical(first)
    assert working_copy_photo(conn, recipe_id) == {"large": "first-1600.webp", "small": "first-600.webp"}
    assert load_overrides(conn, recipe_id)[2].bake_time == (35, 40)
    assert load_revisions(conn, recipe_id)["beginner"].new_refs[0]["kind"] == "size"
    # Nothing to rewrite: the Revisions match the Hobbyist Steps they were written from.
    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    assert revision_problems(recipe, load_revisions(conn, recipe_id), stage_states(conn, recipe_id)) == {}
    # A restore never goes live by itself.
    assert _canonical(snapshot(conn, recipe_id, LIVE)) == live_before
    assert recipe_row(conn, recipe_id)[0] == "published"
    assert live_photo(conn, recipe_id) == {"large": "second-1600.webp", "small": "second-600.webp"}


def test_publishing_restored_changes_saves_a_new_version(conn: Conn) -> None:
    recipe_id = rich(conn)
    change_and_publish(conn, recipe_id, "Fudgier brownies", photo="second")
    restore_version(conn, recipe_id, 1)

    result = publish(conn, recipe_id)

    assert result.version == 3
    assert [m[0] for m in versions(conn, recipe_id)] == [1, 2, 3]
    assert _canonical(content_of(conn, recipe_id, 3)) == _canonical(content_of(conn, recipe_id, 1))
    # The replaced photo is live again; Version 2 still keeps its own.
    assert live_photo(conn, recipe_id) == {"large": "first-1600.webp", "small": "first-600.webp"}
    assert content_of(conn, recipe_id, 2)["photo"]["large"] == "second-1600.webp"


def test_restore_replaces_pending_changes_already_there_only_when_told_to(conn: Conn) -> None:
    recipe_id = published(conn)
    first_title = content_of(conn, recipe_id, 1)["recipe"]["title"]
    start_editing(conn, recipe_id)
    apply_edit(conn, recipe_id, {"op": "step", "number": 1, "text": STEP_ONE, "substeps": []})
    with pytest.raises(EditRefused) as unwarned:
        restore_version(conn, recipe_id, 1, replace_pending=False)
    assert (unwarned.value.status, unwarned.value.detail) == (409, "This replaces your pending changes.")

    restore_version(conn, recipe_id, 1, replace_pending=True)

    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None and recipe["title"] == first_title
    assert "neatly" not in recipe["method"][0]["text"]
    assert conn.execute(
        "select count(*) from recipe_contents where recipe_id = %s and role = 'working_copy'", (recipe_id,)
    ).fetchone() == (1,)


def test_a_restored_category_is_the_same_one_by_id_under_its_new_name(conn: Conn) -> None:
    recipe_id = published(conn)
    category_id = recipe_row(conn, recipe_id)[3]
    renamed = f"Renamed {uuid.uuid4().hex[:8]}"
    conn.execute("update categories set name = %s where id = %s", (renamed, category_id))

    restore_version(conn, recipe_id, 1)

    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None and recipe["category"] == {"name": renamed, "is_new": False}
    # Publishing it keeps the rename: nothing is added to the list.
    publish(conn, recipe_id)
    assert recipe_row(conn, recipe_id)[3] == category_id
    assert conn.execute("select name from categories where id = %s", (category_id,)).fetchone() == (renamed,)


def test_restore_is_refused_for_a_draft_an_archived_recipe_and_while_a_stage_runs(conn: Conn) -> None:
    with pytest.raises(EditRefused) as no_recipe:
        restore_version(conn, 999_999_999, 1)
    assert no_recipe.value.status == 404
    recipe_id = published(conn)
    with pytest.raises(EditRefused) as no_version:
        restore_version(conn, recipe_id, 7)
    assert no_version.value.status == 404

    start_editing(conn, recipe_id)
    stage_queue(conn, recipe_id, "expert")
    with pytest.raises(EditRefused) as busy:
        restore_version(conn, recipe_id, 1)
    assert busy.value.status == 409 and busy.value.detail.startswith("Wait for the steps")

    for state in ("draft", "archived"):
        conn.execute("update recipes set state = %s where id = %s", (state, recipe_id))
        with pytest.raises(EditRefused) as refused:
            restore_version(conn, recipe_id, 1)
        assert refused.value.status == 409


def test_an_unpublished_recipe_restores_as_pending_changes_too(conn: Conn) -> None:
    recipe_id = published(conn)
    conn.execute("update recipes set state = 'unpublished' where id = %s", (recipe_id,))

    restore_version(conn, recipe_id, 1)

    assert has_working_copy(conn, recipe_id)
    assert recipe_row(conn, recipe_id)[0] == "unpublished"


def test_restore_settles_a_stage_that_failed_on_the_replaced_changes(conn: Conn) -> None:
    recipe_id = published(conn)
    start_editing(conn, recipe_id)
    conn.execute(
        "update publishing_stages set state = 'failed', error = 'Rewrite failed.'"
        " where recipe_id = %s and stage = 'expert'",
        (recipe_id,),
    )

    restore_version(conn, recipe_id, 1)

    assert stage_states(conn, recipe_id)["expert"] == "done"


# ---------- over HTTP ----------


def photo_client(conn: Conn, tmp_path: Path) -> TestClient:
    database = OneConnectionDatabase(conn)
    client = app_client(tmp_path, database, Processing(database, None, submit=lambda t: t()))
    app: Any = client.app
    app.state.photo_store = FakeStore()
    return client


def test_the_versions_page_lists_them_and_says_whether_changes_are_pending(conn: Conn, tmp_path: Path) -> None:
    client = photo_client(conn, tmp_path)
    recipe_id = published(conn)
    change_and_publish(conn, recipe_id, "Fudgier brownies")
    start_editing(conn, recipe_id)

    response = client.get(f"/recipes/api/admin/recipes/{recipe_id}/versions")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["recipe"]["id"] == recipe_id
    assert body["recipe"]["title"] == "Fudgier brownies"
    assert body["recipe"]["pending_changes"] is True
    assert [m["number"] for m in body["versions"]] == [2, 1]
    assert client.get("/recipes/api/admin/recipes/999999999/versions").status_code == 404


def test_viewing_a_version_shows_it_in_full(conn: Conn, tmp_path: Path) -> None:
    client = photo_client(conn, tmp_path)
    recipe_id = rich(conn)
    category_id = recipe_row(conn, recipe_id)[3]
    change_and_publish(conn, recipe_id, "Fudgier brownies", photo="second")
    renamed = f"Renamed {uuid.uuid4().hex[:8]}"
    conn.execute("update categories set name = %s where id = %s", (renamed, category_id))

    response = client.get(f"/recipes/api/admin/recipes/{recipe_id}/versions/1")

    assert response.status_code == 200
    body = response.json()
    assert body["version"]["number"] == 1 and body["version"]["published_at"]
    copy = body["content"]
    assert copy["title"] == content_of(conn, recipe_id, 1)["recipe"]["title"]
    # The Category by id, so its new name.
    assert copy["category"] == {"name": renamed, "is_new": False}
    assert any(e["is_base_pan"] and e["size"] == "8x8" for e in copy["equipment"])
    assert copy["groups"] and copy["method"] and copy["references"]
    assert "issues" not in copy
    # Every Expertise Level.
    assert set(body["revisions"]) == {"beginner", "expert"}
    beginner = body["revisions"]["beginner"]
    assert beginner["new_references"] and beginner["sources"] == [
        {"url": "https://example.com/brownies", "title": "Brownie tips"}
    ]
    # Every scale, with the Author's overrides, as stored.
    assert [s["label"] for s in body["scales"]] == ["½×", "1×", "2×"]
    double = body["scales"][2]
    assert double["overrides"]["bake_time"] == {"min": 35, "max": 40}
    assert double["bake_time"].startswith("35")
    # The replaced photo still displays.
    assert body["photo"] == {
        "large": "https://cdn.test/photos/first-1600.webp",
        "small": "https://cdn.test/photos/first-600.webp",
    }
    assert client.get(f"/recipes/api/admin/recipes/{recipe_id}/versions/9").status_code == 404


def test_restoring_over_http_never_goes_live(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    first_title = content_of(conn, recipe_id, 1)["recipe"]["title"]
    change_and_publish(conn, recipe_id, "Fudgier brownies")
    before = reader(client, slug)
    admin = f"/recipes/api/admin/recipes/{recipe_id}"

    restored = client.post(f"{admin}/versions/1/restore")

    assert restored.status_code == 200
    view = restored.json()
    assert view["recipe"]["pending_changes"] is True
    assert view["working_copy"]["title"] == first_title
    assert reader(client, slug) == before

    published_now = client.post(f"{admin}/publish")
    assert published_now.status_code == 200
    assert reader(client, slug)["title"] == first_title
    assert [m[0] for m in versions(conn, recipe_id)] == [1, 2, 3]
    assert client.post(f"{admin}/versions/8/restore").status_code == 404


def test_restoring_over_http_asks_before_replacing_pending_changes(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    admin = f"/recipes/api/admin/recipes/{recipe_id}"
    client.post(f"{admin}/edit")
    client.post(f"{admin}/edits", json={"op": "basics", "title": "Made on another device"})

    unwarned = client.post(f"{admin}/versions/1/restore", json={"replace_pending": False})
    assert (unwarned.status_code, unwarned.json()["detail"]) == (409, "This replaces your pending changes.")
    assert client.get(admin).json()["working_copy"]["title"] == "Made on another device"

    warned = client.post(f"{admin}/versions/1/restore", json={"replace_pending": True})
    assert warned.status_code == 200
    assert warned.json()["working_copy"]["title"] == content_of(conn, recipe_id, 1)["recipe"]["title"]


def test_no_restore_while_publish_changes_is_rewriting(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    app: Any = client.app
    app.state.publish_changes._set(recipe_id, {"state": "rewriting", "levels": ["expert"], "reasons": []})

    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/versions/1/restore", json={"replace_pending": True})

    assert response.status_code == 409
    assert not has_working_copy(conn, recipe_id)


def test_a_version_this_app_cant_read_is_refused_clearly(conn: Conn, tmp_path: Path) -> None:
    client = photo_client(conn, tmp_path)
    recipe_id = published(conn)
    conn.execute(
        "update recipe_versions set content = content #- '{recipe,groups}' where recipe_id = %s",
        (recipe_id,),
    )
    admin = f"/recipes/api/admin/recipes/{recipe_id}"

    for response in (client.get(f"{admin}/versions/1"), client.post(f"{admin}/versions/1/restore")):
        assert response.status_code == 409
        assert response.json()["detail"].startswith("This Version was saved in a shape")
    assert not has_working_copy(conn, recipe_id)


# ---------- the backfill (spec-reader-chat §12) ----------


def test_the_backfill_saves_version_1_from_live_dated_at_the_first_publish(conn: Conn) -> None:
    recipe_id = published(conn)
    conn.execute("delete from recipe_versions where recipe_id = %s", (recipe_id,))
    first_published_at = recipe_row(conn, recipe_id)[2]
    author_id = conn.execute("select author_id from recipes where id = %s", (recipe_id,)).fetchone()

    assert backfill_versions(conn) >= 1

    saved = versions(conn, recipe_id)
    assert [(number, published_at) for number, published_at, _ in saved] == [(1, first_published_at)]
    assert _canonical(saved[0][2]) == _canonical(snapshot(conn, recipe_id))
    by = conn.execute("select published_by from recipe_versions where recipe_id = %s", (recipe_id,)).fetchone()
    assert by == author_id


def test_the_backfill_runs_once(conn: Conn) -> None:
    recipe_id = published(conn)
    conn.execute("delete from recipe_versions where recipe_id = %s", (recipe_id,))
    backfill_versions(conn)

    assert backfill_versions(conn) == 0
    assert len(versions(conn, recipe_id)) == 1


def test_the_backfill_leaves_recipes_with_a_version_and_drafts_alone(conn: Conn) -> None:
    with_one = published(conn)
    change_and_publish(conn, with_one, "Fudgier brownies")
    before = versions(conn, with_one)
    a_draft = draft(conn)

    backfill_versions(conn)

    assert versions(conn, with_one) == before
    assert versions(conn, a_draft) == []
