"""Admin moderation (spec §17): who published each Milestone, the Admin's Unpublish lock, and
the note that the Admin changed an Author's pending changes."""

import logging
from typing import Any

import psycopg
from fastapi import Request
from fastapi.responses import JSONResponse

from recipes_api.auth import AuthorDep
from recipes_api.db import Database

logger = logging.getLogger("uvicorn.error")

Conn = psycopg.Connection[Any]

LOCKED = "The Admin unpublished this Recipe. It can't go live again until the Admin releases it."


def is_admin(conn: Conn, user_id: str) -> bool:
    row = conn.execute("select is_admin from authors where user_id = %s", (user_id,)).fetchone()
    return row is not None and bool(row[0])


def locked_for(conn: Conn, recipe_id: int, user_id: str | None) -> bool:
    """Whether `user_id` (None: the Recipe's Author) is kept from making the Recipe live: it is
    locked, and they aren't the Admin."""
    row = conn.execute(
        "select r.locked_at is not null, a.is_admin from recipes r"
        " join authors a on a.user_id = coalesce(%s::uuid, r.author_id) where r.id = %s",
        (user_id, recipe_id),
    ).fetchone()
    return row is not None and bool(row[0]) and not row[1]


def lock_if_anothers(conn: Conn, recipe_id: int, admin_id: str) -> None:
    """The Admin unpublished `recipe_id`: lock it unless it is the Admin's own."""
    conn.execute(
        "update recipes set locked_at = now() where id = %s and author_id <> %s", (recipe_id, admin_id)
    )


def release(conn: Conn, recipe_id: int) -> bool:
    """Lift the Admin's lock. False if there is no such Recipe."""
    return conn.execute("update recipes set locked_at = null where id = %s", (recipe_id,)).rowcount == 1


def note_admin_change(request: Request, author: AuthorDep) -> JSONResponse | None:
    """A route dependency for routes that change a Recipe's working copy: when the Admin changes
    another Author's, that Author's Recipe page says so until it is published or discarded."""
    recipe_id = request.path_params.get("recipe_id")
    if not author.is_admin or recipe_id is None or not str(recipe_id).isdigit():
        return None
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            conn.execute(
                "update recipes set admin_changed_at = now() where id = %s and author_id <> %s",
                (int(recipe_id), author.user_id),
            )
    except psycopg.Error as exc:
        # Only the note is lost; the change itself goes ahead or fails on its own.
        logger.warning("Admin change on Recipe %s not noted: %s", recipe_id, type(exc).__name__)
    return None
