"""The OpenRouter client's requests, its handling of the stream, and its retries (spec §6,
Failures), against a fake OpenRouter (an HTTP transport): no network, no spend, no sleeping."""

import json

import httpx2
import pytest
from fakes import (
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


def test_the_call_streams_from_openrouter_with_the_spec_settings() -> None:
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
    assert str(request.url) == "https://openrouter.ai/api/v1/messages"
    assert request.headers["authorization"] == f"Bearer {TEST_KEY}"
    body = json.loads(request.content)
    assert body["model"] == "anthropic/claude-haiku-5.5"
    assert body["stream"] is True
    assert body["max_tokens"] >= 32_000
    assert "temperature" not in body and "top_p" not in body and "top_k" not in body
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert body["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": {"type": "object"}},
    }
    # The system prompt is the stable prefix (with the schema): marked for OpenRouter's prompt
    # caching on Anthropic, so repeat calls read it from the cache (#77).
    assert body["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}]
    assert "cache_control" not in body  # no automatic breakpoint at the end of the request
    assert body["messages"] == [{"role": "user", "content": "the recipe"}]
    # Pinned to Anthropic, so prompt caching works.
    assert body["provider"] == {"order": ["anthropic"], "allow_fallbacks": False}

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


@pytest.mark.parametrize("status", [400, 401, 404, 413])
def test_a_refused_request_is_not_retried(status: int) -> None:
    openrouter = FakeOpenRouter([status_response(status)])

    with pytest.raises(AIError) as raised:
        call(openrouter.client())

    assert type(raised.value) is AIError
    assert raised.value.message == f"The AI service refused the request ({status})."
    assert TEST_KEY not in raised.value.message
    assert len(openrouter.requests) == 1
