"""The Revisions: Phase 2 of the Publishing flow (spec §4.3, §6 Phase 2).

From Review, `Revisions.start` queues the Beginner and Expert Publishing stages and runs them as
two background tasks **in parallel**, each from the Hobbyist Method with placeholders:

- Beginner, on Opus: a research call with OpenRouter's web search tool on common mistakes for the
  item (`OpenRouterResearch`), then the rewrite, which may add its own duration
  and size References and cites the pages it used.
- Expert, on Sonnet: the rewrite alone.

Each answer is checked in code (`revision_checks.py`); a failing check is retried once with its
errors fed back, the better of the two is kept, and what still fails is stored on the stage
(`failed_checks`) for the Issues panel. An answer that can't be used at all (cut off, not the
schema, a blank Step) is retried the same way, then fails the stage.

The stages are independent: if one fails, the other is kept, and only the failed one offers
Retry ("Retry Beginner" or "Retry Expert"). A run that was marked stuck or interrupted is
superseded and stops at its next save, as in Processing.

"Rewrite" on one level (#47) runs only that level's stage again. Its optional instruction is
saved as a Revision note for the level (`revision_store`), and every run of a level, a Rewrite or
both written again, sends all of the level's notes.

`write_revision` is the AI part on its own: calls, checks and the retry, with no database.
"""

import json
import logging
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

import anthropic

from recipes_api import ai_usage
from recipes_api.ai import (
    API_KEY_ENV,
    BEGINNER_MODEL,
    EFFORT,
    PROVIDER,
    AIBudgetReached,
    AIClient,
    AIError,
    AIResult,
    answer_json,
    cache_tokens,
    cached_system,
    create_json,
    openrouter_sdk,
    page_key,
    search_result_urls,
    usage_cost,
    with_retries,
)
from recipes_api.db import Database
from recipes_api.parse_checks import ParsedRecipe, review_issues, shape_errors
from recipes_api.processing import AINotConfigured, out_of_credits
from recipes_api.progress import ProgressBatcher, writing_text
from recipes_api.recipe_view import reference_labels, render_text
from recipes_api.revision_checks import check_revision, failure_count, failures
from recipes_api.revision_prompt import (
    BEGINNER_SCHEMA,
    BEGINNER_SYSTEM,
    EXPERT_SCHEMA,
    EXPERT_SYSTEM,
    RESEARCH_SCHEMA,
    RESEARCH_SYSTEM,
    beginner_message,
    expert_message,
    research_message,
    retry_message,
)
from recipes_api.revision_store import (
    LEVELS,
    Revision,
    add_note,
    clean_method,
    hobbyist_hash,
    load_notes,
    numbered,
    save_revision,
    storable,
)
from recipes_api.working_copy import (
    PROCESSING,
    Conn,
    Stage,
    Superseded,
    has_content,
    load_parsed,
    stage_done,
    stage_failed,
    stage_progress,
    stage_queue,
    stage_retry,
    stage_running,
    stages,
)

logger = logging.getLogger("uvicorn.error")

BEGINNER = "beginner"
EXPERT = "expert"
LEVEL_NAMES = {BEGINNER: "Beginner", EXPERT: "Expert"}
UNEXPECTED_ERROR = "Something went wrong while writing this Revision."
UNUSABLE_RESULT = "The AI's answer couldn't be used as a Revision of your steps."
RESEARCHING = "Looking up common beginner mistakes for this recipe…"
# The research call isn't streamed: while it runs, the stage's last-progress time is moved on
# this often, so it never looks stuck (60 s without an update).
HEARTBEAT_SECONDS = 5.0
RESEARCH_TIMEOUT = 120.0
# Left as is, pending evidence: the research's output tokens aren't recorded anywhere outside
# production. OpenRouter holds input plus this much output against the balance while it runs.
RESEARCH_MAX_TOKENS = 16_000
# OpenRouter's web search server tool on Parallel (its default mode), in place of the deprecated
# web plugin (#78). Opus rejects a forced `tool_choice`, so the model decides (auto).
RESEARCH_SEARCH_TOOL: dict[str, Any] = {"type": "openrouter:web_search", "parameters": {"engine": "parallel"}}


class RevisionFailed(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotReady(Exception):
    """Processing hasn't finished, so there is no Hobbyist Method to rewrite yet."""


class MustFixRemains(Exception):
    """The Working copy still has a Must fix item: no Revision is written (both, a Rewrite of
    one, or a Retry of a failed one) until the Author has fixed them all."""


# ---------- Beginner's research: a web search on common mistakes ----------


class ResearchFailed(Exception):
    pass


class Research(Protocol):
    def notes(self, question: str, on_retry: Callable[[float], None] = ...) -> "ResearchResult": ...


@dataclass(frozen=True)
class ResearchResult:
    """The notes `{kind, point, url, title}` and what the call cost."""

    notes: list[dict[str, str]]
    cost: float = 0.0


def _no_retry_listener(delay: float) -> None:
    pass


def research_answer(message: dict[str, Any]) -> ResearchResult:
    """The notes from a Messages answer: those whose page was one of the search results (#73),
    maybe none. Raises ResearchFailed if no search happened or the answer isn't notes at all."""
    cost = usage_cost(message.get("usage"))
    cache_read, cache_write = cache_tokens(message.get("usage"))
    logger.info("Beginner research call: about $%.4f, prompt cache %d read / %d written", cost, cache_read, cache_write)
    if message.get("stop_reason") != "end_turn":
        # The search tool's loop can end a turn early (pause_turn, max_tokens): not the notes.
        raise ResearchFailed(f"stop_reason {message.get('stop_reason')}")
    results = {page_key(url) for url in search_result_urls(message)}
    if not results:
        raise ResearchFailed("no search results")
    try:
        data = answer_json(message)
    except ValueError:
        raise ResearchFailed("the answer isn't the notes") from None
    if shape_errors(data, RESEARCH_SCHEMA):
        raise ResearchFailed("the notes aren't the schema")
    notes = [p for p in data["points"] if page_key(p["url"]) in results]
    if dropped := len(data["points"]) - len(notes):
        logger.info("Beginner research: dropped %d note(s) not from the search results", dropped)
    return ResearchResult(notes, cost)


class OpenRouterResearch:
    """The real research: Opus through OpenRouter with its `openrouter:web_search` server tool
    (`RESEARCH_SEARCH_TOOL`), which replaced the deprecated web plugin (#78). Opus rejects a
    forced `tool_choice`, so the tool is offered with `tool_choice` auto and the system prompt
    tells Opus to search before answering: without that line it answered from memory, with it it
    searched in every real run. An answer with no search results is still refused, and notes not
    from the results dropped (`research_answer`, #73). Strict JSON notes, pinned to Anthropic.
    Retried as every AI call is (`ai.with_retries`); running out of credits fails the stage."""

    def __init__(
        self,
        api_key: str,
        http_client: anthropic.DefaultHttpxClient | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = openrouter_sdk(api_key, RESEARCH_TIMEOUT, http_client)
        self._sleep = sleep

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "OpenRouterResearch | None":
        key = env.get(API_KEY_ENV)
        return cls(key) if key else None

    def _call(self, question: str) -> dict[str, Any]:
        return create_json(
            self._client,
            model=BEGINNER_MODEL,
            max_tokens=RESEARCH_MAX_TOKENS,
            system=cached_system(RESEARCH_SYSTEM),
            messages=[{"role": "user", "content": question}],
            thinking={"type": "adaptive"},
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": RESEARCH_SCHEMA}},
            extra_body={"provider": PROVIDER, "tools": [RESEARCH_SEARCH_TOOL]},
        )

    def notes(self, question: str, on_retry: Callable[[float], None] = _no_retry_listener) -> ResearchResult:
        try:
            with ai_usage.scope(kind="revision.research"):
                message = with_retries(
                    lambda: self._call(question), label="Beginner research", on_retry=on_retry, sleep=self._sleep
                )
        except AIBudgetReached:
            raise
        except AIError as exc:
            raise ResearchFailed(exc.message) from None
        return research_answer(message)


# ---------- writing one Revision: calls, checks and the retry ----------


@dataclass
class Attempt:
    result: AIResult
    revision: Revision | None
    checks: dict[str, list[str]] = field(default_factory=dict)
    problem: str = ""

    @property
    def score(self) -> float:
        return float("inf") if self.revision is None else failure_count(self.checks)


@dataclass
class Outcome:
    revision: Revision
    failed_checks: list[str]
    cost: float


def equipment_names(recipe: ParsedRecipe) -> list[str]:
    return [e["name"] for e in recipe["equipment"]]


def research_question(recipe: ParsedRecipe) -> str:
    labels = reference_labels(recipe)
    steps = [
        render_text(text, labels)
        for step in recipe["method"]
        for text in [step["text"], *step["substeps"]]
    ]
    return research_message(recipe["title"], equipment_names(recipe), steps)


def _attempt(
    ai: AIClient, level: str, recipe: ParsedRecipe, user: str, progress: ProgressBatcher
) -> Attempt:
    started = time.monotonic()
    system, schema = (BEGINNER_SYSTEM, BEGINNER_SCHEMA) if level == BEGINNER else (EXPERT_SYSTEM, EXPERT_SCHEMA)
    try:
        with ai_usage.scope(kind=f"revision.{level}"):
            result = ai.stream_json(
                system=system,
                user=user,
                schema=schema,
                on_thinking=progress.thinking,
                on_text=progress.json,
                on_retry=progress.retrying,
            )
    except AIError as exc:
        raise RevisionFailed(exc.message) from exc
    progress.flush()
    logger.info(
        "%s call: %.0f s, %d in / %d out tokens, about $%.4f, stop_reason %s",
        LEVEL_NAMES[level],
        time.monotonic() - started,
        result.input_tokens,
        result.output_tokens,
        result.cost,
        result.stop_reason,
    )
    if result.stop_reason != "end_turn":
        problems = {
            "max_tokens": "The AI's answer was cut off.",
            "refusal": "The AI declined to rewrite these steps.",
        }
        return Attempt(result, None, problem=problems.get(str(result.stop_reason), UNUSABLE_RESULT))
    try:
        data = json.loads(result.text)
    except json.JSONDecodeError:
        return Attempt(result, None, {"schema": ["the answer isn't valid JSON"]}, UNUSABLE_RESULT)
    if errors := shape_errors(data, schema):
        return Attempt(result, None, {"schema": errors[:20]}, UNUSABLE_RESULT)
    method = clean_method(data["method"])
    if not storable(method):
        return Attempt(result, None, {"blank_text": ["a step has no text"]}, UNUSABLE_RESULT)
    revision = Revision(
        method,
        hobbyist_hash(recipe["method"]),
        data.get("new_refs", []),
        data.get("sources", []),
    )
    # Checked as it will be stored: Beginner's declared new References numbered after the
    # Hobbyist ones.
    first = max((int(r["id"][1:]) for r in recipe["refs"]), default=0) + 1
    stored, new_refs = numbered(revision, first) if level == BEGINNER else (method, {})
    checks = check_revision(level, stored, recipe["method"], {k: v["kind"] for k, v in new_refs.items()})
    return Attempt(result, revision, checks)


def write_revision(
    ai: AIClient,
    level: str,
    recipe: ParsedRecipe,
    progress: ProgressBatcher,
    notes: list[dict[str, str]] | None = None,
    author_notes: Sequence[str] = (),
) -> Outcome:
    """Write `level`'s Revision of `recipe`'s Hobbyist Method, following the level's Revision
    notes (`author_notes`). A failed check, or an unusable answer, is retried once with what
    failed fed back; the better of the two is kept. Beginner's sources are kept only when they
    are pages from the research `notes`. Raises RevisionFailed."""
    labels = reference_labels(recipe)
    equipment = equipment_names(recipe)
    words = {ref_id: label["label"] for ref_id, label in labels.items()}
    progress.render_json = lambda partial: writing_text(partial, words)
    if level == BEGINNER:
        user = beginner_message(recipe["title"], equipment, notes or [], labels, recipe["method"], author_notes)
    else:
        user = expert_message(recipe["title"], equipment, labels, recipe["method"], author_notes)
    first = _attempt(ai, level, recipe, user, progress)
    attempts = [first]
    if first.revision is None or failures(first.checks):
        found = failures(first.checks) or {"answer": [first.problem]}
        logger.info("%s checks failed, retrying once: %s", LEVEL_NAMES[level], ", ".join(found))
        progress.start_attempt("Fixing what the checks found…")
        try:
            attempts.append(_attempt(ai, level, recipe, retry_message(user, found), progress))
        except RevisionFailed as exc:
            if first.revision is None:
                raise
            logger.warning("%s retry failed (%s); keeping the first answer", LEVEL_NAMES[level], exc.message)
    best = attempts[-1] if attempts[-1].score <= first.score else first
    cost = sum(a.result.cost for a in attempts)
    if best.revision is None:
        raise RevisionFailed(best.problem)
    cited = {n["url"] for n in notes or []}
    sources: dict[str, dict[str, str]] = {}
    for s in best.revision.sources:
        if s["url"] in cited:
            sources.setdefault(s["url"], s)
    best.revision.sources = list(sources.values())
    return Outcome(best.revision, sorted(failures(best.checks)), cost)


# ---------- running the stages ----------


class Revisions:
    """Starts and runs the Beginner and Expert stages. `submit` runs a task in the background:
    a thread pool in the app (two at once, so the stages run in parallel), inline in tests."""

    def __init__(
        self,
        database: Database,
        beginner_ai: AIClient | None,
        expert_ai: AIClient | None,
        research: Research | None,
        submit: Callable[[Callable[[], None]], object] | None = None,
        clock: Callable[[], float] = time.monotonic,
        heartbeat_seconds: float | None = HEARTBEAT_SECONDS,
    ) -> None:
        self._database = database
        self._ai = {BEGINNER: beginner_ai, EXPERT: expert_ai}
        self._research = research
        self._executor: ThreadPoolExecutor | None = None
        if submit is None:
            self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="revisions")
            submit = self._executor.submit
        self._submit = submit
        self._clock = clock
        self._heartbeat_seconds = heartbeat_seconds
        # Called when a stage fails because OpenRouter is out of credits (notify.py's email to
        # the Admin, wired in main.py).
        self.on_out_of_credits: Callable[[], None] = lambda: None

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)

    def _configured(self) -> None:
        if any(ai is None for ai in self._ai.values()):
            raise AINotConfigured()

    @staticmethod
    def _ready(conn: Conn, recipe_id: int) -> dict[str, Stage]:
        """The Recipe's stages by name, once Processing has filled the Working copy. Raises
        NotReady before then, and MustFixRemains while a Must fix item remains. Locks the
        Recipe's row until the caller's transaction ends, so two requests to write its Revisions
        (two tabs, say) can't both see them idle and both queue a run, and an edit can't add a
        Must fix between the check and the queueing."""
        conn.execute("select 1 from recipes where id = %s for update", (recipe_id,))
        by_name = {s.stage: s for s in stages(conn, recipe_id)}
        processing = by_name.get(PROCESSING)
        if processing is None or processing.state != "done":
            raise NotReady()
        recipe = load_parsed(conn, recipe_id)
        if recipe is None or not has_content(recipe):
            raise NotReady()
        if any(i.tier == "must_fix" for i in review_issues(recipe)):
            raise MustFixRemains()
        return by_name

    def start(self, recipe_id: int) -> bool:
        """Write both Revisions in the background, in parallel (Phase 2, from Review). False
        if either is already waiting or running. Raises NotReady, MustFixRemains, AINotConfigured,
        LookupError for no such Recipe."""
        with self._database.connection() as conn:
            by_name = self._ready(conn, recipe_id)
            self._configured()
            if any(by_name[level].state in ("waiting", "running") for level in LEVELS if level in by_name):
                return False
            for level in LEVELS:
                stage_queue(conn, recipe_id, level)
        for level in LEVELS:
            self._submit(lambda level=level: self.run(recipe_id, level))  # type: ignore[misc]
        return True

    def rewrite(self, recipe_id: int, level: str, instruction: str = "") -> bool:
        """"Rewrite" on one level (spec §6 Review): only that level's stage runs again, in the
        background, with its checks. A non-blank `instruction` is saved as a Revision note for
        the level first, in the same transaction, so it is sent with this rewrite and every
        later one. False, saving nothing, if the level is already waiting or running. Raises
        NotReady, MustFixRemains (saving nothing), AINotConfigured, LookupError for no such
        Recipe."""
        assert level in LEVELS
        with self._database.connection() as conn:
            by_name = self._ready(conn, recipe_id)
            self._configured()
            if level in by_name and by_name[level].state in ("waiting", "running"):
                return False
            if instruction.strip():
                add_note(conn, recipe_id, level, instruction)
            stage_queue(conn, recipe_id, level)
        self._submit(lambda: self.run(recipe_id, level))
        return True

    def retry(self, recipe_id: int, level: str) -> bool:
        """Retry one failed Revision stage in the background; the other is untouched. False if
        it isn't failed. Raises NotReady (also for no such Recipe), MustFixRemains (queueing
        nothing, #80), AINotConfigured."""
        self._configured()
        with self._database.connection() as conn:
            self._ready(conn, recipe_id)
            if not stage_retry(conn, recipe_id, level):
                return False
        self._submit(lambda: self.run(recipe_id, level))
        return True

    def run(self, recipe_id: int, level: str) -> None:
        """The background task for one level. Never raises: every way it ends is recorded on
        the stage."""
        with ai_usage.scope(recipe_id=recipe_id):
            self._run(recipe_id, level)

    def _run(self, recipe_id: int, level: str) -> None:
        run: datetime | None = None
        try:
            with self._database.connection() as conn:
                run = stage_running(conn, recipe_id, level)
            self._write(recipe_id, level, run)
        except Superseded:
            logger.info("%s for Recipe %s stopped: the stage was marked failed or retried", LEVEL_NAMES[level], recipe_id)
        except (RevisionFailed, AIError) as exc:
            self._fail(recipe_id, level, run, exc.message)
            self._tell_if_out_of_credits(exc)
        except Exception as exc:
            logger.exception("%s for Recipe %s failed", LEVEL_NAMES[level], recipe_id)
            self._fail(recipe_id, level, run, UNEXPECTED_ERROR)
            self._tell_if_out_of_credits(exc)

    def _tell_if_out_of_credits(self, exc: BaseException) -> None:
        if not out_of_credits(exc):
            return
        try:
            self.on_out_of_credits()
        except Exception:
            logger.exception("Out-of-credits hook failed")

    def _write(self, recipe_id: int, level: str, run: datetime) -> None:
        ai = self._ai[level]
        assert ai is not None
        with self._database.connection() as conn:
            recipe = load_parsed(conn, recipe_id)
            author_notes = [n["text"] for n in load_notes(conn, recipe_id)[level]]
        if recipe is None or not has_content(recipe):
            raise RevisionFailed("There are no processed steps to rewrite yet.")
        save: Callable[[str], None] = lambda text: self._save_progress(recipe_id, level, run, text)  # noqa: E731
        cost = 0.0
        notes: list[dict[str, str]] = []
        if level == BEGINNER and self._research is not None:
            save(RESEARCHING)
            try:
                with self._heartbeat(lambda: save(RESEARCHING)):
                    found = self._research.notes(research_question(recipe))
                notes, cost = found.notes, found.cost
                logger.info("Beginner research: %d notes, about $%.4f", len(notes), cost)
            except ResearchFailed as exc:
                # The rewrite goes ahead on the standing list of mistakes, with no sources.
                logger.warning("Beginner research failed (%s); writing without notes", exc)
        progress = ProgressBatcher(save, self._clock)
        outcome = write_revision(ai, level, recipe, progress, notes, author_notes)
        cost += outcome.cost
        with self._database.connection() as conn:
            # First, so a superseded run rolls back before storing anything.
            stage_done(conn, recipe_id, run, outcome.failed_checks, level)
            save_revision(conn, recipe_id, level, outcome.revision)
        logger.info(
            "%s for Recipe %s done, about $%.4f; failing checks: %s",
            LEVEL_NAMES[level],
            recipe_id,
            cost,
            ", ".join(outcome.failed_checks) or "none",
        )

    @contextmanager
    def _heartbeat(self, beat: Callable[[], None]) -> Iterator[None]:
        """Calls `beat` every few seconds while the block runs (in a thread of its own)."""
        if self._heartbeat_seconds is None:
            yield
            return
        stop = threading.Event()
        interval = self._heartbeat_seconds

        def loop() -> None:
            while not stop.wait(interval):
                try:
                    beat()
                except Exception:
                    # Superseded, say: the run stops at its own next save.
                    return

        thread = threading.Thread(target=loop, name="revisions-heartbeat", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=interval)

    def _save_progress(self, recipe_id: int, level: str, run: datetime, text: str) -> None:
        try:
            with self._database.connection() as conn:
                stage_progress(conn, recipe_id, run, text, level)
        except Superseded:
            raise
        except Exception as exc:
            # A missed batch isn't worth stopping the call for; the next one tries again.
            logger.warning("Couldn't save progress: %s", type(exc).__name__)

    def _fail(self, recipe_id: int, level: str, run: datetime | None, message: str) -> None:
        try:
            with self._database.connection() as conn:
                stage_failed(conn, recipe_id, run, message, level)
        except Superseded:
            logger.info("Recipe %s: its %s stage had already moved on", recipe_id, level)
        except Exception:
            logger.exception("Couldn't mark the %s stage of Recipe %s failed", level, recipe_id)
