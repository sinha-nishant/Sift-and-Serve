"""Demo mode (spec §6, Demo mode): anyone, without signing in, pastes a recipe, watches
Processing and then the Beginner and Expert levels run on it, and tries the editor Authors use
on the result. Nothing persists.

- A run lives only in this process's memory, in a cache (`Demo._runs`, a `cacheout.Cache`)
  keyed by a random id. A run is kept for `IDLE_SECONDS` after the visitor last started, edited
  or rewrote it, and never longer than `MAX_AGE_SECONDS` in all. There is no timer: an expired
  run can't be opened from the moment its time is up, and leaves memory when the cache is next
  touched, or on restart. It never writes to the database: the one read is the Category and
  Equipment lists (`lists`, kept for `LISTS_SECONDS`), and a failed read just sends none.
- A run holds the same recipe model the Author's Working copy is read into
  (`recipe_model.Recipe`) and its Revisions (`revision_store.Revision`). Each edit is made by
  the same code as the Author's (`edits.apply_edit`), with the same rules and messages, and the
  page is the same Review view (`recipe_view.working_copy_view`). The slug is the one thing
  the demo can't edit: a demo recipe has none.
- `start` refuses a run past the per-IP cap (`PER_DAY` in any 24 h, counted per
  `rate_limit.client_key`, in memory like the Reader limit), then checks the Turnstile token
  with Cloudflare (`TurnstileVerifier`), and only then counts the run. A refused or failed
  check isn't counted. "Rewrite with my edits" (`rewrite`) writes both levels again from the
  edited recipe: it needs its own Turnstile check, counts as a run, and is refused while a Must
  fix remains, as the Author's is.
- At most `CONCURRENT_RUNS` runs process at once (a thread pool); more wait in its queue, and
  past `MAX_RUNS_HELD` runs in memory a new one is refused as busy.
- A run: Processing (`processing.parse_recipe`), then Beginner (research, then the rewrite) and
  Expert (`revisions.write_revision`) in parallel on the processed Method, whatever Must fix items
  remain. Each stage keeps its progress text (5 s windows, `ProgressBatcher`) for the page to
  poll.

Off unless the AI keys and both Turnstile keys are set (`available`). The config route also says
whether Recipe chat is on (`chat`), so the Demo page shows chat's graphic only then.
"""

import copy
import json
import logging
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx2
import psycopg
from cacheout import Cache
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from recipes_api import ai_usage, replies
from recipes_api.admin import MAX_PASTE_CHARACTERS
from recipes_api.ai import BEGINNER_MODEL, EXPERT_MODEL, AIBudgetReached, AIClient, AIError, OpenRouterClient
from recipes_api.db import Database
from recipes_api.edits import ReviewError, linked_from, next_ref_number
from recipes_api.edits import apply_edit as edit_recipe
from recipes_api.parse_checks import live_checks, review_issues
from recipes_api.processing import ProcessingFailed, out_of_credits, parse_recipe, with_estimates
from recipes_api.progress import ProgressBatcher
from recipes_api.rate_limit import Limit, client_key
from recipes_api.recipe_model import Lists, Recipe, normalize
from recipes_api.recipe_view import (
    PROCESSING_ESTIMATE_MAX_SECONDS,
    PROCESSING_ESTIMATE_SECONDS,
    REVISION_ESTIMATE_SECONDS,
    revision_issues,
    revision_view,
    working_copy_view,
)
from recipes_api.revision_store import Revision, clean_method, numbered
from recipes_api.revisions import (
    BEGINNER,
    EXPERT,
    RESEARCHING,
    OpenRouterResearch,
    Research,
    ResearchFailed,
    RevisionFailed,
    research_question,
    write_revision,
)

logger = logging.getLogger("uvicorn.error")

PER_DAY = 5
DAY_SECONDS = 24 * 60 * 60
CONCURRENT_RUNS = 2
IDLE_SECONDS = 30 * 60
MAX_AGE_SECONDS = 2 * 60 * 60
MAX_RUNS_HELD = 100
LISTS_SECONDS = 10 * 60
# Edits per address a minute, and the most an edit, or the recipe it makes, may hold (JSON
# characters): the run is in this server's memory.
EDITS_PER_MINUTE = 120
MAX_EDIT_CHARACTERS = 20_000
MAX_RECIPE_CHARACTERS = 200_000

TURNSTILE_SITE_KEY = "TURNSTILE_SITE_KEY"
TURNSTILE_SECRET_KEY = "TURNSTILE_SECRET_KEY"
SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

PROCESSING = "processing"
STAGES = (PROCESSING, BEGINNER, EXPERT)
LEVELS = (BEGINNER, EXPERT)
UNEXPECTED_ERROR = "Something went wrong in the demo. Try another run."
OUT_OF_CREDITS = "The demo is out of AI credits for now. Try again another day."
NOT_AVAILABLE = "The demo isn't available right now."
BUSY = "The demo is busy. Try again in a few minutes."
CAPTCHA_FAILED = "The check that you're not a bot didn't pass. Try it again."
RUN_OVER = "This demo run is over. Demo runs are kept for 30 minutes."
NOT_PROCESSED = "Processing hasn't finished, so there is nothing to edit yet."
NO_SLUG = "A demo recipe has no slug: it is never published."
TOO_MANY_EDITS = "That's a lot of edits at once. Wait a minute, then try again."
EDIT_TOO_LONG = "That edit is too long for the demo."
RECIPE_TOO_LONG = "That makes the recipe too long for the demo."
STILL_WRITING = "The Beginner and Expert Revisions are still being written."
FIX_MUST_FIX = "Fix the items marked “Must fix” first."
NO_LISTS: Lists = {"categories": [], "equipment": []}


class DemoRefused(Exception):
    """A run that can't start: `status` and a message for the visitor."""

    def __init__(self, status: int, message: str, retry_after: int = 0) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.retry_after = retry_after


class TurnstileVerifier:
    """Checks a Turnstile token with Cloudflare's siteverify, with the secret key. Any failure
    to reach Cloudflare counts as not passed: the visitor can try again."""

    def __init__(self, secret_key: str, http: httpx2.Client | None = None) -> None:
        self._secret = secret_key
        self._http = http or httpx2.Client(timeout=10)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "TurnstileVerifier | None":
        secret = env.get(TURNSTILE_SECRET_KEY)
        return cls(secret) if secret else None

    def verify(self, token: str, remote_ip: str | None) -> bool:
        if not token:
            return False
        form = {"secret": self._secret, "response": token}
        if remote_ip:
            form["remoteip"] = remote_ip
        try:
            response = self._http.post(SITEVERIFY_URL, data=form)
            response.raise_for_status()
            answer = response.json()
        except (httpx2.HTTPError, ValueError) as exc:
            logger.warning("Turnstile siteverify failed: %s", type(exc).__name__)
            return False
        if not answer.get("success"):
            logger.info("Turnstile refused a token (%s)", ", ".join(answer.get("error-codes", [])))
            return False
        return True


class Verifier(Protocol):
    """What `Demo` needs of `TurnstileVerifier` (a fake in tests)."""

    def verify(self, token: str, remote_ip: str | None) -> bool: ...


@dataclass
class StageState:
    state: str = "waiting"
    progress: str = ""
    error: str = ""
    started: float | None = None
    finished: float | None = None


@dataclass
class DemoRun:
    """One visitor's run. `recipe` is None until Processing is done; `revisions` holds each
    level as the Author's would be stored (Beginner's References numbered). `lock` guards all
    of it: the page's reads, the visitor's edits and the background stages."""

    id: str
    text: str
    created: float
    stages: dict[str, StageState] = field(default_factory=lambda: {s: StageState() for s in STAGES})
    recipe: Recipe | None = None
    revisions: dict[str, Revision] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _message(exc: Exception) -> str:
    # parse_recipe and write_revision wrap the AI's error; its message is the Author's.
    if isinstance(exc, AIBudgetReached) or isinstance(exc.__cause__, AIBudgetReached):
        return OUT_OF_CREDITS
    if isinstance(exc, (ProcessingFailed, RevisionFailed, AIError)):
        return exc.message
    return UNEXPECTED_ERROR


def _seconds(start: float | None, end: float | None) -> int | None:
    return None if start is None or end is None else max(0, round(end - start))


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False))


class Demo:
    """Demo runs, in memory. `submit_*` run tasks in the background: thread pools in the app,
    inline in tests. `lists` reads the Category and Equipment lists."""

    def __init__(
        self,
        processing_ai: AIClient | None,
        level_ai: Mapping[str, AIClient | None],
        research: Research | None,
        verifier: Verifier | None,
        site_key: str | None,
        lists: Callable[[], Lists],
        submit_run: Callable[[Callable[[], None]], object] | None = None,
        submit_level: Callable[[Callable[[], None]], object] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._processing_ai = processing_ai
        self._level_ai = dict(level_ai)
        self._research = research
        self._verifier = verifier
        self.site_key = site_key
        self._read_lists = lists
        self._lists: tuple[float, Lists] | None = None
        self._clock = clock
        self.limit = Limit(PER_DAY, DAY_SECONDS)
        # Called when a stage fails because OpenRouter is out of credits (notify.py's email to
        # the Admin, wired in main.py).
        self.on_out_of_credits: Callable[[], None] = lambda: None
        self.edit_limit = Limit(EDITS_PER_MINUTE, 60)
        self._executors: list[ThreadPoolExecutor] = []
        if submit_run is None:
            pool = ThreadPoolExecutor(max_workers=CONCURRENT_RUNS, thread_name_prefix="demo")
            self._executors.append(pool)
            submit_run = pool.submit
        if submit_level is None:
            pool = ThreadPoolExecutor(max_workers=2 * CONCURRENT_RUNS, thread_name_prefix="demo-levels")
            self._executors.append(pool)
            submit_level = pool.submit
        self._submit_run = submit_run
        self._submit_level = submit_level
        # Unbounded (`MAX_RUNS_HELD` is checked before a run is added), and thread-safe.
        self._runs = Cache(maxsize=0, timer=clock)

    @classmethod
    def from_env(cls, env: Mapping[str, str], lists: Callable[[], Lists]) -> "Demo":
        return cls(
            OpenRouterClient.from_env(env),
            {
                BEGINNER: OpenRouterClient.from_env(env, BEGINNER_MODEL),
                EXPERT: OpenRouterClient.from_env(env, EXPERT_MODEL),
            },
            OpenRouterResearch.from_env(env),
            TurnstileVerifier.from_env(env),
            env.get(TURNSTILE_SITE_KEY) or None,
            lists,
        )

    @property
    def available(self) -> bool:
        return (
            self.site_key is not None
            and self._verifier is not None
            and self._processing_ai is not None
            and all(ai is not None for ai in self._level_ai.values())
        )

    def _tell_if_out_of_credits(self, exc: BaseException) -> None:
        if not out_of_credits(exc):
            return
        try:
            self.on_out_of_credits()
        except Exception:
            logger.exception("Out-of-credits hook failed")

    def shutdown(self) -> None:
        for pool in self._executors:
            pool.shutdown(wait=False, cancel_futures=True)

    def config(self, client: str) -> dict[str, Any]:
        """What the page needs before a run: whether the demo is on, its site key, and the
        visitor's runs in the last 24 h."""
        return {
            "available": self.available,
            "siteKey": self.site_key if self.available else None,
            "used": self.limit.used(client),
            "limit": PER_DAY,
        }

    # ---------- keeping runs ----------

    def held(self) -> int:
        """How many runs are in memory, the expired ones dropped first."""
        self._runs.delete_expired()
        return int(self._runs.size())

    def _keep(self, run: DemoRun) -> None:
        """(Re)starts the run's `IDLE_SECONDS`, never past `MAX_AGE_SECONDS` from its start."""
        ttl = min(IDLE_SECONDS, run.created + MAX_AGE_SECONDS - self._clock())
        if ttl > 0:
            self._runs.set(run.id, run, ttl=ttl)
        else:
            self._runs.delete(run.id)

    def _run(self, run_id: str) -> DemoRun | None:
        run: DemoRun | None = self._runs.get(run_id)
        return run

    def _lists_now(self) -> Lists:
        now = self._clock()
        if self._lists is not None and now - self._lists[0] < LISTS_SECONDS:
            return self._lists[1]
        try:
            read = self._read_lists()
        except Exception as exc:
            logger.warning("Demo: no Category or Equipment lists (%s)", type(exc).__name__)
            return NO_LISTS
        self._lists = (now, read)
        return read

    # ---------- starting ----------

    def _check_cap(self, client: str) -> None:
        verdict = self.limit.check(client)
        if not verdict.allowed:
            hours = max(1, round(verdict.retry_after / 3600))
            wait = "about an hour" if hours == 1 else f"about {hours} hours"
            raise DemoRefused(
                429,
                f"You've used all {PER_DAY} demo runs for today. The next one is free in {wait}.",
                verdict.retry_after,
            )

    def _counted(self, token: str, client: str, remote_ip: str | None) -> None:
        """Checks the daily cap, then the Turnstile token, then counts a run. Raises
        DemoRefused, counting nothing."""
        self._check_cap(client)
        assert self._verifier is not None
        if not self._verifier.verify(token, remote_ip):
            raise DemoRefused(400, CAPTCHA_FAILED)
        if not self.limit.hit(client).allowed:
            # Another tab took the last run while this token was checked.
            raise DemoRefused(429, f"You've used all {PER_DAY} demo runs for today.")

    def start(self, text: str, token: str, client: str, remote_ip: str | None) -> str:
        """Starts a run and answers its id, or raises DemoRefused."""
        if not self.available:
            raise DemoRefused(503, NOT_AVAILABLE)
        self._check_cap(client)
        if self.held() >= MAX_RUNS_HELD:
            raise DemoRefused(503, BUSY, 60)
        self._counted(token, client, remote_ip)
        run = DemoRun(secrets.token_urlsafe(16), text, self._clock())
        self._keep(run)
        logger.info("Demo run started (%d held)", self.held())
        self._submit_run(lambda: self._process(run))
        return run.id

    # ---------- what the page shows ----------

    def view(self, run_id: str) -> dict[str, Any] | None:
        """The run as the page polls it, or None once it is over (or never was): each stage,
        and once Processing is done the recipe as Review shows it (in the shape of the Admin
        area's draft) and the levels written so far."""
        run = self._run(run_id)
        if run is None:
            return None
        lists = self._lists_now()  # read before the lock: it may wait on the database
        with run.lock:
            return self._view(run, lists)

    def _view(self, run: DemoRun, lists: Lists) -> dict[str, Any]:
        now = self._clock()
        estimates = {PROCESSING: PROCESSING_ESTIMATE_SECONDS, **REVISION_ESTIMATE_SECONDS}
        view: dict[str, Any] = {
            "stages": {
                name: {
                    "state": s.state,
                    "progress": s.progress,
                    "error": s.error,
                    "elapsed_seconds": _seconds(s.started, s.finished or now),
                    "estimate_seconds": estimates[name],
                    "estimate_max_seconds": PROCESSING_ESTIMATE_MAX_SECONDS if name == PROCESSING else None,
                }
                for name, s in run.stages.items()
            },
            "recipe": None,
            "working_copy": None,
            "lists": None,
            "revisions": None,
        }
        recipe = run.recipe
        if recipe is None:
            return view
        revisions = {level: revision_view(level, r, recipe) for level, r in run.revisions.items()}
        view |= {
            "recipe": {
                "id": 0,
                "title": recipe["title"],
                "slug": "",
                "state": "draft",
                "slug_editable": False,
            },
            "working_copy": working_copy_view(
                recipe,
                live_checks(recipe),
                linked_from(recipe, run.revisions),
                None,
                revision_issues(revisions),
            ),
            "lists": lists,
            "revisions": revisions,
        }
        return view

    # ---------- the visitor's edits ----------

    def edit(self, run_id: str, edit: dict[str, Any], client: str) -> dict[str, Any]:
        """Makes one Review edit to the run's recipe, by the Author's rules, and answers the
        run as `view` shows it. Raises DemoRefused (no such run, too many edits) or ReviewError
        (the Author's refusal, word for word), changing nothing."""
        run = self._run(run_id)
        if run is None:
            raise DemoRefused(404, RUN_OVER)
        if _size(edit) > MAX_EDIT_CHARACTERS:
            raise DemoRefused(413, EDIT_TOO_LONG)
        if not self.edit_limit.hit(client).allowed:
            raise DemoRefused(429, TOO_MANY_EDITS, 60)
        if edit.get("op") == "basics" and edit.get("slug") not in (None, ""):
            raise ReviewError(409, NO_SLUG)
        lists = self._lists_now()
        with run.lock:
            if run.recipe is None:
                raise ReviewError(409, NOT_PROCESSED)
            after = edit_recipe(run.recipe, run.revisions, edit, lists)
            if _size(after) > MAX_RECIPE_CHARACTERS:
                raise DemoRefused(413, RECIPE_TOO_LONG)
            run.recipe = after
            self._keep(run)
            return self._view(run, lists)

    def rewrite(self, run_id: str, token: str, client: str, remote_ip: str | None) -> dict[str, Any]:
        """"Rewrite with my edits": writes Beginner and Expert again from the edited recipe, in
        the background, and answers the run as `view` shows it. Counts as one of the day's runs,
        after its own Turnstile check. Raises DemoRefused, counting nothing, while a level is
        still being written or a Must fix remains."""
        if not self.available:
            raise DemoRefused(503, NOT_AVAILABLE)
        run = self._run(run_id)
        if run is None:
            raise DemoRefused(404, RUN_OVER)
        with run.lock:
            if run.recipe is None:
                raise DemoRefused(409, NOT_PROCESSED)
            if any(run.stages[level].state in ("waiting", "running") for level in LEVELS):
                raise DemoRefused(409, STILL_WRITING)
            if any(issue.tier == "must_fix" for issue in review_issues(run.recipe)):
                raise DemoRefused(409, FIX_MUST_FIX)
        self._counted(token, client, remote_ip)
        with run.lock:
            if any(run.stages[level].state in ("waiting", "running") for level in LEVELS):
                # Another tab started a rewrite meanwhile; this one is counted all the same.
                raise DemoRefused(409, STILL_WRITING)
            for level in LEVELS:
                run.stages[level] = StageState()
            recipe = copy.deepcopy(run.recipe)
            assert recipe is not None
            self._keep(run)
        logger.info("Demo rewrite started")
        for level in LEVELS:
            self._submit_level(lambda level=level: self._write(run, level, recipe))  # type: ignore[misc]
        lists = self._lists_now()
        with run.lock:
            return self._view(run, lists)

    # ---------- running ----------

    def _begin(self, run: DemoRun, stage: str) -> StageState:
        with run.lock:
            s = run.stages[stage]
            s.state, s.started = "running", self._clock()
            return s

    def _end(self, run: DemoRun, s: StageState, error: str = "") -> None:
        with run.lock:
            s.state, s.error, s.finished = ("failed" if error else "done"), error, self._clock()

    def _batcher(self, run: DemoRun, s: StageState) -> ProgressBatcher:
        def save(text: str) -> None:
            with run.lock:
                s.progress = text

        return ProgressBatcher(save, self._clock)

    def _process(self, run: DemoRun) -> None:
        with ai_usage.scope(demo=True):
            self._process_run(run)

    def _process_run(self, run: DemoRun) -> None:
        s = self._begin(run, PROCESSING)
        try:
            lists = self._lists_now()
            assert self._processing_ai is not None
            categories = [c["name"] for c in lists["categories"]]
            batcher = self._batcher(run, s)
            outcome = parse_recipe(self._processing_ai, run.text, categories, batcher)
            outcome = with_estimates(self._processing_ai, run.text, outcome, batcher)
            recipe = normalize({**outcome.recipe, "pasted_text": run.text}, lists)
        except Exception as exc:
            if not isinstance(exc, (ProcessingFailed, AIError)):
                logger.exception("Demo Processing failed")
            self._end(run, s, _message(exc))
            self._tell_if_out_of_credits(exc)
            with run.lock:
                for level in LEVELS:
                    run.stages[level].state = "skipped"
            return
        with run.lock:
            run.recipe = recipe
        self._end(run, s)
        for level in LEVELS:
            snapshot = copy.deepcopy(recipe)
            self._submit_level(lambda level=level, snapshot=snapshot: self._write(run, level, snapshot))  # type: ignore[misc]

    def _write(self, run: DemoRun, level: str, recipe: Recipe) -> None:
        with ai_usage.scope(demo=True):
            self._write_level(run, level, recipe)

    def _write_level(self, run: DemoRun, level: str, recipe: Recipe) -> None:
        s = self._begin(run, level)
        try:
            ai = self._level_ai[level]
            assert ai is not None
            notes: list[dict[str, str]] = []
            if level == BEGINNER and self._research is not None:
                with run.lock:
                    s.progress = RESEARCHING
                try:
                    notes = self._research.notes(research_question(recipe)).notes
                except ResearchFailed as exc:
                    logger.warning("Demo Beginner research failed (%s); writing without notes", exc)
            outcome = write_revision(ai, level, recipe, self._batcher(run, s), notes)
        except Exception as exc:
            if not isinstance(exc, (RevisionFailed, AIError)):
                logger.exception("Demo %s failed", level)
            self._end(run, s, _message(exc))
            self._tell_if_out_of_credits(exc)
            return
        with run.lock:
            run.revisions[level] = self._stored(run, level, outcome.revision)
        self._end(run, s)

    @staticmethod
    def _stored(run: DemoRun, level: str, revision: Revision) -> Revision:
        """The Revision as `revision_store.save_revision` would store it: Beginner's new
        References numbered after every number the recipe uses now (the visitor may have added
        References while it was written), and Expert's dropped."""
        assert run.recipe is not None
        others = {other: r for other, r in run.revisions.items() if other != level}
        method, refs = numbered(
            Revision(clean_method(revision.method), revision.hobbyist_hash, revision.new_refs),
            next_ref_number(run.recipe, others),
        )
        return Revision(
            method,
            revision.hobbyist_hash,
            list(refs.values()) if level == BEGINNER else [],
            revision.sources,
        )


# ---------- routes, under /recipes/api ----------

demo_api = APIRouter(responses=replies.ERRORS)
NO_STORE = {"Cache-Control": "no-store"}


class DemoStart(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_PASTE_CHARACTERS)
    captchaToken: str = Field(max_length=4096)


class DemoRewrite(BaseModel):
    captchaToken: str = Field(max_length=4096)


def _client(request: Request) -> tuple[str, str | None]:
    host = request.client.host if request.client else None
    return client_key(host), host


def _refused(demo: Demo, refused: DemoRefused, key: str) -> JSONResponse:
    headers = dict(NO_STORE)
    if refused.retry_after:
        headers["Retry-After"] = str(refused.retry_after)
    return JSONResponse(
        {"detail": refused.message, "used": demo.limit.used(key), "limit": PER_DAY},
        refused.status,
        headers=headers,
    )


def _chat_on(request: Request) -> bool:
    """Whether Recipe chat is on, as `chat/config` decides it (spec-reader-chat §10.6): every key
    set and the switch on. Off when the database doesn't answer, so the demo still loads."""
    # Here, not at the top: chat_settings reads this module's Turnstile key names.
    from recipes_api import chat_settings

    config: chat_settings.ChatConfig = request.app.state.chat_config
    if not config.configured:
        return False
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            return chat_settings.enabled(conn)
    except psycopg.Error as exc:
        logger.warning("Demo config: chat switch unreadable: %s", type(exc).__name__)
        return False


@demo_api.get("/demo", response_model=replies.DemoConfig)
def demo_config(request: Request) -> JSONResponse:
    demo: Demo = request.app.state.demo
    return JSONResponse({**demo.config(_client(request)[0]), "chat": _chat_on(request)}, headers=NO_STORE)


@demo_api.post("/demo/runs", response_model=replies.DemoStarted, status_code=201)
def start_demo_run(body: DemoStart, request: Request) -> JSONResponse:
    demo: Demo = request.app.state.demo
    key, host = _client(request)
    if not body.text.strip():
        return JSONResponse({"detail": "Paste a recipe first."}, 422, headers=NO_STORE)
    try:
        run_id = demo.start(body.text, body.captchaToken, key, host)
    except DemoRefused as refused:
        return _refused(demo, refused, key)
    return JSONResponse({"id": run_id, "used": demo.limit.used(key), "limit": PER_DAY}, 201, headers=NO_STORE)


@demo_api.get("/demo/runs/{run_id}", response_model=replies.DemoRun)
def demo_run(run_id: str, request: Request) -> JSONResponse:
    demo: Demo = request.app.state.demo
    view = demo.view(run_id)
    if view is None:
        return JSONResponse({"detail": RUN_OVER}, 404, headers=NO_STORE)
    return JSONResponse(view, headers=NO_STORE)


@demo_api.post("/demo/runs/{run_id}/edits", response_model=replies.DemoRun)
def edit_demo_run(run_id: str, edit: dict[str, Any], request: Request) -> JSONResponse:
    """One Review edit to the run's recipe, as `POST /admin/recipes/<id>/edits` makes one to
    a Working copy: answers the run as `GET` shows it, or the Author's refusal."""
    demo: Demo = request.app.state.demo
    key, _ = _client(request)
    try:
        view = demo.edit(run_id, edit, key)
    except DemoRefused as refused:
        return _refused(demo, refused, key)
    except ReviewError as exc:
        return JSONResponse({"detail": exc.detail, **exc.extra}, exc.status, headers=NO_STORE)
    return JSONResponse(view, headers=NO_STORE)


@demo_api.post("/demo/runs/{run_id}/rewrite", response_model=replies.DemoRewriting, status_code=202)
def rewrite_demo_run(run_id: str, body: DemoRewrite, request: Request) -> JSONResponse:
    """"Rewrite with my edits": Beginner and Expert again, from the edited recipe."""
    demo: Demo = request.app.state.demo
    key, host = _client(request)
    try:
        view = demo.rewrite(run_id, body.captchaToken, key, host)
    except DemoRefused as refused:
        return _refused(demo, refused, key)
    return JSONResponse({**view, "used": demo.limit.used(key), "limit": PER_DAY}, 202, headers=NO_STORE)
