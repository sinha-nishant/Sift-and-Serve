"""The Admin recipe list's routes (spec §6 "Admin recipe list", §7; #57),
`/recipes/api/admin/...`. See recipe_list.py and recipe_states.py.

Like every Admin route, each needs the Author's `aal2` token: the router's dependency checks it.

- `GET  /recipes`: every Recipe that isn't archived, with how many are; `?archived=true` lists
  the archived ones instead.
- `POST /recipes/<id>/unpublish`, `/republish`, `/archive`, `/unarchive`: the state moves. Each
  answers with the Recipe as the list shows it. Republish takes `{"with": "live" | "changes"}`
  when the Recipe has pending changes; without it, it is refused (409, `pending_changes`).

There is no delete.
"""

import logging
from collections.abc import Callable
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from recipes_api.auth import AdminDep, AuthorDep, require_author
from recipes_api.db import Database
from recipes_api.moderation import lock_if_anothers, release
from recipes_api.ownership import refuse_others_recipes
from recipes_api.pending import REWRITING, PublishChanges
from recipes_api.processing import AINotConfigured
from recipes_api.publish import PublishRefused
from recipes_api.rate_limit import count_publishing_run, publishing_refused
from recipes_api.recipe_list import archived_count, list_recipes, listed_recipe
from recipes_api import replies
from recipes_api.recipe_states import (
    Choice,
    StateRefused,
    archive,
    check_republish,
    republish_live,
    unarchive,
    unpublish,
)
from recipes_api.revisions import NotReady
from recipes_api.working_copy import Conn

logger = logging.getLogger("uvicorn.error")

NO_STORE = {"Cache-Control": "no-store"}

recipe_list_admin = APIRouter(
    dependencies=[Depends(require_author), Depends(refuse_others_recipes)], responses=replies.ERRORS
)


def _database_unavailable() -> JSONResponse:
    return JSONResponse({"detail": "Can't reach the database. Try again shortly."}, 503, headers=NO_STORE)


def _listed(conn: Conn, request: Request, recipe_id: int) -> dict[str, Any] | None:
    """The Recipe as the list shows it."""
    publish_changes: PublishChanges = request.app.state.publish_changes
    return listed_recipe(conn, recipe_id, publish_changes.status)


@recipe_list_admin.get("/recipes", response_model=replies.RecipeList)
def recipes(request: Request, author: AuthorDep, archived: bool = False, category: int | None = None) -> JSONResponse:
    """The recipe list, newest first: the archived Recipes with `archived`, else all the
    others, with how many are archived (for the "Archived" filter). With `category`, only the
    Recipes in that Category (the Categories page links here)."""
    publish_changes: PublishChanges = request.app.state.publish_changes
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            mine = None if author.is_admin else author.user_id
            listed = list_recipes(
                conn,
                archived=archived,
                publish_status=publish_changes.status,
                author_id=mine,
                category_id=category,
            )
            count = archived_count(conn, mine)
    except psycopg.Error as exc:
        logger.warning("Recipe list unreadable: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"recipes": listed, "archived": count}, headers=NO_STORE)


PUBLISHING = "The changes are being published: wait for that to finish."


def _publishing(request: Request, recipe_id: int) -> JSONResponse | None:
    """The 409 for a move while "Publish changes" (or a Republish with the changes) is still
    rewriting in the background: its Publish would then go live, or fail, against a state the
    Author has since changed. None otherwise."""
    publish_changes: PublishChanges = request.app.state.publish_changes
    if (publish_changes.status(recipe_id) or {}).get("state") == REWRITING:
        return JSONResponse({"detail": PUBLISHING}, 409, headers=NO_STORE)
    return None


def _move(
    request: Request, recipe_id: int, name: str, move: Callable[[Conn], None], *, forget: bool = False
) -> JSONResponse:
    """Make the move and answer with the Recipe as the list shows it. With `forget`, what
    "Publish changes" said about the Recipe goes too, once moved: it was about changes put away."""
    if (busy := _publishing(request, recipe_id)) is not None:
        return busy
    database: Database = request.app.state.database
    publish_changes: PublishChanges = request.app.state.publish_changes
    try:
        with database.connection() as conn:
            try:
                with conn.transaction():
                    move(conn)
            except StateRefused as exc:
                return JSONResponse({"detail": exc.detail, **exc.extra}, exc.status, headers=NO_STORE)
            if forget:
                publish_changes.forget(recipe_id)
            listed = _listed(conn, request, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s not moved (%s): %s", recipe_id, name, type(exc).__name__)
        return _database_unavailable()
    logger.info("Recipe %s: %s", recipe_id, name)
    return JSONResponse({"recipe": listed}, headers=NO_STORE)


@recipe_list_admin.post("/recipes/{recipe_id}/unpublish", response_model=replies.MovedRecipe)
def unpublish_recipe(recipe_id: int, request: Request, author: AuthorDep) -> JSONResponse:
    """Unpublish (spec §7): Readers get a 404; everything is kept. The Admin's Unpublish of
    another Author's Recipe locks it until the Admin releases it (spec §17)."""

    def move(conn: Conn) -> None:
        unpublish(conn, recipe_id)
        if author.is_admin:
            lock_if_anothers(conn, recipe_id, author.user_id)

    return _move(request, recipe_id, "unpublished", move)


@recipe_list_admin.post("/recipes/{recipe_id}/release", response_model=replies.MovedRecipe)
def release_recipe(recipe_id: int, request: Request, _admin: AdminDep) -> JSONResponse:
    """Lift the Admin's lock (spec §17): its Author can make it live again."""

    def move(conn: Conn) -> None:
        if not release(conn, recipe_id):
            raise StateRefused(404, "No such recipe.")

    return _move(request, recipe_id, "released", move)


@recipe_list_admin.post("/recipes/{recipe_id}/archive", response_model=replies.MovedRecipe)
def archive_recipe(recipe_id: int, request: Request) -> JSONResponse:
    """Archive (spec §7): a draft or unpublished Recipe is put away, whole."""
    return _move(request, recipe_id, "archived", lambda conn: archive(conn, recipe_id), forget=True)


@recipe_list_admin.post("/recipes/{recipe_id}/unarchive", response_model=replies.MovedRecipe)
def unarchive_recipe(recipe_id: int, request: Request) -> JSONResponse:
    """Unarchive (spec §7): always back to draft, keeping its slug, Milestones and photos."""
    return _move(request, recipe_id, "unarchived", lambda conn: unarchive(conn, recipe_id), forget=True)


class RepublishChoice(BaseModel):
    # Needed only when the Recipe has pending changes: what was last live, or the changes.
    with_: Choice | None = Field(default=None, alias="with")


@recipe_list_admin.post(
    "/recipes/{recipe_id}/republish",
    response_model=replies.MovedRecipe,
    responses={202: {"model": replies.MovedRecipe}},
)
def republish_recipe(
    recipe_id: int, request: Request, author: AuthorDep, body: RepublishChoice | None = None
) -> JSONResponse:
    """Republish (spec §7): what was last live comes back in one click, saving no Milestone and
    keeping its place in "newest first". With pending changes, the Author first chooses ("This
    Recipe has pending changes"): the last live version, or the changes, which are published as
    "Publish changes" does (stale Revisions rewritten first, in the background: then 202)."""
    if (busy := _publishing(request, recipe_id)) is not None:
        return busy
    choice = None if body is None else body.with_
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            try:
                with conn.transaction():
                    chosen = check_republish(conn, recipe_id, choice, by=author.user_id)
                    if chosen == "live":
                        republish_live(conn, recipe_id)
            except StateRefused as exc:
                return JSONResponse({"detail": exc.detail, **exc.extra}, exc.status, headers=NO_STORE)
        if chosen == "changes":
            return _republish_changes(request, recipe_id, author.user_id)
        with database.connection() as conn:
            listed = _listed(conn, request, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s not republished: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    request.app.state.announcements.published(recipe_id, author.user_id)
    logger.info("Recipe %s republished as last live", recipe_id)
    return JSONResponse({"recipe": listed}, headers=NO_STORE)


def _republish_changes(request: Request, recipe_id: int, by: str) -> JSONResponse:
    """Publish an unpublished Recipe's pending changes (pending.py's "Publish changes"). Past the
    Author's 10 publishing runs an hour, refused (429) before it runs (spec §12)."""
    if (refused := publishing_refused(request, by)) is not None:
        return refused
    publish_changes: PublishChanges = request.app.state.publish_changes
    try:
        published = publish_changes.request(recipe_id, republish=True, by=by)
    except PublishRefused as exc:
        return JSONResponse({"detail": exc.detail, "reasons": exc.reasons}, exc.status, headers=NO_STORE)
    except NotReady:
        return JSONResponse(
            {"detail": "Processing hasn't finished, so there are no steps to rewrite yet."}, 409, headers=NO_STORE
        )
    except AINotConfigured:
        logger.error("Republish refused: OPENROUTER_KEY isn't set")
        return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
    count_publishing_run(request, by)
    try:
        with request.app.state.database.connection() as conn:
            listed = _listed(conn, request, recipe_id)
    except psycopg.Error as exc:
        # It went live (or is rewriting) already: say so, without the listing.
        logger.warning("Recipe %s republished, listing unreadable: %s", recipe_id, type(exc).__name__)
        listed = None
    if published is None:
        return JSONResponse({"recipe": listed}, 202, headers=NO_STORE)
    logger.info("Recipe %s republished with its changes, Milestone %s", recipe_id, published.milestone)
    return JSONResponse({"recipe": listed}, headers=NO_STORE)
