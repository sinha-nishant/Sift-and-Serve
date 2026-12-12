"""Recipe chat's Reader API (spec-reader-chat §5), under `/recipes/api/recipes/{slug}/chat`,
for published Recipes only. Every route is the Reader API's, so `rate_limit.ReaderLimit`'s 60
requests a minute per IP covers it with no wiring.

- `GET .../chat/config`: for everyone, signed in or not. Whether chat shows (the kill switch
  is on and chat's keys are set), Turnstile's site key when it does, and the caller's calls in
  the last 24 hours: the account's when signed in, else the IP's; null for the Admin, who is
  exempt. A refused token is a 401 or 403 (`optional_author`), never silently anonymous.
"""

import logging
from typing import Any

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from recipes_api import chat_limits, chat_settings, replies
from recipes_api.auth import OptionalAuthorDep
from recipes_api.chat_settings import ChatConfig
from recipes_api.db import Database
from recipes_api.reader import published_recipe_id

logger = logging.getLogger("uvicorn.error")

NO_STORE = {"Cache-Control": "no-store"}
NO_SUCH_RECIPE = "No such recipe."
DATABASE_DOWN = "Can't reach the database. Try again shortly."

chat_api = APIRouter(responses=replies.ERRORS)


def _counts(conn: Any, config: ChatConfig, account_id: str | None, host: str | None) -> dict[str, Any]:
    """The day's counts for a signed-in account, or for an anonymous caller's IP. Without the
    signing key there is no IP key to count by, so an anonymous caller's count is 0."""
    if account_id is not None:
        used = chat_limits.day_used(conn, account_id=account_id)
        free_in = chat_limits.next_free_in_hours(conn, account_id=account_id)
    elif config.signing_key is not None:
        client = chat_limits.client_hmac(config.signing_key, host)
        used = chat_limits.day_used(conn, client=client)
        free_in = chat_limits.next_free_in_hours(conn, client=client)
    else:
        used, free_in = 0, None
    return {"day_used": used, "day_limit": chat_limits.DAY_LIMIT, "next_free_in_hours": free_in}


@chat_api.get("/recipes/{slug}/chat/config", response_model=replies.ChatAvailability)
def chat_config(slug: str, request: Request, author: OptionalAuthorDep) -> JSONResponse:
    database: Database = request.app.state.database
    config: ChatConfig = request.app.state.chat_config
    host = request.client.host if request.client else None
    try:
        with database.connection() as conn:
            if published_recipe_id(conn, slug) is None:
                return JSONResponse({"detail": NO_SUCH_RECIPE}, 404, headers=NO_STORE)
            available = config.configured and chat_settings.enabled(conn)
            if author is not None and author.is_admin:
                counts: dict[str, Any] = {"day_used": None, "day_limit": None, "next_free_in_hours": None}
            else:
                counts = _counts(conn, config, author.user_id if author else None, host)
    except psycopg.Error as exc:
        logger.warning("Chat config: database unreachable: %s", type(exc).__name__)
        return JSONResponse({"detail": DATABASE_DOWN}, 503, headers=NO_STORE)
    reply = {"available": available, "siteKey": config.site_key if available else None, **counts}
    return JSONResponse(reply, headers=NO_STORE)
