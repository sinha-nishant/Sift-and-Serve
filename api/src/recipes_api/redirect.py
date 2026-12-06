"""The app on port 80: answers Let's Encrypt's challenge, and sends everything else to HTTPS.

Spec §2: uvicorn listens on 80 only to redirect to HTTPS (and for certbot's webroot challenge).
"""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response

from recipes_api.acme import acme_challenge_router, acme_webroot_from_env

HTTP_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def https_url(host: str, raw_path: bytes, query_string: bytes) -> str:
    """The same URL over HTTPS on the default port. `host` is a Host header value."""
    if host.startswith("["):  # IPv6 literal, e.g. [2600:1f18::1]:80
        hostname = host[: host.index("]") + 1]
    else:
        hostname = host.split(":", 1)[0]
    url = f"https://{hostname}{raw_path.decode('latin-1')}"
    if query_string:
        url += "?" + query_string.decode("latin-1")
    return url


def create_redirect_app(acme_webroot: Path | None = None) -> FastAPI:
    if acme_webroot is None:
        acme_webroot = acme_webroot_from_env()

    app = FastAPI(title="Recipes HTTP", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(acme_challenge_router(acme_webroot))

    @app.api_route("/{path:path}", methods=HTTP_METHODS, include_in_schema=False)
    def to_https(request: Request) -> Response:
        host = request.headers.get("host", "")
        if not host or (host.startswith("[") and "]" not in host):
            return PlainTextResponse("Bad Request: no Host header", status_code=400)
        url = https_url(host, request.scope["raw_path"], request.scope["query_string"])
        return RedirectResponse(url, status_code=301)

    return app
