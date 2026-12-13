"""What each AI call used, one `ai_calls` row per call (spec §4, What AI calls use), so the
`max_tokens` limits can be sized from real output counts rather than guesses.

Recorded from the one place every OpenRouter call ends (`ai.OpenRouterClient._stream_once` for
the streamed calls, `ai.create_json` for the weight search and Beginner's research, and
`chat_ai`'s stream for Recipe chat): when it ended, what kind of call (`kind`), the model, its
effort and `max_tokens`, the tokens OpenRouter reported (output includes thinking; input excludes
what was read from or written to the prompt cache, which are their own counts), `stop_reason` (so
a "max_tokens" cut-off shows), OpenRouter's `usage.cost` when it sent one, and the Recipe when
there is one. Never the prompt, the answer, or who asked: a row holds only numbers and labels.
An attempt that got an answer is recorded; so is one whose stream failed after it started (a
dropped connection, a cancelled chat), with `stop_reason` "error" and the usage of the last
`message_start` or `message_delta` seen (`StreamUsage`). One refused before it started (a 429)
has no usage and no row.

Which call it was comes from the caller's `scope` (a context variable): the background task sets
the Recipe (`scope(recipe_id=...)`, or `demo=True`), the call site sets `kind`. A task handed to
another thread takes the scope along with `in_scope`. Recipe chat's stream runs after the request
handler has returned, so its client takes the scope when the call is made (`current()`) and
records with it (`record(scope=...)`).

Best effort, off the call's path: `record` builds the row and puts it on a queue; one daemon
thread (`Recorder`) inserts it. A full queue drops the row, and a failed insert is logged by its
class name, never raised: recording can't fail or slow an AI call. Nothing is recorded until
`main` installs a recorder at startup, so tests and scripts that don't install one record nothing.

Rows older than `KEPT_DAYS` are deleted at startup (`delete_old`).
"""

import contextvars
import logging
import queue
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, TypeVar

import psycopg

from recipes_api.db import Database

logger = logging.getLogger("uvicorn.error")

Conn = psycopg.Connection[Any]
T = TypeVar("T")

# Enough to size the limits from a few months of calls; older rows go at startup.
KEPT_DAYS = 180
# Rows waiting for the writer; past this a row is dropped (and logged), never waited for.
QUEUE_SIZE = 1000
UNLABELLED = "unlabelled"


@dataclass(frozen=True)
class Scope:
    """The call being made: its kind and the Recipe it is for, if any."""

    kind: str = UNLABELLED
    recipe_id: int | None = None
    version_id: int | None = None
    demo: bool = False


_scope: contextvars.ContextVar[Scope] = contextvars.ContextVar("ai_call_scope", default=Scope())


@contextmanager
def scope(
    *,
    kind: str | None = None,
    recipe_id: int | None = None,
    version_id: int | None = None,
    demo: bool | None = None,
) -> Iterator[None]:
    """The AI calls made inside are recorded with these (what isn't given is kept from outside)."""
    now = _scope.get()
    token = _scope.set(
        Scope(
            kind=now.kind if kind is None else kind,
            recipe_id=now.recipe_id if recipe_id is None else recipe_id,
            version_id=now.version_id if version_id is None else version_id,
            demo=now.demo if demo is None else demo,
        )
    )
    try:
        yield
    finally:
        _scope.reset(token)


def current() -> Scope:
    return _scope.get()


def in_scope(task: Callable[[], T]) -> Callable[[], T]:
    """`task`, to run in another thread with this thread's scope."""
    context = contextvars.copy_context()
    return lambda: context.run(task)


@dataclass(frozen=True)
class CallUsage:
    """One `ai_calls` row."""

    at: datetime
    kind: str
    model: str
    effort: str | None
    max_tokens: int
    input_tokens: int | None
    output_tokens: int | None
    cache_read_tokens: int | None
    cache_write_tokens: int | None
    stop_reason: str | None
    cost: float | None
    recipe_id: int | None
    version_id: int | None
    demo: bool


def _field(usage: object, name: str) -> object:
    return usage.get(name) if isinstance(usage, Mapping) else getattr(usage, name, None)


def _count(usage: object, name: str) -> int | None:
    value = _field(usage, name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


ERROR = "error"


class StreamUsage:
    """The usage a stream has reported so far: `message_start`'s, then each `message_delta`'s
    counts over it (a delta's input counts can be missing). `cost_usage` is the last delta's
    usage, where OpenRouter's cost is. For a stream that fails part way."""

    NAMES = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "cost")

    def __init__(self) -> None:
        self.counts: dict[str, object] = {}
        self.cost_usage: object = None

    @property
    def seen(self) -> bool:
        return bool(self.counts)

    def started(self, usage: object) -> None:
        self._add(usage)

    def delta(self, usage: object) -> None:
        self._add(usage)
        self.cost_usage = usage

    def _add(self, usage: object) -> None:
        try:
            for name in self.NAMES:
                value = _field(usage, name)
                if value is not None:
                    self.counts[name] = value
        except Exception as exc:
            logger.warning("Couldn't read an AI call's usage: %s", type(exc).__name__)


def _cost(usage: object) -> float | None:
    value = _field(usage, "cost")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def call_usage(
    *,
    model: str,
    effort: str | None,
    max_tokens: int,
    usage: object,
    stop_reason: str | None,
    cost_usage: object = None,
    kind: str | None = None,
    scope: Scope | None = None,
) -> CallUsage:
    """The row for a finished call, from its usage (an SDK object or a dict) and the scope (this
    context's, or `scope` taken earlier). `cost_usage` is where OpenRouter's `usage.cost` is when
    it isn't in `usage` (a stream's last `message_delta`). `kind`, when given, is used over the scope's."""
    now = current() if scope is None else scope
    return CallUsage(
        at=datetime.now(UTC),
        kind=kind or now.kind,
        model=model,
        effort=effort,
        max_tokens=max_tokens,
        input_tokens=_count(usage, "input_tokens"),
        output_tokens=_count(usage, "output_tokens"),
        cache_read_tokens=_count(usage, "cache_read_input_tokens"),
        cache_write_tokens=_count(usage, "cache_creation_input_tokens"),
        stop_reason=stop_reason,
        cost=_cost(usage if cost_usage is None else cost_usage),
        recipe_id=now.recipe_id,
        version_id=now.version_id,
        demo=now.demo,
    )


class Recorder:
    """A queue of rows and one daemon thread that writes them (`write`, e.g. `database_writer`)."""

    def __init__(self, write: Callable[[CallUsage], None], size: int = QUEUE_SIZE) -> None:
        self._write = write
        self._queue: queue.Queue[CallUsage | None] = queue.Queue(size)
        self._thread = threading.Thread(target=self._work, name="ai-usage", daemon=True)
        self._thread.start()

    def put(self, call: CallUsage) -> None:
        try:
            self._queue.put_nowait(call)
        except queue.Full:
            logger.warning("AI call usage not recorded: the queue is full")

    def flush(self) -> None:
        """Waits until every row put so far is written or given up on (tests)."""
        self._queue.join()

    def close(self, timeout: float = 2.0) -> None:
        """Writes what is queued (for at most `timeout` s), then stops the thread."""
        try:
            self._queue.put(None, timeout=timeout)
        except queue.Full:
            return
        self._thread.join(timeout)

    def _work(self) -> None:
        while True:
            call = self._queue.get()
            try:
                if call is None:
                    return
                self._write(call)
            except Exception as exc:
                logger.warning("Couldn't record an AI call's usage: %s", type(exc).__name__)
            finally:
                self._queue.task_done()


_recorder: Recorder | None = None


def install(recorder: Recorder) -> None:
    global _recorder
    _recorder = recorder


def uninstall() -> None:
    global _recorder
    recorder, _recorder = _recorder, None
    if recorder is not None:
        recorder.close()


def record(**fields: Any) -> None:
    """Records a finished call (`call_usage`'s arguments) if a recorder is installed. Never
    raises and never waits."""
    recorder = _recorder
    if recorder is None:
        return
    try:
        recorder.put(call_usage(**fields))
    except Exception as exc:
        logger.warning("Couldn't record an AI call's usage: %s", type(exc).__name__)


def insert(conn: Conn, call: CallUsage) -> None:
    conn.execute(
        "insert into ai_calls (at, kind, model, effort, max_tokens, input_tokens, output_tokens,"
        " cache_read_tokens, cache_write_tokens, stop_reason, cost, recipe_id, version_id, demo)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            call.at,
            call.kind,
            call.model,
            call.effort,
            call.max_tokens,
            call.input_tokens,
            call.output_tokens,
            call.cache_read_tokens,
            call.cache_write_tokens,
            call.stop_reason,
            call.cost,
            call.recipe_id,
            call.version_id,
            call.demo,
        ),
    )


def database_writer(database: Database) -> Callable[[CallUsage], None]:
    def write(call: CallUsage) -> None:
        # Short: a busy pool holds this one writer (and the rows behind it) at most this long.
        with database.connection(timeout=1.0) as conn:
            insert(conn, call)

    return write


def delete_old(conn: Conn) -> int:
    """Delete rows older than KEPT_DAYS. Returns how many."""
    cursor = conn.execute(
        "delete from ai_calls where at < now() - make_interval(days => %s)", (KEPT_DAYS,)
    )
    return cursor.rowcount
