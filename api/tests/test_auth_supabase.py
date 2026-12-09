"""The Admin API's token check against real recipes-dev tokens (spec §10).

A throwaway user is created with the admin API (secret key), signs in with a random password
(aal1), enrols a TOTP factor and verifies a code (aal2), and is deleted at the end, factors and
all. FastAPI verifies its tokens against recipes-dev's real JWKS; who is an Author comes from a
fake `Authors`, so the database's Authors are never touched.

Skipped unless .env has recipes-dev's SUPABASE_URL and keys.
"""

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from recipes_api.auth import AdminAuth, AuthorRow, TokenVerifier
from recipes_api.db import Database
from recipes_api.main import create_app


def call(
    url: str, method: str, *, apikey: str, token: str | None = None, body: object = None
) -> Any:
    headers = {"apikey": apikey, "Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        # Status and Supabase's error body only: never the request's headers.
        raise AssertionError(f"{method} {url.split('/auth/v1')[-1]}: {exc.code} {exc.read()!r}")
    return json.loads(raw) if raw else None


def totp(secret: str, at: float | None = None) -> str:
    """RFC 6238: 6 digits, SHA-1, 30 s steps, as Supabase uses."""
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    counter = struct.pack(">Q", int((time.time() if at is None else at) // 30))
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code % 1_000_000:06d}"


def test_totp_matches_rfc_6238() -> None:
    # RFC 6238 appendix B, SHA-1, last 6 digits.
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp(secret, at=59) == "287082"
    assert totp(secret, at=1111111109) == "081804"


@dataclass(frozen=True)
class ThrowawayUser:
    user_id: str
    aal1_token: str
    aal2_token: str


@pytest.fixture(scope="module")
def test_user(supabase_env: Mapping[str, str]) -> Iterator[ThrowawayUser]:
    auth_url = supabase_env["SUPABASE_URL"].rstrip("/") + "/auth/v1"
    secret_key = supabase_env["SUPABASE_SECRET_KEY"]
    publishable_key = supabase_env["SUPABASE_PUBLISHABLE_KEY"]
    email = f"recipes-test-{secrets.token_hex(6)}@example.com"
    password = secrets.token_urlsafe(24)

    user = call(
        f"{auth_url}/admin/users",
        "POST",
        apikey=secret_key,
        body={"email": email, "password": password, "email_confirm": True},
    )
    try:
        session = call(
            f"{auth_url}/token?grant_type=password",
            "POST",
            apikey=publishable_key,
            body={"email": email, "password": password},
        )
        aal1 = session["access_token"]
        factor = call(
            f"{auth_url}/factors",
            "POST",
            apikey=publishable_key,
            token=aal1,
            body={"factor_type": "totp", "friendly_name": "test"},
        )
        challenge = call(
            f"{auth_url}/factors/{factor['id']}/challenge",
            "POST",
            apikey=publishable_key,
            token=aal1,
            body={},
        )
        verified = call(
            f"{auth_url}/factors/{factor['id']}/verify",
            "POST",
            apikey=publishable_key,
            token=aal1,
            body={"challenge_id": challenge["id"], "code": totp(factor["totp"]["secret"])},
        )
        yield ThrowawayUser(user["id"], aal1, verified["access_token"])
    finally:
        call(f"{auth_url}/admin/users/{user['id']}", "DELETE", apikey=secret_key)


class FakeAuthors:
    def __init__(self, rows: dict[str, AuthorRow]) -> None:
        self.rows = rows

    def find(self, user_id: str) -> AuthorRow | None:
        return self.rows.get(user_id)


NOBODY: dict[str, AuthorRow] = {}


def admin_me(supabase_env: Mapping[str, str], tmp_path: Path, authors: dict[str, AuthorRow], token: str) -> int:
    auth = AdminAuth(verifier=TokenVerifier(supabase_env["SUPABASE_URL"]))
    app = create_app(web_dist=tmp_path, database=Database(None), auth=auth, authors=FakeAuthors(authors))
    client = TestClient(app)
    response = client.get("/recipes/api/admin/me", headers={"Authorization": f"Bearer {token}"})
    return response.status_code


def test_real_tokens_verify_against_the_projects_jwks(
    supabase_env: Mapping[str, str], test_user: ThrowawayUser
) -> None:
    verifier = TokenVerifier(supabase_env["SUPABASE_URL"])

    assert verifier.verify(test_user.aal1_token)["aal"] == "aal1"
    assert verifier.verify(test_user.aal2_token)["aal"] == "aal2"


def test_a_non_author_aal2_token_is_403(
    supabase_env: Mapping[str, str], test_user: ThrowawayUser, tmp_path: Path
) -> None:
    assert admin_me(supabase_env, tmp_path, NOBODY, test_user.aal2_token) == 403


def test_a_non_author_aal1_token_is_403(
    supabase_env: Mapping[str, str], test_user: ThrowawayUser, tmp_path: Path
) -> None:
    assert admin_me(supabase_env, tmp_path, NOBODY, test_user.aal1_token) == 403


def test_an_aal1_token_is_403_for_the_admin(
    supabase_env: Mapping[str, str], test_user: ThrowawayUser, tmp_path: Path
) -> None:
    # Pretend the throwaway user is the Admin: only the missing TOTP step refuses it.
    admin = {test_user.user_id: AuthorRow("Admin", is_admin=True, removed=False)}
    assert admin_me(supabase_env, tmp_path, admin, test_user.aal1_token) == 403


def test_the_admins_aal2_token_is_accepted(
    supabase_env: Mapping[str, str], test_user: ThrowawayUser, tmp_path: Path
) -> None:
    admin = {test_user.user_id: AuthorRow("Admin", is_admin=True, removed=False)}
    assert admin_me(supabase_env, tmp_path, admin, test_user.aal2_token) == 200


def test_an_authors_aal1_token_is_accepted(
    supabase_env: Mapping[str, str], test_user: ThrowawayUser, tmp_path: Path
) -> None:
    # Authors other than the Admin sign in with email and password only (spec §17).
    author = {test_user.user_id: AuthorRow("Someone", is_admin=False, removed=False)}
    assert admin_me(supabase_env, tmp_path, author, test_user.aal1_token) == 200
