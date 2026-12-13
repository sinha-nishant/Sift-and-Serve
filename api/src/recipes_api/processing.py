"""Processing: pasted text → a draft Recipe's Working copy (spec §4.1, §6 Phase 1).

`Processing.start` stores the pasted text as a new draft with its Processing stage `waiting`,
and hands `run` to a background thread: one task in FastAPI that keeps going when the tab
closes. `run` moves the stage to `running`, streams the call, saves the progress batches to the
stage row every 5 s, runs the parse checks (retrying once with the failures fed back), stores
the result in the normalized tables, and ends the stage `done` or `failed`. Then, in the same
task, the weight lookups stage (`weight_lookups.py`) adds missing weights and volumes; its
failure never undoes Processing's result.

Failures (spec §6): the AI client retries passing failures itself; what is left fails the stage
with a message for the Author, and `retry` puts a failed stage back to waiting and runs it again
(the Working copy keeps the pasted text, so nothing finished is lost). A run that was marked
stuck or interrupted meanwhile is superseded: its later writes are refused (`Superseded`), so it
stops at its next save and can't overwrite a newer run. `interrupt_unfinished` runs at startup.

`parse_recipe` is the AI part on its own: calls, checks and the retry, with no database. With
PROCESSING_PIPELINE=split, `parse_split.parse_recipe_split` does that part in stages instead.
"""

import json
import logging
import os
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

import psycopg
from typing import Any

from recipes_api import ai_usage
from recipes_api.ai import AIBudgetReached, AIClient, AIError, AIResult
from recipes_api.db import Database
from recipes_api.estimates import estimate_missing
from recipes_api.parse_checks import (
    ParsedRecipe,
    check_parse,
    clean_pasted_text,
    failure_count,
    failures,
    is_storable,
    shape_errors,
)
from recipes_api.parse_cleanup import clean_parsed
from recipes_api.parse_prompt import RECIPE_SCHEMA, SYSTEM_PROMPT, retry_message, user_message
from recipes_api.parse_split import STOP_PROBLEMS, StageFailed, parse_recipe_split
from recipes_api.parse_split import UNUSABLE_RESULT as UNUSABLE_RESULT
from recipes_api.progress import ProgressBatcher
from recipes_api.scales import recompute_scales
from recipes_api.weight_lookups import WeightSearch, lookup_weights
from recipes_api.working_copy import (
    Conn,
    PROCESSING,
    Superseded,
    WEIGHT_LOOKUPS,
    add_looked_up_measure,
    category_names,
    create_from_paste,
    interrupt_unfinished_stages,
    load_parsed,
    pasted_text,
    save_parsed,
    stage_done,
    stage_failed,
    stage_progress,
    stage_queue,
    stage_retry,
    stage_running,
)

logger = logging.getLogger("uvicorn.error")

UNEXPECTED_ERROR = "Something went wrong while processing your recipe."
LOOKUPS_FAILED = "The weight lookups stopped. Your processed recipe is kept."


class ProcessingFailed(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AINotConfigured(Exception):
    """OPENROUTER_KEY isn't set on the server."""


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
        with ai_usage.scope(kind="processing.parse"):
            result = ai.stream_json(
                system=SYSTEM_PROMPT,
                user=user,
                schema=RECIPE_SCHEMA,
                on_thinking=progress.thinking,
                on_text=progress.json,
                on_retry=progress.retrying,
            )
    except AIError as exc:
        raise ProcessingFailed(exc.message) from exc
    progress.flush()
    logger.info(
        "Processing call: %.0f s, %d in / %d out tokens, about $%.4f, stop_reason %s",
        time.monotonic() - started,
        result.input_tokens,
        result.output_tokens,
        result.cost,
        result.stop_reason,
    )
    if result.stop_reason != "end_turn":
        return Attempt(result, None, problem=STOP_PROBLEMS.get(str(result.stop_reason), UNUSABLE_RESULT))
    try:
        data = json.loads(result.text)
    except json.JSONDecodeError:
        return Attempt(result, None, {"schema": ["the answer isn't valid JSON"]}, UNUSABLE_RESULT)
    if errors := shape_errors(data, RECIPE_SCHEMA):
        return Attempt(result, None, {"schema": errors[:20]}, UNUSABLE_RESULT)
    data = clean_parsed(data)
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
        try:
            attempts.append(_attempt(ai, retry_message(source, categories, found), source, progress))
        except ProcessingFailed as exc:
            # The AI failed on the retry: a first answer that can be stored is kept.
            if first.recipe is None or not is_storable(first.checks):
                raise
            logger.warning("Processing retry failed (%s); keeping the first answer", exc.message)
    # Keep the retry unless it is worse.
    best = attempts[-1] if attempts[-1].score <= first.score else first
    calls = [a.result for a in attempts]
    logger.info(
        "Processing spent about $%.4f in %d call(s)", sum(c.cost for c in calls), len(calls)
    )
    if best.recipe is None:
        raise ProcessingFailed(best.problem)
    if not is_storable(best.checks):
        logger.warning("Processing result can't be stored: %s", failures(best.checks))
        raise ProcessingFailed(UNUSABLE_RESULT)
    return ParseOutcome(best.recipe, sorted(failures(best.checks)), calls)


PIPELINE_ENV = "PROCESSING_PIPELINE"
PIPELINES = ("single", "split")


def pipeline_from_env(env: Mapping[str, str]) -> str:
    """PROCESSING_PIPELINE: "split" for Processing in stages, else (and by default) one call."""
    value = env.get(PIPELINE_ENV, "single").strip().lower() or "single"
    if value not in PIPELINES:
        logger.warning("Unknown %s %r: Processing runs as one call", PIPELINE_ENV, value)
        return "single"
    return value


def parse_with(
    pipeline: str, ai: AIClient, source: str, categories: list[str], progress: ProgressBatcher
) -> ParseOutcome:
    """Process `source` with the chosen pipeline, then estimate what it leaves blank (the
    yield, the times, the Base pan's size). Raises ProcessingFailed."""
    if pipeline != "split":
        outcome = parse_recipe(ai, source, categories, progress)
    else:
        try:
            split = parse_recipe_split(ai, source, categories, progress)
        except StageFailed as exc:
            raise ProcessingFailed(exc.message) from exc
        outcome = ParseOutcome(split.recipe, split.failed_checks, split.calls)
    return with_estimates(ai, source, outcome, progress)


def with_estimates(ai: AIClient, source: str, outcome: ParseOutcome, progress: ProgressBatcher) -> ParseOutcome:
    recipe, calls = estimate_missing(ai, source, outcome.recipe, progress)
    return ParseOutcome(recipe, outcome.failed_checks, [*outcome.calls, *calls])


def _inline(task: Callable[[], None]) -> None:
    task()


def out_of_credits(exc: BaseException) -> bool:
    """Whether `exc` is OpenRouter's 402 (`AIBudgetReached`), or wraps one: Processing and the
    Revisions raise their own failures `from` the AI's error."""
    seen: BaseException | None = exc
    for _ in range(10):
        if seen is None:
            return False
        if isinstance(seen, AIBudgetReached):
            return True
        if seen.__cause__ is not None:
            seen = seen.__cause__
        else:
            seen = None if seen.__suppress_context__ else seen.__context__
    return False


class Processing:
    """Starts and runs Processing for pasted recipes. `submit` runs a task in the background:
    a thread pool in the app, inline in tests."""

    def __init__(
        self,
        database: Database,
        ai: AIClient | None,
        search: WeightSearch | None = None,
        submit: Callable[[Callable[[], None]], object] | None = None,
        clock: Callable[[], float] = time.monotonic,
        pipeline: str | None = None,
    ) -> None:
        self._database = database
        self._pipeline = pipeline_from_env(os.environ) if pipeline is None else pipeline
        self._ai = ai
        self._search = search
        self._executor: ThreadPoolExecutor | None = None
        if submit is None:
            self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="processing")
            submit = self._executor.submit
        self._submit = submit
        self._clock = clock
        # Called when a stage fails because OpenRouter is out of credits (notify.py's email to
        # the Admin, wired in main.py).
        self.on_out_of_credits: Callable[[], None] = lambda: None

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)

    def start(self, text: str, author_id: str, then: Callable[[Conn, int], object] | None = None) -> int:
        """A new draft of `author_id`'s from their text, its Processing running in the
        background. Returns the Recipe's id. `then` runs with the new id in the same
        transaction (using a Processing run), so if it raises nothing is made. Raises
        AINotConfigured and whatever `then` raises."""
        if self._ai is None:
            raise AINotConfigured()
        with self._database.connection() as conn:
            recipe_id = create_from_paste(conn, clean_pasted_text(text), author_id)
            if then is not None:
                then(conn, recipe_id)
        self._submit(lambda: self.run(recipe_id))
        return recipe_id

    def reprocess(self, recipe_id: int, text: str, before: Callable[[Conn], object] | None = None) -> bool:
        """"Paste" on a Recipe's Working copy (spec §7 Editing): the new text replaces the
        pasted text and Processing runs again from it, in the background, replacing the
        Working copy's content (the scale overrides, the photo and the slug are kept). False,
        changing nothing, while any of its stages is waiting or running. `before` runs first
        in the same transaction (making a published Recipe's pending changes), so a refusal
        leaves nothing behind. Raises AINotConfigured, LookupError when it has no Working copy,
        and whatever `before` raises."""
        if self._ai is None:
            raise AINotConfigured()
        with self._database.connection() as conn:
            conn.execute("select 1 from recipes where id = %s for update", (recipe_id,))
            busy = conn.execute(
                "select 1 from publishing_stages where recipe_id = %s and state in ('waiting', 'running')",
                (recipe_id,),
            ).fetchone()
            if busy is not None:
                return False
            if before is not None:
                before(conn)
            updated = conn.execute(
                "update recipe_contents set pasted_text = %s, updated_at = clock_timestamp()"
                " where recipe_id = %s and role = 'working_copy'",
                (clean_pasted_text(text), recipe_id),
            )
            if updated.rowcount == 0:
                raise LookupError(f"Recipe {recipe_id} has no Working copy")
            stage_queue(conn, recipe_id, PROCESSING)
        self._submit(lambda: self.run(recipe_id))
        return True

    def retry(self, recipe_id: int, before: Callable[[Any, int], None] | None = None) -> bool:
        """Retry a failed Processing stage in the background. False if it isn't failed.
        `before` runs in the same transaction once the stage is set to run again (the Processing
        allowance, spec §17): if it raises, nothing changes. Raises AINotConfigured."""
        if self._ai is None:
            raise AINotConfigured()
        with self._database.connection() as conn:
            if not stage_retry(conn, recipe_id, PROCESSING):
                return False
            if before is not None:
                before(conn, recipe_id)
        self._submit(lambda: self.run(recipe_id))
        return True

    def interrupt_unfinished(self) -> None:
        """At startup: no stage of an earlier process is still running, so mark them all
        interrupted (spec §6). A database that doesn't answer is logged, not fatal: the stuck
        check catches those stages later."""
        try:
            with self._database.connection(timeout=5.0) as conn:
                count = interrupt_unfinished_stages(conn)
        except psycopg.Error as exc:
            logger.warning("Couldn't mark unfinished Publishing stages interrupted: %s", type(exc).__name__)
            return
        if count:
            logger.info("Marked %d unfinished Publishing stage(s) interrupted", count)

    def run(self, recipe_id: int) -> None:
        """The background task. Never raises: every way it ends is recorded on the stage. Once
        Processing is done, the weight lookups run (`run_lookups`)."""
        with ai_usage.scope(recipe_id=recipe_id):
            self._run(recipe_id)

    def _run(self, recipe_id: int) -> None:
        run: datetime | None = None
        try:
            # Its own transaction, so a failure reading the paste fails a stage that is running
            # (and so offers Retry), rather than one rolled back to waiting.
            with self._database.connection() as conn:
                run = stage_running(conn, recipe_id)
            with self._database.connection() as conn:
                source = pasted_text(conn, recipe_id)
                categories = category_names(conn)
            self._process(recipe_id, run, source, categories)
        except Superseded:
            logger.info("Processing Recipe %s stopped: the stage was marked failed or retried", recipe_id)
        except ProcessingFailed as exc:
            self._fail(recipe_id, run, exc.message)
            self._tell_if_out_of_credits(exc)
            return
        except Exception as exc:
            logger.exception("Processing Recipe %s failed", recipe_id)
            self._fail(recipe_id, run, UNEXPECTED_ERROR)
            self._tell_if_out_of_credits(exc)
            return
        self.run_lookups(recipe_id)

    def _tell_if_out_of_credits(self, exc: BaseException) -> None:
        if not out_of_credits(exc):
            return
        try:
            self.on_out_of_credits()
        except Exception:
            logger.exception("Out-of-credits hook failed")

    def retry_lookups(self, recipe_id: int) -> bool:
        """Retry a failed weight lookups stage in the background. False if it isn't failed.
        Raises AINotConfigured."""
        if self._ai is None:
            raise AINotConfigured()
        with self._database.connection() as conn:
            if not stage_retry(conn, recipe_id, WEIGHT_LOOKUPS):
                return False
        self._submit(lambda: self.run_lookups(recipe_id))
        return True

    def run_lookups(self, recipe_id: int) -> None:
        """The weight lookups stage, queued when Processing finished. Never raises; a failure
        ends only this stage `failed`, and the Working copy keeps Processing's result and every
        amount already found."""
        with ai_usage.scope(recipe_id=recipe_id):
            self._run_lookups(recipe_id)

    def _run_lookups(self, recipe_id: int) -> None:
        run: datetime | None = None
        try:
            with self._database.connection() as conn:
                run = stage_running(conn, recipe_id, WEIGHT_LOOKUPS)
            self._look_up(recipe_id, run)
        except Superseded:
            logger.info("Weight lookups for Recipe %s stopped: the stage was marked failed or retried", recipe_id)
        except Exception as exc:
            logger.exception("Weight lookups for Recipe %s failed", recipe_id)
            self._fail(recipe_id, run, LOOKUPS_FAILED, WEIGHT_LOOKUPS)
            self._tell_if_out_of_credits(exc)

    def _look_up(self, recipe_id: int, run: datetime) -> None:
        assert self._ai is not None
        with self._database.connection() as conn:
            recipe = load_parsed(conn, recipe_id)
        if recipe is None:
            raise LookupError(f"Recipe {recipe_id} has no Working copy")
        added = 0
        for f in lookup_weights(
            recipe,
            self._search,
            self._ai,
            lambda text: self._save_progress(recipe_id, run, text, WEIGHT_LOOKUPS),
            self._clock,
        ):
            # Saved one by one, so a later failure keeps what was already found.
            with self._database.connection() as conn:
                added += add_looked_up_measure(conn, f.line_id, f.measure, f.source, f.note)
        with self._database.connection() as conn:
            summary = f"Added {added} looked-up amount{'' if added == 1 else 's'}"
            stage_progress(conn, recipe_id, run, summary, WEIGHT_LOOKUPS)
            stage_done(conn, recipe_id, run, [], WEIGHT_LOOKUPS)
            if added:
                # The scales store every measure scaled, so the new ones need theirs.
                try:
                    with conn.transaction():
                        recompute_scales(conn, recipe_id)
                except Exception:
                    logger.exception("Scales of Recipe %s not recomputed", recipe_id)
        logger.info("Weight lookups for Recipe %s done: %d added", recipe_id, added)

    def _process(self, recipe_id: int, run: datetime, source: str, categories: list[str]) -> None:
        assert self._ai is not None
        progress = ProgressBatcher(lambda text: self._save_progress(recipe_id, run, text), self._clock)
        outcome = parse_with(self._pipeline, self._ai, source, categories, progress)
        with self._database.connection() as conn:
            # First, so a superseded run rolls back before storing anything.
            stage_done(conn, recipe_id, run, outcome.failed_checks)
            save_parsed(conn, recipe_id, outcome.recipe)
            try:
                # In a savepoint: a scaling bug mustn't lose the parse. The draft page works
                # the scales out again when it finds none.
                with conn.transaction():
                    recompute_scales(conn, recipe_id)
            except Exception:
                logger.exception("Scales of Recipe %s not computed", recipe_id)
            stage_queue(conn, recipe_id, WEIGHT_LOOKUPS)
        logger.info("Processing Recipe %s done", recipe_id)

    def _save_progress(
        self, recipe_id: int, run: datetime, text: str, stage: str = PROCESSING
    ) -> None:
        try:
            with self._database.connection() as conn:
                stage_progress(conn, recipe_id, run, text, stage)
        except psycopg.Error as exc:
            # A missed batch isn't worth stopping the call for; the next one tries again.
            logger.warning("Couldn't save progress: %s", type(exc).__name__)

    def _fail(
        self, recipe_id: int, run: datetime | None, message: str, stage: str = PROCESSING
    ) -> None:
        try:
            with self._database.connection() as conn:
                stage_failed(conn, recipe_id, run, message, stage)
        except Superseded:
            logger.info("Recipe %s: its %s stage had already moved on", recipe_id, stage)
        except psycopg.Error:
            logger.exception("Couldn't mark the %s stage of Recipe %s failed", stage, recipe_id)
