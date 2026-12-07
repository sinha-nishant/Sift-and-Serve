"""The AI calls, through Vercel AI Gateway's Anthropic Messages API (spec §2, §4).

`AIClient` is the seam: Processing asks it for one streamed, schema-constrained answer and gets
the thinking summary and the JSON text as they arrive. `GatewayClient` is the real one (the
`anthropic` SDK pointed at the Gateway); tests use a fake.

Every call: adaptive thinking with summarized display (so progress lines stream), low effort,
`max_tokens` ≥ 32k, a strict `output_config.format` JSON schema, no `temperature`, and the
caller checks `stop_reason`.

Failures (spec §6, Failures): timeouts, connection errors, 429 and 5xx (and the same errors
arriving mid-stream) are retried twice, after about 2 s and then 8 s, or after the Gateway's
`retry-after` when it sends one (capped at 30 s). The SDK's own retries are off, so this is the
one retry policy; `on_retry` hears about each wait (its delay) and each new attempt (0), so the
stage shows the wait and its last-progress time keeps moving. When every attempt fails:
"Couldn't reach the AI service." A 402 is never retried:
"AI budget reached for this month." Provider failover inside the Gateway is relied on.

The key (AI_GATEWAY_API_KEY) stays on the server: it is only ever given to the SDK, never
logged, and never sent to the browser.
"""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import anthropic

logger = logging.getLogger("uvicorn.error")

GATEWAY_BASE_URL = "https://ai-gateway.vercel.sh"
API_KEY_ENV = "AI_GATEWAY_API_KEY"
PROCESSING_MODEL = "anthropic/claude-haiku-5.5"
# The Revisions (spec §4.3): Opus writes Beginner (and does its web search), Sonnet Expert.
BEGINNER_MODEL = "anthropic/claude-opus-5.5"
EXPERT_MODEL = "anthropic/claude-sonnet-5.5"
MAX_TOKENS = 48_000
EFFORT: Literal["low"] = "low"
# Waits before the second and third attempts (spec §6: about 2 s, then 8 s).
RETRY_DELAYS = (2.0, 8.0)
# A longer `retry-after` is cut to this, so a stage never goes quiet for the 60 s that marks it
# stuck.
MAX_RETRY_AFTER = 30.0
# Seconds without a byte from the Gateway before the attempt counts as timed out. The stream
# sends thinking summaries every few seconds; well under the 60 s stuck-stage limit.
READ_TIMEOUT = 45.0
# Where the Author tops up or raises the Gateway's budget (the team's AI Gateway page).
GATEWAY_BILLING_URL = "https://vercel.com/d?to=%2F%5Bteam%5D%2F%7E%2Fai"
UNAVAILABLE = "Couldn't reach the AI service."
BUDGET_REACHED = "AI budget reached for this month."
# Error types the Gateway can send in the middle of a stream that are worth another attempt.
_RETRYABLE_STREAM_ERRORS = {"overloaded_error", "api_error", "rate_limit_error", "timeout_error"}
# Haiku 5.5 list prices, USD per token, for the spend estimate in the logs.
HAIKU_PRICE_IN = 0.10 / 1_000_000
HAIKU_PRICE_OUT = 0.50 / 1_000_000
# List prices (in, out) per token by model, from the Gateway's model pages.
PRICES = {
    PROCESSING_MODEL: (HAIKU_PRICE_IN, HAIKU_PRICE_OUT),
    EXPERT_MODEL: (2.0 / 1_000_000, 10.0 / 1_000_000),
    BEGINNER_MODEL: (4.0 / 1_000_000, 20.0 / 1_000_000),
}


def estimated_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    if model not in PRICES:
        logger.warning("No list price for %s: its spend is logged at Haiku's", model)
    price_in, price_out = PRICES.get(model, PRICES[PROCESSING_MODEL])
    return input_tokens * price_in + output_tokens * price_out


@dataclass(frozen=True)
class AIResult:
    """One finished call: the JSON text, why it stopped, and the tokens it used."""

    text: str
    stop_reason: str | None
    input_tokens: int
    output_tokens: int
    model: str = PROCESSING_MODEL

    @property
    def estimated_cost(self) -> float:
        return estimated_cost(self.model, self.input_tokens, self.output_tokens)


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
    ) -> AIResult:
        """Stream one answer constrained to `schema`, calling back with each thinking-summary
        and JSON text delta, and with the wait before each retry. Raises AIError."""
        ...


class _Retryable(Exception):
    """An attempt failed in a way worth retrying; `retry_after` is the Gateway's hint, if any."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__()
        self.retry_after = retry_after


def retry_after(headers: Mapping[str, str]) -> float | None:
    """The Gateway's `retry-after-ms` or `retry-after` (seconds), capped; None if it sent
    neither (or an HTTP date, which isn't worth parsing here)."""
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


def _stream_error_type(exc: anthropic.APIStatusError) -> str | None:
    body = exc.body
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        kind = body["error"].get("type")
        return kind if isinstance(kind, str) else None
    return None


def _no_retry_listener(delay: float) -> None:
    pass


class GatewayClient:
    """The real client: one model (Haiku unless named) through Vercel AI Gateway."""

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
        self._client = anthropic.Anthropic(
            api_key=api_key,
            base_url=GATEWAY_BASE_URL,
            # Off: stream_json retries, with the spec's waits and the stage told about them.
            max_retries=0,
            timeout=anthropic.Timeout(READ_TIMEOUT, connect=10.0),
            http_client=http_client,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str], model: str = PROCESSING_MODEL) -> "GatewayClient | None":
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
    ) -> AIResult:
        attempts = len(self._retry_delays) + 1
        for attempt in range(attempts):
            try:
                return self._stream_once(system, user, schema, on_thinking, on_text)
            except _Retryable as exc:
                if attempt == attempts - 1:
                    logger.warning("AI Gateway: all %d attempts failed", attempts)
                    raise AIUnavailable() from None
                delay = exc.retry_after if exc.retry_after is not None else self._retry_delays[attempt]
                logger.info("AI Gateway: attempt %d of %d failed, retrying in %.1f s", attempt + 1, attempts, delay)
                on_retry(delay)
                self._sleep(delay)
                # Again as the next attempt starts: the stage's last-progress time moves after
                # the wait too, and a run that was superseded meanwhile stops here.
                on_retry(0.0)
        raise AssertionError("unreachable")

    def _stream_once(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        on_thinking: Callable[[str], None],
        on_text: Callable[[str], None],
    ) -> AIResult:
        try:
            with self._client.messages.stream(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user}],
                thinking={"type": "adaptive", "display": "summarized"},
                output_config={
                    "effort": EFFORT,
                    "format": {"type": "json_schema", "schema": schema},
                },
            ) as stream:
                for event in stream:
                    if event.type == "content_block_delta":
                        if event.delta.type == "thinking_delta":
                            on_thinking(event.delta.thinking)
                        elif event.delta.type == "text_delta":
                            on_text(event.delta.text)
                message = stream.get_final_message()
        except anthropic.APIStatusError as exc:
            # Status and error type only: never the request (its headers hold the key).
            logger.warning(
                "AI Gateway answered %s (%s): %.300s", exc.status_code, type(exc).__name__, exc.message
            )
            if exc.status_code == 402:
                raise AIBudgetReached() from None
            if exc.status_code == 429 or exc.status_code >= 500:
                raise _Retryable(retry_after(exc.response.headers)) from None
            if exc.status_code < 400 and _stream_error_type(exc) in _RETRYABLE_STREAM_ERRORS:
                # An error event in the middle of a 200 stream (e.g. overloaded).
                raise _Retryable() from None
            raise AIError(f"The AI service refused the request ({exc.status_code}).") from None
        except anthropic.APIConnectionError as exc:  # includes timeouts
            logger.warning("AI Gateway unreachable: %s", type(exc).__name__)
            raise _Retryable() from None

        text = "".join(block.text for block in message.content if block.type == "text")
        return AIResult(
            text=text,
            stop_reason=message.stop_reason,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            model=self.model,
        )
