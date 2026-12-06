"""Let's Encrypt's HTTP-01 challenge, answered from certbot's webroot (spec §2).

Certbot (`certbot certonly --webroot -w <webroot>`) writes each challenge to
`<webroot>/.well-known/acme-challenge/<token>`; Let's Encrypt fetches it over port 80.
"""

import os
import re
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, PlainTextResponse, Response

ACME_PATH = "/.well-known/acme-challenge"

# Tokens are base64url (RFC 8555 §8.3): no dots or slashes reach the filesystem. The route
# takes any path so nothing under the challenge folder is ever redirected.
TOKEN = re.compile(r"[A-Za-z0-9_-]+")


def acme_webroot_from_env() -> Path:
    return Path(os.environ.get("ACME_WEBROOT", "/acme"))


def acme_challenge_router(webroot: Path) -> APIRouter:
    challenges = webroot / ".well-known" / "acme-challenge"
    router = APIRouter()

    @router.get(ACME_PATH + "/{token:path}", include_in_schema=False)
    def acme_challenge(token: str) -> Response:
        path = challenges / token
        if not TOKEN.fullmatch(token) or not path.is_file():
            return PlainTextResponse("Not Found", status_code=404)
        return FileResponse(path, media_type="text/plain")

    return router
