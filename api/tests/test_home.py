"""The Reader's home page (#53, spec §8 Home page): a card for each published Recipe, newest
first, with its Yield, Total time and active time, and its Category. recipes-dev's database in
a rolled-back transaction for the listing; the time wording is pure."""

from typing import Any

import psycopg
from fastapi.testclient import TestClient
from test_publish import client, draft, recipe_row  # noqa: F401  (client is a fixture)

from recipes_api.home import published_cards, time_text, times_text
from recipes_api.publish import publish

Conn = psycopg.Connection[Any]


def times(*rows: tuple[str, float, float]) -> list[dict[str, Any]]:
    return [{"kind": k, "min_minutes": lo, "max_minutes": hi} for k, lo, hi in rows]


def test_a_time_reads_in_minutes_under_an_hour_and_hours_and_minutes_above() -> None:
    assert time_text(45) == "45 min"
    assert time_text(60) == "1 hr"
    assert time_text(75) == "1 hr 15 min"
    assert time_text(240) == "4 hr"


def test_a_time_is_rounded_up_to_5_minutes_under_an_hour_and_to_15_above() -> None:
    assert time_text(27) == "30 min"
    assert time_text(3) == "5 min"
    assert time_text(68) == "1 hr 15 min"
    assert time_text(247) == "4 hr"
    assert time_text(253) == "4 hr 15 min"
    # Rounding up to an hour reads as an hour; a half rounds up.
    assert time_text(58) == "1 hr"
    assert time_text(67.5) == "1 hr 15 min"


def test_total_time_shows_active_time_in_brackets_when_they_differ() -> None:
    # The CONTEXT.md example: 1 hr 15 min of work, the rest proofing and chilling.
    rows = times(("prep", 45, 45), ("bake", 30, 30), ("proof", 120, 120), ("chill", 45, 45))
    assert times_text(rows) == "About 4 hr (1 hr 15 min active)"


def test_total_time_alone_when_nothing_is_passive() -> None:
    assert times_text(times(("prep", 25, 35), ("bake", 27, 30))) == "About 1 hr"


def test_a_range_reads_as_its_longest_time() -> None:
    assert times_text(times(("prep", 10, 10), ("bake", 10, 12), ("rest", 30, 60))) == "About 1 hr 15 min (25 min active)"


def test_rest_counts_as_passive_and_no_times_reads_as_nothing() -> None:
    assert times_text(times(("prep", 20, 20), ("rest", 60, 60))) == "About 1 hr 15 min (20 min active)"
    assert times_text([]) == ""
    assert times_text(times(("prep", 0, 0))) == ""


def published(conn: Conn) -> tuple[int, str]:
    recipe_id = draft(conn)
    publish(conn, recipe_id)
    return recipe_id, recipe_row(conn, recipe_id)[1]


def by_slug(conn: Conn) -> dict[str, dict[str, Any]]:
    return {card["slug"]: card for card in published_cards(conn)}


def test_a_published_recipe_has_a_card_with_its_yield_time_and_category(conn: Conn) -> None:
    recipe_id, slug = published(conn)
    card = by_slug(conn)[slug]
    assert card == {
        "slug": slug,
        "title": "Brownie Recipe To Share",
        "photo": None,
        "makes": "16 brownies",
        "time": "About 1 hr",
        "category": f"Test category {recipe_id}",
    }


def test_drafts_and_unpublished_recipes_have_no_card(conn: Conn) -> None:
    draft_id = draft(conn)
    _, unpublished = published(conn)
    conn.execute("update recipes set state = 'unpublished' where slug = %s", (unpublished,))
    slugs = by_slug(conn)
    assert recipe_row(conn, draft_id)[1] not in slugs
    assert unpublished not in slugs


def test_newest_first_by_first_publish(conn: Conn) -> None:
    _, older = published(conn)
    _, newer = published(conn)
    # Republished later, the older one keeps its place: the first Publish orders the list.
    conn.execute(
        "update recipes set first_published_at = now() - interval '1 day' where slug = %s", (older,)
    )
    slugs = [card["slug"] for card in published_cards(conn)]
    assert slugs.index(newer) < slugs.index(older)


def test_a_renamed_category_shows_its_new_name(conn: Conn) -> None:
    _, slug = published(conn)
    conn.execute(
        "update categories set name = name || ' renamed'"
        " where id = (select category_id from recipes where slug = %s)",
        (slug,),
    )
    assert by_slug(conn)[slug]["category"].endswith(" renamed")


def test_readers_get_the_cards_over_http(conn: Conn, client: TestClient) -> None:  # noqa: F811
    _, slug = published(conn)
    response = client.get("/recipes/api/recipes")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert slug in [card["slug"] for card in response.json()["recipes"]]
