"""Test doubles: an AI client that replays canned answers, and a Database on one connection."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg

from recipes_api.ai import AIError, AIResult
from recipes_api.db import Database

FIXTURES = Path(__file__).parent / "fixtures"
SOURCES = {
    "brownie": "brownie.md",
    "pao-de-queijo": "pao-de-queijo.txt",
    "nankhatai": "nankhatai.md",
    "pecan-sticky-buns": "pecan-sticky-buns.md",
}


def source(name: str) -> str:
    return (FIXTURES / SOURCES[name]).read_text()


def parsed(name: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((FIXTURES / "parsed" / f"{name}.json").read_text())
    return result


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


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


class FakeAI:
    """Replays `answers` in order. Each thinking line and each 200-character JSON chunk moves
    `clock` on by `seconds_per_delta`, so progress batching runs as it would live."""

    def __init__(self, answers: list[Answer], clock: Clock | None = None, seconds_per_delta: float = 1.0) -> None:
        self.answers = list(answers)
        self.calls: list[Call] = []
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
    ) -> AIResult:
        self.calls.append(Call(system, user, schema))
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
