"""The Level rewrite (spec-reader-chat §3.7, §5.3, §6.8, §9.2): one AI call, `kind: rewrite`,
that rewrites a target Level's Steps to follow the changes a chat made at another Level.

- **The source Level** (`source_level`): the Level of the latest message or tap whose applied
  edits wrote Steps.
- **The call** (`rewrite_prompt`): `chat_prompt.REWRITE_SYSTEM` and `rewrite_input` (the target
  Level's Original Method with its placeholder table, the shared changes, the source Level's
  Steps before and after, a Step whose Sub-steps changed in number shown whole), answered with
  `rewrite_schema` (Step ops only: `step_text`, the whole-Step `step`, `change_time`). The
  target's own Method may differ from the source's (Beginner and Expert write their own), so a
  `step` there rewrites the target's Step by its own numbering; the rewrite reads no Technique
  spans, so `step_text` works on every place of the target.
- **The checks** (`try_rewrite`): the ops run through the applier on the copy with the target's
  Method back at its Original (a stale rewrite is redone from scratch), then the hard checks
  (`chat_checks.hard_findings`) and the Revision checks adapted to the chat (`expected_refs`):
  every expected Reference kept (`missing_links`), none outside it (`invented_links`). The
  expected set is the target's Original References, plus the chat-added References the source
  Level's edited Steps use, minus those of dropped lines and Equipment and those the source
  Level's edits left out on purpose (in its Original's Method, not its edited one); a Beginner Revision's
  own References stay allowed. Computed here rather than through `check_revision`, which reads
  invented links against its `hobbyist` argument only.
- **The stream** (`rewrite_parts`, inside `chat_turn.turn_parts`): `start`, then no text parts.
  A failing answer gets one retry (an uncounted row with `parent`). A pass writes the target's
  Method into the copy, sets the target `rewritten` and sends `data-chat-edits`; a second
  failure keeps nothing, ends the call free and sends `data-edits-failed` and the corrected
  counts (`message-metadata`). Either way an anonymous chat gets its `data-chat-state`, then
  `finish`.
"""

import copy
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from typing import Any

import anyio
from anthropic.types import MessageParam
from pydantic import BaseModel, ConfigDict, ValidationError

from recipes_api import ai as ai_module
from recipes_api import chat_stream as ui
from recipes_api.ai import AIBudgetReached, AIError
from recipes_api.chat_ai import BUSY, AIRateLimited, ChatResult, collect
from recipes_api.chat_checks import Checked, Findings, hard_findings
from recipes_api.chat_edits import (
    STEP_OPS,
    TEXT_OPS,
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
    revision_ref_ids,
    whole_step,
)
from recipes_api.chat_prompt import FAILED_NOTE, REWRITE_SYSTEM, UserTurn, findings_text, rewrite_input, rewrite_schema
from recipes_api.chat_turn import (
    INTERRUPTED,
    RESTING,
    ChatState,
    Part,
    Prompt,
    Turn,
    TurnFailed,
    TurnRecord,
    Tried,
    call_events,
    stream_call,
    turn_parts,
)
from recipes_api.revision_checks import placeholders

logger = logging.getLogger("uvicorn.error")

# The Level states a rewrite may start from (§3.7).
REWRITABLE = ("none", "stale")


# ---------- the source Level ----------


def _turn_step_edits(turn: Mapping[str, Any]) -> bool:
    """Whether a message's or tap's applied edits wrote Steps: the blob's `step_edits`, else
    (a `chat_turns` row) its applied op list."""
    if "step_edits" in turn:
        return bool(turn["step_edits"])
    if not turn.get("applied"):
        return False
    chosen = (turn.get("findings") or {}).get("chosen")
    edits = turn.get("retry_edits") if chosen == "retry" else turn.get("edits")
    return any(isinstance(o, Mapping) and o.get("op") in TEXT_OPS for o in edits or [])


def source_level(turns: Sequence[Mapping[str, Any]], level_states: Mapping[str, str]) -> str | None:
    """The Level whose Steps the chat edited last (§6.8): the latest message or tap with Step
    edits, else (a blob from before turns said so) any Level the chat edited; None if none."""
    for turn in reversed(turns):
        if turn["kind"] in ("message", "tap") and _turn_step_edits(turn):
            level: str = turn["level"]
            if level_states.get(level) == "own_edits":
                return level
    return next((name for name, state in level_states.items() if state == "own_edits"), None)


def refusal(state: ChatState, target: str | None) -> str | None:
    """Why a rewrite of `target` can't run (a 400 before the call), or None: the target must be
    at `none` or `stale`, and the chat must have Step edits at another Level."""
    if target is None:
        return "Name the Level to rewrite."
    if state.level_states.get(target, "none") not in REWRITABLE:
        return "These steps already have your changes."
    source = source_level(state.turns, state.level_states)
    if source is None or source == target:
        return "There are no step changes to bring to this Level."
    return None


# ---------- the expected References ----------


def _dropped_refs(chat_copy: Copy) -> set[str]:
    """The References to a dropped line or Equipment item."""
    dropped = {*chat_copy["dropped"]["lines"], *chat_copy["dropped"]["equipment"]}
    return {r["id"] for r in chat_copy["refs"] if r["kind"] in ("ingredient", "equipment") and r["target"] in dropped}


def _chat_added_refs(content: Content, chat_copy: Copy) -> set[str]:
    version = {r["id"] for r in content["recipe"]["refs"]}
    return {r["id"] for r in chat_copy["refs"] if r["id"] not in version}


def expected_refs(content: Content, chat_copy: Copy, target: str, source: str) -> set[str]:
    """The References the target Level's rewritten Method must use (§6.8): its Original's, plus
    the chat-added ones the source Level's edited Steps use, minus those of dropped lines and
    Equipment, and minus those the source Level's own edits left out on purpose (in its
    Original, not in its edited Method: the water of a water bath the chat swapped for a
    microwave). Any other loss still counts."""
    want = placeholders(original_method(content, target))
    source_original = original_method(content, source)
    source_method = chat_copy["methods"].get(source) or source_original
    used_added = placeholders(source_method) & _chat_added_refs(content, chat_copy)
    left_out = placeholders(source_original) - placeholders(source_method)
    return (want | used_added) - _dropped_refs(chat_copy) - left_out


def link_findings(content: Content, chat_copy: Copy, edited: Sequence[Mapping[str, Any]], target: str, source: str) -> Findings:
    """`missing_links` and `invented_links`, as `check_revision` names them, against the
    expected set; the target's own Revision References (Beginner's) stay allowed."""
    want = expected_refs(content, chat_copy, target, source)
    got = placeholders([dict(step) for step in edited])
    allowed = want | set(revision_ref_ids(content, target))

    def key(ref: str) -> int:
        return int(ref[1:])

    found: Findings = {
        "missing_links": [f"{{{r}}} must stay in the steps" for r in sorted(want - got, key=key)],
        "invented_links": [f"{{{r}}} can't be used at this Level" for r in sorted(got - allowed, key=key)],
    }
    return {name: items for name, items in found.items() if items}


# ---------- applying and checking one answer ----------


def _from_original(chat_copy: Copy, target: str) -> Copy:
    """The copy with the target's Method back at its Original, so a stale rewrite is redone."""
    out = copy.deepcopy(chat_copy)
    out["methods"].pop(target, None)
    return out


def try_rewrite(
    state: ChatState, target: str, source: str, factor: float, raw_edits: Sequence[Any], raw_new_refs: Sequence[Any]
) -> Tried:
    """Apply a rewrite's ops and check them (§6.8). Nothing is kept here. A passing answer's
    copy always holds the target's Method, edited or not."""
    try:
        ops = parse_ops(raw_edits)
        new_refs = parse_new_refs(raw_new_refs)
    except ValidationError as exc:
        return Tried(Checked(hard={"shape": [f"the edits aren't in the ops' shape: {exc.error_count()} problem(s)"]}), [], None)
    original = original_method(state.content, target)
    not_steps = [f"{o.op} isn't a step op; send step_text, step or change_time only" for o in ops if o.op not in STEP_OPS]
    if not_steps:
        return Tried(Checked(hard={"not_step_op": not_steps}), ops, None)
    result = apply_turn(_from_original(state.copy, target), state.content, ops, new_refs, target, factor)
    if not isinstance(result, Applied):
        return Tried(Checked(hard=hard_findings(target, original, original, result.findings)), ops, None)
    result.copy["methods"].setdefault(target, copy.deepcopy(original))
    edited = result.copy["methods"][target]
    hard = hard_findings(target, edited, original) | link_findings(state.content, result.copy, edited, target, source)
    return Tried(Checked(hard=hard), ops, result)


# ---------- the call ----------


def rewrite_prompt(state: ChatState, target: str, factor: float) -> Prompt:
    """The rewrite call's system block, message and schema."""
    source = source_level(state.turns, state.level_states)
    if source is None:
        raise ValueError("no Step edits to rewrite from")
    ids = ChatIds.for_version(state.content)
    text = rewrite_input(state.content, state.copy, target, source, factor)
    return Prompt(
        ids=ids,
        system=ai_module.cached_system(REWRITE_SYSTEM),
        messages=[{"role": "user", "content": [{"type": "text", "text": text}]}],
        schema=rewrite_schema(ids),
        user=UserTurn("rewrite", target, text),
    )


def _retry_messages(messages: Sequence[MessageParam], answer: str, findings: Findings) -> list[MessageParam]:
    question = (
        "Your step ops could not be applied as they were. What was wrong:\n"
        f"{findings_text(findings)}\n\n"
        "Send the step ops again, fixed."
    )
    return [
        *messages,
        {"role": "assistant", "content": [{"type": "text", "text": answer}]},
        {"role": "user", "content": [{"type": "text", "text": question}]},
    ]


class RewriteAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: list[Any]
    new_refs: list[Any]


def _ops_json(raw: Sequence[Any]) -> list[dict[str, Any]]:
    """The answer's ops as kept and reviewed: a `step` op with its Sub-steps as a list (`whole_step`)."""
    return [whole_step(o) for o in raw if isinstance(o, Mapping)]


async def _retry(turn: Turn, target: str, source: str, answer_text: str, first: Checked) -> tuple[Tried | None, list[dict[str, Any]] | None]:
    """The one retry (§6.8): its own uncounted row with `parent`. A retry that fails to answer
    counts as no retry."""
    retry_id = await turn.ledger.start_retry(turn.call_id)
    call = stream_call(turn, "chat.rewrite", turn.prompt.system, _retry_messages(turn.prompt.messages, answer_text, first.as_dict()), turn.prompt.schema)
    try:
        async with call:
            _, result = await collect(call)
        if result is None:
            raise AIError("the retry ended without an answer")
        answer = RewriteAnswer.model_validate(json.loads(result.text))
    except anyio.get_cancelled_exc_class():
        with anyio.CancelScope(shield=True):
            await turn.ledger.end_call(retry_id, "aborted", counted=False, cost=None, output_tokens=call.output_tokens)
        raise
    except Exception as exc:
        if isinstance(exc, AIBudgetReached):
            turn.on_out_of_credits()
        logger.warning("Chat call %s: the rewrite's retry failed: %s", turn.call_id, type(exc).__name__)
        await turn.ledger.end_call(retry_id, "failed", counted=False, cost=call.cost, output_tokens=call.output_tokens)
        return None, None
    await turn.ledger.end_call(retry_id, "done", counted=False, cost=call.cost, output_tokens=call.output_tokens)
    tried = try_rewrite(turn.state, target, source, turn.ask.factor, answer.edits, answer.new_refs)
    return tried, _ops_json(answer.edits)


async def _rewrite_body(turn: Turn) -> AsyncGenerator[Part]:
    state, ask = turn.state, turn.ask
    target = ask.target or ask.level
    source = source_level(state.turns, state.level_states)
    if source is None:
        raise TurnFailed(INTERRUPTED)
    result: ChatResult | None = None
    try:
        async for event in call_events(turn.opened):
            if isinstance(event, ChatResult):
                result = event
        if result is None:
            raise AIError("the call ended without an answer")
        answer = RewriteAnswer.model_validate(json.loads(result.text))
    except AIBudgetReached as exc:
        turn.on_out_of_credits()
        raise TurnFailed(RESTING) from exc
    except AIRateLimited as exc:
        raise TurnFailed(BUSY) from exc
    except (AIError, ValueError, ValidationError) as exc:
        logger.warning("Chat call %s: the rewrite failed: %s", turn.call_id, type(exc).__name__)
        raise TurnFailed(INTERRUPTED) from exc

    try:
        async for part in _after_answer(turn, target, source, result, answer):
            yield part
    except (TurnFailed, anyio.get_cancelled_exc_class()):
        raise
    except Exception as exc:
        logger.exception("Chat call %s: the rewrite failed after its answer: %s", turn.call_id, type(exc).__name__)
        raise TurnFailed(INTERRUPTED) from exc


async def _after_answer(turn: Turn, target: str, source: str, result: ChatResult, answer: RewriteAnswer) -> AsyncIterator[Part]:
    state, ask = turn.state, turn.ask
    stream = turn.opened.stream
    findings: dict[str, Any] = {"first": None, "retry": None, "chosen": None}
    first = try_rewrite(state, target, source, ask.factor, answer.edits, answer.new_refs)
    findings["first"] = first.checked.as_dict()
    picked: Tried | None = first if first.checked.passed and first.applied is not None else None
    retry_edits: list[dict[str, Any]] | None = None
    if picked is None:
        second, retry_edits = await _retry(turn, target, source, result.text, first.checked)
        findings["retry"] = second.checked.as_dict() if second else None
        if second is not None and second.checked.passed and second.applied is not None:
            picked = second
    findings["chosen"] = None if picked is None else "first" if picked is first else "retry"

    new_copy: Copy | None = None
    new_states: dict[str, str] | None = None
    after: list[Part] = []
    if picked is not None and picked.applied is not None:
        ops: list[Op] = picked.ops
        new_copy = picked.applied.copy
        new_states = next_level_states(state.level_states, target, ops, rewrite_target=target)
        summary = edits_summary(ops, target)
        summary["levels"] = [target]
        after.append(ui.data("chat-edits", summary))
    else:
        after.append(ui.data("edits-failed", {}))
    record = TurnRecord(
        kind="rewrite",
        level=target,
        scale=ask.factor,
        text=target,
        recipe_now=turn.prompt.user.recipe_now,
        answer=result.text,
        could_mean=[],
        reply_raw="",
        reply_clean="",
        options=[],
        edits=_ops_json(answer.edits),
        retry_edits=retry_edits,
        findings=findings,
        applied=new_copy is not None,
        note=None if new_copy is not None else FAILED_NOTE,
        call_id=turn.call_id,
    )
    after += await turn.keeper.keep(record, new_copy, new_states)
    failed = new_copy is None
    counts = await turn.ledger.end_call(
        turn.call_id, "done", counted=not failed, cost=stream.cost, output_tokens=stream.output_tokens
    )
    turn.ended = True
    for part in after:
        yield part
    if failed:
        yield ui.metadata(counts)
    yield ui.finish()


def rewrite_parts(turn: Turn) -> AsyncGenerator[Part]:
    """A Level rewrite's stream parts (§5.3): `start`, `data-chat-edits` or `data-edits-failed`,
    an anonymous chat's `data-chat-state`, the corrected counts when it failed, `finish`."""
    return turn_parts(turn, _rewrite_body)
