"""Processing with a fake AI client: the calls, the checks and their retry, and the background
task's stage row (waiting → running → done or failed) and progress batches."""

import copy
from typing import Any

import psycopg
import pytest
from fakes import Answer, Clock, FakeAI, OneConnectionDatabase, parsed, source

from recipes_api.ai import AIBudgetReached, AIUnavailable
from recipes_api.parse_prompt import RECIPE_SCHEMA, SYSTEM_PROMPT
from recipes_api.processing import (
    UNUSABLE_RESULT,
    AINotConfigured,
    Processing,
    ProcessingFailed,
    parse_recipe,
)
from recipes_api.progress import ProgressBatcher
from recipes_api.working_copy import load_parsed, stages

Conn = psycopg.Connection[Any]


def batcher(saved: list[str] | None = None) -> ProgressBatcher:
    return ProgressBatcher((saved if saved is not None else []).append, clock=Clock())


def with_stray_digit(recipe: dict[str, Any]) -> dict[str, Any]:
    broken = copy.deepcopy(recipe)
    broken["method"][0]["text"] += " Wait 5 minutes."
    return broken


# ---------- parse_recipe: the calls and checks ----------


def test_one_call_when_every_check_passes() -> None:
    ai = FakeAI([Answer.of(parsed("pao-de-queijo"))])

    outcome = parse_recipe(ai, source("pao-de-queijo"), ["Breads"], batcher())

    assert outcome.recipe == parsed("pao-de-queijo")
    assert outcome.failed_checks == []
    [call] = ai.calls
    assert call.system == SYSTEM_PROMPT
    assert call.schema == RECIPE_SCHEMA
    assert call.user.startswith("Existing Categories: Breads\n\nPasted recipe:\n\nPão de Queijo")


def test_a_failed_check_is_retried_once_with_the_failures_fed_back() -> None:
    ai = FakeAI([Answer.of(with_stray_digit(parsed("brownie"))), Answer.of(parsed("brownie"))])

    outcome = parse_recipe(ai, source("brownie"), [], batcher())

    assert len(ai.calls) == 2
    assert "Your previous attempt failed these checks" in ai.calls[1].user
    assert "stray_digits: step 1: " in ai.calls[1].user
    assert outcome.recipe == parsed("brownie")
    assert outcome.failed_checks == []


def test_a_check_still_failing_after_the_retry_is_kept_as_a_check_item() -> None:
    broken = with_stray_digit(parsed("brownie"))
    ai = FakeAI([Answer.of(broken), Answer.of(broken)])

    outcome = parse_recipe(ai, source("brownie"), [], batcher())

    assert len(ai.calls) == 2
    assert outcome.recipe == broken
    assert outcome.failed_checks == ["stray_digits"]


def test_a_worse_retry_is_dropped() -> None:
    worse = with_stray_digit(parsed("brownie"))
    worse["method"][1]["text"] += " Then 3 more."
    ai = FakeAI([Answer.of(with_stray_digit(parsed("brownie"))), Answer.of(worse)])

    outcome = parse_recipe(ai, source("brownie"), [], batcher())

    assert outcome.recipe == with_stray_digit(parsed("brownie"))


def test_an_ingredient_named_without_a_reference_is_never_retried() -> None:
    # The Brownie parse names the oil and water in plain words: a Check item only.
    ai = FakeAI([Answer.of(parsed("brownie"))])
    assert parse_recipe(ai, source("brownie"), [], batcher()).failed_checks == []
    assert len(ai.calls) == 1


def test_an_answer_that_breaks_the_schema_is_retried() -> None:
    ai = FakeAI([Answer(text='{"title": "Brownies"}'), Answer.of(parsed("brownie"))])
    outcome = parse_recipe(ai, source("brownie"), [], batcher())
    assert len(ai.calls) == 2
    assert "schema: $: missing headnote" in ai.calls[1].user
    assert outcome.recipe == parsed("brownie")


def test_a_cut_off_answer_twice_fails() -> None:
    cut = Answer(text='{"title": "Bro', stop_reason="max_tokens")
    ai = FakeAI([cut, cut])
    with pytest.raises(ProcessingFailed, match="cut off"):
        parse_recipe(ai, source("brownie"), [], batcher())


def test_a_result_that_cant_be_stored_fails() -> None:
    broken = parsed("brownie")
    broken["refs"][0]["target"] = "i99"
    broken["refs"][0]["kind"] = "ingredient"
    broken["refs"][0]["fraction"] = 1
    ai = FakeAI([Answer.of(broken), Answer.of(broken)])
    with pytest.raises(ProcessingFailed) as failed:
        parse_recipe(ai, source("brownie"), [], batcher())
    assert failed.value.message == UNUSABLE_RESULT


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (AIUnavailable(), "Couldn't reach the AI service."),
        (AIBudgetReached(), "AI budget reached for this month."),
    ],
)
def test_an_ai_failure_fails_with_its_message(error: Exception, message: str) -> None:
    ai = FakeAI([Answer(error=error)])  # type: ignore[arg-type]
    with pytest.raises(ProcessingFailed) as failed:
        parse_recipe(ai, source("brownie"), [], batcher())
    assert failed.value.message == message


def test_progress_shows_thinking_then_counts_in_schema_order() -> None:
    saved: list[str] = []
    clock = Clock()
    thinking = [f"Thought number {n}. " for n in range(1, 12)]
    ai = FakeAI([Answer.of(parsed("pao-de-queijo"), thinking=thinking)], clock=clock)

    parse_recipe(ai, source("pao-de-queijo"), [], ProgressBatcher(saved.append, clock=clock))

    # One save per 5 s: the thinking batches, then counts as the JSON arrives.
    assert saved[0] == "Thought number 1. Thought number 2. Thought number 3. Thought number 4. Thought number 5."
    assert saved[1] == "Thought number 6. Thought number 7. Thought number 8. Thought number 9. Thought number 10."
    counts = [s for s in saved if s.startswith("Ingredients")]
    assert counts, saved
    assert counts[-1] == "Ingredients: 11 · Links: 18 · Steps: 8"
    order = [s.split(" · ")[-1].split(":")[0] for s in counts]
    assert order == sorted(order, key=["Ingredients", "Links", "Steps"].index)


# ---------- the background task and its stage row ----------


def test_the_background_task_goes_waiting_running_done_and_stores_the_draft(conn: Conn) -> None:
    clock = Clock()
    ai = FakeAI([Answer.of(parsed("pao-de-queijo"))], clock=clock, seconds_per_delta=3)
    database = OneConnectionDatabase(conn)
    queued: list[Any] = []
    processing = Processing(database, ai, submit=queued.append, clock=clock)

    recipe_id = processing.start(source("pao-de-queijo"))
    [waiting] = stages(conn, recipe_id)
    seen: list[tuple[str, str]] = []
    ai.on_delta = lambda: seen.append((stages(conn, recipe_id)[0].state, stages(conn, recipe_id)[0].progress))
    queued.pop()()  # the background task runs
    [done] = stages(conn, recipe_id)

    assert waiting.state == "waiting"
    assert {state for state, _ in seen} == {"running"}
    progress = list(dict.fromkeys(p for _, p in seen if p))
    assert progress[0] == "Reading the recipe. Listing the ingredients."
    assert progress[-1].startswith("Ingredients: 11 · Links:")
    assert done.state == "done" and done.error is None
    assert done.progress == "Ingredients: 11 · Links: 18 · Steps: 8"
    stored = load_parsed(conn, recipe_id)
    assert stored is not None and stored["title"] == "Pão de Queijo"
    assert len(stored["method"]) == 8


def test_a_failure_ends_the_stage_failed_with_its_message(conn: Conn) -> None:
    ai = FakeAI([Answer(error=AIUnavailable())])
    processing = Processing(OneConnectionDatabase(conn), ai, submit=lambda task: task())

    recipe_id = processing.start("Brownies")

    [stage] = stages(conn, recipe_id)
    assert (stage.state, stage.error) == ("failed", "Couldn't reach the AI service.")


def test_an_unexpected_error_ends_the_stage_failed(conn: Conn) -> None:
    ai = FakeAI([Answer(text="not used")])
    ai.stream_json = lambda **_: 1 / 0  # type: ignore[assignment,method-assign]
    processing = Processing(OneConnectionDatabase(conn), ai, submit=lambda task: task())

    recipe_id = processing.start("Brownies")

    [stage] = stages(conn, recipe_id)
    assert (stage.state, stage.error) == ("failed", "Something went wrong while processing your recipe.")


def test_without_an_ai_key_nothing_starts(conn: Conn) -> None:
    processing = Processing(OneConnectionDatabase(conn), None, submit=lambda task: task())
    with pytest.raises(AINotConfigured):
        processing.start("Brownies")


def test_the_pasted_text_is_cleaned_before_processing(conn: Conn) -> None:
    queued: list[Any] = []
    processing = Processing(OneConnectionDatabase(conn), FakeAI([]), submit=queued.append)
    recipe_id = processing.start(
        "Preheat to [375F](x-apple-data-detectors://embedded-result/2377).\r\n"
    )
    stored = load_parsed(conn, recipe_id)
    assert stored is not None and stored["pasted_text"] == "Preheat to 375F."
