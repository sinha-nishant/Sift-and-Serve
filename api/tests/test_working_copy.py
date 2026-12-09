"""The Working copy in the normalized tables, against recipes-dev. Each test is rolled back."""

import copy
from typing import Any

import psycopg
import pytest
from fakes import admin_id, SOURCES, source
from fakes import parsed as fixture
from psycopg import errors

from recipes_api.parse_checks import (
    ParsedRecipe,
    RawRecipe,
    all_texts,
    check_parse,
    failures,
    review_issues,
    unreferenced_names,
)
from recipes_api.recipes import RecipeState, get_recipe
from recipes_api.working_copy import (
    INTERRUPTED,
    PROCESSING,
    STUCK,
    Superseded,
    active_stage_count,
    create_from_paste,
    fail_stuck_stages,
    interrupt_unfinished_stages,
    free_slug,
    load_parsed,
    pasted_text,
    save_parsed,
    slugify,
    stage_done,
    stage_failed,
    stage_progress,
    stage_retry,
    stage_running,
    stages,
)

Conn = psycopg.Connection[Any]
SAMPLES = list(SOURCES)


def parsed(name: str) -> RawRecipe:
    result = fixture(name)
    # A Category no test creates, so it is stored as proposed.
    result["category"] = {"name": f"Test category {name}", "is_new": True}
    return result


def without_ids(recipe: ParsedRecipe) -> RawRecipe:
    """The recipe with every id replaced by its position, to compare a round trip."""
    r = dict(copy.deepcopy(recipe))
    names: dict[str, str] = {}
    for n, g in enumerate(r["groups"]):
        names[g["id"]] = f"g{n}"
        for m, line in enumerate(g["lines"]):
            names[line["id"]] = f"i{n}.{m}"
    for n, e in enumerate(r["equipment"]):
        names[e["id"]] = f"e{n}"
        e.pop("type", None)
        e.pop("new", None)
    for x in [*r["groups"], *r["equipment"], *[line for g in r["groups"] for line in g["lines"]]]:
        x["id"] = names[x["id"]]
    for ref in r["refs"]:
        ref["target"] = names.get(ref["target"], ref["target"])
    for line in [line for g in r["groups"] for line in g["lines"]]:
        for m in line["measures"]:
            m.pop("source", None)
            m.pop("source_note", None)
        line["measures"].sort(key=lambda m: ["weight", "volume", "count"].index(m["kind"]))
    r["base_pan"]["equipment_id"] = names.get(r["base_pan"]["equipment_id"], "none")
    r["refs"].sort(key=lambda ref: int(ref["id"][1:]))
    # Processing records no times: the stored Recipe has the Author's, none yet.
    for key in ("active_minutes", "total_minutes"):
        r.setdefault(key, None)
    r.setdefault("conversions_reviewed", False)
    r.setdefault("cleared_mentions", [])
    r.setdefault("estimates", {})
    for s in r.get("unused_lines", []):
        s["line_id"] = names[s["line_id"]]
    r.pop("pasted_text", None)
    return r


@pytest.mark.parametrize("name", SAMPLES)
def test_a_processed_recipe_round_trips_through_the_tables(conn: Conn, name: str) -> None:
    recipe_id = create_from_paste(conn, "the pasted text", admin_id(conn))
    original = parsed(name)

    save_parsed(conn, recipe_id, original)
    loaded = load_parsed(conn, recipe_id)

    assert loaded is not None
    assert without_ids(loaded) == without_ids(original)
    assert loaded["pasted_text"] == "the pasted text"
    # The checks and the Review issues read the stored Recipe exactly as they read the parse.
    assert failures(check_parse(loaded, source(name))) == {}
    assert [(x.tier, x.text) for x in review_issues(loaded)] == [(x.tier, x.text) for x in review_issues(original)]


def test_a_new_paste_is_a_draft_with_a_waiting_processing_stage(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "Brownies\n\n100 g butter", admin_id(conn))

    recipe = get_recipe(conn, recipe_id)
    assert recipe is not None and recipe.state is RecipeState.DRAFT
    assert pasted_text(conn, recipe_id) == "Brownies\n\n100 g butter"
    stage = stages(conn, recipe_id)[0]
    assert (stage.stage, stage.state, stage.progress, stage.error) == (
        "processing",
        "waiting",
        "",
        None,
    )
    loaded = load_parsed(conn, recipe_id)
    assert loaded is not None and loaded["method"] == [] and loaded["groups"] == []


def test_the_stage_moves_waiting_running_done(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "text", admin_id(conn))

    run = stage_running(conn, recipe_id)
    [running] = stages(conn, recipe_id)
    stage_progress(conn, recipe_id, run, "Ingredients: 3")
    [progressed] = stages(conn, recipe_id)
    stage_done(conn, recipe_id, run, ["stray_digits"])
    [done] = stages(conn, recipe_id)

    assert running.state == "running" and running.started_at == run
    assert progressed.progress == "Ingredients: 3"
    assert progressed.last_progress_at is not None
    assert done.state == "done" and done.finished_at is not None
    assert done.failed_checks == ["stray_digits"]


def test_a_failed_stage_keeps_its_message_and_refuses_late_progress(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "text", admin_id(conn))
    run = stage_running(conn, recipe_id)
    stage_failed(conn, recipe_id, run, "Couldn't reach the AI service.")
    with pytest.raises(Superseded):
        stage_progress(conn, recipe_id, run, "late")

    stage = stages(conn, recipe_id)[0]
    assert (stage.state, stage.error, stage.progress) == (
        "failed",
        "Couldn't reach the AI service.",
        "",
    )


def go_quiet(conn: Conn, recipe_id: int, seconds: int) -> None:
    """As if the stage's last update was `seconds` ago."""
    conn.execute(
        "update publishing_stages set last_progress_at = clock_timestamp() - make_interval(secs => %s)"
        " where recipe_id = %s",
        (seconds, recipe_id),
    )


def test_a_running_stage_with_no_update_for_60_s_is_marked_failed(conn: Conn) -> None:
    quiet = create_from_paste(conn, "text", admin_id(conn))
    busy = create_from_paste(conn, "text", admin_id(conn))
    run = stage_running(conn, quiet)
    stage_running(conn, busy)
    go_quiet(conn, quiet, 61)
    go_quiet(conn, busy, 50)

    assert fail_stuck_stages(conn, quiet) == 1
    assert fail_stuck_stages(conn, busy) == 0

    [stuck] = stages(conn, quiet)
    assert (stuck.state, stuck.error) == ("failed", STUCK)
    assert stages(conn, busy)[0].state == "running"
    # The stuck run, should it wake up, can't finish over it.
    with pytest.raises(Superseded):
        stage_done(conn, quiet, run, [])


def test_retry_puts_only_a_failed_stage_back_to_waiting_keeping_the_working_copy(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "Brownies", admin_id(conn))
    assert not stage_retry(conn, recipe_id, PROCESSING)  # waiting
    old_run = stage_running(conn, recipe_id)
    assert not stage_retry(conn, recipe_id, PROCESSING)  # running
    stage_failed(conn, recipe_id, old_run, "Couldn't reach the AI service.")

    assert stage_retry(conn, recipe_id, PROCESSING)
    [waiting] = stages(conn, recipe_id)
    assert (waiting.state, waiting.error) == ("waiting", None)
    assert pasted_text(conn, recipe_id) == "Brownies"

    new_run = stage_running(conn, recipe_id)
    assert new_run != old_run
    # The old run's late writes are refused; the new one's go through.
    with pytest.raises(Superseded):
        stage_progress(conn, recipe_id, old_run, "late")
    stage_progress(conn, recipe_id, new_run, "fresh")
    assert stages(conn, recipe_id)[0].progress == "fresh"


def test_a_stage_that_is_not_waiting_cant_start(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "text", admin_id(conn))
    stage_running(conn, recipe_id)
    with pytest.raises(Superseded):
        stage_running(conn, recipe_id)


def test_at_startup_every_unfinished_stage_is_interrupted(conn: Conn) -> None:
    running = create_from_paste(conn, "text", admin_id(conn))
    stage_running(conn, running)
    waiting = create_from_paste(conn, "text", admin_id(conn))
    done = create_from_paste(conn, "text", admin_id(conn))
    stage_done(conn, done, stage_running(conn, done), [])

    assert interrupt_unfinished_stages(conn) >= 2

    for recipe_id in (running, waiting):
        [stage] = stages(conn, recipe_id)
        assert (stage.state, stage.error) == ("failed", INTERRUPTED)
    assert stages(conn, done)[0].state == "done"


def test_the_restart_check_counts_running_and_just_queued_stages_but_not_stuck_ones(conn: Conn) -> None:
    before = active_stage_count(conn)
    running = create_from_paste(conn, "text", admin_id(conn))
    stage_running(conn, running)
    create_from_paste(conn, "text", admin_id(conn))  # waiting
    stuck = create_from_paste(conn, "text", admin_id(conn))
    stage_running(conn, stuck)
    go_quiet(conn, stuck, 61)

    assert active_stage_count(conn) == before + 2


def test_processing_names_the_draft_and_gives_it_a_free_slug(conn: Conn) -> None:
    first = create_from_paste(conn, "text", admin_id(conn))
    second = create_from_paste(conn, "text", admin_id(conn))
    title = f"Pão de Queijo {first}"

    for recipe_id in (first, second):
        recipe = parsed("pao-de-queijo")
        recipe["title"] = title
        save_parsed(conn, recipe_id, recipe)

    one, two = get_recipe(conn, first), get_recipe(conn, second)
    assert one is not None and two is not None
    assert one.title == title
    assert one.slug == f"pao-de-queijo-{first}"
    assert two.slug == f"pao-de-queijo-{first}-2"


def test_slugs() -> None:
    assert slugify("Pão de Queijo") == "pao-de-queijo"
    assert slugify("  Brownies & Bars!  ") == "brownies-bars"
    assert slugify("शुद्ध") == "recipe"


def test_free_slug_skips_taken_numbers(conn: Conn) -> None:
    base = f"test-slug-{create_from_paste(conn, 'x', admin_id(conn))}"
    for slug in (base, f"{base}-2"):
        conn.execute("insert into recipes (title, slug, author_id) values ('x', %s, %s)", (slug, admin_id(conn)))
    assert free_slug(conn, base, -1) == f"{base}-3"


def test_mentions_processing_cleared_are_stored_and_stay_unflagged(conn: Conn) -> None:
    """The review judged "oil" a batter there: Review doesn't flag it, read back or not."""
    recipe_id = create_from_paste(conn, "text", admin_id(conn))
    original = parsed("brownie")
    flagged = [x.text for x in review_issues(original) if "without a reference" in x.text]
    assert flagged
    texts = dict(all_texts(original))
    cleared = [{"text": texts[f.split(": ")[0]], "word": "oil"} for f in unreferenced_names(original)]

    save_parsed(conn, recipe_id, {**original, "cleared_mentions": cleared})
    loaded = load_parsed(conn, recipe_id)

    assert loaded is not None and loaded["cleared_mentions"] == cleared
    assert not [x.text for x in review_issues(loaded) if "without a reference" in x.text]


def test_estimates_are_stored_and_a_new_paste_keeps_the_authors_times(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "text", admin_id(conn))
    estimated = {
        **parsed("brownie"),
        "yield": {"quantity": 16, "unit": "brownie", "unit_plural": "brownies", "kind": "pieces"},
        "missing": [],
        "total_minutes": 150,
        "active_minutes": 30,
        "estimates": {"yield": "cut 4 x 4", "total_time": "bake + cool", "active_time": "mixing"},
    }
    save_parsed(conn, recipe_id, estimated)
    loaded = load_parsed(conn, recipe_id)
    assert loaded is not None and loaded["estimates"] == estimated["estimates"]
    assert (loaded["total_minutes"], loaded["active_minutes"]) == (150, 30)

    # The Author sets the total time; a new paste's estimates don't replace it.
    conn.execute("update recipe_contents set total_minutes = 120, active_minutes = null where recipe_id = %s", (recipe_id,))
    save_parsed(conn, recipe_id, estimated)
    again = load_parsed(conn, recipe_id)
    assert again is not None and (again["total_minutes"], again["active_minutes"]) == (120, 30)
    assert set(again["estimates"]) == {"yield", "active_time"}


def test_a_missing_yield_is_stored_as_none_and_read_back_as_missing(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "text", admin_id(conn))
    save_parsed(conn, recipe_id, parsed("pao-de-queijo"))  # its text gives no yield

    row = conn.execute(
        "select yield_quantity, yield_kind from recipe_contents where recipe_id = %s",
        (recipe_id,),
    ).fetchone()
    loaded = load_parsed(conn, recipe_id)

    assert row == (None, None)
    assert loaded is not None and "yield" in loaded["missing"]
    assert "Missing yield" in [x.text for x in review_issues(loaded) if x.tier == "must_fix"]


def test_an_existing_category_is_linked_and_a_new_one_is_proposed(conn: Conn) -> None:
    name = f"Test Breads {create_from_paste(conn, 'x', admin_id(conn))}"
    conn.execute("insert into categories (name) values (%s)", (name,))
    linked, proposed = create_from_paste(conn, "x", admin_id(conn)), create_from_paste(conn, "x", admin_id(conn))

    recipe = parsed("pao-de-queijo")
    recipe["category"] = {"name": name.upper(), "is_new": True}
    save_parsed(conn, linked, recipe)
    recipe["category"] = {"name": "Cheese Breads Nobody Has", "is_new": True}
    save_parsed(conn, proposed, recipe)

    one, two = load_parsed(conn, linked), load_parsed(conn, proposed)
    assert one is not None and one["category"] == {"name": name, "is_new": False}
    assert two is not None and two["category"] == {"name": "Cheese Breads Nobody Has", "is_new": True}


def test_saving_again_replaces_the_working_copy(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "text", admin_id(conn))
    save_parsed(conn, recipe_id, parsed("brownie"))
    save_parsed(conn, recipe_id, parsed("nankhatai"))

    loaded = load_parsed(conn, recipe_id)
    assert loaded is not None and without_ids(loaded) == without_ids(parsed("nankhatai"))


def test_the_database_refuses_a_reference_without_its_target(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "text", admin_id(conn))
    [content_id] = conn.execute(
        "select id from recipe_contents where recipe_id = %s", (recipe_id,)
    ).fetchone() or [0]
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute(
            "insert into recipe_references (content_id, ref_number, kind, fraction)"
            " values (%s, 1, 'ingredient', 1)",
            (content_id,),
        )


def test_the_database_refuses_two_volume_measures_on_one_line(conn: Conn) -> None:
    recipe_id = create_from_paste(conn, "text", admin_id(conn))
    recipe = parsed("pao-de-queijo")
    recipe["groups"][0]["lines"][0]["measures"].append(
        {"kind": "volume", "min": 1, "max": 1, "unit": "cup", "unit_plural": "cups"}
    )
    with pytest.raises(errors.UniqueViolation), conn.transaction():
        save_parsed(conn, recipe_id, recipe)
