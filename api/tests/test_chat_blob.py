"""An anonymous chat's signed blob (spec-reader-chat §5.4, §14.1 Signed blob): signed with the
chat signing key, verified on every later call, and expired 24 hours after the chat key's first
`chat_calls` row, never by the blob's own `issued_at`."""

import base64
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from recipes_api import chat_blob
from recipes_api.chat_blob import BadBlob

Conn = psycopg.Connection[Any]

KEY = "test-signing-key"
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def payload(**changes: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "chat_key": "k3y",
        "version_id": 7,
        "copy": {"groups": [], "equipment": [], "refs": []},
        "turns": [{"kind": "message", "text": "I don't have a sieve.", "answer": "{}", "options": ["Skip it"]}],
        "level_states": {"hobbyist": "none", "beginner": "none", "expert": "none"},
        "issued_at": NOW.isoformat(),
    }
    return {**out, **changes}


def test_a_blob_round_trips() -> None:
    blob = chat_blob.sign(payload(), KEY)

    assert chat_blob.verify(blob, KEY) == payload()


def test_a_blob_is_compact_base64url_with_its_signature() -> None:
    blob = chat_blob.sign(payload(), KEY)
    body, _, signature = blob.partition(".")

    assert set(blob) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")
    assert b'"chat_key":"k3y"' in base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    assert len(signature) == 43  # 32 bytes of HMAC-SHA256, unpadded


@pytest.mark.parametrize("at", [0, 5, 20, -3, -1])
def test_a_changed_byte_fails(at: int) -> None:
    blob = chat_blob.sign(payload(), KEY)
    i = at % len(blob)
    changed = blob[:i] + ("A" if blob[i] != "A" else "B") + blob[i + 1 :]

    with pytest.raises(BadBlob):
        chat_blob.verify(changed, KEY)


def test_a_blob_signed_with_another_key_fails() -> None:
    with pytest.raises(BadBlob):
        chat_blob.verify(chat_blob.sign(payload(), "another-key"), KEY)


@pytest.mark.parametrize("junk", ["", "no-dot", ".", "abc.", ".abc", "!!!.???", "a.b.c"])
def test_junk_is_a_bad_blob(junk: str) -> None:
    with pytest.raises(BadBlob):
        chat_blob.verify(junk, KEY)


def test_a_signed_body_that_isnt_a_chat_is_bad() -> None:
    with pytest.raises(BadBlob):
        chat_blob.verify(chat_blob.sign({"chat_key": "k3y"}, KEY), KEY)


def test_a_huge_blob_is_refused_before_its_signature_is_read() -> None:
    with pytest.raises(BadBlob):
        chat_blob.verify("a" * (chat_blob.MAX_BLOB_CHARACTERS + 1) + ".sig", KEY)


def test_expiry_reads_the_first_calls_time_not_issued_at() -> None:
    fresh_key = NOW - timedelta(hours=1)
    old_key = NOW - timedelta(hours=24, seconds=1)

    # An old `issued_at` with a fresh key passes; a fresh blob with an old key has ended.
    assert not chat_blob.expired(fresh_key, NOW)
    assert chat_blob.expired(old_key, NOW)
    assert not chat_blob.expired(NOW - timedelta(hours=23, minutes=59), NOW)


# ---------- the first call's time, from chat_calls (recipes-dev) ----------


def test_the_first_call_of_a_key_is_when_it_started(conn: Conn) -> None:
    key = f"test-anonymous-{uuid.uuid4()}"
    for hours_ago in (30, 2):
        conn.execute(
            "insert into chat_calls (chat_key, client_key, kind, outcome, started_at)"
            " values (%s, 'test-client', 'message', 'done', now() - make_interval(hours => %s))",
            (key, hours_ago),
        )

    started = chat_blob.first_started_at(conn, key)

    assert started is not None
    now = conn.execute("select now()").fetchone()
    assert now is not None
    assert chat_blob.expired(started, now[0])
    assert chat_blob.first_started_at(conn, f"test-unknown-{uuid.uuid4()}") is None
