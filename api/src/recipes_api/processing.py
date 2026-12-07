"""Processing: pasted text → a draft Recipe's Working copy (spec §4.1, §6 Phase 1).

`Processing.start` stores the pasted text as a new draft with its Processing stage `waiting`,
and hands `run` to a background thread: one task in FastAPI that keeps going when the tab
closes. `run` moves the stage to `running`, streams the call, saves the progress batches to the
stage row every 5 s, runs the parse checks (retrying once with the failures fed back), stores
the result in the normalized tables, and ends the stage `done` or `failed`.

`parse_recipe` is the AI part on its own: calls, checks and the retry, with no database.
"""

import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import psycopg

from recipes_api.ai import AIClient, AIError, AIResult
from recipes_api.db import Database
from recipes_api.parse_checks import (
    ParsedRecipe,
    check_parse,
    clean_pasted_text,
    failure_count,
    failures,
    is_storable,
    shape_errors,
)
from recipes_api.parse_prompt import RECIPE_SCHEMA, SYSTEM_PROMPT, retry_message, user_message
from recipes_api.progress import ProgressBatcher
from recipes_api.working_copy import (
    category_names,
    create_from_paste,
    pasted_text,
    save_parsed,
    stage_done,
    stage_failed,
    stage_progress,
    stage_running,
)

logger = logging.getLogger("uvicorn.error")

UNEXPECTED_ERROR = "Something went wrong while processing your recipe."
UNUSABLE_RESULT = "Processing didn't produce a recipe the app can store."


class ProcessingFailed(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AINotConfigured(Exception):
    """AI_GATEWAY_API_KEY isn't set on the server."""


@dataclass
class Attempt:
    """One call's result: the parsed Recipe (None if it couldn't be used) and its checks."""

    result: AIResult
    recipe: ParsedRecipe | None
    checks: dict[str, list[str]] = field(default_factory=dict)
    problem: str = ""

    @property
    def score(self) -> float:
        """Fewer is better; an unusable answer is the worst."""
        return float("inf") if self.recipe is None else failure_count(self.checks)


@dataclass
class ParseOutcome:
    recipe: ParsedRecipe
    failed_checks: list[str]
    calls: list[AIResult]


def _attempt(
    ai: AIClient, user: str, source: str, progress: ProgressBatcher
) -> Attempt:
    started = time.monotonic()
    try:
        result = ai.stream_json(
            system=SYSTEM_PROMPT,
            user=user,
            schema=RECIPE_SCHEMA,
            on_thinking=progress.thinking,
            on_text=progress.json,
        )
    except AIError as exc:
        raise ProcessingFailed(exc.message) from exc
    progress.flush()
    logger.info(
        "Processing call: %.0f s, %d in / %d out tokens, about $%.4f, stop_reason %s",
        time.monotonic() - started,
        result.input_tokens,
        result.output_tokens,
        result.estimated_cost,
        result.stop_reason,
    )
    if result.stop_reason != "end_turn":
        problems = {
            "max_tokens": "The AI's answer was cut off.",
            "refusal": "The AI declined to process this text.",
        }
        return Attempt(result, None, problem=problems.get(str(result.stop_reason), UNUSABLE_RESULT))
    try:
        data = json.loads(result.text)
    except json.JSONDecodeError:
        return Attempt(result, None, {"schema": ["the answer isn't valid JSON"]}, UNUSABLE_RESULT)
    if errors := shape_errors(data, RECIPE_SCHEMA):
        return Attempt(result, None, {"schema": errors[:20]}, UNUSABLE_RESULT)
    return Attempt(result, data, check_parse(data, source))


def parse_recipe(
    ai: AIClient, source: str, categories: list[str], progress: ProgressBatcher
) -> ParseOutcome:
    """Process `source`. A failed check, or an unusable answer, is retried once with what
    failed fed back; the better of the two is kept. Raises ProcessingFailed."""
    first = _attempt(ai, user_message(source, categories), source, progress)
    attempts = [first]
    if first.recipe is None or failures(first.checks):
        found = failures(first.checks) or {"answer": [first.problem]}
        logger.info("Processing checks failed, retrying once: %s", ", ".join(found))
        progress.start_attempt("Fixing what the checks found…")
        attempts.append(_attempt(ai, retry_message(source, categories, found), source, progress))
    # Keep the retry unless it is worse.
    best = attempts[-1] if attempts[-1].score <= first.score else first
    calls = [a.result for a in attempts]
    logger.info(
        "Processing spent about $%.4f in %d call(s)", sum(c.estimated_cost for c in calls), len(calls)
    )
    if best.recipe is None:
        raise ProcessingFailed(best.problem)
    if not is_storable(best.checks):
        logger.warning("Processing result can't be stored: %s", failures(best.checks))
        raise ProcessingFailed(UNUSABLE_RESULT)
    return ParseOutcome(best.recipe, sorted(failures(best.checks)), calls)


def _inline(task: Callable[[], None]) -> None:
    task()


class Processing:
    """Starts and runs Processing for pasted recipes. `submit` runs a task in the background:
    a thread pool in the app, inline in tests."""

    def __init__(
        self,
        database: Database,
        ai: AIClient | None,
        submit: Callable[[Callable[[], None]], object] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._database = database
        self._ai = ai
        self._executor: ThreadPoolExecutor | None = None
        if submit is None:
            self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="processing")
            submit = self._executor.submit
        self._submit = submit
        self._clock = clock

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)

    def start(self, text: str) -> int:
        """A new draft from the Author's text, its Processing running in the background.
        Returns the Recipe's id. Raises AINotConfigured."""
        if self._ai is None:
            raise AINotConfigured()
        with self._database.connection() as conn:
            recipe_id = create_from_paste(conn, clean_pasted_text(text))
        self._submit(lambda: self.run(recipe_id))
        return recipe_id

    def run(self, recipe_id: int) -> None:
        """The background task. Never raises: every way it ends is recorded on the stage."""
        try:
            self._run(recipe_id)
        except ProcessingFailed as exc:
            self._fail(recipe_id, exc.message)
        except Exception:
            logger.exception("Processing Recipe %s failed", recipe_id)
            self._fail(recipe_id, UNEXPECTED_ERROR)

    def _run(self, recipe_id: int) -> None:
        assert self._ai is not None
        with self._database.connection() as conn:
            stage_running(conn, recipe_id)
            source = pasted_text(conn, recipe_id)
            categories = category_names(conn)
        progress = ProgressBatcher(lambda text: self._save_progress(recipe_id, text), self._clock)
        outcome = parse_recipe(self._ai, source, categories, progress)
        with self._database.connection() as conn:
            save_parsed(conn, recipe_id, outcome.recipe)
            stage_done(conn, recipe_id, outcome.failed_checks)
        logger.info("Processing Recipe %s done", recipe_id)

    def _save_progress(self, recipe_id: int, text: str) -> None:
        try:
            with self._database.connection() as conn:
                stage_progress(conn, recipe_id, text)
        except psycopg.Error as exc:
            # A missed batch isn't worth stopping the call for; the next one tries again.
            logger.warning("Couldn't save progress: %s", type(exc).__name__)

    def _fail(self, recipe_id: int, message: str) -> None:
        try:
            with self._database.connection() as conn:
                stage_failed(conn, recipe_id, message)
        except psycopg.Error:
            logger.exception("Couldn't mark Processing of Recipe %s failed", recipe_id)
