"""Split Processing: stages, joined and checked by code (spec §4.1)."""

import json
import re
from collections.abc import Mapping
from typing import Any

import pytest
from fakes import Answer, Call, Clock, FakeAI, parsed, source

from recipes_api.ai import EFFORT, AIResult, AIUnavailable, Effort
from recipes_api.parse_cleanup import clean_parsed
from recipes_api.parse_checks import unreferenced_names
from recipes_api.parse_split import (
    STAGE_EFFORT,
    combine,
    dropped_sentences,
    measures_from_parts,
    number_ref,
    plain_numbers,
    unused_lines,
)
from recipes_api.parse_stages import (
    BASICS_PROMPT,
    INGREDIENTS_PROMPT,
    METHOD_PROMPT,
    REVIEW_PROMPT,
    sections,
)
from recipes_api.processing import (
    UNUSABLE_RESULT,
    ParseOutcome,
    ProcessingFailed,
    parse_with,
    pipeline_from_env,
)
from recipes_api.progress import ProgressBatcher
from recipes_api.parse_prompt import SYSTEM_PROMPT
from recipes_api.estimates import SYSTEM_PROMPT as ESTIMATES_PROMPT

STAGES = {BASICS_PROMPT: "basics", INGREDIENTS_PROMPT: "ingredients", METHOD_PROMPT: "method", REVIEW_PROMPT: "review"}


class StageAI:
    """A fake client that answers each stage from its own queue (basics runs beside the
    ingredients, so one queue in call order wouldn't do)."""

    def __init__(self, answers: dict[str, list[Answer]]) -> None:
        self.clock = Clock()
        self.fakes = {label: FakeAI(queue, self.clock) for label, queue in answers.items()}
        self.calls: list[tuple[str, Call]] = []
        self.estimates = FakeAI([], self.clock)

    def stream_json(self, *, system: str, effort: Effort = EFFORT, **kwargs: Any) -> AIResult:
        if system == ESTIMATES_PROMPT:  # after the stages; answered "no estimate", not recorded
            return self.estimates.stream_json(system=system, effort=effort, **kwargs)
        label = STAGES[system]
        result = self.fakes[label].stream_json(system=system, effort=effort, **kwargs)
        self.calls.append((label, self.fakes[label].calls[-1]))
        return result

    def labels(self) -> list[str]:
        return sorted(label for label, _ in self.calls)

    def users(self, label: str) -> list[str]:
        return [call.user for stage, call in self.calls if stage == label]


def as_written(measure: dict[str, Any]) -> dict[str, Any]:
    parts = [{"min": measure["min"], "max": measure["max"], "unit": measure["unit"]}]
    return {"kind": measure["kind"], "parts": parts, "unit_plural": measure["unit_plural"]}


def note_ref_ids(recipe: dict[str, Any]) -> set[str]:
    notes = " ".join(
        x[k] for g in recipe["groups"] for x in g["lines"] for k in ("prep_note", "substitution_note", "no_measure_phrase")
    )
    return set(re.findall(r"\{(r\d+)\}", notes))


def stage_answers(name: str) -> dict[str, dict[str, Any]]:
    """What each stage would answer for a saved parse."""
    recipe = parsed(name)
    in_notes = note_ref_ids(recipe)
    lines = [
        [{"source_line": "", **{k: v for k, v in x.items() if k != "measures"}, "measures": [as_written(m) for m in x["measures"]]}
         for x in g["lines"]]
        for g in recipe["groups"]
    ]  # fmt: skip
    tools = [m.split(":", 1)[1].strip() for m in recipe["missing"] if m.startswith("equipment not in list")]
    return {
        "basics": {k: recipe[k] for k in ("title", "headnote", "yield", "category")},
        "ingredients": {
            "groups": [{"id": g["id"], "name": g["name"], "lines": ls} for g, ls in zip(recipe["groups"], lines)],
            "refs": [r for r in recipe["refs"] if r["id"] in in_notes],
            "action_lines": [m["source_text"] for m in recipe["moved_actions"]],
        },
        "method": {
            "equipment": recipe["equipment"],
            "base_pan": {**recipe["base_pan"], "reason": "Step 1 names the pan"},
            "refs": [r for r in recipe["refs"] if r["id"] not in in_notes],
            "method": recipe["method"],
            "moved_actions": recipe["moved_actions"],
            "not_in_list": tools,
        },
    }


def no_review() -> dict[str, Any]:
    return {"numbers": [], "mentions": [], "unused_lines": []}


def mixtures(name: str) -> dict[str, Any]:
    """A review that judges every plain mention a mixture (changes nothing)."""
    found = unreferenced_names(clean_parsed(parsed(name)))
    verdicts = [
        {"n": i, "word": f.split("“")[1].rstrip("”"), "verdict": "mixture", "reason": "a mix", "line_id": "", "fixed_text": ""}
        for i, f in enumerate(found, 1)
    ]
    return {**no_review(), "mentions": verdicts}


def run(ai: StageAI, name: str) -> ParseOutcome:
    progress = ProgressBatcher(lambda _: None, ai.clock)
    return parse_with("split", ai, source(name), ["Cookies", "Brownies"], progress)


def comparable(recipe: Mapping[str, Any]) -> dict[str, Any]:
    """A Recipe with References in id order and plural spoon units as the prompt writes them."""
    out: dict[str, Any] = json.loads(json.dumps(recipe))
    out.pop("cleared_mentions", None)
    out["refs"] = sorted(out["refs"], key=lambda r: int(r["id"][1:]))
    for g in out["groups"]:
        for line in g["lines"]:
            for m in line["measures"]:
                if m["unit"] in ("tsp", "tbsp"):
                    m["unit_plural"] = m["unit"]
            line["measures"] = sorted(line["measures"], key=lambda m: m["kind"])
    return out


# ---------- the stages, joined ----------


@pytest.mark.parametrize("name", ["brownie", "nankhatai", "gajar-ka-halwa", "pecan-sticky-buns", "pao-de-queijo"])
def test_the_stages_join_into_the_recipe_they_describe(name: str) -> None:
    answers = stage_answers(name)
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(mixtures(name))],
    })  # fmt: skip
    outcome = run(ai, name)
    assert comparable(outcome.recipe) == comparable(clean_parsed(parsed(name)))
    assert outcome.failed_checks == []
    # Every plain mention was judged a mixture: none is flagged in Review.
    assert unreferenced_names(outcome.recipe) == []
    # The review is asked only about what code found left over: these fixtures have plain mentions.
    assert ai.labels() == ["basics", "ingredients", "method", "review"]
    assert len(outcome.calls) == 5  # and the estimates call


def test_each_stage_runs_at_its_effort_the_method_at_medium() -> None:
    answers = stage_answers("brownie")
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("brownie"))],
    })  # fmt: skip
    run(ai, "brownie")
    assert {label: call.effort for label, call in ai.calls} == STAGE_EFFORT
    assert STAGE_EFFORT["method"] == "medium"
    assert {e for label, e in STAGE_EFFORT.items() if label != "method"} == {"low"}


def test_the_method_stage_is_given_the_lines_and_where_its_references_start() -> None:
    answers = stage_answers("pao-de-queijo")
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("pao-de-queijo"))],
    })  # fmt: skip
    run(ai, "pao-de-queijo")
    [user] = ai.users("method")
    first = 1 + max(int(r["id"][1:]) for r in answers["ingredients"]["refs"])
    assert f"Number your References from r{first}." in user
    assert '"item": "Tapioca flour"' in user


def test_references_the_ingredients_stage_wrote_for_steps_are_dropped() -> None:
    """Its References are only for its notes: ones no note uses (the Method's, written ahead)
    would otherwise be left unused by the method stage's own."""
    answers = stage_answers("nankhatai")
    extra = {"id": "r90", "kind": "temperature", "target": "", "fraction": 0, "min": 320, "max": 320, "unit": "F", "convection": 0}
    answers["ingredients"]["refs"].append(extra)
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("nankhatai"))],
    })  # fmt: skip
    outcome = run(ai, "nankhatai")
    assert "r90" not in {r["id"] for r in outcome.recipe["refs"]}
    assert outcome.failed_checks == []


def test_a_method_reference_id_a_note_already_took_is_renumbered() -> None:
    answers = stage_answers("pao-de-queijo")
    taken = sorted(note_ref_ids(parsed("pao-de-queijo")), key=lambda i: int(i[1:]))[0]
    method_ref = answers["method"]["refs"][0]
    old = method_ref["id"]
    method_ref["id"] = taken
    for step in answers["method"]["method"]:
        step["text"] = step["text"].replace("{" + old + "}", "{" + taken + "}")
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("pao-de-queijo"))],
    })  # fmt: skip
    outcome = run(ai, "pao-de-queijo")
    ids = [r["id"] for r in outcome.recipe["refs"]]
    assert len(ids) == len(set(ids))
    assert outcome.failed_checks == []


# ---------- retries ----------


def test_failed_checks_ask_the_method_stage_again_with_what_failed() -> None:
    answers = stage_answers("brownie")
    broken = json.loads(json.dumps(answers["method"]))
    broken["method"][0]["text"] += " Wait 20 minutes."  # a digit outside a Reference
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(broken), Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("brownie"))],
    })  # fmt: skip
    outcome = run(ai, "brownie")
    first, retry = ai.users("method")
    assert "fix them" not in first
    assert "A previous attempt failed these checks; fix them:\n- stray_digits: step 1" in retry
    assert len(ai.users("ingredients")) == 1  # the lines were fine
    assert outcome.failed_checks == []


def test_failed_checks_about_the_lines_ask_the_ingredients_stage_again_first() -> None:
    answers = stage_answers("brownie")
    broken = json.loads(json.dumps(answers["ingredients"]))
    broken["groups"][0]["lines"][0]["prep_note"] = "about 2 tbsp"  # a digit outside a Reference
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(broken), Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"]), Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("brownie"))],
    })  # fmt: skip
    outcome = run(ai, "brownie")
    assert "fix them:\n- stray_digits" in ai.users("ingredients")[1]
    assert len(ai.users("method")) == 2
    assert outcome.failed_checks == []


def test_the_better_answer_is_kept_when_the_retry_is_worse() -> None:
    answers = stage_answers("brownie")
    once = json.loads(json.dumps(answers["method"]))
    once["method"][0]["text"] += " Wait 20 minutes."
    twice = json.loads(json.dumps(once))
    twice["method"][1]["text"] += " Then 5 more, and 10."
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(once), Answer.of(twice)],
        "review": [Answer.of(mixtures("brownie"))],
    })  # fmt: skip
    outcome = run(ai, "brownie")
    assert outcome.recipe["method"][0]["text"].endswith("Wait 20 minutes.")
    assert not outcome.recipe["method"][1]["text"].endswith("and 10.")
    assert outcome.failed_checks == ["stray_digits"]


def test_an_author_sentence_missing_from_the_parse_is_fed_back() -> None:
    answers = stage_answers("pao-de-queijo")
    dropped = json.loads(json.dumps(answers["method"]))
    # The Author's "If using fresh cheeses, grate the cheeses…" Step left out.
    dropped["method"] = [s for s in dropped["method"] if "fresh cheeses" not in s["text"]]
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(dropped), Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("pao-de-queijo"))],
    })  # fmt: skip
    outcome = run(ai, "pao-de-queijo")
    assert "author_text_dropped: “If using fresh cheeses, grate the cheeses" in ai.users("method")[1]
    assert outcome.failed_checks == []


def test_an_unusable_stage_answer_is_asked_for_again_once() -> None:
    answers = stage_answers("brownie")
    ai = StageAI({
        "basics": [Answer(text="{not json"), Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer(text="{}", stop_reason="max_tokens"), Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("brownie"))],
    })  # fmt: skip
    outcome = run(ai, "brownie")
    assert "couldn't be used (it wasn't valid JSON)" in ai.users("basics")[1]
    assert "couldn't be used (The AI's answer was cut off.)" in ai.users("method")[1]
    assert outcome.failed_checks == []


def test_a_stage_unusable_twice_fails_processing() -> None:
    answers = stage_answers("brownie")
    wrong_form = {**answers["ingredients"], "extra": 1}
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(wrong_form), Answer.of(wrong_form)],
    })  # fmt: skip
    with pytest.raises(ProcessingFailed) as failed:
        run(ai, "brownie")
    assert failed.value.message == UNUSABLE_RESULT


def test_an_unreachable_ai_fails_processing_with_its_message() -> None:
    answers = stage_answers("brownie")
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer(error=AIUnavailable())],
    })  # fmt: skip
    with pytest.raises(ProcessingFailed) as failed:
        run(ai, "brownie")
    assert failed.value.message == AIUnavailable().message


# ---------- the review ----------


def test_no_review_when_code_finds_nothing_left_over() -> None:
    answers = stage_answers("pao-de-queijo")
    # The garlic's note names the milk and oil as References: nothing is left plain.
    for line in answers["ingredients"]["groups"][0]["lines"]:
        if line["item"] == "Garlic":
            line["prep_note"] = "minced"
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
    })  # fmt: skip
    outcome = run(ai, "pao-de-queijo")
    assert ai.labels() == ["basics", "ingredients", "method"]
    assert outcome.failed_checks == []


def test_a_review_fix_is_applied_only_when_its_text_matches() -> None:
    answers = stage_answers("brownie")
    recipe = clean_parsed(parsed("brownie"))
    found = unreferenced_names(recipe)  # ['step 3.3: “oil”', 'step 3.5: “oil”']
    oil = next(x["id"] for g in recipe["groups"] for x in g["lines"] if "oil" in x["item"].lower())
    texts = {f"step {i}.{j}": t for i, s in enumerate(recipe["method"], 1) for j, t in enumerate(s["substeps"], 1)}
    where = found[0].split(":")[0]
    good = re.sub(r"\boil\b", "{new}", texts[where], count=1)
    review = {
        **no_review(),
        "mentions": [
            {"n": 1, "word": "oil", "verdict": "ingredient", "reason": "the oil", "line_id": oil, "fixed_text": good},
            {"n": 2, "word": "oil", "verdict": "ingredient", "reason": "the oil", "line_id": oil, "fixed_text": "Not the {new} text."},
        ],
    }
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(review)],
    })  # fmt: skip
    outcome = run(ai, "brownie")
    left = unreferenced_names(outcome.recipe)
    assert found[0] not in left
    assert found[1] in left  # its fixed text didn't match: unchanged
    new_ref = outcome.recipe["refs"][-1]
    assert (new_ref["kind"], new_ref["target"], new_ref["fraction"]) == ("ingredient", oil, 1)
    assert outcome.failed_checks == []


def test_a_number_word_left_plain_becomes_a_reference_in_minutes() -> None:
    answers = stage_answers("pao-de-queijo")
    step = answers["method"]["method"][-1]
    step["text"] += " Rest for half an hour."
    review = {
        **mixtures("pao-de-queijo"),
        "numbers": [{"n": 1, "is_amount": True, "kind": "duration", "min": 0.5, "max": 0.5, "unit": "h",
                     "fixed_text": step["text"].replace("half an hour", "{new}")}],
    }  # fmt: skip
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(review)],
    })  # fmt: skip
    outcome = run(ai, "pao-de-queijo")
    assert "Numbers left plain (n. where: “words”):\n1. step" in ai.users("review")[0]
    last = outcome.recipe["method"][-1]["text"]
    rid = re.findall(r"\{(r\d+)\}", last)[-1]
    ref = next(r for r in outcome.recipe["refs"] if r["id"] == rid)
    assert (ref["kind"], ref["min"], ref["max"], ref["unit"]) == ("duration", 30, 30, "min")
    assert last.endswith("Rest for {" + rid + "}.")
    assert outcome.failed_checks == []


def test_two_numbers_in_one_step_are_both_made_references() -> None:
    # Each fix is matched against the Step as written: the second still holds after the first.
    answers = stage_answers("pao-de-queijo")
    step = answers["method"]["method"][-1]
    step["text"] += " Rest for half an hour, then bake for two hours."
    text = step["text"]
    review = {
        **mixtures("pao-de-queijo"),
        "numbers": [
            {"n": 1, "is_amount": True, "kind": "duration", "min": 0.5, "max": 0.5, "unit": "h",
             "fixed_text": text.replace("half an hour", "{new}")},
            {"n": 2, "is_amount": True, "kind": "duration", "min": 2, "max": 2, "unit": "hours",
             "fixed_text": text.replace("two hours", "{new}")},
        ],
    }  # fmt: skip
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(review)],
    })  # fmt: skip
    outcome = run(ai, "pao-de-queijo")
    last = outcome.recipe["method"][-1]["text"]
    first, second = re.findall(r"\{(r\d+)\}", last)[-2:]
    assert last.endswith(f"Rest for {{{first}}}, then bake for {{{second}}}.")
    refs = {r["id"]: r for r in outcome.recipe["refs"]}
    assert (refs[first]["min"], refs[second]["min"]) == (30, 120)
    assert int(second[1:]) == int(first[1:]) + 1


def test_unused_lines_go_to_the_review_and_its_answer_is_kept() -> None:
    answers = stage_answers("pao-de-queijo")
    # Step 3 no longer adds the oregano.
    for step in answers["method"]["method"]:
        for ref in answers["method"]["refs"]:
            if ref["kind"] == "ingredient" and ref["target"] == "i5" and "{" + ref["id"] + "}" in step["text"]:
                step["text"] = step["text"].replace(", and {" + ref["id"] + "}", "").replace("{" + ref["id"] + "}", "")
                answers["method"]["refs"].remove(ref)
                break
    where = next(str(i) for i, s in enumerate(answers["method"]["method"], 1) if "{" in s["text"] and "Set aside" in s["text"])
    placed = {"line_id": "i5", "where": where, "step_text": "Mix with {new}."}
    review = {**mixtures("pao-de-queijo"), "unused_lines": [placed, {**placed, "line_id": "i1"}]}
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(review)],
    })  # fmt: skip
    outcome = run(ai, "pao-de-queijo")
    assert "Lines no Step uses:\ni5 Oregano" in ai.users("review")[0]
    # Only lines code found unused are kept.
    assert outcome.recipe["unused_lines"] == [placed]


def test_a_review_that_fails_leaves_the_parse() -> None:
    answers = stage_answers("brownie")
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer(error=AIUnavailable())],
    })  # fmt: skip
    outcome = run(ai, "brownie")
    assert comparable(outcome.recipe) == comparable(clean_parsed(parsed("brownie")))


def test_a_cleared_mention_is_flagged_again_once_its_text_changes() -> None:
    answers = stage_answers("brownie")
    ai = StageAI({
        "basics": [Answer.of(answers["basics"])],
        "ingredients": [Answer.of(answers["ingredients"])],
        "method": [Answer.of(answers["method"])],
        "review": [Answer.of(mixtures("brownie"))],
    })  # fmt: skip
    recipe = dict(run(ai, "brownie").recipe)
    cleared = recipe["cleared_mentions"]
    assert {c["word"] for c in cleared} == {"oil"}
    assert unreferenced_names(recipe) == []
    edited = json.loads(json.dumps(recipe))
    step = next(s for s in edited["method"] if any(t == cleared[0]["text"] for t in s["substeps"]))
    step["substeps"] = [t + " Stir well." if t == cleared[0]["text"] else t for t in step["substeps"]]
    assert len(unreferenced_names(edited)) == 1


# ---------- amounts: code does the arithmetic ----------


def written(kind: str, *parts: tuple[float, str], plural: str = "") -> dict[str, Any]:
    return {"kind": kind, "parts": [{"min": n, "max": 0, "unit": u} for n, u in parts], "unit_plural": plural}


def amounts(measures: list[dict[str, Any]]) -> list[tuple[str, float, str]]:
    return [(m["kind"], m["min"], m["unit"]) for m in measures_from_parts(measures)]


@pytest.mark.parametrize(
    ("measures", "expected"),
    [
        # Parts written as a sum are added up, in the Author's first unit.
        ([written("volume", (0.5, "cup"), (1, "tbsp"))], [("volume", 0.5625, "cup")]),
        # A volume beside ml: the spoon amount, never the ml.
        ([written("volume", (200, "ml")), written("volume", (0.75, "cup"), (2, "tbsp"))], [("volume", 0.875, "cup")]),
        # ml alone is converted.
        ([written("volume", (60, "ml"))], [("volume", 0.25, "cup")]),
        ([written("volume", (15, "milliliters"))], [("volume", 1, "tbsp")]),
        # Two volumes: the measurable one, in the largest unit where it is at least ⅓.
        ([written("volume", (1, "tbsp")), written("volume", (3, "tsp"))], [("volume", 1, "tbsp")]),
        ([written("volume", (1 / 3, "cup")), written("volume", (5.5, "tbsp"))], [("volume", 0.3333, "cup")]),
        ([written("volume", (0.25, "tbsp")), written("volume", (0.75, "tsp"))], [("volume", 0.75, "tsp")]),
        # Every weight is kept, whatever its size: code drops grams under 1 tbsp later.
        ([written("weight", (18, "g")), written("volume", (5, "teaspoons"))], [("weight", 18, "g"), ("volume", 5, "tsp")]),
        ([written("weight", (1, "lb"))], [("weight", 453.6, "g")]),
        # A count with no word ("4 eggs") is whole.
        ([written("count", (4, ""))], [("count", 4, "whole")]),
        # A unit the app doesn't know for the kind is left out.
        ([written("volume", (2, "handfuls"))], []),
    ],
)
def test_measures_written_in_parts_become_the_recipes_measures(
    measures: list[dict[str, Any]], expected: list[tuple[str, float, str]]
) -> None:
    assert amounts(measures) == expected


def test_a_range_is_added_up_at_both_ends() -> None:
    measure = {"kind": "volume", "parts": [{"min": 1, "max": 2, "unit": "cup"}], "unit_plural": "cups"}
    assert combine(measure) == {"kind": "volume", "min": 1, "max": 2, "unit": "cup", "unit_plural": "cups"}


# ---------- what code finds left over ----------


def test_dropped_sentences_finds_author_text_missing_from_the_parse() -> None:
    recipe = clean_parsed(parsed("pao-de-queijo"))
    assert dropped_sentences(source("pao-de-queijo"), recipe, []) == []
    recipe["method"] = [s for s in recipe["method"] if "fresh cheeses" not in s["text"]]
    assert dropped_sentences(source("pao-de-queijo"), recipe, []) == [
        "If using fresh cheeses, grate the cheeses to the amounts mentioned above."
    ]


def test_plain_numbers_finds_number_words_before_a_unit() -> None:
    recipe = {"method": [{"text": "Cook for a minute or two, then rest two hours.", "substeps": ["Add a few more cups."]}]}
    assert plain_numbers(recipe) == ["step 1: “a minute or two”", "step 1: “two hours”", "step 1.1: “a few more cups”"]


@pytest.mark.parametrize(
    ("kind", "low", "high", "unit", "expected"),
    [
        ("duration", 1, 2, "min", (1, 2, "min")),
        ("duration", 1.5, 0, "hours", (90, 90, "min")),
        ("duration", 30, 0, "seconds", (0.5, 0.5, "min")),
        ("size", 0.25, 0, "inch", (0.25, 0.25, "inch")),
        ("fixed_amount", 1, 0, "tbsp", (1, 1, "tbsp")),
        ("duration", 1, 0, "fortnight", None),
    ],
)
def test_review_numbers_are_stored_in_the_recipes_units(
    kind: str, low: float, high: float, unit: str, expected: tuple[float, float, str] | None
) -> None:
    ref = number_ref(kind, low, high, unit)
    assert (ref and (ref["min"], ref["max"], ref["unit"])) == expected


def test_a_group_reference_before_its_lines_uses_them_after_them_it_does_not() -> None:
    def ref(rid: str, kind: str, target: str) -> dict[str, Any]:
        return {"id": rid, "kind": kind, "target": target, "fraction": 1, "min": 0, "max": 0, "unit": "", "convection": 0}

    groups = [
        {"id": "g1", "name": "Dough", "lines": [{"id": "i1", "item": "Flour"}, {"id": "i2", "item": "Water"}]},
        {"id": "g2", "name": "Glaze", "lines": [{"id": "i3", "item": "Butter"}, {"id": "i4", "item": "Honey"}]},
    ]
    refs = [ref("r1", "group", "g1"), ref("r2", "ingredient", "i3"), ref("r3", "group", "g2")]
    recipe = {
        "groups": groups,
        "refs": refs,
        # "the dough ingredients" first: its lines are used. "the glaze" after the butter:
        # what was made from it, so the honey is never used.
        "method": [{"text": "Mix {r1}. Melt {r2}.", "substeps": ["Pour {r3} over."]}],
    }
    assert [x["id"] for x in unused_lines(recipe)] == ["i4"]
    recipe["method"] = [{"text": "Mix {r1}. Make {r3}.", "substeps": ["Melt {r2}."]}]
    assert unused_lines(recipe) == []


# ---------- the setting ----------


@pytest.mark.parametrize(
    ("env", "expected"),
    [({}, "single"), ({"PROCESSING_PIPELINE": "split"}, "split"), ({"PROCESSING_PIPELINE": " Split "}, "split"),
     ({"PROCESSING_PIPELINE": "single"}, "single"), ({"PROCESSING_PIPELINE": "stages"}, "single")],
)  # fmt: skip
def test_the_pipeline_comes_from_the_environment_one_call_by_default(env: dict[str, str], expected: str) -> None:
    assert pipeline_from_env(env) == expected


def test_the_stage_prompts_are_cut_from_the_one_call_prompt() -> None:
    """A rule is written once, in the one-call prompt; each stage takes the sections it needs."""
    sec = sections(SYSTEM_PROMPT)
    assert sec["REFERENCES"] in METHOD_PROMPT and sec["REFERENCES"] in INGREDIENTS_PROMPT
    assert sec["EQUIPMENT"] in METHOD_PROMPT and sec["EQUIPMENT"] not in INGREDIENTS_PROMPT
    assert sec["CATEGORY"] in BASICS_PROMPT
    assert "measures: one for each amount of the ingredient the Author gives" in INGREDIENTS_PROMPT
    assert "{{" not in METHOD_PROMPT + INGREDIENTS_PROMPT + REVIEW_PROMPT + BASICS_PROMPT
