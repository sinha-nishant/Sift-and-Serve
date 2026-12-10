"""The Admin API's photo routes (spec §9; #52), `/recipes/api/admin/...`. See photos.py.

Like every Admin route, each needs the Author's `aal2` token: the router's dependency checks it
before the route runs, and so before an upload's body is read.

- `PUT  /recipes/<id>/photo?x=&y=&size=`: the photo's bytes as the request body, and the square
  to keep (optional; see `Crop`). Answers with both URLs.
- `GET  /recipes/<id>/photo`: the Working copy's photo (or the live one), as URLs.
- `GET  /storage`: Storage used, the 1 GB limit, and whether to warn (80%).

The upload route is `async` so it can check Content-Length and stream the body with a cap;
everything that blocks (the database, Pillow, Storage) runs in the thread pool.
"""

import logging
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from recipes_api import replies
from recipes_api.auth import AdminDep, require_author
from recipes_api.db import Database
from recipes_api.moderation import note_admin_change
from recipes_api.ownership import refuse_others_recipes
from recipes_api.photos import (
    MAX_UPLOAD_BYTES,
    NOT_A_PHOTO,
    TOO_LARGE,
    NoWorkingCopy,
    PhotoRejected,
    PhotoStore,
    StorageUnavailable,
    live_photo,
    make_webps,
    parse_crop,
    new_names,
    photo_urls,
    set_photo,
    storage_report,
    storage_used,
    working_copy_photo,
)
from recipes_api.recipe_states import refuse_archived

logger = logging.getLogger("uvicorn.error")

NO_STORE = {"Cache-Control": "no-store"}
NO_SUCH_RECIPE = "No such recipe."
NOT_EDITABLE = "This Recipe has no changes in progress to add a photo to."

# The Author check first; then no new photo on an archived Recipe (#81).
photo_admin = APIRouter(
    dependencies=[Depends(require_author), Depends(refuse_others_recipes), Depends(refuse_archived)],
    responses=replies.ERRORS,
)


def _answer(detail: str, status: int) -> JSONResponse:
    return JSONResponse({"detail": detail}, status, headers=NO_STORE)


def _database_unavailable() -> JSONResponse:
    return _answer("Can't reach the database. Try again shortly.", 503)


def _recipe_exists(database: Database, recipe_id: int) -> bool:
    with database.connection() as conn:
        return conn.execute("select 1 from recipes where id = %s", (recipe_id,)).fetchone() is not None


def _check_editable(database: Database, recipe_id: int) -> None:
    with database.connection() as conn:
        working_copy_photo(conn, recipe_id)


def _save(database: Database, recipe_id: int, large: str, small: str) -> None:
    with database.connection() as conn:
        set_photo(conn, recipe_id, large, small)


def _current(database: Database, recipe_id: int) -> dict[str, str] | None:
    with database.connection() as conn:
        try:
            return working_copy_photo(conn, recipe_id)
        except NoWorkingCopy:
            return live_photo(conn, recipe_id)


def _used(database: Database) -> int:
    with database.connection() as conn:
        return storage_used(conn)


async def _not_editable(database: Database, recipe_id: int) -> JSONResponse:
    if await run_in_threadpool(_recipe_exists, database, recipe_id):
        return _answer(NOT_EDITABLE, 409)
    return _answer(NO_SUCH_RECIPE, 404)


@photo_admin.put(
    "/recipes/{recipe_id}/photo", dependencies=[Depends(note_admin_change)], response_model=replies.RecipePhoto
)
async def upload_photo(recipe_id: int, request: Request) -> JSONResponse:
    """Photo & publish (spec §9): the Working copy's photo, replaced by this upload (the old
    files stay, for Milestones). The body is the file itself; `x`, `y` and `size` say which
    square to keep."""
    length = request.headers.get("content-length")
    if length is None or not length.isdigit():
        return _answer("Send the photo with its size (Content-Length).", 411)
    if int(length) > MAX_UPLOAD_BYTES:
        # Refused before a byte of the body is read.
        return _answer(TOO_LARGE, 413)
    if int(length) == 0:
        return _answer(NOT_A_PHOTO, 422)
    try:
        # Checked before the body is read; whether it fits needs the photo's size, later.
        crop = parse_crop(request.query_params)
    except PhotoRejected as rejected:
        return _answer(rejected.detail, 422)

    database: Database = request.app.state.database
    store: PhotoStore = request.app.state.photo_store
    try:
        await run_in_threadpool(_check_editable, database, recipe_id)
    except NoWorkingCopy:
        return await _not_editable(database, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Photo upload: database unreachable: %s", type(exc).__name__)
        return _database_unavailable()

    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD_BYTES:
            # Content-Length said otherwise; don't keep reading.
            return _answer(TOO_LARGE, 413)

    try:
        webps = await run_in_threadpool(make_webps, bytes(body), crop)
    except PhotoRejected as rejected:
        return _answer(rejected.detail, 422)
    del body

    large, small = new_names()
    try:
        await run_in_threadpool(store.put, large, webps.large)
        await run_in_threadpool(store.put, small, webps.small)
    except StorageUnavailable:
        return _answer("Couldn't save the photo. Try again shortly.", 503)

    try:
        await run_in_threadpool(_save, database, recipe_id, large, small)
    except NoWorkingCopy:
        # Published from another device while this uploaded.
        logger.warning("Photo files %s and %s stored but unused (no Working copy)", large, small)
        return await _not_editable(database, recipe_id)
    except psycopg.Error as exc:
        logger.warning(
            "Photo files %s and %s stored but unused: database unreachable: %s", large, small, type(exc).__name__
        )
        return _database_unavailable()
    return JSONResponse(
        {"photo": photo_urls(store, {"large": large, "small": small})}, headers=NO_STORE
    )


@photo_admin.get("/recipes/{recipe_id}/photo", response_model=replies.RecipePhoto)
def recipe_photo(recipe_id: int, request: Request) -> JSONResponse:
    """The Recipe's photo as the Photo & publish step shows it: its Working copy's, or else
    its live one. `photo` is null when there is none."""
    database: Database = request.app.state.database
    store: PhotoStore = request.app.state.photo_store
    try:
        if not _recipe_exists(database, recipe_id):
            return _answer(NO_SUCH_RECIPE, 404)
        names = _current(database, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Photo: database unreachable: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"photo": photo_urls(store, names)}, headers=NO_STORE)


@photo_admin.get("/storage", response_model=replies.StorageUsed)
def storage(request: Request, _admin: AdminDep) -> JSONResponse:
    """Storage used by photos, against the free plan's 1 GB; `warn` from 80% (spec §9). The
    whole site's, so the Admin's only (spec §17)."""
    database: Database = request.app.state.database
    try:
        report: dict[str, Any] = storage_report(_used(database))
    except psycopg.Error as exc:
        logger.warning("Storage used: database unreachable: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse(report, headers=NO_STORE)
