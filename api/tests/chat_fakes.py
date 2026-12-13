"""Test doubles for Recipe chat: a fake OpenRouter (HTTP, async) for the real `OpenRouterChatAI`,
whose streams record being closed, so a test can see a Reader leaving stop the call."""

import json
from collections.abc import AsyncIterator
from typing import Any

import anthropic
import httpx2

from recipes_api.chat_ai import OpenRouterChatAI

TEST_KEY = "test-openrouter-key"
CHAT_COST = 0.0042
CHAT_OUTPUT_TOKENS = 812


def sse_event(event: dict[str, Any]) -> bytes:
    return f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()


def message_start() -> dict[str, Any]:
    message: dict[str, Any] = {
        "id": "msg_chat",
        "type": "message",
        "role": "assistant",
        "model": "anthropic/claude-sonnet-5.5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 5120,
            "output_tokens": 1,
            "cache_read_input_tokens": 4800,
            "cache_creation_input_tokens": 0,
        },
    }
    return {"type": "message_start", "message": message}


def thinking_events() -> list[dict[str, Any]]:
    """Adaptive thinking with its text omitted: a block with a signature and no words."""
    return [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        {"type": "content_block_stop", "index": 0},
    ]


def text_events(texts: list[str]) -> list[dict[str, Any]]:
    return [
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        *({"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": t}} for t in texts),
    ]


def answer_events(
    texts: list[str],
    stop_reason: str = "end_turn",
    cost: float = CHAT_COST,
    output_tokens: int = CHAT_OUTPUT_TOKENS,
) -> list[dict[str, Any]]:
    """A whole streamed answer: omitted thinking, the JSON text deltas, the final usage with
    OpenRouter's cost."""
    return [
        message_start(),
        *thinking_events(),
        *text_events(texts),
        {"type": "content_block_stop", "index": 1},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": output_tokens, "cost": cost},
        },
        {"type": "message_stop"},
    ]


def error_event(error_type: str = "overloaded_error", metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"type": error_type, "message": "no"}
    if metadata is not None:
        error["metadata"] = metadata
    return {"type": "error", "error": error}


class RecordingStream(httpx2.AsyncByteStream):
    """A response body sent one SSE event at a time, recording whether it was closed and how
    many events were read."""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events
        self.sent = 0
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for event in self.events:
            self.sent += 1
            yield sse_event(event)

    async def aclose(self) -> None:
        self.closed = True


def stream_reply(events: list[dict[str, Any]]) -> httpx2.Response:
    return httpx2.Response(200, stream=RecordingStream(events), headers={"content-type": "text/event-stream"})


def answer_reply(texts: list[str], **kwargs: Any) -> httpx2.Response:
    return stream_reply(answer_events(texts, **kwargs))


def failing_stream_reply(
    texts: list[str], error_type: str = "overloaded_error", metadata: dict[str, Any] | None = None
) -> httpx2.Response:
    """A 200 stream that sends `texts` (maybe none), then an error event."""
    return stream_reply(
        [message_start(), *thinking_events(), *(text_events(texts) if texts else []), error_event(error_type, metadata)]
    )


def status_reply(
    status: int, headers: dict[str, str] | None = None, error_type: str = "x", metadata: dict[str, Any] | None = None
) -> httpx2.Response:
    error: dict[str, Any] = {"type": error_type, "message": "no"}
    if metadata is not None:
        error["metadata"] = metadata
    return httpx2.Response(status, json={"type": "error", "error": error}, headers=headers or {})


Reply = httpx2.Response | Exception


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class FakeAsyncOpenRouter:
    """OpenRouter's Messages endpoint, scripted, for the async client: each request gets the next
    reply (a response, or an exception the transport raises). `client()` is the real
    OpenRouterChatAI pointed at it; its waits go to `waits` instead of sleeping, and its clock is
    `clock`."""

    def __init__(self, replies: list[Reply]) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []
        self.clock = Clock()

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        await request.aread()
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def _sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    def client(self) -> OpenRouterChatAI:
        http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(self))
        return OpenRouterChatAI(TEST_KEY, http_client=http, sleep=self._sleep, clock=self.clock)

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]
