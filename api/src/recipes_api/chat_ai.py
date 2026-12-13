"""Recipe chat's AI call (spec-reader-chat §6.1, §10.4): one streamed, schema-constrained answer
from Sonnet through OpenRouter, asynchronous, so a Reader who leaves stops the call.

`ChatAI` is the seam: the chat routes ask it for a `ChatStream`, an async iterator of the
answer's JSON text deltas (`TextDelta`) ending in one `ChatResult`. `OpenRouterChatAI` is the real
one; tests point it at a fake OpenRouter (`tests/chat_fakes.py`).

Why async: the route's SSE generator iterates the stream inside `async with` the SDK's stream, so
when the Reader closes the tab Starlette cancels the generator, the SDK closes the OpenRouter
connection, and OpenRouter stops the Anthropic call and its billing. Never `ai.with_retries` (a
sync `time.sleep` loop) and never a sync client in a thread.

The call: `ai.EXPERT_MODEL` pinned to Anthropic (`ai.PROVIDER`), adaptive thinking with its text
omitted (nothing to show the Reader), effort `CHAT_EFFORT` (the CHAT_EFFORT env var, low unless set,
chat's own so trying another effort leaves `ai.EFFORT` and processing alone), a strict `output_config.format` schema, no
`temperature`, `max_tokens` 8,000 (the only per-call bound; a `max_tokens` stop is an error).

Retries: `ai.RETRY_DELAYS` (about 2 s, then 8 s, or OpenRouter's `retry-after`, capped at 30 s)
with `asyncio.sleep`, on a 429, a 5xx, a connection error or timeout, and a retryable error event
mid-stream (`overloaded_error`), but only until the first text delta has been yielded: after
that a retry would repeat words already shown, so a failure raises at once. Once the retries run
out a 429 is `AIRateLimited` ("The chat is busy"), anything else `AIUnavailable`.

A 402 (or a `billing_error` / `payment_required` event) is `ai.AIBudgetReached`, never retried,
and remembered for 5 minutes in this process: `resting()` is true meanwhile, so the route answers
503 at once without calling OpenRouter. Except OpenRouter's in-flight hold
(`ai.is_in_flight_budget`: a 402 whose `limit_source` is "openrouter_in_flight_budget"), which is
retried like a 429 and, once the retries run out, is `AIRateLimited`: never resting, no email.

What a call used: `ChatStream.cost` is OpenRouter's `usage.cost` from the last `message_delta`
(None until it arrives, so None for an aborted call), and `ChatStream.output_tokens` the output
tokens so far: the reported count once a `message_delta` arrives, before that an estimate from the
text received (about 4 characters a token; the omitted thinking isn't counted). Each answered
attempt is also an `ai_calls` row (`ai_usage`), with its `stop_reason`, its kind and Recipe the
scope's when `stream` was called (`chat` when it names none); an attempt that fails after it
started is one too, with `stop_reason` "error".

The key (OPENROUTER_KEY) is only ever given to the SDK, never logged.
"""

import asyncio
import logging
import math
import os
import time
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Protocol, cast, get_args

import anthropic
from anthropic.types import MessageParam, TextBlockParam

from recipes_api import ai, ai_usage
from recipes_api.ai import AIBudgetReached, AIError, AIUnavailable

logger = logging.getLogger("uvicorn.error")

CHAT_MODEL = ai.EXPERT_MODEL
CHAT_EFFORT_ENV = "CHAT_EFFORT"


def chat_effort(env: Mapping[str, str]) -> ai.Effort:
    """Every chat call's effort (turns, retries, number reviews, rewrites): `CHAT_EFFORT` in `env`,
    low when unset."""
    value = env.get(CHAT_EFFORT_ENV) or "low"
    if value in get_args(ai.Effort):
        return cast(ai.Effort, value)
    raise ValueError(f"{CHAT_EFFORT_ENV} must be one of {', '.join(get_args(ai.Effort))}, not {value!r}")


CHAT_EFFORT = chat_effort(os.environ)
# Spec-reader-chat §6.1: largest Sonnet output in the prototype runs 2,325 tokens (about 300 Sonnet
# samples); about 2x would be 5,000, left at 8,000 until production chat_calls.output_tokens
# confirm it. OpenRouter holds input plus this much output against the balance while a call runs.
MAX_TOKENS = 8_000
# How long a 402 is remembered (spec §10.4).
BUDGET_MEMORY = 5 * 60.0
BUSY = "The chat is busy. Try again in a minute."
TOO_LONG = "The reply ran too long."
# About this many characters of streamed text to an output token, for an aborted call's count.
CHARS_PER_TOKEN = 4


class AIRateLimited(AIError):
    """OpenRouter's rate limit (429) held through every retry."""

    def __init__(self) -> None:
        super().__init__(BUSY)


@dataclass(frozen=True)
class TextDelta:
    """The next piece of the answer's JSON text."""

    text: str


@dataclass(frozen=True)
class ChatResult:
    """A finished call: the JSON text, why it stopped, what it cost (OpenRouter's `usage.cost`,
    USD) and the tokens it used."""

    text: str
    stop_reason: str | None
    cost: float
    output_tokens: int
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    model: str = CHAT_MODEL


ChatEvent = TextDelta | ChatResult


class ChatStream:
    """One call: an async iterator of `TextDelta`s ending in a `ChatResult`, and what the call
    has used so far (`cost`, `output_tokens`), readable after it was abandoned or failed.

    Close it when done early (`async with`, or `aclose()`): that closes the OpenRouter
    connection. A cancelled task closes it too, through the generator's `finally`."""

    def __init__(self, events: Callable[["ChatStream"], AsyncGenerator[ChatEvent]]) -> None:
        self.cost: float | None = None
        self.output_tokens: int | None = None
        self._events = events(self)

    def __aiter__(self) -> "ChatStream":
        return self

    async def __anext__(self) -> ChatEvent:
        return await self._events.__anext__()

    async def aclose(self) -> None:
        await self._events.aclose()

    async def __aenter__(self) -> "ChatStream":
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        await self.aclose()


class ChatAI(Protocol):
    def resting(self) -> bool:
        """True while a recent 402 says the OpenRouter credits are used up (spec §10.4)."""
        ...

    def stream(
        self,
        system_blocks: Sequence[TextBlockParam],
        messages: Sequence[MessageParam],
        schema: dict[str, Any],
        max_tokens: int = MAX_TOKENS,
    ) -> ChatStream:
        """One streamed answer constrained to `schema`. Iterating raises AIBudgetReached,
        AIRateLimited, AIUnavailable or AIError (a refused request, a `max_tokens` stop)."""
        ...


def openrouter_async_sdk(
    api_key: str,
    read_timeout: float = ai.READ_TIMEOUT,
    http_client: anthropic.DefaultAsyncHttpxClient | None = None,
) -> anthropic.AsyncAnthropic:
    """`ai.openrouter_sdk`, async: the key as a bearer token, the SDK's own retries off, the same
    timeouts."""
    return anthropic.AsyncAnthropic(
        auth_token=api_key,
        base_url=ai.OPENROUTER_BASE_URL,
        max_retries=0,
        timeout=anthropic.Timeout(read_timeout, connect=10.0),
        http_client=http_client,
    )


class _Retry(Exception):
    """An attempt failed in a way worth retrying. `final` is what to raise when it can't be."""

    def __init__(self, final: AIError, retry_after: float | None = None) -> None:
        super().__init__()
        self.final = final
        self.retry_after = retry_after


class OpenRouterChatAI:
    """The real client: `ai.EXPERT_MODEL` through OpenRouter."""

    def __init__(
        self,
        api_key: str,
        model: str = CHAT_MODEL,
        http_client: anthropic.DefaultAsyncHttpxClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        retry_delays: tuple[float, ...] = ai.RETRY_DELAYS,
        effort: ai.Effort = CHAT_EFFORT,
    ) -> None:
        self.model = model
        self.effort = effort
        self._client = openrouter_async_sdk(api_key, ai.READ_TIMEOUT, http_client)
        self._sleep = sleep
        self._clock = clock
        self._retry_delays = retry_delays
        # Until when (by `clock`) a 402 is remembered.
        self.budget_reached_until: float | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "OpenRouterChatAI | None":
        key = env.get(ai.API_KEY_ENV)
        return cls(key) if key else None

    def resting(self) -> bool:
        return self.budget_reached_until is not None and self._clock() < self.budget_reached_until

    def stream(
        self,
        system_blocks: Sequence[TextBlockParam],
        messages: Sequence[MessageParam],
        schema: dict[str, Any],
        max_tokens: int = MAX_TOKENS,
    ) -> ChatStream:
        # Taken now: the stream runs after the request handler's scope has ended.
        usage_scope = ai_usage.current()
        return ChatStream(lambda call: self._with_retries(call, system_blocks, messages, schema, max_tokens, usage_scope))

    async def _with_retries(
        self,
        call: ChatStream,
        system_blocks: Sequence[TextBlockParam],
        messages: Sequence[MessageParam],
        schema: dict[str, Any],
        max_tokens: int,
        usage_scope: ai_usage.Scope,
    ) -> AsyncGenerator[ChatEvent]:
        attempts = len(self._retry_delays) + 1
        shown = False
        for n in range(attempts):
            try:
                async for event in self._attempt(call, system_blocks, messages, schema, max_tokens, usage_scope):
                    shown = shown or isinstance(event, TextDelta)
                    yield event
                return
            except _Retry as exc:
                if shown:
                    logger.warning("%s: the stream failed after its first words; not retried", self.model)
                    raise exc.final from None
                if n == attempts - 1:
                    logger.warning("%s: all %d attempts failed", self.model, attempts)
                    raise exc.final from None
                delay = exc.retry_after if exc.retry_after is not None else self._retry_delays[n]
                logger.info("%s: attempt %d of %d failed, retrying in %.1f s", self.model, n + 1, attempts, delay)
                await self._sleep(delay)

    async def _attempt(
        self,
        call: ChatStream,
        system_blocks: Sequence[TextBlockParam],
        messages: Sequence[MessageParam],
        schema: dict[str, Any],
        max_tokens: int,
        usage_scope: ai_usage.Scope,
    ) -> AsyncGenerator[ChatEvent]:
        call.cost = None
        call.output_tokens = None
        reported: int | None = None
        streamed_chars = 0
        final_usage: object = None
        seen = ai_usage.StreamUsage()
        # The call's kind is its caller's (`chat.numbers`, ...); a plain chat call when none.
        kind = "chat" if usage_scope.kind == ai_usage.UNLABELLED else None
        try:
            async with self._client.messages.stream(
                model=self.model,
                max_tokens=max_tokens,
                system=list(system_blocks),
                messages=list(messages),
                thinking={"type": "adaptive", "display": "omitted"},
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
                extra_body={"provider": ai.PROVIDER},
            ) as stream:
                async for event in stream:
                    if event.type == "message_start":
                        reported = event.message.usage.output_tokens
                        seen.started(event.message.usage)
                    elif event.type == "content_block_delta" and event.delta.type == "text_delta":
                        streamed_chars += len(event.delta.text)
                        call.output_tokens = max(reported or 0, math.ceil(streamed_chars / CHARS_PER_TOKEN))
                        yield TextDelta(event.delta.text)
                    elif event.type == "message_delta":
                        final_usage = event.usage  # OpenRouter's cost arrives here
                        seen.delta(event.usage)
                        call.output_tokens = event.usage.output_tokens
                        call.cost = ai.usage_cost(event.usage)
                message = await stream.get_final_message()
        except BaseException as exc:
            if seen.seen:  # it failed (or the Reader left) after it started: what it used so far
                ai_usage.record(
                    kind=kind,
                    scope=usage_scope,
                    model=self.model,
                    effort=self.effort,
                    max_tokens=max_tokens,
                    usage=seen.counts,
                    stop_reason=ai_usage.ERROR,
                    cost_usage=seen.cost_usage,
                )
            if isinstance(exc, anthropic.APIStatusError):
                raise self._sorted(exc) from None
            if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
                logger.warning("%s: OpenRouter unreachable: %s", self.model, type(exc).__name__)
                raise _Retry(AIUnavailable()) from None
            raise

        ai_usage.record(
            kind=kind,
            scope=usage_scope,
            model=self.model,
            effort=self.effort,
            max_tokens=max_tokens,
            usage=message.usage,
            stop_reason=message.stop_reason,
            cost_usage=final_usage,
        )
        text = "".join(block.text for block in message.content if block.type == "text")
        if message.stop_reason == "max_tokens":
            logger.warning("%s: the answer hit max_tokens (%d)", self.model, max_tokens)
            raise AIError(TOO_LONG)
        cache_read, cache_write = ai.cache_tokens(message.usage)
        yield ChatResult(
            text=text,
            stop_reason=message.stop_reason,
            cost=ai.usage_cost(final_usage) if final_usage is not None else 0.0,
            output_tokens=message.usage.output_tokens,
            input_tokens=message.usage.input_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            model=self.model,
        )

    def _sorted(self, exc: anthropic.APIStatusError) -> Exception:
        """A failed attempt, sorted: the credits (remembered), worth retrying, or refused."""
        ai.log_status_error(self.model, exc)
        if ai.is_in_flight_budget(exc):
            # OpenRouter's in-flight hold, not the credits: busy, never resting, no email.
            return _Retry(AIRateLimited(), ai.retry_after(exc.response.headers))
        if ai.is_budget_error(exc):
            self.budget_reached_until = self._clock() + BUDGET_MEMORY
            return AIBudgetReached()
        if exc.status_code == 429:
            return _Retry(AIRateLimited(), ai.retry_after(exc.response.headers))
        if exc.status_code >= 500:
            return _Retry(AIUnavailable(), ai.retry_after(exc.response.headers))
        if ai.is_retryable_stream_error(exc):
            limited = "rate_limit_error" in ai.error_types(exc)
            return _Retry(AIRateLimited() if limited else AIUnavailable())
        return AIError(f"The AI service refused the request ({exc.status_code}).")


async def collect(call: AsyncIterator[ChatEvent]) -> tuple[list[str], ChatResult | None]:
    """Every text delta of a call and its result (None if it ended without one). For tests and
    the live eval."""
    texts: list[str] = []
    result: ChatResult | None = None
    async for event in call:
        if isinstance(event, TextDelta):
            texts.append(event.text)
        else:
            result = event
    return texts, result
