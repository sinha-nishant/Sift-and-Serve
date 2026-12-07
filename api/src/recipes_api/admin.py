"""The Admin API, `/recipes/api/admin/...` (spec §10).

Every route here needs the Author's `aal2` token: the router's dependency checks it before any
route runs, so a route can't be added without the check.
"""

import logging

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from recipes_api.auth import AuthorDep, require_author
from recipes_api.db import Database
from recipes_api.processing import AINotConfigured, Processing
from recipes_api.recipe_view import admin_recipe
from recipes_api.recipes import get_recipe
from recipes_api.working_copy import PROCESSING, fail_stuck_stages

logger = logging.getLogger("uvicorn.error")

NO_STORE = {"Cache-Control": "no-store"}
# A long recipe is about 5,000 characters.
MAX_PASTE_CHARACTERS = 50_000

admin = APIRouter(dependencies=[Depends(require_author)])


@admin.get("/me")
def me(author: AuthorDep) -> JSONResponse:
    """Who is signed in: the web app's Admin area calls this to confirm the API accepts it."""
    return JSONResponse({"user_id": author.user_id, "email": author.email}, headers=NO_STORE)


class Paste(BaseModel):
    text: str = Field(max_length=MAX_PASTE_CHARACTERS)


def _database_unavailable() -> JSONResponse:
    return JSONResponse({"detail": "Can't reach the database. Try again shortly."}, 503, headers=NO_STORE)


@admin.post("/recipes")
def process_recipe(paste: Paste, request: Request) -> JSONResponse:
    """"Process my recipe" (spec §6 Phase 1): a new draft Recipe from the pasted text, with
    Processing running in the background. Answers at once (202) with the draft's id; the page
    then checks `GET /recipes/<id>` every 5 s."""
    if not paste.text.strip():
        return JSONResponse({"detail": "Paste a recipe first."}, 422)
    processing: Processing = request.app.state.processing
    try:
        recipe_id = processing.start(paste.text)
    except AINotConfigured:
        logger.error("Processing refused: AI_GATEWAY_API_KEY isn't set")
        return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Processing couldn't start: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"id": recipe_id}, 202, headers=NO_STORE)


@admin.get("/recipes/{recipe_id}")
def recipe(recipe_id: int, request: Request) -> JSONResponse:
    """A Recipe, its Processing stage and its Working copy (the draft page's 5 s check). A
    running stage with no update for 60 s is marked failed first (spec §6, stuck stage)."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            fail_stuck_stages(conn, recipe_id)
            view = admin_recipe(conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s unreadable: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    if view is None:
        return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
    return JSONResponse(view, headers=NO_STORE)


@admin.post("/recipes/{recipe_id}/stages/{stage}/retry")
def retry_stage(recipe_id: int, stage: str, request: Request) -> JSONResponse:
    """Retry a failed Publishing stage (spec §6, Failures): it goes back to waiting and runs
    again in the background, keeping the Working copy. Answers 202 at once; the page checks
    `GET /recipes/<id>` again. Only Processing exists so far; the Revisions slice adds
    "beginner" and "expert" here."""
    processing: Processing = request.app.state.processing
    runners = {PROCESSING: processing.retry}
    if stage not in runners:
        return JSONResponse({"detail": "No such stage."}, 404, headers=NO_STORE)
    try:
        if not runners[stage](recipe_id):
            with request.app.state.database.connection() as conn:
                exists = get_recipe(conn, recipe_id) is not None
            if not exists:
                return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
            return JSONResponse(
                {"detail": "Only a stage that failed can be retried."}, 409, headers=NO_STORE
            )
    except AINotConfigured:
        logger.error("Retry refused: AI_GATEWAY_API_KEY isn't set")
        return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Retry of Recipe %s couldn't start: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"id": recipe_id}, 202, headers=NO_STORE)


@admin.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
def unknown_admin_path(path: str) -> JSONResponse:
    # After the check, so unknown admin paths don't reveal what exists. Keep it last.
    return JSONResponse({"detail": "Not Found"}, status_code=404)
