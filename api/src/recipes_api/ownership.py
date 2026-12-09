"""Each Author changes only their own Recipes; the Admin changes anyone's (spec §17 Ownership).

`refuse_others_recipes` is a router dependency, like the archived check (#81): every Kitchen
request whose path names a Recipe (`recipe_id` or `slug`), whatever its method, is refused with
404 when the Recipe belongs to another Author, so a new route can't forget it and nobody learns
which ids exist. The Admin passes. A missing Recipe is left to the route.
"""

import logging

import psycopg
from fastapi import HTTPException, Request

from recipes_api.auth import AuthorDep
from recipes_api.db import Database

logger = logging.getLogger("uvicorn.error")

NO_SUCH_RECIPE = "No such recipe."
NO_STORE = {"Cache-Control": "no-store"}


def refuse_others_recipes(request: Request, author: AuthorDep) -> None:
    if author.is_admin:
        return
    recipe_id = request.path_params.get("recipe_id")
    slug = request.path_params.get("slug")
    key: int | str
    if recipe_id is not None and str(recipe_id).isdigit():
        query, key = "select author_id::text from recipes where id = %s", int(recipe_id)
    elif slug is not None:
        query, key = "select author_id::text from recipes where slug = %s", str(slug)
    else:
        return
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            row = conn.execute(query, (key,)).fetchone()
    except psycopg.Error as exc:
        logger.warning("Recipe %s owner unreadable: %s", key, type(exc).__name__)
        raise HTTPException(503, "Can't reach the database. Try again shortly.", headers=NO_STORE) from exc
    if row is not None and row[0] != author.user_id:
        raise HTTPException(404, NO_SUCH_RECIPE, headers=NO_STORE)
