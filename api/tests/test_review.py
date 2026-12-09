"""Review (#44): the Author's edits to a processed draft, through the Admin API, against
recipes-dev in a rolled-back transaction. The draft is the Brownie fixture, stored as Processing
would store it."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fakes import admin_id, OneConnectionDatabase, issue_texts, parsed
from fastapi.testclient import TestClient
from test_admin_recipes import app_client

from recipes_api.edits import apply_edit as edit_recipe
from recipes_api.processing import Processing
from recipes_api.recipe_model import Recipe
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
    recipe_id = create_from_paste(conn, "Brownies, pasted", admin_id(conn))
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


# ---------- each kind of edit, saved ----------


Body = dict[str, Any] | Callable[[Recipe], dict[str, Any]]


def named(recipe: Recipe, name: str) -> str:
    return next(e["id"] for e in recipe["equipment"] if e["name"] == name)


def test_each_kind_of_edit_is_saved_exactly_as_the_edit_made_it(conn: Conn, client: TestClient, recipe_id: int) -> None:
    """Every edit kind through the endpoint: what is stored and read back is what `edits.apply_edit`
    returned (its rules and messages are in test_edits.py). A few view facts are checked at the end."""
    category = f"Test Bars {recipe_id}"
    [category_id] = conn.execute("insert into categories (name) values (%s) returning id", (category,)).fetchone() or []
    draft = view(client, recipe_id)
    assert {"id": category_id, "name": category} in draft["lists"]["categories"]
    listed = {e["name"]: e for e in draft["lists"]["equipment"]}
    assert listed["square pan"]["sizes"] == ["8x8", "9x9"] and listed["pot"]["type"] == "pot"
    water = line(draft, "Water")
    sugar = line(draft, "Granulated sugar")
    pan = equipment(draft, "square pan")["id"]
    temperature = next(k for k, r in draft["working_copy"]["references"].items() if r["kind"] == "temperature" and r["min"] >= 300)
    tart_pan = f"test tart pan {recipe_id}"
    proposed = f"Test Squares {recipe_id}"

    edits: list[Body] = [
        basics(title="Fudgy Brownies", headnote="My  favourite.", **{"yield": {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"}}),
        {"op": "basics", "active_minutes": 35, "total_minutes": 90},
        {"op": "basics", "category": {"id": category_id}},
        {"op": "basics", "category": {"new": proposed}},
        {"op": "basics", "active_minutes": None},
        {"op": "resize_equipment", "id": pan, "size": "9x9"},
        {"op": "add_equipment", "equipment_id": listed["stand mixer"]["id"]},
        lambda r: {"op": "remove_equipment", "id": named(r, "stand mixer")},
        {"op": "add_equipment", "new": {"name": tart_pan, "type": "shaped_pan", "size": "10 inch"}},
        {"op": "add_equipment", "new": {"name": "Rolling Pin", "type": "other"}},
        {"op": "base_pan", "id": "none"},
        {"op": "add_equipment", "equipment_id": listed["pot"]["id"]},
        lambda r: {"op": "base_pan", "id": named(r, "pot")},
        {"op": "base_pan", "id": pan},
        {"op": "line", "id": water["id"], "item": "Hot water", "item_plural": "Hot water", "prep_note": "Very hot", "measures": water["measures"], "primary": "volume"},
        {"op": "step", "number": 1, "text": "Line the {r4}.", "substeps": ["Crease the corners."]},
        {"op": "reference", "id": "r2", "target": sugar["id"], "fraction": 0.5},
        {"op": "reference", "id": "r26", "target": pan},
        {"op": "reference", "id": temperature, "min": 325, "max": 325, "convection": 0},
        {"op": "reference", "id": "r25", "min": 25},
        {"op": "accept_conversions"},
    ]
    for body in edits:
        before = load_parsed(conn, recipe_id)
        assert before is not None
        made = body(before) if callable(body) else body
        expected = edit_recipe(before, load_revisions(conn, recipe_id), made, lists(conn))
        edit(client, recipe_id, made)
        stored = load_parsed(conn, recipe_id)
        assert stored is not None
        # An item added to the Equipment gets its id from the database.
        new_ids = {e["id"] for e in stored["equipment"]} - {e["id"] for e in before["equipment"]}
        assert len(new_ids) <= 1
        if new_ids:
            [new_id] = new_ids
            [planned] = {e["id"] for e in expected["equipment"]} - {e["id"] for e in before["equipment"]}
            expected = json.loads(json.dumps(expected).replace(f'"{planned}"', f'"{new_id}"'))
        assert stored == expected, made

    # Proposed items join their lists only at Publish.
    assert not conn.execute("select 1 from categories where name = %s", (proposed,)).fetchone()
    assert not conn.execute("select 1 from equipment where name = %s", (tart_pan,)).fetchone()

    after = view(client, recipe_id)
    copy = after["working_copy"]
    assert after["recipe"]["title"] == copy["title"] == "Fudgy Brownies"
    assert copy["yield"] == "16 brownies" and copy["category"] == {"name": proposed, "is_new": True}
    assert copy["times"]["total"] == {"minutes": 90, "text": "1½ hours"}
    assert "Missing active time" in issue_texts(copy["issues"]["must_fix"])
    assert "Missing yield" not in issue_texts(copy["issues"]["must_fix"])
    assert copy["references"][temperature]["label"] == "325°F (160°C)"
    assert copy["references"]["r25"]["label"] == "25–30 minutes"
    assert equipment(after, "rolling pin")["new"] is False
    assert equipment(after, "parchment paper")["linked_from"] == []
    tart = equipment(after, tart_pan)
    [check] = [x for x in copy["issues"]["check"] if tart_pan in x["text"]]
    assert check["text"] == f"New item for the Equipment list: {tart_pan} (it joins the list at Publish)"
    assert check["target"] == {"field": "equipment", "id": tart["id"]}


def test_the_slug_is_editable_before_the_first_publish_and_a_clash_suggests_another(
    conn: Conn, client: TestClient, recipe_id: int
) -> None:
    slug = f"test-brownies-{recipe_id}"
    assert view(client, recipe_id)["recipe"]["slug_editable"] is True
    assert edit(client, recipe_id, basics(slug=slug))["recipe"]["slug"] == slug

    other = create_from_paste(conn, "x", admin_id(conn))
    stage_done(conn, other, stage_running(conn, other), [])
    clash = edit(client, other, basics(slug=slug), status=409)
    assert clash["suggestion"] == f"{slug}-2"

    edit(client, recipe_id, basics(slug="Not A Slug"), status=422)

    conn.execute(
        "update recipes set state = 'unpublished', first_published_at = now() where id = %s", (recipe_id,)
    )
    assert view(client, recipe_id)["recipe"]["slug_editable"] is False
    edit(client, recipe_id, basics(slug=f"{slug}-new"), status=409)


# ---------- Equipment ----------


def test_equipment_says_where_it_is_linked_at_every_level_and_in_notes(
    conn: Conn, client: TestClient, recipe_id: int
) -> None:
    draft = view(client, recipe_id)
    assert equipment(draft, "parchment paper")["linked_from"] == ["Hobbyist step 1"]
    [content_id] = conn.execute("select id from recipe_contents where recipe_id = %s", (recipe_id,)).fetchone() or []

    def ref_of(name: str) -> int:
        [ref] = conn.execute(
            "select ref_number from recipe_references where content_id = %s and recipe_equipment_id = %s",
            (content_id, int(equipment(draft, name)["id"][1:])),
        ).fetchone() or []
        return int(ref)

    # A Beginner step links the cooling rack (Revisions arrive with #45).
    conn.execute(
        "insert into method_revisions (content_id, level, hobbyist_hash) values (%s, 'beginner', repeat('0', 64))",
        (content_id,),
    )
    conn.execute(
        "insert into method_steps (content_id, level, position, text) values (%s, 'beginner', 1, %s)",
        (content_id, f"Cool on the {{r{ref_of('cooling rack')}}}."),
    )
    # An ingredient's no-measure phrase links the sieve.
    conn.execute(
        "update ingredient_lines set no_measure_phrase = %s where id = %s",
        (f"enough to dust the {{r{ref_of('sieve')}}}", int(line(draft, "Kosher salt")["id"][1:])),
    )
    after = view(client, recipe_id)
    assert "Beginner step 1" in equipment(after, "cooling rack")["linked_from"]
    assert "the note on Kosher salt" in equipment(after, "sieve")["linked_from"]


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
    recipe_id = create_from_paste(conn, "Pecan sticky buns, pasted", admin_id(conn))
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
    recipe_id = create_from_paste(conn, "Pecan sticky buns, pasted", admin_id(conn))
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
    recipe_id = create_from_paste(conn, "x", admin_id(conn))
    edit(client, recipe_id, basics(), status=409)
    edit(client, -1, basics(), status=404)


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


def test_a_refused_edit_says_why_in_the_servers_own_words_and_changes_nothing(client: TestClient, recipe_id: int) -> None:
    # Many of these are also database rules; the server refuses each first, saying why.
    before = view(client, recipe_id)
    water = line(before, "Water")
    parchment = equipment(before, "parchment paper")
    pan = equipment(before, "square pan")
    cup = {"kind": "volume", "min": 1, "unit": "cup"}
    refusals: list[tuple[dict[str, Any], int, str]] = [
        ({"op": "line", "id": water["id"], "item": "Water", "measures": [cup, cup]}, 422, ""),
        ({"op": "line", "id": water["id"], "item": "Water", "measures": [{**cup, "max": 0.5}]}, 422, ""),
        ({"op": "line", "id": water["id"], "item": " ", "measures": [cup]}, 422, ""),
        ({"op": "line", "id": water["id"], "item": "Water", "prep_note": "{r999}", "measures": water["measures"], "primary": "volume"}, 422, "r999"),
        ({"op": "reference", "id": "r25", "min": 40}, 422, ""),
        (basics(active_minutes=90, total_minutes=30), 422, ""),
        (basics(**{"yield": {"quantity": 2, "unit": " ", "kind": "pieces"}}), 422, ""),
        (basics(**{"yield": {"quantity": 0, "unit": "x", "kind": "pieces"}}), 422, ""),
        (basics(**{"yield": "lots"}), 422, ""),
        (basics(title="  "), 422, ""),
        ({"op": "nonsense"}, 422, ""),
        ({"op": "step", "number": 1, "text": "x", "substeps": [" "]}, 422, ""),
        ({"op": "step", "number": 1, "text": "Line the {r77}.", "substeps": []}, 422, "r77"),
        ({"op": "remove_equipment", "id": parchment["id"]}, 409, "Hobbyist step 1"),
        ({"op": "remove_equipment", "id": pan["id"]}, 409, "Base pan"),
    ]
    for body, status, says in refusals:
        detail = edit(client, recipe_id, body, status=status)["detail"]
        assert detail != "That edit doesn't fit the recipe.", body
        assert says in detail, body
    assert view(client, recipe_id) == before
