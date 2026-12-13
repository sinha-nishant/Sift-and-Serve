"""The Technique pass (techniques.py): its prompt and schema, the checks on its answer, and the
spans kept with a Version, on the brownie. The pass is a FakeAI; the storage tests run on
recipes-dev in a rolled-back transaction."""

import copy
import hashlib
import json
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from chat_brownie import SPANS, WHOLE_SPANS, version_content, with_spans
from fakes import Answer, FakeAI, OneConnectionDatabase, parsed
from test_pending import published, revisions_with
from test_publish import versions

from recipes_api.ai import AIError
from recipes_api.pending import PublishChanges, start_editing
from recipes_api.publish import _canonical, publish
from recipes_api.review import apply_edit
from recipes_api.techniques import (
    SYSTEM,
    TECHNIQUE_EFFORT,
    TECHNIQUE_MAX_TOKENS,
    TECHNIQUE_MODEL,
    TechniqueLabeller,
    backfill,
    known_labels,
    label_content,
    label_techniques,
    label_version,
    level_method,
    method_hash,
    missing_levels,
    schema,
    spans_at,
    step_places,
    user_message,
    valid_spans,
    versions_to_backfill,
    whole_step_spans,
    whole_steps,
)

Conn = psycopg.Connection[Any]
BROWNIE = parsed("brownie")
METHOD = BROWNIE["method"]

WATER_BATH = {
    "name": "melt chocolate over a water bath",
    "how": "A heat-proof bowl over a saucepan of hot water.",
    "places": ["3.3", "3.1", "3", "3.2", "3.4", "3.5"],
    "relies_on": [
        {"tool": "heat-proof bowl", "job": "sits over the hot water"},
        {"tool": "saucepan", "job": "holds the hot water"},
        {"tool": "stove", "job": "heats the water"},
    ],
}
SIFT = {"name": "sift the flour", "how": "Sift it in.", "places": ["5.1"], "relies_on": [{"tool": "sieve", "job": "sifts the flour"}]}


def tool(name: str, job: str = "a job") -> dict[str, str]:
    return {"tool": name, "job": job}


def answer_of(*spans: dict[str, Any]) -> Answer:
    return Answer.of({"techniques": list(spans)})


# ---------- what the model reads ----------


def test_the_defaults_are_sonnet_at_low_effort_with_few_tokens() -> None:
    assert TECHNIQUE_MODEL == "anthropic/claude-sonnet-5.5"
    assert TECHNIQUE_EFFORT == "low"
    assert TECHNIQUE_MAX_TOKENS <= 8000


def test_the_model_reads_the_equipment_and_the_method_with_places_in_plain_words() -> None:
    text = user_message(BROWNIE, METHOD)
    assert "Equipment the recipe lists: square pan, parchment paper, food thermometer, sieve, cooling rack" in text
    assert "\n3: Make the " in text and "\n3.2: Add " in text and "\n5.1: If you have a sieve or sifter" in text
    assert "{r" not in text


def test_the_schema_is_strict_with_places_an_enum_of_the_methods_whole_steps() -> None:
    found = schema(METHOD)
    span = found["properties"]["techniques"]["items"]
    assert span["required"] == ["name", "how", "places", "relies_on"] and span["additionalProperties"] is False
    assert span["properties"]["places"]["items"]["enum"] == step_places(METHOD) == [str(n) for n in range(1, 13)]
    tools = span["properties"]["relies_on"]["items"]
    assert tools["required"] == ["tool", "job"] and tools["additionalProperties"] is False
    assert found["additionalProperties"] is False


def test_the_prompt_names_no_fixed_list_and_no_brownie() -> None:
    assert "brownie" not in SYSTEM.lower() and "coconut" not in SYSTEM.lower()


def test_the_prompt_asks_for_each_tools_job_in_the_technique() -> None:
    assert "job" in SYSTEM and "(holds the simmering water)" in SYSTEM


def test_the_prompt_asks_for_whole_steps_never_sub_steps() -> None:
    assert "Places are whole Steps" in SYSTEM and "takes the whole Step" in SYSTEM
    assert "places 4, relies_on" in SYSTEM and "4.1, 4.2" not in SYSTEM


# ---------- the checks on its answer ----------


def test_spans_are_checked_and_put_in_document_order_with_ids() -> None:
    raw = {"techniques": [SIFT, {**WATER_BATH, "places": [*WATER_BATH["places"], "3.9", "40", "3.1", 7, "2.1"]}]}
    assert valid_spans(raw, METHOD) == [
        {"id": "t1", **WATER_BATH, "places": ["2", "3"]},
        {"id": "t2", **SIFT, "places": ["5"]},
    ]


def test_places_become_whole_steps_deduped_in_order() -> None:
    assert whole_steps(["3.3", "3.1", "3", "5.1", "3.2", 7, "", "12"]) == ["3", "5", "12"]


def test_stored_spans_labelled_by_sub_step_read_as_whole_steps() -> None:
    assert whole_step_spans(SPANS) == WHOLE_SPANS
    assert whole_step_spans([{**SIFT, "places": ["5.1", "13.1"]}, {**SIFT, "places": ["99"]}], METHOD) == [{**SIFT, "places": ["5"]}]
    # The ids, names and tools stay: a chat's earlier answers name spans by id.
    assert [s["id"] for s in whole_step_spans(SPANS)] == ["t1", "t2"]


def test_tools_are_deduped_by_name_any_case_and_blank_ones_dropped() -> None:
    tools = [tool("Sieve", " sifts  the flour "), tool(" sieve ", "other"), tool(""), tool("  sifter  ", ""), "sieve", {"job": "x"}]
    raw = {"techniques": [{**SIFT, "relies_on": tools}]}
    assert valid_spans(raw, METHOD)[0]["relies_on"] == [tool("Sieve", "sifts the flour"), tool("sifter", "")]


def test_a_tool_may_do_a_different_job_in_another_technique() -> None:
    raw = {"techniques": [{**SIFT, "relies_on": [tool("bowl", "catches the flour")]}, {**WATER_BATH, "relies_on": [tool("bowl", "sits over the water")]}]}
    jobs = [span["relies_on"][0]["job"] for span in valid_spans(raw, METHOD)]
    assert jobs == ["sits over the water", "catches the flour"]


def test_a_span_with_no_known_place_or_no_name_is_dropped() -> None:
    raw = {"techniques": [{**SIFT, "places": ["40.1", "99"]}, {**SIFT, "name": "  "}, "junk", {"name": "x"}]}
    assert valid_spans(raw, METHOD) == []
    assert valid_spans("not an object", METHOD) == [] and valid_spans({"techniques": 3}, METHOD) == []


def test_two_spans_with_the_same_places_become_one_with_both_tools() -> None:
    raw = {"techniques": [SIFT, {**SIFT, "places": ["5"], "name": "dust in flour", "relies_on": [tool("sifter", "dusts it"), tool("SIEVE", "other")]}]}
    assert valid_spans(raw, METHOD) == [
        {"id": "t1", **SIFT, "places": ["5"], "relies_on": [tool("sieve", "sifts the flour"), tool("sifter", "dusts it")]}
    ]


# ---------- the pass ----------


def test_the_pass_answers_checked_spans_with_the_methods_hash_at_its_effort() -> None:
    ai = FakeAI([answer_of(SIFT, WATER_BATH)])
    labelled = label_techniques(ai, BROWNIE, effort="medium")

    assert labelled.ok and [s["id"] for s in labelled.spans] == ["t1", "t2"]
    assert labelled.spans[0]["places"][0] == "3"
    assert labelled.method_hash == method_hash(METHOD)
    assert ai.calls[0].effort == "medium" and ai.calls[0].system == SYSTEM
    assert ai.calls[0].schema == schema(METHOD)
    assert ai.max_tokens == [TECHNIQUE_MAX_TOKENS]
    stored = labelled.stored()
    assert stored["method_hash"] == method_hash(METHOD) and stored["effort"] == "medium" and stored["spans"] == labelled.spans


@pytest.mark.parametrize(
    "failing",
    [
        Answer(error=AIError("The AI service is busy.")),
        Answer(text='{"techniques": [', stop_reason="max_tokens"),
        Answer(text="not json"),
    ],
    ids=["error", "cut off", "not json"],
)
def test_a_failed_pass_answers_no_spans_and_says_why_never_raising(failing: Answer) -> None:
    labelled = label_techniques(FakeAI([failing]), BROWNIE)
    assert labelled.spans == [] and not labelled.ok and labelled.problem


def test_an_unexpected_error_doesnt_raise_either() -> None:
    class Broken:
        def stream_json(self, **_: Any) -> Any:
            raise RuntimeError("boom")

    labelled = label_techniques(Broken(), BROWNIE)
    assert labelled.spans == [] and labelled.problem == "RuntimeError"


def test_another_method_can_be_labelled_with_its_own_added_references() -> None:
    content = version_content()
    ai = FakeAI([answer_of({**SIFT, "places": ["5.2"]})])
    labelled = label_techniques(ai, content["recipe"], method=level_method(content, "beginner"), added_refs=content["revisions"]["beginner"]["new_refs"])
    assert labelled.spans[0]["places"] == ["5"]
    assert "{r27}" not in ai.calls[0].user and "\n5.2: " in ai.calls[0].user


# ---------- a Version's spans ----------


def test_spans_are_read_only_for_the_method_they_were_labelled_from() -> None:
    content = with_spans(version_content())
    assert spans_at(content, "hobbyist") == WHOLE_SPANS
    assert spans_at(content, "beginner") == [] and spans_at(version_content(), "hobbyist") == []
    edited = copy.deepcopy(content)
    edited["recipe"]["method"][2]["substeps"][0] = "Combine them."
    assert spans_at(edited, "hobbyist") == []


def test_spans_of_the_older_shape_count_as_missing_so_they_are_labelled_again() -> None:
    content = with_spans(version_content())
    old_hash = hashlib.sha256(
        json.dumps([{"text": s["text"].strip(), "substeps": [x.strip() for x in s["substeps"]]} for s in METHOD], ensure_ascii=False).encode()
    ).hexdigest()
    old = {**content, "techniques": {"hobbyist": {**content["techniques"]["hobbyist"], "method_hash": old_hash}}}
    assert spans_at(old, "hobbyist") == [] and "hobbyist" in missing_levels(old)
    assert known_labels([old]).get(method_hash(METHOD)) is None


def test_missing_levels_are_those_without_spans_for_their_method() -> None:
    content = version_content()
    assert missing_levels(content) == ["hobbyist", "beginner", "expert"]
    assert "hobbyist" not in missing_levels(with_spans(content))
    no_revisions = {**content, "revisions": {}}
    assert missing_levels(no_revisions) == ["hobbyist"]


def test_labelling_a_version_reuses_spans_of_the_same_method_and_calls_once_per_other() -> None:
    content = version_content()
    known = {method_hash(level_method(content, "hobbyist")): {"method_hash": method_hash(level_method(content, "hobbyist")), "spans": SPANS}}
    ai = FakeAI([answer_of(SIFT), Answer(error=AIError("busy"))])
    by_level, runs = label_content(ai, content, known)

    assert by_level["hobbyist"]["spans"] == SPANS
    assert len(runs) == 2 and len(ai.calls) == 2
    # The failed Level is left out, so it is tried again later.
    assert len(by_level) == 2 and sum(1 for r in runs if not r.ok) == 1


# ---------- kept with the Version (recipes-dev) ----------


def latest_content(conn: Conn, recipe_id: int) -> dict[str, Any]:
    content: dict[str, Any] = versions(conn, recipe_id)[-1][2]
    return content


def latest_id(conn: Conn, recipe_id: int) -> int:
    row = conn.execute("select id from recipe_versions where recipe_id = %s order by number desc limit 1", (recipe_id,)).fetchone()
    assert row is not None
    return int(row[0])


def factory(conn: Conn) -> Callable[[], Any]:
    return OneConnectionDatabase(conn).connection


def every_level(ai_answer: Callable[[], Answer], n: int = 3) -> FakeAI:
    return FakeAI([ai_answer() for _ in range(n)])


def test_a_versions_spans_are_stored_in_its_content_by_level(conn: Conn) -> None:
    recipe_id = published(conn)
    version_id = latest_id(conn, recipe_id)
    ai = every_level(lambda: answer_of(SIFT))

    stored = label_version(factory(conn), ai, version_id, "low")

    content = latest_content(conn, recipe_id)
    assert stored == len(content["techniques"]) >= 1
    for level, entry in content["techniques"].items():
        assert entry["method_hash"] == method_hash(level_method(content, level))
        assert entry["effort"] == "low" and entry["spans"] == spans_at(content, level)
    assert missing_levels(content) == []
    # Labelled: a second run calls nothing.
    assert label_version(factory(conn), FakeAI([]), version_id) == 0


def test_spans_dont_count_as_a_change_so_publishing_nothing_new_saves_no_version(conn: Conn) -> None:
    recipe_id = published(conn)
    label_version(factory(conn), every_level(lambda: answer_of(SIFT)), latest_id(conn, recipe_id))
    before = len(versions(conn, recipe_id))

    start_editing(conn, recipe_id)
    publish(conn, recipe_id)

    assert len(versions(conn, recipe_id)) == before
    content = latest_content(conn, recipe_id)
    assert _canonical(content) == _canonical({k: v for k, v in content.items() if k != "techniques"})


def test_a_new_version_with_the_same_method_reuses_the_spans_and_a_changed_method_is_labelled_again(conn: Conn) -> None:
    recipe_id = published(conn)
    label_version(factory(conn), every_level(lambda: answer_of(SIFT)), latest_id(conn, recipe_id))

    start_editing(conn, recipe_id)
    apply_edit(conn, recipe_id, {"op": "basics", "title": "Brownies, renamed"})
    publish(conn, recipe_id)
    renamed = latest_id(conn, recipe_id)
    assert label_version(factory(conn), FakeAI([]), renamed) >= 1  # all reused, no call
    assert latest_content(conn, recipe_id)["techniques"]

    content = latest_content(conn, recipe_id)
    changed = copy.deepcopy(content)
    changed["recipe"]["method"][6]["text"] = "Heat the oven to {r19}."
    conn.execute("update recipe_versions set content = %s::jsonb where id = %s", (json.dumps(changed), renamed))
    assert "hobbyist" in missing_levels(latest_content(conn, recipe_id))
    ai = FakeAI([answer_of(SIFT)])
    assert label_version(factory(conn), ai, renamed) == 1 and len(ai.calls) == 1


def test_a_failed_pass_stores_nothing_and_publish_still_succeeds(conn: Conn) -> None:
    recipe_id = published(conn)
    database = OneConnectionDatabase(conn)
    ran: list[Callable[[], None]] = []
    labeller = TechniqueLabeller(database, FakeAI([Answer(error=AIError("busy")) for _ in range(3)]), submit=ran.append)
    changes = PublishChanges(database, revisions_with(conn, None, None), submit=lambda t: t())
    changes.on_published = labeller.after_publish

    start_editing(conn, recipe_id)
    apply_edit(conn, recipe_id, {"op": "basics", "title": "Brownies, again"})
    changes.request(recipe_id)
    assert len(ran) == 1
    ran[0]()

    content = latest_content(conn, recipe_id)
    assert content["recipe"]["title"] == "Brownies, again"
    assert "techniques" not in content


def test_after_publish_labels_the_latest_version_and_ensure_runs_once_per_version(conn: Conn) -> None:
    recipe_id = published(conn)
    database = OneConnectionDatabase(conn)
    ran: list[Callable[[], None]] = []
    clock = [0.0]
    labeller = TechniqueLabeller(database, every_level(lambda: answer_of(SIFT)), submit=ran.append, clock=lambda: clock[0])

    labeller.after_publish(recipe_id, None)
    ran.pop()()
    content = latest_content(conn, recipe_id)
    assert missing_levels(content) == []

    version_id = latest_id(conn, recipe_id)
    labeller.ensure(version_id, content)
    assert ran == []  # nothing missing
    bare = {k: v for k, v in content.items() if k != "techniques"}
    labeller.ensure(version_id, bare)
    labeller.ensure(version_id, bare)
    assert len(ran) == 1  # once while it runs, then not again for a while
    ran.pop()()
    labeller.ensure(version_id, bare)
    assert ran == []
    clock[0] += 3600
    labeller.ensure(version_id, bare)
    assert len(ran) == 1


def test_without_an_ai_client_the_labeller_does_nothing(conn: Conn) -> None:
    ran: list[Callable[[], None]] = []
    labeller = TechniqueLabeller(OneConnectionDatabase(conn), None, submit=ran.append)
    labeller.after_publish(1, None)
    labeller.ensure(1, version_content())
    assert ran == []


def test_the_backfill_finds_published_versions_without_spans(conn: Conn) -> None:
    recipe_id = published(conn)
    version_id = latest_id(conn, recipe_id)
    assert version_id in versions_to_backfill(conn)

    database = OneConnectionDatabase(conn)
    assert version_id in backfill(database, None, dry_run=True)
    assert "techniques" not in latest_content(conn, recipe_id)

    label_version(factory(conn), every_level(lambda: answer_of(SIFT)), version_id)
    assert version_id not in versions_to_backfill(conn)
