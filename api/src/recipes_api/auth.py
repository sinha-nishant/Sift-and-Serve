"""An Author's sign-in, as FastAPI sees it (spec §10, §17).

The web app signs an Author in with Supabase Auth (email and password; the Admin adds TOTP) and
sends the session's access token as `Authorization: Bearer <token>`. FastAPI never calls
Supabase to check it: `TokenVerifier` verifies it locally against the project's JWKS (its
public signing keys), accepting only ES256 tokens from the project's issuer with
`aud = authenticated` and an `exp`. `require_author` then looks `sub` up in the `authors` table
(`Authors`): the Admin must be at `aal2` (TOTP done); any other Author's `aal1` is enough. An
invited user's first request accepts their Invitation and makes them an Author.

- No token, or one that fails verification: 401.
- A valid token that isn't an Author's (or a removed one's), or the Admin's at `aal1`: 403.
- The check can't run (not configured, JWKS or database unreachable): 503, never a pass.

PyJWKClient caches the JWKS for `JWKS_CACHE_SECONDS` and refetches once (after a cooldown) when
a token names a key it hasn't seen, which covers Supabase's key rotation. It is thread-safe;
the routes run in FastAPI's thread pool.

Environment: SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY (public by design; the
web app gets it from `/recipes/api/auth-config`). The secret key is not used here. Optional:
TURNSTILE_SITE_KEY, the public Cloudflare Turnstile site key for Supabase Auth's CAPTCHA, also
served by `/recipes/api/auth-config`; unset, the sign-in form shows no widget.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Protocol

import jwt
import psycopg
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger("uvicorn.error")

SUPABASE_URL = "SUPABASE_URL"
SUPABASE_PUBLISHABLE_KEY = "SUPABASE_PUBLISHABLE_KEY"
TURNSTILE_SITE_KEY = "TURNSTILE_SITE_KEY"

ALGORITHMS = ["ES256"]
AUDIENCE = "authenticated"
# Supabase's own edge caches the JWKS for 10 minutes; keep ours no longer than that.
JWKS_CACHE_SECONDS = 600


class InvalidToken(Exception):
    """The token isn't a valid access token from this project."""


class AuthUnavailable(Exception):
    """The token can't be checked right now (the JWKS couldn't be fetched)."""


class TokenVerifier:
    """Verifies Supabase access tokens against the project's JWKS."""

    def __init__(self, supabase_url: str, jwks_client: jwt.PyJWKClient | None = None) -> None:
        self.issuer = supabase_url.rstrip("/") + "/auth/v1"
        self.jwks_url = self.issuer + "/.well-known/jwks.json"
        self._jwks = jwks_client or jwt.PyJWKClient(
            self.jwks_url, lifespan=JWKS_CACHE_SECONDS, timeout=5
        )

    def verify(self, token: str) -> dict[str, Any]:
        """The token's claims. Raises InvalidToken or AuthUnavailable."""
        try:
            key = self._jwks.get_signing_key_from_jwt(token)
        except jwt.PyJWKClientConnectionError as exc:
            raise AuthUnavailable("couldn't fetch the JWKS") from exc
        except (jwt.PyJWKClientError, jwt.InvalidTokenError) as exc:
            # A malformed token, or a key id the JWKS doesn't have.
            raise InvalidToken(str(exc)) from exc
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                audience=AUDIENCE,
                issuer=self.issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.InvalidTokenError as exc:
            raise InvalidToken(str(exc)) from exc
        return claims


@dataclass(frozen=True)
class AdminAuth:
    """What the Admin API's check needs. A missing part makes admin routes answer 503."""

    verifier: TokenVerifier | None
    supabase_url: str | None = None
    publishable_key: str | None = None
    turnstile_site_key: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "AdminAuth":
        url = env.get(SUPABASE_URL) or None
        return cls(
            verifier=TokenVerifier(url) if url else None,
            supabase_url=url,
            publishable_key=env.get(SUPABASE_PUBLISHABLE_KEY) or None,
            turnstile_site_key=env.get(TURNSTILE_SITE_KEY) or None,
        )


@dataclass(frozen=True)
class Author:
    """The signed-in Author. `is_admin`: the site owner, who can change any Recipe."""

    user_id: str
    email: str | None
    byline: str = ""
    is_admin: bool = False


@dataclass(frozen=True)
class AuthorRow:
    byline: str
    is_admin: bool
    removed: bool


class Authors(Protocol):
    """Who may use the Kitchen: the `authors` table (`DatabaseAuthors`), or a fake in tests."""

    def find(self, user_id: str) -> AuthorRow | None:
        """The Author with this user id, accepting their open Invitation first if they have one
        and aren't an Author yet (or were removed). None if they are neither. Raises psycopg.Error."""
        ...


class DatabaseAuthors:
    def __init__(self, database: Any) -> None:
        self._database = database

    def find(self, user_id: str) -> AuthorRow | None:
        with self._database.connection() as conn:
            row = conn.execute(
                "select byline, is_admin, removed_at is not null from authors where user_id = %s",
                (user_id,),
            ).fetchone()
            if row is None or row[2]:
                row = _accept_invitation(conn, user_id) or row
        return None if row is None else AuthorRow(byline=row[0], is_admin=row[1], removed=row[2])


def _accept_invitation(conn: Any, user_id: str) -> tuple[str, bool, bool] | None:
    """An invited user's first request (spec §17 Sign-in): their open Invitation is accepted
    and their `authors` row made with its byline (a removed Author's comes back with it). None
    without an open Invitation."""
    invitation = conn.execute(
        "update invitations set accepted_at = now()"
        " where user_id = %s and accepted_at is null and revoked_at is null returning byline",
        (user_id,),
    ).fetchone()
    if invitation is None:
        return None
    conn.execute(
        "insert into authors (user_id, byline) values (%s, %s)"
        " on conflict (user_id) do update set byline = excluded.byline, removed_at = null",
        (user_id, invitation[0]),
    )
    logger.info("Invitation accepted: %s is now an Author", user_id)
    return (invitation[0], False, False)


NOT_AN_AUTHOR = "This account isn't an Author on this site."
ONLY_THE_ADMIN = "Only the Admin can do that."

_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def _signed_in(request: Request, token: str) -> Author:
    """The Author a bearer token belongs to, with `require_author`'s answers: 401 for a bad or
    expired token; 403 for no Author row, a removed Author, or the Admin before TOTP; 503 when
    the check can't run."""
    auth: AdminAuth = request.app.state.auth
    if auth.verifier is None:
        logger.error("Sign-in check refused: set %s", SUPABASE_URL)
        raise HTTPException(503, "Sign-in isn't configured on the server.")
    try:
        claims = auth.verifier.verify(token)
    except AuthUnavailable:
        logger.warning("Sign-in check refused: couldn't fetch the Supabase JWKS")
        raise HTTPException(503, "Can't check sign-ins right now. Try again shortly.") from None
    except InvalidToken:
        raise _unauthorized("Your sign-in has expired or isn't valid. Sign in again.") from None
    authors: Authors = request.app.state.authors
    try:
        row = authors.find(claims["sub"])
    except psycopg.Error as exc:
        logger.warning("Sign-in check refused: authors unreadable: %s", type(exc).__name__)
        raise HTTPException(503, "Can't reach the database. Try again shortly.") from None
    if row is None or row.removed:
        raise HTTPException(403, NOT_AN_AUTHOR)
    if row.is_admin and claims.get("aal") != "aal2":
        raise HTTPException(403, "Finish signing in with your two-factor code.")
    email = claims.get("email")
    return Author(
        user_id=claims["sub"],
        email=email if isinstance(email, str) else None,
        byline=row.byline,
        is_admin=row.is_admin,
    )


def require_author(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Author:
    """FastAPI dependency for every Kitchen API route: an Author (the Admin with TOTP)."""
    auth: AdminAuth = request.app.state.auth
    if auth.verifier is None:
        logger.error("Admin API refused: set %s", SUPABASE_URL)
        raise HTTPException(503, "Sign-in isn't configured on the server.")
    if credentials is None:
        raise _unauthorized("Sign in first.")
    return _signed_in(request, credentials.credentials)


def optional_author(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Author | None:
    """For routes anyone may call (Recipe chat, spec-reader-chat §5.1): None without an
    `Authorization` header, checked first so anonymous callers work even where sign-in isn't
    configured. With one, exactly `require_author`'s checks and answers: a bad, expired or
    refused token is a 401 or 403, never silently anonymous. A header that isn't a Bearer one
    counts as none (`HTTPBearer` reads it so)."""
    if credentials is None:
        return None
    return _signed_in(request, credentials.credentials)


def require_admin(author: Annotated[Author, Depends(require_author)]) -> Author:
    """For the Admin's own routes (Invitations, Waitlist requests, Authors, Category renames)."""
    if not author.is_admin:
        raise HTTPException(403, ONLY_THE_ADMIN)
    return author


AuthorDep = Annotated[Author, Depends(require_author)]
AdminDep = Annotated[Author, Depends(require_admin)]
OptionalAuthorDep = Annotated[Author | None, Depends(optional_author)]
