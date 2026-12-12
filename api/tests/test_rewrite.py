"""Rewrite and Revision notes (#47) with fake AI clients: "Rewrite" on one level reruns only that
level's stage, with checks; its instruction is saved as a Revision note for that level, which the
Author can edit or remove; every later rewrite of that level sends all of its notes. Stored ones
go to recipes-dev in a rolled-back transaction."""

from typing import Any

import psycopg
from fakes import admin_id, FakeAI, brownie_revision, parsed
from fastapi.testclient import TestClient
from test_revisions import (  # noqa: F401 (fixtures)
    NOTES,
    batcher,
    beginner,
    client_for,
    draft,
    expert,
    recipe_id,
    revision_states,
    revisions,
)

from recipes_api.revision_prompt import AUTHOR_NOTES_HEADING
from recipes_api.revisions import write_revision
from recipes_api.working_copy import create_from_paste, save_parsed, stage_done, stage_running

Conn = psycopg.Connection[Any]


def rewrite(client: TestClient, recipe_id: int, level: str, instruction: str = "") -> Any:
    return client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions/{level}", json={"instruction": instruction})


def notes_of(shown: dict[str, Any], level: str) -> list[str]:
    return [n["text"] for n in shown["revision_notes"][level]]


# ---------- the prompt ----------


def test_each_levels_notes_are_sent_with_its_rewrite_and_its_retry() -> None:
    method = brownie_revision()
    method[0]["text"] = "Line the pan."  # fails a check, so it is retried
    ai = FakeAI([expert(method), expert()])
    author_notes = ["Don't tell them to sift the flour.", "Say 'pan', not 'tin'."]

    write_revision(ai, "expert", parsed("brownie"), batcher(), author_notes=author_notes)

    for call in ai.calls:
        assert AUTHOR_NOTES_HEADING in call.user
        assert "- Don't tell them to sift the flour.\n- Say 'pan', not 'tin'." in call.user


def test_beginner_gets_its_notes_too_and_no_notes_means_no_section() -> None:
    ai = FakeAI([beginner(), beginner()])

    write_revision(ai, "beginner", parsed("brownie"), batcher(), NOTES, author_notes=["Explain creaming."])
    write_revision(ai, "beginner", parsed("brownie"), batcher(), NOTES)

    assert "- Explain creaming." in ai.calls[0].user
    assert AUTHOR_NOTES_HEADING not in ai.calls[1].user


def test_a_note_written_over_several_lines_is_one_item() -> None:
    ai = FakeAI([expert()])

    write_revision(ai, "expert", parsed("brownie"), batcher(), author_notes=["Keep it short.\n  No sifting."])

    assert ai.calls[0].user.endswith("\n- Keep it short. No sifting.")


# ---------- Rewrite, stored ----------


def test_rewrite_reruns_only_that_levels_stage_with_checks(conn: Conn, recipe_id: int, client_for: Any) -> None:
    failing = brownie_revision()
    failing[0]["text"] = "Line the pan."
    beginner_ai = FakeAI([beginner()])
    expert_ai = FakeAI([expert(), expert(failing), expert(failing)])
    client = client_for(revisions(conn, beginner_ai, expert_ai))
    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")

    response = rewrite(client, recipe_id, "expert")

    assert response.status_code == 202
    assert len(beginner_ai.calls) == 1 and len(expert_ai.calls) == 3
    shown = draft(client, recipe_id)
    assert shown["expert"]["state"] == "done"
    assert shown["revisions"]["expert"]["checks"] == ["Missing links: square pan, parchment paper"]
    assert "Expert Revision: Missing links: square pan, parchment paper" in [
        i["text"] for i in shown["working_copy"]["issues"]["check"]
    ]
    assert shown["revisions"]["beginner"]["checks"] == []


def test_an_instruction_is_saved_as_a_note_and_every_later_rewrite_sends_them_all(
    conn: Conn, recipe_id: int, client_for: Any
) -> None:
    beginner_ai = FakeAI([beginner(), beginner(), beginner(), beginner()])
    expert_ai = FakeAI([expert(), expert()])
    client = client_for(revisions(conn, beginner_ai, expert_ai))

    rewrite(client, recipe_id, "beginner", "  Don't tell them to sift the flour.  ")
    rewrite(client, recipe_id, "beginner", "Explain what creaming looks like.")
    rewrite(client, recipe_id, "beginner")
    rewrite(client, recipe_id, "expert", "Keep step 3 as one line.")

    shown = draft(client, recipe_id)
    assert notes_of(shown, "beginner") == ["Don't tell them to sift the flour.", "Explain what creaming looks like."]
    assert notes_of(shown, "expert") == ["Keep step 3 as one line."]
    first, second, third = (call.user for call in beginner_ai.calls[:3])
    assert "- Don't tell them to sift the flour." in first and "- Explain what creaming" not in first
    assert "- Don't tell them to sift the flour.\n- Explain what creaming looks like." in second
    assert "- Don't tell them to sift the flour.\n- Explain what creaming looks like." in third
    # A level's notes are its own.
    assert "- Don't tell them to sift" not in expert_ai.calls[0].user and "- Keep step 3 as one line." in expert_ai.calls[0].user

    # Writing both again (from Review, or a Publish) sends them too.
    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")
    assert "- Explain what creaming looks like." in beginner_ai.calls[3].user
    assert "- Keep step 3 as one line." in expert_ai.calls[1].user


def test_notes_can_be_edited_and_removed_and_the_next_rewrite_sends_what_is_left(
    conn: Conn, recipe_id: int, client_for: Any
) -> None:
    beginner_ai = FakeAI([beginner(), beginner(), beginner()])
    client = client_for(revisions(conn, beginner_ai, FakeAI([])))
    rewrite(client, recipe_id, "beginner", "Don't sift.")
    rewrite(client, recipe_id, "beginner", "Mention the oven light.")
    first, second = draft(client, recipe_id)["revision_notes"]["beginner"]

    edited = client.put(
        f"/recipes/api/admin/recipes/{recipe_id}/revision-notes/{first['id']}",
        json={"text": "Don't tell them to sift the flour."},
    )
    assert edited.status_code == 200
    assert notes_of(edited.json(), "beginner") == ["Don't tell them to sift the flour.", "Mention the oven light."]
    removed = client.delete(f"/recipes/api/admin/recipes/{recipe_id}/revision-notes/{second['id']}")
    assert removed.status_code == 200
    assert notes_of(removed.json(), "beginner") == ["Don't tell them to sift the flour."]

    rewrite(client, recipe_id, "beginner")
    assert "- Don't tell them to sift the flour." in beginner_ai.calls[2].user
    assert "oven light" not in beginner_ai.calls[2].user


def test_a_note_cant_be_blank_and_must_be_this_recipes(conn: Conn, recipe_id: int, client_for: Any) -> None:
    client = client_for(revisions(conn, FakeAI([beginner()]), FakeAI([])))
    rewrite(client, recipe_id, "beginner", "Don't sift.")
    [note] = draft(client, recipe_id)["revision_notes"]["beginner"]
    other = create_from_paste(conn, "Another recipe", admin_id(conn))

    blank = client.put(f"/recipes/api/admin/recipes/{recipe_id}/revision-notes/{note['id']}", json={"text": "  "})
    assert blank.status_code == 422
    assert client.put(
        f"/recipes/api/admin/recipes/{other}/revision-notes/{note['id']}", json={"text": "x"}
    ).status_code == 404
    assert client.delete(f"/recipes/api/admin/recipes/{other}/revision-notes/{note['id']}").status_code == 404
    assert notes_of(draft(client, recipe_id), "beginner") == ["Don't sift."]


def test_a_rewrite_already_under_way_isnt_started_again_and_its_instruction_isnt_saved(
    conn: Conn, recipe_id: int, client_for: Any
) -> None:
    queued: list[Any] = []
    client = client_for(revisions(conn, FakeAI([beginner()]), FakeAI([]), queued=queued))

    assert rewrite(client, recipe_id, "beginner", "Don't sift.").status_code == 202
    assert revision_states(conn, recipe_id) == {"beginner": "waiting"}
    again = rewrite(client, recipe_id, "beginner", "Mention the oven light.")

    assert again.status_code == 409
    assert notes_of(draft(client, recipe_id), "beginner") == ["Don't sift."]
    assert len(queued) == 1


def test_a_rewrite_is_refused_on_the_server_while_a_must_fix_remains(conn: Conn, client_for: Any) -> None:
    recipe_id = create_from_paste(conn, "Brownies, pasted", admin_id(conn))
    recipe = parsed("brownie")
    recipe["category"] = {"name": f"Test category {recipe_id}", "is_new": True}
    recipe["equipment"][0]["size"] = "8x8"  # The brownie as parsed has no Yield: a Must fix.
    run = stage_running(conn, recipe_id)
    save_parsed(conn, recipe_id, recipe)
    stage_done(conn, recipe_id, run, [])
    queued: list[Any] = []
    client = client_for(revisions(conn, FakeAI([beginner()]), FakeAI([expert()]), queued=queued))

    for level in ("beginner", "expert"):
        response = rewrite(client, recipe_id, level, "Don't sift.")
        assert response.status_code == 409
        assert response.json()["detail"] == "Fix the items marked “Must fix” first."

    assert queued == []
    assert revision_states(conn, recipe_id) == {}
    assert draft(client, recipe_id)["revision_notes"] == {"beginner": [], "expert": []}


def test_rewrite_waits_for_processing_and_names_a_level(conn: Conn, client_for: Any) -> None:
    recipe_id = create_from_paste(conn, "Brownies, pasted", admin_id(conn))
    client = client_for(revisions(conn, FakeAI([]), FakeAI([])))

    response = rewrite(client, recipe_id, "beginner", "Don't sift.")

    assert response.status_code == 409
    assert draft(client, recipe_id)["revision_notes"] == {"beginner": [], "expert": []}
    assert rewrite(client, recipe_id, "hobbyist").status_code == 404


def test_there_is_no_way_to_type_revision_text(conn: Conn, recipe_id: int, client_for: Any) -> None:
    client = client_for(revisions(conn, FakeAI([beginner()]), FakeAI([])))
    rewrite(client, recipe_id, "beginner")

    for body in (
        {"op": "step", "level": "beginner", "number": 1, "text": "Typed.", "substeps": []},
        {"op": "revision", "level": "beginner", "method": [{"text": "Typed.", "substeps": []}]},
    ):
        client.post(f"/recipes/api/admin/recipes/{recipe_id}/edits", json=body)

    assert draft(client, recipe_id)["revisions"]["beginner"]["method"][0]["text"] == "Line the {r4} with {r5}."

