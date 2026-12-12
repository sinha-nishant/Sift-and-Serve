"""Whether Recipe chat is on (spec-reader-chat §4 Kill switch, §10.6, §12).

Chat is on only when both hold:

- **The switch:** the one `chat_settings` row's `enabled`, read on every chat request and set by
  the Admin from the Kitchen (`chat_admin.py`). The migration seeds it off.
- **The configuration** (`ChatConfig`), as the Demo needs its own: the signing key
  (`CHAT_SIGNING_KEY`, for anonymous chats' signed blob and the IP HMAC), the Turnstile site and
  secret keys, and the OpenRouter key. Values are never logged.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import psycopg

from recipes_api.ai import API_KEY_ENV
from recipes_api.demo import TURNSTILE_SECRET_KEY, TURNSTILE_SITE_KEY

Conn = psycopg.Connection[Any]

SIGNING_KEY_ENV = "CHAT_SIGNING_KEY"


@dataclass(frozen=True)
class ChatConfig:
    signing_key: str | None = None
    site_key: str | None = None
    secret_key: str | None = None
    has_ai_key: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "ChatConfig":
        return cls(
            signing_key=env.get(SIGNING_KEY_ENV) or None,
            site_key=env.get(TURNSTILE_SITE_KEY) or None,
            secret_key=env.get(TURNSTILE_SECRET_KEY) or None,
            has_ai_key=bool(env.get(API_KEY_ENV)),
        )

    @property
    def configured(self) -> bool:
        return (
            self.signing_key is not None
            and self.site_key is not None
            and self.secret_key is not None
            and self.has_ai_key
        )


def enabled(conn: Conn) -> bool:
    """The kill switch. A missing row reads as off."""
    row = conn.execute("select enabled from chat_settings").fetchone()
    return bool(row and row[0])


def set_enabled(conn: Conn, on: bool) -> None:
    conn.execute("update chat_settings set enabled = %s, updated_at = now()", (on,))
