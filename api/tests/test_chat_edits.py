"""Chat edits on the brownie (spec-reader-chat §6.3, §6.4, §9.2, §14.1 Applier, Level states)."""

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from chat_brownie import EQUIPMENT, GROUP, LINE, REF, SPARE_EQUIPMENT, SPARE_LINES, ready_copy, version_content
from recipes_api.chat_edits import (
    Applied,
    ChatIds,
    Copy,
    Refused,
    apply_turn,
    edits_summary,
    has_edits,
    new_copy,
    new_level_states,
    next_level_states,
    op_schemas,
    original_method,
    parse_new_refs,
    parse_ops,
    place_text,
    whole_step,
    written_ops,
)

CONTENT = version_content()


def apply(
    ops: list[dict[str, Any]],
    chat_copy: Copy | None = None,
    *,
    level: str = "hobbyist",
    factor: float = 1.0,
    new_refs: list[dict[str, Any]] | None = None,
    technique_steps: tuple[str, ...] = (),
) -> Applied | Refused:
    return apply_turn(
        ready_copy() if chat_copy is None else chat_copy,
        CONTENT,
        parse_ops(ops),
        parse_new_refs(new_refs or []),
        level,
        factor,
        technique_steps,
    )


def applied(ops: list[dict[str, Any]], chat_copy: Copy | None = None, **kw: Any) -> Copy:
    result = apply(ops, chat_copy, **kw)
    assert isinstance(result, Applied), result
    return result.copy


def refused(ops: list[dict[str, Any]], chat_copy: Copy | None = None, **kw: Any) -> dict[str, list[str]]:
    result = apply(ops, chat_copy, **kw)
    assert isinstance(result, Refused), result
    return result.findings


def line_of(chat_copy: Copy, line_id: str) -> dict[str, Any]:
    return next(x for g in chat_copy["groups"] for x in g["lines"] if x["id"] == line_id)


def ref_of(chat_copy: Copy, ref_id: str) -> dict[str, Any]:
    return next(r for r in chat_copy["refs"] if r["id"] == ref_id)


COCONUT_TO_BUTTER = {
    "op": "change_line",
    "line": LINE["coconut_oil"],
    "item": "Unsalted butter",
    "prep_note": "melted",
    "measures": [{"kind": "weight", "min": 113, "max": 113, "unit": "g"}, {"kind": "volume", "min": 0.5, "max": 0.5, "unit": "cup"}],
    "liquid": False,
}
WHISK = {"op": "add_equipment", "equipment": SPARE_EQUIPMENT[0], "name": "whisk", "ref": "n1"}
OAT_MILK = {
    "op": "add_line",
    "line": SPARE_LINES[0],
    "group": GROUP["wet"],
    "item": "Oat milk",
    "prep_note": "",
    "measures": [{"kind": "volume", "min": 2, "max": 2, "unit": "tbsp"}],
    "liquid": True,
    "ref": "n1",
}


# ---------- the copy and ids ----------


def test_a_new_copy_holds_the_versions_lines_equipment_and_references() -> None:
    chat_copy = new_copy(CONTENT)
    assert chat_copy["groups"] == CONTENT["recipe"]["groups"]
    assert chat_copy["groups"] is not CONTENT["recipe"]["groups"]
    assert chat_copy["equipment"] == CONTENT["recipe"]["equipment"]
    assert chat_copy["refs"] == CONTENT["recipe"]["refs"]
    assert chat_copy["changed_times"] == [] and chat_copy["methods"] == {}
    assert chat_copy["added"] == {"lines": [], "equipment": []}
    assert chat_copy["dropped"] == {"lines": [], "equipment": []}
    assert not has_edits(chat_copy)
    assert new_level_states("beginner") == {"hobbyist": "none", "beginner": "none", "expert": "none"}


def test_ids_take_spares_above_the_versions_own_and_places_from_every_level() -> None:
    ids = ChatIds.for_version(CONTENT)
    assert ids.lines[0] == LINE["water"] and len(ids.lines) == 12
    assert ids.spare_lines == SPARE_LINES
    assert ids.spare_equipment == SPARE_EQUIPMENT
    assert ids.times == ["r10", "r11", "r19", "r25"]
    # "5.2" is Beginner's only; "12" is Hobbyist's and Beginner's, not Expert's.
    assert "5.2" in ids.places and "12" in ids.places
    assert ids.places[:4] == ["1", "2", "3", "3.1"]


def test_op_schemas_are_strict_with_ids_as_enums() -> None:
    schemas = op_schemas(ChatIds.for_version(CONTENT))
    assert set(schemas) == {
        "change_line",
        "drop_line",
        "add_line",
        "restore_line",
        "drop_equipment",
        "add_equipment",
        "restore_equipment",
        "step_text",
        "change_time",
        "keep",
    }
    assert schemas["step_text"]["properties"]["place"]["enum"] == ChatIds.for_version(CONTENT).places
    # `step` shares step_text's branch: a branch of its own makes the grammar too large.
    assert schemas["step_text"]["properties"]["op"] == {"type": "string", "enum": ["step_text", "step"]}
    assert ChatIds.for_version(CONTENT).steps == [str(n) for n in range(1, 13)]
    assert schemas["keep"]["properties"] == {"op": {"type": "string", "const": "keep"}, "place": schemas["step_text"]["properties"]["place"]}
    add = schemas["add_line"]
    assert add["additionalProperties"] is False
    assert add["required"] == list(add["properties"])
    assert add["properties"]["line"]["enum"] == SPARE_LINES
    assert add["properties"]["group"]["enum"] == list(GROUP.values())
    assert add["properties"]["op"] == {"type": "string", "const": "add_line"}
    assert schemas["drop_equipment"]["properties"]["equipment"]["enum"] == [*EQUIPMENT.values(), *SPARE_EQUIPMENT]
    assert schemas["change_time"]["properties"]["ref"]["enum"] == ["r10", "r11", "r19", "r25"]
    measure = add["properties"]["measures"]["items"]
    assert measure["additionalProperties"] is False and measure["required"] == ["kind", "min", "max", "unit"]


def test_ops_are_checked_for_shape() -> None:
    with pytest.raises(ValidationError):
        parse_ops([{"op": "drop_line"}])
    with pytest.raises(ValidationError):
        parse_ops([{"op": "add_substep", "place": "5", "text": "x"}])
    with pytest.raises(ValidationError):
        parse_ops([{"op": "drop_line", "line": "i41", "extra": 1}])


# ---------- each op ----------


def test_change_line_rewrites_the_line_in_place() -> None:
    chat_copy = applied([COCONUT_TO_BUTTER])
    line = line_of(chat_copy, LINE["coconut_oil"])
    assert line["item"] == "Unsalted butter" and line["item_plural"] == "Unsalted butter"
    assert line["prep_note"] == "melted" and line["liquid"] is False
    assert line["primary"] == "weight"
    assert line["measures"] == [
        {"kind": "weight", "min": 113, "max": 113, "unit": "g", "unit_plural": "g", "source": None, "source_note": None},
        {"kind": "volume", "min": 0.5, "max": 0.5, "unit": "cup", "unit_plural": "cups", "source": None, "source_note": None},
    ]
    assert chat_copy["changed"]["lines"] == [LINE["coconut_oil"]]
    # Same line, same Reference: every Step naming it follows.
    assert ref_of(chat_copy, REF["coconut_oil"])["target"] == LINE["coconut_oil"]
    assert has_edits(chat_copy)


def test_amounts_written_at_two_times_are_stored_at_one_time_unrounded() -> None:
    change = {**COCONUT_TO_BUTTER, "measures": [
        {"kind": "weight", "min": 225, "max": 230, "unit": "g"},
        {"kind": "volume", "min": 1, "max": 1, "unit": "cup"},
    ]}
    line = line_of(applied([change], factor=2.0), LINE["coconut_oil"])
    assert [(m["min"], m["max"]) for m in line["measures"]] == [(112.5, 115.0), (0.5, 0.5)]
    one_tbsp = {**OAT_MILK, "measures": [{"kind": "volume", "min": 1, "max": 1, "unit": "tbsp"}]}
    added = line_of(applied([one_tbsp], factor=0.5), SPARE_LINES[0])
    assert added["measures"][0]["min"] == 2.0


def test_drop_line_keeps_the_line_flagged() -> None:
    chat_copy = applied([{"op": "drop_line", "line": LINE["chips"]}])
    assert chat_copy["dropped"]["lines"] == [LINE["chips"]]
    assert line_of(chat_copy, LINE["chips"])["item"] == "63% chocolate chips"


def test_add_line_takes_the_next_spare_and_its_reference_when_used() -> None:
    step = {"op": "step_text", "place": "8", "text": "Mix the {r20} and {r21} in a separate bowl. Then add the {r22}, {r23} and {n1}."}
    result = apply([OAT_MILK, step])
    assert isinstance(result, Applied)
    chat_copy = result.copy
    line = line_of(chat_copy, SPARE_LINES[0])
    assert line["item"] == "Oat milk" and line["item_plural"] == "Oat milk"
    assert line["no_measure_phrase"] == "" and line["substitution_note"] == "" and line["liquid"] is True
    assert line["measures"][0]["unit_plural"] == "tbsp" and line["primary"] == "volume"
    wet = next(g for g in chat_copy["groups"] if g["id"] == GROUP["wet"])
    assert wet["lines"][-1]["id"] == SPARE_LINES[0]
    assert chat_copy["added"]["lines"] == [SPARE_LINES[0]]
    # r26 is Hobbyist's last, r27 Beginner's own: the new one is r28.
    assert result.numbered == {"n1": "r28"}
    assert ref_of(chat_copy, "r28") == {
        "id": "r28", "kind": "ingredient", "target": SPARE_LINES[0], "fraction": 1.0,
        "min": 0.0, "max": 0.0, "unit": "", "convection": 0.0,
    }
    assert place_text(chat_copy["methods"]["hobbyist"], "8").endswith("{r23} and {r28}.")


def test_an_add_whose_placeholder_no_step_uses_gets_no_reference() -> None:
    result = apply([WHISK])
    assert isinstance(result, Applied)
    assert result.numbered == {}
    assert result.copy["equipment"][-1] == {"id": SPARE_EQUIPMENT[0], "name": "whisk", "size": ""}
    assert len(result.copy["refs"]) == len(CONTENT["recipe"]["refs"])


def test_drop_and_add_equipment_and_the_step_that_follows() -> None:
    step = {"op": "step_text", "place": "5.1", "text": "Use the {n1} to whisk the {r17} so there are no clumps."}
    result = apply([{"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]}, WHISK, step])
    assert isinstance(result, Applied)
    chat_copy = result.copy
    assert chat_copy["dropped"]["equipment"] == [EQUIPMENT["sieve"]]
    assert chat_copy["added"]["equipment"] == [SPARE_EQUIPMENT[0]]
    assert ref_of(chat_copy, "r28")["kind"] == "equipment" and ref_of(chat_copy, "r28")["target"] == SPARE_EQUIPMENT[0]
    assert result.places == ["5.1"]
    hobbyist = chat_copy["methods"]["hobbyist"]
    assert place_text(hobbyist, "5.1") == "Use the {r28} to whisk the {r17} so there are no clumps."
    # The rest of the Method is the Original's.
    assert place_text(hobbyist, "5") == "In a separate bowl, mix together the {r15}."
    assert edits_summary(parse_ops([{"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]}, WHISK, step]), "hobbyist") == {
        "lines": {"changed": 0, "added": 0, "removed": 0},
        "equipment": {"added": 1, "removed": 1},
        "levels": ["hobbyist"],
    }


def test_restore_line_undoes_a_change_or_a_drop() -> None:
    changed = applied([COCONUT_TO_BUTTER, {"op": "drop_line", "line": LINE["chips"]}])
    restored = applied(
        [{"op": "restore_line", "line": LINE["coconut_oil"]}, {"op": "restore_line", "line": LINE["chips"]}], changed
    )
    assert restored["groups"] == CONTENT["recipe"]["groups"]
    assert restored["changed"]["lines"] == [] and restored["dropped"]["lines"] == []


def test_restore_equipment_undoes_a_drop() -> None:
    dropped = applied([{"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]}])
    restored = applied([{"op": "restore_equipment", "equipment": EQUIPMENT["sieve"]}], dropped)
    assert restored["dropped"]["equipment"] == []


def test_an_added_item_can_be_dropped_in_a_later_turn() -> None:
    with_whisk = applied([WHISK])
    without = applied([{"op": "drop_equipment", "equipment": SPARE_EQUIPMENT[0]}], with_whisk)
    assert without["dropped"]["equipment"] == [SPARE_EQUIPMENT[0]]


def test_step_text_at_beginner_copies_beginners_method() -> None:
    chat_copy = applied([{"op": "step_text", "place": "5.2", "text": "Whisk the {r15} for {r27}."}], level="beginner")
    assert set(chat_copy["methods"]) == {"beginner"}
    assert place_text(chat_copy["methods"]["beginner"], "5.2") == "Whisk the {r15} for {r27}."
    assert len(chat_copy["methods"]["beginner"]) == len(CONTENT["revisions"]["beginner"]["method"])


def test_change_time_rewrites_the_reference_in_place() -> None:
    chat_copy = applied([{"op": "change_time", "ref": REF["bake"], "min": 30, "max": 34}])
    assert (ref_of(chat_copy, REF["bake"])["min"], ref_of(chat_copy, REF["bake"])["max"]) == (30, 34)
    assert chat_copy["changed_times"] == [REF["bake"]]
    oven = ref_of(applied([{"op": "change_time", "ref": REF["oven"], "min": 350, "max": 350}]), REF["oven"])
    assert (oven["min"], oven["convection"]) == (350, 335)


def test_a_new_wait_in_new_refs_is_numbered_after_an_add_lines() -> None:
    step = {"op": "step_text", "place": "8", "text": "Mix the {r20}, {r21} and {n1}. Rest for {n2}. Add {n3}."}
    result = apply(
        [OAT_MILK, step],
        new_refs=[
            {"id": "n2", "kind": "duration", "min": 5, "max": 5, "unit": "min"},
            {"id": "n4", "kind": "duration", "min": 1, "max": 1, "unit": "min"},
        ],
    )
    assert isinstance(result, Applied)
    assert result.numbered == {"n1": "r28", "n2": "r29"}
    assert ref_of(result.copy, "r29") == {
        "id": "r29", "kind": "duration", "target": "", "fraction": 0.0,
        "min": 5, "max": 5, "unit": "min", "convection": 0.0,
    }
    # {n3} was never declared: left for the checks.
    assert place_text(result.copy["methods"]["hobbyist"], "8") == "Mix the {r20}, {r21} and {r28}. Rest for {r29}. Add {n3}."


def test_numbering_continues_after_references_an_earlier_turn_added() -> None:
    first = applied([OAT_MILK, {"op": "step_text", "place": "8", "text": "Add the {n1}."}])
    step = {"op": "step_text", "place": "5.1", "text": "Whisk the {r17} with the {n1}."}
    result = apply([WHISK, step], first)
    assert isinstance(result, Applied) and result.numbered == {"n1": "r29"}


# ---------- refusals ----------


def test_unknown_ids_and_places_are_refused() -> None:
    findings = refused(
        [
            {"op": "drop_line", "line": "i99"},
            {"op": "drop_equipment", "equipment": "e99"},
            {"op": "step_text", "place": "13", "text": "x"},
            {"op": "change_time", "ref": REF["chocolate"], "min": 1, "max": 1},
            {**OAT_MILK, "group": "g99"},
        ]
    )
    assert len(findings["unknown_id"]) == 5


def test_a_place_not_at_the_turns_level_is_refused() -> None:
    assert "place_not_at_level" in refused([{"op": "step_text", "place": "5.2", "text": "Whisk it."}])
    assert "place_not_at_level" in refused([{"op": "step_text", "place": "12", "text": "Cool."}], level="expert")


def test_two_ops_on_one_line_place_or_item_are_refused() -> None:
    assert refused([COCONUT_TO_BUTTER, {"op": "drop_line", "line": LINE["coconut_oil"]}]) == {
        "two_ops_on_one": [f"Line {LINE['coconut_oil']} has more than one op this turn; send one."]
    }
    assert "two_ops_on_one" in refused(
        [{"op": "step_text", "place": "7", "text": "Heat to {r19}."}, {"op": "step_text", "place": "7", "text": "Preheat to {r19}."}]
    )
    assert "two_ops_on_one" in refused(
        [{"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]}, {"op": "restore_equipment", "equipment": EQUIPMENT["sieve"]}]
    )


def test_keep_changes_nothing_but_says_the_place_was_read() -> None:
    result = apply([{"op": "keep", "place": "3.1"}, {"op": "step_text", "place": "3.2", "text": "Add {r9} of water to a pot."}])
    assert isinstance(result, Applied)
    assert result.places == ["3.2"]
    assert result.copy["methods"]["hobbyist"][2]["substeps"][0] == CONTENT["recipe"]["method"][2]["substeps"][0]
    only_keeps = apply([{"op": "keep", "place": "3"}])
    assert isinstance(only_keeps, Applied) and only_keeps.copy == ready_copy()


def test_keep_takes_a_place_at_the_turns_level_once() -> None:
    assert "unknown_id" in refused([{"op": "keep", "place": "40"}])
    assert "place_not_at_level" in refused([{"op": "keep", "place": "5.2"}])
    assert "two_ops_on_one" in refused([{"op": "keep", "place": "7"}, {"op": "step_text", "place": "7", "text": "Preheat to {r19}."}])
    assert "two_ops_on_one" in refused([{"op": "keep", "place": "7"}, {"op": "keep", "place": "7"}])


def test_keeps_are_not_written_ops_and_change_no_level_state() -> None:
    parsed = parse_ops([{"op": "keep", "place": "3.1"}, {"op": "keep", "place": "7"}, COCONUT_TO_BUTTER])
    applied = apply_turn(ready_copy(), CONTENT, parsed, [], "hobbyist", 1.0)
    assert isinstance(applied, Applied) and applied.places == []
    written = written_ops(parsed, applied)
    assert [o.op for o in written] == ["change_line"]
    states = {**NONE, "beginner": "rewritten"}
    assert next_level_states(states, "hobbyist", parsed) == states
    assert edits_summary(parsed, "hobbyist") == edits_summary(written, "hobbyist")


def test_keeps_and_word_for_word_step_texts_are_no_written_ops() -> None:
    # Fix I: such a turn changes nothing, so it shows no edits and its Level isn't edited.
    same = {"op": "step_text", "place": "3.2", "text": CONTENT["recipe"]["method"][2]["substeps"][1]}
    parsed = parse_ops([{"op": "keep", "place": "3.1"}, same])
    applied = apply_turn(ready_copy(), CONTENT, parsed, [], "hobbyist", 1.0)
    assert isinstance(applied, Applied) and applied.places == []
    assert written_ops(parsed, applied) == []


def test_a_step_text_may_write_a_place_out_word_for_word() -> None:
    same = CONTENT["recipe"]["method"][2]["substeps"][0]
    result = apply([{"op": "step_text", "place": "3.1", "text": same}])
    # Allowed, and a no-op: no place written, no Method copied.
    assert isinstance(result, Applied) and result.places == []
    assert result.copy["methods"] == {}
    # It still takes the place: a second op on it is refused.
    assert "two_ops_on_one" in refused(
        [{"op": "step_text", "place": "3.1", "text": same}, {"op": "step_text", "place": "3.1", "text": "Melt it."}]
    )


def test_an_op_on_a_dropped_item_other_than_restore_is_refused() -> None:
    dropped = applied([{"op": "drop_line", "line": LINE["chips"]}, {"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]}])
    findings = refused(
        [
            {**COCONUT_TO_BUTTER, "line": LINE["chips"], "measures": [
                {"kind": "weight", "min": 100, "max": 100, "unit": "g"}, {"kind": "volume", "min": 0.5, "max": 0.5, "unit": "cup"}
            ]},
            {"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]},
        ],
        dropped,
    )
    assert len(findings["dropped_item"]) == 2


def test_spare_ids_go_in_order_and_are_refused_before_they_are_added() -> None:
    assert "spare_ids" in refused([{**OAT_MILK, "line": SPARE_LINES[1]}])
    assert "spare_ids" in refused([{**WHISK, "equipment": SPARE_EQUIPMENT[2]}])
    assert "spare_not_added" in refused([{"op": "drop_line", "line": SPARE_LINES[0]}])
    assert "spare_not_added" in refused([{"op": "restore_equipment", "equipment": SPARE_EQUIPMENT[0]}])
    # An earlier op of the same turn doesn't count: it's two ops on one line anyway.
    assert refused([OAT_MILK, {"op": "drop_line", "line": SPARE_LINES[0]}]) == {
        "two_ops_on_one": [f"Line {SPARE_LINES[0]} has more than one op this turn; send one."]
    }
    # Once added, the next add takes the next spare, and an existing line's id is refused.
    first = applied([OAT_MILK])
    assert "spare_ids" in refused([OAT_MILK], first)
    assert isinstance(apply([{**OAT_MILK, "line": SPARE_LINES[1]}], first), Applied)
    assert "spare_ids" in refused([{**OAT_MILK, "line": LINE["water"]}])


def test_spares_run_out() -> None:
    chat_copy = ready_copy()
    for spare in SPARE_EQUIPMENT:
        chat_copy = applied([{**WHISK, "equipment": spare}], chat_copy)
    assert len(chat_copy["added"]["equipment"]) == 3
    # No fourth spare exists in the enum, so the model can only repeat one: refused.
    assert "spare_ids" in refused([WHISK], chat_copy)


def test_measure_kinds_must_match_the_original_line() -> None:
    no_volume = {**COCONUT_TO_BUTTER, "measures": [{"kind": "weight", "min": 113, "max": 113, "unit": "g"}]}
    assert "measure_kinds" in refused([no_volume])
    # An added item of ¼ cup or more needs its grams.
    cup = {"kind": "volume", "min": 0.5, "max": 0.5, "unit": "cup"}
    cup_only = {**OAT_MILK, "measures": [cup]}
    assert "measure_kinds" in refused([cup_only])
    with_grams = {**OAT_MILK, "measures": [cup, {"kind": "weight", "min": 120, "max": 120, "unit": "g"}]}
    assert isinstance(apply([with_grams]), Applied)
    eggs = {**OAT_MILK, "item": "Flax egg", "measures": [{"kind": "count", "min": 3, "max": 3, "unit": ""}]}
    assert isinstance(apply([eggs]), Applied)


def test_measures_mirror_reviews_rules() -> None:
    def measures(*ms: dict[str, Any]) -> dict[str, Any]:
        return {**OAT_MILK, "measures": list(ms)}

    for bad in (
        measures({"kind": "volume", "min": 1, "max": 1, "unit": "g"}),
        measures({"kind": "weight", "min": 1, "max": 1, "unit": "cup"}),
        measures({"kind": "count", "min": 1, "max": 1, "unit": "tsp"}),
        measures({"kind": "volume", "min": 0, "max": 0, "unit": "tsp"}),
        measures({"kind": "volume", "min": 2, "max": 1, "unit": "tsp"}),
        measures({"kind": "volume", "min": 1, "max": 1, "unit": "tsp"}, {"kind": "volume", "min": 1, "max": 1, "unit": "tsp"}),
    ):
        assert "measures" in refused([bad]), bad


def test_any_op_on_the_base_pan_is_refused() -> None:
    assert "base_pan" in refused([{"op": "drop_equipment", "equipment": EQUIPMENT["pan"]}])
    assert "base_pan" in refused([{"op": "restore_equipment", "equipment": EQUIPMENT["pan"]}])


def test_a_placeholder_not_in_the_recipe_is_refused() -> None:
    assert refused([{"op": "step_text", "place": "7", "text": "Preheat the oven to {r99}."}]) == {
        "unknown_placeholder": ["step_text 7: {r99} isn't in the recipe."]
    }
    # Beginner's own Reference is known at Beginner only.
    assert "unknown_placeholder" in refused([{"op": "step_text", "place": "7", "text": "Wait {r27}."}])
    assert isinstance(apply([{"op": "step_text", "place": "7", "text": "Wait {r27}."}], level="beginner"), Applied)


def test_bad_times_are_refused() -> None:
    assert "bad_time" in refused([{"op": "change_time", "ref": REF["bake"], "min": 34, "max": 30}])
    assert "bad_time" in refused([{"op": "change_time", "ref": REF["bake"], "min": 0, "max": 0}])


def test_every_ops_problem_is_found_and_a_refused_turn_changes_nothing() -> None:
    chat_copy = applied([COCONUT_TO_BUTTER])
    before = copy.deepcopy(chat_copy)
    findings = refused(
        [
            {"op": "drop_line", "line": LINE["chips"]},
            {"op": "drop_equipment", "equipment": EQUIPMENT["pan"]},
            {"op": "step_text", "place": "7", "text": "Preheat to {r99}."},
        ],
        chat_copy,
    )
    assert set(findings) == {"base_pan", "unknown_placeholder"}
    assert chat_copy == before


def test_apply_turn_takes_only_known_levels_and_scales() -> None:
    with pytest.raises(ValueError):
        apply([], level="pro")
    with pytest.raises(ValueError):
        apply([], factor=3.0)


# ---------- Level states ----------


def ops(*names: str) -> list[Any]:
    examples: dict[str, dict[str, Any]] = {
        "step_text": {"op": "step_text", "place": "7", "text": "Preheat to {r19}."},
        "drop_line": {"op": "drop_line", "line": LINE["chips"]},
        "drop_equipment": {"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]},
        "change_line": COCONUT_TO_BUTTER,
        "change_time": {"op": "change_time", "ref": REF["bake"], "min": 30, "max": 34},
    }
    return list(parse_ops([examples[n] for n in names]))


NONE = new_level_states()


def test_a_step_edit_sets_its_level_to_own_edits() -> None:
    assert next_level_states(NONE, "beginner", ops("step_text")) == {**NONE, "beginner": "own_edits"}
    assert next_level_states(NONE, "beginner", ops("change_line", "change_time")) == NONE


def test_a_rewrite_sets_its_target_rewritten() -> None:
    states = {**NONE, "hobbyist": "own_edits"}
    assert next_level_states(states, "hobbyist", ops("step_text"), rewrite_target="beginner") == {
        **states,
        "beginner": "rewritten",
    }


def test_a_step_edit_at_another_level_or_a_drop_turns_rewritten_levels_stale() -> None:
    states = {"hobbyist": "own_edits", "beginner": "rewritten", "expert": "rewritten"}
    assert next_level_states(states, "beginner", ops("step_text")) == {
        "hobbyist": "own_edits",
        "beginner": "own_edits",
        "expert": "stale",
    }
    for drop in ("drop_line", "drop_equipment"):
        assert next_level_states(states, "hobbyist", ops(drop)) == {
            "hobbyist": "own_edits",
            "beginner": "stale",
            "expert": "stale",
        }
    # A change that isn't a drop leaves a rewrite alone.
    assert next_level_states(states, "hobbyist", ops("change_line")) == states


def test_a_place_written_out_word_for_word_is_no_step_edit() -> None:
    # Coverage asks for unchanged places written out; they mustn't count as Step edits.
    original = original_method(CONTENT, "hobbyist")
    same = [{"op": "step_text", "place": f"3.{k}", "text": place_text(original, f"3.{k}")} for k in range(1, 6)]
    parsed = parse_ops([COCONUT_TO_BUTTER, *same])
    applied = apply_turn(ready_copy(), CONTENT, parsed, [], "hobbyist", 1.0)
    assert isinstance(applied, Applied)
    assert applied.places == []
    assert applied.copy["methods"] == {}
    written = written_ops(parsed, applied)
    assert [o.op for o in written] == ["change_line"]
    states = {**NONE, "beginner": "rewritten"}
    assert next_level_states(states, "hobbyist", written) == states
    assert edits_summary(written, "hobbyist")["levels"] == []
    # One real change among them is a Step edit at that place only.
    changed = parse_ops([*same[:4], {"op": "step_text", "place": "3.5", "text": "Stir until smooth."}])
    applied = apply_turn(ready_copy(), CONTENT, changed, [], "hobbyist", 1.0)
    assert isinstance(applied, Applied)
    assert applied.places == ["3.5"]
    assert next_level_states(states, "hobbyist", written_ops(changed, applied)) == {**states, "hobbyist": "own_edits", "beginner": "stale"}


# ---------- whole Steps (§6.3) ----------

STEP3 = CONTENT["recipe"]["method"][2]
MICROWAVE = {
    "op": "step",
    "place": "3",
    "text": "Make the {r6} in the microwave.",
    "substeps": [
        "In a large microwave-safe bowl, combine the {r7} and {r8}.",
        "Microwave in short bursts of {n1}, stirring after each, until the {r7} has melted.",
        STEP3["substeps"][4],
    ],
}
BURST = {"id": "n1", "kind": "duration", "min": 0.5, "max": 0.5, "unit": "min"}


def test_a_step_op_rewrites_the_whole_step_dropping_sub_steps() -> None:
    result = apply([MICROWAVE], new_refs=[BURST], technique_steps=("3",))
    assert isinstance(result, Applied)
    step = result.copy["methods"]["hobbyist"][2]
    assert step["text"] == MICROWAVE["text"] and len(step["substeps"]) == 3
    # The new {n1} in the new Sub-step is numbered like any other.
    assert result.numbered == {"n1": "r28"} and "{r28}" in step["substeps"][1]
    assert result.places == ["3"] and result.whole == ["3"]
    # Only Step 3 changed: the other Steps are the Original's.
    assert result.copy["methods"]["hobbyist"][3] == CONTENT["recipe"]["method"][3]


def test_a_step_op_as_the_model_writes_it_has_the_whole_step_one_line_each() -> None:
    lines = "Make the {r6} in the microwave.\nCombine the {r7} and {r8}.\n\n  Microwave in short bursts.  \n"
    (op,) = parse_ops([{"op": "step", "place": "3", "text": lines}])
    assert op.model_dump() == {
        "op": "step", "place": "3", "text": "Make the {r6} in the microwave.",
        "substeps": ["Combine the {r7} and {r8}.", "Microwave in short bursts."],
    }  # fmt: skip
    assert whole_step({"op": "step", "place": "3", "text": "Melt it."}) == {"op": "step", "place": "3", "text": "Melt it.", "substeps": []}
    # As kept (with substeps), and any other op, it is as it is.
    assert whole_step(MICROWAVE) == MICROWAVE and whole_step({"op": "step_text", "place": "3", "text": "a\nb"})["text"] == "a\nb"
    result = apply([{"op": "step", "place": "3", "text": lines}], technique_steps=("3",))
    assert isinstance(result, Applied) and result.copy["methods"]["hobbyist"][2]["substeps"][1] == "Microwave in short bursts."


def test_a_step_op_drops_numbers_and_bullets_copied_in_front_of_its_lines() -> None:
    lines = "Step 3: Make the {r6}.\n3.1: Combine the {r7} and {r8}.\n3.2) Microwave it.\n3. Stir.\n- Rest it.\n* Cool it."
    assert whole_step({"op": "step", "place": "3", "text": lines}) == {
        "op": "step", "place": "3", "text": "Make the {r6}.",
        "substeps": ["Combine the {r7} and {r8}.", "Microwave it.", "Stir.", "Rest it.", "Cool it."],
    }  # fmt: skip
    # A number that is the text's own stays: an amount, a decimal, a ratio, a time.
    kept = "2 eggs go in.\n1.5 cups of milk.\n2:1 flour to sugar.\n350 degrees."
    assert whole_step({"op": "step", "place": "3", "text": kept})["substeps"] == ["1.5 cups of milk.", "2:1 flour to sugar.", "350 degrees."]
    assert whole_step({"op": "step", "place": "3", "text": kept})["text"] == "2 eggs go in."
    # "Step N" goes only with its mark or alone on its line.
    words = "Step 3 and 4 merge here.\nStep 2 minutes later stir.\nStep 4\nStep 5 - Rest it."
    assert whole_step({"op": "step", "place": "3", "text": words}) == {
        "op": "step", "place": "3", "text": "Step 3 and 4 merge here.", "substeps": ["Step 2 minutes later stir.", "Rest it."],
    }  # fmt: skip
    # Its mark needs a space or the line's end after it: a decimal or a range is the text's own.
    marks = "Step 1.5 cups flour.\nStep 2-3 minutes later stir.\nStep 3:\nStep 3: Stir.\nStep 4\nStep 5 - Rest it."
    assert whole_step({"op": "step", "place": "3", "text": marks}) == {
        "op": "step", "place": "3", "text": "Step 1.5 cups flour.", "substeps": ["Step 2-3 minutes later stir.", "Stir.", "Rest it."],
    }  # fmt: skip


def test_a_step_op_may_add_and_reorder_sub_steps_or_leave_none() -> None:
    subs = STEP3["substeps"]
    reordered = applied([{"op": "step", "place": "3", "text": STEP3["text"], "substeps": [subs[1], subs[0], *subs[2:], "Stir well."]}])
    assert reordered["methods"]["hobbyist"][2]["substeps"] == [subs[1], subs[0], *subs[2:], "Stir well."]
    bare = applied([{"op": "step", "place": "3", "text": "Melt the {r7} and {r8} together.", "substeps": []}])
    assert bare["methods"]["hobbyist"][2] == {**STEP3, "text": "Melt the {r7} and {r8} together.", "substeps": []}


def test_a_step_op_written_out_word_for_word_changes_nothing_but_addresses_the_step() -> None:
    parsed = parse_ops([{"op": "step", "place": "3", "text": STEP3["text"], "substeps": list(STEP3["substeps"])}])
    result = apply_turn(ready_copy(), CONTENT, parsed, [], "hobbyist", 1.0, ("3",))
    assert isinstance(result, Applied) and result.places == [] and result.copy["methods"] == {}
    assert written_ops(parsed, result) == []


def test_a_step_op_is_a_step_edit_for_level_states_and_the_summary() -> None:
    parsed = parse_ops([MICROWAVE])
    result = apply_turn(ready_copy(), CONTENT, parsed, parse_new_refs([BURST]), "hobbyist", 1.0, ("3",))
    assert isinstance(result, Applied)
    assert [o.op for o in written_ops(parsed, result)] == ["step"]
    assert next_level_states(NONE, "hobbyist", parsed)["hobbyist"] == "own_edits"
    assert edits_summary(parsed, "hobbyist")["levels"] == ["hobbyist"]


def test_inside_a_technique_step_step_text_and_sub_step_keeps_are_refused() -> None:
    found = refused([{"op": "step_text", "place": "3.2", "text": "Add water to a pot."}], technique_steps=("3", "5"))
    assert "technique_step" in found and "rewrite Step 3 with a step op" in found["technique_step"][0]
    assert "technique_step" in refused([{"op": "step_text", "place": "3", "text": "Melt it."}], technique_steps=("3",))
    assert "technique_step" in refused([{"op": "keep", "place": "5.1"}], technique_steps=("5",))
    # The Step itself may be kept whole, and Steps outside techniques take step_text as before.
    ok = applied([{"op": "keep", "place": "5"}, {"op": "step_text", "place": "7", "text": "Heat the oven to {r19}."}], technique_steps=("5",))
    assert ok["methods"]["hobbyist"][6]["text"] == "Heat the oven to {r19}."
    # Without spans, step_text still works anywhere.
    assert applied([{"op": "step_text", "place": "3.2", "text": "Add water to a pot."}])["methods"]["hobbyist"][2]["substeps"][1] == "Add water to a pot."


def test_a_step_op_takes_a_whole_step_once() -> None:
    assert "unknown_id" in refused([{**MICROWAVE, "place": "3.1"}], new_refs=[BURST])
    assert "two_ops_on_one" in refused([MICROWAVE, {"op": "step_text", "place": "3.1", "text": "Melt it."}], new_refs=[BURST])
    assert "two_ops_on_one" in refused([{"op": "keep", "place": "3.2"}, MICROWAVE], new_refs=[BURST])
    assert "unknown_placeholder" in refused([{**MICROWAVE, "substeps": ["Melt the {r99}."]}])


def test_after_a_whole_step_edit_its_new_sub_steps_are_the_places() -> None:
    first = applied([MICROWAVE], new_refs=[BURST])
    # Step 3 has 3 Sub-steps now: 3.3 is the old 3.5, and 3.4 is gone.
    assert "place_not_at_level" in refused([{"op": "step_text", "place": "3.4", "text": "x"}], first)
    again = applied([{"op": "step_text", "place": "3.3", "text": "Stir until glossy."}], first)
    assert again["methods"]["hobbyist"][2]["substeps"][2] == "Stir until glossy."
