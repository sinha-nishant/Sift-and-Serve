"""The Author's sign-in, as FastAPI sees it (spec §10).

The web app signs the Author in with Supabase Auth (email and password, then TOTP) and sends
the session's access token as `Authorization: Bearer <token>`. FastAPI never calls Supabase to
check it: `TokenVerifier` verifies it locally against the project's JWKS (its public signing
keys), accepting only ES256 tokens from the project's issuer with `aud = authenticated` and an
`exp`. `require_author` then demands `aal2` (TOTP done) and `sub == AUTHOR_USER_ID`.

- No token, or one that fails verification: 401.
- A valid token that is `aal1`, or another user's: 403.
- The check can't run (not configured, JWKS unreachable): 503, never a pass.

PyJWKClient caches the JWKS for `JWKS_CACHE_SECONDS` and refetches once (after a cooldown) when
a token names a key it hasn't seen, which covers Supabase's key rotation. It is thread-safe;
the routes run in FastAPI's thread pool.

Environment: SUPABASE_URL, AUTHOR_USER_ID, and SUPABASE_PUBLISHABLE_KEY (public by design; the
web app gets it from `/recipes/api/auth-config`). The secret key is not used here. Optional:
TURNSTILE_SITE_KEY, the public Cloudflare Turnstile site key for Supabase Auth's CAPTCHA, also
served by `/recipes/api/auth-config`; unset, the sign-in form shows no widget.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger("uvicorn.error")

SUPABASE_URL = "SUPABASE_URL"
SUPABASE_PUBLISHABLE_KEY = "SUPABASE_PUBLISHABLE_KEY"
AUTHOR_USER_ID = "AUTHOR_USER_ID"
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
    author_user_id: str | None
    supabase_url: str | None = None
    publishable_key: str | None = None
    turnstile_site_key: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "AdminAuth":
        url = env.get(SUPABASE_URL) or None
        return cls(
            verifier=TokenVerifier(url) if url else None,
            author_user_id=env.get(AUTHOR_USER_ID) or None,
            supabase_url=url,
            publishable_key=env.get(SUPABASE_PUBLISHABLE_KEY) or None,
            turnstile_site_key=env.get(TURNSTILE_SITE_KEY) or None,
        )


@dataclass(frozen=True)
class Author:
    user_id: str
    email: str | None


_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def require_author(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Author:
    """FastAPI dependency for every Admin API route: the Author, signed in with TOTP."""
    auth: AdminAuth = request.app.state.auth
    if auth.verifier is None or auth.author_user_id is None:
        logger.error("Admin API refused: set %s and %s", SUPABASE_URL, AUTHOR_USER_ID)
        raise HTTPException(503, "Sign-in isn't configured on the server.")
    if credentials is None:
        raise _unauthorized("Sign in first.")
    try:
        claims = auth.verifier.verify(credentials.credentials)
    except AuthUnavailable:
        logger.warning("Admin API refused: couldn't fetch the Supabase JWKS")
        raise HTTPException(503, "Can't check sign-ins right now. Try again shortly.") from None
    except InvalidToken:
        raise _unauthorized("Your sign-in has expired or isn't valid. Sign in again.") from None
    if claims.get("aal") != "aal2":
        raise HTTPException(403, "Finish signing in with your two-factor code.")
    if claims["sub"] != auth.author_user_id:
        raise HTTPException(403, "Only the Author can use the Admin area.")
    email = claims.get("email")
    return Author(user_id=claims["sub"], email=email if isinstance(email, str) else None)


AuthorDep = Annotated[Author, Depends(require_author)]
