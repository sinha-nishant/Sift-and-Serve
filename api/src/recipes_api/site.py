"""The personal site at `/`: the static build of `site/` (spec §2, §14).

The site is one page with no client-side routing, so an unknown path is redirected to `/`, the
home page, rather than served its index.html; a missing file under `assets/` stays a 404, so a
broken script or stylesheet fails instead of loading the page. `/recipes/...` is the recipes
app's own (its not-found page, the API's JSON 404), never redirected here. Mounted at `/`, it catches every path, so `mount_site` must come after
every other route and mount in `create_app`. A side effect: a request that matches an app path
but not its method (POST /recipes) gets StaticFiles' 405 without an Allow header, and a
missing trailing slash is no longer redirected; nothing relies on either.
"""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# The repo root, from api/src/recipes_api/site.py.
DEFAULT_SITE_DIST = Path(__file__).resolve().parents[3] / "site" / "dist"

IMMUTABLE = "public, max-age=31536000, immutable"
# Like Vercel's `public, max-age=0, must-revalidate`: a new deploy shows at once.
REVALIDATE = "no-cache"

# The app serves these itself (spec §2, §11); a file of the same name in the build never is.
RESERVED = frozenset({"robots.txt", "sitemap.xml"})


def site_dist_from_env() -> Path:
    # An empty value means unset, not the working directory.
    return Path(os.environ.get("SITE_DIST_DIR") or DEFAULT_SITE_DIST)


class SiteFiles(StaticFiles):
    """`site/dist`: Vite's hashed `assets/` are cached for a year, other files revalidated."""

    async def check_config(self) -> None:
        # A missing build is a 503 below, not StaticFiles' RuntimeError (a 500).
        if self.directory is not None and Path(self.directory).is_dir():
            await super().check_config()

    async def get_response(self, path: str, scope: Scope) -> Response:
        if self.directory is None or not Path(self.directory, "index.html").is_file():
            # No server path in the body: this is the public homepage.
            return PlainTextResponse(
                "The personal site isn't built: run `npm run build` in site/.", status_code=503
            )
        if path in RESERVED:
            raise HTTPException(status_code=404)
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or path.startswith("assets/"):
                raise
            # Temporary (302): a path that is unknown now may become a page later.
            return RedirectResponse("/", status_code=302)
        if response.status_code in (200, 304):
            hashed = path.startswith("assets/")
            response.headers["Cache-Control"] = IMMUTABLE if hashed else REVALIDATE
        return response


def mount_site(app: FastAPI, site_dist: Path) -> None:
    """Serve `site_dist` at `/`. Call last: the mount matches every path."""
    app.mount("/", SiteFiles(directory=site_dist, html=True, check_dir=False), name="site")
