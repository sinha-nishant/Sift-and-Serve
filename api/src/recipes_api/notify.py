"""Emails to the Admin (spec §17): whenever another Author Publishes or republishes, the Admin
gets the Recipe's title, Byline and link, through Resend's API with `RESEND_API_KEY` and
`NOTIFY_FROM`. Both are optional: without them the server logs instead. The email is sent in
the background after the Publish is saved; a failure is logged and never blocks it.
"""

import logging
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

import httpx2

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
    admin = conn.execute(
        "select u.email from authors a join auth.users u on u.id = a.user_id where a.is_admin"
    ).fetchone()
    if by is not None and conn.execute(
        "select 1 from authors where user_id = %s and is_admin", (by,)
    ).fetchone():
        return None
    if admin is None or not admin[0]:
        logger.warning("Email not sent: the Admin has no email address")
        return None
    subject = f"Published: {title}"
    text = f"{byline} published “{title}”.\n\n{SITE}/recipes/{slug}\n"
    return admin[0], subject, text


class Announcements:
    """Tells the Admin about other Authors' Publishes, in the background."""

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
