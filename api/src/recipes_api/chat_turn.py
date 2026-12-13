"""One Recipe chat turn, from the first word to `finish` (spec-reader-chat §5.3, §6, §7.4, §7.5,
§9.3, §10.3), as an async generator of the AI SDK's stream parts (`chat_stream`).

The route decides everything that can still be a JSON error before the response starts
(`chat_api.py`), including the AI call's first event (`open_call`): a 402 or an exhausted 429
before the first byte is a JSON 503 or 429. Then `turn_parts` runs the rest, in §7.4's order:

1. `start`, with the counts with this call counted (and an anonymous chat's new `chat_key`).
2. The reply's words: `ReplyReader` reads them out of the growing JSON, `IdFilter` takes the ids
   out, and each piece goes as it comes (`text-start`, `text-delta`s, `text-end`).
3. The whole answer, checked for shape. `data-options` (labels through the id filter) and
   `data-switch-scale` (only for a Scale the Version offers, other than the Reader's).
4. Edits: applied on the copy (`chat_edits.apply_turn`) and checked (`chat_checks`), with the
   Technique spans the answer named as affected (`techniques`) and those whose Steps it changed.
   A span's Steps change only whole (`step` op, or `keep` at the Step): the applier refuses a
   `step_text` or `keep` on any other place of theirs.
   New numbers left plain in Step text go to the number review (`chat_numbers`, §7.6), an
   uncounted `chat_calls` row with `parent`: code makes each time, temperature or size it judges
   a placeholder, and the checks run again; an ingredient's amount it finds becomes a finding.
   Any other finding (`Checked.needs_retry`) gets the one edits-only retry, its own uncounted
   row, its numbers through the number review too, checked against the same named spans;
   `chat_checks.better` picks the answer applied. Both failing hard applies nothing, and the
   call is free. An answer whose ops change nothing (`keep`s, `step_text`s written out word for
   word) shows no edits and leaves the Level states as they were.
5. The turn kept (`Keeper`: the signed-in chat's rows, or an anonymous chat's new blob as a
   `data-chat-state` part), then `data-chat-edits` or `data-edits-failed`, the Keeper's parts,
   the corrected counts if the call turned out free (`message-metadata`), and `finish`.

A failure after `start` sends the corrected counts and an `error` part with the panel's copy, and
the call ends free with nothing applied or kept. A Reader who leaves (the generator cancelled)
still used the call: it ends `aborted`, counted, cost null, with the output tokens so far,
written under a shielded scope so the cancellation can't stop the write.

`Ledger` (the `chat_calls` rows) and `Keeper` are the seams; the database ones run their sync
psycopg work in a thread (`run_in_threadpool`).
"""

import json
import logging
import re
import secrets
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

import anyio
from anthropic.types import MessageParam, TextBlockParam
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from recipes_api import ai_usage, chat_blob, chat_limits
from recipes_api import chat_stream as ui
from recipes_api.ai import AIBudgetReached, AIError
from recipes_api.chat_ai import BUSY, MAX_TOKENS, AIRateLimited, ChatAI, ChatEvent, ChatResult, ChatStream, TextDelta, collect
from recipes_api.chat_checks import (
    INGREDIENT_AMOUNTS,
    AsText,
    Checked,
    RecipeRefs,
    Techniques,
    baselines,
    better,
    hard_findings,
    soft_findings,
    span_steps,
    whole_steps,
)
from recipes_api.chat_edits import (
    NEW_REF_KINDS,
    Applied,
    ChatIds,
    Content,
    Copy,
    Op,
    apply_turn,
    edits_summary,
    next_level_states,
    original_method,
    parse_new_refs,
    parse_ops,
    place_text,
    places_of,
    shown_copy,
    step_places,
    whole_step,
    written_ops,
)
from recipes_api.chat_limits import Caller, Counts
from recipes_api.chat_numbers import (
    REVIEW_MAX_TOKENS,
    REVIEW_SYSTEM,
    amount_findings,
    apply_review,
    flagged,
    review_schema,
    review_user,
    reusable,
)
from recipes_api.chat_page import copy_recipe, copy_scale, version_recipe
from recipes_api.chat_prompt import (
    FAILED_NOTE,
    PastTurn,
    UserTurn,
    edits_schema,
    messages,
    offered_scales,
    original_block,
    recipe_now,
    retry_messages,
    switch_factor,
    system_blocks,
    turn_schema,
)
from recipes_api.db import Database
from recipes_api.reader import labels_at
from recipes_api.techniques import spans_at

logger = logging.getLogger("uvicorn.error")

RESTING = "Recipe chat is resting for now. Try again later."
INTERRUPTED = "The reply was interrupted."
# Words in a Sub-step that make its rewrite worth a look (§7.3, logged only).
WARNING_WORDS = re.compile(r"\b(careful|caution|warning|hot|burn|danger)\w*", re.I)

Part = ui.Part
Labels = dict[str, dict[str, Any]]


# ---------- what a turn starts from ----------


@dataclass
class ChatState:
    """A chat as a turn finds it: its Version's content, the copy, the Level states, and the
    earlier turns as dicts (`TurnRecord.as_turn`'s shape, from `chat_turns` or the blob)."""

    version_id: int
    content: Content
    copy: Copy
    level_states: dict[str, str]
    turns: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Ask:
    """What the Reader sent: a typed message or a tapped Option's label, at a Level and Scale;
    or a Level rewrite (`chat_rewrite`) of `target`, its `text` the target's name."""

    kind: Literal["message", "tap", "rewrite"]
    text: str
    level: str
    factor: float
    target: str | None = None


def history(turns: Sequence[Mapping[str, Any]]) -> list[PastTurn]:
    """The earlier turns as the prompt resends them (rewrites aren't part of the chat's talk)."""
    return [
        PastTurn(UserTurn(t["kind"], t["text"], t["recipe_now"]), t["answer"], t.get("note"))
        for t in turns
        if t["kind"] in ("message", "tap")
    ]


def tappable(turns: Sequence[Mapping[str, Any]]) -> list[str]:
    """The Option labels a tap may name (§3.3, §5.5): the latest reply's, which are untapped by
    definition. When that turn was a tap whose edits failed, its own label too: Try again resends
    it, and the failed reply's place is taken by the new one."""
    talk = [t for t in turns if t["kind"] in ("message", "tap")]
    if not talk:
        return []
    latest = talk[-1]
    labels = list(latest.get("options") or [])
    if latest["kind"] == "tap" and latest.get("note"):
        labels.append(latest["text"])
    return labels


@dataclass(frozen=True)
class Prompt:
    ids: ChatIds
    system: list[TextBlockParam]
    messages: list[MessageParam]
    schema: dict[str, Any]
    user: UserTurn


def chat_spans(state: ChatState, level: str) -> list[dict[str, Any]]:
    """The Technique spans this chat uses at `level` (§6.2): the Version's, if it had them when
    the chat began. A Version labelled during the chat (`TechniqueLabeller.ensure`) keeps its
    chat as it started, so the schema and the cached Original block stay the same for the whole
    chat. The first answer says which: it has `techniques` only if its schema did."""
    first = next((t for t in state.turns if t.get("kind") in ("message", "tap")), None)
    if first is not None:
        try:
            began_with = "techniques" in json.loads(str(first.get("answer") or ""))
        except ValueError:
            began_with = False
        if not began_with:
            return []
    return spans_at(state.content, level)


def prompt(state: ChatState, ask: Ask) -> Prompt:
    """The call's system blocks, messages and schema (`chat_prompt`)."""
    ids = ChatIds.for_version(state.content)
    now = recipe_now(state.content, shown_copy(state.copy, state.level_states), ask.level, ask.factor)
    user = UserTurn(ask.kind, ask.text, now)
    spans = chat_spans(state, ask.level)
    return Prompt(
        ids=ids,
        system=system_blocks(original_block(state.content, ids, ask.level, ask.factor, spans)),
        messages=messages(history(state.turns), user),
        schema=turn_schema(ids, offered_scales(state.content), spans),
        user=user,
    )


# ---------- the AI call's first event, before the response starts ----------


@dataclass
class Opened:
    """A started AI call and its first event (None if it ended without one), or the error it
    failed with before any. AIBudgetReached and AIRateLimited are raised instead: the route
    answers them as JSON."""

    stream: ChatStream
    first: ChatEvent | None = None
    error: Exception | None = None


async def open_call(ai: ChatAI, p: Prompt) -> Opened:
    """Start the call and wait for its first event (its retries happen here). Raises
    AIBudgetReached or AIRateLimited, having closed the call."""
    stream = ai.stream(p.system, p.messages, p.schema)
    try:
        return Opened(stream, await stream.__anext__())
    except StopAsyncIteration:
        return Opened(stream)
    except (AIBudgetReached, AIRateLimited):
        await stream.aclose()
        raise
    except Exception as exc:  # anything else becomes the stream's error part
        return Opened(stream, error=exc)


# ---------- the seams ----------


class Ledger(Protocol):
    """A chat's `chat_calls` rows (`chat_limits`)."""

    async def end_call(
        self, call_id: int, outcome: str, *, counted: bool, cost: float | None, output_tokens: int | None
    ) -> Counts: ...

    async def start_retry(self, parent: int) -> int: ...


class DatabaseLedger:
    def __init__(self, database: Database, caller: Caller) -> None:
        self.database = database
        self.caller = caller

    async def end_call(
        self, call_id: int, outcome: str, *, counted: bool, cost: float | None, output_tokens: int | None
    ) -> Counts:
        def run() -> Counts:
            with self.database.connection() as conn:
                return chat_limits.end_call(
                    conn, self.caller, call_id, outcome, counted=counted, cost=cost, output_tokens=output_tokens
                )

        return await run_in_threadpool(run)

    async def start_retry(self, parent: int) -> int:
        def run() -> int:
            with self.database.connection() as conn:
                return chat_limits.start_retry(conn, parent)

        return await run_in_threadpool(run)


@dataclass
class TurnRecord:
    """One completed turn, for `chat_turns` or an anonymous chat's blob. `findings` is
    `{"first": ..., "retry": ..., "chosen": "first" | "retry" | None}`, and for a turn with
    edits `retried` (whether the retry was asked, even if it failed to answer) and `numbers`:
    what the number review did for each answer (`{asked, failed, placed, words, kept, amounts}`,
    or None when it wasn't asked). `edits` and `retry_edits` are as applied, the number review's
    placeholders in."""

    kind: str
    level: str
    scale: float
    text: str
    recipe_now: str
    answer: str
    could_mean: list[str]
    reply_raw: str
    reply_clean: str
    options: list[str]
    edits: list[dict[str, Any]]
    retry_edits: list[dict[str, Any]] | None
    findings: dict[str, Any]
    applied: bool
    note: str | None
    call_id: int
    # Whether the turn's applied edits wrote Steps (a Level rewrite's source, §6.8).
    step_edits: bool = False

    def as_turn(self) -> dict[str, Any]:
        """What the chat's history keeps of it (the blob's `turns` entry)."""
        return {
            "kind": self.kind,
            "level": self.level,
            "text": self.text,
            "recipe_now": self.recipe_now,
            "answer": self.answer,
            "note": self.note,
            "options": self.options,
            "tapped": None,
            "step_edits": self.step_edits,
        }


class Keeper(Protocol):
    """Keeps a completed turn, with the new copy and Level states when its edits applied.
    Answers the parts to send after `data-chat-edits` (an anonymous chat's `data-chat-state`)."""

    async def keep(self, record: TurnRecord, chat_copy: Copy | None, level_states: dict[str, str] | None) -> list[Part]: ...


def with_turn(turns: Sequence[Mapping[str, Any]], record: TurnRecord) -> list[dict[str, Any]]:
    """The turns after `record`: a tap marks the Option it tapped on the latest reply."""
    out = [dict(t) for t in turns]
    if record.kind == "tap":
        for turn in reversed(out):
            if turn["kind"] in ("message", "tap"):
                if record.text in (turn.get("options") or []):
                    turn["tapped"] = record.text
                break
    return [*out, record.as_turn()]


class AnonymousKeeper:
    """An anonymous chat keeps nothing on the server: each turn answers a new signed blob."""

    def __init__(
        self,
        signing_key: str,
        chat_key: str,
        state: ChatState,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.signing_key = signing_key
        self.chat_key = chat_key
        self.state = state
        self.clock = clock

    def blob(self, turns: list[dict[str, Any]], chat_copy: Copy, level_states: dict[str, str]) -> str:
        payload = {
            "chat_key": self.chat_key,
            "version_id": self.state.version_id,
            "copy": chat_copy,
            "turns": turns,
            "level_states": level_states,
            "issued_at": self.clock().isoformat(),
        }
        return chat_blob.sign(payload, self.signing_key)

    async def keep(self, record: TurnRecord, chat_copy: Copy | None, level_states: dict[str, str] | None) -> list[Part]:
        blob = self.blob(
            with_turn(self.state.turns, record),
            self.state.copy if chat_copy is None else chat_copy,
            self.state.level_states if level_states is None else level_states,
        )
        return [ui.data("chat-state", {"blob": blob})]


# ---------- labels and checks ----------


def page_labels(content: Content, chat_copy: Copy, level: str, factor: float) -> Labels:
    """Each Reference's words on the page at the turn's Level and Scale, from the copy."""
    version = version_recipe(content)
    revision = content["revisions"].get(level) if level != "hobbyist" else None
    added = list(revision.get("new_refs", [])) if revision else []
    return labels_at(copy_recipe(version.recipe, chat_copy), copy_scale(version, chat_copy, factor), added=added)


def page_values(content: Content, chat_copy: Copy, level: str, factor: float) -> dict[str, tuple[str, float, float]]:
    """Each time, temperature and size Reference's value at the turn's Level and Scale, from the
    copy, in the units the Recipe stores (minutes, °F, inches): what a number the review reuses
    it for must be (§7.6)."""
    version = version_recipe(content)
    revision = content["revisions"].get(level) if level != "hobbyist" else None
    added = list(revision.get("new_refs", [])) if revision else []
    scale = copy_scale(version, chat_copy, factor)
    out: dict[str, tuple[str, float, float]] = {}
    for ref in copy_recipe(version.recipe, chat_copy)["refs"]:
        if ref["kind"] in NEW_REF_KINDS:
            value = scale.references.get(ref["id"], {}).get("")
            low, high = (value.min, value.max) if value is not None else (ref["min"], ref["max"])
            out[ref["id"]] = (ref["kind"], float(low), float(high or low))
    for ref in added:  # a Revision's own, which never scale
        if ref["kind"] in NEW_REF_KINDS:
            out[ref["id"]] = (ref["kind"], float(ref["min"]), float(ref["max"] or ref["min"]))
    return out


def id_words(content: Content, chat_copy: Copy, level: str, factor: float) -> dict[str, str]:
    """What the id filter writes for each id the Reader might see mentioned: a placeholder's
    label, a line's item, an Equipment item's or group's name (dropped ones too)."""
    words = {ref: str(label["label"]) for ref, label in page_labels(content, chat_copy, level, factor).items()}
    for group in chat_copy["groups"]:
        words[group["id"]] = str(group.get("name", "")).lower()
        for line in group["lines"]:
            words[line["id"]] = str(line["item"]).lower()
    for item in chat_copy["equipment"]:
        words[item["id"]] = str(item["name"]).lower()
    return words


@dataclass
class Tried:
    """One answer's edits: their findings, and the applied copy when the applier took them."""

    checked: Checked
    ops: list[Op]
    applied: Applied | None


def try_edits(
    state: ChatState,
    level: str,
    factor: float,
    raw_edits: Sequence[Any],
    raw_new_refs: Sequence[Any],
    affected: Sequence[str] = (),
    as_text: AsText | None = None,
) -> Tried:
    """Apply an answer's edits on the copy and check them (§7.1, §7.2). Nothing is kept here.
    The edits apply to the copy as the page shows it (`shown_copy`: a stale Level's Steps are
    its Original's). The soft checks compare with the copy before this turn, so what earlier
    turns applied anyway isn't found again, and the stale words are the names this turn
    replaced. `affected` is the answer's `techniques` (the ids of the Technique spans it named):
    the coverage and span checks read them, and the spans whose places the edits changed, with
    the Equipment the chat has dropped so far.
    `as_text`: the numbers the number review judged words (§7.6), not found again."""
    try:
        ops = parse_ops(raw_edits)
        new_refs = parse_new_refs(raw_new_refs)
    except ValidationError as exc:
        return Tried(Checked(hard={"shape": [f"the edits aren't in the ops' shape: {exc.error_count()} problem(s)"]}), [], None)
    before = shown_copy(state.copy, state.level_states)
    spans = chat_spans(state, level)
    steps = {step for span in spans for step in span_steps(span)}
    result = apply_turn(before, state.content, ops, new_refs, level, factor, steps)
    original = original_method(state.content, level)
    if not isinstance(result, Applied):
        return Tried(Checked(hard=hard_findings(level, original, original, result.findings)), ops, None)
    edited = result.copy["methods"].get(level, original)
    lines = {line["id"]: line for g in before["groups"] for line in g["lines"]}
    out = set(result.copy["dropped"]["equipment"])
    dropped = [str(item["name"]) for item in result.copy["equipment"] if item["id"] in out]
    in_use = [str(item["name"]) for item in result.copy["equipment"] if item["id"] not in out]
    techniques = Techniques(spans, affected, dropped, in_use, result.places)
    op_dicts = [o.model_dump() for o in ops]
    recipe = RecipeRefs.of(result.copy)
    soft = soft_findings(
        level,
        edited,
        before["methods"].get(level, original),
        page_labels(state.content, result.copy, level, factor),
        op_dicts,
        lines,
        techniques,
        as_text,
        recipe,
    )
    return Tried(Checked(hard=hard_findings(level, edited, original, None, op_dicts, recipe), soft=soft), ops, result)


def _ops_json(raw: Sequence[Any]) -> list[dict[str, Any]]:
    """The answer's ops as kept and reviewed: a `step` op with its Sub-steps as a list (`whole_step`)."""
    return [whole_step(o) for o in raw if isinstance(o, Mapping)]


def _scale_value(factor: float) -> float | int:
    return int(factor) if factor == int(factor) else factor


def warned_substeps(content: Content, level: str, places: Sequence[str], whole: Sequence[str] = ()) -> int:
    """How many rewritten Sub-steps held a temperature or a warning (§7.3, logged for review):
    of a Step rewritten whole (`whole`), every Sub-step its Original had."""
    method = original_method(content, level)
    temperatures = {r["id"] for r in content["recipe"]["refs"] if r["kind"] == "temperature"}
    found = 0
    known = set(places_of(method))
    for place in [p for step in places for p in (step_places(method, step) if step in whole else [step])]:
        if "." not in place or place not in known:  # a Sub-step the Original doesn't have
            continue
        text = place_text(method, place)
        refs = set(re.findall(r"\{(r\d+)\}", text))
        if refs & temperatures or WARNING_WORDS.search(text):
            found += 1
    return found


# ---------- the answer ----------


class _Option(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str


class Answer(BaseModel):
    """A turn's answer (§6.2), checked for shape again on arrival."""

    model_config = ConfigDict(extra="forbid")
    could_mean: list[str]
    reply: str
    # Only in the schema when the Level has Technique spans.
    techniques: list[str] = Field(default_factory=list)
    edits: list[Any]
    new_refs: list[Any]
    options: list[_Option]
    switch_scale: str


class RetryAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: list[Any]
    new_refs: list[Any]


# ---------- the turn ----------


@dataclass
class Turn:
    """Everything one turn's stream needs, decided before the response started."""

    ai: ChatAI
    ledger: Ledger
    keeper: Keeper
    state: ChatState
    ask: Ask
    prompt: Prompt
    call_id: int
    metadata: dict[str, Any]
    opened: Opened
    on_out_of_credits: Callable[[], None] = lambda: None
    message_id: str = field(default_factory=lambda: f"msg-{secrets.token_hex(8)}")
    # Set while it runs: the id filter's words, and whether the call has been ended.
    words: dict[str, str] = field(default_factory=dict)
    ended: bool = False
    # The Recipe, for its AI calls' `ai_calls` rows.
    recipe_id: int | None = None


def stream_call(
    turn: Turn,
    kind: str,
    system: Sequence[TextBlockParam],
    messages: Sequence[MessageParam],
    schema: dict[str, Any],
    max_tokens: int = MAX_TOKENS,
) -> ChatStream:
    """One more AI call for the turn, its `ai_calls` row of `kind` with the turn's Recipe."""
    with ai_usage.scope(kind=kind, recipe_id=turn.recipe_id, version_id=turn.state.version_id):
        return turn.ai.stream(system, messages, schema, max_tokens)


class _Failed(Exception):
    """The turn can't finish: the call ends free with the panel's `text`."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text


async def _events(opened: Opened) -> AsyncIterator[ChatEvent]:
    if opened.error is not None:
        raise opened.error
    if opened.first is not None:
        yield opened.first
    async for event in opened.stream:
        yield event


async def _side_call(
    turn: Turn,
    what: str,
    kind: str,
    system: Sequence[TextBlockParam],
    messages: list[MessageParam],
    schema: dict[str, Any],
    max_tokens: int = MAX_TOKENS,
    form: type[BaseModel] | None = None,
) -> dict[str, Any] | None:
    """One more call for the turn (the edits retry, the number review): its own uncounted row
    with `parent`. Its answer as JSON, or None when it failed to answer or (with `form`) isn't
    in that form: the row then ends `failed` (logged)."""
    call_id = await turn.ledger.start_retry(turn.call_id)
    call = stream_call(turn, kind, system, messages, schema, max_tokens)
    try:
        async with call:
            _, result = await collect(call)
        if result is None:
            raise AIError(f"the {what} ended without an answer")
        answer = json.loads(result.text)
        if not isinstance(answer, dict):
            raise ValueError(f"the {what} isn't an object")
        if form is not None:
            form.model_validate(answer)
    except anyio.get_cancelled_exc_class():
        with anyio.CancelScope(shield=True):
            await turn.ledger.end_call(call_id, "aborted", counted=False, cost=None, output_tokens=call.output_tokens)
        raise
    except Exception as exc:
        if isinstance(exc, AIBudgetReached):
            turn.on_out_of_credits()
        logger.warning("Chat call %s: the %s failed: %s", turn.call_id, what, type(exc).__name__)
        await turn.ledger.end_call(call_id, "failed", counted=False, cost=call.cost, output_tokens=call.output_tokens)
        return None
    await turn.ledger.end_call(call_id, "done", counted=False, cost=call.cost, output_tokens=call.output_tokens)
    return answer


@dataclass
class Answered:
    """One answer's edits after the number review: checked, the edits as applied (the review's
    placeholders in), and what the review did (None when it wasn't asked)."""

    tried: Tried
    edits: list[dict[str, Any]]
    numbers: dict[str, Any] | None = None


async def _numbers(turn: Turn, raw_edits: Sequence[Any], raw_new_refs: Sequence[Any], affected: Sequence[str]) -> Answered:
    """An answer's edits applied and checked, its new numbers through the number review (§7.6)
    first when the checks find any: the review's fixes made (`chat_numbers.apply_review`), and
    the checks run again. A review that fails, or a fix that can't be made, leaves the text as
    written (logged) and never causes the retry; a number the review judged an ingredient's
    amount becomes an `ingredient_amounts` finding, which does."""
    state, ask = turn.state, turn.ask
    tried = try_edits(state, ask.level, ask.factor, raw_edits, raw_new_refs, affected)
    edits, new_refs = _ops_json(raw_edits), _ops_json(raw_new_refs)
    if tried.applied is None or not tried.checked.numbers:
        return Answered(tried, edits)
    before_copy = shown_copy(state.copy, state.level_states)
    original = original_method(state.content, ask.level)
    edited = tried.applied.copy["methods"].get(ask.level, original)
    before = baselines(edited, before_copy["methods"].get(ask.level, original), whole_steps(edits))
    numbers = flagged(edits, before, tried.checked.soft)
    if not numbers:
        return Answered(tried, edits)
    existing = reusable(page_labels(state.content, before_copy, ask.level, ask.factor))
    values = page_values(state.content, before_copy, ask.level, ask.factor)
    log: dict[str, Any] = {"asked": [f.label() for f in numbers], "failed": False}
    messages: list[MessageParam] = [{"role": "user", "content": [{"type": "text", "text": review_user(edits, numbers, existing)}]}]
    system: list[TextBlockParam] = [{"type": "text", "text": REVIEW_SYSTEM}]
    answer = await _side_call(turn, "number review", "chat.numbers", system, messages, review_schema(list(existing)), REVIEW_MAX_TOKENS)
    verdicts = answer.get("numbers") if answer is not None else None
    if not isinstance(verdicts, list):
        log["failed"] = True
        logger.info("Chat call %s: numbers left as written, the review failed: %s", turn.call_id, "; ".join(log["asked"]))
        return Answered(tried, edits, log)
    reviewed = apply_review(
        edits, new_refs, numbers, [v for v in verdicts if isinstance(v, Mapping)], {r: values[r] for r in existing if r in values}
    )
    again = try_edits(state, ask.level, ask.factor, reviewed.edits, reviewed.new_refs, affected, reviewed.as_text)
    if again.applied is None or (tried.checked.passed and not again.checked.passed):
        # A fix that breaks the edits (it never should): the text as written, words still cleared.
        logger.warning("Chat call %s: the number review's fixes failed the checks; not kept", turn.call_id)
        reviewed.kept += reviewed.placed
        reviewed.placed, reviewed.edits = [], edits
        again = try_edits(state, ask.level, ask.factor, edits, new_refs, affected, reviewed.as_text)
    log |= {"placed": reviewed.placed, "words": reviewed.words, "kept": reviewed.kept, "amounts": reviewed.amounts}
    if reviewed.kept:
        logger.info("Chat call %s: numbers left as written: %s", turn.call_id, "; ".join(reviewed.kept))
    if reviewed.amounts:
        # An ingredient's amount isn't the review's to place: a finding, for the retry.
        again.checked.soft[INGREDIENT_AMOUNTS] = amount_findings(reviewed.amounts)
    return Answered(again, reviewed.edits, log)


async def _retry(turn: Turn, answer_text: str, first: Checked, affected: Sequence[str] = ()) -> Answered | None:
    """The one edits-only retry (§7.5), its own uncounted row with `parent`, its numbers through
    the number review too, checked against the Technique spans the first answer named. A retry
    that fails to answer counts as no retry."""
    messages = retry_messages(turn.prompt.messages, answer_text, first.for_retry())
    raw = await _side_call(turn, "edits retry", "chat.retry", turn.prompt.system, messages, edits_schema(turn.prompt.ids), form=RetryAnswer)
    if raw is None:
        return None
    answer = RetryAnswer.model_validate(raw)
    return await _numbers(turn, answer.edits, answer.new_refs, affected)


Body = Callable[[Turn], AsyncGenerator[Part]]


async def turn_parts(turn: Turn, body: Body | None = None) -> AsyncGenerator[Part]:
    """The turn's stream parts, `start` to `finish` (or `error`). `body` sends what comes after
    `start`: a message's or tap's reply and edits by default, a Level rewrite's edits for
    `chat_rewrite`. Raising `TurnFailed` ends the call free with an `error` part; so does any
    other exception (a server error is free, §10.3), with the interrupted copy.

    A Reader who leaves ends the call `aborted`, counted. The generator learns of it either as a
    cancellation, or as GeneratorExit when it is closed (or finalized) while suspended at a
    `yield`: FastAPI's SSE producer can be cancelled while blocked sending, which leaves this
    generator suspended until it is closed."""
    stream = turn.opened.stream
    yield ui.start(turn.message_id, turn.metadata)
    try:
        async with aclosing((body or _turn_body)(turn)) as parts:
            async for part in parts:
                yield part
    except (anyio.get_cancelled_exc_class(), GeneratorExit):
        # The Reader left: the call was still used (§10.3).
        with anyio.CancelScope(shield=True):
            if not turn.ended:
                turn.ended = True
                try:
                    await turn.ledger.end_call(
                        turn.call_id, "aborted", counted=True, cost=None, output_tokens=stream.output_tokens
                    )
                except Exception as exc:
                    logger.warning("Chat call %s: couldn't record the abort: %s", turn.call_id, type(exc).__name__)
            await stream.aclose()
        raise
    except _Failed as failed:
        if not turn.ended:
            yield await _free(turn, "failed")
        yield ui.error(failed.text)
    except Exception as exc:
        logger.exception("Chat call %s: the turn failed: %s", turn.call_id, type(exc).__name__)
        if not turn.ended:
            yield await _free(turn, "failed")
        yield ui.error(INTERRUPTED)
    finally:
        with anyio.CancelScope(shield=True):
            await stream.aclose()


# For `chat_rewrite`, which runs its body inside `turn_parts`.
TurnFailed = _Failed
call_events = _events


async def _free(turn: Turn, outcome: str) -> Part:
    """End the call free and answer the corrected counts."""
    stream = turn.opened.stream
    try:
        counts = await turn.ledger.end_call(
            turn.call_id, outcome, counted=False, cost=stream.cost, output_tokens=stream.output_tokens
        )
    except Exception as exc:
        logger.warning("Chat call %s: couldn't end it: %s", turn.call_id, type(exc).__name__)
        counts = {k: v for k, v in turn.metadata.items() if k != "chat_key"}
    return ui.metadata(counts)


async def _turn_body(turn: Turn) -> AsyncGenerator[Part]:
    state, ask = turn.state, turn.ask
    stream = turn.opened.stream
    reader = ui.ReplyReader()
    turn.words = id_words(state.content, state.copy, ask.level, ask.factor)
    ids = ui.IdFilter(turn.words)
    clean: list[str] = []
    result: ChatResult | None = None
    try:
        yield ui.text_start()
        async for event in _events(turn.opened):
            if isinstance(event, TextDelta):
                piece = ids.feed(reader.feed(event.text))
                if piece:
                    clean.append(piece)
                    yield ui.text_delta(piece)
            else:
                result = event
        tail = ids.end()
        if tail:
            clean.append(tail)
            yield ui.text_delta(tail)
        yield ui.text_end()
        if result is None:
            raise AIError("the call ended without an answer")
        answer = Answer.model_validate(reader.value())
    except AIBudgetReached as exc:
        turn.on_out_of_credits()
        raise _Failed(RESTING) from exc
    except AIRateLimited as exc:
        raise _Failed(BUSY) from exc
    except (AIError, ValueError, ValidationError) as exc:
        logger.warning("Chat call %s: the reply failed: %s", turn.call_id, type(exc).__name__)
        raise _Failed(INTERRUPTED) from exc

    try:
        async for part in _after_reply(turn, result, answer, "".join(clean), ids.removed):
            yield part
    except _Failed:
        raise
    except anyio.get_cancelled_exc_class():
        raise
    except Exception as exc:
        logger.exception("Chat call %s: the turn failed after its reply: %s", turn.call_id, type(exc).__name__)
        raise _Failed(INTERRUPTED) from exc


async def _after_reply(
    turn: Turn, result: ChatResult, answer: Answer, reply_clean: str, ids_removed: int
) -> AsyncIterator[Part]:
    state, ask = turn.state, turn.ask
    stream = turn.opened.stream
    words = ids_removed
    options: list[str] = []
    for option in answer.options:
        label, removed = ui.clean_ids(option.label, turn.words)
        words += removed
        label = " ".join(label.split())
        if label and label not in options:
            options.append(label)
    if options:
        yield ui.data("options", {"options": options})
    factor = switch_factor(answer.switch_scale)
    if factor is not None and factor != ask.factor and factor in offered_scales(state.content):
        yield ui.data("switch-scale", {"scale": _scale_value(factor)})

    findings: dict[str, Any] = {"first": None, "retry": None, "chosen": None}
    edits = _ops_json(answer.edits)
    retry_edits: list[dict[str, Any]] | None = None
    new_copy: Copy | None = None
    new_states: dict[str, str] | None = None
    step_edits = False
    after: list[Part] = []
    note: str | None = None
    if answer.edits or answer.new_refs:
        affected = answer.techniques
        answered = await _numbers(turn, answer.edits, answer.new_refs, affected)
        first, edits = answered.tried, answered.edits
        findings["first"] = first.checked.as_dict()
        findings["numbers"] = {"first": answered.numbers, "retry": None}
        second: Tried | None = None
        findings["retried"] = first.checked.needs_retry
        if first.checked.needs_retry:
            retried = await _retry(turn, result.text, first.checked, affected)
            if retried is not None:
                second, retry_edits = retried.tried, retried.edits
                findings["numbers"]["retry"] = retried.numbers
            findings["retry"] = second.checked.as_dict() if second else None
        chosen = better(first.checked, second.checked if second else None)
        findings["chosen"] = chosen
        picked = first if chosen == "first" else second if chosen == "retry" else None
        written = written_ops(picked.ops, picked.applied) if picked is not None and picked.applied is not None else []
        if picked is not None and picked.applied is not None and not written:
            pass  # Only `keep`s and Steps written out word for word: nothing on the page changes.
        elif picked is not None and picked.applied is not None:
            new_copy = picked.applied.copy
            new_states = next_level_states(state.level_states, ask.level, written)
            step_edits = bool(picked.applied.places)
            after.append(ui.data("chat-edits", edits_summary(written, ask.level)))
            if picked.checked.soft_count:
                logger.info("Chat call %s: %d soft finding(s) applied anyway", turn.call_id, picked.checked.soft_count)
            warned = warned_substeps(state.content, ask.level, picked.applied.places, picked.applied.whole)
            if warned:
                logger.info("Chat call %s: rewrote %d Sub-step(s) with a temperature or warning", turn.call_id, warned)
        else:
            note = FAILED_NOTE
            after.append(ui.data("edits-failed", {}))
    elif ask.kind == "tap":
        logger.info("Chat call %s: a tap with no edits", turn.call_id)
    if words:
        logger.info("Chat call %s: %d id(s) removed from the reply", turn.call_id, words)

    record = TurnRecord(
        kind=ask.kind,
        level=ask.level,
        scale=ask.factor,
        text=ask.text,
        recipe_now=turn.prompt.user.recipe_now,
        answer=result.text,
        could_mean=list(answer.could_mean),
        reply_raw=answer.reply,
        reply_clean=reply_clean,
        options=options,
        edits=edits,
        retry_edits=retry_edits,
        findings=findings,
        applied=new_copy is not None,
        note=note,
        call_id=turn.call_id,
        step_edits=step_edits,
    )
    after += await turn.keeper.keep(record, new_copy, new_states)
    failed = note is not None
    counts = await turn.ledger.end_call(
        turn.call_id, "done", counted=not failed, cost=stream.cost, output_tokens=stream.output_tokens
    )
    turn.ended = True
    for part in after:
        yield part
    if failed:
        yield ui.metadata(counts)
    yield ui.finish()
