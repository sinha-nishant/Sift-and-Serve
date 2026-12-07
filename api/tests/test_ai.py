"""The Gateway client's requests, its handling of the stream, and its retries (spec §6,
Failures), against a fake Gateway (an HTTP transport): no network, no spend, no sleeping."""

import json

import httpx2
import pytest
from fakes import (
    GATEWAY_KEY,
    FakeGateway,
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
    GatewayClient,
    retry_after,
)


def call(client: GatewayClient, retries: list[float] | None = None) -> AIResult:
    return client.stream_json(
        system="s",
        user="u",
        schema={},
        on_thinking=lambda _: None,
        on_text=lambda _: None,
        on_retry=(retries if retries is not None else []).append,
    )


def test_the_call_streams_from_the_gateway_with_the_spec_settings() -> None:
    gateway = FakeGateway(
        [stream_response(streamed_answer(["Reading ", "the recipe."], ['{"title": ', '"Brownies"}']))]
    )

    thinking: list[str] = []
    text: list[str] = []
    result = gateway.client().stream_json(
        system="sys",
        user="the recipe",
        schema={"type": "object"},
        on_thinking=thinking.append,
        on_text=text.append,
    )

    [request] = gateway.requests
    assert str(request.url) == "https://ai-gateway.vercel.sh/v1/messages"
    assert request.headers["authorization"] == f"Bearer {GATEWAY_KEY}"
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
    assert body["system"] == "sys"
    assert body["messages"] == [{"role": "user", "content": "the recipe"}]

    assert thinking == ["Reading ", "the recipe."]
    assert text == ['{"title": ', '"Brownies"}']
    assert result.text == '{"title": "Brownies"}'
    assert result.stop_reason == "end_turn"
    assert (result.input_tokens, result.output_tokens) == (4583, 8255)
    assert gateway.waits == []


def test_the_stop_reason_is_passed_on_for_the_caller_to_check() -> None:
    gateway = FakeGateway([answer_response('{"tit', stop_reason="max_tokens")])
    assert call(gateway.client()).stop_reason == "max_tokens"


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
    gateway = FakeGateway([failure, failure, answer_response('{"title": "Brownies"}')])
    retries: list[float] = []

    result = call(gateway.client(), retries)

    assert result.text == '{"title": "Brownies"}'
    assert len(gateway.requests) == 3
    assert gateway.waits == [2.0, 8.0]
    assert retries == [2.0, 0.0, 8.0, 0.0]  # the stage hears about each wait and attempt


def test_a_stream_that_stalls_partway_is_retried() -> None:
    thinking: list[str] = []
    gateway = FakeGateway([stalled_stream_response(), answer_response('{"title": "Brownies"}')])

    result = gateway.client().stream_json(
        system="s", user="u", schema={}, on_thinking=thinking.append, on_text=lambda _: None
    )

    assert result.text == '{"title": "Brownies"}'
    assert gateway.waits == [2.0]
    assert thinking == ["Reading the ", "Reading. "]


def test_the_stage_hears_each_wait_and_each_new_attempt() -> None:
    gateway = FakeGateway([status_response(503), status_response(503), answer_response("{}")])
    retries: list[float] = []
    call(gateway.client(), retries)
    # Before each wait (the page says how long), and as each new attempt starts (so the stage's
    # last-progress time moves after the wait too, and a superseded run stops there).
    assert retries == [2.0, 0.0, 8.0, 0.0]


def test_when_every_attempt_fails_the_ai_service_is_unreachable() -> None:
    gateway = FakeGateway([status_response(503), httpx2.ReadTimeout("slow"), status_response(502)])

    with pytest.raises(AIUnavailable) as raised:
        call(gateway.client())

    assert raised.value.message == UNAVAILABLE == "Couldn't reach the AI service."
    assert len(gateway.requests) == 3  # the first and two retries, no more
    assert gateway.waits == [2.0, 8.0]


def test_retry_after_is_honoured() -> None:
    gateway = FakeGateway(
        [
            status_response(429, {"retry-after": "5"}),
            status_response(503, {"retry-after-ms": "1500"}),
            answer_response("{}"),
        ]
    )
    call(gateway.client())
    assert gateway.waits == [5.0, 1.5]


def test_a_long_retry_after_is_capped_so_the_stage_never_looks_stuck() -> None:
    assert retry_after({"retry-after": "600"}) == MAX_RETRY_AFTER == 30.0
    assert retry_after({"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}) is None
    assert retry_after({}) is None


def test_a_402_is_the_budget_and_is_never_retried() -> None:
    gateway = FakeGateway([status_response(402)])

    with pytest.raises(AIBudgetReached) as raised:
        call(gateway.client())

    assert raised.value.message == BUDGET_REACHED == "AI budget reached for this month."
    assert len(gateway.requests) == 1 and gateway.waits == []


@pytest.mark.parametrize("status", [400, 401, 404, 413])
def test_a_refused_request_is_not_retried(status: int) -> None:
    gateway = FakeGateway([status_response(status)])

    with pytest.raises(AIError) as raised:
        call(gateway.client())

    assert type(raised.value) is AIError
    assert raised.value.message == f"The AI service refused the request ({status})."
    assert GATEWAY_KEY not in raised.value.message
    assert len(gateway.requests) == 1
