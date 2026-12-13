"""Test doubles: an AI client that replays canned answers, a fake OpenRouter (HTTP) for
the real client, and a Database on one connection."""

import json
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import psycopg
import pytest
import time_machine

from recipes_api.auth import Author
from recipes_api.ai import EFFORT, MAX_TOKENS, AIError, AIResult, Effort, OpenRouterClient
from recipes_api.db import Database
from recipes_api.estimates import SYSTEM_PROMPT as ESTIMATES_PROMPT
from recipes_api.revisions import ResearchResult
from recipes_api.weight_lookups import Density, SearchFailed

FIXTURES = Path(__file__).parent / "fixtures"
SOURCES = {
    "brownie": "brownie.md",
    "pao-de-queijo": "pao-de-queijo.txt",
    "nankhatai": "nankhatai.md",
    "pecan-sticky-buns": "pecan-sticky-buns.md",
    "gajar-ka-halwa": "gajar-ka-halwa.md",
}


def source(name: str) -> str:
    return (FIXTURES / SOURCES[name]).read_text()


def parsed(name: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((FIXTURES / "parsed" / f"{name}.json").read_text())
    return result


def issue_texts(items: list[dict[str, Any]]) -> list[str]:
    """The text of each Issues panel item in a tier of the draft view."""
    return [item["text"] for item in items]


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class FrozenClock(Clock):
    """A `Clock` that also holds the real clock still with time-machine, because the `limits`
    library (rate_limit.py) reads `time.time()` and takes no clock of its own. `now` counts
    seconds from a fixed start; setting it moves time for both."""

    START = 1_767_225_600.0  # 2026-01-01 00:00 UTC

    def __init__(self, traveller: time_machine.Traveller) -> None:
        self._traveller = traveller

    @property
    def now(self) -> float:
        return time.time() - self.START

    @now.setter
    def now(self, seconds: float) -> None:
        self._traveller.move_to(self.START + seconds)


@contextmanager
def frozen_time() -> Iterator[FrozenClock]:
    """Freezes time for a test, starting the clock at 0."""
    with time_machine.travel(FrozenClock.START, tick=False) as traveller:
        yield FrozenClock(traveller)


@dataclass
class Answer:
    """One canned call: thinking lines, then the JSON (or an error to raise)."""

    text: str = ""
    stop_reason: str = "end_turn"
    thinking: list[str] = field(default_factory=lambda: ["Reading the recipe. ", "Listing the ingredients.\n"])
    error: AIError | None = None

    @classmethod
    def of(cls, recipe: dict[str, Any], **kwargs: Any) -> "Answer":
        return cls(text=json.dumps(recipe, ensure_ascii=False), **kwargs)


@dataclass
class Call:
    system: str
    user: str
    schema: dict[str, Any]
    effort: Effort = EFFORT


def no_estimates(schema: dict[str, Any]) -> Answer:
    """The estimates call's answer when the recipe gives nothing to go on."""

    def blank(field: dict[str, Any]) -> Any:
        if field.get("type") == "object":
            return {k: blank(v) for k, v in field["properties"].items()}
        if "enum" in field:
            return field["enum"][0]
        return {"string": "", "number": 0, "boolean": False}[field["type"]]

    return Answer.of(blank(schema))


class FakeAI:
    """Replays `answers` in order. Each thinking line and each 200-character JSON chunk moves
    `clock` on by `seconds_per_delta`, so progress batching runs as it would live."""

    def __init__(
        self,
        answers: list[Answer],
        clock: Clock | None = None,
        seconds_per_delta: float = 1.0,
        estimates: list[Answer] | None = None,
    ) -> None:
        self.answers = list(answers)
        # The estimates call (`estimates.py`) gets these in order, else "no estimate": tests of
        # other stages needn't script it.
        self.estimates = list(estimates or [])
        self.calls: list[Call] = []
        self.max_tokens: list[int] = []
        self.clock = clock or Clock()
        self.seconds_per_delta = seconds_per_delta
        self.on_delta: Callable[[], None] = lambda: None

    def stream_json(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        on_thinking: Callable[[str], None],
        on_text: Callable[[str], None],
        on_retry: Callable[[float], None] = lambda _: None,
        effort: Effort = EFFORT,
        max_tokens: int = MAX_TOKENS,
    ) -> AIResult:
        self.calls.append(Call(system, user, schema, effort))
        self.max_tokens.append(max_tokens)
        if system == ESTIMATES_PROMPT:
            answer = self.estimates.pop(0) if self.estimates else no_estimates(schema)
        else:
            answer = self.answers.pop(0)
        if answer.error is not None:
            raise answer.error
        for line in answer.thinking:
            self.clock.now += self.seconds_per_delta
            on_thinking(line)
            self.on_delta()
        for i in range(0, len(answer.text), 200):
            self.clock.now += self.seconds_per_delta
            on_text(answer.text[i : i + 200])
            self.on_delta()
        return AIResult(answer.text, answer.stop_reason, input_tokens=4000, output_tokens=8000)


# ---------- a fake OpenRouter, for the real OpenRouterClient ----------

TEST_KEY = "test-openrouter-key"


def sse(*events: dict[str, Any]) -> bytes:
    return b"".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events)


def _message_start() -> dict[str, Any]:
    message: dict[str, Any] = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "anthropic/claude-haiku-5.5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 4583,
            "output_tokens": 1,
            "cache_read_input_tokens": 3500,
            "cache_creation_input_tokens": 0,
        },
    }
    return {"type": "message_start", "message": message}


def _thinking_events(thinking: list[str]) -> list[dict[str, Any]]:
    return [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        *(
            {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": t}}
            for t in thinking
        ),
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        {"type": "content_block_stop", "index": 0},
    ]


def streamed_answer(thinking: list[str], text: list[str], stop_reason: str = "end_turn") -> bytes:
    """A whole streamed Messages answer: thinking summary deltas, then the text deltas."""
    events = [_message_start(), *_thinking_events(thinking)]
    events.append({"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}})
    events += [{"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": t}} for t in text]
    events.append({"type": "content_block_stop", "index": 1})
    events.append(
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            # OpenRouter adds what the call cost (USD) to the final usage.
            "usage": {"output_tokens": 8255, "cost": 0.0123},
        }
    )
    events.append({"type": "message_stop"})
    return sse(*events)


def stream_response(body: bytes) -> httpx2.Response:
    return httpx2.Response(200, content=body, headers={"content-type": "text/event-stream"})


def answer_response(text: str, thinking: list[str] | None = None, stop_reason: str = "end_turn") -> httpx2.Response:
    """A 200 stream whose JSON text arrives in 200-character chunks."""
    chunks = [text[i : i + 200] for i in range(0, len(text), 200)]
    return stream_response(streamed_answer(thinking if thinking is not None else ["Reading. "], chunks, stop_reason))


def status_response(
    status: int, headers: dict[str, str] | None = None, metadata: dict[str, Any] | None = None
) -> httpx2.Response:
    error: dict[str, Any] = {"type": "x", "message": "no"}
    if metadata is not None:
        error["metadata"] = metadata
    return httpx2.Response(status, json={"type": "error", "error": error}, headers=headers or {})


# OpenRouter's 402 `error.metadata` (https://openrouter.ai/docs/api-reference/limits): the
# in-flight hold (transient), the credits used up, and the key's own limit reached.
IN_FLIGHT = {"reason": "in_flight_budget_exhausted", "limit_source": "openrouter_in_flight_budget"}
CREDITS = {"reason": "weight_exceeds_budget", "limit_source": "openrouter_credits"}
KEY_LIMIT = {"limit_source": "openrouter_key_limit"}


def stream_error_response(
    error_type: str = "overloaded_error", metadata: dict[str, Any] | None = None
) -> httpx2.Response:
    """A 200 stream that starts thinking, then fails with an error event."""
    error: dict[str, Any] = {"type": "error", "error": {"type": error_type, "message": "Overloaded"}}
    if metadata is not None:
        error["error"]["metadata"] = metadata
    return stream_response(sse(_message_start(), *_thinking_events(["Reading the "]), error))


class _Stalls(httpx2.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield sse(_message_start(), *_thinking_events(["Reading the "]))
        raise httpx2.ReadTimeout("no byte for READ_TIMEOUT")


def stalled_stream_response() -> httpx2.Response:
    """A 200 stream that starts thinking, then goes quiet until the read times out."""
    return httpx2.Response(200, stream=_Stalls(), headers={"content-type": "text/event-stream"})


Reply = httpx2.Response | Exception


class FakeOpenRouter:
    """OpenRouter's Messages endpoint, scripted: each request gets the next reply (a
    response, or an exception the transport raises, like a timeout). `client()` is the real
    OpenRouterClient pointed at it, whose waits between attempts go to `waits` instead of sleeping."""

    def __init__(self, replies: list[Reply]) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def client(self) -> OpenRouterClient:
        http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self))
        return OpenRouterClient(TEST_KEY, http_client=http, sleep=self.waits.append)

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]


class FakeSearch:
    """The weight search: grams per cup by item (lowercase), with a made-up source page. An item
    it doesn't know fails, as a failed search does; `fail_all` fails every search."""

    def __init__(self, grams: dict[str, float] | None = None, fail_all: bool = False) -> None:
        self.grams = grams or {}
        self.fail_all = fail_all
        self.items: list[str] = []

    def grams_per_cup(self, item: str, on_retry: Callable[[float], None] = lambda _: None) -> Density:
        self.items.append(item)
        if self.fail_all or item.lower() not in self.grams:
            raise SearchFailed("no result")
        slug = item.lower().replace(" ", "-")
        return Density(self.grams[item.lower()], f"https://example.com/{slug}", f"{item}: per cup")


def chart_answer(row: str) -> Answer:
    """The chart fallback's answer: the chart row it picked."""
    return Answer(text=json.dumps({"match": row, "why": "closest"}), thinking=[])


def table_answer(row: str = "none") -> Answer:
    """The bundled tables' answer (step 1): the row it picked, or "none"."""
    return Answer(text=json.dumps({"why": "same ingredient", "match": row}), thinking=[])


class OneConnectionDatabase(Database):
    """Every `connection()` is a savepoint on the test's connection, which is rolled back at the
    end of the test. Use from one thread only."""

    def __init__(self, conn: psycopg.Connection[Any]) -> None:
        super().__init__(None)
        self.conn = conn

    @contextmanager
    def connection(self, timeout: float = 10.0) -> Iterator[psycopg.Connection[Any]]:
        with self.conn.transaction():
            yield self.conn


def brownie_revision() -> list[dict[str, Any]]:
    """The brownie's Hobbyist Method reworded so every Revision check passes (each sentence
    over 25 words split)."""
    method: list[dict[str, Any]] = json.loads(json.dumps(parsed("brownie")["method"]))
    method[2]["substeps"][1] = "Add {r9} of water to a pot or saucepan. The bowl should sit on top of it without you holding it."
    method[2]["substeps"][3] = (
        "As soon as the {r7} has melted, take the bowl off the heat. A glass bowl holds more heat than"
        " steel. Take it off {r10} earlier and keep mixing until melted."
    )
    method[2]["substeps"][4] = (
        "If oil pools on the surface, take it off the heat. The {r7} has overheated. If you have a"
        " {r12}, aim for {r11}. If you go over, take the bowl off and turn the stove down."
    )
    method[3]["text"] = (
        "While the {r6} is warm, add your {r13} to the {r6} with the {r14}. This is called blooming."
        " The {r3} brings out the {r7}. Mix to combine."
    )
    method[8]["text"] = (
        "Make sure the {r6} is room temperature, at most lukewarm. Then gradually mix in the {r24}."
        " If the {r6} is hot, the {r21} can curdle. You now have the {r6} (with the {r24}) and the {r15}."
    )
    method[9]["text"] = "Gradually fold the {r15} into the {r24}. Stop mixing as soon as faint streaks of {r17} remain."
    return method


class FakeResearch:
    """Beginner's research: canned notes, or a failure."""

    def __init__(self, notes: list[dict[str, str]] | None = None, error: Exception | None = None) -> None:
        self._notes = notes or []
        self._error = error
        self.questions: list[str] = []

    def notes(self, question: str, on_retry: Callable[[float], None] = lambda _: None) -> ResearchResult:
        self.questions.append(question)
        if self._error is not None:
            raise self._error
        return ResearchResult(self._notes, 0.1)


# ---------- Authors (spec §17) ----------


def admin_id(conn: psycopg.Connection[Any]) -> str:
    """recipes-dev's Admin, whom the `authors` migration made from its one TOTP user."""
    row = conn.execute("select user_id::text from authors where is_admin").fetchone()
    assert row is not None, "recipes-dev has no Admin: apply the authors migration"
    user_id: str = row[0]
    return user_id


def the_admin(conn: psycopg.Connection[Any]) -> Author:
    return Author(admin_id(conn), "admin@example.com", byline="Nishant Sinha", is_admin=True)


def new_author(conn: psycopg.Connection[Any], byline: str = "Test Author") -> Author:
    """A new Author (not the Admin), rolled back with the test's transaction."""
    user_id = str(uuid.uuid4())
    conn.execute("insert into authors (user_id, byline) values (%s, %s)", (user_id, byline))
    return Author(user_id, f"{user_id}@example.com", byline=byline)
