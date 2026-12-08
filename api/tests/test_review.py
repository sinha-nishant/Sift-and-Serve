"""Review (#44): the Author's edits to a processed draft, through the Admin API, against
recipes-dev in a rolled-back transaction. The draft is the Brownie fixture, stored as Processing
would store it."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import OneConnectionDatabase, issue_texts, parsed
from fastapi.testclient import TestClient
from test_admin_recipes import app_client

from recipes_api.edits import apply_edit as edit_recipe
from recipes_api.processing import Processing
from recipes_api.revision_store import load_revisions
from recipes_api.working_copy import (
    add_looked_up_measure,
    create_from_paste,
    lists,
    load_parsed,
    save_parsed,
    stage_done,
    stage_running,
    write_changes,
)

Conn = psycopg.Connection[Any]


@pytest.fixture
def client(conn: Conn, tmp_path: Path) -> TestClient:
    database = OneConnectionDatabase(conn)
    return app_client(tmp_path, database, Processing(database, None, submit=lambda t: t()))


@pytest.fixture
def recipe_id(conn: Conn) -> int:
    recipe_id = create_from_paste(conn, "Brownies, pasted")
    recipe = parsed("brownie")
    recipe["category"] = {"name": f"Test category {recipe_id}", "is_new": True}
    run = stage_running(conn, recipe_id)
    save_parsed(conn, recipe_id, recipe)
    stage_done(conn, recipe_id, run, [])
    return recipe_id


def view(client: TestClient, recipe_id: int) -> dict[str, Any]:
    response = client.get(f"/recipes/api/admin/recipes/{recipe_id}")
    assert response.status_code == 200
    result: dict[str, Any] = response.json()
    return result


def edit(client: TestClient, recipe_id: int, body: dict[str, Any], status: int = 200) -> dict[str, Any]:
    response = client.post(f"/recipes/api/admin/recipes/{recipe_id}/edits", json=body)
    assert response.status_code == status, response.json()
    result: dict[str, Any] = response.json()
    return result


def equipment(draft: dict[str, Any], name: str) -> dict[str, Any]:
    return next(e for e in draft["working_copy"]["equipment"] if e["name"] == name)


def basics(**changes: Any) -> dict[str, Any]:
    return {
        "op": "basics",
        "title": "Brownies",
        "headnote": "",
        "yield": None,
        "category": None,
        **changes,
    }


# ---------- Basics ----------


def test_the_basics_are_editable_and_the_yield_clears_its_must_fix(client: TestClient, recipe_id: int) -> None:
    before = view(client, recipe_id)
    assert "Missing yield" in issue_texts(before["working_copy"]["issues"]["must_fix"])

    after = edit(
        client,
        recipe_id,
        basics(
            title="Fudgy Brownies",
            headnote="My  favourite, 9 times out of 10.",
            **{"yield": {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}},
        ),
    )

    draft = after["working_copy"]
    assert draft["title"] == after["recipe"]["title"] == "Fudgy Brownies"
    assert draft["headnote"] == "My  favourite, 9 times out of 10."  # exactly as written
    assert draft["yield"] == "16 brownies"
    assert draft["yield_value"] == {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}
    assert "Missing yield" not in issue_texts(draft["issues"]["must_fix"])
    # The Author's headnote need not match the paste: it is only an FYI.
    assert issue_texts(draft["issues"]["fyi"]) == ["The headnote isn't word for word from the pasted recipe"]
    assert not any("headnote" in x for tier in ("must_fix", "check") for x in issue_texts(draft["issues"][tier]))
    assert after["version"] != before["version"]


def test_the_author_fills_in_the_active_and_total_times(client: TestClient, recipe_id: int) -> None:
    before = view(client, recipe_id)["working_copy"]
    assert before["times"] == {"active": {"minutes": None, "text": ""}, "total": {"minutes": None, "text": ""}}
    assert {"Missing total time", "Missing active time"} <= set(issue_texts(before["issues"]["must_fix"]))

    after = edit(client, recipe_id, {"op": "basics", "active_minutes": 35, "total_minutes": 90})["working_copy"]
    assert after["times"] == {
        "active": {"minutes": 35, "text": "35 minutes"},
        "total": {"minutes": 90, "text": "1½ hours"},
    }
    assert not any("time" in x for x in issue_texts(after["issues"]["must_fix"]))

    # Active time is part of the total; a time is more than 0; null clears one.
    edit(client, recipe_id, {"op": "basics", "active_minutes": 120}, status=422)
    edit(client, recipe_id, {"op": "basics", "total_minutes": 0}, status=422)
    edit(client, recipe_id, {"op": "basics", "total_minutes": "an hour"}, status=422)
    cleared = edit(client, recipe_id, {"op": "basics", "active_minutes": None})["working_copy"]
    assert "Missing active time" in issue_texts(cleared["issues"]["must_fix"])


def test_a_category_is_picked_from_the_list_or_proposed_new(conn: Conn, client: TestClient, recipe_id: int) -> None:
    name = f"Test Bars {recipe_id}"
    [category_id] = conn.execute("insert into categories (name) values (%s) returning id", (name,)).fetchone() or []
    draft = view(client, recipe_id)
    assert {"id": category_id, "name": name} in draft["lists"]["categories"]

    picked = edit(client, recipe_id, basics(category={"id": category_id}))
    assert picked["working_copy"]["category"] == {"name": name, "is_new": False}

    proposed = edit(client, recipe_id, basics(category={"new": f"Test Squares {recipe_id}"}))
    assert proposed["working_copy"]["category"] == {"name": f"Test Squares {recipe_id}", "is_new": True}
    # It joins the list only at Publish.
    assert not conn.execute("select 1 from categories where name = %s", (f"Test Squares {recipe_id}",)).fetchone()

    # A "new" name that is on the list already (any case) is that Category.
    same = edit(client, recipe_id, basics(category={"new": name.upper()}))
    assert same["working_copy"]["category"] == {"name": name, "is_new": False}


def test_the_slug_is_editable_before_the_first_publish_and_a_clash_suggests_another(
    conn: Conn, client: TestClient, recipe_id: int
) -> None:
    slug = f"test-brownies-{recipe_id}"
    assert view(client, recipe_id)["recipe"]["slug_editable"] is True
    assert edit(client, recipe_id, basics(slug=slug))["recipe"]["slug"] == slug

    other = create_from_paste(conn, "x")
    stage_done(conn, other, stage_running(conn, other), [])
    clash = edit(client, other, basics(slug=slug), status=409)
    assert clash["suggestion"] == f"{slug}-2"

    edit(client, recipe_id, basics(slug="Not A Slug"), status=422)

    conn.execute(
        "update recipes set state = 'unpublished', first_published_at = now() where id = %s", (recipe_id,)
    )
    assert view(client, recipe_id)["recipe"]["slug_editable"] is False
    edit(client, recipe_id, basics(slug=f"{slug}-new"), status=409)


def test_a_bad_edit_is_refused_and_changes_nothing(client: TestClient, recipe_id: int) -> None:
    before = view(client, recipe_id)
    edit(client, recipe_id, basics(title="  "), status=422)
    edit(client, recipe_id, basics(**{"yield": {"quantity": 0, "unit": "x", "kind": "pieces"}}), status=422)
    edit(client, recipe_id, {"op": "nonsense"}, status=422)
    edit(client, recipe_id, basics(**{"yield": "lots"}), status=422)
    assert view(client, recipe_id) == before


# ---------- Equipment ----------


def test_pans_are_resized_from_their_standard_sizes(client: TestClient, recipe_id: int) -> None:
    draft = view(client, recipe_id)
    pan = equipment(draft, "square pan")
    assert pan["is_base_pan"] and "The Base pan (square pan) has no size" in issue_texts(draft["working_copy"]["issues"]["must_fix"])
    listed = next(e for e in draft["lists"]["equipment"] if e["name"] == "square pan")
    assert listed["sizes"] == ["8x8", "9x9"]

    after = edit(client, recipe_id, {"op": "resize_equipment", "id": pan["id"], "size": "9x9"})
    assert equipment(after, "square pan")["size"] == "9x9"
    assert not any("has no size" in x for x in issue_texts(after["working_copy"]["issues"]["must_fix"]))

    edit(client, recipe_id, {"op": "resize_equipment", "id": pan["id"], "size": "10x10"}, status=422)


def test_linked_equipment_cant_be_removed_and_says_where_it_is_linked(client: TestClient, recipe_id: int) -> None:
    draft = view(client, recipe_id)
    parchment = equipment(draft, "parchment paper")
    assert parchment["linked_from"] == ["Hobbyist step 1"]

    refused = edit(client, recipe_id, {"op": "remove_equipment", "id": parchment["id"]}, status=409)
    assert "Hobbyist step 1" in refused["detail"]


def test_a_link_at_another_level_also_keeps_equipment(conn: Conn, client: TestClient, recipe_id: int) -> None:
    # A Beginner step links the cooling rack too (Revisions arrive with #45).
    rack = equipment(view(client, recipe_id), "cooling rack")
    [content_id] = conn.execute(
        "select id from recipe_contents where recipe_id = %s", (recipe_id,)
    ).fetchone() or []
    [ref] = conn.execute(
        "select ref_number from recipe_references where content_id = %s and recipe_equipment_id = %s",
        (content_id, int(rack["id"][1:])),
    ).fetchone() or []
    conn.execute(
        "insert into method_revisions (content_id, level, hobbyist_hash) values (%s, 'beginner', repeat('0', 64))",
        (content_id,),
    )
    conn.execute(
        "insert into method_steps (content_id, level, position, text) values (%s, 'beginner', 1, %s)",
        (content_id, f"Cool on the {{r{ref}}}."),
    )
    assert "Beginner step 1" in equipment(view(client, recipe_id), "cooling rack")["linked_from"]


def test_unlinked_equipment_is_added_and_removed(client: TestClient, recipe_id: int) -> None:
    draft = view(client, recipe_id)
    mixer = next(e for e in draft["lists"]["equipment"] if e["name"] == "stand mixer")

    added = edit(client, recipe_id, {"op": "add_equipment", "equipment_id": mixer["id"]})
    item = equipment(added, "stand mixer")
    assert item["linked_from"] == [] and item["new"] is False
    edit(client, recipe_id, {"op": "add_equipment", "equipment_id": mixer["id"]}, status=409)

    removed = edit(client, recipe_id, {"op": "remove_equipment", "id": item["id"]})
    assert "stand mixer" not in [e["name"] for e in removed["working_copy"]["equipment"]]


def test_a_new_item_for_the_list_stays_on_the_working_copy(conn: Conn, client: TestClient, recipe_id: int) -> None:
    name = f"test tart pan {recipe_id}"
    edit(client, recipe_id, {"op": "add_equipment", "new": {"name": name, "type": "shaped_pan"}}, status=422)

    added = edit(client, recipe_id, {"op": "add_equipment", "new": {"name": name, "type": "shaped_pan", "size": "10 inch"}})
    item = equipment(added, name)
    assert (item["new"], item["type"], item["size"]) == (True, "shaped_pan", "10 inch")
    assert not conn.execute("select 1 from equipment where name = %s", (name,)).fetchone()
    [proposed] = [x for x in added["working_copy"]["issues"]["check"] if name in x["text"]]
    assert proposed["text"] == f"New item for the Equipment list: {name} (it joins the list at Publish)"
    assert proposed["target"] == {"field": "equipment", "id": item["id"]}

    tool = edit(client, recipe_id, {"op": "add_equipment", "new": {"name": f"test bench scraper {recipe_id}", "type": "other"}})
    assert equipment(tool, f"test bench scraper {recipe_id}")["type"] == "other"

    # A "new" item that is on the list already is that item.
    listed = edit(client, recipe_id, {"op": "add_equipment", "new": {"name": "Rolling Pin", "type": "other"}})
    assert equipment(listed, "rolling pin")["new"] is False


def test_the_base_pan_can_be_switched_to_no_pan_but_not_removed(client: TestClient, recipe_id: int) -> None:
    pan = equipment(view(client, recipe_id), "square pan")
    refused = edit(client, recipe_id, {"op": "remove_equipment", "id": pan["id"]}, status=409)
    assert "Base pan" in refused["detail"]

    no_pan = edit(client, recipe_id, {"op": "base_pan", "id": "none"})
    assert no_pan["working_copy"]["no_pan"] is True
    assert not equipment(no_pan, "square pan")["is_base_pan"]
    # The Brownie bakes, so No pan is a Must fix.
    assert any("uses the oven, but no Base pan" in x for x in issue_texts(no_pan["working_copy"]["issues"]["must_fix"]))

    back = edit(client, recipe_id, {"op": "base_pan", "id": pan["id"]})
    assert equipment(back, "square pan")["is_base_pan"] and not back["working_copy"]["no_pan"]

    sieve = equipment(back, "sieve")
    edit(client, recipe_id, {"op": "base_pan", "id": sieve["id"]}, status=422)


def test_a_saucepan_or_pot_can_be_the_base_pan(conn: Conn, client: TestClient, recipe_id: int) -> None:
    [(pot_id, pot_type)] = conn.execute("select id, type::text from equipment where name = 'pot'").fetchall()
    assert pot_type == "pot"
    added = edit(client, recipe_id, {"op": "add_equipment", "equipment_id": pot_id})
    pot = equipment(added, "pot")
    stove = edit(client, recipe_id, {"op": "base_pan", "id": pot["id"]})
    assert equipment(stove, "pot")["is_base_pan"]
    # A pot needs no size.
    assert not [x for x in issue_texts(stove["working_copy"]["issues"]["must_fix"]) if "has no size" in x]

    saucepan = edit(client, recipe_id, {"op": "add_equipment", "new": {"name": f"test sauté pan {recipe_id}", "type": "pot"}})
    assert equipment(saucepan, f"test sauté pan {recipe_id}")["type"] == "pot"


# ---------- Ingredients ----------


def line(draft: dict[str, Any], item: str) -> dict[str, Any]:
    return next(x for g in draft["working_copy"]["groups"] for x in g["lines"] if x["item"] == item)


def test_the_author_accepts_the_looked_up_conversions_once_until_a_new_one_lands(
    conn: Conn, client: TestClient, recipe_id: int
) -> None:
    review = "Review all ingredient conversions: each looked-up measurement is marked in the ingredients list"
    draft = view(client, recipe_id)
    assert review not in issue_texts(draft["working_copy"]["issues"]["check"])
    water = line(draft, "Water")
    assert add_looked_up_measure(
        conn, water["id"], {"kind": "weight", "min": 78, "max": 78, "unit": "g", "unit_plural": "g"},
        "King Arthur weight chart", "water: 1 cup = 236 g",
    )  # fmt: skip
    [item] = [x for x in view(client, recipe_id)["working_copy"]["issues"]["check"] if x["text"] == review]
    assert item == {"text": review, "target": {"field": "ingredients"}, "actions": ["accept", "edit_ingredients"], "name": ""}

    after = edit(client, recipe_id, {"op": "accept_conversions"})
    assert review not in issue_texts(after["working_copy"]["issues"]["check"])

    egg = next(x for g in after["working_copy"]["groups"] for x in g["lines"] if x["item"] == "Egg")
    assert add_looked_up_measure(
        conn, egg["id"], {"kind": "weight", "min": 50, "max": 50, "unit": "g", "unit_plural": "g"}, None, "1 large egg = 50 g"
    )
    assert review in issue_texts(view(client, recipe_id)["working_copy"]["issues"]["check"])


def test_an_ingredient_line_is_edited_and_a_looked_up_value_keeps_its_source_until_changed(
    conn: Conn, client: TestClient, recipe_id: int
) -> None:
    draft = view(client, recipe_id)
    water = line(draft, "Water")
    conn.execute(
        "insert into ingredient_measures (line_id, kind, min, unit, unit_plural, source, source_note)"
        " values (%s, 'weight', 78, 'g', 'g', 'King Arthur weight chart', 'water: 1 cup = 236 g')",
        (int(water["id"][1:]),),
    )
    water = line(view(client, recipe_id), "Water")
    weight = next(m for m in water["measures"] if m["kind"] == "weight")
    assert weight["source"] == "King Arthur weight chart"
    volume = next(m for m in water["measures"] if m["kind"] == "volume")

    def save(**changes: Any) -> dict[str, Any]:
        body = {
            "op": "line",
            "id": water["id"],
            "item": "Water",
            "item_plural": "Water",
            "brand": "",
            "prep_note": "Very hot",
            "substitution_note": "",
            "optional": False,
            "no_measure_phrase": "",
            "primary": "volume",
            "measures": [volume, weight],
            **changes,
        }
        return line(edit(client, recipe_id, body), changes.get("item", "Water"))

    kept = save()
    assert kept["prep_note"] == "Very hot"
    assert next(m for m in kept["measures"] if m["kind"] == "weight")["source"] == "King Arthur weight chart"

    changed = save(measures=[volume, {**weight, "min": 80, "max": 80}], primary="weight")
    assert next(m for m in changed["measures"] if m["kind"] == "weight")["source"] is None
    assert changed["amount"] == "80 g (⅓ cup)"

    renamed = save(item="Hot water", item_plural="Hot water", measures=[volume], primary="volume")
    assert renamed["amount"] == "⅓ cup"

    for bad in (
        [{**volume, "unit": "ml"}],
        [volume, volume],
        [{**volume, "min": 0}],
    ):
        edit(client, recipe_id, {"op": "line", "id": water["id"], "item": "Water", "measures": bad}, status=422)
    edit(client, recipe_id, {"op": "line", "id": "i0", "item": "Water", "measures": []}, status=422)


@pytest.fixture
def buns_id(conn: Conn) -> int:
    """The Pecan sticky buns: their Peach line is listed but no step uses it."""
    recipe_id = create_from_paste(conn, "Pecan sticky buns, pasted")
    run = stage_running(conn, recipe_id)
    save_parsed(conn, recipe_id, parsed("pecan-sticky-buns"))
    stage_done(conn, recipe_id, run, [])
    return recipe_id


def test_an_unused_line_is_a_must_fix_that_remove_from_list_clears(client: TestClient, buns_id: int) -> None:
    draft = view(client, buns_id)
    peach = line(draft, "Peach")
    [item] = [x for x in draft["working_copy"]["issues"]["must_fix"] if "Peaches" in x["text"]]
    assert item == {
        "text": "Peaches (Glaze) are listed but no step uses them",
        "target": {"field": "line", "id": peach["id"]},
        "actions": ["remove_line", "edit_steps"],
        "name": "",
    }

    after = edit(client, buns_id, {"op": "remove_line", "id": peach["id"]})
    glaze = next(g for g in after["working_copy"]["groups"] if g["name"] == "Glaze")
    assert "Peach" not in [x["item"] for x in glaze["lines"]]
    assert not any("Peaches" in x for x in issue_texts(after["working_copy"]["issues"]["must_fix"]))


GLAZE = "In a small pot, combine {r24}, {r25}, and {r26}. Place on stove over medium heat, and stir until thoroughly combined."


def buns_with_a_suggestion(conn: Conn) -> int:
    recipe = parsed("pecan-sticky-buns")
    recipe["unused_lines"] = [
        {
            "line_id": "i19",
            "where": "5.1",
            "step_text": GLAZE.replace("and {r26}", "{r26} and {new}"),
        }
    ]
    recipe_id = create_from_paste(conn, "Pecan sticky buns, pasted")
    run = stage_running(conn, recipe_id)
    save_parsed(conn, recipe_id, recipe)
    stage_done(conn, recipe_id, run, [])
    return recipe_id


def test_accepting_the_suggestion_puts_the_unused_line_in_its_step(conn: Conn, client: TestClient) -> None:
    recipe_id = buns_with_a_suggestion(conn)
    draft = view(client, recipe_id)
    peach = line(draft, "Peach")
    [item] = [x for x in draft["working_copy"]["issues"]["must_fix"] if "Peaches" in x["text"]]
    assert ". Suggestion for step 5.1: In a small pot, combine " in item["text"]
    assert item["text"].endswith(" and peaches. Place on stove over medium heat, and stir until thoroughly combined.")
    assert "{" not in item["text"]
    assert item["actions"] == ["accept", "edit_steps", "remove_line"]

    after = edit(client, recipe_id, {"op": "use_line", "id": peach["id"]})
    glaze = after["working_copy"]["method"][4]["substeps"][0]
    new = max(after["working_copy"]["references"], key=lambda r: int(r[1:]))
    assert glaze == GLAZE.replace("and {r26}", "{r26} and {" + new + "}")
    assert after["working_copy"]["references"][new]["target"] == peach["id"]
    assert after["working_copy"]["references"][new]["fraction"] == 1
    assert not any("Peaches" in x for x in issue_texts(after["working_copy"]["issues"]["must_fix"]))
    # Accepted once: there is no suggestion left.
    edit(client, recipe_id, {"op": "use_line", "id": peach["id"]}, status=409)


def test_a_suggestion_goes_once_its_step_changes(conn: Conn, client: TestClient) -> None:
    recipe_id = buns_with_a_suggestion(conn)
    peach = line(view(client, recipe_id), "Peach")
    substeps = [GLAZE.replace("small pot", "pot"), *parsed("pecan-sticky-buns")["method"][4]["substeps"][1:]]
    after = edit(client, recipe_id, {"op": "step", "number": 5, "text": "Glaze", "substeps": substeps})
    [item] = [x for x in after["working_copy"]["issues"]["must_fix"] if "Peaches" in x["text"]]
    assert item["actions"] == ["remove_line", "edit_steps"]
    edit(client, recipe_id, {"op": "use_line", "id": peach["id"]}, status=409)


def test_a_line_a_step_uses_cant_be_removed(client: TestClient, buns_id: int) -> None:
    pecans = line(view(client, buns_id), "Pecans")
    refused = edit(client, buns_id, {"op": "remove_line", "id": pecans["id"]}, status=409)
    assert refused["detail"].startswith("Pecans is used by Hobbyist step ")
    assert refused["detail"].endswith(". Edit those steps first.")
    assert line(view(client, buns_id), "Pecans")["id"] == pecans["id"]
    edit(client, buns_id, {"op": "remove_line", "id": "i0"}, status=422)


def test_removing_a_groups_last_line_removes_the_group(conn: Conn, client: TestClient, buns_id: int) -> None:
    draft = view(client, buns_id)
    glaze = next(g for g in draft["working_copy"]["groups"] if g["name"] == "Glaze")
    peach = line(draft, "Peach")
    # Leave the Glaze with only its unused Peach line.
    conn.execute(
        "delete from ingredient_lines where group_id = %s and id <> %s",
        (int(glaze["id"][1:]), int(peach["id"][1:])),
    )
    after = edit(client, buns_id, {"op": "remove_line", "id": peach["id"]})
    assert "Glaze" not in [g["name"] for g in after["working_copy"]["groups"]]


def test_a_note_cant_link_to_a_reference_that_doesnt_exist(client: TestClient, recipe_id: int) -> None:
    water = line(view(client, recipe_id), "Water")
    refused = edit(
        client,
        recipe_id,
        {"op": "line", "id": water["id"], "item": "Water", "prep_note": "{r999}", "measures": water["measures"], "primary": "volume"},
        status=422,
    )
    assert "r999" in refused["detail"]


# ---------- Hobbyist Steps and References ----------


def test_step_text_is_edited_and_the_checks_rerun(client: TestClient, recipe_id: int) -> None:
    step = view(client, recipe_id)["working_copy"]["method"][0]
    assert step == {"number": 1, "text": "Line the {r4} with {r5}.", "substeps": []}

    after = edit(
        client,
        recipe_id,
        {"op": "step", "number": 1, "text": "Line the {r4} with {r5}, leaving 2 inches over.", "substeps": ["Crease the corners."]},
    )
    assert after["working_copy"]["method"][0]["substeps"] == ["Crease the corners."]
    # A typed number isn't a Reference: a Check item, not a refusal.
    assert any(x.startswith("Stray digits: step 1:") for x in issue_texts(after["working_copy"]["issues"]["check"]))

    # Dropping a chip leaves its Reference unused (a Check item); the parchment is free to go.
    dropped = edit(client, recipe_id, {"op": "step", "number": 1, "text": "Line the {r4}.", "substeps": []})
    assert "Unused references: r5" in issue_texts(dropped["working_copy"]["issues"]["check"])
    assert equipment(dropped, "parchment paper")["linked_from"] == []

    refused = edit(client, recipe_id, {"op": "step", "number": 1, "text": "Line the {r77}.", "substeps": []}, status=422)
    assert "r77" in refused["detail"]
    edit(client, recipe_id, {"op": "step", "number": 1, "text": " ", "substeps": []}, status=422)
    edit(client, recipe_id, {"op": "step", "number": 99, "text": "x", "substeps": []}, status=422)


def test_a_references_target_and_fraction_are_changed(client: TestClient, recipe_id: int) -> None:
    draft = view(client, recipe_id)["working_copy"]
    ref = draft["references"]["r2"]
    assert ref["kind"] == "ingredient" and ref["fraction"] == 1
    sugar = line(view(client, recipe_id), "Granulated sugar")

    after = edit(client, recipe_id, {"op": "reference", "id": "r2", "target": sugar["id"], "fraction": 0.5})
    changed = after["working_copy"]["references"]["r2"]
    assert changed["target"] == sugar["id"] and changed["fraction"] == 0.5
    assert changed["label"].startswith("granulated sugar (")

    edit(client, recipe_id, {"op": "reference", "id": "r2", "fraction": 1.5}, status=422)
    edit(client, recipe_id, {"op": "reference", "id": "r2", "target": "g1"}, status=422)

    pan = equipment(after, "square pan")
    rack = equipment(after, "cooling rack")
    moved = edit(client, recipe_id, {"op": "reference", "id": "r26", "target": pan["id"]})
    assert moved["working_copy"]["references"]["r26"]["target"] == pan["id"]
    assert equipment(moved, "cooling rack")["id"] == rack["id"]
    assert equipment(moved, "cooling rack")["linked_from"] == []


def test_a_temperature_or_time_value_is_changed(client: TestClient, recipe_id: int) -> None:
    draft = view(client, recipe_id)["working_copy"]
    temperature = next(k for k, r in draft["references"].items() if r["kind"] == "temperature" and r["min"] >= 300)
    after = edit(client, recipe_id, {"op": "reference", "id": temperature, "min": 325, "max": 325, "convection": 0})
    assert after["working_copy"]["references"][temperature]["label"] == "325°F (160°C)"
    edit(client, recipe_id, {"op": "reference", "id": temperature, "min": 350, "max": 300}, status=422)


# ---------- one Working copy, many devices ----------


def test_every_save_moves_the_version_and_the_last_save_wins(client: TestClient, recipe_id: int) -> None:
    first = view(client, recipe_id)["version"]
    one = edit(client, recipe_id, basics(title="From the laptop"))
    two = edit(client, recipe_id, basics(title="From the phone"))
    assert len({first, one["version"], two["version"]}) == 3
    latest = view(client, recipe_id)
    assert latest["version"] == two["version"]
    assert latest["working_copy"]["title"] == "From the phone"


def test_editing_waits_for_processing(conn: Conn, client: TestClient) -> None:
    recipe_id = create_from_paste(conn, "x")
    edit(client, recipe_id, basics(), status=409)
    edit(client, -1, basics(), status=404)


# ---------- edge cases ----------


def test_a_basics_edit_changes_only_the_fields_it_names(client: TestClient, recipe_id: int) -> None:
    edit(
        client,
        recipe_id,
        basics(**{"yield": {"quantity": 9, "unit": "square", "unit_plural": "squares", "kind": "pieces"}}),
    )
    edit(client, recipe_id, {"op": "basics", "category": {"new": f"Test category {recipe_id}"}})
    after = edit(client, recipe_id, {"op": "basics", "title": "Only the title"})
    assert after["working_copy"]["title"] == "Only the title"
    assert after["working_copy"]["yield"] == "9 squares"
    assert after["working_copy"]["category"]["name"] == f"Test category {recipe_id}"


def test_an_edit_is_refused_only_for_what_it_breaks(conn: Conn, client: TestClient, recipe_id: int) -> None:
    # Processing left a placeholder with no Reference; the draft can still be edited.
    conn.execute(
        "update method_steps set text = 'Line the {r4} with {r5}, {r90}.' where position = 1"
        " and content_id = (select id from recipe_contents where recipe_id = %s)",
        (recipe_id,),
    )
    assert edit(client, recipe_id, basics(title="Still editable"))["working_copy"]["title"] == "Still editable"


def test_a_value_edit_keeps_its_range_unless_told(client: TestClient, recipe_id: int) -> None:
    after = edit(client, recipe_id, {"op": "reference", "id": "r25", "min": 25})
    assert after["working_copy"]["references"]["r25"]["label"] == "25–30 minutes"
    single = edit(client, recipe_id, {"op": "reference", "id": "r25", "min": 28, "max": None})
    assert single["working_copy"]["references"]["r25"]["label"] == "28 minutes"
    edit(client, recipe_id, {"op": "reference", "id": "r25", "min": 0}, status=422)


def test_new_equipment_keeps_its_spelling_and_a_listed_name_is_size_checked(
    client: TestClient, recipe_id: int
) -> None:
    name = f"KitchenAid Bowl {recipe_id}"
    added = edit(client, recipe_id, {"op": "add_equipment", "new": {"name": name, "type": "other"}})
    assert equipment(added, name)["new"] is True
    edit(
        client,
        recipe_id,
        {"op": "add_equipment", "new": {"name": "Round pan", "type": "shaped_pan", "size": "7 inch"}},
        status=422,
    )
    edit(client, recipe_id, {"op": "add_equipment", "equipment_id": {}}, status=422)
    edit(client, recipe_id, basics(category={"id": [1]}), status=422)


def test_equipment_linked_from_a_no_measure_phrase_is_kept(conn: Conn, client: TestClient, recipe_id: int) -> None:
    draft = view(client, recipe_id)
    sieve = equipment(draft, "sieve")
    [ref] = conn.execute(
        "select ref_number from recipe_references where recipe_equipment_id = %s", (int(sieve["id"][1:]),)
    ).fetchone() or []
    conn.execute(
        "update ingredient_lines set no_measure_phrase = %s where id = %s",
        (f"enough to dust the {{r{ref}}}", int(line(draft, "Kosher salt")["id"][1:])),
    )
    assert "the note on Kosher salt" in equipment(view(client, recipe_id), "sieve")["linked_from"]


def test_the_scales_are_recomputed_after_an_edit(client: TestClient, recipe_id: int) -> None:
    pan = equipment(view(client, recipe_id), "square pan")
    edit(client, recipe_id, {"op": "resize_equipment", "id": pan["id"], "size": "8x8"})
    after = edit(
        client,
        recipe_id,
        basics(**{"yield": {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}}),
    )
    yields = [s["yield"] for s in after["scales"]["scales"]]
    assert yields[1] == "16 brownies" and "32 brownies" in yields

    # An item proposed for the list has no scale row until Publish, and doesn't break them.
    proposed = edit(client, recipe_id, {"op": "add_equipment", "new": {"name": f"test scraper {recipe_id}", "type": "other"}})
    assert proposed["scales"] is not None


# ---------- only what changed is written ----------


def ids(draft: dict[str, Any]) -> dict[str, list[str]]:
    copy = draft["working_copy"]
    return {
        "equipment": [e["id"] for e in copy["equipment"]],
        "groups": [g["id"] for g in copy["groups"]],
        "lines": [x["id"] for g in copy["groups"] for x in g["lines"]],
    }


def test_every_row_keeps_its_id_through_edits(client: TestClient, recipe_id: int) -> None:
    before = view(client, recipe_id)
    water = line(before, "Water")
    edit(client, recipe_id, basics(title="Fudgy Brownies", category={"new": "Pies and things"}))
    edit(client, recipe_id, {"op": "line", "id": water["id"], "item": "Hot water", "measures": water["measures"], "primary": "volume"})
    edit(client, recipe_id, {"op": "step", "number": 1, "text": "Line the {r4} with {r5}, then wait.", "substeps": ["Done."]})
    edit(client, recipe_id, {"op": "reference", "id": "r25", "min": 26})
    no_pan = edit(client, recipe_id, {"op": "base_pan", "id": "none"})
    assert ids(no_pan) == ids(before)
    pan = equipment(before, "square pan")["id"]
    assert equipment(edit(client, recipe_id, {"op": "base_pan", "id": pan}), "square pan")["is_base_pan"]


def test_a_measure_a_lookup_stored_meanwhile_is_kept(conn: Conn, recipe_id: int) -> None:
    before = load_parsed(conn, recipe_id)
    assert before is not None
    egg = next(x for g in before["groups"] for x in g["lines"] if x["item"] == "Egg")
    # The lookup lands after the edit read the Working copy.
    assert add_looked_up_measure(
        conn, egg["id"], {"kind": "weight", "min": 50, "max": 50, "unit": "g", "unit_plural": "g"}, "USDA", "n"
    )
    body = {"op": "line", "id": egg["id"], "item": "Eggs", "measures": egg["measures"], "primary": "count"}
    after = edit_recipe(before, load_revisions(conn, recipe_id), body, lists(conn))
    [content_id] = conn.execute("select id from recipe_contents where recipe_id = %s", (recipe_id,)).fetchone() or []
    write_changes(conn, content_id, before, after, lists(conn))
    stored = load_parsed(conn, recipe_id)
    assert stored is not None
    eggs = next(x for g in stored["groups"] for x in g["lines"] if x["id"] == egg["id"])
    assert eggs["item"] == "Eggs"
    assert [(m["kind"], m["source"]) for m in eggs["measures"]] == [("weight", "USDA"), ("count", None)]


def test_a_refused_edit_says_why_in_the_servers_own_words(client: TestClient, recipe_id: int) -> None:
    # Each of these is also a database rule; the server refuses it first, saying why.
    water = line(view(client, recipe_id), "Water")
    cup = {"kind": "volume", "min": 1, "unit": "cup"}
    refusals = [
        {"op": "line", "id": water["id"], "item": "Water", "measures": [cup, cup]},
        {"op": "line", "id": water["id"], "item": "Water", "measures": [{**cup, "max": 0.5}]},
        {"op": "line", "id": water["id"], "item": " ", "measures": [cup]},
        {"op": "reference", "id": "r25", "min": 40},
        basics(active_minutes=90, total_minutes=30),
        basics(**{"yield": {"quantity": 2, "unit": " ", "kind": "pieces"}}),
        {"op": "step", "number": 1, "text": "x", "substeps": [" "]},
    ]
    for body in refusals:
        detail = edit(client, recipe_id, body, status=422)["detail"]
        assert detail != "That edit doesn't fit the recipe.", body
