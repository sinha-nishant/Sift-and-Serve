"""The numbers part of Processing's review, shared with Recipe chat's number review
(`number_refs`): units as the Recipe stores them, and a fix made only on an exact match."""

import pytest

from recipes_api.number_refs import IMPORT_KINDS, fill, fill_all, number_ref, number_schema, numbers_rule, overlaps, slot_span, unit_follows


@pytest.mark.parametrize(
    ("kind", "low", "high", "unit", "expected"),
    [
        ("duration", 20, 30, "sec", (20 / 60, 0.5, "min")),
        ("duration", 45, 0, "seconds", (0.75, 0.75, "min")),
        ("duration", 1, 2, "hours", (60, 120, "min")),
        ("duration", 5, 5, "min", (5, 5, "min")),
        ("duration", 1, 0, "fortnight", None),
        ("size", 8, 0, "inches", (8, 8, "inch")),
        ("size", 8, 0, "cm", None),
        ("temperature", 350, 0, "F", (350, 350, "F")),
        ("temperature", 180, 0, "°C", (356, 356, "F")),
        ("temperature", 95, 115, "f", (95, 115, "F")),
        ("temperature", 350, 0, "K", None),
    ],
)
def test_a_number_is_stored_in_the_recipes_units(
    kind: str, low: float, high: float, unit: str, expected: tuple[float, float, str] | None
) -> None:
    ref = number_ref(kind, low, high, unit)
    assert (ref and (ref["min"], ref["max"], ref["unit"])) == expected
    if ref is not None:
        assert (ref["kind"], ref["target"], ref["fraction"], ref["convection"]) == (kind, "", 0, 0)


TEXT = "Microwave on medium power in 20-30 second bursts, stirring well."


def test_a_fix_is_made_only_when_its_text_is_the_step_exactly() -> None:
    assert fill(TEXT, "20-30", "Microwave on medium power in {new} bursts, stirring well.", "{n1}") == (
        "Microwave on medium power in {n1} bursts, stirring well."
    )
    # Any other character changed, the number's words not in the slot, or two slots: no fix.
    assert fill(TEXT, "20-30", "Microwave on low power in {new} bursts, stirring well.", "{n1}") is None
    assert fill(TEXT, "20-30", "{new} on medium power in 20-30 second bursts, stirring well.", "{n1}") is None
    assert fill(TEXT, "20-30", "Microwave on medium power in {new} bursts, {new}.", "{n1}") is None
    assert fill(TEXT, "20-30", "Microwave {new}.", "{n1}") is None  # more than 40 characters in the slot
    assert fill(TEXT, "20-30", "", "{n1}") is None


def test_processings_review_takes_its_kinds_and_the_chat_adds_existing() -> None:
    assert number_schema()["properties"]["kind"]["enum"] == list(IMPORT_KINDS)
    assert "existing" not in number_schema()["properties"]
    chat = number_schema(("duration", "temperature", "size"), ["r10"])
    assert chat["properties"]["existing"] == {"type": "string", "enum": ["", "r10"]}
    assert list(chat["properties"])[-1] == "fixed_text" and chat["required"] == list(chat["properties"])
    assert numbers_rule().startswith("NUMBERS LEFT PLAIN\nCode found number words in Steps")


def test_several_slots_in_one_text_are_matched_as_written_and_filled_right_to_left() -> None:
    text = "Bake at 180°C for 20 minutes."
    first = slot_span(text, "180", "Bake at {new} for 20 minutes.")
    second = slot_span(text, "20", "Bake at 180°C for {new}.")
    assert first == (8, 13) and second == (18, 28)
    assert not overlaps(second, [first]) and overlaps((10, 20), [first])
    assert fill_all(text, [(first, "{r1}"), (second, "{r2}")]) == "Bake at {r1} for {r2}."
    assert fill_all(text, [(second, "{r2}"), (first, "{r1}")]) == "Bake at {r1} for {r2}."


@pytest.mark.parametrize(
    ("text", "end", "follows"),
    [
        ("in 30 seconds", 5, True),
        ("in 30-second bursts", 5, True),
        ("at 180 °C", 6, True),
        ('an 8" pan', 4, True),
        ("for 2 hrs", 5, True),
        ("for {r1} in the microwave", 8, False),
        ("for {r1}, stirring", 8, False),
        ("in 3 batches", 4, False),
        ("2 minced cloves", 1, False),
    ],
)
def test_a_unit_word_right_after_a_slot_is_found(text: str, end: int, follows: bool) -> None:
    assert unit_follows(text, end) is follows
