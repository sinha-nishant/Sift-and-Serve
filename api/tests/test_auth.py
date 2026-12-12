"""The Kitchen API's token check (spec §10, §17), with locally made keys and tokens and a fake
`Authors`: no network, no database."""

import base64
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient

from recipes_api.auth import AdminAuth, AuthorRow, OptionalAuthorDep, TokenVerifier
from recipes_api.db import Database
from recipes_api.main import create_app

SUPABASE_URL = "https://project-ref.supabase.test"
ISSUER = f"{SUPABASE_URL}/auth/v1"
AUTHOR = "6f1c3d2a-0000-4000-8000-000000000001"
SOMEONE_ELSE = "6f1c3d2a-0000-4000-8000-000000000002"
# Another Author, not the Admin, and one the Admin removed.
COOK = "6f1c3d2a-0000-4000-8000-000000000003"
REMOVED = "6f1c3d2a-0000-4000-8000-000000000004"
KID = "test-key"
# Admin auth needs no database.
NO_DATABASE = Database(None)

PRIVATE_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_PRIVATE_KEY = ec.generate_private_key(ec.SECP256R1())


def public_jwks(*keys: tuple[str, ec.EllipticCurvePrivateKey]) -> dict[str, Any]:
    jwks = []
    for kid, key in keys:
        jwk: dict[str, Any] = jwt.algorithms.ECAlgorithm.to_jwk(key.public_key(), as_dict=True)
        jwks.append({**jwk, "kid": kid, "alg": "ES256", "use": "sig"})
    return {"keys": jwks}


class CountingJwksClient(jwt.PyJWKClient):
    """PyJWKClient with its HTTP fetch replaced, counting how often it would fetch."""

    def __init__(self, jwks: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(f"{ISSUER}/.well-known/jwks.json", **kwargs)
        self.jwks = jwks
        self.fetches = 0

    def fetch_data(self) -> Any:
        self.fetches += 1
        if self.jwk_set_cache is not None:
            self.jwk_set_cache.put(self.jwks)
        return self.jwks


def claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    base = {
        "iss": ISSUER,
        "aud": "authenticated",
        "sub": AUTHOR,
        "exp": now + 3600,
        "iat": now,
        "aal": "aal2",
        "role": "authenticated",
        "email": "author@example.com",
        "session_id": "s-1",
    }
    return {k: v for k, v in {**base, **overrides}.items() if v is not None}


def es256(payload: dict[str, Any], key: Any = PRIVATE_KEY, kid: str = KID) -> str:
    return jwt.encode(payload, key, algorithm="ES256", headers={"kid": kid})


@pytest.fixture
def jwks_client() -> CountingJwksClient:
    return CountingJwksClient(public_jwks((KID, PRIVATE_KEY)))


@pytest.fixture
def verifier(jwks_client: CountingJwksClient) -> TokenVerifier:
    return TokenVerifier(SUPABASE_URL, jwks_client=jwks_client)


class FakeAuthors:
    """`authors` without a database. AUTHOR is the Admin."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.rows = {
            AUTHOR: AuthorRow("Nishant Sinha", is_admin=True, removed=False),
            COOK: AuthorRow("A Cook", is_admin=False, removed=False),
            REMOVED: AuthorRow("Gone", is_admin=False, removed=True),
        }

    def find(self, user_id: str) -> AuthorRow | None:
        if self.fail:
            raise psycopg.OperationalError("down")
        return self.rows.get(user_id)


def app(tmp_path: Path, verifier: TokenVerifier, authors: FakeAuthors | None = None) -> TestClient:
    auth = AdminAuth(verifier=verifier)
    return TestClient(
        create_app(web_dist=tmp_path, database=NO_DATABASE, auth=auth, authors=authors or FakeAuthors())
    )


@pytest.fixture
def client(tmp_path: Path, verifier: TokenVerifier) -> TestClient:
    return app(tmp_path, verifier)


def get_me(client: TestClient, token: str | None) -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return client.get("/recipes/api/admin/me", headers=headers)


# The verifier on its own.


def test_a_project_url_with_a_trailing_slash_still_accepts_its_tokens(jwks_client: CountingJwksClient) -> None:
    verifier = TokenVerifier(SUPABASE_URL + "/", jwks_client=jwks_client)

    assert verifier.verify(es256(claims()))["sub"] == AUTHOR


def test_a_valid_token_gives_its_claims(verifier: TokenVerifier) -> None:
    assert verifier.verify(es256(claims()))["sub"] == AUTHOR


def test_the_jwks_is_fetched_once_and_cached(
    verifier: TokenVerifier, jwks_client: CountingJwksClient
) -> None:
    for _ in range(5):
        verifier.verify(es256(claims()))

    assert jwks_client.fetches == 1


# The Admin API: 401 without a valid token.


def test_no_token_is_401(client: TestClient) -> None:
    response = get_me(client, None)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_a_non_bearer_authorization_header_is_401(client: TestClient) -> None:
    response = client.get("/recipes/api/admin/me", headers={"Authorization": "Basic abc"})

    assert response.status_code == 401


def hs256(payload: dict[str, Any]) -> str:
    secret = "a-shared-secret-at-least-32-bytes-long"
    return jwt.encode(payload, secret, algorithm="HS256", headers={"kid": KID})


def unsigned(payload: dict[str, Any]) -> str:
    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none', 'typ': 'JWT', 'kid': KID})}.{part(payload)}."


BAD_TOKENS: dict[str, Callable[[], str]] = {
    "garbage": lambda: "not-a-jwt",
    "expired": lambda: es256(claims(exp=int(time.time()) - 60)),
    "no exp": lambda: es256(claims(exp=None)),
    "wrong issuer": lambda: es256(claims(iss="https://other-ref.supabase.test/auth/v1")),
    "no issuer": lambda: es256(claims(iss=None)),
    "anon audience": lambda: es256(claims(aud="anon")),
    "no audience": lambda: es256(claims(aud=None)),
    "signed by another key": lambda: es256(claims(), key=OTHER_PRIVATE_KEY),
    "unknown key id": lambda: es256(claims(), kid="rotated-away"),
    "HS256 (shared secret)": lambda: hs256(claims()),
    "alg none": lambda: unsigned(claims()),
    "no sub": lambda: es256(claims(sub=None)),
}


@pytest.mark.parametrize("make_token", BAD_TOKENS.values(), ids=BAD_TOKENS.keys())
def test_an_invalid_token_is_401(client: TestClient, make_token: Callable[[], str]) -> None:
    response = get_me(client, make_token())

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


# 403 for a valid token that isn't an Author's, or is the Admin's without TOTP.


def test_the_admins_aal1_token_is_403(client: TestClient) -> None:
    response = get_me(client, es256(claims(aal="aal1")))

    assert response.status_code == 403
    assert "two-factor" in response.json()["detail"]


def test_a_token_without_aal_is_403(client: TestClient) -> None:
    assert get_me(client, es256(claims(aal=None))).status_code == 403


def test_a_token_of_someone_who_isnt_an_author_is_403(client: TestClient) -> None:
    response = get_me(client, es256(claims(sub=SOMEONE_ELSE)))

    assert response.status_code == 403
    assert response.json()["detail"] == "This account isn't an Author on this site."


def test_a_removed_authors_token_is_403(client: TestClient) -> None:
    assert get_me(client, es256(claims(sub=REMOVED, aal="aal1"))).status_code == 403


def test_the_admins_aal2_token_is_accepted(client: TestClient) -> None:
    response = get_me(client, es256(claims()))

    assert response.status_code == 200
    assert response.json() == {
        "user_id": AUTHOR,
        "email": "author@example.com",
        "byline": "Nishant Sinha",
        "is_admin": True,
    }
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("aal", ["aal1", "aal2"])
def test_another_authors_token_is_accepted_without_totp(client: TestClient, aal: str) -> None:
    response = get_me(client, es256(claims(sub=COOK, aal=aal)))

    assert response.status_code == 200
    assert response.json()["is_admin"] is False
    assert response.json()["byline"] == "A Cook"


def test_an_unreadable_authors_table_is_503(tmp_path: Path, verifier: TokenVerifier) -> None:
    client = app(tmp_path, verifier, FakeAuthors(fail=True))

    assert get_me(client, es256(claims())).status_code == 503


def test_an_unknown_admin_path_is_still_401_without_a_token(client: TestClient) -> None:
    # Unknown admin paths don't reveal what exists to someone who isn't signed in.
    assert get_me(client, None).status_code == 401
    assert client.get("/recipes/api/admin/nope").status_code == 401


# When the check can't run.


class UnreachableJwksClient(jwt.PyJWKClient):
    def fetch_data(self) -> Any:
        raise jwt.PyJWKClientConnectionError("Fail to fetch data from the url")


def test_an_unreachable_jwks_is_503_not_401(tmp_path: Path) -> None:
    verifier = TokenVerifier(
        SUPABASE_URL, jwks_client=UnreachableJwksClient(f"{ISSUER}/.well-known/jwks.json")
    )
    client = app(tmp_path, verifier)

    assert get_me(client, es256(claims())).status_code == 503


@pytest.mark.parametrize(
    "env",
    [{}, {"SUPABASE_PUBLISHABLE_KEY": "pk"}],
    ids=["nothing", "no SUPABASE_URL"],
)
def test_admin_routes_are_503_when_not_configured(tmp_path: Path, env: dict[str, str]) -> None:
    auth = AdminAuth.from_env(env)
    client = TestClient(create_app(web_dist=tmp_path, database=NO_DATABASE, auth=auth, authors=FakeAuthors()))

    assert get_me(client, es256(claims())).status_code == 503


# The public sign-in config for the web app.


def test_auth_config_gives_the_web_app_the_project_url_and_publishable_key(
    tmp_path: Path,
) -> None:
    env = {"SUPABASE_URL": SUPABASE_URL, "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_test"}
    auth = AdminAuth.from_env(env)
    client = TestClient(create_app(web_dist=tmp_path, database=NO_DATABASE, auth=auth))

    response = client.get("/recipes/api/auth-config")

    assert response.status_code == 200
    assert response.json() == {
        "supabaseUrl": SUPABASE_URL,
        "supabasePublishableKey": "sb_publishable_test",
    }


def test_auth_config_gives_the_turnstile_site_key_when_set(tmp_path: Path) -> None:
    env = {
        "SUPABASE_URL": SUPABASE_URL,
        "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_test",
        "TURNSTILE_SITE_KEY": "1x00000000000000000000AA",
    }
    auth = AdminAuth.from_env(env)
    client = TestClient(create_app(web_dist=tmp_path, database=NO_DATABASE, auth=auth))

    response = client.get("/recipes/api/auth-config")

    assert response.status_code == 200
    assert response.json() == {
        "supabaseUrl": SUPABASE_URL,
        "supabasePublishableKey": "sb_publishable_test",
        "turnstileSiteKey": "1x00000000000000000000AA",
    }


def test_auth_config_leaves_out_an_empty_turnstile_site_key(tmp_path: Path) -> None:
    env = {
        "SUPABASE_URL": SUPABASE_URL,
        "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_test",
        "TURNSTILE_SITE_KEY": "",
    }
    auth = AdminAuth.from_env(env)
    client = TestClient(create_app(web_dist=tmp_path, database=NO_DATABASE, auth=auth))

    assert "turnstileSiteKey" not in client.get("/recipes/api/auth-config").json()


def test_auth_config_is_503_when_not_configured(tmp_path: Path) -> None:
    auth = AdminAuth.from_env({})
    client = TestClient(create_app(web_dist=tmp_path, database=NO_DATABASE, auth=auth))

    assert client.get("/recipes/api/auth-config").status_code == 503


# `optional_author` (spec-reader-chat §5.1): anonymous without a header, else as strict as
# `require_author`. A small app of its own, so no chat route is needed.


def optional_client(verifier: TokenVerifier | None, authors: FakeAuthors | None = None) -> TestClient:
    small = FastAPI()
    small.state.auth = AdminAuth(verifier=verifier)
    small.state.authors = authors or FakeAuthors()

    @small.get("/who", include_in_schema=False)
    def who(author: OptionalAuthorDep) -> dict[str, Any]:
        if author is None:
            return {"anonymous": True}
        return {"user_id": author.user_id, "is_admin": author.is_admin}

    return TestClient(small)


def who(client: TestClient, token: str | None) -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return client.get("/who", headers=headers)


def test_optional_no_header_is_anonymous_even_with_sign_in_unconfigured() -> None:
    response = who(optional_client(None), None)

    assert response.status_code == 200
    assert response.json() == {"anonymous": True}


def test_optional_a_header_with_sign_in_unconfigured_is_503() -> None:
    assert who(optional_client(None), es256(claims())).status_code == 503


@pytest.mark.parametrize("make_token", BAD_TOKENS.values(), ids=BAD_TOKENS.keys())
def test_optional_a_bad_token_is_401_never_anonymous(verifier: TokenVerifier, make_token: Callable[[], str]) -> None:
    response = who(optional_client(verifier), make_token())

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_optional_someone_who_isnt_an_author_is_403(verifier: TokenVerifier) -> None:
    response = who(optional_client(verifier), es256(claims(sub=SOMEONE_ELSE)))

    assert response.status_code == 403
    assert response.json()["detail"] == "This account isn't an Author on this site."


def test_optional_a_removed_author_is_403(verifier: TokenVerifier) -> None:
    assert who(optional_client(verifier), es256(claims(sub=REMOVED))).status_code == 403


def test_optional_the_admin_at_aal1_is_403(verifier: TokenVerifier) -> None:
    response = who(optional_client(verifier), es256(claims(aal="aal1")))

    assert response.status_code == 403
    assert "two-factor" in response.json()["detail"]


def test_optional_an_unreachable_jwks_is_503() -> None:
    verifier = TokenVerifier(
        SUPABASE_URL, jwks_client=UnreachableJwksClient(f"{ISSUER}/.well-known/jwks.json")
    )

    assert who(optional_client(verifier), es256(claims())).status_code == 503


def test_optional_an_unreadable_authors_table_is_503(verifier: TokenVerifier) -> None:
    assert who(optional_client(verifier, FakeAuthors(fail=True)), es256(claims())).status_code == 503


def test_optional_a_valid_token_gives_the_author(verifier: TokenVerifier) -> None:
    assert who(optional_client(verifier), es256(claims(sub=COOK, aal="aal1"))).json() == {
        "user_id": COOK,
        "is_admin": False,
    }
    assert who(optional_client(verifier), es256(claims())).json() == {"user_id": AUTHOR, "is_admin": True}
