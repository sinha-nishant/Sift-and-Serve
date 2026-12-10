"""The Kitchen API, `/recipes/api/admin/...` (spec §10, §17).

Every route here needs an Author's token (the Admin's at `aal2`), and refuses another Author's
Recipe: the router's dependencies check both before any route runs, so a route can't be added
without the checks.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from recipes_api.allowance import AllowanceUsed, allowance_view, use_a_run
from recipes_api.auth import AdminDep, AuthorDep, require_author
from recipes_api.categories import CategoryError, list_categories, rename_category
from recipes_api.db import Database
from recipes_api.milestones import list_milestones, milestone_view, restore_milestone
from recipes_api.moderation import note_admin_change
from recipes_api.ownership import refuse_others_recipes
from recipes_api.pending import (
    REWRITING,
    EditRefused,
    PublishChanges,
    discard,
    has_working_copy,
    start_editing,
)
from recipes_api.processing import AINotConfigured, Processing
from recipes_api.publish import PublishRefused
from recipes_api.rate_limit import count_publishing_run, publishing_refused
from recipes_api.recipe_states import refuse_archived
from recipes_api.recipe_view import SCALE_NAMES, admin_recipe, pan_options
from recipes_api.recipes import get_recipe
from recipes_api.replies import (
    ERRORS,
    Allowance,
    CategoryList,
    Draft,
    Editable,
    Me,
    Milestone,
    MilestoneList,
    RecipeId,
    RenamedCategory,
)
from recipes_api.review import ReviewError, apply_edit
from recipes_api.revision_store import MAX_NOTE_CHARACTERS, edit_note, remove_note
from recipes_api.revisions import BEGINNER, EXPERT, LEVEL_NAMES, MustFixRemains, NotReady, Revisions
from recipes_api.scales import OverrideInput, UnknownPan, load_overrides, set_overrides
from recipes_api.scaling import Pan
from recipes_api.working_copy import (
    PROCESSING,
    Conn,
    WEIGHT_LOOKUPS,
    fail_stuck_stages,
    has_content,
    load_parsed,
)

logger = logging.getLogger("uvicorn.error")

NO_STORE = {"Cache-Control": "no-store"}
# A long recipe is about 5,000 characters.
MAX_PASTE_CHARACTERS = 50_000
PICK_A_PAN = "Pick a pan from the list."

# The Author check first; then no change to an archived Recipe (#81).
admin = APIRouter(
    dependencies=[Depends(require_author), Depends(refuse_others_recipes), Depends(refuse_archived)],
    responses=ERRORS,
)


@admin.get("/me", response_model=Me)
def me(author: AuthorDep) -> JSONResponse:
    """Who is signed in: the Kitchen calls this to confirm the API accepts it, and to know
    whether to show the Admin's pages."""
    return JSONResponse(
        {"user_id": author.user_id, "email": author.email, "byline": author.byline, "is_admin": author.is_admin},
        headers=NO_STORE,
    )


class Paste(BaseModel):
    # No max_length here: pydantic would refuse with FastAPI's list of errors, which the page
    # can't show. `_refuse_paste` answers an over-long paste in words.
    text: str


def _refuse_paste(text: str) -> JSONResponse | None:
    """Why a pasted recipe can't be processed, as the page shows it; None when it can."""
    if not text.strip():
        return JSONResponse({"detail": "Paste a recipe first."}, 422)
    if len(text) > MAX_PASTE_CHARACTERS:
        return JSONResponse(
            {"detail": f"That's too long to be one recipe: keep it under {MAX_PASTE_CHARACTERS:,} characters."},
            422,
            headers=NO_STORE,
        )
    return None


def _database_unavailable() -> JSONResponse:
    return JSONResponse({"detail": "Can't reach the database. Try again shortly."}, 503, headers=NO_STORE)


def _view(request: Request, conn: Any, recipe_id: int) -> dict[str, Any] | None:
    """The Recipe as the draft page shows it (`recipe_view.admin_recipe`), with where "Publish
    changes" stands: null, or rewriting stale Revisions first, or needing attention, with why."""
    view = admin_recipe(conn, recipe_id)
    if view is not None:
        publish_changes: PublishChanges = request.app.state.publish_changes
        view["publish_changes"] = publish_changes.status(recipe_id)
    return view


def _allowance_used(exc: AllowanceUsed) -> JSONResponse:
    seconds = max(1, int((exc.resets_at - datetime.now(UTC)).total_seconds()))
    headers = {**NO_STORE, "Retry-After": str(seconds)}
    return JSONResponse({"detail": exc.detail, "resets_at": exc.resets_at.isoformat()}, 429, headers=headers)


@admin.get("/allowance", response_model=Allowance)
def allowance(request: Request, author: AuthorDep) -> JSONResponse:
    """"Processing runs this month: x of 20" (spec §17); `allowance` is null for the Admin."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            view = allowance_view(conn, author)
    except psycopg.Error as exc:
        logger.warning("Allowance unreadable: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse(view, headers=NO_STORE)


@admin.post("/recipes", response_model=RecipeId, status_code=202)
def process_recipe(paste: Paste, request: Request, author: AuthorDep) -> JSONResponse:
    """"Process my recipe" (spec §6 Phase 1): a new draft Recipe from the pasted text, with
    Processing running in the background. Answers at once (202) with the draft's id; the page
    then checks `GET /recipes/<id>` every 5 s."""
    if (refused := _refuse_paste(paste.text)) is not None:
        return refused
    processing: Processing = request.app.state.processing
    try:
        recipe_id = processing.start(
            paste.text, author.user_id, then=lambda conn, recipe_id: use_a_run(conn, author, recipe_id)
        )
    except AllowanceUsed as exc:
        return _allowance_used(exc)
    except AINotConfigured:
        logger.error("Processing refused: OPENROUTER_KEY isn't set")
        return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Processing couldn't start: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"id": recipe_id}, 202, headers=NO_STORE)


@admin.get("/recipes/{recipe_id}", response_model=Draft)
def recipe(recipe_id: int, request: Request) -> JSONResponse:
    """A Recipe, its Processing stage and its Working copy (the draft page's 5 s check). A
    running stage with no update for 60 s is marked failed first (spec §6, stuck stage)."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            fail_stuck_stages(conn, recipe_id)
            view = _view(request, conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s unreadable: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    if view is None:
        return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
    return JSONResponse(view, headers=NO_STORE)


@admin.post(
    "/recipes/{recipe_id}/stages/{stage}/retry",
    dependencies=[Depends(note_admin_change)],
    response_model=RecipeId,
    status_code=202,
)
def retry_stage(recipe_id: int, stage: str, request: Request, author: AuthorDep) -> JSONResponse:
    """Retry a failed Publishing stage (spec §6, Failures): it goes back to waiting and runs
    again in the background, keeping the Working copy. Answers 202 at once; the page checks
    `GET /recipes/<id>` again. A failed Revision is retried on its own ("Retry Beginner",
    "Retry Expert"): the other one is kept. Like a Rewrite, it is refused (409, nothing queued)
    while a Must fix remains (#80). A Processing retry counts toward the Processing allowance
    (spec §17)."""
    processing: Processing = request.app.state.processing
    revisions: Revisions = request.app.state.revisions
    runners: dict[str, Callable[[int], bool]] = {
        PROCESSING: lambda recipe_id: processing.retry(
            recipe_id, before=lambda conn, rid: use_a_run(conn, author, rid)
        ),
        WEIGHT_LOOKUPS: processing.retry_lookups,
        BEGINNER: lambda recipe_id: revisions.retry(recipe_id, BEGINNER),
        EXPERT: lambda recipe_id: revisions.retry(recipe_id, EXPERT),
    }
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
    except NotReady:
        with request.app.state.database.connection() as conn:
            if get_recipe(conn, recipe_id) is None:
                return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
        return JSONResponse(
            {"detail": "Processing hasn't finished, so there are no steps to rewrite yet."}, 409, headers=NO_STORE
        )
    except MustFixRemains:
        return _fix_must_fix_first()
    except AllowanceUsed as exc:
        return _allowance_used(exc)
    except AINotConfigured:
        logger.error("Retry refused: OPENROUTER_KEY isn't set")
        return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Retry of Recipe %s couldn't start: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    request.app.state.publish_changes.clear_attention(recipe_id)
    return JSONResponse({"id": recipe_id}, 202, headers=NO_STORE)


def _fix_must_fix_first() -> JSONResponse:
    return JSONResponse({"detail": "Fix the items marked “Must fix” first."}, 409, headers=NO_STORE)


@admin.post(
    "/recipes/{recipe_id}/revisions", dependencies=[Depends(note_admin_change)], response_model=RecipeId, status_code=202
)
def write_revisions(recipe_id: int, request: Request) -> JSONResponse:
    """Phase 2, from Review (spec §6): the Beginner and Expert Revisions are written in the
    background, in parallel, from the Hobbyist Method as it is now. Answers 202 at once; the
    page checks `GET /recipes/<id>` every 5 s. Also writes them again (both) once they have
    finished."""
    revisions: Revisions = request.app.state.revisions
    try:
        with request.app.state.database.connection() as conn:
            if get_recipe(conn, recipe_id) is None:
                return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
        if not revisions.start(recipe_id):
            return JSONResponse(
                {"detail": "The Beginner and Expert versions are already being written."}, 409, headers=NO_STORE
            )
    except NotReady:
        return JSONResponse(
            {"detail": "Processing hasn't finished, so there are no steps to rewrite yet."}, 409, headers=NO_STORE
        )
    except MustFixRemains:
        return _fix_must_fix_first()
    except AINotConfigured:
        logger.error("Revisions refused: OPENROUTER_KEY isn't set")
        return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Revisions of Recipe %s couldn't start: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    request.app.state.publish_changes.clear_attention(recipe_id)
    return JSONResponse({"id": recipe_id}, 202, headers=NO_STORE)


class RewriteRequest(BaseModel):
    instruction: str = Field(default="", max_length=MAX_NOTE_CHARACTERS)


@admin.post(
    "/recipes/{recipe_id}/revisions/{level}",
    dependencies=[Depends(note_admin_change)],
    response_model=RecipeId,
    status_code=202,
)
def rewrite_revision(recipe_id: int, level: str, body: RewriteRequest, request: Request) -> JSONResponse:
    """"Rewrite" on Beginner or Expert (spec §6 Review): only that level's stage runs again, in
    the background, with its checks. A non-blank instruction is saved as a Revision note for the
    level, and sent with this rewrite and every later one. Refused (409, nothing queued or saved)
    while a Must fix remains, as writing both is. Answers 202 at once; the page checks
    `GET /recipes/<id>` every 5 s."""
    if level not in (BEGINNER, EXPERT):
        return JSONResponse({"detail": "No such version."}, 404, headers=NO_STORE)
    revisions: Revisions = request.app.state.revisions
    try:
        with request.app.state.database.connection() as conn:
            if get_recipe(conn, recipe_id) is None:
                return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
        if not revisions.rewrite(recipe_id, level, body.instruction):
            return JSONResponse(
                {"detail": f"The {LEVEL_NAMES[level]} version is already being written."}, 409, headers=NO_STORE
            )
    except NotReady:
        return JSONResponse(
            {"detail": "Processing hasn't finished, so there are no steps to rewrite yet."}, 409, headers=NO_STORE
        )
    except MustFixRemains:
        return _fix_must_fix_first()
    except AINotConfigured:
        logger.error("Rewrite refused: OPENROUTER_KEY isn't set")
        return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Rewrite of Recipe %s couldn't start: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    request.app.state.publish_changes.clear_attention(recipe_id)
    return JSONResponse({"id": recipe_id}, 202, headers=NO_STORE)


class NoteText(BaseModel):
    text: str = Field(max_length=MAX_NOTE_CHARACTERS)


def _change_note(recipe_id: int, request: Request, change: Callable[[Any], bool]) -> JSONResponse:
    """Edit or remove one Revision note, answering with the Recipe as `GET /recipes/<id>`
    shows it."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            if not change(conn):
                return JSONResponse({"detail": "No such note."}, 404, headers=NO_STORE)
            view = _view(request, conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s note not changed: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    return JSONResponse(view, headers=NO_STORE)


@admin.put(
    "/recipes/{recipe_id}/revision-notes/{note_id}", dependencies=[Depends(note_admin_change)], response_model=Draft
)
def edit_revision_note(recipe_id: int, note_id: int, body: NoteText, request: Request) -> JSONResponse:
    """Edit a Revision note (spec §6 Review); the next rewrite of its level sends the new text."""
    if not body.text.strip():
        return JSONResponse({"detail": "Write the note, or remove it."}, 422, headers=NO_STORE)
    return _change_note(recipe_id, request, lambda conn: edit_note(conn, recipe_id, note_id, body.text))


@admin.delete(
    "/recipes/{recipe_id}/revision-notes/{note_id}", dependencies=[Depends(note_admin_change)], response_model=Draft
)
def remove_revision_note(recipe_id: int, note_id: int, request: Request) -> JSONResponse:
    """Remove a Revision note; later rewrites of its level no longer send it."""
    return _change_note(recipe_id, request, lambda conn: remove_note(conn, recipe_id, note_id))


class PanChoice(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    size: str = Field(default="", max_length=40)
    count: Literal[1, 2] = 1


class BakeTime(BaseModel):
    min: float = Field(gt=0, le=24 * 60)
    max: float = Field(gt=0, le=24 * 60)

    @model_validator(mode="after")
    def _ordered(self) -> "BakeTime":
        if self.max < self.min:
            raise ValueError("The longest bake time can't be shorter than the shortest.")
        return self


class ScaleOverrides(BaseModel):
    """The Author's overrides for one scale; a missing or null one isn't overridden."""

    pan: PanChoice | None = None
    bake_time: BakeTime | None = None
    # °F.
    oven_temperature: float | None = Field(default=None, ge=150, le=600)


@admin.put(
    "/recipes/{recipe_id}/scales/{scale}", dependencies=[Depends(note_admin_change)], response_model=Draft
)
def override_scale(
    recipe_id: int, scale: Literal["half", "double"], body: ScaleOverrides, request: Request
) -> JSONResponse:
    """The Scales step: save the Author's overrides for ½× or 2× (spec §6), recompute the
    scales, and answer with the Recipe as `GET /recipes/<id>` does."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            parsed = load_parsed(conn, recipe_id)
            if parsed is None:
                return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
            if not has_content(parsed):
                return JSONResponse({"detail": "Process the recipe first."}, 409, headers=NO_STORE)
            pan = None
            if body.pan is not None:
                if parsed["base_pan"]["equipment_id"] == "none":
                    return JSONResponse({"detail": "This recipe has no pan."}, 422, headers=NO_STORE)
                options = pan_options(parsed, load_overrides(conn, recipe_id).values())
                if {"name": body.pan.name, "size": body.pan.size} not in options:
                    return JSONResponse({"detail": PICK_A_PAN}, 422, headers=NO_STORE)
                pan = Pan(body.pan.name, body.pan.size, count=body.pan.count)
            overrides = OverrideInput(
                pan=pan,
                bake_time=None
                if body.bake_time is None
                else (body.bake_time.min, body.bake_time.max),
                oven_temperature=body.oven_temperature,
            )
            set_overrides(conn, recipe_id, SCALE_NAMES[scale], overrides)
            view = _view(request, conn, recipe_id)
    except UnknownPan:
        return JSONResponse({"detail": PICK_A_PAN}, 422, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Recipe %s overrides not saved: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    return JSONResponse(view, headers=NO_STORE)


@admin.post(
    "/recipes/{recipe_id}/edits", dependencies=[Depends(note_admin_change)], response_model=Draft
)
def edit_recipe(recipe_id: int, edit: dict[str, Any], request: Request) -> JSONResponse:
    """One Review edit to the Working copy (spec §6 "Review: what the Author can edit"),
    named by `op`; see `review.apply_edit`. Answers with the Recipe as `GET /recipes/<id>`
    shows it, so the page shows the saved edit, the rerun checks and the new version. The last
    save wins: there is no merging."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            try:
                with conn.transaction():
                    apply_edit(conn, recipe_id, edit)
            except ReviewError as exc:
                return JSONResponse({"detail": exc.detail, **exc.extra}, exc.status, headers=NO_STORE)
            except (psycopg.errors.IntegrityError, psycopg.errors.DataError) as exc:
                # The edit rules (`edits.py`) should have refused it first: a rule is missing there.
                logger.error("Recipe %s edit refused by the database: %s", recipe_id, type(exc).__name__)
                return JSONResponse({"detail": "That edit doesn't fit the recipe."}, 422, headers=NO_STORE)
            view = _view(request, conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s edit failed: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    if view is None:
        return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
    return JSONResponse(view, headers=NO_STORE)


@admin.post("/recipes/{recipe_id}/publish", response_model=Draft, responses={202: {"model": Draft}})
def publish_recipe(recipe_id: int, request: Request, author: AuthorDep) -> JSONResponse:
    """Photo & publish (spec §6), and "Publish changes" (spec §7): make a reviewed draft, or a
    published Recipe's pending changes, live. Refused (409, with `reasons`) while a Must fix
    remains or a Revision isn't written, is being written, fails its checks or is stale.
    Answers with the Recipe as `GET /recipes/<id>` shows it, plus where Readers find it.

    Pending changes whose Revisions are stale (or not written, or whose last run failed) are
    rewritten first: then it answers 202 at once, with `publish_changes` "rewriting", and
    publishes in the background when the rewrites pass their checks; if they don't, nothing
    goes live and `publish_changes` says "needs_attention". Past 10 runs an hour for this
    Author, refused (429) before it runs (spec §12)."""
    if (refused := publishing_refused(request, author.user_id)) is not None:
        return refused
    database: Database = request.app.state.database
    publish_changes: PublishChanges = request.app.state.publish_changes
    try:
        try:
            published = publish_changes.request(recipe_id, by=author.user_id)
        except PublishRefused as exc:
            return JSONResponse({"detail": exc.detail, "reasons": exc.reasons}, exc.status, headers=NO_STORE)
        except NotReady:
            return JSONResponse(
                {"detail": "Processing hasn't finished, so there are no steps to rewrite yet."}, 409, headers=NO_STORE
            )
        except MustFixRemains:
            return _fix_must_fix_first()
        except AINotConfigured:
            logger.error("Publish changes refused: OPENROUTER_KEY isn't set")
            return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
        count_publishing_run(request, author.user_id)
        with database.connection() as conn:
            view = _view(request, conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s not published: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    if published is None:
        return JSONResponse(view, 202, headers=NO_STORE)
    logger.info("Recipe %s published as %s, Milestone %s", recipe_id, published.slug, published.milestone)
    return JSONResponse(view, headers=NO_STORE)


def _edit_refused(exc: EditRefused) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, exc.status, headers=NO_STORE)


@admin.post("/recipes/{recipe_id}/edit", response_model=Draft)
def edit_live_recipe(recipe_id: int, request: Request) -> JSONResponse:
    """"Edit" (spec §7): a published or unpublished Recipe's live content is copied into a
    Working copy, its pending changes, for Review. Readers keep seeing the live Recipe. Pending
    changes already under way (or a draft) are kept as they are. Answers with the Recipe as
    `GET /recipes/<id>` shows it."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            try:
                with conn.transaction():
                    start_editing(conn, recipe_id)
            except EditRefused as exc:
                return _edit_refused(exc)
            view = _view(request, conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s not opened for editing: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    return JSONResponse(view, headers=NO_STORE)


@admin.get("/categories", response_model=CategoryList)
def categories(request: Request, _admin: AdminDep) -> JSONResponse:
    """The Categories list (spec §10): every Category, A to Z. There is no delete. The Admin's
    only (spec §17), like renaming one."""
    try:
        with request.app.state.database.connection() as conn:
            listed = list_categories(conn)
    except psycopg.Error as exc:
        logger.warning("Categories unreadable: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"categories": listed}, headers=NO_STORE)


class CategoryName(BaseModel):
    # categories.py says what's too long, in words the page shows.
    name: str


@admin.put("/categories/{category_id}", response_model=RenamedCategory)
def rename_a_category(category_id: int, body: CategoryName, request: Request, _admin: AdminDep) -> JSONResponse:
    """Rename a Category (the Admin only, spec §17). Everything holds it by id, so the new name shows everywhere,
    Milestones included."""
    try:
        with request.app.state.database.connection() as conn:
            try:
                with conn.transaction():
                    category = rename_category(conn, category_id, body.name)
            except CategoryError as exc:
                return JSONResponse({"detail": exc.detail}, exc.status, headers=NO_STORE)
            except psycopg.errors.UniqueViolation:
                # Another device took the name between the check and the update.
                return JSONResponse(
                    {"detail": "There's already a Category with that name."}, 409, headers=NO_STORE
                )
    except psycopg.Error as exc:
        logger.warning("Category %s not renamed: %s", category_id, type(exc).__name__)
        return _database_unavailable()
    logger.info("Category %s renamed", category_id)
    return JSONResponse({"category": category}, headers=NO_STORE)


@admin.get("/slugs/{slug}", response_model=Editable)
def may_edit(slug: str, request: Request) -> JSONResponse:
    """Whether the recipe page shows its signed-in Reader "Edit": yes for the Recipe's Author and
    the Admin. Another Author's Recipe is 404 (refuse_others_recipes), like a missing one."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            row = conn.execute("select 1 from recipes where slug = %s", (slug,)).fetchone()
    except psycopg.Error as exc:
        logger.warning("Recipe %s not checked for editing: %s", slug, type(exc).__name__)
        return _database_unavailable()
    if row is None:
        return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
    return JSONResponse({"editable": True}, headers=NO_STORE)


@admin.post("/slugs/{slug}/edit", response_model=RecipeId)
def edit_recipe_at(slug: str, request: Request) -> JSONResponse:
    """The recipe page's "Edit" (spec §8), which knows the Recipe by its slug: as `POST
    /recipes/<id>/edit`, answering with the Recipe's id for the draft page."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            row = conn.execute("select id from recipes where slug = %s", (slug,)).fetchone()
            if row is None:
                return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
            try:
                with conn.transaction():
                    start_editing(conn, row[0])
            except EditRefused as exc:
                return _edit_refused(exc)
    except psycopg.Error as exc:
        logger.warning("Recipe %s not opened for editing: %s", slug, type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"id": row[0]}, headers=NO_STORE)


@admin.post("/recipes/{recipe_id}/discard", response_model=Draft)
def discard_changes(recipe_id: int, request: Request) -> JSONResponse:
    """"Discard changes" (spec §7): a published or unpublished Recipe's pending changes are
    dropped, and the live Recipe is untouched. Answers with the Recipe as `GET /recipes/<id>`
    shows it."""
    database: Database = request.app.state.database
    publish_changes: PublishChanges = request.app.state.publish_changes
    try:
        with database.connection() as conn:
            try:
                with conn.transaction():
                    discard(conn, recipe_id)
            except EditRefused as exc:
                return _edit_refused(exc)
            publish_changes.forget(recipe_id)
            view = _view(request, conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s changes not discarded: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    return JSONResponse(view, headers=NO_STORE)


@admin.post(
    "/recipes/{recipe_id}/paste", dependencies=[Depends(note_admin_change)], response_model=RecipeId, status_code=202
)
def paste_again(recipe_id: int, paste: Paste, request: Request, author: AuthorDep) -> JSONResponse:
    """"Paste" (spec §7 Editing): start the Recipe's Working copy over from new text, which
    Processing runs on again in the background (a published Recipe's pending changes are made
    first, if it has none). Readers keep seeing the live Recipe. Answers 202 at once; the page
    checks `GET /recipes/<id>` every 5 s."""
    if (refused := _refuse_paste(paste.text)) is not None:
        return refused
    database: Database = request.app.state.database
    processing: Processing = request.app.state.processing
    try:
        # One transaction: a refused Paste leaves no pending changes behind.
        def before(conn: Conn) -> None:
            use_a_run(conn, author, recipe_id)
            start_editing(conn, recipe_id)

        if not processing.reprocess(recipe_id, paste.text, before=before):
            return JSONResponse(
                {"detail": "Wait for the steps still running to finish, then paste again."}, 409, headers=NO_STORE
            )
    except AllowanceUsed as exc:
        return _allowance_used(exc)
    except EditRefused as exc:
        return _edit_refused(exc)
    except LookupError:
        return JSONResponse({"detail": "This Recipe has nothing to paste over."}, 409, headers=NO_STORE)
    except AINotConfigured:
        logger.error("Paste refused: OPENROUTER_KEY isn't set")
        return JSONResponse({"detail": "The AI service isn't configured on the server."}, 503, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Recipe %s not processed again: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    request.app.state.publish_changes.forget(recipe_id)
    return JSONResponse({"id": recipe_id}, 202, headers=NO_STORE)


# ---------- Milestones (spec §7) ----------

UNREADABLE_MILESTONE = "This Milestone was saved in a shape this version of the app can't read."



@admin.get("/recipes/{recipe_id}/milestones", response_model=MilestoneList)
def milestones(recipe_id: int, request: Request) -> JSONResponse:
    """A Recipe's Milestones, newest first, with number and date; and whether it has pending
    changes, which a restore would replace."""
    try:
        with request.app.state.database.connection() as conn:
            recipe = get_recipe(conn, recipe_id)
            if recipe is None:
                return JSONResponse({"detail": "No such recipe."}, 404, headers=NO_STORE)
            listed = list_milestones(conn, recipe_id)
            pending = recipe.state.value in ("published", "unpublished") and has_working_copy(conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s Milestones unreadable: %s", recipe_id, type(exc).__name__)
        return _database_unavailable()
    return JSONResponse(
        {
            "recipe": {
                "id": recipe.id,
                "title": recipe.title,
                "slug": recipe.slug,
                "state": recipe.state.value,
                "pending_changes": pending,
            },
            "milestones": listed,
        },
        headers=NO_STORE,
    )


@admin.get("/recipes/{recipe_id}/milestones/{number}", response_model=Milestone)
def milestone(recipe_id: int, number: int, request: Request) -> JSONResponse:
    """One Milestone in full: every Expertise Level, the scales and overrides, the Equipment,
    the photo and the Category under its name now."""
    try:
        with request.app.state.database.connection() as conn:
            view = milestone_view(conn, recipe_id, number, request.app.state.photo_store)
    except (KeyError, TypeError, ValueError):
        logger.exception("Recipe %s Milestone %s couldn't be shown", recipe_id, number)
        return JSONResponse({"detail": UNREADABLE_MILESTONE}, 409, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Recipe %s Milestone %s unreadable: %s", recipe_id, number, type(exc).__name__)
        return _database_unavailable()
    if view is None:
        return JSONResponse({"detail": "No such Milestone."}, 404, headers=NO_STORE)
    return JSONResponse(view, headers=NO_STORE)


class RestoreRequest(BaseModel):
    # The page warned "This replaces your pending changes" and the Author went on. Without it, a
    # Recipe that has pending changes (made on another device meanwhile, say) refuses with 409.
    replace_pending: bool = False


@admin.post(
    "/recipes/{recipe_id}/milestones/{number}/restore", dependencies=[Depends(note_admin_change)], response_model=Draft
)
def restore(recipe_id: int, number: int, request: Request, body: RestoreRequest | None = None) -> JSONResponse:
    """Restore a Milestone as pending changes, replacing any already there once the Author has
    been warned. Nothing goes live until "Publish changes", which saves a new Milestone. Refused
    while "Publish changes" is rewriting (it would publish the restored content unreviewed).
    Answers with the Recipe as `GET /recipes/<id>` shows it."""
    database: Database = request.app.state.database
    publish_changes: PublishChanges = request.app.state.publish_changes
    if (publish_changes.status(recipe_id) or {}).get("state") == REWRITING:
        return JSONResponse(
            {"detail": "“Publish changes” is still rewriting. Wait for it, then restore."}, 409, headers=NO_STORE
        )
    try:
        with database.connection() as conn:
            try:
                with conn.transaction():
                    restore_milestone(conn, recipe_id, number, replace_pending=body is not None and body.replace_pending)
            except EditRefused as exc:
                return _edit_refused(exc)
            except (KeyError, TypeError, ValueError):
                logger.exception("Recipe %s Milestone %s couldn't be restored", recipe_id, number)
                return JSONResponse({"detail": UNREADABLE_MILESTONE}, 409, headers=NO_STORE)
            request.app.state.publish_changes.forget(recipe_id)
            view = _view(request, conn, recipe_id)
    except psycopg.Error as exc:
        logger.warning("Recipe %s Milestone %s not restored: %s", recipe_id, number, type(exc).__name__)
        return _database_unavailable()
    logger.info("Recipe %s: Milestone %s restored as pending changes", recipe_id, number)
    return JSONResponse(view, headers=NO_STORE)


@admin.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def unknown_admin_path(path: str) -> JSONResponse:
    # After the check, so unknown admin paths don't reveal what exists. Keep it last.
    return JSONResponse({"detail": "Not Found"}, status_code=404)
