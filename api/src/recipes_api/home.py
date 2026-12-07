"""The Reader's home page, `/recipes` (spec §8 Home page, layout A): a card for each published
Recipe, newest first by its first Publish, from its live content. Every number on a card is
formatted here (spec §3); the web app only sorts A–Z and filters by Category.

A card's time reads "About 4 hr (1 hr 15 min active)": Total time is the sum of all the
Recipe's times, active time the sum without proof, chill and rest, each at its longest, and
the active time shows only when the two read differently.
"""

import logging
import math
from typing import Any

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from recipes_api.db import Database
from recipes_api.photos import PhotoStore
from recipes_api.recipe_view import _range, fraction_text
from recipes_api.working_copy import Conn

logger = logging.getLogger("uvicorn.error")

PASSIVE = ("proof", "chill", "rest")

home = APIRouter()


def time_text(minutes: float) -> str:
    """About how long: "30 min" (up to the next 5 minutes), "1 hr 15 min" (to the nearest 15
    from an hour on)."""
    up_to_5 = max(5, math.ceil(minutes / 5) * 5)
    if up_to_5 < 60:
        return f"{up_to_5} min"
    hours, rest = divmod(math.floor(minutes / 15 + 0.5) * 15, 60)
    return f"{hours} hr {rest} min" if rest else f"{hours} hr"


def times_text(times: list[dict[str, Any]]) -> str:
    """Total time, with active time in brackets when they differ; "" with no times."""
    total_minutes = sum(float(t["max_minutes"]) for t in times)
    if total_minutes == 0:
        return ""
    total = time_text(total_minutes)
    active_minutes = sum(float(t["max_minutes"]) for t in times if t["kind"] not in PASSIVE)
    active = time_text(active_minutes)
    if active_minutes == 0 or active == total:
        return f"About {total}"
    return f"About {total} ({active} active)"


def _makes(lo: Any, hi: Any, unit: str | None, plural: str | None) -> str:
    if lo is None or unit is None or plural is None:
        return ""
    hi = hi or lo
    return f"{_range(float(lo), float(hi), fraction_text)} {unit if hi <= 1 else plural}"


def published_cards(conn: Conn) -> list[dict[str, Any]]:
    """Every published Recipe's card, newest first."""
    rows = conn.execute(
        "select c.id, r.slug, c.title, s.yield_min, s.yield_max, c.yield_unit, c.yield_unit_plural,"
        " cat.name, c.photo_small"
        " from recipes r"
        " join recipe_contents c on c.recipe_id = r.id and c.role = 'live'"
        " left join recipe_scales s on s.content_id = c.id and s.factor = 1"
        " left join categories cat on cat.id = r.category_id"
        " where r.state = 'published'"
        " order by r.first_published_at desc, r.id desc"
    ).fetchall()
    times: dict[int, list[dict[str, Any]]] = {}
    for content_id, kind, lo, hi in conn.execute(
        "select content_id, kind::text, min_minutes, max_minutes from recipe_times"
        " where content_id = any(%s)",
        ([row[0] for row in rows],),
    ):
        times.setdefault(content_id, []).append({"kind": kind, "min_minutes": lo, "max_minutes": hi})
    return [
        {
            "slug": slug,
            "title": title,
            # The 600 px file's name, or None; the route makes it a URL (photos.py).
            "photo": photo,
            "makes": _makes(lo, hi, unit, plural),
            "time": times_text(times.get(content_id, [])),
            "category": category,
        }
        for content_id, slug, title, lo, hi, unit, plural, category, photo in rows
    ]


@home.get("/recipes")
def published_recipes(request: Request) -> JSONResponse:
    """The home page's cards (spec §8)."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            cards = published_cards(conn)
    except psycopg.Error as exc:
        logger.warning("Recipe list unreadable: %s", type(exc).__name__)
        return JSONResponse(
            {"detail": "Can't reach the database. Try again shortly."}, 503, headers={"Cache-Control": "no-store"}
        )
    # The browser loads card photos straight from Supabase's CDN (spec §9).
    store: PhotoStore = request.app.state.photo_store
    for card in cards:
        card["photo"] = store.public_url(card["photo"]) if card["photo"] else None
    return JSONResponse({"recipes": cards}, headers={"Cache-Control": "no-store"})
