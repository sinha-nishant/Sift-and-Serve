"""The OpenRouter client's requests, its handling of the stream, and its retries (spec §6,
Failures), against a fake OpenRouter (an HTTP transport): no network, no spend, no sleeping."""

import json
import logging

import httpx2
import pytest
from fakes import (
    CREDITS,
    IN_FLIGHT,
    KEY_LIMIT,
    TEST_KEY,
    FakeOpenRouter,
    answer_response,
    status_response,
    stream_error_response,
    stalled_stream_response,
    stream_response,
    streamed_answer,
)

from recipes_api.ai import (
    BUDGET_REACHED,
    MAX_RETRY_AFTER,
    UNAVAILABLE,
    AIBudgetReached,
    AIError,
    AIResult,
    AIUnavailable,
    OpenRouterClient,
    retry_after,
)


def call(client: OpenRouterClient, retries: list[float] | None = None) -> AIResult:
    return client.stream_json(
        system="s",
        user="u",
        schema={},
        on_thinking=lambda _: None,
        on_text=lambda _: None,
        on_retry=(retries if retries is not None else []).append,
    )


def test_the_call_sends_the_prompt_and_streams_back_the_thinking_answer_and_usage() -> None:
    openrouter = FakeOpenRouter(
        [stream_response(streamed_answer(["Reading ", "the recipe."], ['{"title": ', '"Brownies"}']))]
    )

    thinking: list[str] = []
    text: list[str] = []
    result = openrouter.client().stream_json(
        system="sys",
        user="the recipe",
        schema={"type": "object"},
        on_thinking=thinking.append,
        on_text=text.append,
    )

    [request] = openrouter.requests
    body = json.loads(request.content)
    assert body["system"][0]["text"] == "sys"
    assert body["messages"] == [{"role": "user", "content": "the recipe"}]

    assert thinking == ["Reading ", "the recipe."]
    assert text == ['{"title": ', '"Brownies"}']
    assert result.text == '{"title": "Brownies"}'
    assert result.stop_reason == "end_turn"
    assert (result.input_tokens, result.output_tokens) == (4583, 8255)
    assert result.cost == 0.0123  # OpenRouter's usage.cost, from the stream's message_delta
    assert (result.cache_read_tokens, result.cache_write_tokens) == (3500, 0)
    assert openrouter.waits == []


def test_the_stop_reason_is_passed_on_for_the_caller_to_check() -> None:
    openrouter = FakeOpenRouter([answer_response('{"tit', stop_reason="max_tokens")])
    assert call(openrouter.client()).stop_reason == "max_tokens"


# ---------- retries: timeouts, 429 and 5xx twice, after about 2 s then 8 s ----------


@pytest.mark.parametrize(
    "failure",
    [
        status_response(429),
        status_response(500),
        status_response(503),
        status_response(529),
        httpx2.ReadTimeout("slow"),
        httpx2.ConnectError("down"),
        stream_error_response("overloaded_error"),
    ],
    ids=["429", "500", "503", "529", "timeout", "unreachable", "overloaded mid-stream"],
)
def test_a_passing_failure_is_retried_after_2_s_then_8_s(failure: httpx2.Response | Exception) -> None:
    openrouter = FakeOpenRouter([failure, failure, answer_response('{"title": "Brownies"}')])
    retries: list[float] = []

    result = call(openrouter.client(), retries)

    assert result.text == '{"title": "Brownies"}'
    assert len(openrouter.requests) == 3
    assert openrouter.waits == [2.0, 8.0]
    assert retries == [2.0, 0.0, 8.0, 0.0]  # the stage hears about each wait and attempt


def test_a_stream_that_stalls_partway_is_retried() -> None:
    thinking: list[str] = []
    openrouter = FakeOpenRouter([stalled_stream_response(), answer_response('{"title": "Brownies"}')])

    result = openrouter.client().stream_json(
        system="s", user="u", schema={}, on_thinking=thinking.append, on_text=lambda _: None
    )

    assert result.text == '{"title": "Brownies"}'
    assert openrouter.waits == [2.0]
    assert thinking == ["Reading the ", "Reading. "]


def test_the_stage_hears_each_wait_and_each_new_attempt() -> None:
    openrouter = FakeOpenRouter([status_response(503), status_response(503), answer_response("{}")])
    retries: list[float] = []
    call(openrouter.client(), retries)
    # Before each wait (the page says how long), and as each new attempt starts (so the stage's
    # last-progress time moves after the wait too, and a superseded run stops there).
    assert retries == [2.0, 0.0, 8.0, 0.0]


def test_when_every_attempt_fails_the_ai_service_is_unreachable() -> None:
    openrouter = FakeOpenRouter([status_response(503), httpx2.ReadTimeout("slow"), status_response(502)])

    with pytest.raises(AIUnavailable) as raised:
        call(openrouter.client())

    assert raised.value.message == UNAVAILABLE == "Couldn't reach the AI service."
    assert len(openrouter.requests) == 3  # the first and two retries, no more
    assert openrouter.waits == [2.0, 8.0]


def test_retry_after_is_honoured() -> None:
    openrouter = FakeOpenRouter(
        [
            status_response(429, {"retry-after": "5"}),
            status_response(503, {"retry-after-ms": "1500"}),
            answer_response("{}"),
        ]
    )
    call(openrouter.client())
    assert openrouter.waits == [5.0, 1.5]


def test_a_long_retry_after_is_capped_so_the_stage_never_looks_stuck() -> None:
    assert retry_after({"retry-after": "600"}) == MAX_RETRY_AFTER == 30.0
    assert retry_after({"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}) is None
    assert retry_after({}) is None


def test_a_402_is_the_budget_and_is_never_retried() -> None:
    openrouter = FakeOpenRouter([status_response(402)])

    with pytest.raises(AIBudgetReached) as raised:
        call(openrouter.client())

    assert raised.value.message == BUDGET_REACHED == "Out of AI credits: add credits on OpenRouter."
    assert len(openrouter.requests) == 1 and openrouter.waits == []


def test_running_out_of_credits_mid_stream_is_the_budget_too() -> None:
    openrouter = FakeOpenRouter([stream_error_response("billing_error")])

    with pytest.raises(AIBudgetReached):
        call(openrouter.client())

    assert len(openrouter.requests) == 1 and openrouter.waits == []


# ---------- OpenRouter's in-flight hold: a 402 that isn't the credits ----------


def test_an_in_flight_402_is_retried_after_its_retry_after_then_succeeds() -> None:
    openrouter = FakeOpenRouter(
        [status_response(402, {"retry-after": "3"}, IN_FLIGHT), answer_response('{"title": "Brownies"}')]
    )
    retries: list[float] = []

    result = call(openrouter.client(), retries)

    assert result.text == '{"title": "Brownies"}'
    assert openrouter.waits == [3.0]
    assert retries == [3.0, 0.0]


def test_an_in_flight_402_without_retry_after_uses_the_usual_backoff_and_a_long_one_is_capped() -> None:
    openrouter = FakeOpenRouter(
        [
            status_response(402, None, IN_FLIGHT),
            status_response(402, {"retry-after": "600"}, IN_FLIGHT),
            answer_response("{}"),
        ]
    )
    call(openrouter.client())
    assert openrouter.waits == [2.0, MAX_RETRY_AFTER]


def test_an_in_flight_402_known_only_by_its_reason_is_retried_too() -> None:
    reason_only = {"reason": "in_flight_budget_exhausted"}
    openrouter = FakeOpenRouter([status_response(402, None, reason_only), answer_response("{}")])
    call(openrouter.client())
    assert openrouter.waits == [2.0]


def test_an_in_flight_402_that_persists_is_the_ai_service_unavailable_not_the_credits() -> None:
    openrouter = FakeOpenRouter([status_response(402, None, IN_FLIGHT)] * 3)

    with pytest.raises(AIUnavailable) as raised:
        call(openrouter.client())

    assert raised.value.message == UNAVAILABLE
    assert len(openrouter.requests) == 3 and openrouter.waits == [2.0, 8.0]


def test_an_in_flight_hold_mid_stream_is_retried() -> None:
    openrouter = FakeOpenRouter([stream_error_response("billing_error", IN_FLIGHT), answer_response("{}")])
    call(openrouter.client())
    assert openrouter.waits == [2.0]


@pytest.mark.parametrize(
    "metadata",
    [CREDITS, KEY_LIMIT, None, {}, {"limit_source": 7}, {"limit_source": "openrouter_credits", "reason": "in_flight_budget_exhausted"}],
    ids=["credits", "key limit", "no metadata", "empty metadata", "odd limit_source", "credits, in-flight reason"],
)
def test_every_other_402_is_still_the_budget_and_never_retried(metadata: dict[str, object] | None) -> None:
    openrouter = FakeOpenRouter([status_response(402, {"retry-after": "3"}, metadata)])

    with pytest.raises(AIBudgetReached):
        call(openrouter.client())

    assert len(openrouter.requests) == 1 and openrouter.waits == []


def test_a_402_whose_body_isnt_json_is_still_the_budget() -> None:
    openrouter = FakeOpenRouter([httpx2.Response(402, text="Payment Required")])
    with pytest.raises(AIBudgetReached):
        call(openrouter.client())


def test_a_failure_is_logged_with_who_set_the_limit_and_no_secrets(caplog: pytest.LogCaptureFixture) -> None:
    metadata = {**IN_FLIGHT, "provider_code": "rate_limited"}
    headers = {"retry-after": "0", "x-ratelimit-limit": "20", "x-ratelimit-remaining": "0"}
    openrouter = FakeOpenRouter([status_response(402, headers, metadata), answer_response("{}")])

    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        call(openrouter.client())

    [line] = [r.getMessage() for r in caplog.records if "answered 402" in r.getMessage()]
    assert "limit_source=openrouter_in_flight_budget" in line
    assert "reason=in_flight_budget_exhausted" in line
    assert "provider_code=rate_limited" in line
    assert "x-ratelimit-headers=yes" in line
    assert TEST_KEY not in caplog.text and "authorization" not in caplog.text.lower()


def test_a_failure_without_metadata_or_rate_limit_headers_says_so(caplog: pytest.LogCaptureFixture) -> None:
    openrouter = FakeOpenRouter([status_response(429), answer_response("{}")])
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        call(openrouter.client())
    [line] = [r.getMessage() for r in caplog.records if "answered 429" in r.getMessage()]
    assert "no-metadata" in line and "x-ratelimit-headers=no" in line
    assert "['x']" in line  # the error type, as before


@pytest.mark.parametrize("status", [400, 401, 404, 413])
def test_a_refused_request_is_not_retried(status: int) -> None:
    openrouter = FakeOpenRouter([status_response(status)])

    with pytest.raises(AIError) as raised:
        call(openrouter.client())

    assert type(raised.value) is AIError
    assert raised.value.message == f"The AI service refused the request ({status})."
    assert TEST_KEY not in raised.value.message
    assert len(openrouter.requests) == 1
