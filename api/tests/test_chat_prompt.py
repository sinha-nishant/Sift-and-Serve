"""The Recipe chat prompt and schemas (spec-reader-chat §6.2, §6.5, §6.8, §7.5), on the brownie."""

import copy
import json
from collections.abc import Iterator
from typing import Any

import pytest

from recipes_api import ai
from recipes_api.chat_edits import Applied, ChatIds, apply_turn, parse_new_refs, parse_ops
from recipes_api.chat_prompt import (
    FAILED_NOTE,
    NO_CHANGES,
    REWRITE_SYSTEM,
    SYSTEM,
    TURN_PROPERTIES,
    PastTurn,
    UserTurn,
    edits_schema,
    messages,
    offered_scales,
    original_block,
    recipe_now,
    retry_messages,
    rewrite_input,
    rewrite_schema,
    scale_choice,
    switch_factor,
    system_blocks,
    turn_schema,
)
from chat_brownie import EQUIPMENT, LINE, REF, SPANS, SPARE_EQUIPMENT, SPARE_LINES, ready_copy, version_content, with_spans

CONTENT = version_content()
IDS = ChatIds.for_version(CONTENT)


def _objects(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from _objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _objects(value)


def _count(node: Any, key: str) -> int:
    if isinstance(node, dict):
        return (key in node) + sum(_count(v, key) for v in node.values())
    if isinstance(node, list):
        return sum(_count(v, key) for v in node)
    return 0


def _optional(node: Any) -> int:
    return sum(len(set(o["properties"]) - set(o["required"])) for o in _objects(node))


def _type_unions(node: Any) -> int:
    if isinstance(node, dict):
        here = isinstance(node.get("type"), list)
        return here + sum(_type_unions(v) for v in node.values())
    if isinstance(node, list):
        return sum(_type_unions(v) for v in node)
    return 0


def _applied(chat_copy: dict[str, Any], ops: list[dict[str, Any]], level: str = "hobbyist", factor: float = 1.0) -> dict[str, Any]:
    result = apply_turn(chat_copy, CONTENT, parse_ops(ops), parse_new_refs([]), level, factor)
    assert isinstance(result, Applied), result
    return result.copy


# ---------- schemas ----------


def op_name(branch: dict[str, Any]) -> str:
    """An op branch's name: its const, or for `step_text`'s branch (which `step` shares) the first of its enum."""
    op = branch["properties"]["op"]
    return str(op.get("const") or op["enum"][0])


def test_turn_schema_properties_in_streaming_order() -> None:
    schema = turn_schema(IDS, offered_scales(CONTENT), SPANS)
    assert tuple(schema["properties"]) == TURN_PROPERTIES
    assert TURN_PROPERTIES == ("could_mean", "reply", "techniques", "edits", "new_refs", "options", "switch_scale")


def test_the_original_block_lists_the_levels_technique_spans() -> None:
    block = original_block(with_spans(CONTENT), IDS, "hobbyist", 1.0)
    assert "Techniques (the whole Steps that carry out each one, and the tools it relies on, each with its job):" in block
    # Stored by Sub-step, listed by whole Step.
    assert (
        "t1: melt chocolate over a water bath; Steps 3; relies on: heat-proof bowl (sits over the"
        " simmering water), saucepan (holds the simmering water), stove (heats the water)"
    ) in block
    assert "t2: sift the flour; Steps 5; relies on: sieve (sifts the flour into the bowl)" in block
    assert block.index("Techniques") < block.index("Placeholders:")


def test_the_original_block_lists_no_spans_for_a_level_or_method_they_werent_labelled_from() -> None:
    assert "Techniques" not in original_block(CONTENT, IDS, "hobbyist", 1.0)
    assert "Techniques" not in original_block(with_spans(CONTENT), IDS, "beginner", 1.0)
    edited = copy.deepcopy(with_spans(CONTENT))
    edited["recipe"]["method"][2]["substeps"][0] = "Combine them in a bowl."
    assert "Techniques" not in original_block(edited, IDS, "hobbyist", 1.0)


def test_a_level_without_technique_spans_has_no_techniques_field() -> None:
    schema = turn_schema(IDS, offered_scales(CONTENT))
    assert tuple(schema["properties"]) == ("could_mean", "reply", "edits", "new_refs", "options", "switch_scale")


def test_the_techniques_field_is_a_plain_list_of_the_levels_span_ids() -> None:
    # An array of objects here made the compiled grammar too large: the provider refused every
    # turn (evals/chat/chat-44cec2/compare/after-haiku-low).
    field = turn_schema(IDS, offered_scales(CONTENT), SPANS)["properties"]["techniques"]
    assert field == {"type": "array", "items": {"type": "string", "enum": ["t1", "t2"]}}


def test_the_original_block_takes_the_spans_the_chat_uses() -> None:
    assert "Techniques" not in original_block(with_spans(CONTENT), IDS, "hobbyist", 1.0, [])
    assert "t2: sift the flour" in original_block(CONTENT, IDS, "hobbyist", 1.0, SPANS)


@pytest.mark.parametrize(
    "schema",
    [turn_schema(IDS, offered_scales(CONTENT)), turn_schema(IDS, offered_scales(CONTENT), SPANS), edits_schema(IDS), rewrite_schema(IDS)],
    ids=["turn", "turn with spans", "retry", "rewrite"],
)
def test_every_object_is_strict_with_one_union(schema: dict[str, Any]) -> None:
    objects = list(_objects(schema))
    assert objects
    for o in objects:
        assert o["required"] == list(o["properties"])
        assert o["additionalProperties"] is False
    assert _count(schema, "anyOf") == 1
    # Anthropic's limits: at most 16 union parameters and 24 optional ones.
    assert _count(schema, "anyOf") + _type_unions(schema) <= 16
    assert _optional(schema) == 0


def test_id_enums_hold_the_brownies_ids_and_the_spares() -> None:
    schema = turn_schema(IDS, offered_scales(CONTENT))
    lines, items = list(LINE.values()), list(EQUIPMENT.values())
    assert schema["properties"]["could_mean"]["items"]["enum"] == [*lines, *SPARE_LINES, *items, *SPARE_EQUIPMENT]
    ops = {op_name(o): o for o in schema["properties"]["edits"]["items"]["anyOf"]}
    assert ops["change_line"]["properties"]["line"]["enum"] == [*lines, *SPARE_LINES]
    assert ops["add_line"]["properties"]["line"]["enum"] == SPARE_LINES
    assert ops["drop_equipment"]["properties"]["equipment"]["enum"] == [*items, *SPARE_EQUIPMENT]
    assert ops["add_equipment"]["properties"]["equipment"]["enum"] == SPARE_EQUIPMENT
    assert len(SPARE_LINES) == 5 and len(SPARE_EQUIPMENT) == 3
    assert "5.2" in ops["step_text"]["properties"]["place"]["enum"]
    assert REF["bake"] in ops["change_time"]["properties"]["ref"]["enum"]


def test_switch_scale_is_none_plus_the_offered_scales_only() -> None:
    # The brownie's ½× isn't offered: no standard pan fits half.
    assert offered_scales(CONTENT) == [1.0, 2.0]
    schema = turn_schema(IDS, offered_scales(CONTENT))
    assert schema["properties"]["switch_scale"] == {"type": "string", "enum": ["none", "1", "2"]}
    assert switch_factor("2") == 2.0 and switch_factor("none") is None
    assert scale_choice(0.5) == "0.5"


def test_retry_and_rewrite_schemas() -> None:
    assert list(edits_schema(IDS)["properties"]) == ["edits", "new_refs"]
    rewrite = rewrite_schema(IDS)
    assert list(rewrite["properties"]) == ["edits", "new_refs"]
    ops = [op_name(o) for o in rewrite["properties"]["edits"]["items"]["anyOf"]]
    assert ops == ["step_text", "change_time"]


def test_schemas_are_the_same_for_the_whole_chat() -> None:
    # Built from the Version, never the copy: an edited copy changes nothing.
    before = json.dumps(turn_schema(IDS, offered_scales(CONTENT)))
    _applied(ready_copy(), [{"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]}])
    assert json.dumps(turn_schema(ChatIds.for_version(CONTENT), offered_scales(CONTENT))) == before


# ---------- the cached blocks ----------


def test_system_and_block_are_stable_across_turns() -> None:
    first = system_blocks(original_block(version_content(), IDS, "hobbyist", 1.0))
    later = system_blocks(original_block(version_content(), IDS, "hobbyist", 1.0))
    assert first == later
    assert first[0]["text"] == SYSTEM
    assert all(block.get("cache_control") == ai.CACHE_CONTROL for block in first)


def test_across_scales_only_the_block_changes() -> None:
    at_1 = system_blocks(original_block(CONTENT, IDS, "hobbyist", 1.0))
    at_2 = system_blocks(original_block(CONTENT, IDS, "hobbyist", 2.0))
    assert at_1[0] == at_2[0]
    assert at_1[1]["text"] != at_2[1]["text"]


def test_original_block_contents() -> None:
    block = original_block(CONTENT, IDS, "hobbyist", 2.0)
    # Lines with ids and every measure kind at the Reader's Scale, and the Author's notes.
    assert f"{LINE['chocolate']}: Dark chocolate; for melting; 268 g (weight)" in block
    assert "Author's substitution note: can also use the same amount of vanilla extract" in block
    assert f"{EQUIPMENT['sieve']}: sieve" in block
    assert f"Base pan: {EQUIPMENT['pan']} (8×8 square pan)" in block
    assert 'Scales: ½×: not offered; 1× (switch_scale "1"): 8×8 square pan; 2× (switch_scale "2"): 9×13 rectangular pan' in block
    assert "New line ids, used in order: i53, i54, i55, i56, i57" in block
    assert "Step 5: In a separate bowl, mix together the {r15}." in block
    assert "  5.1: If you have a {r16} or sifter" in block
    assert "{r16} = sieve (equipment)" in block
    assert "{r25} = " in block
    # The Beginner's own Sub-step and Reference only at Beginner.
    assert "5.2" not in block and "{r27}" not in block
    beginner = original_block(CONTENT, IDS, "beginner", 1.0)
    assert "  5.2: Whisk the {r15} for {r27} so it is even." in beginner
    assert "{r27} = 1 minute (duration)" in beginner


def test_block_shows_an_authors_pan_override() -> None:
    content = copy.deepcopy(CONTENT)
    content["overrides"]["2.0"]["pan"] = {"name": "baking dish", "size": "9x13", "count": 1, "cups_used": None}
    content["scales"]["2.0"]["pan"] = {"name": "baking dish", "size": "9x13", "count": 1, "cups_used": None}
    assert '2× (switch_scale "2"): 9×13 baking dish' in original_block(content, IDS, "hobbyist", 1.0)


def test_system_prompt_has_the_keep_op_and_asks_for_the_tools_new_jobs() -> None:
    assert "- keep: a place you read that stays right for the change, as it is." in SYSTEM
    assert "give each of its Steps a step or a keep of the whole Step" in SYSTEM
    # A Technique's Steps change whole: the step op, never step_text inside them.
    assert "- step: a whole Step rewritten as one unit" in SYSTEM and "never by step_text" in SYSTEM
    assert "outside every Technique" in SYSTEM
    assert "When you edit a Step" not in SYSTEM and "even when its words stay the same" not in SYSTEM
    assert "job each tool does" in SYSTEM and "write what the new way needs from that tool" in SYSTEM


def test_keep_is_a_small_op_in_the_turn_and_retry_schemas_but_not_the_rewrite() -> None:
    for schema in (turn_schema(IDS, offered_scales(CONTENT), SPANS), edits_schema(IDS)):
        ops = {op_name(o): o for o in schema["properties"]["edits"]["items"]["anyOf"]}
        assert list(ops["keep"]["properties"]) == ["op", "place"]
        assert ops["keep"]["properties"]["place"]["enum"] == ops["step_text"]["properties"]["place"]["enum"]
    assert "keep" not in repr(rewrite_schema(IDS))


def test_system_prompt_has_no_ids() -> None:
    assert "i44" not in SYSTEM and "e24" not in SYSTEM and "{r" not in SYSTEM.replace("{rN}", "")


# ---------- the turns ----------


def _turn(text: str, kind: str = "message") -> UserTurn:
    return UserTurn(kind="tap" if kind == "tap" else "message", text=text, recipe_now=NO_CHANGES)


def _plain(value: Any) -> Any:
    """Messages as plain JSON, as they go over the wire."""
    return json.loads(json.dumps(value))


def _sent(history: list[PastTurn], now: UserTurn) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = _plain(messages(history, now))
    return out


def _breakpoints(sent: list[Any]) -> list[int]:
    return [
        n
        for n, message in enumerate(sent)
        for block in message["content"]
        if isinstance(block, dict) and "cache_control" in block
    ]


def test_breakpoint_on_the_newest_user_turn_only() -> None:
    history = [
        PastTurn(_turn("I don't have a sieve."), '{"reply": "one"}'),
        PastTurn(_turn("Use a whisk", "tap"), '{"reply": "two"}'),
    ]
    sent = _sent(history, _turn("Thanks!"))
    assert [m["role"] for m in sent] == ["user", "assistant", "user", "assistant", "user"]
    assert _breakpoints(sent) == [4]
    assert sent[-1]["content"][-1]["cache_control"] == ai.CACHE_CONTROL


def test_earlier_turns_are_resent_as_they_were() -> None:
    first = _sent([], _turn("I don't have a sieve."))
    later = _sent([PastTurn(_turn("I don't have a sieve."), '{"reply": "one"}')], _turn("Thanks!"))
    without_breakpoint = [{k: v for k, v in b.items() if k != "cache_control"} for b in first[0]["content"]]
    assert later[0]["content"] == without_breakpoint
    assert later[1]["content"] == [{"type": "text", "text": '{"reply": "one"}'}]


def test_user_turn_text_and_tap() -> None:
    sent = _sent([], UserTurn(kind="message", text="I don't have a sieve.", recipe_now=NO_CHANGES))
    assert sent[0]["content"][0]["text"] == "Recipe now:\nNo changes yet.\n\nReader: I don't have a sieve."
    tap = _sent([], UserTurn(kind="tap", text="Use a whisk", recipe_now=NO_CHANGES))
    assert tap[0]["content"][0]["text"].endswith("\n\nReader tapped your option: Use a whisk")


def test_a_failed_turn_carries_its_note() -> None:
    history = [PastTurn(_turn("Use butter"), '{"reply": "Sure"}', note=FAILED_NOTE)]
    sent = _sent(history, _turn("Try again"))
    note, text = sent[2]["content"]
    assert FAILED_NOTE in note["text"]
    assert text["text"].endswith("Reader: Try again")
    assert "cache_control" in text and "cache_control" not in note
    # An applied turn has no note.
    ok = _sent([PastTurn(_turn("Use butter"), '{"reply": "Sure"}')], _turn("Thanks"))
    assert len(ok[2]["content"]) == 1


def test_retry_messages_keep_the_turn_and_add_the_findings() -> None:
    turn = messages([], _turn("Use butter"))
    answer = '{"reply": "Swapped.", "edits": []}'
    sent: list[dict[str, Any]] = _plain(retry_messages(turn, answer, {"stale_words": ["Step 3.3 still says coconut oil."]}))
    assert sent[:1] == _plain(turn)
    assert sent[1] == {"role": "assistant", "content": [{"type": "text", "text": answer}]}
    text = sent[2]["content"][0]["text"]
    assert "- stale_words: Step 3.3 still says coconut oil." in text
    assert "edits" in text
    assert _breakpoints(sent) == [0]


# ---------- "Recipe now" ----------


def test_recipe_now_with_no_changes() -> None:
    assert recipe_now(CONTENT, ready_copy(), "hobbyist", 1.0) == "No changes yet."


def test_recipe_now_for_a_swap_a_drop_and_an_added_item() -> None:
    chat_copy = _applied(
        ready_copy(),
        [
            {
                "op": "change_line",
                "line": LINE["coconut_oil"],
                "item": "Unsalted butter",
                "prep_note": "melted",
                "measures": [{"kind": "weight", "min": 400, "max": 400, "unit": "g"}, {"kind": "volume", "min": 1.75, "max": 1.75, "unit": "cup"}],
                "liquid": False,
            },
            {"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]},
            {"op": "add_equipment", "equipment": SPARE_EQUIPMENT[0], "name": "whisk", "ref": "n1"},
            {"op": "step_text", "place": "5.1", "text": "Whisk the {r17} well with a {n1}."},
        ],
        factor=2.0,
    )
    now = recipe_now(CONTENT, chat_copy, "hobbyist", 2.0)
    assert f"- Line {LINE['coconut_oil']} is now: Unsalted butter; melted; 400 g (weight), 1.75 cup (volume)" in now
    assert f"- Dropped Equipment {EQUIPMENT['sieve']} (sieve)." in now
    assert f"- Added Equipment {SPARE_EQUIPMENT[0]}: whisk" in now
    assert "- New placeholder {r28} = whisk (equipment)" in now
    assert "- Step 5.1 is now: Whisk the {r17} well with a {r28}." in now
    # Amounts follow the Reader's Scale; Steps only at this Level.
    assert "200 g (weight)" in recipe_now(CONTENT, chat_copy, "hobbyist", 1.0)
    assert "Step 5.1" not in recipe_now(CONTENT, chat_copy, "beginner", 2.0)


def test_recipe_now_for_a_dropped_line_and_a_changed_time() -> None:
    chat_copy = _applied(
        ready_copy(),
        [{"op": "drop_line", "line": LINE["chips"]}, {"op": "change_time", "ref": REF["bake"], "min": 30, "max": 34}],
    )
    now = recipe_now(CONTENT, chat_copy, "hobbyist", 1.0)
    assert f"- Dropped line {LINE['chips']} (63% chocolate chips)." in now
    assert "- {r25} is now 30–34 minutes." in now


# ---------- the Level rewrite ----------


def test_rewrite_input() -> None:
    chat_copy = _applied(
        ready_copy(),
        [
            {"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]},
            {"op": "step_text", "place": "5.1", "text": "Whisk the {r17} well so there are no clumps."},
        ],
    )
    text = rewrite_input(CONTENT, chat_copy, "beginner", "hobbyist", 1.0)
    assert "Target: the Beginner Level." in text
    assert "  5.2: Whisk the {r15} for {r27} so it is even." in text
    assert "{r27} = 1 minute (duration)" in text
    assert f"- Dropped Equipment {EQUIPMENT['sieve']} (sieve)." in text
    assert "Step 5.1 before: If you have a {r16} or sifter" in text
    assert "Step 5.1 after: Whisk the {r17} well so there are no clumps." in text
    assert "step_text" in REWRITE_SYSTEM
    # Fix F: a new time, temperature or size, as the chat's prompt says it.
    new_values = "A brand-new time, temperature or size is written as {nN} and declared in new_refs (a duration in min, a temperature in F, a size in inch)."
    assert new_values in REWRITE_SYSTEM and new_values in SYSTEM and "wait" not in REWRITE_SYSTEM
    with pytest.raises(ValueError):
        rewrite_input(CONTENT, chat_copy, "hobbyist", "hobbyist", 1.0)
