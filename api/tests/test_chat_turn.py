"""One chat turn's stream, start to finish (spec-reader-chat §5.3, §6.7, §7.4, §7.5, §9.3,
§10.3, §14.1 Stream contract), on the brownie, with the real async AI client pointed at a fake
OpenRouter and the `chat_calls` rows and the turn's keeping faked. No database: the routes'
tests (test_chat_routes.py) run the same turns against recipes-dev."""

import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from chat_brownie import EQUIPMENT, LINE, REF, SPANS, ready_copy, version_content, with_spans
from chat_fakes import CHAT_COST, CHAT_OUTPUT_TOKENS, FakeAsyncOpenRouter, answer_reply, failing_stream_reply, status_reply

from recipes_api import chat_blob
from recipes_api.ai import AIBudgetReached
from recipes_api.chat_ai import AIRateLimited
from recipes_api.chat_edits import Applied, Copy, apply_turn, new_copy, new_level_states, original_method, parse_new_refs, parse_ops, place_text
from recipes_api.chat_prompt import FAILED_NOTE
from recipes_api.chat_turn import (
    INTERRUPTED,
    RESTING,
    AnonymousKeeper,
    Ask,
    ChatState,
    Opened,
    Turn,
    TurnRecord,
    history,
    open_call,
    prompt,
    tappable,
    try_edits,
    turn_parts,
    with_turn,
)

CONTENT = version_content()
COUNTS = {"chat_used": 3, "chat_limit": 10, "day_used": 5, "day_limit": 15, "next_free_in_hours": None}
FREE = {**COUNTS, "chat_used": 2, "day_used": 4}
CALL_ID = 7
KEY = "test-signing-key"

SIEVE = EQUIPMENT["sieve"]
WHISK_STEP = {"op": "step_text", "place": "5.1", "text": "Whisk the {r17} in rather than adding it all at once. This helps avoid clumps."}
DROP_SIEVE = {"op": "drop_equipment", "equipment": SIEVE}
DROP_PAN = {"op": "drop_equipment", "equipment": EQUIPMENT["pan"]}
MIXTURE_FIXED = {"op": "step_text", "place": "3.3", "text": "Put the saucepan on the stove and heat the water. Set the bowl on top. Stir the {r7} and {r8}."}


def same(*places: str) -> list[dict[str, Any]]:
    """Hobbyist places written out word for word."""
    hobbyist = original_method(CONTENT, "hobbyist")
    return [{"op": "step_text", "place": p, "text": place_text(hobbyist, p)} for p in places]


def answer(
    reply: str = "You can skip the sieve.",
    *,
    edits: Sequence[dict[str, Any]] = (),
    options: Sequence[str] = (),
    switch_scale: str = "none",
    could_mean: Sequence[str] = (SIEVE,),
    techniques: Sequence[str] | None = None,
) -> str:
    affected = {} if techniques is None else {"techniques": list(techniques)}
    return json.dumps(
        {
            "could_mean": list(could_mean),
            "reply": reply,
            **affected,
            "edits": list(edits),
            "new_refs": [],
            "options": [{"label": label} for label in options],
            "switch_scale": switch_scale,
        }
    )


def pieces(text: str, size: int = 9) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def retry_answer(edits: Sequence[dict[str, Any]]) -> str:
    return json.dumps({"edits": list(edits), "new_refs": []})


class FakeLedger:
    def __init__(self) -> None:
        self.ended: list[tuple[int, str, bool, float | None, int | None]] = []
        self.retries: list[int] = []

    async def end_call(
        self, call_id: int, outcome: str, *, counted: bool, cost: float | None, output_tokens: int | None
    ) -> dict[str, int | None]:
        self.ended.append((call_id, outcome, counted, cost, output_tokens))
        return dict(COUNTS) if counted else dict(FREE)

    async def start_retry(self, parent: int) -> int:
        self.retries.append(parent)
        return 100 + len(self.retries)


class FakeKeeper:
    def __init__(self) -> None:
        self.kept: list[tuple[TurnRecord, Copy | None, dict[str, str] | None]] = []

    async def keep(self, record: TurnRecord, chat_copy: Copy | None, level_states: dict[str, str] | None) -> list[Any]:
        self.kept.append((record, chat_copy, level_states))
        return []


def state(turns: list[dict[str, Any]] | None = None) -> ChatState:
    return ChatState(11, CONTENT, ready_copy(), new_level_states(), turns or [])


class Run:
    def __init__(self, openrouter: FakeAsyncOpenRouter, parts: list[dict[str, Any]], ledger: FakeLedger, keeper: Any, emails: list[str]) -> None:
        self.openrouter = openrouter
        self.parts = parts
        self.ledger = ledger
        self.keeper = keeper
        self.emails = emails

    @property
    def types(self) -> list[str]:
        return [p["type"] for p in self.parts]

    def data(self, name: str) -> Any:
        return next(p["data"] for p in self.parts if p["type"] == f"data-{name}")

    @property
    def text(self) -> str:
        return "".join(p["delta"] for p in self.parts if p["type"] == "text-delta")

    @property
    def record(self) -> TurnRecord:
        kept: TurnRecord = self.keeper.kept[-1][0]
        return kept


def run(
    replies: list[Any],
    ask: Ask | None = None,
    chat: ChatState | None = None,
    keeper: Any = None,
) -> Run:
    openrouter = FakeAsyncOpenRouter(replies)
    ai = openrouter.client()
    chat = chat or state()
    ask = ask or Ask("message", "I don't have a sieve.", "hobbyist", 1.0)
    ledger, keeper = FakeLedger(), keeper or FakeKeeper()
    emails: list[str] = []

    async def go() -> list[dict[str, Any]]:
        p = prompt(chat, ask)
        opened = await open_call(ai, p)
        turn = Turn(ai, ledger, keeper, chat, ask, p, CALL_ID, dict(COUNTS), opened, lambda: emails.append("402"))
        return [part async for part in turn_parts(turn)]

    return Run(openrouter, asyncio.run(go()), ledger, keeper, emails)


# ---------- a message with no edits ----------


def test_a_message_with_no_edits_streams_its_reply_in_order_and_counts() -> None:
    result = run([answer_reply(pieces(answer(options=["Skip the sieve", "Use a whisk instead"])))])

    assert result.types[0] == "start" and result.types[1] == "text-start"
    assert set(result.types[2:-3]) == {"text-delta"}
    assert result.types[-3:] == ["text-end", "data-options", "finish"]
    assert result.parts[0]["messageMetadata"] == COUNTS
    assert result.text == "You can skip the sieve."
    assert result.data("options") == {"options": ["Skip the sieve", "Use a whisk instead"]}
    assert result.ledger.ended == [(CALL_ID, "done", True, CHAT_COST, CHAT_OUTPUT_TOKENS)]
    record = result.record
    assert (record.kind, record.text, record.applied, record.note) == ("message", "I don't have a sieve.", False, None)
    assert record.reply_clean == "You can skip the sieve." and record.options == ["Skip the sieve", "Use a whisk instead"]
    assert json.loads(record.answer)["reply"] == "You can skip the sieve."
    assert record.recipe_now == "No changes yet."
    assert result.keeper.kept[-1][1:] == (None, None)


def test_the_reply_streams_as_it_comes_not_at_the_end() -> None:
    result = run([answer_reply(pieces(answer(reply="One two three four five six seven."), 4))])

    deltas = [p["delta"] for p in result.parts if p["type"] == "text-delta"]
    assert len(deltas) > 3


def test_ids_never_reach_the_reader_in_the_reply_or_the_options() -> None:
    reply = f"Skip the sieve ({SIEVE}) and whisk the {{{REF['flour']}}} instead."
    result = run([answer_reply(pieces(answer(reply=reply, options=[f"Use {{{REF['sieve']}}} anyway"]), 3))])

    assert result.text == "Skip the sieve and whisk the all-purpose flour instead."
    assert result.data("options") == {"options": ["Use sieve anyway"]}
    assert result.record.reply_raw == reply


# ---------- edits ----------


def test_a_tap_that_edits_applies_them_and_says_what_changed() -> None:
    earlier = [{"kind": "message", "text": "I don't have a sieve.", "recipe_now": "No changes yet.", "answer": "{}", "note": None, "options": ["Use a whisk instead"], "tapped": None}]
    result = run(
        [answer_reply(pieces(answer(reply="Done.", edits=[DROP_SIEVE, WHISK_STEP])))],
        Ask("tap", "Use a whisk instead", "hobbyist", 1.0),
        state(earlier),
    )

    assert result.types[-3:] == ["text-end", "data-chat-edits", "finish"]
    assert result.data("chat-edits") == {
        "lines": {"changed": 0, "added": 0, "removed": 0},
        "equipment": {"added": 0, "removed": 1},
        "levels": ["hobbyist"],
    }
    record, chat_copy, level_states = result.keeper.kept[-1]
    assert record.applied and record.findings["chosen"] == "first"
    assert chat_copy is not None and chat_copy["dropped"]["equipment"] == [SIEVE]
    assert level_states == {"hobbyist": "own_edits", "beginner": "none", "expert": "none"}
    assert result.openrouter.bodies()[0]["messages"][-1]["content"][-1]["text"].endswith("Reader tapped your option: Use a whisk instead")
    assert result.ledger.retries == []


def test_a_soft_finding_then_a_clean_retry_applies_the_retry_uncounted() -> None:
    written_out = {**WHISK_STEP, "text": "Whisk the all-purpose flour in rather than adding it all at once."}
    result = run(
        [
            answer_reply(pieces(answer(reply="Done.", edits=[DROP_SIEVE, written_out]))),
            answer_reply([retry_answer([DROP_SIEVE, WHISK_STEP])]),
        ]
    )

    assert result.types[-2:] == ["data-chat-edits", "finish"]
    assert result.ledger.retries == [CALL_ID]
    assert result.ledger.ended == [(101, "done", False, CHAT_COST, CHAT_OUTPUT_TOKENS), (CALL_ID, "done", True, CHAT_COST, CHAT_OUTPUT_TOKENS)]
    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.findings["chosen"] == "retry" and "placeholder_written_out" in record.findings["first"]
    assert record.retry_edits == [DROP_SIEVE, WHISK_STEP]
    assert chat_copy is not None and chat_copy["methods"]["hobbyist"][4]["substeps"][0] == WHISK_STEP["text"]
    retry_request = result.openrouter.bodies()[1]
    assert set(retry_request["output_config"]["format"]["schema"]["properties"]) == {"edits", "new_refs"}


# ---------- the number review (§7.6) ----------

BURSTS = "Microwave on medium power in 20-30 second bursts, stirring well after each one."


def step(place: str, text: str) -> dict[str, Any]:
    return {"op": "step_text", "place": place, "text": text}


def judged(*numbers: dict[str, Any]) -> str:
    return json.dumps({"numbers": list(numbers)})


def amount(n: int, kind: str, low: float, high: float, unit: str, fixed_text: str, existing: str = "") -> dict[str, Any]:
    return {"n": n, "is_amount": True, "kind": kind, "min": low, "max": high, "unit": unit, "existing": existing, "fixed_text": fixed_text}


def not_amount(n: int) -> dict[str, Any]:
    return {"n": n, "is_amount": False, "kind": "duration", "min": 0, "max": 0, "unit": "", "existing": "", "fixed_text": ""}


def substep(chat_copy: Copy | None, place: str) -> str:
    assert chat_copy is not None
    return place_text(chat_copy["methods"]["hobbyist"], place)


def test_digits_in_a_step_go_to_the_number_review_which_makes_a_new_reference_and_no_retry() -> None:
    result = run(
        [
            answer_reply(pieces(answer(reply="Microwave it.", edits=[step("3.2", BURSTS)]))),
            answer_reply([judged(amount(1, "duration", 20, 30, "sec", "Microwave on medium power in {new} bursts, stirring well after each one."))]),
        ]
    )

    assert result.types[-2:] == ["data-chat-edits", "finish"]
    # One more call, the review's, uncounted like the retry; no retry.
    assert result.ledger.retries == [CALL_ID]
    assert result.ledger.ended == [(101, "done", False, CHAT_COST, CHAT_OUTPUT_TOKENS), (CALL_ID, "done", True, CHAT_COST, CHAT_OUTPUT_TOKENS)]
    record, chat_copy, _ = result.keeper.kept[-1]
    # The next free id after every Reference of the copy and the Revisions (Beginner's r27).
    assert substep(chat_copy, "3.2") == "Microwave on medium power in {r28} bursts, stirring well after each one."
    assert chat_copy is not None and chat_copy["refs"][-1] == {
        "id": "r28", "kind": "duration", "target": "", "fraction": 0.0, "min": 20 / 60, "max": 0.5, "unit": "min", "convection": 0.0,
    }  # fmt: skip
    assert record.findings["first"] == {} and record.findings["chosen"] == "first" and record.findings["retry"] is None
    assert record.findings["numbers"]["first"]["placed"] == ["step 3.2: “20-30” → {n1}"]
    assert record.edits == [step("3.2", "Microwave on medium power in {n1} bursts, stirring well after each one.")]
    review = result.openrouter.bodies()[1]
    assert set(review["output_config"]["format"]["schema"]["properties"]) == {"numbers"}
    existing = review["output_config"]["format"]["schema"]["properties"]["numbers"]["items"]["properties"]["existing"]["enum"]
    assert existing == ["", REF["melt_time"], REF["melt_temperature"], REF["oven"], REF["bake"]]
    asked = review["messages"][0]["content"][0]["text"]
    assert f"step 3.2: {BURSTS}" in asked and "1. step 3.2: “20-30”" in asked
    assert "{r11} = 95–115°F (35–46°C) (temperature)" in asked
    assert "NUMBERS LEFT PLAIN" in review["system"][0]["text"]


def test_a_number_the_review_judges_not_an_amount_stays_as_written_with_no_finding_or_retry() -> None:
    text = "Microwave at 50% power, stirring well after each burst."
    result = run([answer_reply(pieces(answer(reply="Microwave it.", edits=[step("3.2", text)]))), answer_reply([judged(not_amount(1))])])

    assert result.ledger.retries == [CALL_ID]
    record, chat_copy, _ = result.keeper.kept[-1]
    assert substep(chat_copy, "3.2") == text
    assert record.findings["first"] == {} and record.findings["numbers"]["first"]["words"] == ["step 3.2: “50”"]


def test_a_number_with_an_existing_references_value_reuses_it() -> None:
    text = "Heat until the mixture reads 95-115°F on the thermometer."
    fixed = "Heat until the mixture reads {new} on the thermometer."
    result = run(
        [
            answer_reply(pieces(answer(reply="Done.", edits=[step("3.2", text)]))),
            answer_reply([judged(amount(1, "temperature", 95, 115, "F", fixed, existing=REF["melt_temperature"]))]),
        ]
    )

    _, chat_copy, _ = result.keeper.kept[-1]
    assert substep(chat_copy, "3.2") == "Heat until the mixture reads {r11} on the thermometer."
    assert chat_copy is not None and len(chat_copy["refs"]) == len(ready_copy()["refs"])


def test_a_new_temperature_is_stored_in_fahrenheit_like_an_imported_one() -> None:
    text = "Warm the oven to 180°C, then turn it off."
    result = run(
        [
            answer_reply(pieces(answer(reply="Done.", edits=[step("3.2", text)]))),
            answer_reply([judged(amount(1, "temperature", 180, 180, "C", "Warm the oven to {new}, then turn it off."))]),
        ]
    )

    _, chat_copy, _ = result.keeper.kept[-1]
    assert substep(chat_copy, "3.2") == "Warm the oven to {r28}, then turn it off."
    assert chat_copy is not None and chat_copy["refs"][-1] == {
        "id": "r28", "kind": "temperature", "target": "", "fraction": 0.0, "min": 356, "max": 356, "unit": "F", "convection": 0.0,
    }  # fmt: skip


def test_a_fix_whose_text_doesnt_match_the_step_is_not_made_and_never_retried() -> None:
    result = run(
        [
            answer_reply(pieces(answer(reply="Microwave it.", edits=[step("3.2", BURSTS)]))),
            answer_reply([judged(amount(1, "duration", 20, 30, "sec", "Microwave in {new} bursts."))]),
        ]
    )

    assert result.ledger.retries == [CALL_ID]
    record, chat_copy, _ = result.keeper.kept[-1]
    assert substep(chat_copy, "3.2") == BURSTS
    assert "stray_digits" in record.findings["first"] and record.findings["chosen"] == "first"
    assert record.findings["numbers"]["first"]["kept"] == ["step 3.2: “20-30”: its fixed text didn't match the Step"]


def test_a_review_that_fails_keeps_the_text_as_written_with_no_retry() -> None:
    result = run([answer_reply(pieces(answer(reply="Microwave it.", edits=[step("3.2", BURSTS)]))), status_reply(400)])

    assert result.ledger.retries == [CALL_ID]
    assert result.ledger.ended[0][:3] == (101, "failed", False)
    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.applied and substep(chat_copy, "3.2") == BURSTS
    assert record.findings["numbers"]["first"]["failed"] is True and record.findings["retry"] is None


def test_a_retrys_new_numbers_go_through_the_number_review_too() -> None:
    result = run(
        [
            answer_reply(pieces(answer(reply="Done.", edits=[DROP_PAN]))),
            answer_reply([retry_answer([step("3.2", BURSTS)])]),
            answer_reply([judged(amount(1, "duration", 20, 30, "seconds", "Microwave on medium power in {new} bursts, stirring well after each one."))]),
        ]
    )

    assert result.ledger.retries == [CALL_ID, CALL_ID]
    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.findings["chosen"] == "retry" and record.findings["retry"] == {}
    assert substep(chat_copy, "3.2") == "Microwave on medium power in {r28} bursts, stirring well after each one."
    assert record.retry_edits == [step("3.2", "Microwave on medium power in {n1} bursts, stirring well after each one.")]
    # The retry wasn't asked about the numbers: code handles those.
    assert "digits" not in result.openrouter.bodies()[1]["messages"][-1]["content"][0]["text"]


def test_both_answers_failing_hard_apply_nothing_and_the_call_is_free() -> None:
    result = run(
        [
            answer_reply(pieces(answer(reply="Done.", edits=[DROP_PAN]))),
            answer_reply([retry_answer([DROP_PAN])]),
        ]
    )

    assert result.types[-4:] == ["text-end", "data-edits-failed", "message-metadata", "finish"]
    assert result.data("edits-failed") == {}
    assert result.parts[-2]["messageMetadata"] == FREE
    record, chat_copy, level_states = result.keeper.kept[-1]
    assert (record.applied, record.note, chat_copy, level_states) == (False, FAILED_NOTE, None, None)
    assert "base_pan" in record.findings["first"] and record.findings["chosen"] is None
    assert result.ledger.ended[-1] == (CALL_ID, "done", False, CHAT_COST, CHAT_OUTPUT_TOKENS)


def test_a_retry_that_fails_to_answer_leaves_the_first_answers_findings() -> None:
    result = run([answer_reply(pieces(answer(reply="Done.", edits=[DROP_PAN]))), status_reply(400)])

    assert "data-edits-failed" in result.types
    assert result.ledger.ended[0][:3] == (101, "failed", False)
    # Fix G: it was asked, though it failed.
    assert result.record.findings["retried"] is True and result.record.findings["retry"] is None


def test_a_retry_answer_not_in_its_form_ends_its_row_failed() -> None:
    # Fix E: JSON, but not the retry's form.
    result = run([answer_reply(pieces(answer(reply="Done.", edits=[DROP_PAN]))), answer_reply([json.dumps({"edits": []})])])

    assert result.ledger.ended[0][:3] == (101, "failed", False)
    assert "data-edits-failed" in result.types and result.record.findings["retried"] is True


def test_an_ingredients_amount_the_review_finds_gets_the_retry() -> None:
    # Fix B: "2 eggs" isn't placed or taken as words: it stays, and the retry is asked about it.
    text = "Beat in 2 eggs, one at a time."
    fixed = step("3.2", "Beat in the eggs, one at a time.")
    result = run(
        [
            answer_reply(pieces(answer(reply="Beat them in.", edits=[step("3.2", text)]))),
            answer_reply([judged({**amount(1, "ingredient_amount", 2, 2, "", ""), "fixed_text": ""})]),
            answer_reply([retry_answer([fixed])]),
        ]
    )

    assert result.ledger.retries == [CALL_ID, CALL_ID]
    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.findings["first"]["ingredient_amounts"] == [
        "step 3.2: “2” is an ingredient's amount written out; use its line's placeholder instead"
    ]
    assert record.findings["numbers"]["first"]["amounts"] == ["step 3.2: “2”"]
    assert "ingredient_amounts" in result.openrouter.bodies()[2]["messages"][-1]["content"][0]["text"]
    assert record.findings["chosen"] == "retry" and substep(chat_copy, "3.2") == fixed["text"]


def test_a_reused_reference_with_another_value_becomes_a_new_one() -> None:
    # Fix C: the melt temperature is 95–115°F; a review reusing it for 120°F isn't taken.
    text = "Heat until the mixture reads 120°F on the thermometer."
    fixed = "Heat until the mixture reads {new} on the thermometer."
    result = run(
        [
            answer_reply(pieces(answer(reply="Done.", edits=[step("3.2", text)]))),
            answer_reply([judged(amount(1, "temperature", 120, 120, "F", fixed, existing=REF["melt_temperature"]))]),
        ]
    )

    _, chat_copy, _ = result.keeper.kept[-1]
    assert substep(chat_copy, "3.2") == "Heat until the mixture reads {r28} on the thermometer."
    assert chat_copy is not None and chat_copy["refs"][-1]["min"] == 120


# ---------- switch_scale (§9.3) ----------


@pytest.mark.parametrize(
    ("value", "at", "sent"),
    [("2", 1.0, {"scale": 2}), ("2", 2.0, None), ("1", 2.0, {"scale": 1}), ("none", 1.0, None), ("0.5", 1.0, None)],
)
def test_switch_scale_is_sent_only_for_an_offered_scale_other_than_the_current(value: str, at: float, sent: Any) -> None:
    result = run([answer_reply([answer(reply="The 2x bakes in a 9x13.", switch_scale=value)])], Ask("message", "I only have a 9x13 pan.", "hobbyist", at))

    parts = [p["data"] for p in result.parts if p["type"] == "data-switch-scale"]
    assert parts == ([sent] if sent else [])


# ---------- failures during the stream ----------


@pytest.mark.parametrize(
    ("reply", "text", "emails"),
    [
        (lambda: failing_stream_reply(['{"could_mean": [], "reply": "You can'], "billing_error"), RESTING, ["402"]),
        (lambda: failing_stream_reply(['{"could_mean": [], "reply": "You can'], "rate_limit_error"), "The chat is busy. Try again in a minute.", []),
        (lambda: failing_stream_reply(['{"could_mean": [], "reply": "You can'], "overloaded_error"), INTERRUPTED, []),
        (lambda: answer_reply(['{"could_mean": [], "reply": "You can'], stop_reason="max_tokens"), INTERRUPTED, []),
        (lambda: answer_reply(['{"could_mean": [], "reply": "You can", "edits": "no"}']), INTERRUPTED, []),
    ],
)
def test_a_failure_during_the_stream_ends_with_corrected_counts_then_an_error(reply: Any, text: str, emails: list[str]) -> None:
    result = run([reply()])

    assert result.types[-2:] == ["message-metadata", "error"]
    assert result.parts[-2]["messageMetadata"] == FREE
    assert result.parts[-1] == {"type": "error", "errorText": text}
    assert result.ledger.ended[-1][:3] == (CALL_ID, "failed", False)
    assert result.keeper.kept == []
    assert result.emails == emails
    assert "finish" not in result.types


def test_a_429_is_retried_before_the_first_text_delta_and_not_after() -> None:
    before = run([status_reply(429), answer_reply([answer()])])
    assert before.types[-1] == "finish" and before.openrouter.waits == [2.0]

    after = run([failing_stream_reply(['{"could_mean": [], "reply": "Yo'], "rate_limit_error"), answer_reply([answer()])])
    assert after.types[-1] == "error" and len(after.openrouter.requests) == 1


# ---------- before the first byte ----------


@pytest.mark.parametrize(("replies", "error"), [([status_reply(402)], AIBudgetReached), ([status_reply(429)] * 3, AIRateLimited)])
def test_a_402_or_an_exhausted_429_before_the_first_byte_is_raised_for_json(replies: list[Any], error: type[Exception]) -> None:
    openrouter = FakeAsyncOpenRouter(replies)
    chat = state()

    async def go() -> Opened:
        return await open_call(openrouter.client(), prompt(chat, Ask("message", "Hi", "hobbyist", 1.0)))

    with pytest.raises(error):
        asyncio.run(go())


def test_another_error_before_the_first_byte_becomes_the_streams_error() -> None:
    result = run([status_reply(400)])

    assert result.types == ["start", "text-start", "message-metadata", "error"]
    assert result.parts[-1]["errorText"] == INTERRUPTED


# ---------- the Reader leaves ----------


def test_a_reader_who_leaves_used_the_call_with_its_tokens_so_far() -> None:
    openrouter = FakeAsyncOpenRouter([answer_reply(pieces(answer(reply="A long reply that goes on and on."), 5))])
    ai = openrouter.client()
    ledger, keeper, chat = FakeLedger(), FakeKeeper(), state()
    ask = Ask("message", "Hi", "hobbyist", 1.0)

    async def go() -> None:
        p = prompt(chat, ask)
        turn = Turn(ai, ledger, keeper, chat, ask, p, CALL_ID, dict(COUNTS), await open_call(ai, p))
        parts = turn_parts(turn)
        async for part in parts:
            if part["type"] == "text-delta":
                break
        with pytest.raises(asyncio.CancelledError):
            await parts.athrow(asyncio.CancelledError())

    asyncio.run(go())

    assert len(ledger.ended) == 1
    call_id, outcome, counted, cost, tokens = ledger.ended[0]
    assert (call_id, outcome, counted, cost) == (CALL_ID, "aborted", True, None)
    assert tokens is not None and tokens > 0
    assert keeper.kept == []


def test_a_reader_who_leaves_while_the_stream_is_suspended_still_used_the_call() -> None:
    # FastAPI's SSE producer can be cancelled while blocked sending: the generator is then
    # closed (GeneratorExit) at its `yield`, never cancelled inside it.
    openrouter = FakeAsyncOpenRouter([answer_reply(pieces(answer(reply="A long reply that goes on and on."), 5))])
    ai = openrouter.client()
    ledger, keeper, chat = FakeLedger(), FakeKeeper(), state()
    ask = Ask("message", "Hi", "hobbyist", 1.0)

    async def go() -> None:
        p = prompt(chat, ask)
        turn = Turn(ai, ledger, keeper, chat, ask, p, CALL_ID, dict(COUNTS), await open_call(ai, p))
        parts = turn_parts(turn)
        async for part in parts:
            if part["type"] == "text-delta":
                break
        await parts.aclose()

    asyncio.run(go())

    assert [e[:4] for e in ledger.ended] == [(CALL_ID, "aborted", True, None)]
    assert keeper.kept == []


def test_any_other_error_in_the_turn_ends_the_call_free_with_an_error() -> None:
    openrouter = FakeAsyncOpenRouter([answer_reply([answer()])])
    ai = openrouter.client()
    ledger, keeper, chat = FakeLedger(), FakeKeeper(), state()
    ask = Ask("message", "Hi", "hobbyist", 1.0)

    async def go() -> list[dict[str, Any]]:
        p = prompt(chat, ask)
        opened = await open_call(ai, p)
        opened.error = RuntimeError("not an AI error")
        turn = Turn(ai, ledger, keeper, chat, ask, p, CALL_ID, dict(COUNTS), opened)
        return [part async for part in turn_parts(turn)]

    parts = asyncio.run(go())

    assert [p["type"] for p in parts][-2:] == ["message-metadata", "error"]
    assert parts[-1]["errorText"] == INTERRUPTED
    assert [e[:3] for e in ledger.ended] == [(CALL_ID, "failed", False)]


# ---------- edits on top of earlier turns ----------


def applied(chat_copy: Copy, ops: list[dict[str, Any]], level: str = "hobbyist") -> Copy:
    result = apply_turn(chat_copy, CONTENT, parse_ops(ops), parse_new_refs([]), level, 1.0)
    assert isinstance(result, Applied), result
    return result.copy


BUTTER: dict[str, Any] = {
    "op": "change_line",
    "line": LINE["coconut_oil"],
    "item": "Butter",
    "prep_note": "",
    "measures": [{"kind": "weight", "min": 113, "max": 113, "unit": "g"}, {"kind": "volume", "min": 0.5, "max": 0.5, "unit": "cup"}],
    "liquid": False,
}
BUTTER_STEP = {"op": "step_text", "place": "3.3", "text": "Heat the water. Set the bowl on top. Stir the {r7} and the melted butter."}


def test_a_step_edit_at_a_stale_level_starts_from_its_original_steps() -> None:
    stale = applied(ready_copy(), [{"op": "step_text", "place": "1", "text": "An old rewrite of step one."}], "beginner")
    chat = ChatState(11, CONTENT, stale, {"hobbyist": "own_edits", "beginner": "stale", "expert": "none"}, [])
    ask = Ask("message", "Change step 2.", "beginner", 1.0)

    assert "An old rewrite" not in prompt(chat, ask).user.recipe_now
    tried = try_edits(chat, "beginner", 1.0, [{"op": "step_text", "place": "2", "text": "A new step two."}], [])

    assert tried.applied is not None
    method = tried.applied.copy["methods"]["beginner"]
    original = original_method(CONTENT, "beginner")
    assert method[0] == original[0]
    assert method[1]["text"] == "A new step two." and method[2:] == original[2:]


def test_findings_an_earlier_turn_applied_anyway_are_not_found_again() -> None:
    earlier = applied(ready_copy(), [{"op": "step_text", "place": "7", "text": "Bake for 30 minutes."}])
    chat = ChatState(11, CONTENT, earlier, {"hobbyist": "own_edits", "beginner": "none", "expert": "none"}, [])

    tried = try_edits(chat, "hobbyist", 1.0, [BUTTER, MIXTURE_FIXED, *same("3.1", "3.2", "3.4", "3.5")], [])

    assert tried.checked.clean, tried.checked.as_dict()


def test_stale_words_are_the_name_this_turn_replaced_not_the_originals() -> None:
    earlier = applied(ready_copy(), [BUTTER, BUTTER_STEP])
    chat = ChatState(11, CONTENT, earlier, {"hobbyist": "own_edits", "beginner": "none", "expert": "none"}, [])

    new_amount = try_edits(chat, "beginner", 1.0, [{**BUTTER, "measures": [{"kind": "weight", "min": 120, "max": 120, "unit": "g"}, {"kind": "volume", "min": 0.5, "max": 0.5, "unit": "cup"}]}], [])
    assert new_amount.checked.soft == {}

    olive_oil = try_edits(chat, "hobbyist", 1.0, [{**BUTTER, "item": "Olive oil"}], [])
    assert "step 3.3: still says “butter”, which this turn changed" in olive_oil.checked.soft["stale_words"]
    assert not any("coconut oil" in item for item in olive_oil.checked.soft["stale_words"])


# ---------- Technique spans ----------

SPANNED = with_spans(CONTENT)
NO_SAUCEPAN = Ask("message", "I don't have a saucepan.", "hobbyist", 1.0)
STEP3 = CONTENT["recipe"]["method"][2]
STEP5 = CONTENT["recipe"]["method"][4]
# The water bath rewritten whole for a microwave: 3.4 dropped, 3.5 moved up (§6.3 `step`).
MICROWAVE = {
    "op": "step",
    "place": "3",
    "text": STEP3["text"],
    "substeps": [
        STEP3["substeps"][0],
        "Microwave the bowl in short bursts, stirring between each.",
        "Stir the {r7} and {r8} until smooth.",
        STEP3["substeps"][4],
    ],
}
KEEP3 = {"op": "keep", "place": "3"}


def spanned(turns: list[dict[str, Any]] | None = None) -> ChatState:
    return ChatState(11, SPANNED, ready_copy(), new_level_states(), turns or [])


def test_a_level_with_spans_lists_them_by_whole_step_and_asks_which_the_change_affects() -> None:
    result = run([answer_reply(pieces(answer(techniques=[])))], NO_SAUCEPAN, spanned())

    body = result.openrouter.bodies()[0]
    schema = body["output_config"]["format"]["schema"]
    assert list(schema["properties"])[:3] == ["could_mean", "reply", "techniques"]
    assert schema["properties"]["techniques"]["items"]["enum"] == ["t1", "t2"]
    assert "t1: melt chocolate over a water bath; Steps 3; relies on" in json.dumps(body["system"])
    assert "t2: sift the flour; Steps 5; relies on" in json.dumps(body["system"])


def test_a_step_of_an_affected_span_left_out_gets_the_retry_naming_it() -> None:
    sift = {"op": "step", "place": "5", "text": STEP5["text"], "substeps": ["Whisk in the {r17}."]}
    first = answer(reply="Use the microwave, and whisk.", techniques=["t1", "t2"], edits=[MICROWAVE])
    result = run([answer_reply(pieces(first)), answer_reply([retry_answer([MICROWAVE, sift])])], NO_SAUCEPAN, spanned())

    retry_text = result.openrouter.bodies()[1]["messages"][-1]["content"][-1]["text"]
    assert "- coverage: Step 5 wasn't addressed: rewrite it whole with a step op, or keep it if it stays right for the change" in retry_text
    assert "Step 3 wasn't" not in retry_text
    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.findings["first"]["coverage"] and record.findings["chosen"] == "retry"
    assert record.applied and chat_copy is not None
    assert chat_copy["methods"]["hobbyist"][2]["substeps"] == MICROWAVE["substeps"]
    assert chat_copy["methods"]["hobbyist"][4]["substeps"] == ["Whisk in the {r17}."]


def test_a_step_text_inside_a_technique_step_is_refused_and_retried_as_a_whole_step() -> None:
    parts = [{"op": "step_text", "place": "3.2", "text": "Microwave the bowl in short bursts, stirring between each."}]
    first = answer(reply="Use the microwave.", techniques=["t1"], edits=parts)
    result = run([answer_reply(pieces(first)), answer_reply([retry_answer([MICROWAVE])])], NO_SAUCEPAN, spanned())

    retry_text = result.openrouter.bodies()[1]["messages"][-1]["content"][-1]["text"]
    assert "- technique_step: step_text 3.2: Step 3 is part of a technique, so it changes only whole" in retry_text
    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.findings["chosen"] == "retry" and record.applied and chat_copy is not None
    assert len(chat_copy["methods"]["hobbyist"][2]["substeps"]) == 4


def test_a_whole_step_rewrite_needs_no_retry_and_reads_as_its_steps_edit() -> None:
    first = answer(reply="Use the microwave.", techniques=["t1"], edits=[MICROWAVE])
    result = run([answer_reply(pieces(first))], NO_SAUCEPAN, spanned())

    record, chat_copy, level_states = result.keeper.kept[-1]
    assert "coverage" not in json.dumps(record.findings) and len(result.openrouter.bodies()) == 1
    assert record.applied and chat_copy is not None and level_states is not None
    assert chat_copy["methods"]["hobbyist"][2]["substeps"] == MICROWAVE["substeps"]
    assert level_states["hobbyist"] == "own_edits"


def test_an_edited_step_outside_every_span_needs_no_retry() -> None:
    # Step 7 is in no span, and no span is named: nothing more is asked.
    first = answer(reply="Preheat.", techniques=[], edits=[step("7", "Preheat the oven to {r19} now.")])
    result = run([answer_reply(pieces(first))], NO_SAUCEPAN, spanned())

    record, _, _ = result.keeper.kept[-1]
    assert "coverage" not in json.dumps(record.findings) and len(result.openrouter.bodies()) == 1
    assert record.applied and record.findings["retried"] is False


def test_a_changed_step_makes_its_span_affected_though_the_answer_named_none() -> None:
    # Fix H: Step 3 really changes, so the water bath is affected; the span over 3 and 5 asks for 5.
    spans = [{**SPANS[0], "places": ["3", "5"]}]
    chat = ChatState(11, with_spans(CONTENT, spans), ready_copy(), new_level_states(), [])
    first = answer(reply="Use the microwave.", techniques=[], edits=[MICROWAVE])
    result = run([answer_reply(pieces(first)), answer_reply([retry_answer([MICROWAVE, {"op": "keep", "place": "5"}])])], NO_SAUCEPAN, chat)

    record, _, _ = result.keeper.kept[-1]
    assert record.findings["first"]["coverage"] == [
        "Step 5 wasn't addressed: rewrite it whole with a step op, or keep it if it stays right for the change"
    ]
    assert record.findings["chosen"] == "retry" and record.findings["retry"] == {}


def test_an_answer_of_keeps_only_changes_nothing() -> None:
    keeps = [KEEP3, {"op": "keep", "place": "5"}]
    result = run([answer_reply(pieces(answer(reply="Your saucepan steps are fine.", techniques=[], edits=keeps)))], NO_SAUCEPAN, spanned())

    assert "data-chat-edits" not in result.types and "data-edits-failed" not in result.types
    record, chat_copy, level_states = result.keeper.kept[-1]
    assert not record.applied and chat_copy is None and level_states is None


def test_keeps_and_steps_written_out_word_for_word_change_nothing() -> None:
    # Fix I: no op changed anything, so no edits landed and the Level stays as it was.
    edits = [{"op": "step", "place": "3", "text": STEP3["text"], "substeps": list(STEP3["substeps"])}, {"op": "keep", "place": "5"}]
    result = run([answer_reply(pieces(answer(reply="Your steps are fine.", techniques=["t1"], edits=edits)))], NO_SAUCEPAN, spanned())

    assert "data-chat-edits" not in result.types and "data-edits-failed" not in result.types
    record, chat_copy, level_states = result.keeper.kept[-1]
    assert not record.applied and not record.step_edits and chat_copy is None and level_states is None


NO_SIEVE = Ask("message", "I don't have a sieve.", "hobbyist", 1.0)


def test_a_dropped_tool_left_in_the_span_is_a_soft_finding_applied_anyway_after_the_retry() -> None:
    stale = {"op": "step", "place": "5", "text": STEP5["text"], "substeps": ["Press the {r17} through the sieve and stir it in."]}
    first = answer(reply="Stir it in.", techniques=["t2"], edits=[DROP_SIEVE, stale])
    result = run([answer_reply(pieces(first)), answer_reply([retry_answer([DROP_SIEVE, stale])])], NO_SIEVE, spanned())

    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.findings["first"]["stale_words"] == ["step 5.1: still says “sieve”, which this change no longer uses"]
    assert record.findings["retry"]["stale_words"] == record.findings["first"]["stale_words"]
    assert record.applied and chat_copy is not None and result.types[-2:] == ["data-chat-edits", "finish"]


def test_a_tool_the_reader_names_as_the_replacement_is_not_gone() -> None:
    # t2 relies on the bowl too; the Reader taps "...in a bowl instead", and the bowl stays.
    chat = ChatState(11, with_spans(CONTENT, [{**SPANS[1], "relies_on": [{"tool": "sieve or sifter", "job": "sifts the flour"}, {"tool": "bowl", "job": "holds the flour"}]}]), ready_copy(), new_level_states(), [])
    whisk = {"op": "step", "place": "5", "text": STEP5["text"], "substeps": ["Whisk the {r17} in the bowl rather than adding it all at once."]}
    first = answer(reply="Whisk it in.", techniques=["t2"], edits=[DROP_SIEVE, whisk])
    result = run([answer_reply(pieces(first))], Ask("message", "Whisk the flour in a bowl instead", "hobbyist", 1.0), chat)

    record, chat_copy, _ = result.keeper.kept[-1]
    assert "stale_words" not in json.dumps(record.findings)
    assert record.findings["chosen"] == "first" and len(result.openrouter.bodies()) == 1
    assert chat_copy is not None and chat_copy["methods"]["hobbyist"][4]["substeps"] == whisk["substeps"]


def test_a_chat_keeps_the_spans_it_began_with() -> None:
    # Begun before the Version was labelled: its first answer had no `techniques`, so later
    # turns don't get the field or the spans either, and the cached blocks stay the same.
    before = turn("message", "Hi", note=None)
    begun_without = ChatState(11, SPANNED, ready_copy(), new_level_states(), [before])
    later = prompt(begun_without, NO_SAUCEPAN)
    assert "techniques" not in later.schema["properties"] and "Techniques (the" not in json.dumps(later.system)
    assert later.system == prompt(state([before]), NO_SAUCEPAN).system

    with_field = {**before, "answer": answer(techniques=[])}
    begun_with = prompt(ChatState(11, SPANNED, ready_copy(), new_level_states(), [with_field]), NO_SAUCEPAN)
    assert begun_with.schema["properties"]["techniques"]["items"]["enum"] == ["t1", "t2"]
    assert "t1: melt chocolate over a water bath" in json.dumps(begun_with.system)
    assert "techniques" in prompt(spanned(), NO_SAUCEPAN).schema["properties"]


def test_a_tap_on_the_sieve_rewrites_step_five_whole_with_no_retry() -> None:
    whisk = {"op": "step", "place": "5", "text": STEP5["text"], "substeps": [WHISK_STEP["text"]]}
    first = answer(reply="Whisk it in.", techniques=["t2"], edits=[DROP_SIEVE, whisk])
    result = run([answer_reply(pieces(first))], NO_SIEVE, spanned())

    record, chat_copy, _ = result.keeper.kept[-1]
    assert "coverage" not in json.dumps(record.findings) and len(result.openrouter.bodies()) == 1
    assert record.applied and chat_copy is not None


# ---------- anonymous: the blob after each turn ----------


def test_an_anonymous_turn_ends_with_a_new_signed_blob() -> None:
    chat = state()
    keeper = AnonymousKeeper(KEY, "k3y", chat, clock=lambda: datetime(2026, 12, 12, tzinfo=UTC))
    result = run([answer_reply([answer(reply="Done.", edits=[DROP_SIEVE, WHISK_STEP], options=["Thanks"])])], chat=chat, keeper=keeper)

    assert result.types[-4:] == ["data-options", "data-chat-edits", "data-chat-state", "finish"]
    blob = chat_blob.verify(result.data("chat-state")["blob"], KEY)
    assert (blob["chat_key"], blob["version_id"], blob["issued_at"]) == ("k3y", 11, "2026-12-12T00:00:00+00:00")
    assert blob["copy"]["dropped"]["equipment"] == [SIEVE]
    assert blob["level_states"]["hobbyist"] == "own_edits"
    assert [t["text"] for t in blob["turns"]] == ["I don't have a sieve."]
    assert blob["turns"][0]["options"] == ["Thanks"]


def test_an_anonymous_turn_whose_edits_failed_still_gets_a_blob_with_its_note() -> None:
    chat = state()
    keeper = AnonymousKeeper(KEY, "k3y", chat)
    result = run([answer_reply([answer(edits=[DROP_PAN])]), answer_reply([retry_answer([DROP_PAN])])], chat=chat, keeper=keeper)

    assert result.types[-4:] == ["data-edits-failed", "data-chat-state", "message-metadata", "finish"]
    blob = chat_blob.verify(result.data("chat-state")["blob"], KEY)
    assert blob["turns"][-1]["note"] == FAILED_NOTE
    assert blob["copy"] == ready_copy()


# ---------- the history and taps ----------


def turn(kind: str, text: str, options: list[str] | None = None, note: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "text": text, "recipe_now": "No changes yet.", "answer": "{}", "note": note, "options": options or [], "tapped": None}


def test_only_the_latest_replys_options_can_be_tapped() -> None:
    turns = [turn("message", "No sieve", ["Skip it", "Use a whisk"]), turn("tap", "Use a whisk", ["Thanks"])]

    assert tappable(turns) == ["Thanks"]
    assert tappable([]) == []
    assert tappable(turns[:1]) == ["Skip it", "Use a whisk"]


def test_a_failed_taps_label_can_be_tapped_again() -> None:
    turns = [turn("message", "No sieve", ["Skip it", "Use a whisk"]), turn("tap", "Use a whisk", note=FAILED_NOTE)]

    assert tappable(turns) == ["Use a whisk"]


def test_a_tap_marks_the_option_it_tapped() -> None:
    record = TurnRecord("tap", "hobbyist", 1.0, "Use a whisk", "No changes yet.", "{}", [], "Done.", "Done.", [], [], None, {}, True, None, 3)

    after = with_turn([turn("message", "No sieve", ["Skip it", "Use a whisk"])], record)

    assert after[0]["tapped"] == "Use a whisk"
    assert after[1]["text"] == "Use a whisk" and after[1]["tapped"] is None


def test_the_history_resends_each_turn_as_it_was_with_a_failed_turns_note() -> None:
    past = history([turn("message", "No sieve", ["Skip it"]), turn("tap", "Skip it", note=FAILED_NOTE), {**turn("rewrite", ""), "kind": "rewrite"}])

    assert [(p.user.kind, p.user.text, p.note) for p in past] == [("message", "No sieve", None), ("tap", "Skip it", FAILED_NOTE)]


def test_the_number_review_fixes_a_new_sub_step_of_a_whole_step_edit_and_moved_numbers_are_not_new() -> None:
    # 3.4's {r10} and 3.5's {r11}, {r12} move with their Sub-steps; only the new "20-30" is asked about.
    bursts = "Microwave on medium power in 20-30 second bursts, stirring well after each one."
    edit = {**MICROWAVE, "substeps": [STEP3["substeps"][4], bursts, STEP3["substeps"][0], STEP3["substeps"][3]]}
    fixed = "Microwave on medium power in {new} bursts, stirring well after each one."
    result = run(
        [
            answer_reply(pieces(answer(reply="Microwave it.", techniques=["t1"], edits=[edit]))),
            answer_reply([judged(amount(1, "duration", 20, 30, "sec", fixed))]),
        ],
        NO_SAUCEPAN,
        spanned(),
    )

    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.findings["numbers"]["first"]["placed"] == ["step 3.2: “20-30” → {n1}"]
    assert record.findings["first"] == {} and record.findings["retry"] is None
    assert chat_copy is not None
    assert chat_copy["methods"]["hobbyist"][2]["substeps"] == [
        STEP3["substeps"][4], "Microwave on medium power in {r28} bursts, stirring well after each one.", STEP3["substeps"][0], STEP3["substeps"][3],
    ]  # fmt: skip
    review_text = result.openrouter.bodies()[1]["messages"][-1]["content"][-1]["text"]
    assert "1. step 3.2: “20-30”" in review_text and "2." not in review_text.split("Numbers left plain")[1].split("References")[0]


def test_a_step_op_written_one_line_each_is_applied_and_kept_with_its_sub_steps() -> None:
    # As the model writes it: step_text's shape, the whole Step in `text` (`chat_edits.whole_step`).
    as_written = {"op": "step", "place": "3", "text": "\n".join([MICROWAVE["text"], *MICROWAVE["substeps"]])}
    result = run([answer_reply(pieces(answer(reply="Use the microwave.", techniques=["t1"], edits=[as_written])))], NO_SAUCEPAN, spanned())

    record, chat_copy, _ = result.keeper.kept[-1]
    assert record.applied and record.edits == [MICROWAVE]
    assert chat_copy is not None and chat_copy["methods"]["hobbyist"][2]["substeps"] == MICROWAVE["substeps"]


# ---------- a dropped item's Reference left in a Step ----------

# The live turns (whole-steps-fixed-low): the stand mixer dropped with Step 4 kept (it still uses
# the mixer's Reference), and the water bath's thermometer dropped with Step 3 rewritten for the
# microwave without it.
STAND_MIXER_SPAN = {
    "id": "t3", "name": "knead dough with a stand mixer", "how": "Mix with the dough hook.", "places": ["4"],
    "relies_on": [{"tool": "stand mixer", "job": "kneads the dough"}],
}  # fmt: skip
NO_STAND_MIXER = [
    {"op": "drop_equipment", "equipment": "e2"},
    {"op": "add_equipment", "equipment": "e5", "name": "hand mixer with dough hooks", "ref": "n1"},
    {"op": "keep", "place": "4"},
]
MICROWAVE_NO_THERMOMETER = [
    {"op": "drop_equipment", "equipment": "e23"},
    {
        "op": "step",
        "place": "3",
        "text": "Make the {r6}.\nIn a large microwave-safe bowl, combine the {r7} and {r8}.\nMicrowave in short bursts, stirring well after each one.\n"
        "Stop as soon as the {r7} has completely melted and the mixture is smooth.\nIf you see a layer of oil pool on the surface, stop heating right away.",
    },
    {"op": "keep", "place": "4"},
]


def sticky_buns() -> ChatState:
    from evals.chat_eval import recipe_content

    content = with_spans(dict(recipe_content("pecan-sticky-buns")), [STAND_MIXER_SPAN])
    return ChatState(11, content, new_copy(content), new_level_states(), [])


def test_a_dropped_items_reference_left_in_a_kept_step_is_a_hard_finding_naming_the_step() -> None:
    tried = try_edits(sticky_buns(), "hobbyist", 1.0, NO_STAND_MIXER, [], ["t3"])

    assert not tried.checked.passed and tried.checked.needs_retry
    assert tried.checked.hard["dropped_refs"] == [
        "Step 4 still uses {r15} (stand mixer), which is dropped: rewrite Step 4 with a step op, or don't drop it"
    ]
    # The keep doesn't address Step 4 for the span either.
    assert tried.checked.soft["coverage"] == [
        "Step 4 wasn't addressed: rewrite it whole with a step op, or keep it if it stays right for the change"
    ]


def test_a_step_op_that_takes_the_dropped_items_reference_out_has_no_finding() -> None:
    tried = try_edits(spanned(), "hobbyist", 1.0, MICROWAVE_NO_THERMOMETER, [], ["t1"])

    assert tried.checked.passed and "dropped_refs" not in tried.checked.hard
    assert "coverage" not in tried.checked.soft
    # Left in the rewritten Step, it is found.
    kept = [MICROWAVE_NO_THERMOMETER[0], {**MICROWAVE_NO_THERMOMETER[1], "text": MICROWAVE_NO_THERMOMETER[1]["text"] + "\nCheck it with the {r12}."}]
    found = try_edits(spanned(), "hobbyist", 1.0, kept, [], ["t1"]).checked.hard
    assert found["dropped_refs"] == ["Step 3 still uses {r12} (food thermometer), which is dropped: rewrite Step 3 with a step op, or don't drop it"]


def test_an_item_dropped_earlier_counts_only_in_a_step_the_turn_wrote_or_kept() -> None:
    earlier = applied(ready_copy(), [{"op": "drop_equipment", "equipment": EQUIPMENT["thermometer"]}])
    chat = ChatState(11, CONTENT, earlier, new_level_states(), [])
    # Step 3 still names the thermometer, at a Level the chat hasn't rewritten: a turn on Step 7 isn't held to it.
    assert "dropped_refs" not in try_edits(chat, "hobbyist", 1.0, [{"op": "step_text", "place": "7", "text": "Bake well."}], []).checked.hard
    kept = try_edits(chat, "hobbyist", 1.0, [{"op": "step_text", "place": "3.1", "text": "Combine the {r7} and {r8} in a bowl."}], [])
    assert kept.checked.hard["dropped_refs"] == [
        "Step 3 still uses {r12} (food thermometer), which is dropped: rewrite Step 3 with a step op, or don't drop it"
    ]
