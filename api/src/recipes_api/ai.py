"""The AI calls, through Vercel AI Gateway's Anthropic Messages API (spec §2, §4).

`AIClient` is the seam: Processing asks it for one streamed, schema-constrained answer and gets
the thinking summary and the JSON text as they arrive. `GatewayClient` is the real one (the
`anthropic` SDK pointed at the Gateway); tests use a fake.

Every call: adaptive thinking with summarized display (so progress lines stream), low effort,
`max_tokens` ≥ 32k, a strict `output_config.format` JSON schema, no `temperature`, and the
caller checks `stop_reason`. The SDK retries timeouts, 429 and 5xx twice itself (exponential
backoff, honouring `retry-after`).

The key (AI_GATEWAY_API_KEY) stays on the server: it is only ever given to the SDK, never
logged, and never sent to the browser.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import anthropic

logger = logging.getLogger("uvicorn.error")

GATEWAY_BASE_URL = "https://ai-gateway.vercel.sh"
API_KEY_ENV = "AI_GATEWAY_API_KEY"
PROCESSING_MODEL = "anthropic/claude-haiku-5.5"
MAX_TOKENS = 48_000
EFFORT: Literal["low"] = "low"
# Haiku 5.5 list prices, USD per token, for the spend estimate in the logs.
HAIKU_PRICE_IN = 0.10 / 1_000_000
HAIKU_PRICE_OUT = 0.50 / 1_000_000


@dataclass(frozen=True)
class AIResult:
    """One finished call: the JSON text, why it stopped, and the tokens it used."""

    text: str
    stop_reason: str | None
    input_tokens: int
    output_tokens: int

    @property
    def estimated_cost(self) -> float:
        return self.input_tokens * HAIKU_PRICE_IN + self.output_tokens * HAIKU_PRICE_OUT


class AIError(Exception):
    """A call failed. `message` is what the Author sees, so it never holds provider details."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AIUnavailable(AIError):
    def __init__(self) -> None:
        super().__init__("Couldn't reach the AI service.")


class AIBudgetReached(AIError):
    def __init__(self) -> None:
        super().__init__("AI budget reached for this month.")


class AIClient(Protocol):
    def stream_json(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        on_thinking: Callable[[str], None],
        on_text: Callable[[str], None],
    ) -> AIResult:
        """Stream one answer constrained to `schema`, calling back with each thinking-summary
        and JSON text delta. Raises AIError."""
        ...


class GatewayClient:
    """The real client: Haiku through Vercel AI Gateway."""

    def __init__(
        self,
        api_key: str,
        model: str = PROCESSING_MODEL,
        http_client: anthropic.DefaultHttpxClient | None = None,
        max_retries: int = 2,
    ) -> None:
        self.model = model
        self._client = anthropic.Anthropic(
            api_key=api_key,
            base_url=GATEWAY_BASE_URL,
            max_retries=max_retries,
            timeout=anthropic.Timeout(300.0, connect=10.0),
            http_client=http_client,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "GatewayClient | None":
        key = env.get(API_KEY_ENV)
        return cls(key) if key else None

    def stream_json(
        self,
        *,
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
                raise AIUnavailable() from None
            raise AIError(f"The AI service refused the request ({exc.status_code}).") from None
        except anthropic.APIConnectionError as exc:  # includes timeouts
            logger.warning("AI Gateway unreachable: %s", type(exc).__name__)
            raise AIUnavailable() from None

        text = "".join(block.text for block in message.content if block.type == "text")
        return AIResult(
            text=text,
            stop_reason=message.stop_reason,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
        )
