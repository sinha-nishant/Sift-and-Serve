"""The Admin API, `/recipes/api/admin/...` (spec §10).

Every route here needs the Author's `aal2` token: the router's dependency checks it before any
route runs, so a route can't be added without the check.
"""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from recipes_api.auth import AuthorDep, require_author

NO_STORE = {"Cache-Control": "no-store"}

admin = APIRouter(dependencies=[Depends(require_author)])


@admin.get("/me")
def me(author: AuthorDep) -> JSONResponse:
    """Who is signed in: the web app's Admin area calls this to confirm the API accepts it."""
    return JSONResponse({"user_id": author.user_id, "email": author.email}, headers=NO_STORE)


@admin.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
def unknown_admin_path(path: str) -> JSONResponse:
    # After the check, so unknown admin paths don't reveal what exists. Keep it last.
    return JSONResponse({"detail": "Not Found"}, status_code=404)
