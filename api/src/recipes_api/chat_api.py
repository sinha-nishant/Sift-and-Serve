"""Recipe chat's Reader API (spec-reader-chat §5), under `/recipes/api/recipes/{slug}/chat`,
for published Recipes only. Every route is the Reader API's, so `rate_limit.ReaderLimit`'s 60
requests a minute per IP covers it with no wiring.

- `GET .../chat/config`: for everyone, signed in or not. Whether chat shows (the kill switch
  is on and chat's keys are set), Turnstile's site key when it does, and the caller's calls in
  the last 24 hours: the account's when signed in, else the IP's; null for the Admin, who is
  exempt. A refused token is a 401 or 403 (`optional_author`), never silently anonymous.
- `POST .../chat`: one turn (a typed message or a tapped Option), streamed as the AI SDK's UI
  message stream (`chat_turn.turn_parts`). Everything that can still be a JSON error (§5.5) is
  decided in `prepare_turn`, a dependency, before the response starts: the Recipe, the body, the
  chat (a signed-in account's open chat, or an anonymous chat's signed blob or key), the Option
  tapped, the limits, Turnstile on a chat's first message, the counted `chat_calls` row, and the
  AI call's first event (a 402 or an exhausted 429 then is JSON, and the call free). It raises
  `Answered` with the JSON reply, which `answered` (registered in `main.create_app`) sends.
- `GET .../chat` (signed in): the open chat as `useChat`'s messages, its Versions and state.
- `DELETE .../chat` (signed in): Start over.
- `GET .../chat/page` (signed in) and `POST .../chat/page` (anonymous, the blob in the body): the
  Recipe page built from the chat's Version and copy (`chat_page`). An expired blob still renders.
"""

import logging
from collections.abc import AsyncIterable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import anyio
import psycopg
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import AfterValidator, BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from recipes_api import ai_usage, chat_blob, chat_limits, chat_settings, chat_store, replies
from recipes_api import chat_stream as ui
from recipes_api.ai import AIBudgetReached
from recipes_api.auth import Author, OptionalAuthorDep
from recipes_api.chat_ai import BUSY, AIRateLimited, ChatAI
from recipes_api.chat_edits import has_edits, new_copy, new_level_states
from recipes_api.chat_limits import Caller, ChatRefused
from recipes_api.chat_page import View, chat_page, levels_of, version_recipe
from recipes_api.chat_prompt import offered_scales
from recipes_api.chat_rewrite import refusal, rewrite_parts, rewrite_prompt
from recipes_api.chat_settings import ChatConfig
from recipes_api.chat_turn import (
    INTERRUPTED,
    RESTING,
    AnonymousKeeper,
    Ask,
    ChatState,
    DatabaseLedger,
    Keeper,
    Turn,
    open_call,
    prompt,
    tappable,
    turn_parts,
)
from recipes_api.db import Database
from recipes_api.demo import Verifier
from recipes_api.photos import PhotoStore, photo_urls
from recipes_api.reader import byline, published_recipe_id
from recipes_api.techniques import TechniqueLabeller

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


# ---------- the chat's routes (§5.2) ----------

MAX_MESSAGE = 500
SIGN_IN_FIRST = "Sign in first."
TOO_LONG = f"Keep your message to {MAX_MESSAGE} characters."
EMPTY = "Type a message first."
UNKNOWN_OPTION = "That Option can't be tapped now."
NOT_OFFERED = "That Level or Scale isn't available for this Recipe."
BAD_BLOB = "This chat can't be read. Start over to begin a new one."
CHAT_EXPIRED = "This chat has ended. Start over to begin a new one."
NO_CHAT = "No chat on this Recipe."
NO_TARGET = "Name the Level to rewrite."


class Answered(Exception):
    """A JSON reply decided before a chat's stream started (§5.5); `answered` sends it."""

    def __init__(self, response: JSONResponse) -> None:
        super().__init__(response.status_code)
        self.response = response


async def answered(_request: Request, exc: Exception) -> Response:
    """`main.create_app`'s handler for `Answered`."""
    assert isinstance(exc, Answered)
    return exc.response


def _refuse(status: int, detail: str, extra: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Answered:
    return Answered(JSONResponse({"detail": detail, **(extra or {})}, status, headers={**NO_STORE, **(headers or {})}))


def _refused(refused: ChatRefused) -> Answered:
    headers = {"Retry-After": str(refused.retry_after)} if refused.retry_after is not None else None
    return _refuse(refused.status, refused.detail, refused.extra, headers)


def _factor(value: float) -> float:
    if value not in (0.5, 1.0, 2.0):
        raise ValueError("scale is 0.5, 1 or 2")
    return float(value)


Factor = Annotated[float, AfterValidator(_factor)]
Level = Literal["beginner", "hobbyist", "expert"]


class ChatAsk(BaseModel):
    """`POST .../chat`'s body (§5.2): a typed `text`, a tapped `option`, or a Level rewrite of
    `target_level`, at the Level and Scale the Reader is looking at. `turnstile` on a chat's
    first message; an anonymous chat's later calls carry its `blob`, or the `chat_key` while it
    has none."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["message", "tap", "rewrite"]
    text: str | None = None
    option: str | None = None
    target_level: Level | None = None
    level: Level
    scale: Factor
    turnstile: str | None = None
    blob: str | None = None
    chat_key: str | None = None


class ChatPageAsk(BaseModel):
    """`POST .../chat/page`'s body: an anonymous chat's blob, and the page's choices."""

    model_config = ConfigDict(extra="forbid")

    blob: str
    level: Level = "hobbyist"
    scale: Factor = 1.0
    grams: bool = True
    view: View = "changed"


def _gate(request: Request) -> tuple[ChatConfig, ChatAI, Verifier]:
    """Chat's keys and clients, or 503: without them chat is off whatever the switch says."""
    config: ChatConfig = request.app.state.chat_config
    ai: ChatAI | None = getattr(request.app.state, "chat_ai", None)
    verifier: Verifier | None = getattr(request.app.state, "chat_verifier", None)
    if not config.configured or ai is None or verifier is None:
        raise _refuse(503, chat_limits.NOT_AVAILABLE)
    return config, ai, verifier


def _host(request: Request) -> str | None:
    # The socket peer, never a proxy header (rate_limit.py).
    return request.client.host if request.client else None


@dataclass
class _Prepared:
    """What `prepare_turn` read from the database before the limits and Turnstile."""

    recipe_id: int
    caller: Caller
    state: ChatState
    chat_key: str | None
    first: bool
    chat_id: int | None = None
    # The signed-in chat's `revision` when its copy was read here: the turn's write checks it.
    # A chat read() didn't find starts at 0, so one another call opened (and wrote) since fails.
    revision: int = 0


def _ask_of(body: ChatAsk) -> Ask:
    if body.kind == "message":
        text = (body.text or "").strip()
        if not text:
            raise _refuse(400, EMPTY)
        if len(text) > MAX_MESSAGE:
            raise _refuse(400, TOO_LONG)
        return Ask("message", text, body.level, body.scale)
    if body.kind == "rewrite":
        if body.target_level is None:
            raise _refuse(400, NO_TARGET)
        return Ask("rewrite", body.target_level, body.level, body.scale, body.target_level)
    if not body.option:
        raise _refuse(400, UNKNOWN_OPTION)
    return Ask("tap", body.option, body.level, body.scale)


def _fresh_state(conn: Any, recipe_id: int) -> ChatState:
    """A new chat's state, at the Recipe's live Version."""
    live = chat_store.live_version(conn, recipe_id)
    found = None if live is None else chat_store.version(conn, recipe_id, live.id)
    if found is None or found.content is None:
        raise _refuse(404, NO_SUCH_RECIPE)
    return ChatState(found.id, found.content, new_copy(found.content), new_level_states(), [])


def _signed_in_chat(conn: Any, author: Author, recipe_id: int) -> _Prepared:
    caller = Caller.signed_in(author.user_id, is_admin=author.is_admin)
    chat = chat_store.open_chat(conn, author.user_id, recipe_id)
    if chat is None:
        return _Prepared(recipe_id, caller, _fresh_state(conn, recipe_id), None, True)
    found = chat_store.version(conn, recipe_id, chat.version_id)
    assert found is not None and found.content is not None
    turns = chat_store.turns(conn, chat.id)
    state = ChatState(found.id, found.content, chat.copy, chat.level_states, turns)
    return _Prepared(recipe_id, caller, state, str(chat.id), not turns, chat.id, chat.revision)


def _verified_blob(blob: str, key: str) -> dict[str, Any]:
    try:
        return chat_blob.verify(blob, key)
    except chat_blob.BadBlob:
        raise _refuse(400, BAD_BLOB) from None


def _live_key(conn: Any, chat_key: str, *, signed: bool) -> None:
    """An anonymous chat key with a call, minted less than 24 hours ago (§5.4). A signed blob's
    key with no call left is long expired: the startup sweep deletes anonymous rows after 30
    days. An unsigned key with none can't be read."""
    started = chat_blob.first_started_at(conn, chat_key)
    if started is None and signed:
        raise _refuse(400, CHAT_EXPIRED, {"code": "chat_expired"})
    if started is None:
        raise _refuse(400, BAD_BLOB)
    if chat_blob.expired(started, chat_blob.now(conn)):
        raise _refuse(400, CHAT_EXPIRED, {"code": "chat_expired"})


def _anonymous_chat(conn: Any, body: ChatAsk, config: ChatConfig, host: str | None, recipe_id: int) -> _Prepared:
    assert config.signing_key is not None
    caller = Caller.anonymous(chat_limits.client_hmac(config.signing_key, host), host)
    if body.blob:
        payload = _verified_blob(body.blob, config.signing_key)
        chat_key: str = payload["chat_key"]
        _live_key(conn, chat_key, signed=True)
        found = chat_store.version(conn, recipe_id, payload["version_id"])
        if found is None or found.content is None:
            raise _refuse(400, BAD_BLOB)
        state = ChatState(found.id, found.content, payload["copy"], payload["level_states"], list(payload["turns"]))
        return _Prepared(recipe_id, caller, state, chat_key, not state.turns)
    if body.chat_key:
        # The chat's first call failed before any blob: it has a key but no turn.
        _live_key(conn, body.chat_key, signed=False)
        return _Prepared(recipe_id, caller, _fresh_state(conn, recipe_id), body.chat_key, True)
    return _Prepared(recipe_id, caller, _fresh_state(conn, recipe_id), None, True)


def _label_techniques(request: Request, state: ChatState) -> None:
    """A Version from before Technique spans (or whose pass failed) gets them in the background,
    for this chat's later turns (techniques.py). Never makes the turn wait or fail."""
    labeller: TechniqueLabeller | None = getattr(request.app.state, "techniques", None)
    if labeller is not None:
        labeller.ensure(state.version_id, state.content)


async def prepare_turn(
    slug: str, body: ChatAsk, request: Request, response: Response, author: OptionalAuthorDep
) -> Turn:
    """Everything before `POST .../chat`'s stream (§5.5, §10.2), each refusal raised as
    `Answered`. Returns the started turn, its AI call open and its first event in hand."""
    config, ai, verifier = _gate(request)
    database: Database = request.app.state.database
    host = _host(request)
    ask = _ask_of(body)
    if ai.resting():
        raise _refuse(503, RESTING)

    def read() -> _Prepared:
        with database.connection() as conn:
            recipe_id = published_recipe_id(conn, slug)
            if recipe_id is None:
                raise _refuse(404, NO_SUCH_RECIPE)
            if author is not None:
                prepared = _signed_in_chat(conn, author, recipe_id)
            else:
                prepared = _anonymous_chat(conn, body, config, host, recipe_id)
            content = prepared.state.content
            if ask.factor not in offered_scales(content) or ask.level not in levels_of(version_recipe(content)):
                raise _refuse(400, NOT_OFFERED)
            if ask.kind == "tap" and ask.text not in tappable(prepared.state.turns):
                raise _refuse(400, UNKNOWN_OPTION)
            if ask.kind == "rewrite":
                # Never a chat's first call, so never Turnstile (§10.1).
                if ask.target not in levels_of(version_recipe(content)):
                    raise _refuse(400, NOT_OFFERED)
                why = refusal(prepared.state, ask.target)
                if why is not None:
                    raise _refuse(400, why)
            chat_limits.check(conn, prepared.caller, prepared.chat_key)
            return prepared

    def start(prepared: _Prepared) -> chat_limits.Started:
        with database.connection() as conn:
            return chat_limits.start_call(
                conn,
                prepared.caller,
                kind=ask.kind,
                chat_key=prepared.chat_key,
                recipe_id=prepared.recipe_id,
                version_id=prepared.state.version_id,
                level=ask.level,
            )

    try:
        prepared = await run_in_threadpool(read)
        _label_techniques(request, prepared.state)
        if prepared.first:
            await chat_limits.verify_turnstile(verifier, body.turnstile or "", host)
        started = await run_in_threadpool(start, prepared)
    except ChatRefused as refused:
        raise _refused(refused) from None
    except psycopg.Error as exc:
        logger.warning("Chat: database unreachable: %s", type(exc).__name__)
        raise _refuse(503, DATABASE_DOWN) from None

    # The counted `running` row is committed: from here, anything that stops the turn before
    # its stream ends the call free (a server error is free, §10.3), so it leaves no 409.
    state = prepared.state
    ledger = DatabaseLedger(database, prepared.caller)
    on_out_of_credits = request.app.state.announcements.out_of_credits

    async def end_free() -> None:
        with anyio.CancelScope(shield=True):
            try:
                await ledger.end_call(started.call_id, "failed", counted=False, cost=None, output_tokens=None)
            except Exception as db_exc:
                logger.warning("Chat call %s: couldn't end it: %s", started.call_id, type(db_exc).__name__)

    try:
        p = rewrite_prompt(state, ask.target, ask.factor) if ask.kind == "rewrite" and ask.target else prompt(state, ask)
        kind = "chat.rewrite" if ask.kind == "rewrite" and ask.target else "chat"
        with ai_usage.scope(kind=kind, recipe_id=prepared.recipe_id, version_id=state.version_id):
            opened = await open_call(ai, p)
    except (AIBudgetReached, AIRateLimited) as exc:
        budget = isinstance(exc, AIBudgetReached)
        if budget:
            on_out_of_credits()
        await end_free()
        raise (_refuse(503, RESTING) if budget else _refuse(429, BUSY)) from None
    except BaseException as exc:
        await end_free()
        if isinstance(exc, Exception):
            logger.exception("Chat call %s: the turn failed before its stream: %s", started.call_id, type(exc).__name__)
            raise _refuse(503, INTERRUPTED) from None
        raise

    keeper: Keeper
    if started.chat_id is not None:
        keeper = chat_store.SignedInKeeper(database, started.chat_id, prepared.revision)
    else:
        assert config.signing_key is not None
        keeper = AnonymousKeeper(config.signing_key, started.chat_key, state)
    metadata: dict[str, Any] = dict(started.counts)
    if started.minted:
        metadata["chat_key"] = started.chat_key
    response.headers["Cache-Control"] = "no-store"
    return Turn(ai, ledger, keeper, state, ask, p, started.call_id, metadata, opened, on_out_of_credits, recipe_id=prepared.recipe_id)


@chat_api.post(
    "/recipes/{slug}/chat",
    response_class=EventSourceResponse,
    dependencies=[Depends(ui.stream_headers)],
    responses={
        200: {"description": "The AI SDK UI message stream (spec-reader-chat §5.3)."},
        # Refusals before the stream are JSON, not the stream's media type.
        "default": {**replies.ERRORS["default"], "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ApiError"}}}},
    },
)
async def post_chat(turn: Annotated[Turn, Depends(prepare_turn)]) -> AsyncIterable[ServerSentEvent]:
    finished = False
    # Closed with this generator, however it ends: a Reader who leaves while the stream is
    # suspended still gets the call recorded `aborted` (`turn_parts`).
    async with aclosing(rewrite_parts(turn) if turn.ask.kind == "rewrite" else turn_parts(turn)) as parts:
        async for part in parts:
            finished = part["type"] == "finish"
            yield ui.event(part)
    if finished:
        yield ui.DONE


def _signed_in(request: Request, author: Author | None) -> Author:
    _gate(request)
    if author is None:
        raise _refuse(401, SIGN_IN_FIRST)
    return author


@chat_api.get("/recipes/{slug}/chat", response_model=replies.ChatMessages)
async def chat_messages(slug: str, request: Request, author: OptionalAuthorDep) -> JSONResponse:
    try:
        account = _signed_in(request, author)
    except Answered as refused:
        return refused.response
    database: Database = request.app.state.database
    caller = Caller.signed_in(account.user_id, is_admin=account.is_admin)

    def read() -> JSONResponse:
        with database.connection() as conn:
            recipe_id = published_recipe_id(conn, slug)
            if recipe_id is None:
                return JSONResponse({"detail": NO_SUCH_RECIPE}, 404, headers=NO_STORE)
            chat = chat_store.open_chat(conn, account.user_id, recipe_id)
            turns = [] if chat is None else chat_store.turns(conn, chat.id)
            if chat is None or not turns:
                return JSONResponse({"detail": NO_CHAT}, 404, headers=NO_STORE)
            found = chat_store.version(conn, recipe_id, chat.version_id)
            live = chat_store.live_version(conn, recipe_id)
            assert found is not None and live is not None
            reply = {
                "messages": chat_store.ui_messages(turns),
                "version": found.stamp,
                "live_version": live.stamp,
                "state": {
                    "level": chat_store.chat_level(turns, chat.started_level),
                    "has_edits": has_edits(chat.copy),
                    "level_states": chat.level_states,
                    "counts": chat_limits.counts(conn, caller, str(chat.id)),
                },
            }
            return JSONResponse(reply, headers=NO_STORE)

    try:
        return await run_in_threadpool(read)
    except psycopg.Error as exc:
        logger.warning("Chat: database unreachable: %s", type(exc).__name__)
        return JSONResponse({"detail": DATABASE_DOWN}, 503, headers=NO_STORE)


@chat_api.delete("/recipes/{slug}/chat", status_code=204, response_class=Response)
async def start_over(slug: str, request: Request, author: OptionalAuthorDep) -> Response:
    """Start over (§3.6): the open chat is cleared; the next message starts a new one at the
    live Version, with Turnstile. 204 also when there was none."""
    try:
        account = _signed_in(request, author)
    except Answered as refused:
        return refused.response
    database: Database = request.app.state.database

    def clear() -> Response:
        with database.connection() as conn:
            recipe_id = published_recipe_id(conn, slug)
            if recipe_id is None:
                return JSONResponse({"detail": NO_SUCH_RECIPE}, 404, headers=NO_STORE)
            chat_store.clear(conn, account.user_id, recipe_id)
        return Response(status_code=204, headers=NO_STORE)

    try:
        return await run_in_threadpool(clear)
    except psycopg.Error as exc:
        logger.warning("Chat: database unreachable: %s", type(exc).__name__)
        return JSONResponse({"detail": DATABASE_DOWN}, 503, headers=NO_STORE)


def _page(
    request: Request,
    conn: Any,
    slug: str,
    recipe_id: int,
    found: chat_store.VersionRow,
    chat_copy: Any,
    level_states: Any,
    *,
    level: str,
    factor: float,
    grams: bool,
    view: View,
) -> JSONResponse:
    live = chat_store.live_version(conn, recipe_id)
    assert live is not None and found.content is not None
    if factor not in offered_scales(found.content):
        # As the Recipe page: a Scale that can't be made isn't shown (`reader_recipe`).
        return JSONResponse({"detail": NOT_OFFERED}, 404, headers=NO_STORE)
    try:
        page = chat_page(
            found.content,
            chat_copy,
            level_states,
            slug=slug,
            level=level,
            factor=factor,
            grams=grams,
            view=view,
            byline=byline(conn, recipe_id),
            version=found.stamp,
            live_version=live.stamp,
        )
    except KeyError:
        return JSONResponse({"detail": NOT_OFFERED}, 404, headers=NO_STORE)
    store: PhotoStore = request.app.state.photo_store
    page["photo"] = photo_urls(store, page["photo"])
    return JSONResponse(page, headers=NO_STORE)


@chat_api.get("/recipes/{slug}/chat/page", response_model=replies.ChatRecipe)
async def chat_page_signed_in(
    slug: str,
    request: Request,
    author: OptionalAuthorDep,
    level: Level = "hobbyist",
    scale: Literal["0.5", "1", "2"] = "1",
    grams: bool = True,
    view: View = "changed",
) -> JSONResponse:
    """The page with the signed-in chat's copy: "Original" or "With my changes" (§5.2)."""
    try:
        account = _signed_in(request, author)
    except Answered as refused:
        return refused.response
    database: Database = request.app.state.database

    def read() -> JSONResponse:
        with database.connection() as conn:
            recipe_id = published_recipe_id(conn, slug)
            if recipe_id is None:
                return JSONResponse({"detail": NO_SUCH_RECIPE}, 404, headers=NO_STORE)
            chat = chat_store.open_chat(conn, account.user_id, recipe_id)
            if chat is None:
                return JSONResponse({"detail": NO_CHAT}, 404, headers=NO_STORE)
            found = chat_store.version(conn, recipe_id, chat.version_id)
            assert found is not None
            return _page(
                request, conn, slug, recipe_id, found, chat.copy, chat.level_states,
                level=level, factor=float(scale), grams=grams, view=view,
            )

    try:
        return await run_in_threadpool(read)
    except psycopg.Error as exc:
        logger.warning("Chat page: database unreachable: %s", type(exc).__name__)
        return JSONResponse({"detail": DATABASE_DOWN}, 503, headers=NO_STORE)


@chat_api.post("/recipes/{slug}/chat/page", response_model=replies.ChatRecipe)
async def chat_page_anonymous(slug: str, body: ChatPageAsk, request: Request) -> JSONResponse:
    """The page with an anonymous chat's copy, from its blob (§5.2, §5.4). An expired blob
    still renders, its signature checked, so "With my changes" stays until Start over."""
    try:
        config, _, _ = _gate(request)
    except Answered as refused:
        return refused.response
    assert config.signing_key is not None
    try:
        payload = chat_blob.verify(body.blob, config.signing_key)
    except chat_blob.BadBlob:
        return JSONResponse({"detail": BAD_BLOB}, 400, headers=NO_STORE)
    database: Database = request.app.state.database

    def read() -> JSONResponse:
        with database.connection() as conn:
            recipe_id = published_recipe_id(conn, slug)
            if recipe_id is None:
                return JSONResponse({"detail": NO_SUCH_RECIPE}, 404, headers=NO_STORE)
            found = chat_store.version(conn, recipe_id, payload["version_id"])
            if found is None:
                return JSONResponse({"detail": BAD_BLOB}, 400, headers=NO_STORE)
            return _page(
                request, conn, slug, recipe_id, found, payload["copy"], payload["level_states"],
                level=body.level, factor=body.scale, grams=body.grams, view=body.view,
            )

    try:
        return await run_in_threadpool(read)
    except psycopg.Error as exc:
        logger.warning("Chat page: database unreachable: %s", type(exc).__name__)
        return JSONResponse({"detail": DATABASE_DOWN}, 503, headers=NO_STORE)
