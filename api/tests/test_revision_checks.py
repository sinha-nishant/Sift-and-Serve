"""The Revision checks (spec §4.4 Checks, Revisions), on the brownie's Hobbyist Method."""

import copy
from typing import Any

from fakes import brownie_revision, parsed

from recipes_api.revision_checks import check_revision, failures

Method = list[dict[str, Any]]


def hobbyist() -> Method:
    method: Method = copy.deepcopy(parsed("brownie")["method"])
    return method


def found(method: Method, level: str = "expert", new_refs: dict[str, str] | None = None) -> dict[str, list[str]]:
    return failures(check_revision(level, method, hobbyist(), new_refs or {}))


def test_the_hobbyist_method_reworded_passes() -> None:
    assert found(brownie_revision()) == {}


def test_every_hobbyist_placeholder_is_kept_and_none_invented() -> None:
    method = [{"text": "Line the {r4} with {r5} and bake {r25} at {r99}.", "substeps": []}]
    checks = found(method)
    assert "r6" in checks["missing_links"] and "r4" not in checks["missing_links"]
    assert checks["invented_links"] == ["r99"]


def test_beginner_may_add_its_own_duration_and_size_links_and_expert_may_not() -> None:
    method = hobbyist()
    method[0]["text"] = "Line the {r4} with {r5}, leaving about {r40} overhanging."
    assert "invented_links" not in found(method, "beginner", {"r40": "size"})
    assert found(method, "expert", {"r40": "size"})["invented_links"] == ["r40"]


def test_an_undeclared_new_link_fails() -> None:
    method = hobbyist()
    method[0]["text"] = "Line the {r4} with {r5}. Wait {n2}."
    assert found(method, "beginner")["undeclared_links"] == ["step 1: n2"]


def test_no_digits_outside_placeholders() -> None:
    method = hobbyist()
    method[6]["text"] = "Preheat the oven to {r19}, about 20 minutes ahead."
    assert found(method)["stray_digits"] == ["step 7: Preheat the oven to {r19}, about 20 minutes ahead."]


def test_no_numbers_written_as_words_next_to_a_unit() -> None:
    method = hobbyist()
    method[6]["text"] = "Preheat the oven to {r19}. Give it two minutes, or half an hour at most."
    assert found(method)["number_words"] == ["step 7: two minutes", "step 7: half an hour"]


def test_banned_words_fail_unless_the_author_wrote_them() -> None:
    method = hobbyist()
    method[11]["text"] = (
        "Let the brownies cool on a {r26} until room temperature or lukewarm. Chill them if you like."
        " Check with your wrist."
    )
    assert found(method)["banned_words"] == ["step 12: chill", "step 12: wrist"]
    original = hobbyist()
    original[11]["text"] += " Chill before slicing."
    assert failures(check_revision("expert", method, original, {}))["banned_words"] == ["step 12: wrist"]


def test_a_banned_word_the_author_wrote_matches_in_any_form_and_chilli_isnt_chill() -> None:
    original = hobbyist()
    original[11]["text"] += " Fill to the lip of the pan. Add chilli flakes."
    method = hobbyist()
    method[11]["text"] += " Fill just below the lips. Chill the dough."
    assert failures(check_revision("expert", method, original, {}))["banned_words"] == ["step 12: chill"]


def test_taste_it_is_banned() -> None:
    method = hobbyist()
    method[11]["text"] += " Taste it to check."
    assert found(method)["banned_words"] == ["step 12: taste it"]


def test_a_microwave_is_mentioned_only_inside_a_tip() -> None:
    method = hobbyist()
    method[2]["substeps"].append("Tip: you can melt the {r7} in the microwave instead, in short bursts.")
    assert "microwave_outside_tip" not in found(method)
    method[2]["substeps"].append("Or use the microwave.")
    assert found(method)["microwave_outside_tip"] == ["step 3.7: Or use the microwave."]


def test_sentences_are_at_most_25_words() -> None:
    method = hobbyist()
    long = "Mix the {r20} and {r21} " + "very " * 25 + "well."
    method[7]["text"] = long + " Then add the {r22} and {r23}."
    assert f"step 8: {long}" in found(method)["long_sentences"]
    assert "step 8: Then add the {r22} and {r23}." not in found(method)["long_sentences"]
