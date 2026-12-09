"""Invitations (spec §17): the Admin offers an account to an email address with a Byline.

Supabase Auth's admin invite (with the server's `SUPABASE_SECRET_KEY`) creates the user and
emails them a link to `/recipes/kitchen/welcome`, where they set a password; their first
request then accepts the Invitation (auth.py `_accept_invitation`). Supabase sign-ups stay off.
"""

import logging
from collections.abc import Mapping
from typing import Any, Protocol

import httpx2
import psycopg
from psycopg import errors

from recipes_api.share import SITE

logger = logging.getLogger("uvicorn.error")

Conn = psycopg.Connection[Any]

WELCOME_URL = f"{SITE}/recipes/kitchen/welcome"


class InviteFailed(Exception):
    """Nothing was sent; `detail` says why, for the Admin, and `status` is the HTTP status."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class Inviter(Protocol):
    def invite(self, email: str, redirect_to: str) -> str:
        """Create the user and send the invite email; returns the user's id. Raises
        InviteFailed."""
        ...


class SupabaseInviter:
    """Supabase Auth's `POST /auth/v1/invite`, with the secret key (never logged)."""

    def __init__(self, supabase_url: str | None, secret_key: str | None, http: httpx2.Client | None = None) -> None:
        self.base = supabase_url.rstrip("/") if supabase_url else None
        self._key = secret_key
        self._http = http or httpx2.Client(timeout=20)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "SupabaseInviter":
        return cls(env.get("SUPABASE_URL") or None, env.get("SUPABASE_SECRET_KEY") or None)

    def invite(self, email: str, redirect_to: str) -> str:
        if self.base is None or not self._key:
            logger.error("Invitation refused: set SUPABASE_URL and SUPABASE_SECRET_KEY")
            raise InviteFailed(503, "Invitations aren't configured on the server.")
        try:
            response = self._http.post(
                f"{self.base}/auth/v1/invite",
                params={"redirect_to": redirect_to},
                json={"email": email},
                headers={"apikey": self._key, "Authorization": f"Bearer {self._key}"},
            )
        except httpx2.HTTPError as exc:
            logger.warning("Invitation failed: %s", type(exc).__name__)
            raise InviteFailed(503, "Can't reach Supabase Auth. Try again shortly.") from exc
        if response.status_code == 422:
            raise InviteFailed(409, "That address already has an account.")
        if response.status_code == 429:
            raise InviteFailed(429, "Supabase is sending too many emails right now. Try again later.")
        if response.status_code != 200:
            logger.warning("Invitation refused by Supabase Auth: HTTP %s", response.status_code)
            raise InviteFailed(502, f"Supabase Auth refused the invitation (HTTP {response.status_code}).")
        user_id: str = response.json()["id"]
        return user_id


def invite(conn: Conn, inviter: Inviter, email: str, byline: str) -> dict[str, Any]:
    """Record an open Invitation and send it, in the caller's transaction: if sending fails,
    raise InviteFailed and the caller's rollback leaves nothing behind."""
    email, byline = email.strip(), byline.strip()
    try:
        with conn.transaction():
            row = conn.execute(
                "insert into invitations (email, byline) values (%s, %s) returning id, invited_at",
                (email, byline),
            ).fetchone()
    except errors.UniqueViolation as exc:
        raise InviteFailed(409, "That address already has an open Invitation.") from exc
    except errors.CheckViolation as exc:
        raise InviteFailed(422, "Give an email address and a Byline of 1–60 characters.") from exc
    assert row is not None
    invitation_id, invited_at = row
    user_id = inviter.invite(email, WELCOME_URL)
    conn.execute("update invitations set user_id = %s where id = %s", (user_id, invitation_id))
    logger.info("Invitation %s sent", invitation_id)
    return {"id": invitation_id, "email": email, "byline": byline, "invited_at": invited_at.isoformat()}


def revoke(conn: Conn, invitation_id: int) -> bool:
    """Withdraw an open Invitation: its link no longer makes an Author. False if none is open."""
    updated = conn.execute(
        "update invitations set revoked_at = now()"
        " where id = %s and accepted_at is null and revoked_at is null",
        (invitation_id,),
    )
    return updated.rowcount == 1


def open_invitations(conn: Conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        "select id, email, byline, invited_at from invitations"
        " where accepted_at is null and revoked_at is null order by invited_at desc"
    ).fetchall()
    return [
        {"id": i, "email": email, "byline": byline, "invited_at": at.isoformat()} for i, email, byline, at in rows
    ]
