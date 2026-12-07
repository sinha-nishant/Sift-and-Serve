"""The Gateway client's requests and its handling of the stream, against a fake HTTP transport:
no network, no spend."""

import json
from typing import Any

import anthropic
import httpx2
import pytest

from recipes_api.ai import AIBudgetReached, AIError, AIUnavailable, GatewayClient

KEY = "test-gateway-key"


def sse(*events: dict[str, Any]) -> bytes:
    return b"".join(
        f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events
    )


def streamed_answer(thinking: list[str], text: list[str], stop_reason: str = "end_turn") -> bytes:
    message: dict[str, Any] = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "anthropic/claude-haiku-5.5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 4583, "output_tokens": 1},
    }
    events: list[dict[str, Any]] = [{"type": "message_start", "message": message}]
    events.append(
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}}
    )
    events += [
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": t}}
        for t in thinking
    ]
    events.append({"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}})
    events.append({"type": "content_block_stop", "index": 0})
    events.append({"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}})
    events += [
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": t}} for t in text
    ]
    events.append({"type": "content_block_stop", "index": 1})
    events.append(
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 8255},
        }
    )
    events.append({"type": "message_stop"})
    return sse(*events)


def client(handler: Any) -> GatewayClient:
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return GatewayClient(KEY, http_client=http, max_retries=0)


def test_the_call_streams_from_the_gateway_with_the_spec_settings() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        body = streamed_answer(["Reading ", "the recipe."], ['{"title": ', '"Brownies"}'])
        return httpx2.Response(200, content=body, headers={"content-type": "text/event-stream"})

    thinking: list[str] = []
    text: list[str] = []
    result = client(handler).stream_json(
        system="sys",
        user="the recipe",
        schema={"type": "object"},
        on_thinking=thinking.append,
        on_text=text.append,
    )

    [request] = requests
    assert str(request.url) == "https://ai-gateway.vercel.sh/v1/messages"
    assert request.headers["authorization"] == f"Bearer {KEY}"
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


def test_the_stop_reason_is_passed_on_for_the_caller_to_check() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = streamed_answer([], ['{"tit'], stop_reason="max_tokens")
        return httpx2.Response(200, content=body, headers={"content-type": "text/event-stream"})

    result = client(handler).stream_json(
        system="s", user="u", schema={}, on_thinking=lambda _: None, on_text=lambda _: None
    )
    assert result.stop_reason == "max_tokens"


@pytest.mark.parametrize(
    ("status", "error"),
    [(402, AIBudgetReached), (429, AIUnavailable), (503, AIUnavailable), (400, AIError)],
)
def test_gateway_errors_become_messages_for_the_author(status: int, error: type[AIError]) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json={"type": "error", "error": {"type": "x", "message": "no"}})

    with pytest.raises(error) as raised:
        client(handler).stream_json(
            system="s", user="u", schema={}, on_thinking=lambda _: None, on_text=lambda _: None
        )
    assert KEY not in raised.value.message


def test_an_unreachable_gateway_is_ai_unavailable() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("down")

    with pytest.raises(AIUnavailable):
        client(handler).stream_json(
            system="s", user="u", schema={}, on_thinking=lambda _: None, on_text=lambda _: None
        )
