"""The Reader's home page, `/recipes` (spec §8 Home page, layout A): a card for each published
Recipe, newest first by its first Publish, from its live content. Every number on a card is
formatted here (spec §3); the web app only sorts A–Z and filters by Category.

A card's time reads "About 4 hr (1 hr 15 min active)": the Recipe's Total time and active time,
both the Author's, and the active time shows only when the two read differently.
"""

import logging
import math
from typing import Any

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from recipes_api import replies
from recipes_api.db import Database
from recipes_api.photos import PhotoStore
from recipes_api.recipe_view import _range, fraction_text
from recipes_api.working_copy import Conn

logger = logging.getLogger("uvicorn.error")

home = APIRouter(responses=replies.ERRORS)


def time_text(minutes: float) -> str:
    """About how long: "30 min" (up to the next 5 minutes), "1 hr 15 min" (to the nearest 15
    from an hour on)."""
    up_to_5 = max(5, math.ceil(minutes / 5) * 5)
    if up_to_5 < 60:
        return f"{up_to_5} min"
    hours, rest = divmod(math.floor(minutes / 15 + 0.5) * 15, 60)
    return f"{hours} hr {rest} min" if rest else f"{hours} hr"


def times_text(active_minutes: float | None, total_minutes: float | None) -> str:
    """Total time, with active time in brackets when they differ; "" with no Total time."""
    if not total_minutes:
        return ""
    total = time_text(float(total_minutes))
    active = time_text(float(active_minutes)) if active_minutes else ""
    if not active or active == total:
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
        "select r.slug, c.title, s.yield_min, s.yield_max, c.yield_unit, c.yield_unit_plural,"
        " cat.name, c.photo_small, c.active_minutes, c.total_minutes, a.byline"
        " from recipes r"
        " join authors a on a.user_id = r.author_id"
        " join recipe_contents c on c.recipe_id = r.id and c.role = 'live'"
        " left join recipe_scales s on s.content_id = c.id and s.factor = 1"
        " left join categories cat on cat.id = r.category_id"
        " where r.state = 'published'"
        " order by r.first_published_at desc, r.id desc"
    ).fetchall()
    return [
        {
            "slug": slug,
            "title": title,
            # The 600 px file's name, or None; the route makes it a URL (photos.py).
            "photo": photo,
            "makes": _makes(lo, hi, unit, plural),
            "time": times_text(active, total),
            "category": category,
            "byline": byline,
        }
        for slug, title, lo, hi, unit, plural, category, photo, active, total, byline in rows
    ]


def showcase_slug(conn: Conn) -> str | None:
    """The Showcase Recipe (CONTEXT.md): the Admin's oldest Recipe still published, by its first
    Publish, which the Demo links and the Tour walks through. None when the Admin has none."""
    row = conn.execute(
        "select r.slug from recipes r join authors a on a.user_id = r.author_id"
        " where a.is_admin and r.state = 'published'"
        " order by r.first_published_at, r.id limit 1"
    ).fetchone()
    return row[0] if row else None


@home.get("/recipes", response_model=replies.RecipeCards)
def published_recipes(request: Request) -> JSONResponse:
    """The home page's cards (spec §8), and the Showcase Recipe's slug."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            cards = published_cards(conn)
            showcase = showcase_slug(conn)
    except psycopg.Error as exc:
        logger.warning("Recipe list unreadable: %s", type(exc).__name__)
        return JSONResponse(
            {"detail": "Can't reach the database. Try again shortly."}, 503, headers={"Cache-Control": "no-store"}
        )
    # The browser loads card photos straight from Supabase's CDN (spec §9).
    store: PhotoStore = request.app.state.photo_store
    for card in cards:
        card["photo"] = store.public_url(card["photo"]) if card["photo"] else None
    return JSONResponse({"recipes": cards, "showcase": showcase}, headers={"Cache-Control": "no-store"})
