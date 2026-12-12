"""An anonymous Recipe chat's signed blob (spec-reader-chat §5.4).

An anonymous chat stores nothing on the server but its `chat_calls` rows. After every completed
turn the server sends the tab a blob, `{chat_key, version_id, copy, turns, level_states,
issued_at}` as compact JSON, base64url, then "." and the base64url HMAC-SHA256 of that text with
the chat signing key (`CHAT_SIGNING_KEY`, the key the IP HMAC uses too). The tab posts it back
with each later call and `chat/page` request; `verify` refuses any changed byte
(`hmac.compare_digest`) and anything signed with another key, so rotating the key ends every
anonymous chat, which is acceptable.

Expiry is never read from the blob: a chat key ends 24 hours after its first `chat_calls` row
started (`first_started_at`, `expired`), so an old blob replayed can neither extend a chat nor
reset its count (the count is read from `chat_calls` too, `chat_limits.chat_used`).

`turns` holds what the model's history needs: each turn's kind, the text or tapped label,
"Recipe now" as it was sent, the raw answer JSON, the note of a turn whose edits failed, its
Options and the one tapped.
"""

import base64
import binascii
import hashlib
import hmac
import json
from datetime import datetime, timedelta
from typing import Any

import psycopg

Conn = psycopg.Connection[Any]

# A chat key lives this long from its first call.
LIFETIME = timedelta(hours=24)
# A long chat's blob grows with its copy and turns; no real one comes near this.
MAX_BLOB_CHARACTERS = 600_000
FIELDS = ("chat_key", "version_id", "copy", "turns", "level_states", "issued_at")


class BadBlob(Exception):
    """A blob that isn't one this server signed, whole and unchanged."""


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise BadBlob("not base64url") from exc


def _signature(body: str, key: str) -> str:
    return _encode(hmac.new(key.encode(), body.encode("ascii"), hashlib.sha256).digest())


def sign(payload: dict[str, Any], key: str) -> str:
    """The blob for `payload`: compact JSON, base64url, "." and its HMAC."""
    body = _encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
    return f"{body}.{_signature(body, key)}"


def verify(blob: str, key: str) -> dict[str, Any]:
    """The payload of a blob this server signed with `key`. Raises BadBlob for anything else: a
    changed byte, another key, junk, or a body that isn't a chat's."""
    if len(blob) > MAX_BLOB_CHARACTERS:
        raise BadBlob("too long")
    body, dot, signature = blob.partition(".")
    if not dot or not body or not signature or not body.isascii() or not signature.isascii():
        raise BadBlob("not a blob")
    if not hmac.compare_digest(signature, _signature(body, key)):
        raise BadBlob("bad signature")
    try:
        payload = json.loads(_decode(body))
    except ValueError as exc:
        raise BadBlob("not JSON") from exc
    if not isinstance(payload, dict) or any(name not in payload for name in FIELDS):
        raise BadBlob("not a chat")
    return payload


def expired(first_started_at: datetime, now: datetime) -> bool:
    """Whether a chat key whose first call started then has ended."""
    return now - first_started_at > LIFETIME


def first_started_at(conn: Conn, chat_key: str) -> datetime | None:
    """When an anonymous chat key's first call started; None for a key with no call."""
    row = conn.execute(
        "select min(started_at) from chat_calls where chat_key = %s and account_id is null", (chat_key,)
    ).fetchone()
    return None if row is None else row[0]


def now(conn: Conn) -> datetime:
    """The database's time, which `started_at` is in."""
    row = conn.execute("select now()").fetchone()
    assert row is not None
    found: datetime = row[0]
    return found
