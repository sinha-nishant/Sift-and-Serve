"""Invitations (spec §17): the Admin offers an account to an email address with a Byline.

Supabase Auth's admin invite (with the server's `SUPABASE_SECRET_KEY`) creates the user and
emails them a link to `/recipes/kitchen/welcome`, where they set a password; their first
request then accepts the Invitation (auth.py `_accept_invitation`). Supabase sign-ups stay off.
An address that already has a Supabase user (a removed Author, an earlier Invitation that was
revoked) gets a set-password link to the same page instead, since Supabase won't invite it again.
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

    def send_link(self, email: str, redirect_to: str) -> None:
        """Email an existing user a link that signs them in at `redirect_to` to set a password.
        Raises InviteFailed."""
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
        response = self._post("/auth/v1/invite", email, redirect_to)
        if response.status_code == 422:
            raise InviteFailed(409, "That address already has an account.")
        if response.status_code == 429:
            raise InviteFailed(429, "Supabase is sending too many emails right now. Try again later.")
        if response.status_code != 200:
            logger.warning("Invitation refused by Supabase Auth: HTTP %s", response.status_code)
            raise InviteFailed(502, f"Supabase Auth refused the invitation (HTTP {response.status_code}).")
        user_id: str = response.json()["id"]
        return user_id

    def send_link(self, email: str, redirect_to: str) -> None:
        """Supabase Auth's `POST /auth/v1/recover`: its password email, to the welcome page."""
        response = self._post("/auth/v1/recover", email, redirect_to)
        if response.status_code == 429:
            raise InviteFailed(429, "Supabase is sending too many emails right now. Try again later.")
        if response.status_code != 200:
            logger.warning("Set-password link refused by Supabase Auth: HTTP %s", response.status_code)
            raise InviteFailed(502, f"Supabase Auth refused the invitation (HTTP {response.status_code}).")

    def _post(self, path: str, email: str, redirect_to: str) -> httpx2.Response:
        if self.base is None or not self._key:
            logger.error("Invitation refused: set SUPABASE_URL and SUPABASE_SECRET_KEY")
            raise InviteFailed(503, "Invitations aren't configured on the server.")
        try:
            return self._http.post(
                f"{self.base}{path}",
                params={"redirect_to": redirect_to},
                json={"email": email},
                headers={"apikey": self._key, "Authorization": f"Bearer {self._key}"},
            )
        except httpx2.HTTPError as exc:
            logger.warning("Invitation failed: %s", type(exc).__name__)
            raise InviteFailed(503, "Can't reach Supabase Auth. Try again shortly.") from exc


def invite(conn: Conn, inviter: Inviter, email: str, byline: str) -> dict[str, Any]:
    """Record an open Invitation and send it, in the caller's transaction: if sending fails,
    raise InviteFailed and the caller's rollback leaves nothing behind."""
    email, byline = email.strip(), byline.strip()
    existing = conn.execute(
        "select u.id::text, a.user_id is not null and a.removed_at is null"
        " from auth.users u left join authors a on a.user_id = u.id where lower(u.email) = lower(%s)",
        (email,),
    ).fetchone()
    if existing is not None and existing[1]:
        raise InviteFailed(409, "That address is already an Author.")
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
    if existing is None:
        user_id = inviter.invite(email, WELCOME_URL)
    else:
        user_id = existing[0]
        inviter.send_link(email, WELCOME_URL)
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
