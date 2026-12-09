"""The Admin recipe list and the state moves (#57; spec §6 "Admin recipe list", §7 Unpublish,
Archive, Unarchive; §3 Recipe state, No deletes). recipes-dev's database in a rolled-back
transaction, the Author's check overridden, fake AI."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import FakeAI, OneConnectionDatabase
from fastapi.testclient import TestClient
from test_pending import STEP_ONE, client_with, published, reader, revisions_with, step_one
from test_publish import draft, milestones, recipe_row
from test_revisions import beginner, expert

from recipes_api.pending import PublishChanges, start_editing
from recipes_api.publish import PublishRefused, publish
from recipes_api.recipe_list import list_recipes, listed_recipe
from recipes_api.recipe_states import (
    MOVES,
    StateRefused,
    archive,
    check_republish,
    republish_live,
    unarchive,
    unpublish,
)
from recipes_api.review import apply_edit
from recipes_api.working_copy import LIVE, load_parsed, stage_queue, stage_running

Conn = psycopg.Connection[Any]

STATES = ("draft", "published", "unpublished", "archived")
ACTIONS = {
    "unpublish": unpublish,
    "republish": republish_live,
    "archive": archive,
    "unarchive": unarchive,
}


def no_status(_: int) -> None:
    return None


def set_state(conn: Conn, recipe_id: int, state: str) -> None:
    conn.execute("update recipes set state = %s where id = %s", (state, recipe_id))


def state_of(conn: Conn, recipe_id: int) -> str:
    state: str = recipe_row(conn, recipe_id)[0]
    return state


# ---------- moves ----------


def test_only_the_spec_s_moves_are_allowed(conn: Conn) -> None:
    # draft → published ⇄ unpublished → archived, and draft ⇄ archived.
    assert MOVES == {
        "unpublish": ("published",),
        "republish": ("unpublished",),
        "archive": ("draft", "unpublished"),
        "unarchive": ("archived",),
    }


@pytest.mark.parametrize(
    ("action", "state"),
    [(action, state) for action in ACTIONS for state in STATES if state not in MOVES[action]],
)
def test_every_other_state_move_is_refused_and_changes_nothing(conn: Conn, action: str, state: str) -> None:
    recipe_id = published(conn)
    set_state(conn, recipe_id, state)
    with pytest.raises(StateRefused) as refused:
        ACTIONS[action](conn, recipe_id)
    assert refused.value.status == 409
    assert state_of(conn, recipe_id) == state


def test_a_move_on_no_such_recipe_is_not_found(conn: Conn) -> None:
    for move in ACTIONS.values():
        with pytest.raises(StateRefused) as refused:
            move(conn, 999_999_999)
        assert refused.value.status == 404


def test_publish_reaches_published_only_from_draft(conn: Conn) -> None:
    for state in ("unpublished", "archived"):
        recipe_id = published(conn)
        start_editing(conn, recipe_id)
        set_state(conn, recipe_id, state)
        with pytest.raises(PublishRefused):
            publish(conn, recipe_id)
    # A Republish never publishes a draft.
    recipe_id = draft(conn)
    with pytest.raises(PublishRefused):
        publish(conn, recipe_id, republish=True)
    with pytest.raises(StateRefused):
        check_republish(conn, recipe_id, "changes")
    assert state_of(conn, recipe_id) == "draft"


def test_unpublish_keeps_everything_and_republish_brings_back_the_last_live_recipe(conn: Conn) -> None:
    recipe_id = published(conn)
    before = recipe_row(conn, recipe_id)
    live = load_parsed(conn, recipe_id, LIVE)

    unpublish(conn, recipe_id)
    assert state_of(conn, recipe_id) == "unpublished"
    assert load_parsed(conn, recipe_id, LIVE) == live

    assert check_republish(conn, recipe_id, None) == "live"
    republish_live(conn, recipe_id)
    # Same slug, same first_published_at (its place in "newest first"), no new Milestone.
    assert recipe_row(conn, recipe_id) == before
    assert [m[0] for m in milestones(conn, recipe_id)] == [1]


def test_republish_with_pending_changes_asks_which(conn: Conn) -> None:
    recipe_id = published(conn)
    unpublish(conn, recipe_id)
    start_editing(conn, recipe_id)

    with pytest.raises(StateRefused) as refused:
        check_republish(conn, recipe_id, None)
    assert refused.value.status == 409
    assert refused.value.detail.startswith("This Recipe has pending changes")
    assert refused.value.extra == {"pending_changes": True}
    assert check_republish(conn, recipe_id, "changes") == "changes"
    assert check_republish(conn, recipe_id, "live") == "live"


def test_republishing_changes_needs_pending_changes(conn: Conn) -> None:
    recipe_id = published(conn)
    unpublish(conn, recipe_id)
    with pytest.raises(StateRefused) as refused:
        check_republish(conn, recipe_id, "changes")
    assert refused.value.detail == "There are no pending changes to publish."


def test_archive_from_draft_or_unpublished_and_unarchive_returns_to_draft(conn: Conn) -> None:
    fresh = draft(conn)
    archive(conn, fresh)
    assert state_of(conn, fresh) == "archived"
    unarchive(conn, fresh)
    assert state_of(conn, fresh) == "draft"

    recipe_id = published(conn)
    slug, first_published_at = recipe_row(conn, recipe_id)[1:3]
    live = load_parsed(conn, recipe_id, LIVE)
    assert live is not None
    unpublish(conn, recipe_id)
    archive(conn, recipe_id)
    unarchive(conn, recipe_id)

    # A draft again, never straight to published, keeping its slug, Milestones and
    # first_published_at; its last live content is copied in to review.
    assert recipe_row(conn, recipe_id)[:3] == ("draft", slug, first_published_at)
    assert [m[0] for m in milestones(conn, recipe_id)] == [1]
    copy = load_parsed(conn, recipe_id)
    assert copy is not None and copy["title"] == live["title"]
    # Publishing it again changes nothing, so saves no Milestone, and keeps its place.
    result = publish(conn, recipe_id)
    assert result.milestone is None
    assert recipe_row(conn, recipe_id)[:3] == ("published", slug, first_published_at)


def test_unarchive_keeps_pending_changes_as_the_draft(conn: Conn) -> None:
    recipe_id = published(conn)
    unpublish(conn, recipe_id)
    start_editing(conn, recipe_id)
    apply_edit(conn, recipe_id, {"op": "basics", "title": "Kept while archived"})
    archive(conn, recipe_id)
    unarchive(conn, recipe_id)
    copy = load_parsed(conn, recipe_id)
    assert copy is not None and copy["title"] == "Kept while archived"


def test_archive_waits_for_running_stages(conn: Conn) -> None:
    recipe_id = draft(conn)
    stage_queue(conn, recipe_id, "expert")
    with pytest.raises(StateRefused) as refused:
        archive(conn, recipe_id)
    assert refused.value.detail.startswith("Wait for the steps")
    assert state_of(conn, recipe_id) == "draft"


# ---------- the list ----------


def test_the_list_shows_state_pending_changes_and_progress(conn: Conn) -> None:
    ready = draft(conn)
    unreviewed = draft(conn, revisions=False)
    live = published(conn)
    changed = published(conn)
    start_editing(conn, changed)
    apply_edit(conn, changed, {"op": "step", "number": 1, "text": STEP_ONE, "substeps": []})
    running = draft(conn)
    stage_queue(conn, running, "beginner")
    stage_running(conn, running, "beginner")
    failed = draft(conn)
    conn.execute(
        "update publishing_stages set state = 'failed', error = 'x' where recipe_id = %s and stage = 'expert'",
        (failed,),
    )
    shelved = draft(conn)
    archive(conn, shelved)

    listed = {r["id"]: r for r in list_recipes(conn, archived=False, publish_status=no_status, author_id=None)}

    def shown(recipe_id: int) -> tuple[Any, ...]:
        r = listed[recipe_id]
        return r["state"], r["pending_changes"], r["progress"]

    assert shown(ready) == ("draft", False, "ready_to_publish")
    assert shown(unreviewed) == ("draft", False, "ready_to_review")
    assert shown(live) == ("published", False, None)
    # Its stale Revisions are rewritten by "Publish changes" itself.
    assert shown(changed) == ("published", True, "ready_to_publish")
    assert shown(running) == ("draft", False, "processing")
    assert shown(failed) == ("draft", False, "needs_attention")
    assert shelved not in listed
    # Newest first.
    ids = [r["id"] for r in list_recipes(conn, archived=False, publish_status=no_status, author_id=None)]
    assert ids.index(failed) < ids.index(running) < ids.index(ready)

    archived = list_recipes(conn, archived=True, publish_status=no_status, author_id=None)
    assert [r["state"] for r in archived if r["id"] == shelved] == ["archived"]
    assert all(r["state"] == "archived" for r in archived)


def test_the_list_follows_publish_changes(conn: Conn) -> None:
    recipe_id = published(conn)
    start_editing(conn, recipe_id)
    rewriting = {"state": "rewriting", "levels": ["expert"], "reasons": []}
    attention = {"state": "needs_attention", "levels": [], "reasons": ["Fails"]}
    assert listed_recipe(conn, recipe_id, lambda _: rewriting)["progress"] == "processing"  # type: ignore[index]
    assert listed_recipe(conn, recipe_id, lambda _: attention)["progress"] == "needs_attention"  # type: ignore[index]
    assert listed_recipe(conn, 999_999_999, no_status) is None


# ---------- over HTTP ----------


def admin(recipe_id: int, path: str = "") -> str:
    return f"/recipes/api/admin/recipes/{recipe_id}{path}"


def test_unpublish_hides_the_recipe_from_readers_and_republish_brings_it_back(
    conn: Conn, tmp_path: Path
) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    before = reader(client, slug)

    response = client.post(admin(recipe_id, "/unpublish"))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["recipe"]["state"] == "unpublished"
    assert client.get(f"/recipes/api/recipes/{slug}").status_code == 404
    listed = client.get("/recipes/api/admin/recipes").json()
    assert [r["state"] for r in listed["recipes"] if r["id"] == recipe_id] == ["unpublished"]
    assert client.post(admin(recipe_id, "/unpublish")).status_code == 409

    republished = client.post(admin(recipe_id, "/republish"))
    assert republished.status_code == 200
    assert republished.json()["recipe"]["state"] == "published"
    assert reader(client, slug) == before
    assert [m[0] for m in milestones(conn, recipe_id)] == [1]


def test_republish_over_http_asks_then_publishes_the_changes(conn: Conn, tmp_path: Path) -> None:
    beginner_ai, expert_ai = FakeAI([beginner()]), FakeAI([expert()])
    client = client_with(conn, tmp_path, revisions_with(conn, beginner_ai, expert_ai))
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    client.post(admin(recipe_id, "/unpublish"))
    client.post(admin(recipe_id, "/edit"))
    client.post(admin(recipe_id, "/edits"), json={"op": "step", "number": 1, "text": STEP_ONE, "substeps": []})

    asked = client.post(admin(recipe_id, "/republish"))
    assert asked.status_code == 409
    assert asked.json()["pending_changes"] is True
    assert asked.json()["detail"].startswith("This Recipe has pending changes")
    assert state_of(conn, recipe_id) == "unpublished"

    # Stale Revisions are rewritten first (inline here), then the changes go live.
    response = client.post(admin(recipe_id, "/republish"), json={"with": "changes"})
    assert response.status_code == 202
    assert len(beginner_ai.calls) == len(expert_ai.calls) == 1
    assert state_of(conn, recipe_id) == "published"
    assert "neatly" in step_one(reader(client, slug))
    assert [m[0] for m in milestones(conn, recipe_id)] == [1, 2]
    shown = client.get(admin(recipe_id)).json()
    assert shown["recipe"]["pending_changes"] is False


def test_republish_last_live_keeps_the_pending_changes(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    client.post(admin(recipe_id, "/unpublish"))
    client.post(admin(recipe_id, "/edit"))
    client.post(admin(recipe_id, "/edits"), json={"op": "basics", "title": "Not yet"})

    response = client.post(admin(recipe_id, "/republish"), json={"with": "live"})

    assert response.status_code == 200
    assert response.json()["recipe"]["state"] == "published"
    assert response.json()["recipe"]["pending_changes"] is True
    assert reader(client, slug)["title"] != "Not yet"
    assert [m[0] for m in milestones(conn, recipe_id)] == [1]


def test_archive_and_unarchive_over_http(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    assert client.post(admin(recipe_id, "/archive")).status_code == 409  # unpublish it first
    client.post(admin(recipe_id, "/unpublish"))

    archived = client.post(admin(recipe_id, "/archive"))
    assert archived.status_code == 200
    assert archived.json()["recipe"]["state"] == "archived"
    assert recipe_id not in [r["id"] for r in client.get("/recipes/api/admin/recipes").json()["recipes"]]
    shelf = client.get("/recipes/api/admin/recipes", params={"archived": "true"}).json()
    assert recipe_id in [r["id"] for r in shelf["recipes"]]
    assert shelf["archived"] >= 1
    assert client.post(admin(recipe_id, "/republish")).status_code == 409

    unarchived = client.post(admin(recipe_id, "/unarchive"))
    assert unarchived.status_code == 200
    assert unarchived.json()["recipe"]["state"] == "draft"
    assert unarchived.json()["recipe"]["progress"] == "ready_to_publish"
    assert client.post(admin(999_999_999, "/unarchive")).status_code == 404


def test_there_is_no_delete_anywhere(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = draft(conn)
    for path in (admin(recipe_id), "/recipes/api/admin/recipes", admin(recipe_id, "/archive")):
        assert client.delete(path).status_code in (404, 405)
    assert state_of(conn, recipe_id) == "draft"
    app: Any = client.app
    # Every route the app has, as its OpenAPI schema lists them (included routers too).
    deletes = [
        path for path, methods in app.openapi()["paths"].items() if "delete" in methods and "{path}" not in path
    ]
    # The only delete is a Revision note's.
    assert deletes == ["/recipes/api/admin/recipes/{recipe_id}/revision-notes/{note_id}"]


def test_no_move_while_the_changes_are_being_published(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    start_editing(conn, recipe_id)
    app: Any = client.app
    app.state.publish_changes._set(recipe_id, {"state": "rewriting", "levels": ["expert"], "reasons": []})

    refused = client.post(admin(recipe_id, "/unpublish"))

    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("The changes are being published")
    assert state_of(conn, recipe_id) == "published"
    set_state(conn, recipe_id, "unpublished")
    assert client.post(admin(recipe_id, "/republish"), json={"with": "live"}).status_code == 409
    assert state_of(conn, recipe_id) == "unpublished"


def test_a_republish_with_changes_goes_live_only_while_still_unpublished(conn: Conn) -> None:
    recipe_id = published(conn)
    unpublish(conn, recipe_id)
    start_editing(conn, recipe_id)
    republish_live(conn, recipe_id)  # the Author chose what was last live meanwhile
    with pytest.raises(PublishRefused):
        publish(conn, recipe_id, republish=True)
    assert load_parsed(conn, recipe_id) is not None  # still pending


def test_a_republish_publish_changes_never_publishes_a_draft(conn: Conn) -> None:
    changes = PublishChanges(OneConnectionDatabase(conn), revisions_with(conn, None, None), submit=lambda t: t())
    recipe_id = draft(conn)
    with pytest.raises(PublishRefused):
        changes.request(recipe_id, republish=True)
    assert state_of(conn, recipe_id) == "draft"


# ---------- an archived Recipe can't be changed (#81) ----------

ARCHIVED_CHANGES: list[tuple[str, str, dict[str, Any]]] = [
    ("post", "/stages/beginner/retry", {}),
    ("post", "/revisions", {}),
    ("post", "/revisions/beginner", {"json": {"instruction": ""}}),
    ("put", "/revision-notes/1", {"json": {"text": "A note"}}),
    ("delete", "/revision-notes/1", {}),
    ("put", "/scales/half", {"json": {"oven_temperature": 350}}),
    ("post", "/edits", {"json": {"op": "basics", "title": "Not while archived"}}),
    ("post", "/publish", {}),
    ("post", "/edit", {}),
    ("post", "/discard", {}),
    ("post", "/paste", {"json": {"text": "Brownies\n\n1 cup flour\n\nMix."}}),
    ("post", "/milestones/1/restore", {"json": {"replace_pending": True}}),
    ("put", "/photo", {"content": b"not really a photo", "headers": {"content-type": "image/jpeg"}}),
]


@pytest.mark.parametrize(("method", "path", "body"), ARCHIVED_CHANGES, ids=[p for _, p, _ in ARCHIVED_CHANGES])
def test_an_archived_recipe_refuses_every_change(
    conn: Conn, tmp_path: Path, method: str, path: str, body: dict[str, Any]
) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = draft(conn)
    archive(conn, recipe_id)
    before = load_parsed(conn, recipe_id)

    response = client.request(method.upper(), admin(recipe_id, path), **body)

    assert response.status_code == 409
    assert response.json()["detail"] == "This Recipe is archived. Unarchive it first."
    assert response.headers["cache-control"] == "no-store"
    assert state_of(conn, recipe_id) == "archived"
    assert load_parsed(conn, recipe_id) == before


def test_an_archived_recipe_can_still_be_read_and_unarchived(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = draft(conn)
    archive(conn, recipe_id)

    assert client.get(admin(recipe_id)).status_code == 200
    assert client.post(admin(recipe_id, "/unarchive")).status_code == 200
    edited = client.post(admin(recipe_id, "/edits"), json={"op": "basics", "title": "Back again"})
    assert edited.status_code == 200
    assert client.post(admin(999_999_999, "/edits"), json={"op": "basics", "title": "x"}).status_code == 404
