"""Emails to the Admin, through Resend's API with `RESEND_API_KEY` and `NOTIFY_FROM`. Both are
optional: without them the server logs instead. Each email is sent in the background; a failure
is logged and never blocks what caused it. The Admin's address is read from `auth.users`, never
configured.

- **Published** (spec §17): whenever another Author Publishes or republishes, the Recipe's title,
  Byline and link, after the Publish is saved.
- **Out of OpenRouter credits** (spec-reader-chat §10.4): when OpenRouter answers 402 anywhere
  (Processing, the Revisions, the Demo, Recipe chat), at most one a day. The day is claimed in
  the `ai_credit_alerts` row with a conditional write (`claim_daily_send`), not in memory: every
  push to main restarts the process, and two processes must not both send. A send that fails
  gives the day back (`release_daily_send`), so the next 402 tries again.
"""

import logging
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

import httpx2

from recipes_api.ai import CREDITS_URL
from recipes_api.share import SITE

logger = logging.getLogger("uvicorn.error")

RESEND_URL = "https://api.resend.com/emails"
RESEND_API_KEY = "RESEND_API_KEY"
NOTIFY_FROM = "NOTIFY_FROM"


class Notifier(Protocol):
    @property
    def configured(self) -> bool:
        """False: nothing can be sent, so Announcements only logs (and reads nothing)."""
        ...

    def send(self, to: str, subject: str, text: str) -> None:
        """Send one plain-text email. Raises on failure."""
        ...


class ResendNotifier:
    """Resend's `POST /emails`, with the API key (never logged)."""

    def __init__(self, api_key: str | None, sender: str | None, http: httpx2.Client | None = None) -> None:
        self._key = api_key
        self.sender = sender
        self._http = http or httpx2.Client(timeout=15)

    @property
    def configured(self) -> bool:
        return bool(self._key and self.sender)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "ResendNotifier":
        return cls(env.get(RESEND_API_KEY) or None, env.get(NOTIFY_FROM) or None)

    def send(self, to: str, subject: str, text: str) -> None:
        if not self._key or not self.sender:
            logger.info("Email not sent (set RESEND_API_KEY and NOTIFY_FROM): %s", subject)
            return
        response = self._http.post(
            RESEND_URL,
            json={"from": self.sender, "to": [to], "subject": subject, "text": text},
            headers={"Authorization": f"Bearer {self._key}"},
        )
        if response.status_code >= 300:
            raise RuntimeError(f"Resend refused the email: HTTP {response.status_code}")


def admin_address(conn: Any) -> str | None:
    """The Admin's email address, from Supabase Auth's users; None if there is none."""
    row = conn.execute(
        "select u.email from authors a join auth.users u on u.id = a.user_id where a.is_admin"
    ).fetchone()
    return row[0] if row is not None and row[0] else None


def announcement(conn: Any, recipe_id: int, by: str | None = None) -> tuple[str, str, str] | None:
    """(the Admin's address, subject, text) for a Publish of `recipe_id` by `by` (None: its
    Author); None when its Author or the publisher is the Admin, or the Recipe isn't live."""
    row = conn.execute(
        "select r.title, r.slug, a.byline, a.is_admin, r.state::text"
        " from recipes r join authors a on a.user_id = r.author_id where r.id = %s",
        (recipe_id,),
    ).fetchone()
    if row is None:
        return None
    title, slug, byline, by_the_admin, state = row
    if by_the_admin or state != "published":
        return None
    admin = admin_address(conn)
    if by is not None and conn.execute(
        "select 1 from authors where user_id = %s and is_admin", (by,)
    ).fetchone():
        return None
    if admin is None:
        logger.warning("Email not sent: the Admin has no email address")
        return None
    subject = f"Published: {title}"
    text = f"{byline} published “{title}”.\n\n{SITE}/recipes/{slug}\n"
    return admin, subject, text


OUT_OF_CREDITS_SUBJECT = "Out of OpenRouter credits"
OUT_OF_CREDITS_TEXT = (
    "OpenRouter answered that the AI credits are used up.\n\n"
    "Processing, the Beginner and Expert Revisions, the Demo and Recipe chat stop until credits"
    f" are added:\n\n{CREDITS_URL}\n\n"
    "This email is sent at most once a day.\n"
)
CREDIT_EMAIL_HOURS = 24


def claim_daily_send(conn: Any) -> bool:
    """True when this call may send today's out-of-credits email: the last one went more than a
    day ago (or never), and it now says this one did. A conditional write, so of two processes
    only one gets True; one that finds the row locked by another's claim skips it rather than
    waiting."""
    row = conn.execute(
        "update ai_credit_alerts set last_sent_at = now()"
        " where id in (select id from ai_credit_alerts"
        "   where last_sent_at is null or last_sent_at < now() - make_interval(hours => %s)"
        "   for update skip locked)"
        " returning 1",
        (CREDIT_EMAIL_HOURS,),
    ).fetchone()
    return row is not None


def release_daily_send(conn: Any) -> None:
    """Undo today's claim after the email failed to send, so the next 402 tries again rather
    than leaving the Admin unwarned for a day (this email is the only alert, §10.4)."""
    conn.execute("update ai_credit_alerts set last_sent_at = null")


class Announcements:
    """Tells the Admin about other Authors' Publishes and about running out of OpenRouter
    credits, in the background."""

    def __init__(
        self, database: Any, notifier: Notifier, submit: Callable[[Callable[[], None]], Any] | None = None
    ) -> None:
        self._database = database
        self._notifier = notifier
        if submit is None:
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="notify")
            submit = pool.submit
            self._pool: ThreadPoolExecutor | None = pool
        else:
            self._pool = None
        self._submit = submit

    def published(self, recipe_id: int, by: str | None = None) -> None:
        """After a Publish or republish of `recipe_id` by `by` is saved. Never raises."""
        if not self._notifier.configured:
            logger.info("Email not sent (set RESEND_API_KEY and NOTIFY_FROM): Recipe %s published", recipe_id)
            return
        try:
            self._submit(lambda: self._tell(recipe_id, by))
        except Exception:
            logger.exception("Email about Recipe %s not queued", recipe_id)

    def out_of_credits(self) -> None:
        """OpenRouter answered 402. Emails the Admin in the background, at most once a day across
        every process. Never raises."""
        if not self._notifier.configured:
            logger.info("Email not sent (set RESEND_API_KEY and NOTIFY_FROM): out of OpenRouter credits")
            return
        try:
            self._submit(self._tell_out_of_credits)
        except Exception:
            logger.exception("Out-of-credits email not queued")

    def _tell_out_of_credits(self) -> None:
        try:
            with self._database.connection() as conn:
                if not claim_daily_send(conn):
                    logger.info("Out-of-credits email already sent today")
                    return
                to = admin_address(conn)
            if to is None:
                logger.warning("Out-of-credits email not sent: the Admin has no email address")
                return
        except Exception as exc:
            logger.warning("Out-of-credits email not sent: %s", type(exc).__name__)
            return
        try:
            self._notifier.send(to, OUT_OF_CREDITS_SUBJECT, OUT_OF_CREDITS_TEXT)
            logger.info("Out-of-credits email sent to the Admin")
        except Exception as exc:
            logger.warning("Out-of-credits email not sent: %s", type(exc).__name__)
            try:
                with self._database.connection() as conn:
                    release_daily_send(conn)
            except Exception as release_exc:
                logger.warning("Out-of-credits claim not released: %s", type(release_exc).__name__)

    def _tell(self, recipe_id: int, by: str | None) -> None:
        try:
            with self._database.connection() as conn:
                message = announcement(conn, recipe_id, by)
            if message is not None:
                self._notifier.send(*message)
        except Exception as exc:
            logger.warning("Email about Recipe %s not sent: %s", recipe_id, exc)

    def shutdown(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False)
