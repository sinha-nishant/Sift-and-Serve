"""The Level rewrite (spec-reader-chat §3.7, §5.3, §6.8, §9.2, §14.1 Level states), on the
brownie, with the real async AI client pointed at a fake OpenRouter and the `chat_calls` rows and
the keeping faked (`test_chat_turn`'s fakes). The routes run it against recipes-dev in
test_chat_routes.py.

The chat: at Hobbyist the Reader has no sieve (e24, Reference r16), so the turn drops it, adds a
whisk (e26, numbered r28 after Beginner's own r27) and rewrites Step 5.1 with it. Beginner's
Step 5.1 still names the sieve; its rewrite must drop {r16} and use {r28}.
"""

import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from chat_brownie import EQUIPMENT, REF, SPARE_EQUIPMENT, ready_copy, version_content
from chat_fakes import CHAT_COST, CHAT_OUTPUT_TOKENS, FakeAsyncOpenRouter, answer_reply, status_reply
from test_chat_prompt import op_name
from test_chat_turn import COUNTS, FREE, FakeKeeper, FakeLedger, pieces

from recipes_api import chat_blob
from recipes_api.chat_edits import Applied, apply_turn, new_level_states, next_level_states, parse_new_refs, parse_ops
from recipes_api.chat_prompt import FAILED_NOTE, REWRITE_SYSTEM
from recipes_api.chat_rewrite import (
    expected_refs,
    refusal,
    rewrite_parts,
    rewrite_prompt,
    source_level,
    try_rewrite,
)
from recipes_api.chat_turn import AnonymousKeeper, Ask, ChatState, Turn, open_call

CONTENT = version_content()
CALL_ID = 9
KEY = "test-signing-key"
SIEVE, WHISK = EQUIPMENT["sieve"], SPARE_EQUIPMENT[0]
WHISK_REF = "r28"

HOBBYIST_TURN = [
    {"op": "drop_equipment", "equipment": SIEVE},
    {"op": "add_equipment", "equipment": WHISK, "name": "whisk", "ref": "n1"},
    {"op": "step_text", "place": "5.1", "text": "Use a {n1} to mix in the {r17} rather than adding it all at once."},
]
GOOD = [{"op": "step_text", "place": "5.1", "text": f"Use a {{{WHISK_REF}}} to stir in the {{r17}} a little at a time. This helps avoid clumps."}]
# Still names the dropped sieve, and leaves out the whisk.
BAD = [{"op": "step_text", "place": "5.1", "text": "If you have a {r16}, sift in the {r17} a little at a time."}]


def chatted(level: str = "hobbyist", ops: Sequence[dict[str, Any]] = HOBBYIST_TURN) -> ChatState:
    """The chat after one message at `level` whose edits applied."""
    parsed = parse_ops(ops)
    applied = apply_turn(ready_copy(), CONTENT, parsed, parse_new_refs([]), level, 1.0)
    assert isinstance(applied, Applied), applied
    states = next_level_states(new_level_states(), level, parsed)
    turn: dict[str, Any] = {"kind": "message", "level": level, "text": "I don't have a sieve.", "recipe_now": "", "answer": "{}",
            "note": None, "options": [], "tapped": None, "step_edits": True}
    return ChatState(11, CONTENT, applied.copy, states, [turn])


def rewrite_answer(edits: Sequence[dict[str, Any]]) -> str:
    return json.dumps({"edits": list(edits), "new_refs": []})


class Run:
    def __init__(self, openrouter: FakeAsyncOpenRouter, parts: list[dict[str, Any]], ledger: FakeLedger, keeper: Any) -> None:
        self.openrouter, self.parts, self.ledger, self.keeper = openrouter, parts, ledger, keeper

    @property
    def types(self) -> list[str]:
        return [p["type"] for p in self.parts]

    def data(self, name: str) -> Any:
        return next(p["data"] for p in self.parts if p["type"] == f"data-{name}")


def run(replies: list[Any], chat: ChatState | None = None, keeper: Any = None, target: str = "beginner") -> Run:
    openrouter = FakeAsyncOpenRouter(replies)
    ai = openrouter.client()
    chat = chat or chatted()
    ask = Ask("rewrite", target, target, 1.0, target)
    ledger, keeper = FakeLedger(), keeper or FakeKeeper()

    async def go() -> list[dict[str, Any]]:
        p = rewrite_prompt(chat, target, 1.0)
        opened = await open_call(ai, p)
        turn = Turn(ai, ledger, keeper, chat, ask, p, CALL_ID, dict(COUNTS), opened)
        return [part async for part in rewrite_parts(turn)]

    return Run(openrouter, asyncio.run(go()), ledger, keeper)


# ---------- the source Level and when a rewrite may run ----------


def test_the_source_is_the_level_of_the_latest_turn_with_step_edits() -> None:
    states = {"hobbyist": "own_edits", "beginner": "none", "expert": "own_edits"}
    turns = [
        {"kind": "message", "level": "expert", "step_edits": True},
        {"kind": "message", "level": "hobbyist", "step_edits": True},
        {"kind": "message", "level": "expert", "step_edits": False},
        {"kind": "rewrite", "level": "beginner", "step_edits": False},
    ]
    assert source_level(turns, states) == "hobbyist"


def test_a_chat_turns_row_says_its_step_edits_through_its_applied_ops() -> None:
    states = {"hobbyist": "none", "beginner": "own_edits", "expert": "none"}
    rows = [
        {"kind": "message", "level": "beginner", "applied": True, "edits": [], "retry_edits": BAD, "findings": {"chosen": "retry"}},
        {"kind": "tap", "level": "hobbyist", "applied": False, "edits": BAD, "retry_edits": BAD, "findings": {"chosen": None}},
    ]
    assert source_level(rows, states) == "beginner"
    assert source_level([], new_level_states()) is None


@pytest.mark.parametrize(
    ("state", "allowed"), [("none", True), ("stale", True), ("own_edits", False), ("rewritten", False)]
)
def test_a_rewrite_runs_only_at_none_or_stale(state: str, allowed: bool) -> None:
    chat = chatted()
    chat.level_states["beginner"] = state
    assert (refusal(chat, "beginner") is None) is allowed


def test_a_rewrite_needs_step_edits_at_another_level() -> None:
    no_steps = chatted(ops=[{"op": "drop_equipment", "equipment": SIEVE}])
    assert refusal(no_steps, "beginner") is not None
    assert refusal(chatted(), "hobbyist") is not None
    assert refusal(chatted(), None) is not None


# ---------- the expected References ----------


def test_an_added_reference_used_at_the_source_is_expected_and_a_dropped_ones_is_not() -> None:
    chat = chatted()
    want = expected_refs(CONTENT, chat.copy, "beginner", "hobbyist")
    assert WHISK_REF in want
    assert REF["sieve"] not in want
    # The rest of Beginner's own Method, its own wait included.
    assert {REF["flour"], REF["beginner_wait"], REF["bake"]} <= want


def test_a_dropped_lines_reference_is_not_expected() -> None:
    ops = [{"op": "drop_line", "line": "i43"}, {"op": "step_text", "place": "3.1", "text": "In a separate large heat-proof bowl, add the {r7}."}]
    chat = chatted(ops=ops)
    assert REF["coconut_oil"] not in expected_refs(CONTENT, chat.copy, "beginner", "hobbyist")


def test_a_passing_rewrite_writes_the_targets_method_from_its_original() -> None:
    chat = chatted()
    tried = try_rewrite(chat, "beginner", "hobbyist", 1.0, GOOD, [])
    assert tried.checked.passed and tried.applied is not None
    method = tried.applied.copy["methods"]["beginner"]
    assert method[4]["substeps"][0] == GOOD[0]["text"]
    # Beginner's own Sub-step and wait are kept.
    assert method[4]["substeps"][1] == "Whisk the {r15} for {r27} so it is even."
    assert tried.applied.copy["methods"]["hobbyist"] == chat.copy["methods"]["hobbyist"]


def test_keeping_a_dropped_items_reference_or_leaving_out_the_added_one_fails() -> None:
    tried = try_rewrite(chatted(), "beginner", "hobbyist", 1.0, BAD, [])
    assert not tried.checked.passed
    assert tried.checked.hard["invented_links"] == ["{r16} can't be used at this Level"]
    assert tried.checked.hard["missing_links"] == [f"{{{WHISK_REF}}} must stay in the steps"]


def test_a_rewrite_may_only_send_step_ops() -> None:
    tried = try_rewrite(chatted(), "beginner", "hobbyist", 1.0, [{"op": "drop_line", "line": "i41"}], [])
    assert "not_step_op" in tried.checked.hard
    kept = try_rewrite(chatted(), "beginner", "hobbyist", 1.0, [{"op": "keep", "place": "3"}], [])
    assert "not_step_op" in kept.checked.hard


def test_the_rewrite_call_sends_the_rewrite_system_and_input_with_step_ops_only() -> None:
    p = rewrite_prompt(chatted(), "beginner", 1.0)
    assert p.system[0]["text"] == REWRITE_SYSTEM
    text = p.messages[0]["content"][0]["text"]  # type: ignore[index]
    assert "Target: the Beginner Level" in text and "How the chat changed the Steps at the Hobbyist Level" in text
    ops = p.schema["properties"]["edits"]["items"]["anyOf"]
    assert {op_name(o) for o in ops} == {"step_text", "change_time"}
    step_text = next(o for o in ops if op_name(o) == "step_text")
    assert step_text["properties"]["op"]["enum"] == ["step_text", "step"]


# ---------- the stream ----------


def test_a_passing_rewrite_sends_start_its_edits_and_finish_and_sets_rewritten() -> None:
    result = run([answer_reply(pieces(rewrite_answer(GOOD)))])

    assert result.types == ["start", "data-chat-edits", "finish"]
    assert result.parts[0]["messageMetadata"] == COUNTS
    assert result.data("chat-edits")["levels"] == ["beginner"]
    record, chat_copy, states = result.keeper.kept[-1]
    assert (record.kind, record.level, record.applied, record.note) == ("rewrite", "beginner", True, None)
    assert states == {"hobbyist": "own_edits", "beginner": "rewritten", "expert": "none"}
    assert chat_copy is not None and chat_copy["methods"]["beginner"][4]["substeps"][0] == GOOD[0]["text"]
    assert result.ledger.ended == [(CALL_ID, "done", True, CHAT_COST, CHAT_OUTPUT_TOKENS)]


def test_a_failed_first_answer_gets_one_uncounted_retry() -> None:
    result = run([answer_reply([rewrite_answer(BAD)]), answer_reply([rewrite_answer(GOOD)])])

    assert result.types == ["start", "data-chat-edits", "finish"]
    assert result.ledger.retries == [CALL_ID]
    assert result.ledger.ended[0][:3] == (101, "done", False)
    assert result.ledger.ended[-1][:3] == (CALL_ID, "done", True)
    record = result.keeper.kept[-1][0]
    assert record.findings["chosen"] == "retry" and record.retry_edits == GOOD


def test_two_failures_drop_the_rewrite_leave_the_state_and_are_free() -> None:
    result = run([answer_reply([rewrite_answer(BAD)]), answer_reply([rewrite_answer(BAD)])])

    assert result.types == ["start", "data-edits-failed", "message-metadata", "finish"]
    assert result.parts[-2]["messageMetadata"] == FREE
    record, chat_copy, states = result.keeper.kept[-1]
    assert (record.applied, record.note, chat_copy, states) == (False, FAILED_NOTE, None, None)
    assert result.ledger.ended[-1][:3] == (CALL_ID, "done", False)


def test_a_retry_that_fails_to_answer_drops_the_rewrite() -> None:
    result = run([answer_reply([rewrite_answer(BAD)]), status_reply(400)])
    assert result.types == ["start", "data-edits-failed", "message-metadata", "finish"]


def test_an_anonymous_rewrite_gets_a_new_blob_with_the_state() -> None:
    chat = chatted()
    keeper = AnonymousKeeper(KEY, "k3y", chat, clock=lambda: datetime(2026, 12, 12, tzinfo=UTC))
    result = run([answer_reply([rewrite_answer(GOOD)])], chat=chat, keeper=keeper)

    assert result.types == ["start", "data-chat-edits", "data-chat-state", "finish"]
    blob = chat_blob.verify(result.data("chat-state")["blob"], KEY)
    assert blob["level_states"]["beginner"] == "rewritten"
    assert [t["kind"] for t in blob["turns"]] == ["message", "rewrite"]


def test_an_anonymous_failed_rewrite_still_gets_a_blob() -> None:
    chat = chatted()
    keeper = AnonymousKeeper(KEY, "k3y", chat)
    result = run([answer_reply([rewrite_answer(BAD)]), answer_reply([rewrite_answer(BAD)])], chat=chat, keeper=keeper)
    assert result.types == ["start", "data-edits-failed", "data-chat-state", "message-metadata", "finish"]
    assert chat_blob.verify(result.data("chat-state")["blob"], KEY)["level_states"]["beginner"] == "none"


# ---------- staleness after a rewrite (§9.2) ----------


def rewritten() -> dict[str, str]:
    return {"hobbyist": "own_edits", "beginner": "rewritten", "expert": "none"}


def test_a_later_step_edit_at_another_level_makes_a_rewrite_stale() -> None:
    ops = parse_ops([{"op": "step_text", "place": "1", "text": "Line the {r4} with {r5}, pressing it in."}])
    assert next_level_states(rewritten(), "hobbyist", ops)["beginner"] == "stale"


@pytest.mark.parametrize("op", [{"op": "drop_line", "line": "i52"}, {"op": "drop_equipment", "equipment": EQUIPMENT["rack"]}])
def test_a_later_drop_makes_a_rewrite_stale(op: dict[str, Any]) -> None:
    assert next_level_states(rewritten(), "beginner", parse_ops([op]))["beginner"] == "stale"


def test_own_edits_never_go_stale() -> None:
    ops = parse_ops([{"op": "drop_line", "line": "i52"}, {"op": "step_text", "place": "1", "text": "Line the {r4} with {r5}."}])
    after = next_level_states(rewritten(), "expert", ops)
    assert after == {"hobbyist": "own_edits", "beginner": "stale", "expert": "own_edits"}


def test_a_stale_level_is_rewritten_again_from_its_original() -> None:
    chat = chatted()
    passed = try_rewrite(chat, "beginner", "hobbyist", 1.0, GOOD, [])
    assert passed.applied is not None
    stale = ChatState(11, CONTENT, passed.applied.copy, {**rewritten(), "beginner": "stale"}, chat.turns)
    again = [{"op": "step_text", "place": "1", "text": "Line the {r4} with {r5} first."}]
    tried = try_rewrite(stale, "beginner", "hobbyist", 1.0, [*GOOD, *again], [])
    assert tried.applied is not None
    method = tried.applied.copy["methods"]["beginner"]
    assert method[0]["text"] == again[0]["text"] and method[4]["substeps"][0] == GOOD[0]["text"]
    # A rewrite that leaves Step 5.1 as the Original fails: it still names the sieve.
    assert not try_rewrite(stale, "beginner", "hobbyist", 1.0, again, []).checked.passed


# ---------- after a Step rewritten whole (§6.3 `step`) ----------

WHOLE_FIVE: list[dict[str, Any]] = [
    {"op": "drop_equipment", "equipment": SIEVE},
    {"op": "add_equipment", "equipment": WHISK, "name": "whisk", "ref": "n1"},
    {"op": "step", "place": "5", "text": "In a separate bowl, mix together the {r15}.", "substeps": ["Use a {n1} to mix in the {r17}.", "Scrape the bowl."]},
]


def test_the_rewrite_input_shows_a_whole_step_edit_as_the_whole_step() -> None:
    text = rewrite_prompt(chatted(ops=WHOLE_FIVE), "beginner", 1.0).messages[0]["content"][0]["text"]  # type: ignore[index]
    assert "5 (whole)" in text and "Scrape the bowl." in text


def test_a_level_rewrite_after_a_whole_step_edit_may_rewrite_the_step_whole_or_by_place() -> None:
    chat = chatted(ops=WHOLE_FIVE)
    # Dropping Beginner's own wait ({r27}, its 5.2) fails cleanly, as any rewrite that loses it.
    lost = [{"op": "step", "place": "5", "text": "Get a bowl.", "substeps": [f"Use a {{{WHISK_REF}}} to stir in the {{r17}}.", "Scrape the bowl."]}]
    assert try_rewrite(chat, "beginner", "hobbyist", 1.0, lost, []).checked.hard == {"missing_links": ["{r27} must stay in the steps"]}
    subs = [f"Use a {{{WHISK_REF}}} to stir in the {{r17}}.", "Scrape the bowl.", "Whisk the {r15} for {r27} so it is even."]
    whole = [{"op": "step", "place": "5", "text": "Get a bowl.", "substeps": subs}]
    tried = try_rewrite(chat, "beginner", "hobbyist", 1.0, whole, [])
    assert tried.checked.passed and tried.applied is not None, tried.checked.as_dict()
    assert tried.applied.copy["methods"]["beginner"][4]["substeps"] == whole[0]["substeps"]
    # step_text needs no Technique rule here: the rewrite works on any place of the target.
    by_place = [{"op": "step_text", "place": "5.1", "text": f"Use a {{{WHISK_REF}}} to stir in the {{r17}}."}]
    assert try_rewrite(chat, "beginner", "hobbyist", 1.0, by_place, []).checked.passed


def _microwave_three(level: str) -> dict[str, Any]:
    """Step 3 at `level` with its water Sub-steps (the pot of water, {r9}; the glass-bowl
    time, {r10}) swapped for the microwave."""
    subs = CONTENT["revisions"][level]["method"][2]["substeps"] if level != "hobbyist" else CONTENT["recipe"]["method"][2]["substeps"]
    melt = "Microwave the bowl in short bursts, stirring between each, until the {r7} has melted."
    return {"op": "step", "place": "3", "text": "Make the {r6}.", "substeps": [subs[0], melt, subs[4]]}


def test_references_the_source_left_out_on_purpose_are_not_expected_at_the_target() -> None:
    # Hobbyist drops the water Sub-steps of Step 3: {r9} and {r10} go on purpose.
    chat = chatted(ops=[_microwave_three("hobbyist")])
    want = expected_refs(CONTENT, chat.copy, "beginner", "hobbyist")
    assert "r9" not in want and "r10" not in want and {"r11", "r12", "r27"} <= want
    for target in ("beginner", "expert"):
        tried = try_rewrite(chat, target, "hobbyist", 1.0, [_microwave_three(target)], [])
        assert tried.checked.passed, (target, tried.checked.as_dict())
    # Any other loss still fails: the thermometer's Sub-step ({r12}, {r11}) dropped too.
    no_thermometer = {**_microwave_three("expert"), "substeps": _microwave_three("expert")["substeps"][:2]}
    lost = try_rewrite(chat, "expert", "hobbyist", 1.0, [no_thermometer], [])
    assert lost.checked.hard == {"missing_links": ["{r11} must stay in the steps", "{r12} must stay in the steps"]}
