"""The Admin's Authors page API (spec §17), `/recipes/api/admin/...`: Authors, Invitations and
Waitlist requests. Every route needs the Admin (the router's dependency)."""

import logging
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from recipes_api import replies
from recipes_api.auth import AdminDep, require_admin
from recipes_api.db import Database
from recipes_api.invitations import InviteFailed, Inviter, invite, open_invitations, revoke

logger = logging.getLogger("uvicorn.error")

NO_STORE = {"Cache-Control": "no-store"}

authors_admin = APIRouter(dependencies=[Depends(require_admin)], responses=replies.ERRORS)

Conn = psycopg.Connection[Any]


def _database_unavailable() -> JSONResponse:
    return JSONResponse({"detail": "Can't reach the database. Try again shortly."}, 503, headers=NO_STORE)


def list_authors(conn: Conn) -> list[dict[str, Any]]:
    """Every Author, the Admin first, then by Byline; with how many Recipes each has."""
    rows = conn.execute(
        "select a.user_id::text, a.byline, a.is_admin, a.removed_at, count(r.id)"
        " from authors a left join recipes r on r.author_id = a.user_id"
        " group by a.user_id order by a.is_admin desc, lower(a.byline)"
    ).fetchall()
    return [
        {
            "user_id": user_id,
            "byline": byline,
            "is_admin": is_admin,
            "removed_at": None if removed_at is None else removed_at.isoformat(),
            "recipes": recipes,
        }
        for user_id, byline, is_admin, removed_at, recipes in rows
    ]


def waiting_requests(conn: Conn) -> list[dict[str, Any]]:
    """Waitlist requests not yet decided, oldest first."""
    rows = conn.execute(
        "select id, email, name, requested_at from waitlist_requests where decided_at is null order by requested_at"
    ).fetchall()
    return [{"id": i, "email": email, "name": name, "requested_at": at.isoformat()} for i, email, name, at in rows]


class RemoveRefused(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def remove_author(conn: Conn, user_id: str) -> int:
    """Spec §17 Removing an Author: they can no longer sign in to the Kitchen, and every Recipe
    of theirs is put away (a published one is unpublished and archived in one step). Returns how
    many Recipes were archived. Raises RemoveRefused for the Admin or someone who isn't an
    Author (or is already removed)."""
    row = conn.execute("select is_admin, removed_at from authors where user_id = %s for update", (user_id,)).fetchone()
    if row is None or row[1] is not None:
        raise RemoveRefused(404, "No such Author.")
    if row[0]:
        raise RemoveRefused(409, "The Admin can't be removed.")
    conn.execute("update authors set removed_at = now() where user_id = %s", (user_id,))
    archived = conn.execute(
        "update recipes set state = 'archived' where author_id = %s and state <> 'archived'", (user_id,)
    )
    logger.info("Author %s removed; %s Recipes archived", user_id, archived.rowcount)
    return archived.rowcount


@authors_admin.get("/authors", response_model=replies.AuthorsPage)
def authors_page(request: Request) -> JSONResponse:
    """The Admin's Authors page: Authors, open Invitations and waiting Waitlist requests."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            page = {
                "authors": list_authors(conn),
                "invitations": open_invitations(conn),
                "waitlist": waiting_requests(conn),
            }
    except psycopg.Error as exc:
        logger.warning("Authors page unreadable: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse(page, headers=NO_STORE)


class NewInvitation(BaseModel):
    email: str = Field(max_length=320)
    byline: str = Field(max_length=60)


def _send(request: Request, email: str, byline: str, then: Any = None) -> JSONResponse:
    database: Database = request.app.state.database
    inviter: Inviter = request.app.state.inviter
    try:
        with database.connection() as conn:
            sent = invite(conn, inviter, email, byline)
            if then is not None:
                then(conn)
    except InviteFailed as exc:
        return JSONResponse({"detail": exc.detail}, exc.status, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Invitation not sent: %s", type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"invitation": sent}, 201, headers=NO_STORE)


@authors_admin.post("/invitations", response_model=replies.SentInvitation, status_code=201)
def send_invitation(body: NewInvitation, request: Request) -> JSONResponse:
    """Invite someone to be an Author, with their Byline."""
    return _send(request, body.email, body.byline)


@authors_admin.post("/invitations/{invitation_id}/revoke", response_model=replies.RevokedInvitation)
def revoke_invitation(invitation_id: int, request: Request) -> JSONResponse:
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            revoked = revoke(conn, invitation_id)
    except psycopg.Error as exc:
        logger.warning("Invitation %s not revoked: %s", invitation_id, type(exc).__name__)
        return _database_unavailable()
    if not revoked:
        return JSONResponse({"detail": "No such open Invitation."}, 404, headers=NO_STORE)
    return JSONResponse({"revoked": invitation_id}, headers=NO_STORE)


@authors_admin.post("/authors/{user_id}/remove", response_model=replies.RemovedAuthor)
def remove(user_id: str, request: Request, admin: AdminDep) -> JSONResponse:
    if user_id == admin.user_id:
        return JSONResponse({"detail": "The Admin can't be removed."}, 409, headers=NO_STORE)
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            archived = remove_author(conn, user_id)
    except RemoveRefused as exc:
        return JSONResponse({"detail": exc.detail}, exc.status, headers=NO_STORE)
    except psycopg.errors.InvalidTextRepresentation:
        return JSONResponse({"detail": "No such Author."}, 404, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Author %s not removed: %s", user_id, type(exc).__name__)
        return _database_unavailable()
    return JSONResponse({"removed": user_id, "archived": archived}, headers=NO_STORE)


class Approval(BaseModel):
    # The Byline to invite them with: their requested name unless the Admin changes it.
    byline: str | None = Field(default=None, max_length=60)


def _waiting(conn: Conn, request_id: int) -> tuple[str, str] | None:
    row = conn.execute(
        "select email, name from waitlist_requests where id = %s and decided_at is null for update", (request_id,)
    ).fetchone()
    return None if row is None else (row[0], row[1])


@authors_admin.post(
    "/waitlist/{request_id}/approve", response_model=replies.SentInvitation, status_code=201
)
def approve(request_id: int, request: Request, body: Approval | None = None) -> JSONResponse:
    """Approve a Waitlist request: send an Invitation with its name as the Byline."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            waiting = _waiting(conn, request_id)
    except psycopg.Error as exc:
        logger.warning("Waitlist request %s unreadable: %s", request_id, type(exc).__name__)
        return _database_unavailable()
    if waiting is None:
        return JSONResponse({"detail": "No such waiting request."}, 404, headers=NO_STORE)
    email, name = waiting
    byline = body.byline if body is not None and body.byline else name

    def decide(conn: Conn) -> None:
        conn.execute(
            "update waitlist_requests set decided_at = now(), approved = true where id = %s", (request_id,)
        )

    return _send(request, email, byline, then=decide)


@authors_admin.post("/waitlist/{request_id}/decline", response_model=replies.DeclinedRequest)
def decline(request_id: int, request: Request) -> JSONResponse:
    """Decline a Waitlist request. Nothing is emailed."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            updated = conn.execute(
                "update waitlist_requests set decided_at = now(), approved = false"
                " where id = %s and decided_at is null",
                (request_id,),
            )
    except psycopg.Error as exc:
        logger.warning("Waitlist request %s not declined: %s", request_id, type(exc).__name__)
        return _database_unavailable()
    if updated.rowcount != 1:
        return JSONResponse({"detail": "No such waiting request."}, 404, headers=NO_STORE)
    return JSONResponse({"declined": request_id}, headers=NO_STORE)
