"""The Revisions (#46) with fake AI clients and a fake research: the calls, the checks and their
retry, Beginner's own References and sources, the two stages run independently, and what the
draft page shows. Stored ones go to recipes-dev in a rolled-back transaction."""

import json
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import psycopg
import pytest
from fakes import (
    admin_id,
    Answer,
    Clock,
    FakeAI,
    FakeResearch,
    OneConnectionDatabase,
    brownie_revision,
    parsed,
)
from fastapi.testclient import TestClient
from test_admin_recipes import app_client

from recipes_api.ai import BEGINNER_MODEL, AIBudgetReached, AIError, AIUnavailable
from recipes_api.processing import Processing
from recipes_api.progress import ProgressBatcher
from recipes_api.revision_prompt import (
    BEGINNER_RULES,
    BEGINNER_SCHEMA,
    BEGINNER_SYSTEM,
    EXPERT_SCHEMA,
    EXPERT_SYSTEM,
)
from recipes_api.revisions import (
    UNUSABLE_RESULT,
    OpenRouterResearch,
    ResearchFailed,
    RevisionFailed,
    Revisions,
    write_revision,
)
from recipes_api.working_copy import create_from_paste, save_parsed, stage_done, stage_running, stages

Conn = psycopg.Connection[Any]

NOTES = [
    {"kind": "mistake", "point": "Overmixing makes brownies cakey.", "url": "https://example.com/mix", "title": "Mixing"},
    {"kind": "doneness_cue", "point": "Moist crumbs on a toothpick.", "url": "https://example.com/done", "title": "Done"},
]


def batcher() -> ProgressBatcher:
    return ProgressBatcher(lambda _: None, clock=Clock())


def expert(method: list[dict[str, Any]] | None = None) -> Answer:
    return Answer.of({"method": method if method is not None else brownie_revision()})


def beginner(
    method: list[dict[str, Any]] | None = None,
    new_refs: list[dict[str, Any]] | None = None,
    sources: list[dict[str, str]] | None = None,
) -> Answer:
    return Answer.of(
        {
            "method": method if method is not None else brownie_revision(),
            "new_refs": new_refs or [],
            "sources": sources or [],
        }
    )


def with_new_size() -> list[dict[str, Any]]:
    method = brownie_revision()
    method[0]["text"] = "Line the {r4} with {r5}, leaving about {n1} hanging over the sides."
    return method


SIZE = {"id": "n1", "kind": "size", "min": 1, "max": 2, "unit": "inch"}


# ---------- write_revision: the calls and checks ----------


def test_expert_is_one_call_with_the_hobbyist_method_and_what_each_placeholder_renders_as() -> None:
    ai = FakeAI([expert()])

    outcome = write_revision(ai, "expert", parsed("brownie"), batcher())

    assert outcome.revision.method == brownie_revision()
    assert outcome.failed_checks == []
    [call] = ai.calls
    assert (call.system, call.schema) == (EXPERT_SYSTEM, EXPERT_SCHEMA)
    assert "{r25} = 27–30 minutes  [duration]" in call.user
    assert json.dumps({"method": parsed("brownie")["method"]}, ensure_ascii=False) in call.user


def test_beginner_gets_the_v3_prompt_and_the_research_notes() -> None:
    ai = FakeAI([beginner()])

    write_revision(ai, "beginner", parsed("brownie"), batcher(), NOTES)

    [call] = ai.calls
    assert (call.system, call.schema) == (BEGINNER_SYSTEM, BEGINNER_SCHEMA)
    assert call.user.startswith(BEGINNER_RULES)
    assert "Overmixing makes brownies cakey." in call.user


def test_a_failed_check_is_retried_once_with_its_errors_fed_back() -> None:
    method = brownie_revision()
    method[11]["text"] += " Chill them for two minutes."
    ai = FakeAI([expert(method), expert()])

    outcome = write_revision(ai, "expert", parsed("brownie"), batcher())

    assert len(ai.calls) == 2
    assert "Your previous attempt failed these checks" in ai.calls[1].user
    assert "- banned_words: step 12: chill" in ai.calls[1].user
    assert "- number_words: step 12: two minutes" in ai.calls[1].user
    assert outcome.failed_checks == []


def test_a_check_still_failing_after_the_retry_is_kept_and_named() -> None:
    method = brownie_revision()
    method[0]["text"] = "Line the pan."  # drops {r4} and {r5}
    ai = FakeAI([expert(method), expert(method)])

    outcome = write_revision(ai, "expert", parsed("brownie"), batcher())

    assert outcome.failed_checks == ["missing_links"]
    assert outcome.revision.method[0]["text"] == "Line the pan."


def test_an_unusable_answer_twice_fails() -> None:
    ai = FakeAI([Answer(text="{", stop_reason="max_tokens"), Answer(text="not json")])

    with pytest.raises(RevisionFailed) as failed:
        write_revision(ai, "expert", parsed("brownie"), batcher())
    assert failed.value.message == UNUSABLE_RESULT


def test_beginner_may_add_a_size_and_cites_only_pages_from_its_research() -> None:
    sources = [NOTES[0] | {}, {"url": "https://made-up.example.com/", "title": "Made up"}]
    ai = FakeAI([beginner(with_new_size(), [SIZE], [{"url": s["url"], "title": s["title"]} for s in sources])])

    outcome = write_revision(ai, "beginner", parsed("brownie"), batcher(), NOTES)

    assert outcome.failed_checks == []
    assert outcome.revision.sources == [{"url": "https://example.com/mix", "title": "Mixing"}]


def test_expert_may_not_add_a_reference() -> None:
    ai = FakeAI([expert(with_new_size()), expert(with_new_size())])

    outcome = write_revision(ai, "expert", parsed("brownie"), batcher())

    assert outcome.failed_checks == ["undeclared_links"]


# ---------- Beginner's research ----------


def research_message(notes: list[dict[str, str]], results: list[str], text: str | None = None) -> dict[str, Any]:
    """OpenRouter's Messages answer with its web search tool: the search results (an empty text
    block's citations), then the notes as JSON, with what it cost."""
    citations = [
        {"type": "web_search_result_location", "url": url, "title": "t", "cited_text": "c"} for url in results
    ]
    tool_use = {"type": "server_tool_use", "id": "toolu_1", "name": "openrouter:web_search", "input": {"query": "q"}}
    searched = [tool_use, {"type": "text", "text": "", "citations": citations}] if results else []
    return {
        "id": "gen-1",
        "type": "message",
        "role": "assistant",
        "model": BEGINNER_MODEL,
        "content": [
            *searched,
            {"type": "text", "text": text if text is not None else json.dumps({"points": notes})},
        ],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 9000, "output_tokens": 900, "cost": 0.075},
    }


def research_with(
    *replies: httpx2.Response, waits: list[float] | None = None
) -> tuple[OpenRouterResearch, list[httpx2.Request]]:
    queue, requests = list(replies), []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return queue.pop(0)

    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    sleep = waits.append if waits is not None else (lambda _: None)
    return OpenRouterResearch("test-key", http_client=http, sleep=sleep), requests


RESULTS = ["https://example.com/mix", "https://example.com/done", "https://example.com/other"]


def test_the_research_sends_the_recipe_and_returns_its_notes_and_cost() -> None:
    research, requests = research_with(httpx2.Response(200, json=research_message(NOTES, RESULTS)))

    found = research.notes("Recipe: Brownies")

    assert found.notes == NOTES
    assert found.cost == 0.075  # OpenRouter's usage.cost
    [request] = requests
    assert json.loads(request.content)["messages"] == [{"role": "user", "content": "Recipe: Brownies"}]


def test_a_note_whose_page_wasnt_among_the_search_results_is_dropped() -> None:
    invented = {"kind": "mistake", "point": "Invented.", "url": "https://seriousmeats.example/x", "title": "X"}
    research, _ = research_with(httpx2.Response(200, json=research_message([*NOTES, invented], RESULTS)))

    assert research.notes("Recipe: Brownies").notes == NOTES


def test_a_note_citing_its_result_page_a_little_differently_is_kept() -> None:
    cited = [NOTES[0] | {"url": "http://EXAMPLE.com/mix/#overmixing"}, NOTES[1]]
    research, _ = research_with(httpx2.Response(200, json=research_message(cited, RESULTS)))

    assert research.notes("Recipe: Brownies").notes == cited


def test_research_that_didnt_search_fails() -> None:
    research, _ = research_with(httpx2.Response(200, json=research_message(NOTES, [])))
    with pytest.raises(ResearchFailed):
        research.notes("Recipe: Brownies")


def test_the_research_retries_a_429_and_a_402_is_the_budget() -> None:
    waits: list[float] = []
    research, _ = research_with(httpx2.Response(429), httpx2.Response(402), waits=waits)

    with pytest.raises(AIBudgetReached):
        research.notes("Recipe: Brownies")
    assert waits == [2.0]


def test_the_research_retries_openrouters_in_flight_hold() -> None:
    waits: list[float] = []
    hold = {"error": {"message": "no", "metadata": {"limit_source": "openrouter_in_flight_budget"}}}
    research, _ = research_with(
        httpx2.Response(402, json=hold, headers={"retry-after": "4"}),
        httpx2.Response(200, json=research_message(NOTES, RESULTS)),
        waits=waits,
    )

    assert research.notes("Recipe: Brownies").notes == NOTES
    assert waits == [4.0]


def test_research_that_isnt_notes_fails() -> None:
    research, _ = research_with(httpx2.Response(200, json=research_message(NOTES, RESULTS, text="no")))
    with pytest.raises(ResearchFailed):
        research.notes("Recipe: Brownies")


@pytest.mark.parametrize("stop_reason", ["max_tokens", "pause_turn"])
def test_research_that_didnt_finish_its_turn_fails(stop_reason: str) -> None:
    # The search tool's loop can end a turn early; its last text isn't the notes.
    message = research_message(NOTES, RESULTS) | {"stop_reason": stop_reason}
    research, _ = research_with(httpx2.Response(200, json=message))
    with pytest.raises(ResearchFailed, match=stop_reason):
        research.notes("Recipe: Brownies")


# ---------- the two stages, stored ----------


@pytest.fixture
def recipe_id(conn: Conn) -> int:
    recipe_id = create_from_paste(conn, "Brownies, pasted", admin_id(conn))
    recipe = parsed("brownie")
    recipe["category"] = {"name": f"Test category {recipe_id}", "is_new": True}
    # No Must fix items: the server refuses to write Revisions while one remains.
    recipe["equipment"][0]["size"] = "8x8"
    recipe["yield"] = {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}
    recipe["active_minutes"], recipe["total_minutes"] = 65, 65
    run = stage_running(conn, recipe_id)
    save_parsed(conn, recipe_id, recipe)
    stage_done(conn, recipe_id, run, [])
    return recipe_id


def revisions(
    conn: Conn,
    beginner_ai: FakeAI,
    expert_ai: FakeAI,
    research: FakeResearch | None = None,
    queued: list[Any] | None = None,
) -> Revisions:
    submit = queued.append if queued is not None else (lambda task: task())
    return Revisions(
        OneConnectionDatabase(conn),
        beginner_ai,
        expert_ai,
        research or FakeResearch(NOTES),
        submit=submit,
        heartbeat_seconds=None,
    )


def revision_states(conn: Conn, recipe_id: int) -> dict[str, str]:
    return {s.stage: s.state for s in stages(conn, recipe_id) if s.stage in ("beginner", "expert")}


@pytest.fixture
def client_for(conn: Conn, tmp_path: Path) -> Any:
    def make(r: Revisions) -> TestClient:
        database = OneConnectionDatabase(conn)
        return app_client(tmp_path, database, Processing(database, None, submit=lambda t: t()), r)

    return make


def draft(client: TestClient, recipe_id: int) -> dict[str, Any]:
    response = client.get(f"/recipes/api/admin/recipes/{recipe_id}")
    assert response.status_code == 200
    result: dict[str, Any] = response.json()
    return result


def test_from_review_both_stages_are_queued_at_once_and_run_as_separate_tasks(conn: Conn, recipe_id: int) -> None:
    queued: list[Any] = []
    r = revisions(conn, FakeAI([beginner()]), FakeAI([expert()]), queued=queued)

    assert r.start(recipe_id) is True

    assert revision_states(conn, recipe_id) == {"beginner": "waiting", "expert": "waiting"}
    assert len(queued) == 2
    # While they wait or run, they aren't started again.
    assert r.start(recipe_id) is False
    for task in queued:
        task()
    assert revision_states(conn, recipe_id) == {"beginner": "done", "expert": "done"}


def test_the_revisions_are_stored_per_level_and_compare_versions_shows_them(
    conn: Conn, recipe_id: int, client_for: Any
) -> None:
    sources = [{"url": NOTES[1]["url"], "title": NOTES[1]["title"]}]
    expert_method = brownie_revision()
    expert_method[0]["text"] = "Line the {r4} with {r5}. Keep it tight."
    r = revisions(conn, FakeAI([beginner(with_new_size(), [SIZE], sources)]), FakeAI([expert(expert_method)]))
    client = client_for(r)

    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")
    assert response.status_code == 202

    shown = draft(client, recipe_id)
    assert shown["beginner"]["state"] == "done" and shown["expert"]["state"] == "done"
    b, e = shown["revisions"]["beginner"], shown["revisions"]["expert"]
    assert e["method"][0] == {"number": 1, "text": "Line the {r4} with {r5}. Keep it tight.", "substeps": []}
    [new_ref] = b["new_references"]
    assert b["method"][0]["text"] == f"Line the {{r4}} with {{r5}}, leaving about {{{new_ref}}} hanging over the sides."
    assert b["references"][new_ref] == {"kind": "size", "label": "1–2″"}
    assert b["sources"] == sources
    assert b["checks"] == [] and e["checks"] == []
    assert b["stale"] is False
    # Hobbyist is untouched, and Beginner's new Reference isn't one of its own.
    assert shown["working_copy"]["method"][0]["text"] == "Line the {r4} with {r5}."
    assert new_ref not in shown["working_copy"]["references"]
    assert not any("unused" in item["text"].lower() for item in shown["working_copy"]["issues"]["check"])


def test_a_check_failing_after_the_retry_is_a_check_item(conn: Conn, recipe_id: int, client_for: Any) -> None:
    method = brownie_revision()
    method[0]["text"] = "Line the pan."
    client = client_for(revisions(conn, FakeAI([beginner()]), FakeAI([expert(method), expert(method)])))

    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")

    shown = draft(client, recipe_id)
    assert shown["expert"]["state"] == "done"
    assert shown["revisions"]["expert"]["checks"] == ["Missing links: square pan, parchment paper"]
    assert {
        "text": "Expert Revision: Missing links: square pan, parchment paper",
        "target": {"field": "revisions"},
        "actions": [],
        "name": "",
    } in shown["working_copy"]["issues"]["check"]


def test_if_one_revision_fails_the_other_is_kept_and_only_it_is_retried(
    conn: Conn, recipe_id: int, client_for: Any
) -> None:
    beginner_ai = FakeAI([Answer(error=AIUnavailable()), beginner()])
    expert_ai = FakeAI([expert()])
    client = client_for(revisions(conn, beginner_ai, expert_ai))

    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")

    shown = draft(client, recipe_id)
    assert shown["beginner"]["state"] == "failed" and shown["beginner"]["can_retry"] is True
    assert shown["beginner"]["error"] == "Couldn't reach the AI service."
    assert shown["expert"]["state"] == "done" and shown["expert"]["can_retry"] is False
    assert "beginner" not in shown["revisions"] and "expert" in shown["revisions"]

    assert client.post(f"/recipes/api/admin/recipes/{recipe_id}/stages/expert/retry").status_code == 409
    assert client.post(f"/recipes/api/admin/recipes/{recipe_id}/stages/beginner/retry").status_code == 202

    shown = draft(client, recipe_id)
    assert shown["beginner"]["state"] == "done"
    assert len(expert_ai.calls) == 1
    assert set(shown["revisions"]) == {"beginner", "expert"}


def test_retrying_a_failed_revision_is_refused_while_a_must_fix_remains(
    conn: Conn, recipe_id: int, client_for: Any
) -> None:
    queued: list[Any] = []
    r = revisions(conn, FakeAI([Answer(error=AIUnavailable())]), FakeAI([Answer(error=AIUnavailable())]), queued=queued)
    client = client_for(r)
    assert client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions").status_code == 202
    for task in queued:
        task()
    assert revision_states(conn, recipe_id) == {"beginner": "failed", "expert": "failed"}
    queued.clear()
    recipe = parsed("brownie")
    recipe["category"] = {"name": f"Test category {recipe_id}", "is_new": True}
    recipe["equipment"][0]["size"] = "8x8"  # No Yield: a Must fix.
    save_parsed(conn, recipe_id, recipe)

    for level in ("beginner", "expert"):
        response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/stages/{level}/retry")
        assert response.status_code == 409
        assert response.json()["detail"] == "Fix the items marked “Must fix” first."

    assert queued == []
    assert revision_states(conn, recipe_id) == {"beginner": "failed", "expert": "failed"}


def test_failed_research_still_writes_beginner_without_sources(conn: Conn, recipe_id: int, client_for: Any) -> None:
    ai = FakeAI([beginner(sources=[{"url": NOTES[0]["url"], "title": "x"}])])
    client = client_for(revisions(conn, ai, FakeAI([expert()]), FakeResearch(error=ResearchFailed("down"))))

    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")

    shown = draft(client, recipe_id)
    assert shown["beginner"]["state"] == "done"
    assert shown["revisions"]["beginner"]["sources"] == []
    assert "Research notes:\n[]" in ai.calls[0].user


def test_editing_a_hobbyist_step_makes_the_revisions_stale(conn: Conn, recipe_id: int, client_for: Any) -> None:
    client = client_for(revisions(conn, FakeAI([beginner()]), FakeAI([expert()])))
    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")

    response = client.post(
        f"/recipes/api/admin/recipes/{recipe_id}/edits",
        json={"op": "step", "number": 1, "text": "Line the {r4} with {r5} neatly.", "substeps": []},
    )
    assert response.status_code == 200

    shown = draft(client, recipe_id)
    assert shown["revisions"]["beginner"]["stale"] is True
    assert shown["revisions"]["expert"]["stale"] is True
    assert [i["text"] for i in shown["working_copy"]["issues"]["fyi"]] == [
        "The Beginner Revision was written before your latest step edits",
        "The Expert Revision was written before your latest step edits",
    ]


def test_rewriting_beginner_replaces_its_steps_and_its_own_references(conn: Conn, recipe_id: int, client_for: Any) -> None:
    beginner_ai = FakeAI([beginner(with_new_size(), [SIZE]), beginner()])
    client = client_for(revisions(conn, beginner_ai, FakeAI([expert(), expert()])))
    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")
    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")

    shown = draft(client, recipe_id)
    assert shown["revisions"]["beginner"]["new_references"] == []
    assert shown["revisions"]["beginner"]["method"][0]["text"] == "Line the {r4} with {r5}."


def test_the_revisions_wait_for_processing(conn: Conn, client_for: Any) -> None:
    recipe_id = create_from_paste(conn, "Brownies, pasted", admin_id(conn))
    client = client_for(revisions(conn, FakeAI([]), FakeAI([])))

    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")

    assert response.status_code == 409
    assert draft(client, recipe_id)["beginner"] is None


# ---------- out of credits: the Admin's email (spec-reader-chat §10.4) ----------


@pytest.mark.parametrize(("error", "calls"), [(AIBudgetReached(), 1), (AIUnavailable(), 0)], ids=["402", "other"])
def test_a_revision_out_of_credits_calls_the_hook_once(
    conn: Conn, recipe_id: int, client_for: Any, error: AIError, calls: int
) -> None:
    told: list[None] = []
    r = revisions(conn, FakeAI([Answer(error=error)]), FakeAI([expert()]))
    client = client_for(r)
    # After the app is built: it wires the real email hook in.
    r.on_out_of_credits = lambda: told.append(None)

    client.post(f"/recipes/api/admin/recipes/{recipe_id}/revisions")

    assert revision_states(conn, recipe_id) == {"beginner": "failed", "expert": "done"}
    assert len(told) == calls
