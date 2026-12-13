"""Processing with a fake AI client: the calls, the checks and their retry, and the background
task's stage row (waiting → running → done or failed) and progress batches."""

import copy
from typing import Any

import psycopg
import pytest
import json

import httpx2
from fakes import (
    CREDITS,
    IN_FLIGHT,
    admin_id,
    Answer,
    Clock,
    FakeAI,
    FakeOpenRouter,
    FakeSearch,
    OneConnectionDatabase,
    answer_response,
    parsed,
    source,
    status_response,
)

from recipes_api.ai import AIBudgetReached, AIUnavailable
from recipes_api.parse_prompt import RECIPE_SCHEMA, SYSTEM_PROMPT
from recipes_api.processing import (
    UNUSABLE_RESULT,
    AINotConfigured,
    Processing,
    ProcessingFailed,
    out_of_credits,
    parse_recipe,
)
from recipes_api.progress import ProgressBatcher
from recipes_api.working_copy import (
    INTERRUPTED,
    STUCK,
    fail_stuck_stages,
    load_parsed,
    pasted_text,
    stages,
)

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


def test_a_pan_named_by_its_material_is_matched_by_shape_and_size_with_no_retry() -> None:
    answer = parsed("brownie")
    answer["equipment"][0].update(name="glass baking dish", size="9 by 7 inch")
    ai = FakeAI([Answer.of(answer)])

    outcome = parse_recipe(ai, source("brownie"), [], batcher())

    assert len(ai.calls) == 1
    assert outcome.failed_checks == []
    assert outcome.recipe["equipment"][0] == {"id": "e1", "name": "rectangular pan", "size": "9x7"}


def test_grams_given_for_an_amount_under_a_tablespoon_are_dropped() -> None:
    ai = FakeAI([Answer.of(parsed("nankhatai"))])
    outcome = parse_recipe(ai, source("nankhatai"), ["Cookies"], batcher())
    powder = next(ln for g in outcome.recipe["groups"] for ln in g["lines"] if ln["item"] == "Baking powder")
    assert [m["kind"] for m in powder["measures"]] == ["volume"]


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
        (AIBudgetReached(), "Out of AI credits: add credits on OpenRouter."),
    ],
)
def test_an_ai_failure_fails_with_its_message(error: Exception, message: str) -> None:
    ai = FakeAI([Answer(error=error)])  # type: ignore[arg-type]
    with pytest.raises(ProcessingFailed) as failed:
        parse_recipe(ai, source("brownie"), [], batcher())
    assert failed.value.message == message


def test_a_failed_retry_call_keeps_a_first_answer_that_can_be_stored() -> None:
    first = with_stray_digit(parsed("brownie"))
    ai = FakeAI([Answer.of(first), Answer(error=AIUnavailable())])

    outcome = parse_recipe(ai, source("brownie"), [], batcher())

    assert outcome.recipe == first
    assert outcome.failed_checks == ["stray_digits"]


def test_a_failed_retry_call_after_an_unusable_answer_fails() -> None:
    ai = FakeAI([Answer(text="{}"), Answer(error=AIUnavailable())])
    with pytest.raises(ProcessingFailed) as failed:
        parse_recipe(ai, source("brownie"), [], batcher())
    assert failed.value.message == "Couldn't reach the AI service."


# ---------- against the fake OpenRouter: the real client's retries under Processing ----------


def test_schema_invalid_output_is_retried_once_through_openrouter() -> None:
    openrouter = FakeOpenRouter(
        [answer_response('{"title": "Brownies"}'), answer_response(json.dumps(parsed("brownie")))]
    )

    outcome = parse_recipe(openrouter.client(), source("brownie"), [], batcher())

    assert outcome.recipe == parsed("brownie")
    assert len(openrouter.requests) == 2
    assert "schema: $: missing headnote" in openrouter.bodies()[1]["messages"][0]["content"]


def test_schema_invalid_output_twice_fails_after_one_retry() -> None:
    openrouter = FakeOpenRouter([answer_response('{"title": "Brownies"}'), answer_response("not json")])

    with pytest.raises(ProcessingFailed) as failed:
        parse_recipe(openrouter.client(), source("brownie"), [], batcher())

    assert failed.value.message == UNUSABLE_RESULT
    assert len(openrouter.requests) == 2  # no third call


def test_a_passing_outage_is_retried_and_the_progress_says_so() -> None:
    saved: list[str] = []
    openrouter = FakeOpenRouter(
        [status_response(503), httpx2.ReadTimeout("slow"), answer_response(json.dumps(parsed("brownie")))]
    )

    outcome = parse_recipe(openrouter.client(), source("brownie"), [], ProgressBatcher(saved.append, clock=Clock()))

    assert outcome.recipe == parsed("brownie")
    assert openrouter.waits == [2.0, 8.0]
    assert saved[:4] == [
        "Couldn't reach the AI service. Trying again in 2 s…",
        "Couldn't reach the AI service. Trying again…",
        "Couldn't reach the AI service. Trying again in 8 s…",
        "Couldn't reach the AI service. Trying again…",
    ]
    assert saved[-1].startswith("Ingredients:")


def test_progress_shows_thinking_then_counts_in_schema_order() -> None:
    saved: list[str] = []
    clock = Clock()
    thinking = [f"Thought number {n}. " for n in range(1, 12)]
    ai = FakeAI([Answer.of(parsed("pao-de-queijo"), thinking=thinking)], clock=clock)

    parse_recipe(ai, source("pao-de-queijo"), [], ProgressBatcher(saved.append, clock=clock))

    # One save per 5 s: each window's finished thinking, then counts as the JSON arrives.
    assert saved[0] == " ".join(f"Thought number {n}." for n in range(1, 6))
    assert saved[1] == " ".join(f"Thought number {n}." for n in range(6, 11))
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
    search = FakeSearch({"whole milk": 244, "olive oil": 216})
    processing = Processing(database, ai, search, submit=queued.append, clock=clock)

    recipe_id = processing.start(source("pao-de-queijo"), admin_id(conn))
    waiting = stages(conn, recipe_id)[0]
    seen: list[tuple[str, str]] = []
    ai.on_delta = lambda: seen.append((stages(conn, recipe_id)[0].state, stages(conn, recipe_id)[0].progress))
    queued.pop()()  # the background task runs
    done = stages(conn, recipe_id)[0]

    assert waiting.state == "waiting"
    assert {state for state, _ in seen} == {"running"}
    progress = list(dict.fromkeys(p for _, p in seen if p))
    assert progress[0] == "Reading the recipe. Listing the ingredients."  # the window's thinking, whole
    # The estimates call says so while it runs; then Processing's counts come back (done, below).
    assert any(p.startswith("Ingredients: 11 · Links:") for p in progress)
    assert progress[-1] == "Estimating what the recipe leaves out…"
    assert done.state == "done" and done.error is None
    assert done.progress == "Ingredients: 11 · Links: 18 · Steps: 8"
    stored = load_parsed(conn, recipe_id)
    assert stored is not None and stored["title"] == "Pão de Queijo"
    assert len(stored["method"]) == 8


def test_a_failure_ends_the_stage_failed_with_its_message(conn: Conn) -> None:
    ai = FakeAI([Answer(error=AIUnavailable())])
    processing = Processing(OneConnectionDatabase(conn), ai, submit=lambda task: task())

    recipe_id = processing.start("Brownies", admin_id(conn))

    stage = stages(conn, recipe_id)[0]
    assert (stage.state, stage.error) == ("failed", "Couldn't reach the AI service.")


def test_an_unexpected_error_ends_the_stage_failed(conn: Conn) -> None:
    ai = FakeAI([Answer(text="not used")])
    ai.stream_json = lambda **_: 1 / 0  # type: ignore[assignment,method-assign]
    processing = Processing(OneConnectionDatabase(conn), ai, submit=lambda task: task())

    recipe_id = processing.start("Brownies", admin_id(conn))

    stage = stages(conn, recipe_id)[0]
    assert (stage.state, stage.error) == ("failed", "Something went wrong while processing your recipe.")


def test_without_an_ai_key_nothing_starts(conn: Conn) -> None:
    processing = Processing(OneConnectionDatabase(conn), None, submit=lambda task: task())
    with pytest.raises(AINotConfigured):
        processing.start("Brownies", admin_id(conn))


def test_the_pasted_text_is_cleaned_before_processing(conn: Conn) -> None:
    queued: list[Any] = []
    processing = Processing(OneConnectionDatabase(conn), FakeAI([]), submit=queued.append)
    recipe_id = processing.start(
        "Preheat to [375F](x-apple-data-detectors://embedded-result/2377).\r\n"
    , admin_id(conn))
    stored = load_parsed(conn, recipe_id)
    assert stored is not None and stored["pasted_text"] == "Preheat to 375F."


# ---------- failures, Retry, stuck and interrupted stages ----------


def test_when_every_attempt_fails_the_stage_says_so_and_retry_finishes_it(conn: Conn) -> None:
    openrouter = FakeOpenRouter(
        [
            status_response(503),
            status_response(503),
            status_response(503),
            answer_response(json.dumps(parsed("pao-de-queijo"))),
        ]
    )
    queued: list[Any] = []
    processing = Processing(OneConnectionDatabase(conn), openrouter.client(), submit=queued.append)

    recipe_id = processing.start(source("pao-de-queijo"), admin_id(conn))
    queued.pop()()
    [failed] = stages(conn, recipe_id)

    assert (failed.state, failed.error) == ("failed", "Couldn't reach the AI service.")
    assert len(openrouter.requests) == 3
    assert pasted_text(conn, recipe_id) == source("pao-de-queijo").strip()  # the work so far is kept

    assert processing.retry(recipe_id)
    assert stages(conn, recipe_id)[0].state == "waiting"
    queued.pop()()
    done = stages(conn, recipe_id)[0]

    assert (done.state, done.error) == ("done", None)
    stored = load_parsed(conn, recipe_id)
    assert stored is not None and stored["title"] == "Pão de Queijo"


def test_only_a_failed_stage_can_be_retried(conn: Conn) -> None:
    queued: list[Any] = []
    processing = Processing(OneConnectionDatabase(conn), FakeAI([]), submit=queued.append)
    recipe_id = processing.start("Brownies", admin_id(conn))
    assert not processing.retry(recipe_id)
    assert len(queued) == 1


def test_a_run_marked_stuck_stops_at_its_next_save_and_stores_nothing(conn: Conn) -> None:
    clock = Clock()
    ai = FakeAI([Answer.of(parsed("pao-de-queijo"))], clock=clock, seconds_per_delta=3)
    processing = Processing(OneConnectionDatabase(conn), ai, submit=lambda task: None, clock=clock)
    recipe_id = processing.start(source("pao-de-queijo"), admin_id(conn))

    def go_quiet_and_get_marked_stuck() -> None:
        if stages(conn, recipe_id)[0].state == "running":
            conn.execute(
                "update publishing_stages set last_progress_at = clock_timestamp() - interval '61 seconds'"
                " where recipe_id = %s",
                (recipe_id,),
            )
            fail_stuck_stages(conn, recipe_id)

    ai.on_delta = go_quiet_and_get_marked_stuck
    processing.run(recipe_id)

    [stage] = stages(conn, recipe_id)
    assert (stage.state, stage.error) == ("failed", STUCK)
    stored = load_parsed(conn, recipe_id)
    assert stored is not None and stored["method"] == []
    assert ai.answers == [] and len(ai.calls) == 1


def test_at_startup_unfinished_stages_are_interrupted_and_can_be_retried(conn: Conn) -> None:
    queued: list[Any] = []
    processing = Processing(
        OneConnectionDatabase(conn), FakeAI([Answer.of(parsed("pao-de-queijo"))]), submit=queued.append
    )
    recipe_id = processing.start(source("pao-de-queijo"), admin_id(conn))
    queued.clear()  # the old process stopped before running it

    processing.interrupt_unfinished()

    [stage] = stages(conn, recipe_id)
    assert (stage.state, stage.error) == ("failed", INTERRUPTED)
    assert processing.retry(recipe_id)
    queued.pop()()
    assert stages(conn, recipe_id)[0].state == "done"


def test_a_failure_reading_the_paste_fails_the_stage_with_retry(conn: Conn) -> None:
    queued: list[Any] = []
    processing = Processing(OneConnectionDatabase(conn), FakeAI([]), submit=queued.append)
    recipe_id = processing.start("Brownies", admin_id(conn))
    conn.execute("update recipe_contents set pasted_text = null where recipe_id = %s", (recipe_id,))

    queued.pop()()

    [stage] = stages(conn, recipe_id)
    assert (stage.state, stage.error) == ("failed", "Something went wrong while processing your recipe.")


# ---------- out of credits: the Admin's email (spec-reader-chat §10.4) ----------


def test_running_out_of_credits_calls_the_hook_once(conn: Conn) -> None:
    told: list[None] = []
    processing = Processing(OneConnectionDatabase(conn), FakeAI([Answer(error=AIBudgetReached())]), submit=lambda task: task())
    processing.on_out_of_credits = lambda: told.append(None)

    processing.start("Brownies", admin_id(conn))

    assert len(told) == 1


@pytest.mark.parametrize(("metadata", "calls"), [(IN_FLIGHT, 0), (CREDITS, 1)], ids=["in-flight hold", "credits"])
def test_only_a_402_that_is_the_credits_calls_the_hook(conn: Conn, metadata: dict[str, str], calls: int) -> None:
    told: list[None] = []
    openrouter = FakeOpenRouter([status_response(402, None, metadata)] * 3)
    processing = Processing(OneConnectionDatabase(conn), openrouter.client(), submit=lambda task: task())
    processing.on_out_of_credits = lambda: told.append(None)

    processing.start("Brownies", admin_id(conn))

    assert len(told) == calls
    assert len(openrouter.requests) == (3 if calls == 0 else 1)  # the hold was retried


def test_other_ai_failures_dont_call_the_credit_hook(conn: Conn) -> None:
    told: list[None] = []
    processing = Processing(OneConnectionDatabase(conn), FakeAI([Answer(error=AIUnavailable())]), submit=lambda task: task())
    processing.on_out_of_credits = lambda: told.append(None)

    processing.start("Brownies", admin_id(conn))

    assert told == []


@pytest.mark.parametrize(
    ("error", "budget"),
    [
        (AIBudgetReached(), True),
        (ProcessingFailed("x"), False),
        (AIUnavailable(), False),
    ],
)
def test_out_of_credits_is_found_through_wrapped_errors(error: Exception, budget: bool) -> None:
    assert out_of_credits(error) is budget
    try:
        try:
            raise error
        except Exception as inner:
            raise ProcessingFailed("wrapped") from inner
    except ProcessingFailed as wrapped:
        assert out_of_credits(wrapped) is budget
