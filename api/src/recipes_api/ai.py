"""The AI calls, through OpenRouter's Anthropic-compatible Messages API (spec §2, §4).

`AIClient` is the seam: Processing asks it for one streamed, schema-constrained answer and gets
the thinking summary and the JSON text as they arrive. `OpenRouterClient` is the real one; tests
use a fake.

Every AI call in the app (this streamed one, the weight search and Beginner's research) goes the
same way: the `anthropic` SDK pointed at `https://openrouter.ai/api` (`openrouter_sdk`), so each
request is `POST /api/v1/messages`. OpenRouter's own Python SDK has no Messages resource (only
Chat Completions and Responses), and the app relies on Messages features: adaptive thinking with
streamed summaries, and `output_config`. OpenRouter's extras go in the body: `provider` pins every
call to Anthropic with no fallback (`PROVIDER`), so prompt caching works, and the search and the
research add their web search. What a call cost is OpenRouter's `usage.cost` (USD; on a stream,
in the `message_delta`).

Prompt caching (#77): every call sends its system prompt as one block marked
`cache_control: {type: "ephemeral"}` (`cached_system`), Anthropic's explicit breakpoint, which
OpenRouter passes through. The prefix it closes (the system prompt, with the call's schema and
tools) is the same on every call of a kind, so a repeat within 5 minutes (another Recipe's
Processing, a Revision's retry or Rewrite, an attempt after a 429) reads it at a tenth of the
input price; the first one writes it at 1.25x. A table pick's schema lists the ingredient's own
USDA rows, so only the same ingredient again (a retry, "Retry" on the weight lookups) reads it. The request itself (the user
message) gets no breakpoint: it is rarely sent twice. A prefix under the model's minimum (512
tokens for the 5.5 models) simply isn't cached. What was read and written is in the usage
(`cache_read_input_tokens`, `cache_creation_input_tokens`), and `usage.cost` is the price paid.

Every call: adaptive thinking, low effort (a Processing stage may ask for more: `effort`), a strict `output_config.format` JSON schema, no
`temperature`, and the caller checks `stop_reason`. The streamed one also has summarized
thinking display (so progress lines stream) and `max_tokens` ≥ 32k, unless the caller asks for less
(the Technique pass, whose answer is short).

Failures (spec §6, Failures), one retry policy for every call (`with_retries`): timeouts,
connection errors, 429 and 5xx (and the same errors arriving mid-stream as an SSE `error` event)
are retried twice, after about 2 s and then 8 s, or after OpenRouter's `retry-after` when it
sends one (capped at 30 s). The SDK's own retries are off; `on_retry` hears about each wait (its
delay) and each new attempt (0), so the stage shows the wait and its last-progress time keeps
moving. When every attempt fails: "Couldn't reach the AI service." A 402 (or a `billing_error`
mid-stream) means the OpenRouter credits are used up: never retried, and the stage says so, with
a link to OpenRouter's credits page. Except OpenRouter's in-flight hold (`is_in_flight_budget`):
it holds each running request's estimated cost (input plus up to `max_tokens`) against the
balance, and a request that doesn't fit beside the ones already running gets a 402 whose
`error.metadata.limit_source` is "openrouter_in_flight_budget", even with credits left. That one
is transient: retried like a 429 (after its `retry-after`), and when it persists it is the AI
service unavailable, never "out of credits" (no credits link, no Admin email).

The key (OPENROUTER_KEY) stays on the server: it is only ever given to the SDK, never logged, and
never sent to the browser.

What each call used (its tokens, `stop_reason` and cost, never its prompt or answer) is recorded
where every call ends, `_stream_once` and `create_json`, as an `ai_calls` row (`ai_usage`), and
by a stream that fails after it started, with `stop_reason` "error".
"""

import json
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypeVar
from urllib.parse import urlsplit

import anthropic
from anthropic.types import CacheControlEphemeralParam, TextBlockParam

from recipes_api import ai_usage

logger = logging.getLogger("uvicorn.error")

OPENROUTER_BASE_URL = "https://openrouter.ai/api"
API_KEY_ENV = "OPENROUTER_KEY"
# Every call runs on Anthropic itself, never another host of the model, where the system prompt
# is cached (`cached_system`).
PROVIDER: dict[str, Any] = {"order": ["anthropic"], "allow_fallbacks": False}
PROCESSING_MODEL = "anthropic/claude-haiku-5.5"
# The Revisions (spec §4.3): Opus writes Beginner (and does its web search), Sonnet Expert.
BEGINNER_MODEL = "anthropic/claude-opus-5.5"
EXPERT_MODEL = "anthropic/claude-sonnet-5.5"
# Left as is, pending evidence: `ai_calls` now records every call's output tokens and stop_reason
# (`ai_usage`; spec §4 has the query for the largest per kind). The longest fixture's
# JSON alone (pecan sticky buns) is about 6k tokens before thinking, and higher-effort stages think
# more. OpenRouter holds input plus this much output against the balance while a call runs.
MAX_TOKENS = 48_000
Effort = Literal["low", "medium", "high"]
EFFORT: Effort = "low"
# Waits before the second and third attempts (spec §6: about 2 s, then 8 s).
RETRY_DELAYS = (2.0, 8.0)
# A longer `retry-after` is cut to this, so a stage never goes quiet for the 60 s that marks it
# stuck.
MAX_RETRY_AFTER = 30.0
# Seconds without a byte from OpenRouter before the attempt counts as timed out. The stream sends
# thinking summaries every few seconds; well under the 60 s stuck-stage limit.
READ_TIMEOUT = 45.0
# Where the Author adds OpenRouter credits.
CREDITS_URL = "https://openrouter.ai/credits"
UNAVAILABLE = "Couldn't reach the AI service."
BUDGET_REACHED = "Out of AI credits: add credits on OpenRouter."
# Error types OpenRouter can send in the middle of a stream that are worth another attempt
# (Anthropic's names, which OpenRouter maps its own to).
_RETRYABLE_STREAM_ERRORS = {"overloaded_error", "api_error", "rate_limit_error", "timeout_error"}
# Running out of credits: Anthropic's name for it, and OpenRouter's own `error_type`.
_BILLING_ERRORS = {"billing_error", "payment_required"}
# OpenRouter's in-flight hold (a 402's `error.metadata`): the running requests' held cost leaves
# no room for this one yet. Its other `limit_source`s ("openrouter_credits",
# "openrouter_key_limit") are the credits really used up.
IN_FLIGHT_LIMIT_SOURCE = "openrouter_in_flight_budget"
IN_FLIGHT_REASON = "in_flight_budget_exhausted"

T = TypeVar("T")

# Anthropic's prompt-cache breakpoint, with its default 5-minute lifetime.
CACHE_CONTROL: CacheControlEphemeralParam = {"type": "ephemeral"}


def cached_system(system: str) -> list[TextBlockParam]:
    """The system prompt as Messages `system` blocks, ending in a prompt-cache breakpoint."""
    return [{"type": "text", "text": system, "cache_control": CACHE_CONTROL}]


def cache_tokens(usage: object) -> tuple[int, int]:
    """The input tokens a call read from the prompt cache and wrote to it, from a usage object or
    dict (0 for what it didn't report)."""

    def field(name: str) -> int:
        value = usage.get(name) if isinstance(usage, Mapping) else getattr(usage, name, None)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    return field("cache_read_input_tokens"), field("cache_creation_input_tokens")


def usage_cost(usage: object) -> float:
    """OpenRouter's `usage.cost` (USD) from a usage object or dict; 0 if it sent none."""
    cost = usage.get("cost") if isinstance(usage, Mapping) else getattr(usage, "cost", None)
    if isinstance(cost, (int, float)) and not isinstance(cost, bool):
        return float(cost)
    logger.warning("OpenRouter reported no cost for a call")
    return 0.0


def answer_json(message: Mapping[str, Any]) -> Any:
    """The JSON a non-streamed Messages answer ends with: its last non-empty text block, from the
    first `{` to the last `}` (so a sentence the model wrote before the search, or around the
    JSON, doesn't spoil it). Raises ValueError if there is none."""
    blocks = [b for b in message.get("content") or [] if isinstance(b, dict) and b.get("type") == "text"]
    texts = [b["text"] for b in blocks if isinstance(b.get("text"), str) and b["text"].strip()]
    if not texts:
        raise ValueError("no text")
    text = texts[-1]
    return json.loads(text[text.index("{") : text.rindex("}") + 1])


def page_key(url: str) -> str:
    """A page's URL for comparing citations with search results: no scheme, fragment or trailing
    slash, the host in lower case."""
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/")
    return f"{parts.netloc.lower()}{path}" + (f"?{parts.query}" if parts.query else "")


def search_result_urls(message: Mapping[str, Any]) -> set[str]:
    """The pages a web search on OpenRouter returned, from a Messages answer: its
    `openrouter:web_search` server tool hands them back as `web_search_result_location`
    citations on a text block, after a `server_tool_use` block (Anthropic's
    `web_search_tool_result` blocks are read too, should they appear)."""
    urls: set[str] = set()
    for block in message.get("content") or []:
        if not isinstance(block, dict):
            continue
        found = [*(block.get("citations") or [])]
        if block.get("type") == "web_search_tool_result" and isinstance(block.get("content"), list):
            found += block["content"]
        urls |= {c["url"] for c in found if isinstance(c, dict) and isinstance(c.get("url"), str)}
    return urls


@dataclass(frozen=True)
class AIResult:
    """One finished call: the JSON text, why it stopped, the tokens it used (of the input, those
    read from and written to the prompt cache too), and what it cost (OpenRouter's `usage.cost`,
    USD)."""

    text: str
    stop_reason: str | None
    input_tokens: int
    output_tokens: int
    model: str = PROCESSING_MODEL
    cost: float = 0.0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class AIError(Exception):
    """A call failed. `message` is what the Author sees, so it never holds provider details."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AIUnavailable(AIError):
    def __init__(self) -> None:
        super().__init__(UNAVAILABLE)


class AIBudgetReached(AIError):
    def __init__(self) -> None:
        super().__init__(BUDGET_REACHED)


class AIClient(Protocol):
    def stream_json(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        on_thinking: Callable[[str], None],
        on_text: Callable[[str], None],
        on_retry: Callable[[float], None] = ...,
        effort: Effort = ...,
        max_tokens: int = ...,
    ) -> AIResult:
        """Stream one answer constrained to `schema`, calling back with each thinking-summary
        and JSON text delta, and with the wait before each retry. `effort` defaults to EFFORT,
        `max_tokens` to MAX_TOKENS. Raises AIError."""
        ...


class _Retryable(Exception):
    """An attempt failed in a way worth retrying; `retry_after` is OpenRouter's hint, if any."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__()
        self.retry_after = retry_after


def retry_after(headers: Mapping[str, str]) -> float | None:
    """OpenRouter's `retry-after-ms` or `retry-after` (seconds), capped; None if it sent neither
    (or an HTTP date, which isn't worth parsing here)."""
    for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        value = headers.get(name)
        if value is None:
            continue
        try:
            seconds = float(value) * scale
        except ValueError:
            continue
        if seconds >= 0:
            return min(seconds, MAX_RETRY_AFTER)
    return None


def error_types(exc: anthropic.APIStatusError) -> set[str]:
    """The error's Anthropic `type` and OpenRouter's canonical `error_type`, as sent."""
    body = exc.body
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        error = body["error"]
        return {v for v in (error.get("type"), error.get("error_type")) if isinstance(v, str)}
    return set()


def error_metadata(exc: anthropic.APIStatusError) -> Mapping[str, Any]:
    """OpenRouter's `error.metadata` (e.g. `limit_source`, `reason`, `provider_code`), or empty
    when the body has none or isn't the usual shape."""
    body = exc.body
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        metadata = body["error"].get("metadata")
        if isinstance(metadata, dict):
            return metadata
    return {}


def is_in_flight_budget(exc: anthropic.APIStatusError) -> bool:
    """Whether a failure is OpenRouter's in-flight hold, not the credits: a 402 (or an error event
    mid-stream) whose `error.metadata.limit_source` is "openrouter_in_flight_budget", or, with no
    `limit_source`, whose `reason` is "in_flight_budget_exhausted". Transient: worth retrying."""
    if exc.status_code != 402 and exc.status_code >= 400:
        return False
    metadata = error_metadata(exc)
    source = metadata.get("limit_source")
    if isinstance(source, str):
        return source == IN_FLIGHT_LIMIT_SOURCE
    return metadata.get("reason") == IN_FLIGHT_REASON


def is_budget_error(exc: anthropic.APIStatusError) -> bool:
    """Whether a failure means the OpenRouter credits are used up: a 402, or a `billing_error` /
    `payment_required` (also mid-stream), but not the in-flight hold (`is_in_flight_budget`).
    Shared by `with_retries` and Recipe chat's async path."""
    if is_in_flight_budget(exc):
        return False
    return exc.status_code == 402 or bool(error_types(exc) & _BILLING_ERRORS)


def is_retryable_stream_error(exc: anthropic.APIStatusError) -> bool:
    """Whether an error event in the middle of a 200 stream (e.g. `overloaded_error`) is worth
    another attempt."""
    return exc.status_code < 400 and bool(error_types(exc) & _RETRYABLE_STREAM_ERRORS)


# What `log_status_error` reports from `error.metadata`, when sent: who set the limit (OpenRouter's
# credits, the key's limit, the in-flight hold) and why, and the upstream provider's own code.
_LOGGED_METADATA = ("limit_source", "reason", "provider_code", "error_type")


def log_status_error(label: str, exc: anthropic.APIStatusError) -> None:
    """Logs a failed call: status, error types, `error.metadata`'s `limit_source`, `reason` and
    `provider_code`, and whether the response had OpenRouter's own `X-RateLimit-*` headers (so a
    429 or 402 shows who sent it). Never the request (its headers hold the key), and of the
    response's headers only whether those were there."""
    metadata = error_metadata(exc)
    details = [f"{name}={str(metadata[name])[:100]}" for name in _LOGGED_METADATA if metadata.get(name) is not None]
    rate_limit_headers = any(name.lower().startswith("x-ratelimit-") for name in exc.response.headers)
    logger.warning(
        "%s: OpenRouter answered %s %s %s x-ratelimit-headers=%s: %.300s",
        label,
        exc.status_code,
        sorted(error_types(exc)),
        " ".join(details) or "no-metadata",
        "yes" if rate_limit_headers else "no",
        exc.message,
    )


def _no_retry_listener(delay: float) -> None:
    pass


def openrouter_sdk(
    api_key: str,
    read_timeout: float = READ_TIMEOUT,
    http_client: anthropic.DefaultHttpxClient | None = None,
) -> anthropic.Anthropic:
    """The `anthropic` SDK pointed at OpenRouter: the key as a bearer token (an explicit
    credential, so no ANTHROPIC_* variable is read), and the SDK's own retries off."""
    return anthropic.Anthropic(
        auth_token=api_key,
        base_url=OPENROUTER_BASE_URL,
        max_retries=0,
        timeout=anthropic.Timeout(read_timeout, connect=10.0),
        http_client=http_client,
    )


def create_json(client: anthropic.Anthropic, **params: Any) -> dict[str, Any]:
    """One non-streamed Messages call, its answer as OpenRouter sent it (JSON): read raw, not as
    the SDK's types, which don't know OpenRouter's server tools. Errors raise as the SDK raises
    them; an answer that isn't a JSON object raises AIError."""
    response = client.messages.with_raw_response.create(**params)
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise AIError("The AI's answer couldn't be read.")
    _record_json_usage(params, body)
    return body


def _record_json_usage(params: Mapping[str, Any], body: Mapping[str, Any]) -> None:
    """`create_json`'s `ai_calls` row. Never raises: an odd parameter or answer is logged."""
    try:
        output_config = params.get("output_config")
        stop_reason = body.get("stop_reason")
        ai_usage.record(
            model=str(params.get("model")),
            effort=output_config.get("effort") if isinstance(output_config, dict) else None,
            max_tokens=int(params.get("max_tokens") or 0),
            usage=body.get("usage"),
            stop_reason=stop_reason if isinstance(stop_reason, str) else None,
        )
    except Exception as exc:
        logger.warning("Couldn't record an AI call's usage: %s", type(exc).__name__)


def _attempt_once(attempt: Callable[[], T], label: str) -> T:
    """One attempt, with its failure sorted: the credits, worth retrying, or refused."""
    try:
        return attempt()
    except anthropic.APIStatusError as exc:
        log_status_error(label, exc)
        if is_in_flight_budget(exc):
            # OpenRouter's in-flight hold, not the credits: wait as it says, then try again.
            raise _Retryable(retry_after(exc.response.headers)) from None
        if is_budget_error(exc):
            raise AIBudgetReached() from None
        if exc.status_code == 429 or exc.status_code >= 500:
            raise _Retryable(retry_after(exc.response.headers)) from None
        if is_retryable_stream_error(exc):
            # An error event in the middle of a 200 stream (e.g. overloaded).
            raise _Retryable() from None
        raise AIError(f"The AI service refused the request ({exc.status_code}).") from None
    except anthropic.APIConnectionError as exc:  # includes timeouts
        logger.warning("%s: OpenRouter unreachable: %s", label, type(exc).__name__)
        raise _Retryable() from None


def with_retries(
    attempt: Callable[[], T],
    *,
    label: str,
    on_retry: Callable[[float], None] = _no_retry_listener,
    sleep: Callable[[float], None] = time.sleep,
    retry_delays: tuple[float, ...] = RETRY_DELAYS,
) -> T:
    """Runs `attempt` (one SDK call) with spec §6's retries. Raises AIBudgetReached, AIUnavailable
    when every attempt failed, or AIError when the request was refused."""
    attempts = len(retry_delays) + 1
    for n in range(attempts):
        try:
            return _attempt_once(attempt, label)
        except _Retryable as exc:
            if n == attempts - 1:
                logger.warning("%s: all %d attempts failed", label, attempts)
                raise AIUnavailable() from None
            delay = exc.retry_after if exc.retry_after is not None else retry_delays[n]
            logger.info("%s: attempt %d of %d failed, retrying in %.1f s", label, n + 1, attempts, delay)
            on_retry(delay)
            sleep(delay)
            # Again as the next attempt starts: the stage's last-progress time moves after the
            # wait too, and a run that was superseded meanwhile stops here.
            on_retry(0.0)
    raise AssertionError("unreachable")


class OpenRouterClient:
    """The real client: one model (Haiku unless named) through OpenRouter."""

    def __init__(
        self,
        api_key: str,
        model: str = PROCESSING_MODEL,
        http_client: anthropic.DefaultHttpxClient | None = None,
        sleep: Callable[[float], None] = time.sleep,
        retry_delays: tuple[float, ...] = RETRY_DELAYS,
    ) -> None:
        self.model = model
        self._sleep = sleep
        self._retry_delays = retry_delays
        self._client = openrouter_sdk(api_key, READ_TIMEOUT, http_client)

    @classmethod
    def from_env(cls, env: Mapping[str, str], model: str = PROCESSING_MODEL) -> "OpenRouterClient | None":
        key = env.get(API_KEY_ENV)
        return cls(key, model) if key else None

    def stream_json(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        on_thinking: Callable[[str], None],
        on_text: Callable[[str], None],
        on_retry: Callable[[float], None] = _no_retry_listener,
        effort: Effort = EFFORT,
        max_tokens: int = MAX_TOKENS,
    ) -> AIResult:
        return with_retries(
            lambda: self._stream_once(system, user, schema, on_thinking, on_text, effort, max_tokens),
            label=self.model,
            on_retry=on_retry,
            sleep=self._sleep,
            retry_delays=self._retry_delays,
        )

    def _stream_once(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        on_thinking: Callable[[str], None],
        on_text: Callable[[str], None],
        effort: Effort = EFFORT,
        max_tokens: int = MAX_TOKENS,
    ) -> AIResult:
        final_usage: object = None
        seen = ai_usage.StreamUsage()
        try:
            with self._client.messages.stream(
                model=self.model,
                max_tokens=max_tokens,
                system=cached_system(system),
                messages=[{"role": "user", "content": user}],
                thinking={"type": "adaptive", "display": "summarized"},
                output_config={
                    "effort": effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
                extra_body={"provider": PROVIDER},
            ) as stream:
                for event in stream:
                    if event.type == "content_block_delta":
                        if event.delta.type == "thinking_delta":
                            on_thinking(event.delta.thinking)
                        elif event.delta.type == "text_delta":
                            on_text(event.delta.text)
                    elif event.type == "message_start":
                        seen.started(event.message.usage)
                    elif event.type == "message_delta":
                        final_usage = event.usage  # OpenRouter's cost arrives here
                        seen.delta(event.usage)
                message = stream.get_final_message()
        except BaseException:
            if seen.seen:  # it failed after it started: what it used so far
                ai_usage.record(
                    model=self.model,
                    effort=effort,
                    max_tokens=max_tokens,
                    usage=seen.counts,
                    stop_reason=ai_usage.ERROR,
                    cost_usage=seen.cost_usage,
                )
            raise
        ai_usage.record(
            model=self.model,
            effort=effort,
            max_tokens=max_tokens,
            usage=message.usage,
            stop_reason=message.stop_reason,
            cost_usage=final_usage,
        )

        text = "".join(block.text for block in message.content if block.type == "text")
        cache_read, cache_write = cache_tokens(message.usage)
        if cache_read or cache_write:
            logger.info("%s prompt cache: %d tokens read, %d written", self.model, cache_read, cache_write)
        return AIResult(
            text=text,
            stop_reason=message.stop_reason,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            model=self.model,
            cost=usage_cost(final_usage),
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
        )
