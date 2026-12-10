"""Pending changes (#56; spec §7 Editing): Edit copies a published Recipe's live content into a
Working copy; Readers keep seeing the live Recipe until "Publish changes", which rewrites stale
Revisions first and saves a Milestone when the Recipe changed; "Discard" drops the changes.
recipes-dev's database in a rolled-back transaction, the Author's check overridden, fake AI."""

import itertools
import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import FakeAI, OneConnectionDatabase, brownie_revision
from fastapi.testclient import TestClient
from test_admin_recipes import app_client
from test_publish import draft, milestones, recipe_row
from test_revisions import beginner, expert

from recipes_api.pending import (
    NEEDS_ATTENTION,
    EditRefused,
    PublishChanges,
    discard,
    has_working_copy,
    start_editing,
)
from recipes_api.photos import live_photo, set_photo, working_copy_photo
from recipes_api.processing import Processing
from recipes_api.publish import (
    PublishRefused,
    _canonical,
    _list_id,
    publish,
    revision_problems,
    snapshot,
    stage_states,
)
from recipes_api.review import apply_edit
from recipes_api.revision_store import load_revisions
from recipes_api.revisions import Revisions
from recipes_api.scales import OverrideInput, load_overrides, load_scales, set_overrides
from recipes_api.working_copy import LIVE, WORKING_COPY, load_parsed, stage_queue

Conn = psycopg.Connection[Any]

# Hobbyist step 1 of the brownie, reworded: the Revisions go stale.
STEP_ONE = "Line the {r4} with {r5}, neatly."


def published(conn: Conn, *, override: bool = False) -> int:
    """The brownie, published; with `override`, the Author overrode its bake time at 2×."""
    recipe_id = draft(conn)
    if override:
        set_overrides(conn, recipe_id, 2, OverrideInput(bake_time=(35, 40)))
    publish(conn, recipe_id)
    return recipe_id


def as_milestone(conn: Conn, recipe_id: int, role: str) -> Any:
    """A content row the way a Milestone keeps it, ids renamed by position, to compare copies."""
    return _canonical(snapshot(conn, recipe_id, role))


def problems(conn: Conn, recipe_id: int) -> dict[str, tuple[str, str]]:
    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    return revision_problems(recipe, load_revisions(conn, recipe_id), stage_states(conn, recipe_id))


def chocolate_line(conn: Conn, recipe_id: int) -> Any:
    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    return next(line for g in recipe["groups"] for line in g["lines"] if line["item"] == "Dark chocolate")


# ---------- Edit ----------


def test_edit_copies_the_live_recipe_whole_into_pending_changes(conn: Conn) -> None:
    recipe_id = published(conn, override=True)
    slug = recipe_row(conn, recipe_id)[1]

    assert start_editing(conn, recipe_id) is True

    # Everything the live content holds, new rows: Revisions, sources, scales and overrides too.
    assert as_milestone(conn, recipe_id, WORKING_COPY) == as_milestone(conn, recipe_id, LIVE)
    live, copy = load_parsed(conn, recipe_id, LIVE), load_parsed(conn, recipe_id)
    assert live is not None and copy is not None
    assert copy["groups"][0]["id"] != live["groups"][0]["id"]
    assert load_overrides(conn, recipe_id)[2].bake_time == (35, 40)
    # The copied Revisions still match the Hobbyist Steps: nothing to rewrite.
    assert problems(conn, recipe_id) == {}
    # Still published, at the same slug; a second Edit keeps the pending changes.
    assert recipe_row(conn, recipe_id)[:2] == ("published", slug)
    assert start_editing(conn, recipe_id) is False


def test_a_draft_needs_no_edit_and_an_archived_recipe_cant_be_edited(conn: Conn) -> None:
    recipe_id = draft(conn)
    assert start_editing(conn, recipe_id) is False
    conn.execute("update recipes set state = 'archived' where id = %s", (recipe_id,))
    with pytest.raises(EditRefused) as refused:
        start_editing(conn, recipe_id)
    assert refused.value.status == 409
    with pytest.raises(EditRefused) as missing:
        start_editing(conn, 999_999_999)
    assert missing.value.status == 404


# ---------- Rewrites (spec §7) ----------


def test_hobbyist_step_edits_make_both_revisions_stale(conn: Conn) -> None:
    recipe_id = published(conn)
    start_editing(conn, recipe_id)

    apply_edit(conn, recipe_id, {"op": "step", "number": 1, "text": STEP_ONE, "substeps": []})

    assert {level: kind for level, (kind, _) in problems(conn, recipe_id).items()} == {
        "beginner": "stale",
        "expert": "stale",
    }


def test_amount_and_item_edits_leave_the_revisions_as_they_are(conn: Conn) -> None:
    recipe_id = published(conn)
    start_editing(conn, recipe_id)
    chocolate = chocolate_line(conn, recipe_id)

    apply_edit(
        conn,
        recipe_id,
        {
            "op": "line",
            "id": chocolate["id"],
            "item": "Bittersweet chocolate",
            "item_plural": "Bittersweet chocolate",
            "brand": "",
            "prep_note": "",
            "substitution_note": "",
            "optional": False,
            "no_measure_phrase": "",
            "primary": "weight",
            "measures": [{"kind": "weight", "min": 150, "max": 150, "unit": "g", "unit_plural": "g"}],
        },
    )

    recipe = load_parsed(conn, recipe_id)
    assert recipe is not None
    assert "Bittersweet chocolate" in [line["item"] for g in recipe["groups"] for line in g["lines"]]
    assert problems(conn, recipe_id) == {}


def test_scales_are_recomputed_after_an_edit_keeping_overrides_and_flagging_them(conn: Conn) -> None:
    recipe_id = published(conn, override=True)
    start_editing(conn, recipe_id)
    conn.execute(
        # The bake time lives in its Step: "Bake {r25}".
        "update recipe_references set min = 20 where ref_number = 25 and content_id ="
        " (select id from recipe_contents where recipe_id = %s and role = 'working_copy')",
        (recipe_id,),
    )

    # Any edit recomputes the scales.
    apply_edit(conn, recipe_id, {"op": "basics", "title": "Brownies, shorter bake"})

    double = load_scales(conn, recipe_id)[2]
    assert double.stale_overrides == ("bake_time",)
    assert double.bake_time is not None and double.bake_time.min == 35
    # The live scales are untouched.
    assert load_scales(conn, recipe_id, LIVE)[2].stale_overrides == ()


# ---------- Publish changes ----------


def test_publishing_changes_replaces_the_live_recipe_and_saves_a_milestone(conn: Conn) -> None:
    recipe_id = published(conn)
    first = recipe_row(conn, recipe_id)
    start_editing(conn, recipe_id)
    apply_edit(conn, recipe_id, {"op": "basics", "title": "Fudgier brownies"})

    result = publish(conn, recipe_id)

    assert result.milestone == 2
    assert recipe_row(conn, recipe_id) == first  # state, slug, first_published_at, Category
    live = load_parsed(conn, recipe_id, LIVE)
    assert live is not None and live["title"] == "Fudgier brownies"
    assert load_parsed(conn, recipe_id) is None
    assert [m[0] for m in milestones(conn, recipe_id)] == [1, 2]
    assert milestones(conn, recipe_id)[1][2]["recipe"]["title"] == "Fudgier brownies"
    # Nothing pending now.
    with pytest.raises(PublishRefused) as refused:
        publish(conn, recipe_id)
    assert refused.value.detail == "There are no pending changes to publish."


def test_publishing_changes_that_change_nothing_saves_no_milestone(conn: Conn) -> None:
    recipe_id = published(conn)
    start_editing(conn, recipe_id)
    apply_edit(conn, recipe_id, {"op": "basics", "title": "Something else"})
    apply_edit(conn, recipe_id, {"op": "basics", "title": load_parsed(conn, recipe_id, LIVE)["title"]})  # type: ignore[index]

    assert publish(conn, recipe_id).milestone is None
    assert [m[0] for m in milestones(conn, recipe_id)] == [1]


def test_an_unpublished_recipes_changes_wait_for_its_republish(conn: Conn) -> None:
    recipe_id = published(conn)
    conn.execute("update recipes set state = 'unpublished' where id = %s", (recipe_id,))
    assert start_editing(conn, recipe_id) is True
    with pytest.raises(PublishRefused) as refused:
        publish(conn, recipe_id)
    assert refused.value.status == 409


# ---------- Discard ----------


def test_discard_drops_the_pending_changes_and_keeps_the_live_recipe(conn: Conn) -> None:
    recipe_id = published(conn)
    before = as_milestone(conn, recipe_id, LIVE)
    start_editing(conn, recipe_id)
    apply_edit(conn, recipe_id, {"op": "step", "number": 1, "text": STEP_ONE, "substeps": []})

    discard(conn, recipe_id)

    assert load_parsed(conn, recipe_id) is None
    assert as_milestone(conn, recipe_id, LIVE) == before
    with pytest.raises(EditRefused):
        discard(conn, recipe_id)  # nothing left to discard


def test_discard_is_refused_for_a_draft_and_while_a_stage_runs(conn: Conn) -> None:
    with pytest.raises(EditRefused):
        discard(conn, draft(conn))
    recipe_id = published(conn)
    start_editing(conn, recipe_id)
    stage_queue(conn, recipe_id, "expert")
    with pytest.raises(EditRefused) as refused:
        discard(conn, recipe_id)
    assert refused.value.detail.startswith("Wait for the steps")


# ---------- over HTTP: what Readers see ----------


def revisions_with(conn: Conn, beginner_ai: FakeAI | None, expert_ai: FakeAI | None) -> Revisions:
    return Revisions(OneConnectionDatabase(conn), beginner_ai, expert_ai, None, submit=lambda t: t(), heartbeat_seconds=None)


def client_with(conn: Conn, tmp_path: Path, revisions: Revisions | None = None) -> TestClient:
    database = OneConnectionDatabase(conn)
    revisions = revisions or revisions_with(conn, None, None)
    client = app_client(tmp_path, database, Processing(database, None, submit=lambda t: t()), revisions)
    app: Any = client.app
    # Inline, with a clock that runs a minute a look: a wait that never ends gives up at once.
    minutes = itertools.count(step=60)
    app.state.publish_changes = PublishChanges(
        database, revisions, submit=lambda t: t(), clock=lambda: float(next(minutes)), sleep=lambda _: None
    )
    return client


def reader(client: TestClient, slug: str) -> dict[str, Any]:
    page = client.get(f"/recipes/api/recipes/{slug}")
    assert page.status_code == 200
    body: dict[str, Any] = page.json()
    return body


def step_one(page: dict[str, Any]) -> str:
    return "".join(part["text"] for part in page["method"][0]["parts"])


def test_readers_see_the_live_recipe_until_the_changes_are_published(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    admin = f"/recipes/api/admin/recipes/{recipe_id}"
    before = reader(client, slug)

    opened = client.post(f"/recipes/api/admin/slugs/{slug}/edit")
    assert opened.json() == {"id": recipe_id}
    view = client.get(admin).json()
    assert view["recipe"]["pending_changes"] is True
    assert view["recipe"]["slug_editable"] is False
    assert view["working_copy"]["title"] == before["title"]
    assert view["publish_changes"] is None
    edited = client.post(f"{admin}/edits", json={"op": "basics", "title": "Fudgier brownies"})
    assert edited.status_code == 200

    # Pending: Readers still get the live Recipe.
    assert reader(client, slug) == before

    response = client.post(f"{admin}/publish")
    assert response.status_code == 200
    assert response.json()["recipe"]["pending_changes"] is False
    after = reader(client, slug)
    assert after["title"] == "Fudgier brownies"
    assert [m[0] for m in milestones(conn, recipe_id)] == [1, 2]


def test_discard_over_http_leaves_readers_with_the_live_recipe(conn: Conn, tmp_path: Path) -> None:
    client = client_with(conn, tmp_path)
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    admin = f"/recipes/api/admin/recipes/{recipe_id}"
    before = reader(client, slug)
    assert client.post(f"{admin}/edit").json()["recipe"]["pending_changes"] is True
    client.post(f"{admin}/edits", json={"op": "basics", "title": "Gone soon"})

    discarded = client.post(f"{admin}/discard")

    assert discarded.status_code == 200
    assert discarded.json()["recipe"]["pending_changes"] is False
    assert discarded.json()["working_copy"] is None
    assert reader(client, slug) == before
    assert client.post(f"{admin}/discard").status_code == 409
    assert client.post("/recipes/api/admin/slugs/no-such-recipe-anywhere/edit").status_code == 404


def test_publish_changes_rewrites_stale_revisions_first(conn: Conn, tmp_path: Path) -> None:
    beginner_ai, expert_ai = FakeAI([beginner()]), FakeAI([expert()])
    client = client_with(conn, tmp_path, revisions_with(conn, beginner_ai, expert_ai))
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    admin = f"/recipes/api/admin/recipes/{recipe_id}"
    client.post(f"{admin}/edit")
    client.post(f"{admin}/edits", json={"op": "step", "number": 1, "text": STEP_ONE, "substeps": []})
    assert "neatly" not in step_one(reader(client, slug))

    response = client.post(f"{admin}/publish")

    # The rewrites ran (inline here), then the Publish.
    assert response.status_code == 202
    assert len(beginner_ai.calls) == len(expert_ai.calls) == 1
    assert "neatly" in expert_ai.calls[0].user
    shown = client.get(admin).json()
    assert shown["recipe"]["pending_changes"] is False
    assert shown["publish_changes"] is None
    assert "neatly" in step_one(reader(client, slug))
    assert [m[0] for m in milestones(conn, recipe_id)] == [1, 2]
    assert problems_live(conn, recipe_id) == {}


def problems_live(conn: Conn, recipe_id: int) -> dict[str, tuple[str, str]]:
    recipe = load_parsed(conn, recipe_id, LIVE)
    assert recipe is not None
    return revision_problems(recipe, load_revisions(conn, recipe_id, LIVE), {})


def test_a_rewrite_that_still_fails_its_checks_puts_nothing_live(conn: Conn, tmp_path: Path) -> None:
    failing = brownie_revision()
    failing[0]["text"] = "Line the pan."  # drops {r4} and {r5}, on both tries
    beginner_ai, expert_ai = FakeAI([beginner()]), FakeAI([expert(failing), expert(failing)])
    client = client_with(conn, tmp_path, revisions_with(conn, beginner_ai, expert_ai))
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    admin = f"/recipes/api/admin/recipes/{recipe_id}"
    before = reader(client, slug)
    client.post(f"{admin}/edit")
    client.post(f"{admin}/edits", json={"op": "step", "number": 1, "text": STEP_ONE, "substeps": []})

    assert client.post(f"{admin}/publish").status_code == 202

    shown = client.get(admin).json()
    assert shown["recipe"]["pending_changes"] is True
    assert shown["publish_changes"]["state"] == NEEDS_ATTENTION
    [reason] = shown["publish_changes"]["reasons"]
    assert reason.startswith("The Expert version fails its checks (")
    assert reader(client, slug) == before
    assert [m[0] for m in milestones(conn, recipe_id)] == [1]


def test_paste_starts_the_pending_changes_over_and_keeps_the_slug(conn: Conn, tmp_path: Path) -> None:
    recipe_id = published(conn)
    slug = recipe_row(conn, recipe_id)[1]
    queued: list[Any] = []
    database = OneConnectionDatabase(conn)
    ai = FakeAI([])
    client = app_client(tmp_path, database, Processing(database, ai, submit=queued.append))
    before = reader(client, slug)

    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/paste", json={"text": "Better brownies, pasted"})

    assert response.status_code == 202
    assert len(queued) == 1  # Processing runs again, in the background
    row = conn.execute(
        "select pasted_text from recipe_contents where recipe_id = %s and role = 'working_copy'", (recipe_id,)
    ).fetchone()
    assert row is not None and row[0] == "Better brownies, pasted"
    view = client.get(f"/recipes/api/admin/recipes/{recipe_id}").json()
    assert view["processing"]["state"] == "waiting"
    assert view["recipe"]["slug"] == slug and view["recipe"]["pending_changes"] is True
    assert reader(client, slug) == before
    # Not while it runs.
    again = client.post(f"/recipes/api/admin/recipes/{recipe_id}/paste", json={"text": "Again"})
    assert again.status_code == 409


def test_a_refused_paste_leaves_no_pending_changes(conn: Conn, tmp_path: Path) -> None:
    recipe_id = published(conn)
    database = OneConnectionDatabase(conn)
    client = app_client(tmp_path, database, Processing(database, None, submit=lambda t: t()))

    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/paste", json={"text": "Better brownies"})

    assert response.status_code == 503  # no AI on the server
    assert not has_working_copy(conn, recipe_id)


def test_a_huge_paste_on_a_recipe_is_refused_in_words(conn: Conn, tmp_path: Path) -> None:
    recipe_id = published(conn)
    database = OneConnectionDatabase(conn)
    client = app_client(tmp_path, database, Processing(database, None, submit=lambda t: t()))

    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/paste", json={"text": "x" * 50_001})

    assert response.status_code == 422
    assert response.json() == {"detail": "That's too long to be one recipe: keep it under 50,000 characters."}
    assert not has_working_copy(conn, recipe_id)


def test_discard_settles_a_stage_that_failed_on_the_dropped_changes(conn: Conn) -> None:
    recipe_id = published(conn)
    start_editing(conn, recipe_id)
    conn.execute(
        "update publishing_stages set state = 'failed', error = 'Processing failed.'"
        " where recipe_id = %s and stage = 'processing'",
        (recipe_id,),
    )

    discard(conn, recipe_id)

    assert stage_states(conn, recipe_id)["processing"] == "done"


def test_a_new_photo_is_a_pending_change_until_published(conn: Conn) -> None:
    recipe_id = draft(conn)
    set_photo(conn, recipe_id, "old-1600.webp", "old-600.webp")
    publish(conn, recipe_id)
    start_editing(conn, recipe_id)
    assert working_copy_photo(conn, recipe_id) == {"large": "old-1600.webp", "small": "old-600.webp"}

    set_photo(conn, recipe_id, "new-1600.webp", "new-600.webp")

    assert live_photo(conn, recipe_id) == {"large": "old-1600.webp", "small": "old-600.webp"}
    publish(conn, recipe_id)
    assert live_photo(conn, recipe_id) == {"large": "new-1600.webp", "small": "new-600.webp"}
    photos = [m[2]["photo"]["large"] for m in milestones(conn, recipe_id)]
    assert photos == ["old-1600.webp", "new-1600.webp"]  # each Milestone keeps its own photo


class NameTakenMeanwhile:
    """The connection, except that just after Publish looks a list name up (and doesn't find
    it), a rename or another Publish takes that name, in another case."""

    def __init__(self, conn: Conn, table: str, taken: str) -> None:
        self.conn, self.table, self.taken, self.done = conn, table, taken, False

    def execute(self, sql: str, params: Any = None) -> Any:
        result = self.conn.execute(sql, params)
        if not self.done and sql.startswith(f"select id from {self.table} where lower(name)"):
            self.done = True
            self.conn.execute(f"insert into {self.table} (name) values (%s)", (self.taken,))
            return self.conn.execute("select 1 where false")
        return result


def test_publish_takes_a_list_name_another_change_added_meanwhile(conn: Conn) -> None:
    name = f"Race category {uuid.uuid4().hex[:8]}"
    racing: Any = NameTakenMeanwhile(conn, "categories", name.upper())

    category_id = _list_id(racing, "categories", name, {})

    row = conn.execute("select name from categories where id = %s", (category_id,)).fetchone()
    assert row is not None and row[0] == name.upper()  # no clash, no second Category
    count = conn.execute("select count(*) from categories where lower(name) = lower(%s)", (name,)).fetchone()
    assert count is not None and count[0] == 1


def test_changes_discarded_while_rewriting_leave_nothing_to_attend_to(conn: Conn) -> None:
    recipe_id = published(conn)
    start_editing(conn, recipe_id)
    changes = PublishChanges(OneConnectionDatabase(conn), revisions_with(conn, None, None), submit=lambda t: t())
    discard(conn, recipe_id)

    changes._finish(recipe_id)  # the rewrites finished after the Discard

    assert changes.status(recipe_id) is None
