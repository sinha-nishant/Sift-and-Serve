"""Recipe chat's async AI call (spec-reader-chat §6.1, §10.4) against a fake OpenRouter: no
network, no spend, no sleeping."""

import asyncio
from typing import Any

import httpx2
import pytest
from chat_fakes import (
    CHAT_COST,
    CHAT_OUTPUT_TOKENS,
    FakeAsyncOpenRouter,
    RecordingStream,
    answer_reply,
    failing_stream_reply,
    status_reply,
)

from recipes_api import ai
from recipes_api.ai import AIBudgetReached, AIError, AIUnavailable
from recipes_api.chat_ai import (
    BUDGET_MEMORY,
    BUSY,
    MAX_TOKENS,
    AIRateLimited,
    ChatResult,
    ChatStream,
    OpenRouterChatAI,
    TextDelta,
    chat_effort,
    collect,
)

SYSTEM: list[Any] = [{"type": "text", "text": "You help with one recipe.", "cache_control": {"type": "ephemeral"}}]
MESSAGES: list[Any] = [{"role": "user", "content": "I don't have a sieve."}]
SCHEMA = {"type": "object"}


def start(client: OpenRouterChatAI) -> ChatStream:
    return client.stream(SYSTEM, MESSAGES, SCHEMA)


def run(client: OpenRouterChatAI) -> tuple[list[str], ChatResult | None]:
    return asyncio.run(collect(start(client)))


def fails(client: OpenRouterChatAI) -> tuple[list[str], BaseException]:
    """Runs a call that must fail: the deltas it yielded first, and the error."""
    texts: list[str] = []

    async def go() -> None:
        async for event in start(client):
            if isinstance(event, TextDelta):
                texts.append(event.text)

    with pytest.raises(AIError) as raised:
        asyncio.run(go())
    return texts, raised.value


def test_the_call_streams_the_json_deltas_then_the_result_with_its_cost() -> None:
    openrouter = FakeAsyncOpenRouter([answer_reply(['{"could_mean": [], ', '"reply": "Use a whisk."}'])])

    texts, result = run(openrouter.client())

    assert texts == ['{"could_mean": [], ', '"reply": "Use a whisk."}']
    assert result == ChatResult(
        text='{"could_mean": [], "reply": "Use a whisk."}',
        stop_reason="end_turn",
        cost=CHAT_COST,  # OpenRouter's usage.cost, from the last message_delta
        output_tokens=CHAT_OUTPUT_TOKENS,
        input_tokens=5120,
        cache_read_tokens=4800,
        cache_write_tokens=0,
        model=ai.EXPERT_MODEL,
    )
    assert openrouter.waits == []


def test_the_request_is_sonnet_on_anthropic_with_low_effort_a_strict_schema_and_no_thinking_display() -> None:
    openrouter = FakeAsyncOpenRouter([answer_reply(["{}"])])
    run(openrouter.client())

    [request] = openrouter.requests
    assert str(request.url) == "https://openrouter.ai/api/v1/messages"
    assert request.headers["authorization"] == "Bearer test-openrouter-key"
    [body] = openrouter.bodies()
    assert body["model"] == "anthropic/claude-sonnet-5.5"
    assert body["max_tokens"] == MAX_TOKENS == 8000
    assert body["system"] == SYSTEM
    assert body["messages"] == MESSAGES
    assert body["thinking"] == {"type": "adaptive", "display": "omitted"}
    assert body["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert body["provider"] == ai.PROVIDER
    assert body["stream"] is True
    assert "temperature" not in body


def test_chat_effort_is_low_unless_chat_effort_is_set_and_goes_on_every_call() -> None:
    assert chat_effort({}) == "low"
    assert chat_effort({"CHAT_EFFORT": "medium"}) == "medium"
    with pytest.raises(ValueError, match="CHAT_EFFORT"):
        chat_effort({"CHAT_EFFORT": "max"})
    assert ai.EFFORT == "low"  # processing's effort isn't chat's

    openrouter = FakeAsyncOpenRouter([answer_reply(["{}"])])
    client = openrouter.client()
    client.effort = "medium"
    run(client)
    [body] = openrouter.bodies()
    assert body["output_config"]["effort"] == "medium"


def test_what_the_call_used_is_readable_on_the_stream() -> None:
    openrouter = FakeAsyncOpenRouter([answer_reply(["{}"])])
    call = start(openrouter.client())
    asyncio.run(collect(call))
    assert (call.cost, call.output_tokens) == (CHAT_COST, CHAT_OUTPUT_TOKENS)


# ---------- retries: only before the first text delta ----------


def test_a_429_then_success_is_retried_after_2_s_before_any_delta() -> None:
    openrouter = FakeAsyncOpenRouter([status_reply(429), answer_reply(["{}"])])
    texts, result = run(openrouter.client())
    assert texts == ["{}"] and result is not None
    assert openrouter.waits == [2.0]
    assert len(openrouter.requests) == 2


def test_a_5xx_and_a_connection_error_are_retried_after_2_s_then_8_s() -> None:
    openrouter = FakeAsyncOpenRouter([status_reply(503), httpx2.ConnectError("down"), answer_reply(["{}"])])
    texts, _ = run(openrouter.client())
    assert texts == ["{}"]
    assert openrouter.waits == list(ai.RETRY_DELAYS)


def test_retry_after_is_honoured_and_capped() -> None:
    openrouter = FakeAsyncOpenRouter(
        [status_reply(429, {"retry-after": "5"}), status_reply(429, {"retry-after": "600"}), answer_reply(["{}"])]
    )
    run(openrouter.client())
    assert openrouter.waits == [5.0, ai.MAX_RETRY_AFTER]


def test_an_overloaded_error_mid_stream_before_any_delta_is_retried() -> None:
    openrouter = FakeAsyncOpenRouter([failing_stream_reply([]), answer_reply(["{}"])])
    texts, _ = run(openrouter.client())
    assert texts == ["{}"]
    assert openrouter.waits == [2.0]


@pytest.mark.parametrize(
    ("error_type", "expected"), [("overloaded_error", AIUnavailable), ("rate_limit_error", AIRateLimited)]
)
def test_a_failure_after_the_first_delta_raises_at_once(error_type: str, expected: type[AIError]) -> None:
    openrouter = FakeAsyncOpenRouter([failing_stream_reply(['{"could_mean": ['], error_type), answer_reply(["{}"])])
    texts, error = fails(openrouter.client())
    assert texts == ['{"could_mean": [']
    assert type(error) is expected
    assert openrouter.waits == []
    assert len(openrouter.requests) == 1


def test_an_exhausted_429_is_rate_limited() -> None:
    openrouter = FakeAsyncOpenRouter([status_reply(429), status_reply(429), status_reply(429)])
    _, error = fails(openrouter.client())
    assert isinstance(error, AIRateLimited)
    assert error.message == BUSY == "The chat is busy. Try again in a minute."
    assert openrouter.waits == list(ai.RETRY_DELAYS)


def test_an_exhausted_5xx_is_unavailable() -> None:
    openrouter = FakeAsyncOpenRouter([status_reply(502), status_reply(500), status_reply(503)])
    _, error = fails(openrouter.client())
    assert type(error) is AIUnavailable


def test_a_refused_request_is_not_retried() -> None:
    openrouter = FakeAsyncOpenRouter([status_reply(400)])
    _, error = fails(openrouter.client())
    assert type(error) is AIError
    assert error.message == "The AI service refused the request (400)."
    assert openrouter.waits == []


# ---------- the credits ----------


@pytest.mark.parametrize("reply", [lambda: status_reply(402), lambda: failing_stream_reply([], "billing_error")])
def test_running_out_of_credits_is_the_budget_never_retried_and_rests_for_5_minutes(reply: Any) -> None:
    openrouter = FakeAsyncOpenRouter([reply()])
    client = openrouter.client()
    openrouter.clock.now = 1000.0
    assert not client.resting()

    _, error = fails(client)

    assert type(error) is AIBudgetReached
    assert openrouter.waits == []
    assert client.resting()
    openrouter.clock.now = 1000.0 + BUDGET_MEMORY - 1
    assert client.resting()
    openrouter.clock.now = 1000.0 + BUDGET_MEMORY
    assert not client.resting()


# ---------- OpenRouter's in-flight hold: a 402 that isn't the credits ----------

IN_FLIGHT = {"reason": "in_flight_budget_exhausted", "limit_source": "openrouter_in_flight_budget"}


def test_an_in_flight_402_before_any_delta_is_retried_after_its_retry_after() -> None:
    openrouter = FakeAsyncOpenRouter([status_reply(402, {"retry-after": "3"}, metadata=IN_FLIGHT), answer_reply(["{}"])])
    client = openrouter.client()
    texts, result = run(client)
    assert texts == ["{}"] and result is not None
    assert openrouter.waits == [3.0]
    assert not client.resting()


def test_an_in_flight_402_that_persists_is_busy_and_never_resting() -> None:
    openrouter = FakeAsyncOpenRouter([status_reply(402, metadata=IN_FLIGHT)] * 3)
    client = openrouter.client()
    _, error = fails(client)
    assert type(error) is AIRateLimited and error.message == BUSY
    assert openrouter.waits == list(ai.RETRY_DELAYS)
    assert not client.resting()


def test_an_in_flight_hold_mid_stream_is_retried_before_any_delta_and_busy_after_one() -> None:
    before = FakeAsyncOpenRouter([failing_stream_reply([], "billing_error", IN_FLIGHT), answer_reply(["{}"])])
    texts, _ = run(before.client())
    assert texts == ["{}"] and before.waits == [2.0]

    after = FakeAsyncOpenRouter([failing_stream_reply(['{"could_mean": ['], "billing_error", IN_FLIGHT)])
    client = after.client()
    _, error = fails(client)
    assert type(error) is AIRateLimited and after.waits == []
    assert not client.resting()


@pytest.mark.parametrize(
    "metadata",
    [{"reason": "weight_exceeds_budget", "limit_source": "openrouter_credits"}, {"limit_source": "openrouter_key_limit"}, None],
    ids=["credits", "key limit", "no metadata"],
)
def test_every_other_402_still_rests(metadata: dict[str, str] | None) -> None:
    openrouter = FakeAsyncOpenRouter([status_reply(402, metadata=metadata)])
    client = openrouter.client()
    _, error = fails(client)
    assert type(error) is AIBudgetReached
    assert openrouter.waits == [] and client.resting()


# ---------- the stop reason ----------


def test_a_max_tokens_stop_is_an_error_with_its_cost_kept() -> None:
    openrouter = FakeAsyncOpenRouter([answer_reply(['{"reply": "and'], stop_reason="max_tokens")])
    call = start(openrouter.client())

    with pytest.raises(AIError) as raised:
        asyncio.run(collect(call))

    assert type(raised.value) is AIError
    assert call.cost == CHAT_COST


def test_another_stop_reason_is_passed_on_for_the_caller() -> None:
    openrouter = FakeAsyncOpenRouter([answer_reply(["{}"], stop_reason="refusal")])
    _, result = run(openrouter.client())
    assert result is not None and result.stop_reason == "refusal"


# ---------- the Reader leaving ----------


def test_closing_the_stream_early_closes_the_openrouter_connection() -> None:
    reply = answer_reply(['{"could_mean": [], ', '"reply": "Use', ' a whisk."}'])
    assert isinstance(reply.stream, RecordingStream)
    body = reply.stream
    openrouter = FakeAsyncOpenRouter([reply])
    call = start(openrouter.client())

    async def leave_after_the_first_words() -> None:
        async with call:
            async for event in call:
                assert isinstance(event, TextDelta)
                break

    asyncio.run(leave_after_the_first_words())

    assert body.closed
    assert body.sent < len(body.events)
    assert call.cost is None  # no message_delta: an aborted call's cost is unknown
    assert call.output_tokens == 5  # about 4 characters a token, of the 19 received


def test_cancelling_the_task_closes_the_openrouter_connection() -> None:
    reply = answer_reply(['{"could_mean": [], ', '"reply": "Use', ' a whisk."}'])
    assert isinstance(reply.stream, RecordingStream)
    body = reply.stream
    openrouter = FakeAsyncOpenRouter([reply])
    call = start(openrouter.client())

    async def reader_leaves() -> None:
        first = asyncio.Event()

        async def consume() -> None:
            async with call:
                async for _ in call:
                    first.set()
                    await asyncio.sleep(3600)  # Starlette's send, blocked until the disconnect

        task = asyncio.create_task(consume())
        await first.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(reader_leaves())
    assert body.closed


def test_from_env_needs_the_key() -> None:
    assert OpenRouterChatAI.from_env({}) is None
    assert isinstance(OpenRouterChatAI.from_env({"OPENROUTER_KEY": "k"}), OpenRouterChatAI)
