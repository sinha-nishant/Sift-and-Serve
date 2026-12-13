"""The chat page on the brownie (spec-reader-chat §3.5, §8, §9, §14.1 Diff and marks, Scaling,
Level states)."""

import copy
import json
from dataclasses import asdict
from typing import Any

from pydantic import TypeAdapter

from chat_brownie import EQUIPMENT, GROUP, LINE, REF, SPARE_EQUIPMENT, SPARE_LINES, ready_copy, version_content
from recipes_api import chat_blob
from recipes_api.chat_edits import Applied, Copy, apply_turn, new_copy, new_level_states, parse_new_refs, parse_ops
from recipes_api.chat_page import chat_page, copy_scale, marked_text, named_removed, version_recipe
from recipes_api.publish import _plain
from recipes_api.reader import line_amount
from recipes_api.replies import ChatRecipe
from recipes_api.scaling import Overrides, scale_recipe

CONTENT = version_content()
STAMP = {"number": 1, "published_at": "2026-12-01T10:00:00+00:00"}
PAGE = TypeAdapter(ChatRecipe)


def applied(
    ops: list[dict[str, Any]],
    chat_copy: Copy | None = None,
    *,
    level: str = "hobbyist",
    factor: float = 1.0,
    new_refs: list[dict[str, Any]] | None = None,
    content: dict[str, Any] = CONTENT,
) -> Copy:
    result = apply_turn(
        ready_copy() if chat_copy is None else chat_copy,
        content,
        parse_ops(ops),
        parse_new_refs(new_refs or []),
        level,
        factor,
    )
    assert isinstance(result, Applied), result
    return result.copy


def page(
    chat_copy: Copy,
    *,
    level: str = "hobbyist",
    factor: float = 1.0,
    grams: bool = True,
    view: str = "changed",
    states: dict[str, str] | None = None,
    content: dict[str, Any] = CONTENT,
) -> dict[str, Any]:
    if states is None:
        states = new_level_states()
        for name, method in chat_copy["methods"].items():
            if method:
                states[name] = "own_edits"
    found = chat_page(
        content,
        chat_copy,
        states,
        slug="brownies",
        level=level,
        factor=factor,
        grams=grams,
        view="original" if view == "original" else "changed",
        byline="Test Kitchen",
        version=STAMP,
        live_version=STAMP,
    )
    PAGE.validate_python(found)
    return found


def place(found: dict[str, Any], at: str) -> list[dict[str, Any]]:
    """The Parts at a place ("5" or "5.1") of a page."""
    step_n, _, sub_n = at.partition(".")
    step = found["method"][int(step_n) - 1]
    parts: list[dict[str, Any]] = step["substeps"][int(sub_n) - 1]["parts"] if sub_n else step["parts"]
    return parts


def changed_text(parts: list[dict[str, Any]]) -> list[str]:
    return [p["text"] for p in parts if p.get("changed")]


def text_of(parts: list[dict[str, Any]]) -> str:
    return "".join(p["text"] for p in parts)


def line_row(found: dict[str, Any], item_start: str) -> dict[str, Any]:
    return next(x for g in found["groups"] for x in g["lines"] if x["item"].startswith(item_start))


def no_marks(found: dict[str, Any]) -> bool:
    parts = [p for s in found["method"] for p in [*s["parts"], *(x for sub in s["substeps"] for x in sub["parts"])]]
    lines = [x for g in found["groups"] for x in g["lines"]]
    chips = [c for s in found["method"] for c in s["needs"]]
    return (
        not any(p.get("changed") or p.get("removed") for p in parts)
        and all(x["chat"] is None and x["marks"] is None for x in lines)
        and all(c["chat"] is None for c in chips)
        and all(e is None for e in found["equipment_chat"])
    )


COCONUT_TO_BUTTER = {
    "op": "change_line",
    "line": LINE["coconut_oil"],
    "item": "Unsalted butter",
    "prep_note": "melted",
    "measures": [{"kind": "weight", "min": 113, "max": 113, "unit": "g"}, {"kind": "volume", "min": 0.5, "max": 0.5, "unit": "cup"}],
    "liquid": False,
}
NO_SIEVE = [
    {"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]},
    {"op": "add_equipment", "equipment": SPARE_EQUIPMENT[0], "name": "whisk", "ref": "n1"},
    {
        "op": "step_text",
        "place": "5.1",
        "text": "If you have a {n1}, whisk in the {r17} rather than adding them directly. This helps avoid clumps.",
    },
]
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


# ---------- the Original ----------


def test_an_unedited_copy_shows_the_original_with_no_marks() -> None:
    for level in ("hobbyist", "beginner", "expert"):
        changed = page(ready_copy(), level=level)
        original = page(ready_copy(), level=level, view="original")
        assert no_marks(changed) and no_marks(original)
        assert changed == original


def test_the_original_view_is_the_versions_page_without_marks() -> None:
    chat_copy = applied([COCONUT_TO_BUTTER, *NO_SIEVE])
    original = page(chat_copy, view="original")
    assert no_marks(original)
    assert line_row(original, "Cold-pressed").get("chat") is None
    assert "sieve" in original["equipment"] and "whisk" not in original["equipment"]
    assert original["levels"] == ["beginner", "hobbyist", "expert"]
    assert original["version"] == STAMP and original["byline"] == "Test Kitchen"
    assert [s["factor"] for s in original["scales"]] == [0.5, 1.0, 2.0]


# ---------- the word diff ----------


def test_a_whisk_for_the_sieve_marks_the_new_words_and_its_reference() -> None:
    found = page(applied(NO_SIEVE))
    parts = place(found, "5.1")
    assert text_of(parts) == (
        "If you have a whisk, whisk in the all-purpose flour rather than adding them directly. This helps avoid clumps."
    )
    whisk = next(p for p in parts if p.get("kind") == "equipment")
    assert whisk == {"text": "whisk", "kind": "equipment", "changed": True}
    # The Reference and the word for "sift": "in" and the rest survive.
    assert changed_text(parts) == ["whisk", "whisk"]
    flour = next(p for p in parts if p.get("kind") == "ingredient")
    assert "changed" not in flour
    # Words that survive are plain; the rest of the Method has no marks.
    assert not any(p.get("changed") for p in place(found, "5"))
    # The tiles: the sieve in its place, struck through; the whisk after the Original's.
    assert found["equipment"][-1] == "whisk"
    assert found["equipment_chat"] == [None, None, None, "removed", None, "added"]


def test_a_changed_time_marks_the_reference_whole_and_keeps_its_timer() -> None:
    found = page(applied([{"op": "change_time", "ref": REF["bake"], "min": 18, "max": 22}]))
    assert place(found, "11") == [
        {"text": "Bake "},
        {"text": "18–22 minutes", "kind": "duration", "timer": {"min": 18, "max": 22}, "changed": True},
        {"text": ", test for moist crumbs."},
    ]


def test_a_swapped_line_changes_the_references_label_at_every_level() -> None:
    chat_copy = applied([COCONUT_TO_BUTTER])
    for level in ("hobbyist", "beginner", "expert"):
        parts = place(page(chat_copy, level=level), "3.1")
        butter = next(p for p in parts if p["text"] == "unsalted butter")
        assert butter == {"text": "unsalted butter", "kind": "ingredient", "changed": True}
        assert changed_text(parts) == ["unsalted butter"]


def test_a_step_with_no_surviving_word_is_marked_whole() -> None:
    found = page(applied([{"op": "step_text", "place": "12", "text": "Cool completely."}]))
    parts = place(found, "12")
    assert parts == [{"text": "Cool completely.", "changed": True}]


def test_a_restored_line_loses_its_sage() -> None:
    swapped = applied([COCONUT_TO_BUTTER, {"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]}])
    restored = applied(
        [
            {"op": "restore_line", "line": LINE["coconut_oil"]},
            {"op": "restore_equipment", "equipment": EQUIPMENT["sieve"]},
        ],
        swapped,
    )
    assert no_marks(page(restored))


def test_a_rewritten_level_diffs_against_its_own_revision() -> None:
    step = {"op": "step_text", "place": "4", "text": "While the {r6} is warm, add your {r13} to the {r6} with the {r14}. This is called blooming. The {r3} brings out the {r7}. Stir to combine."}
    chat_copy = applied([step], level="beginner")
    states = {**new_level_states(), "beginner": "rewritten"}
    found = page(chat_copy, level="beginner", states=states)
    assert changed_text(place(found, "4")) == ["Stir"]
    # Gone stale, the Level shows its Original Steps again.
    stale = page(chat_copy, level="beginner", states={**states, "beginner": "stale"})
    assert no_marks(stale)
    assert "Mix to combine." in text_of(place(stale, "4"))


def test_a_dropped_items_reference_never_renders_an_empty_name() -> None:
    refs = [
        {"id": "r15", "kind": "equipment", "target": "e2"},
        {"id": "r16", "kind": "equipment", "target": "e9"},
        {"id": "r17", "kind": "ingredient", "target": "i3"},
        {"id": "r18", "kind": "equipment", "target": "e7"},
    ]
    labels = {"r15": {"kind": "equipment", "label": ""}, "r18": {"kind": "equipment", "label": "rolling pin"}}
    original = {"e2": "stand mixer", "i3": ""}
    in_copy = {"e9": "hand mixer", "i3": "Bread Flour"}
    found = named_removed(labels, refs, original, in_copy)
    # Blank or missing: the Original's name, else the copy's; a good label stays.
    assert found["r15"] == {"kind": "equipment", "label": "stand mixer"}
    assert found["r16"] == {"kind": "equipment", "label": "hand mixer"}
    assert found["r17"] == {"kind": "ingredient", "label": "bread flour"}
    assert found["r18"] == {"kind": "equipment", "label": "rolling pin"}
    # Nothing named anywhere: the word for it, never an id or nothing.
    assert named_removed({}, refs[:1], {}, {})["r15"]["label"] == "item"


def test_a_reference_to_a_dropped_item_keeps_its_original_label_struck() -> None:
    chat_copy = applied([{"op": "drop_equipment", "equipment": EQUIPMENT["sieve"]}, {"op": "drop_line", "line": LINE["flour"]}])
    found = page(chat_copy, level="beginner")
    parts = place(found, "5.1")
    assert {"text": "sieve", "kind": "equipment", "removed": True} in parts
    assert {"text": "all-purpose flour", "kind": "ingredient", "removed": True} in parts
    assert not any(p.get("changed") for p in parts)
    # The line stays in its place, as the Original had it, and leaves the chips.
    flour = line_row(found, "All-purpose")
    assert flour["chat"] == "removed" and flour["amount"] == "60 g (½ cup)" and flour["marks"] is None
    chips = [c["item"] for s in found["method"] for c in s["needs"]]
    assert "all-purpose flour" not in chips and "kosher salt" in chips
    assert found["equipment_chat"][3] == "removed" and found["equipment"][3] == "sieve"


def test_an_added_item_dropped_later_is_gone() -> None:
    with_whisk = applied([NO_SIEVE[1]])
    without = applied([{"op": "drop_equipment", "equipment": SPARE_EQUIPMENT[0]}], with_whisk)
    found = page(without)
    assert "whisk" not in found["equipment"] and len(found["equipment"]) == len(found["equipment_chat"])


# ---------- lines and chips ----------


def test_a_new_amount_marks_only_the_amount() -> None:
    cocoa = {
        "op": "change_line",
        "line": LINE["cocoa"],
        "item": "Dutch-process cocoa powder",
        "prep_note": "Add to ganache after prepared",
        "measures": [{"kind": "weight", "min": 45, "max": 45, "unit": "g"}, {"kind": "volume", "min": 0.42, "max": 0.42, "unit": "cup"}],
        "liquid": False,
    }
    row = line_row(page(applied([cocoa])), "Dutch")
    assert row["chat"] == "changed"
    marks = row["marks"]
    assert changed_text(marks["amount"]) and text_of(marks["amount"]) == row["amount"]
    assert changed_text(marks["item"]) == [] and changed_text(marks["prep_note"]) == []
    assert text_of(marks["item"]) == "Dutch-process cocoa powder"


def test_a_swap_that_keeps_a_word_marks_only_the_new_word() -> None:
    refined = {**COCONUT_TO_BUTTER, "item": "Refined coconut oil", "prep_note": ""}
    row = line_row(page(applied([refined])), "Refined")
    assert row["marks"]["item"] == [{"text": "Refined", "changed": True}, {"text": " coconut oil"}]


def test_a_line_with_no_surviving_word_is_marked_whole() -> None:
    found = page(applied([COCONUT_TO_BUTTER, OAT_MILK, {"op": "step_text", "place": "8", "text": "Mix the {r20} and {r21}. Then add the {r22}, {r23} and {n1}."}]))
    butter = line_row(found, "Unsalted")
    assert butter["marks"]["item"] == [{"text": "Unsalted butter", "changed": True}]
    assert butter["looked_up"] is False
    oat = line_row(found, "Oat milk")
    assert oat["chat"] == "added" and oat["marks"] is None
    assert line_row(found, "Granulated")["marks"] is None and line_row(found, "Granulated")["chat"] is None
    # Chips: the changed and added lines take their state.
    chips = {c["item"]: c["chat"] for s in found["method"] for c in s["needs"]}
    assert chips["unsalted butter"] == "changed" and chips["oat milk"] == "added" and chips["granulated sugar"] is None


def test_marked_text_marks_an_inserted_or_replaced_run() -> None:
    assert marked_text("unsalted butter", "salted butter") == [{"text": "salted", "changed": True}, {"text": " butter"}]
    assert marked_text("", "melted") == [{"text": "melted", "changed": True}]
    assert marked_text("melted", "") == []
    assert marked_text("melted", "melted") == [{"text": "melted"}]


def test_a_changed_line_has_no_sources_entry() -> None:
    content = copy.deepcopy(CONTENT)
    sugar = next(x for g in content["recipe"]["groups"] for x in g["lines"] if x["id"] == LINE["sugar"])
    sugar["measures"][1].update(source="https://www.kingarthurbaking.com/learn/ingredient-weight-chart", source_note="King Arthur Baking")
    original = page(new_copy(content), content=content)
    assert [s["item"] for s in original["sources"]] == ["granulated sugar"]
    assert line_row(original, "Granulated")["looked_up"] is True
    new_sugar = {
        "op": "change_line",
        "line": LINE["sugar"],
        "item": "Brown sugar",
        "prep_note": "",
        "measures": [{"kind": "weight", "min": 150, "max": 150, "unit": "g"}, {"kind": "volume", "min": 0.75, "max": 0.75, "unit": "cup"}],
        "liquid": False,
    }
    found = page(applied([new_sugar], new_copy(content), content=content), content=content)
    assert found["sources"] == [] and line_row(found, "Brown")["looked_up"] is False


# ---------- Scales ----------


def test_amounts_written_at_two_times_show_right_at_every_scale() -> None:
    sugar = {
        "op": "change_line",
        "line": LINE["sugar"],
        "item": "Granulated sugar",
        "prep_note": "",
        "measures": [{"kind": "weight", "min": 400, "max": 400, "unit": "g"}, {"kind": "volume", "min": 2, "max": 2, "unit": "cup"}],
        "liquid": False,
    }
    chat_copy = applied([sugar], factor=2.0)
    assert line_row(page(chat_copy, factor=1.0), "Granulated")["amount"] == "200 g (1 cup)"
    assert line_row(page(chat_copy, factor=2.0), "Granulated")["amount"] == "400 g (2 cups)"
    # ½× isn't available for the brownie, but its Scale of the copy is still right.
    half = copy_scale(version_recipe(CONTENT), chat_copy, 0.5)
    line = next(x for g in chat_copy["groups"] for x in g["lines"] if x["id"] == LINE["sugar"])
    assert line_amount(line, half.measures[LINE["sugar"]]) == "100 g (½ cup)"


def with_bake_override() -> dict[str, Any]:
    """The brownie with the Author's 35–40 minute bake time at 2×, as Publish stores it."""
    content = version_content()
    recipe = content["recipe"]
    overrides = Overrides(bake_time=(35, 40), was=scale_recipe(recipe, 2).overridable)
    content["overrides"]["2.0"] = _plain(asdict(overrides))
    content["scales"]["2.0"] = _plain(asdict(scale_recipe(recipe, 2, overrides)))
    return content


def test_the_authors_bake_time_applies_only_to_an_unchanged_bake_time() -> None:
    content = with_bake_override()
    bake = [p for p in place(page(ready_copy(), factor=2.0, content=content), "11") if p.get("kind")]
    assert bake[0]["text"] == "35–40 minutes" and "changed" not in bake[0]
    changed = applied([{"op": "change_time", "ref": REF["bake"], "min": 18, "max": 22}], content=content)
    bake = [p for p in place(page(changed, factor=2.0, content=content), "11") if p.get("kind")]
    assert bake[0] == {"text": "18–22 minutes", "kind": "duration", "timer": {"min": 18, "max": 22}, "changed": True}


def test_the_bake_reference_comes_from_the_original_after_a_reworded_step() -> None:
    content = with_bake_override()
    reworded = applied([{"op": "step_text", "place": "11", "text": "Leave it in for {r25}, test for moist crumbs."}], content=content)
    parts = place(page(reworded, factor=2.0, content=content), "11")
    assert {"text": "35–40 minutes", "kind": "duration", "timer": {"min": 35, "max": 40}} in parts


def test_a_chat_added_time_renders_at_beginner_and_expert() -> None:
    wait = [{"id": "n1", "kind": "duration", "min": 5, "max": 5, "unit": "min"}]
    first = applied([{"op": "step_text", "place": "8", "text": "Mix the {r20} and {r21}. Rest for {n1}."}], new_refs=wait)
    added = next(r for r in first["refs"] if r["id"] not in {x["id"] for x in CONTENT["recipe"]["refs"]})
    assert added["id"] == "r28"
    text = "Mix the {r20} and {r21} in a separate bowl. Then add the {r22} and {r23}. Rest for {r28}."
    beginner = applied([{"op": "step_text", "place": "8", "text": text}], first, level="beginner")
    both = applied([{"op": "step_text", "place": "8", "text": text}], beginner, level="expert")
    for level in ("beginner", "expert"):
        parts = place(page(both, level=level), "8")
        assert "{r28}" not in text_of(parts)
        assert {"text": "5 minutes", "kind": "duration", "timer": {"min": 5, "max": 5}, "changed": True} in parts
    # Beginner's own wait still renders.
    assert "1 minute" in text_of(place(page(both, level="beginner"), "5.2"))


def test_chat_added_temperatures_sizes_and_short_waits_survive_the_stored_copy_and_render() -> None:
    new_refs = [
        {"id": "n1", "kind": "temperature", "min": 350, "max": 350, "unit": "F"},
        {"id": "n2", "kind": "size", "min": 0.5, "max": 0.5, "unit": "inch"},
        {"id": "n3", "kind": "duration", "min": 20 / 60, "max": 0.5, "unit": "min"},
    ]
    text = "Warm the oven to {n1}, roll the dough {n2} thick, and microwave in {n3} bursts."
    first = applied([{"op": "step_text", "place": "8", "text": text}], new_refs=new_refs)
    added = [r for r in first["refs"] if r["id"] not in {x["id"] for x in CONTENT["recipe"]["refs"]}]
    assert [(r["id"], r["kind"], r["unit"], r["convection"]) for r in added] == [
        ("r28", "temperature", "F", 0.0), ("r29", "size", "inch", 0.0), ("r30", "duration", "min", 0.0),
    ]  # fmt: skip
    # As the database keeps it (JSON) and as an anonymous chat's signed blob carries it.
    stored = json.loads(json.dumps(first))
    payload = {"chat_key": "k", "version_id": 1, "copy": stored, "turns": [], "level_states": new_level_states(), "issued_at": ""}
    blob = chat_blob.verify(chat_blob.sign(payload, "test-key"), "test-key")["copy"]
    for kept in (stored, blob):
        parts = place(page(kept), "8")
        assert text_of(parts) == "Warm the oven to 350°F (180°C), roll the dough ½″ thick, and microwave in 20–30 seconds bursts."
        assert {"text": "20–30 seconds", "kind": "duration", "timer": {"min": 20 / 60, "max": 0.5}, "changed": True} in parts
    # A later turn builds on them: a Level rewrite's Steps may use them.
    beginner = applied([{"op": "step_text", "place": "8", "text": "Warm the oven to {r28}. Roll it {r29} thick."}], stored, level="beginner")
    assert "350°F (180°C)" in text_of(place(page(beginner, level="beginner"), "8"))


def test_the_batch_size_controls_bake_times_follow_a_changed_bake_time() -> None:
    content = with_bake_override()
    changed = applied([{"op": "change_time", "ref": REF["bake"], "min": 40, "max": 45}], content=content)
    for factor in (1.0, 2.0):
        found = page(changed, factor=factor, content=content)
        assert [s["bake_time"] for s in found["scales"]] == ["40–45 minutes"] * 3
    original = page(changed, factor=2.0, content=content, view="original")
    assert [s["bake_time"] for s in original["scales"]][1:] == ["27–30 minutes", "35–40 minutes"]


def test_an_unedited_copy_at_every_scale_is_the_original_with_the_authors_overrides() -> None:
    content = with_bake_override()
    for factor in (0.5, 1.0, 2.0):
        changed = page(ready_copy(), factor=factor, content=content)
        assert no_marks(changed)
        assert changed == page(ready_copy(), factor=factor, content=content, view="original")


def test_pan_yield_and_warning_at_two_times_are_the_stored_scales() -> None:
    chat_copy = applied([COCONUT_TO_BUTTER, *NO_SIEVE])
    changed = page(chat_copy, factor=2.0)
    original = page(chat_copy, factor=2.0, view="original")
    for key in ("pan", "makes", "untested_warning", "opening_note"):
        assert changed[key] == original[key]
    assert changed["untested_warning"] and changed["equipment"][0] == original["equipment"][0] == "9×13 rectangular pan"


# ---------- a Step rewritten whole (§6.3 `step`) ----------

STEP3 = CONTENT["recipe"]["method"][2]


def whole3(substeps: list[str], text: str | None = None) -> dict[str, Any]:
    return {"op": "step", "place": "3", "text": STEP3["text"] if text is None else text, "substeps": substeps}


def test_a_reordered_step_marks_only_its_new_words_and_numbers_its_sub_steps_anew() -> None:
    subs = STEP3["substeps"]
    # 3.5 moved first, 3.4 dropped, a new Sub-step at the end.
    found = page(applied([whole3([subs[4], subs[0], subs[1], subs[2], "Stir until smooth."])]))
    step = found["method"][2]
    assert [s["number"] for s in step["substeps"]] == ["3.1", "3.2", "3.3", "3.4", "3.5"]
    # A Sub-step that only moved has no marks, though another was at its place before.
    for at in ("3.1", "3.2", "3.3", "3.4"):
        assert changed_text(place(found, at)) == [], at
    # The moved one keeps its timer-free temperature and its thermometer chip; the new one is marked whole.
    assert place(found, "3.5") == [{"text": "Stir until smooth.", "changed": True}]
    assert not any(p.get("changed") for p in step["parts"])


def test_a_sub_step_edited_and_moved_is_diffed_against_the_one_it_came_from() -> None:
    subs = STEP3["substeps"]
    edited = subs[3].replace("take the bowl off the heat", "take the bowl out of the microwave")
    found = page(applied([whole3([edited, subs[0]])]))
    # Old 3.4 is now 3.1: only the new words are marked, not the whole Sub-step.
    assert changed_text(place(found, "3.1")) == ["out of", "microwave"]
    # The moved {r10} renders in its new place, unmarked.
    assert {"text": "1–2 minutes", "kind": "duration"} in place(found, "3.1")
    assert changed_text(place(found, "3.2")) == []


def test_a_placeholder_moved_to_another_sub_step_renders_there() -> None:
    subs = STEP3["substeps"]
    moved = whole3([subs[0], "Heat the water and set the bowl on top, then add the {r9} of water.", *subs[2:]])
    found = page(applied([moved]))
    parts = place(found, "3.2")
    # Too little like any Sub-step before (a fifth of its words at its own place), it is new: marked whole.
    assert {"text": "1–2 cups", "kind": "fixed_amount", "changed": True} in parts
    assert text_of(parts) == "Heat the water and set the bowl on top, then add the 1–2 cups of water."


def test_a_brand_new_sub_step_at_an_old_place_is_marked_whole() -> None:
    subs = STEP3["substeps"]
    new = "Microwave the bowl in short bursts, stirring between each."
    found = page(applied([whole3([subs[0], new, *subs[2:]])]))
    # It shares "the bowl" with the old 3.2, but that doesn't make it an edit of it.
    assert place(found, "3.2") == [{"text": new, "changed": True}]
    # A Sub-step edited in place is still diffed against its old self.
    edited = subs[3].replace("take the bowl off the heat", "take the bowl out of the microwave")
    kept = page(applied([whole3([*subs[:3], edited, subs[4]])]))
    assert changed_text(place(kept, "3.4")) == ["out of", "microwave"]


def test_a_whole_step_edit_round_trips_through_storage_and_the_signed_blob() -> None:
    subs = STEP3["substeps"]
    new_refs = [{"id": "n1", "kind": "duration", "min": 0.5, "max": 0.5, "unit": "min"}]
    first = applied([whole3([subs[0], "Microwave in {n1} bursts, stirring after each.", subs[4]], "Make the {r6} in the microwave.")], new_refs=new_refs)
    stored = json.loads(json.dumps(first))
    payload = {"chat_key": "k", "version_id": 1, "copy": stored, "turns": [], "level_states": new_level_states(), "issued_at": ""}
    blob = chat_blob.verify(chat_blob.sign(payload, "test-key"), "test-key")["copy"]
    for kept in (stored, blob):
        assert kept == first
        found = page(kept)
        assert [s["number"] for s in found["method"][2]["substeps"]] == ["3.1", "3.2", "3.3"]
        assert {"text": "30 seconds", "kind": "duration", "timer": {"min": 0.5, "max": 0.5}, "changed": True} in place(found, "3.2")
        # The original view still has the whole Original Step.
        assert len(page(kept, view="original")["method"][2]["substeps"]) == 5
    # A later turn builds on the new shape: 3.3 is the old 3.5 now.
    later = applied([{"op": "step_text", "place": "3.3", "text": "Watch for pooling oil."}], blob)
    assert later["methods"]["hobbyist"][2]["substeps"] == [subs[0], "Microwave in {r28} bursts, stirring after each.", "Watch for pooling oil."]


def test_a_level_rewrite_after_a_whole_step_edit_writes_its_own_shape() -> None:
    subs = STEP3["substeps"]
    first = applied([whole3([subs[0], "Microwave it, stirring often.", subs[4]])])
    beginner_step3 = CONTENT["revisions"]["beginner"]["method"][2]
    rewrite = [{"op": "step", "place": "3", "text": beginner_step3["text"], "substeps": ["Put the {r7} and {r8} in a bowl.", "Microwave it, stirring often."]}]
    rewritten = applied(rewrite, first, level="beginner")
    assert rewritten["methods"]["beginner"][2]["substeps"] == ["Put the {r7} and {r8} in a bowl.", "Microwave it, stirring often."]
    found = page(rewritten, level="beginner", states={**new_level_states(), "hobbyist": "own_edits", "beginner": "rewritten"})
    assert [s["number"] for s in found["method"][2]["substeps"]] == ["3.1", "3.2"]
    # Hobbyist keeps its own shape.
    assert len(page(rewritten)["method"][2]["substeps"]) == 3


def test_a_sub_step_trimmed_and_moved_up_is_diffed_against_the_one_it_came_from() -> None:
    # As a live turn wrote it: old 3.2 dropped, so old 3.4, trimmed to its first sentence, is 3.3.
    subs = STEP3["substeps"]
    trimmed = "As soon as the {r7} has completely melted and incorporated, stop heating and stir until smooth."
    found = page(applied([whole3([subs[0], "Microwave it in short bursts.", trimmed, subs[4]])]))
    # Only the new words; "As soon as the dark chocolate has completely melted" is as it was.
    assert changed_text(place(found, "3.3")) == ["stop", "heating", "stir", "smooth"]
    assert changed_text(place(found, "3.4")) == []
