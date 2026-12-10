"""Waitlist requests (spec §17): `/recipes/join` asks to become an Author, with an email and the
name for the Byline. Turnstile checks each request (as the demo; off without its keys), and an
address can ask at most 3 times a day. It creates no account: the Admin approves one (an
Invitation, authors_admin.py) or declines it.
"""

import logging
from collections.abc import Mapping
from typing import Any

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from recipes_api import replies
from recipes_api.db import Database
from recipes_api.demo import TURNSTILE_SITE_KEY, TurnstileVerifier, Verifier

logger = logging.getLogger("uvicorn.error")

Conn = psycopg.Connection[Any]

PER_DAY = 3
NO_STORE = {"Cache-Control": "no-store"}


class Waitlist:
    """The join page's Turnstile: on only with both keys."""

    def __init__(self, verifier: Verifier | None, site_key: str | None) -> None:
        self.verifier = verifier
        self.site_key = site_key

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Waitlist":
        return cls(TurnstileVerifier.from_env(env), env.get(TURNSTILE_SITE_KEY) or None)

    @property
    def available(self) -> bool:
        return self.verifier is not None and self.site_key is not None


def requests_today(conn: Conn, email: str) -> int:
    row = conn.execute(
        "select count(*) from waitlist_requests"
        " where lower(email) = lower(%s) and requested_at > now() - interval '1 day'",
        (email,),
    ).fetchone()
    assert row is not None
    count: int = row[0]
    return count


def add_request(conn: Conn, email: str, name: str) -> bool:
    """Record a request; False when the address has asked 3 times in the last day. Its row
    lock keeps two requests at once from both slipping under the limit."""
    conn.execute("select pg_advisory_xact_lock(hashtext('waitlist:' || lower(%s)))", (email,))
    if requests_today(conn, email) >= PER_DAY:
        return False
    conn.execute("insert into waitlist_requests (email, name) values (%s, %s)", (email, name))
    return True


waitlist_api = APIRouter(responses=replies.ERRORS)


@waitlist_api.get("/join", response_model=replies.JoinConfig)
def join_config(request: Request) -> JSONResponse:
    waitlist: Waitlist = request.app.state.waitlist
    return JSONResponse(
        {"available": waitlist.available, "siteKey": waitlist.site_key if waitlist.available else None},
        headers=NO_STORE,
    )


class JoinRequest(BaseModel):
    email: str = Field(max_length=320)
    name: str = Field(max_length=60)
    captchaToken: str = Field(max_length=4096)


@waitlist_api.post("/join", response_model=replies.JoinRequested, status_code=201)
def join(body: JoinRequest, request: Request) -> JSONResponse:
    waitlist: Waitlist = request.app.state.waitlist
    if not waitlist.available or waitlist.verifier is None:
        return JSONResponse({"detail": "Requests aren't open right now."}, 503, headers=NO_STORE)
    email, name = body.email.strip(), body.name.strip()
    if not email or not name:
        return JSONResponse({"detail": "Give your email address and your name."}, 422, headers=NO_STORE)
    host = request.client.host if request.client else None
    if not waitlist.verifier.verify(body.captchaToken, host):
        return JSONResponse({"detail": "The check didn't pass. Try it again."}, 403, headers=NO_STORE)
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            added = add_request(conn, email, name)
    except psycopg.errors.CheckViolation:
        return JSONResponse({"detail": "That email address doesn't look right."}, 422, headers=NO_STORE)
    except psycopg.Error as exc:
        logger.warning("Waitlist request not saved: %s", type(exc).__name__)
        return JSONResponse({"detail": "Can't save your request right now. Try again shortly."}, 503, headers=NO_STORE)
    if not added:
        return JSONResponse(
            {"detail": "That address has asked 3 times today. Try again tomorrow."}, 429, headers=NO_STORE
        )
    logger.info("Waitlist request added")
    return JSONResponse({"requested": True}, 201, headers=NO_STORE)
