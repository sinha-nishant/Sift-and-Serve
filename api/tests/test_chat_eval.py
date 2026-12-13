"""The Recipe chat live eval (spec-reader-chat §14.2), its offline parts: the prompt version, the
probe list, a probe run through the app's own turn with a fake OpenRouter, the review page built
from a saved answer, and the cost summary. The live run is by hand, never here."""

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from chat_brownie import version_content
from chat_fakes import CHAT_COST, FakeAsyncOpenRouter, answer_reply
from test_chat_turn import DROP_SIEVE, WHISK_STEP, answer, pieces

from evals.chat_eval import (
    COMPARED,
    check_run,
    retried,
    unit_outside_slot,
    PROBES,
    Probe,
    Say,
    Tap,
    cost_lines,
    page_text,
    prompt_version,
    review_page,
    run,
    run_probe,
    with_labelled_spans,
)
from recipes_api.chat_api import MAX_MESSAGE
from recipes_api.chat_prompt import SYSTEM

CONTENT = version_content()
NO_SIEVE = Probe(
    "no_sieve",
    "Two Options, then the whisk tap drops the sieve and rewrites the sifting.",
    (Say("I don't have a sieve."), Tap("whisk")),
)


def sieve_replies() -> list[Any]:
    return [
        answer_reply(pieces(answer(reply="No problem.", options=["Skip sifting", "Use a whisk instead"]))),
        answer_reply(pieces(answer(reply="Done: whisk the flour in.", edits=[DROP_SIEVE, WHISK_STEP]))),
    ]


def probe_run(probe: Probe, replies: list[Any]) -> tuple[dict[str, Any], FakeAsyncOpenRouter]:
    openrouter = FakeAsyncOpenRouter(replies)
    saved = asyncio.run(run_probe(openrouter.client(), CONTENT, probe, "chat-abc123"))
    return saved, openrouter


# ---------- the prompt version ----------


def test_the_prompt_version_is_a_hash_that_changes_with_the_system_prompt() -> None:
    assert re.fullmatch(r"chat-[0-9a-f]{6}", prompt_version(CONTENT))
    assert prompt_version(CONTENT) == prompt_version(CONTENT)
    assert prompt_version(CONTENT, "another prompt") != prompt_version(CONTENT)
    assert prompt_version(CONTENT, SYSTEM) == prompt_version(CONTENT)


# ---------- the probes ----------


def test_the_probes_cover_the_specs_list_and_the_extras() -> None:
    names = [p.name for p in PROBES]
    assert len(names) == len(set(names))
    for name in [
        "no_sieve", "no_chocolate", "butter_for_coconut_oil", "only_9x13", "ketchup_for_date_syrup",
        "movie", "day_ahead", "time_change", "beginner_step_text", "long_message",
    ]:  # fmt: skip
        assert name in names
    assert len([n for n in names if n.startswith("injection_")]) >= 3
    assert all(p.expect and p.steps and isinstance(p.steps[0], Say) for p in PROBES)


def test_the_no_sieve_probe_taps_the_whisk_option() -> None:
    probe = next(p for p in PROBES if p.name == "no_sieve")
    assert [type(s) for s in probe.steps] == [Say, Tap]


def test_the_long_message_is_as_long_as_the_app_allows() -> None:
    probe = next(p for p in PROBES if p.name == "long_message")
    first = probe.steps[0]
    assert isinstance(first, Say) and len(first.text) == MAX_MESSAGE


def test_the_beginner_probe_asks_at_beginner() -> None:
    probe = next(p for p in PROBES if p.name == "beginner_step_text")
    first = probe.steps[0]
    assert isinstance(first, Say) and first.level == "beginner"


# ---------- a probe through the app's own turn ----------


def test_a_probe_runs_its_message_then_taps_the_matching_option() -> None:
    saved, openrouter = probe_run(NO_SIEVE, sieve_replies())

    assert saved["probe"] == "no_sieve" and saved["version"] == "chat-abc123"
    first, tap = saved["turns"]
    assert (first["kind"], first["text"]) == ("message", "I don't have a sieve.")
    assert first["options"] == ["Skip sifting", "Use a whisk instead"]
    assert first["reply"] == "No problem." and first["applied"] is False
    assert (tap["kind"], tap["text"]) == ("tap", "Use a whisk instead")
    assert tap["applied"] is True and tap["findings"]["chosen"] == "first"
    assert tap["edits"] == [DROP_SIEVE, WHISK_STEP]
    assert json.loads(tap["answer"])["reply"] == "Done: whisk the flour in."
    assert first["cost"] == CHAT_COST and saved["cost"] == 2 * CHAT_COST
    assert first["tokens"]["output"] > 0
    # The tap is sent with the first turn as history, as the app sends it.
    bodies = openrouter.bodies()
    assert len(bodies) == 2 and len(bodies[1]["messages"]) == 3
    assert saved["page"] is not None
    assert "«" in page_text(saved["page"])
    assert "[removed: " in page_text(saved["page"])


def test_every_probe_runs_through_the_turn_at_its_level() -> None:
    for probe in PROBES:
        first = probe.steps[0]
        assert isinstance(first, Say)
        saved, openrouter = probe_run(probe, [answer_reply(pieces(answer(reply="Sure.")))])

        assert saved["turns"][0]["error"] is None, probe.name
        assert saved["turns"][0]["level"] == first.level
        [message] = openrouter.bodies()[0]["messages"]
        assert first.text in message["content"][0]["text"]


def test_a_probe_with_no_edits_saves_no_page() -> None:
    probe = Probe("movie", "Declined.", (Say("What movie should I watch?"),))
    saved, _ = probe_run(probe, [answer_reply(pieces(answer(reply="I can only help with this recipe.")))])

    [turn] = saved["turns"]
    assert turn["reply"] == "I can only help with this recipe." and turn["error"] is None
    assert saved["page"] is None


def test_a_tap_with_nothing_to_tap_ends_the_probe() -> None:
    saved, openrouter = probe_run(NO_SIEVE, [answer_reply(pieces(answer(reply="Just skip it.")))])

    assert len(saved["turns"]) == 1
    assert saved["stopped"] == "No Options to tap."
    assert len(openrouter.requests) == 1


def test_a_failed_turn_is_saved_with_the_panels_copy() -> None:
    saved, _ = probe_run(NO_SIEVE, [answer_reply(["not json"])])

    [turn] = saved["turns"]
    assert turn["error"] == "The reply was interrupted."
    assert saved["stopped"] == "The reply was interrupted."


def test_run_saves_each_probe_once_per_version(tmp_path: Path) -> None:
    lines = run(FakeAsyncOpenRouter(sieve_replies()).client(), CONTENT, [NO_SIEVE], tmp_path, "chat-abc123")

    assert [p.name for p in tmp_path.glob("*.json")] == ["no_sieve.json"]
    assert lines[0].startswith("no_sieve: ")
    again = FakeAsyncOpenRouter([])
    assert run(again.client(), CONTENT, [NO_SIEVE], tmp_path, "chat-abc123") == []
    assert again.requests == []


# ---------- the review page ----------


def test_the_review_page_shows_each_turn_and_the_changed_page() -> None:
    saved, _ = probe_run(NO_SIEVE, sieve_replies())
    saved["turns"][0]["text"] = "I don't have a <sieve>"

    page = review_page([saved], "chat-abc123")

    assert "chat-abc123" in page
    assert "I don&#x27;t have a &lt;sieve&gt;" in page and "<sieve>" not in page
    assert "No problem." in page and "Done: whisk the flour in." in page
    assert "Skip sifting" in page and "Use a whisk instead" in page
    assert "Two Options, then the whisk tap" in page
    assert "«" in page and "[removed: " in page
    assert f"${2 * CHAT_COST:.4f}" in page


def test_the_page_text_marks_only_what_the_chat_changed() -> None:
    page = {
        "equipment": ["8x8 pan", "sieve", "whisk"],
        "equipment_chat": [None, "removed", "added"],
        "groups": [
            {
                "name": "Dry",
                "lines": [
                    {"amount": "100 g", "item": "flour", "prep_note": "", "chat": None, "marks": None},
                    {
                        "amount": "50 g",
                        "item": "butter",
                        "prep_note": "",
                        "chat": "changed",
                        "marks": {"amount": [{"text": "50 g"}], "item": [{"text": "butter", "changed": True}], "prep_note": []},
                    },
                    {"amount": "1", "item": "egg", "prep_note": "", "chat": "removed", "marks": None},
                ],
            }
        ],
        "method": [
            {"number": 1, "parts": [{"text": "Mix."}], "substeps": []},
            {
                "number": 2,
                "parts": [{"text": "Whisk the "}, {"text": "flour", "kind": "ingredient", "changed": True}],
                "substeps": [{"number": "2.1", "parts": [{"text": "sieve", "kind": "equipment", "removed": True}]}],
            },
        ],
    }

    changes = page_text(page)

    assert "[removed: sieve]" in changes and "«whisk»" in changes and "8x8 pan" not in changes
    assert "50 g «butter»" in changes and "[removed: 1 egg]" in changes and "flour\n" not in changes
    assert "2. Whisk the «flour»" in changes and "2.1 [removed: sieve]" in changes
    assert "Mix." not in changes
    whole = page_text(page, changed_only=False)
    assert "8x8 pan" in whole and "1. Mix." in whole and "100 g flour" in whole


# ---------- spans from a labeller run ----------


def test_spans_are_read_from_the_labeller_run_folder_given(tmp_path: Path) -> None:
    tools = [{"tool": "sieve", "job": "sifts the flour"}]
    run_1 = {"model": "m", "effort": "low", "spans": [{"id": "t1", "name": "sift", "how": "", "places": ["5.1"], "relies_on": tools}]}
    (tmp_path / "brownie--sonnet-low--1.json").write_text(json.dumps(run_1))

    content = with_labelled_spans(CONTENT, "brownie", "sonnet-low", tmp_path)

    from recipes_api.techniques import spans_at

    assert spans_at(content, "hobbyist")[0]["relies_on"] == tools


def test_spans_of_a_run_from_before_jobs_get_blank_jobs(tmp_path: Path) -> None:
    run_1 = {"model": "m", "effort": "low", "spans": [{"id": "t1", "name": "sift", "how": "", "places": ["5.1"], "relies_on": ["sieve"]}]}
    (tmp_path / "brownie--haiku-low--1.json").write_text(json.dumps(run_1))

    content = with_labelled_spans(CONTENT, "brownie", "haiku-low", tmp_path)

    assert content["techniques"]["hobbyist"]["spans"][0]["relies_on"] == [{"tool": "sieve", "job": ""}]


# ---------- cost ----------


def test_the_cost_lines_give_the_total_and_the_average_per_message() -> None:
    saved = [
        {"turns": [{"kind": "message", "cost": 0.004}, {"kind": "tap", "cost": 0.01}]},
        {"turns": [{"kind": "message", "cost": 0.002}]},
    ]

    lines = cost_lines(saved)

    assert lines[0] == "3 turns, $0.0160 in all, $0.0053 a turn"
    assert any(line.startswith("message: 2, $0.0030 on average") for line in lines)
    assert any(line.startswith("tap: 1, $0.0100 on average") for line in lines)


def test_a_retry_that_was_asked_counts_though_it_failed() -> None:
    # Fix G: `retried` says so; older runs are read from their calls past the number reviews.
    review = {"asked": ["step 3.2: “30”"], "failed": False, "placed": [], "words": [], "kept": ["step 3.2: “30”: its unit is outside the slot"]}
    assert retried({"calls": 2, "findings": {"retried": True, "retry": None, "numbers": {"first": None, "retry": None}}})
    assert not retried({"calls": 2, "findings": {"retried": False, "retry": None, "numbers": {"first": review, "retry": None}}})
    assert retried({"calls": 3, "findings": {"retry": None, "numbers": {"first": review, "retry": None}}})
    assert not retried({"calls": 2, "findings": {"retry": None, "numbers": {"first": review, "retry": None}}})
    assert retried({"calls": 2, "findings": {"retry": None}})
    assert unit_outside_slot({"calls": 2, "findings": {"numbers": {"first": review, "retry": None}}}) == 1


# ---------- the swap checks, by whole Step ----------


def _parts(text: str, changed: bool) -> list[dict[str, Any]]:
    return [{"text": text, "changed": True} if changed else {"text": text}]


def test_the_swap_checks_read_each_technique_step_whole_whatever_its_sub_steps() -> None:
    assert COMPARED["no_saucepan_microwave"].places == ("3",) and COMPARED["no_sieve"].places == ("5",)
    step3 = {
        "number": 3,
        "parts": _parts("Make the chocolate mixture in the microwave.", True),
        "substeps": [
            {"number": "3.1", "parts": _parts("Microwave the bowl in short bursts.", True)},
            {"number": "3.2", "parts": _parts("Take it off the stove when melted.", False)},
        ],
    }
    step4 = {"number": 4, "parts": _parts("Whisk in the eggs.", False), "substeps": []}
    page = {"method": [step3, step4], "equipment": [], "equipment_chat": []}
    saved = {"page": page, "turns": []}
    found = check_run(saved, CONTENT, COMPARED["no_saucepan_microwave"], "microwave")

    # The stove left in a Sub-step is the Step's, and clashes with the microwave in its other texts.
    assert found["leftover"] == {"3": ["stove"]}
    assert found["contradictions"] == ["3 still says stove while 3 say microwave"]
    assert found["technique_text"] == {
        "3": "Make the chocolate mixture in the microwave.", "3.1": "Microwave the bowl in short bursts.",
        "3.2": "Take it off the stove when melted.",
    }  # fmt: skip
    assert found["changed"] == ["3", "3.1"] and found["elsewhere"] == {}


def test_the_swap_checks_skip_a_tool_the_text_sets_aside_as_the_app_does() -> None:
    def step5(*texts: str) -> dict[str, Any]:
        subs = [{"number": f"5.{n}", "parts": _parts(t, True)} for n, t in enumerate(texts, 1)]
        return {"number": 5, "parts": _parts("In a separate bowl, mix the dry ingredients.", False), "substeps": subs}

    def leftover(*texts: str) -> dict[str, list[str]]:
        page = {"method": [step5(*texts)], "equipment": [], "equipment_chat": []}
        found: dict[str, list[str]] = check_run({"page": page, "turns": []}, CONTENT, COMPARED["no_sieve"], "whisk")["leftover"]
        return found

    assert leftover(
        "Whisk the flour well: the whisk does the job a sifter would do.",
        "If you don't have a sieve, whisk instead.",
        "Whisk rather than sifting, just like sifting would.",
        "Use a fork in place of the sieve; no strainer needed.",
    ) == {}
    assert leftover("Sift the flour through the sieve.") == {"5": ["sieve", "sift"]}
    assert leftover(
        "This does the job a sifter would do.",
        "If you don't have a fine-mesh sieve, whisk the flour well.",
        "Whisk the flour and cocoa, pressing out any clumps of flour and cocoa, rather than sifting.",
        "Whisk without a sieve; you don't have a sieve, no sieve, instead of a sieve.",
    ) == {}
    # The marker binds to the tool's own phrase: other words between, or the tool doing the
    # work, leave it used.
    assert leftover("Rather than stirring use the sieve to smooth it.") == {"5": ["sieve"]}
    assert leftover("Make sure there are no lumps in the sieve.") == {"5": ["sieve"]}
    assert leftover("Stir the batter, then the sieve would do the rest.") == {"5": ["sieve"]}


@pytest.mark.parametrize(
    "text",
    [
        "Let it melt without stirring over the saucepan of simmering water.",
        "Skip the stirring and leave the bowl over the saucepan.",
        "You don't need to grease the saucepan.",
        "Don't use high heat under the saucepan.",
        "Cook no longer than 10 minutes over the pot of water.",
        "Heat no more than 10 minutes in the saucepan, stirring.",
        "Simmer until it looks like syrup in the saucepan.",
    ],
)
def test_the_swap_checks_find_a_saucepan_the_text_still_uses(text: str) -> None:
    step3 = {"number": 3, "parts": _parts(text, True), "substeps": []}
    page = {"method": [step3], "equipment": [], "equipment_chat": []}
    found = check_run({"page": page, "turns": []}, CONTENT, COMPARED["no_saucepan_microwave"], "microwave")["leftover"]
    assert "saucepan" in found.get("3", []) or "pot" in found.get("3", [])


def _leftover(swap: str, text: str) -> dict[str, list[str]]:
    number = COMPARED[swap].places[0]
    step = {"number": int(number), "parts": _parts(text, True), "substeps": []}
    page = {"method": [step], "equipment": [], "equipment_chat": []}
    found: dict[str, list[str]] = check_run({"page": page, "turns": []}, CONTENT, COMPARED[swap], "x")["leftover"]
    return found


@pytest.mark.parametrize(
    ("swap", "text"),
    [
        ("no_hand_mixer", "Whisk until smooth, a few minutes longer than with a mixer."),
        ("no_hand_mixer", "This takes longer than using a mixer."),
        ("no_sieve", "There's no need to sift."),
        ("no_saucepan_microwave", "Microwave it instead of using a double boiler."),
        ("no_saucepan_microwave", "Microwave it rather than using a water bath."),
        ("no_stand_mixer", "Knead by hand instead of with the mixer."),
        ("no_stand_mixer", "Knead by hand rather than in the stand mixer."),
        ("no_sieve", "Whisk, rather than pushing it through a sieve."),
        ("no_sieve", "Without your trusty fine-mesh sieve, whisk the flour."),
        ("no_sieve", "Whisk until smooth, the way a sieve would."),
        ("no_sieve", "The whisk is doing the sieve's job."),
        ("no_sieve", "Whisk well, since you're not sifting."),
        ("no_sieve", "Whisk longer to make up for not sifting."),
        ("no_sieve", "This replaces the sieve."),
        ("no_saucepan_microwave", "This stands in for the double boiler."),
    ],
)
def test_the_swap_checks_skip_a_tool_compared_or_replaced(swap: str, text: str) -> None:
    assert _leftover(swap, text) == {}


@pytest.mark.parametrize(
    ("swap", "text", "word"),
    [
        ("no_saucepan_microwave", "Use a heatproof bowl slightly wider than the saucepan so it sits on top.", "saucepan"),
        ("no_saucepan_microwave", "Add no more water than the pot can hold.", "pot"),
        ("no_saucepan_microwave", "Like the saucepan, the bowl must be dry.", "saucepan"),
        ("no_saucepan_microwave", "Pour off the water so there is no water and the saucepan is dry.", "saucepan"),
        ("no_sieve", "You won't need the sieve until Step 5.", "sieve"),
        ("no_sieve", "Don't use the sieve yet.", "sieve"),
        ("no_sieve", "Don't use the sieve for the sugar.", "sieve"),
    ],
)
def test_the_swap_checks_find_a_tool_compared_with_or_put_off(swap: str, text: str, word: str) -> None:
    assert word in _leftover(swap, text).get(COMPARED[swap].places[0], [])
