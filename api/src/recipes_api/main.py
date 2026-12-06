"""The one FastAPI app that serves everything (spec §2).

The routing table lives in `create_app`, in this order:

    /recipes/api/...     -> API (JSON)
    /recipes/assets/...  -> React build, hashed files, cached 1 year
    /recipes/...         -> React index.html, never cached

Later slices add `/`, `/sitemap.xml`, `/robots.txt` and
`/.well-known/acme-challenge/` here too.
"""

import os
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# The repo root, from api/src/recipes_api/main.py.
DEFAULT_WEB_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"

IMMUTABLE = "public, max-age=31536000, immutable"
NO_STORE = "no-store"

api = APIRouter()


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


class HashedAssets(StaticFiles):
    """Vite's hashed build files: a changed file gets a new name, so cache it for a year."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = IMMUTABLE
        return response


def create_app(web_dist: Path | None = None) -> FastAPI:
    if web_dist is None:
        web_dist = Path(os.environ.get("WEB_DIST_DIR", DEFAULT_WEB_DIST))
    index_html = web_dist / "index.html"

    app = FastAPI(title="Recipes", docs_url=None, redoc_url=None, openapi_url=None)

    app.include_router(api, prefix="/recipes/api")

    @app.api_route("/recipes/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown_api_path(path: str) -> Response:
        # Keeps unknown API paths from falling through to the web app below.
        # Include every API router above this route.
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    app.mount(
        "/recipes/assets",
        HashedAssets(directory=web_dist / "assets", check_dir=False),
        name="assets",
    )

    @app.get("/recipes", include_in_schema=False)
    @app.get("/recipes/{path:path}", include_in_schema=False)
    def web_app(path: str = "") -> Response:
        if not index_html.is_file():
            return PlainTextResponse(
                f"The web app isn't built: run `npm run build` in web/ ({web_dist}).",
                status_code=503,
            )
        return FileResponse(index_html, headers={"Cache-Control": NO_STORE})

    return app


app = create_app()
