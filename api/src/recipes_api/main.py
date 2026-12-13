"""The one FastAPI app that serves everything (spec §2).

The routing table lives in `create_app`, in this order:

    /recipes/api/...     -> API (JSON); /recipes/api/admin/... needs an Author (auth.py);
                            the rest, the Reader API, is limited per IP (rate_limit.py)
    /recipes/assets/...  -> React build, hashed files, cached 1 year
    /recipes/photos/...  -> a Recipe photo, fetched from Supabase Storage, cached 1 year (photos.py)
    /recipes/share/...   -> the home, demo and join pages' share pictures, cached a day (share.py)
    /recipes, /recipes/demo, /recipes/join
                         -> React index.html with the page's sharing tags (share.py, PAGES);
                            /recipes/demo is the demo (demo.py), /recipes/join the Waitlist
    /recipes/...         -> React index.html, never cached; a Recipe's page gets its title,
                            sharing tags and JSON-LD filled in, and its body from the renderer
                            when it answers in time (renderer.py, #82); an unknown or
                            unpublished slug is a 404 (share.py, spec §11)

    /sitemap.xml, /robots.txt -> share.py (spec §11)
    /.well-known/acme-challenge/... -> certbot's webroot (also on port 80, see redirect.py)

    /                    -> the personal site, site/dist (site.py); mounted last
"""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from recipes_api import ai_usage, chat_calls, replies
from recipes_api import chat_api as chat_api_module
from recipes_api.notify import Announcements, Notifier, ResendNotifier
from recipes_api.waitlist import Waitlist, waitlist_api
from recipes_api.chat_admin import chat_admin
from recipes_api.chat_ai import ChatAI, OpenRouterChatAI
from recipes_api.chat_api import chat_api
from recipes_api.chat_settings import ChatConfig
from recipes_api.authors_admin import authors_admin
from recipes_api.invitations import Inviter, SupabaseInviter
from recipes_api.acme import acme_challenge_router, acme_webroot_from_env
from recipes_api.admin import admin
from recipes_api.ai import BEGINNER_MODEL, EXPERT_MODEL, OpenRouterClient
from recipes_api.techniques import TechniqueLabeller, technique_client
from recipes_api.auth import AdminAuth, Authors, DatabaseAuthors
from recipes_api.db import Database
from recipes_api.demo import Demo, TurnstileVerifier, Verifier, demo_api
from recipes_api.home import home
from recipes_api.photo_api import photo_admin
from recipes_api.photos import CACHE_CONTROL, PHOTO_NAME, PhotoStore, StorageUnavailable, SupabaseStorage, photo_urls
from recipes_api.pending import PublishChanges
from recipes_api.processing import Processing
from recipes_api.recipe_list_api import recipe_list_admin
from recipes_api.rate_limit import Limits, ReaderLimit
from recipes_api.reader import reader_recipe
from recipes_api.renderer import Renderer, renderer_from_env
from recipes_api.revisions import OpenRouterResearch, Revisions
from recipes_api.share import (
    PAGES,
    not_found_html,
    page_html,
    reader_page,
    recipe_html,
    robots_txt,
    share_recipe,
    sitemap_entries,
    sitemap_xml,
    with_rendered_page,
)
from recipes_api.site import mount_site, site_dist_from_env
from recipes_api.weight_lookups import OpenRouterSearch
from recipes_api.versions import backfill_versions
from recipes_api.recipe_model import Lists
from recipes_api.working_copy import lists

# The repo root, from api/src/recipes_api/main.py.
DEFAULT_WEB_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"

logger = logging.getLogger("uvicorn.error")

IMMUTABLE = "public, max-age=31536000, immutable"
SHARE_IMAGE_CACHE = "public, max-age=86400"
NO_STORE = "no-store"

api = APIRouter(responses=replies.ERRORS)


# Not in the OpenAPI document: the uptime monitor and the deploy read it, not the web app.
@api.api_route("/health", methods=["GET", "HEAD"], include_in_schema=False)
def health(request: Request) -> JSONResponse:
    """For the uptime monitor (spec §13): 503 unless the database answers. It also says whether
    the renderer answers (#82), which the deploy checks; recipe pages are served without it, so
    it never makes this a 503."""
    database: Database = request.app.state.database
    renderer: Renderer = request.app.state.renderer
    if database.is_reachable():
        return JSONResponse({"status": "ok", "database": "reachable", "renderer": renderer.status()})
    return JSONResponse(
        {"status": "unavailable", "database": "unreachable", "renderer": renderer.status()}, status_code=503
    )


@api.get("/auth-config", response_model=replies.AuthConfig)
def auth_config(request: Request) -> JSONResponse:
    """What the web app's Admin area needs to sign in with supabase-js. Every value is public
    by design; served at run time so one build works with recipes-dev and production.
    `turnstileSiteKey` is there only when TURNSTILE_SITE_KEY is set: then the sign-in and
    forgot-password forms show the Turnstile widget and send its token to Supabase Auth."""
    auth: AdminAuth = request.app.state.auth
    if auth.supabase_url is None or auth.publishable_key is None:
        return JSONResponse({"detail": "Sign-in isn't configured on the server."}, 503)
    config = {"supabaseUrl": auth.supabase_url, "supabasePublishableKey": auth.publishable_key}
    if auth.turnstile_site_key is not None:
        config["turnstileSiteKey"] = auth.turnstile_site_key
    return JSONResponse(config, headers={"Cache-Control": NO_STORE})


@api.get("/recipes/{slug}", response_model=replies.ReaderRecipe)
def published_recipe(
    slug: str,
    request: Request,
    level: Literal["hobbyist", "beginner", "expert"] = "hobbyist",
    scale: Literal["0.5", "1", "2"] = "1",
    grams: bool = True,
) -> JSONResponse:
    """A published Recipe's page (spec §8) at the Reader's choices, Hobbyist at 1× with grams
    by default, from its live content. A draft, an unpublished or archived Recipe, an unknown
    slug and an unavailable scale are all simply not found."""
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            page = reader_recipe(conn, slug, float(scale), level, grams)
    except psycopg.Error as exc:
        logger.warning("Recipe %r unreadable: %s", slug, type(exc).__name__)
        return JSONResponse({"detail": "Can't reach the database. Try again shortly."}, 503, headers={"Cache-Control": NO_STORE})
    if page is None:
        return JSONResponse({"detail": "No such recipe."}, 404, headers={"Cache-Control": NO_STORE})
    # The browser loads the photo straight from Supabase's CDN (spec §9).
    store: PhotoStore = request.app.state.photo_store
    page["photo"] = photo_urls(store, page["photo"])
    return JSONResponse(page, headers={"Cache-Control": NO_STORE})


def chat_startup(database: Database) -> None:
    """At startup (spec-reader-chat §4, §12): `chat_calls` rows of an earlier process become
    interrupted and uncounted and anonymous ones older than 30 days go, in one transaction; then
    every published Recipe gets a Version (`versions.backfill_versions`) in its own, so a failing
    backfill can't undo the sweeps (a `running` row left would refuse the chat with 409 and stay
    counted). A database that doesn't answer (or anything else that fails here) is logged by
    class name, not fatal, as `Processing.interrupt_unfinished` does."""
    try:
        with database.connection(timeout=5.0) as conn:
            interrupted = chat_calls.interrupt_running(conn)
            deleted = chat_calls.delete_old_anonymous(conn)
    except Exception as exc:  # never stops the app starting
        logger.warning("Couldn't run Recipe chat's startup sweeps: %s", type(exc).__name__)
        return
    logger.info(
        "Recipe chat startup: %d call(s) interrupted, %d old anonymous call(s) deleted", interrupted, deleted
    )
    try:
        with database.connection(timeout=5.0) as conn:
            backfilled = backfill_versions(conn)
    except Exception as exc:  # never stops the app starting
        logger.warning("Couldn't backfill Recipe Versions: %s", type(exc).__name__)
        return
    logger.info("Recipe chat startup: %d Version(s) backfilled", backfilled)


def ai_usage_startup(database: Database) -> None:
    """At startup: `ai_calls` rows older than `ai_usage.KEPT_DAYS` go. Logged, never fatal."""
    try:
        with database.connection(timeout=5.0) as conn:
            deleted = ai_usage.delete_old(conn)
    except Exception as exc:  # never stops the app starting
        logger.warning("Couldn't delete old AI call usage rows: %s", type(exc).__name__)
        return
    if deleted:
        logger.info("Deleted %d AI call usage row(s) older than %d days", deleted, ai_usage.KEPT_DAYS)


def _lists(database: Database) -> Lists:
    """The Category and Equipment lists, for the demo: a read, nothing written."""
    with database.connection() as conn:
        return lists(conn)


def is_kitchen_page(path: str) -> bool:
    return path == "kitchen" or path.startswith("kitchen/")


def is_old_admin_page(path: str) -> bool:
    """The Kitchen's path before spec §17 renamed it."""
    return path == "admin" or path.startswith("admin/")


class ShareImages(StaticFiles):
    """web/public/share/*.png: the same names after a change, so cached for a day."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = SHARE_IMAGE_CACHE
        return response


class HashedAssets(StaticFiles):
    """Vite's hashed build files: a changed file gets a new name, so cache it for a year."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = IMMUTABLE
        return response


def create_app(
    web_dist: Path | None = None,
    acme_webroot: Path | None = None,
    database: Database | None = None,
    auth: AdminAuth | None = None,
    processing: Processing | None = None,
    site_dist: Path | None = None,
    revisions: Revisions | None = None,
    limits: Limits | None = None,
    photo_store: PhotoStore | None = None,
    publish_changes: PublishChanges | None = None,
    renderer: Renderer | None = None,
    demo: Demo | None = None,
    authors: Authors | None = None,
    inviter: Inviter | None = None,
    waitlist: Waitlist | None = None,
    notifier: Notifier | None = None,
    chat_config: ChatConfig | None = None,
    chat_ai: ChatAI | None = None,
    chat_verifier: Verifier | None = None,
    techniques: TechniqueLabeller | None = None,
) -> FastAPI:
    if database is None:
        database = Database.from_env(os.environ)
    if processing is None:
        processing = Processing(
            database, OpenRouterClient.from_env(os.environ), OpenRouterSearch.from_env(os.environ)
        )
    if revisions is None:
        revisions = Revisions(
            database,
            OpenRouterClient.from_env(os.environ, BEGINNER_MODEL),
            OpenRouterClient.from_env(os.environ, EXPERT_MODEL),
            OpenRouterResearch.from_env(os.environ),
        )
    if publish_changes is None:
        publish_changes = PublishChanges(database, revisions)
    if auth is None:
        auth = AdminAuth.from_env(os.environ)
    if limits is None:
        limits = Limits.default()
    if photo_store is None:
        photo_store = SupabaseStorage.from_env(os.environ)
    if renderer is None:
        renderer = renderer_from_env(os.environ)
    if inviter is None:
        inviter = SupabaseInviter.from_env(os.environ)
    if waitlist is None:
        waitlist = Waitlist.from_env(os.environ)
    if notifier is None:
        notifier = ResendNotifier.from_env(os.environ)
    if demo is None:
        demo = Demo.from_env(os.environ, lambda: _lists(database))
    if chat_config is None:
        chat_config = ChatConfig.from_env(os.environ)
    if chat_ai is None:
        chat_ai = OpenRouterChatAI.from_env(os.environ)
    if chat_verifier is None and chat_config.secret_key is not None:
        chat_verifier = TurnstileVerifier(chat_config.secret_key)
    if techniques is None:
        techniques = TechniqueLabeller(database, technique_client(os.environ))
    if web_dist is None:
        web_dist = Path(os.environ.get("WEB_DIST_DIR", DEFAULT_WEB_DIST))
    if acme_webroot is None:
        acme_webroot = acme_webroot_from_env()
    index_html = web_dist / "index.html"

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database.open()
        # No stage of an earlier process is still running (spec §6, On startup).
        processing.interrupt_unfinished()
        chat_startup(database)
        ai_usage_startup(database)
        # Every AI call's usage, written in the background (`ai_usage`).
        ai_usage.install(ai_usage.Recorder(ai_usage.database_writer(database)))
        try:
            yield
        finally:
            ai_usage.uninstall()
            processing.shutdown()
            revisions.shutdown()
            publish_changes.shutdown()
            demo.shutdown()
            announcements.shutdown()
            techniques.shutdown()
            database.close()

    app = FastAPI(
        title="Recipes", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.database = database
    app.state.auth = auth
    app.state.authors = authors if authors is not None else DatabaseAuthors(database)
    app.state.processing = processing
    app.state.revisions = revisions
    app.state.publish_changes = publish_changes
    app.state.limits = limits
    app.state.demo = demo
    app.state.chat_config = chat_config
    # Recipe chat's AI client and Turnstile check (chat_api.py); None until their keys are set.
    app.state.chat_ai = chat_ai
    app.state.chat_verifier = chat_verifier
    # Spec §12: the Reader API is limited per IP (rate_limit.py); Publishing in its route.
    app.add_middleware(ReaderLimit, limit=limits.reader)
    app.state.photo_store = photo_store
    app.state.renderer = renderer
    app.state.inviter = inviter
    app.state.waitlist = waitlist
    announcements = Announcements(database, notifier)
    app.state.announcements = announcements
    # Technique spans (techniques.py): labelled after each Publish, and for a chat on a Version
    # without them.
    app.state.techniques = techniques

    def published(recipe_id: int, by: str | None) -> None:
        techniques.after_publish(recipe_id, by)
        announcements.published(recipe_id, by)

    publish_changes.on_published = published
    # Any 402 from OpenRouter emails the Admin, at most once a day (spec-reader-chat §10.4).
    processing.on_out_of_credits = announcements.out_of_credits
    revisions.on_out_of_credits = announcements.out_of_credits
    demo.on_out_of_credits = announcements.out_of_credits

    # Before `admin`, whose catch-all answers unknown admin paths.
    app.include_router(photo_admin, prefix="/recipes/api/admin")
    app.include_router(authors_admin, prefix="/recipes/api/admin")
    app.include_router(recipe_list_admin, prefix="/recipes/api/admin")
    app.include_router(chat_admin, prefix="/recipes/api/admin")
    app.include_router(admin, prefix="/recipes/api/admin")
    app.include_router(home, prefix="/recipes/api")
    app.include_router(demo_api, prefix="/recipes/api")
    app.include_router(waitlist_api, prefix="/recipes/api")
    app.include_router(chat_api, prefix="/recipes/api")
    # A chat turn's JSON refusals, decided before its stream starts (chat_api.prepare_turn).
    app.add_exception_handler(chat_api_module.Answered, chat_api_module.answered)
    app.include_router(api, prefix="/recipes/api")
    app.include_router(acme_challenge_router(acme_webroot))

    @app.api_route(
        "/recipes/api/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    def unknown_api_path(path: str) -> Response:
        # Keeps unknown API paths from falling through to the web app below.
        # Include every API router above this route.
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    app.mount(
        "/recipes/assets",
        HashedAssets(directory=web_dist / "assets", check_dir=False),
        name="assets",
    )

    # The pictures a link to the home, demo or join page shows (share.py, PAGES). Their names
    # stay the same when `npm run share-cards` makes them again, so a day, not a year.
    app.mount(
        "/recipes/share",
        ShareImages(directory=web_dist / "share", check_dir=False),
        name="share",
    )

    # A photo from this site, not Supabase's host: no second connection for the browser to
    # make before it can load the page's photo (photos.py). Names never change, so a year.
    @app.api_route("/recipes/photos/{name}", methods=["GET", "HEAD"], include_in_schema=False)
    def photo(name: str) -> Response:
        if not PHOTO_NAME.fullmatch(name):
            return PlainTextResponse("Not Found", 404, headers={"Cache-Control": NO_STORE})
        try:
            data = photo_store.get(name)
        except StorageUnavailable:
            return PlainTextResponse(
                "Photo unavailable", 503, headers={"Cache-Control": NO_STORE, "Retry-After": "30"}
            )
        if data is None:
            return PlainTextResponse("Not Found", 404, headers={"Cache-Control": NO_STORE})
        return Response(data, media_type="image/webp", headers={"Cache-Control": CACHE_CONTROL})

    # HEAD too: `curl -I` and uptime monitors use it.
    @app.api_route("/recipes", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/recipes/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def web_app(request: Request, path: str = "") -> Response:
        if not index_html.is_file():
            return PlainTextResponse(
                f"The web app isn't built: run `npm run build` in web/ ({web_dist}).",
                status_code=503,
            )
        headers = {"Cache-Control": NO_STORE}
        if is_kitchen_page(path) or is_old_admin_page(path):
            # The Kitchen is never indexed (spec §10); the page also has a robots meta tag.
            headers["X-Robots-Tag"] = "noindex"
        if is_old_admin_page(path):
            # Old bookmarks and password-reset links (spec §17). The browser keeps the fragment.
            query = f"?{request.url.query}" if request.url.query else ""
            location = "/recipes/kitchen" + path.removeprefix("admin") + query
            return RedirectResponse(location, 301, headers=headers)
        if is_kitchen_page(path):
            return FileResponse(index_html, headers=headers)
        shared = PAGES.get(path.removesuffix("/"))
        if shared is not None:
            # The home, demo and join pages: the web app with the tags a link to it shows.
            return HTMLResponse(page_html(index_html.read_text(encoding="utf-8"), shared), headers=headers)
        # A Recipe's page, read on every request, so its tags change on the next request after
        # a Publish (spec §2, §11). Anything else under /recipes is not found.
        page = index_html.read_text(encoding="utf-8")
        slug = path.removesuffix("/")
        if "/" in slug:
            return HTMLResponse(not_found_html(page), 404, headers=headers)
        try:
            with database.connection() as conn:
                recipe = share_recipe(conn, slug)
        except psycopg.Error as exc:
            logger.warning("Recipe %r unreadable for its page: %s", slug, type(exc).__name__)
            # The web app still loads, and says the recipe couldn't be loaded.
            return HTMLResponse(page, 503, headers={**headers, "Retry-After": "30"})
        if recipe is None:
            return HTMLResponse(not_found_html(page), 404, headers=headers)
        photo = photo_urls(photo_store, recipe["photo"])
        large = photo["large"] if photo else None
        page = recipe_html(page, recipe, large)
        # The body, from the same components the browser runs (#82). Without it (the renderer
        # down, slow or failing; it logs why) the page is as before and the web app loads it.
        # A HEAD request gets no body, so it isn't rendered.
        if request.method == "HEAD":
            return HTMLResponse(page, headers=headers)
        reader = reader_page(recipe, photo)
        rendered = renderer.render(reader)
        if rendered is not None:
            page = with_rendered_page(page, rendered, reader)
        return HTMLResponse(page, headers=headers)

    @app.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
    def sitemap() -> Response:
        try:
            with database.connection() as conn:
                entries = sitemap_entries(conn)
        except psycopg.Error as exc:
            logger.warning("Sitemap unreadable: %s", type(exc).__name__)
            return PlainTextResponse(
                "Can't reach the database. Try again shortly.", 503, headers={"Cache-Control": NO_STORE}
            )
        return Response(sitemap_xml(entries), media_type="application/xml", headers={"Cache-Control": NO_STORE})

    @app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
    def robots() -> Response:
        return PlainTextResponse(robots_txt(), headers={"Cache-Control": "no-cache"})

    mount_site(app, site_dist if site_dist is not None else site_dist_from_env())
    return app


app = create_app()
