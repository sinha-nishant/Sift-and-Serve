"""Spec §12, Media input: the Recipe photo (spec §9) is the only file, image, audio or video
input anywhere on the site. Every other route takes JSON or nothing; this fails when a new one
takes a file, a form or a raw body. (web/src/mediaInputs.test.ts guards the pages.)"""

import inspect
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from fastapi.routing import APIRoute

from recipes_api.main import create_app
from recipes_api.photo_api import upload_photo
from test_rate_limit import ReachableDatabase

SRC = Path(__file__).resolve().parents[1] / "src" / "recipes_api"
RAW_BODY = re.compile(r"request\.(stream|body|form)\(|UploadFile|\bFile\(|\bForm\(|multipart")


def api_routes(routes: Iterable[Any]) -> Iterator[APIRoute]:
    """Every route, including those of included routers (which FastAPI nests)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif (router := getattr(route, "original_router", None)) is not None:
            yield from api_routes(router.routes)


def test_only_the_photo_route_reads_a_raw_body(tmp_path: Path) -> None:
    app = create_app(web_dist=tmp_path, database=ReachableDatabase())
    raw = []
    routes = list(api_routes(app.routes))
    assert len(routes) > 30
    for route in routes:
        source = inspect.getsource(route.endpoint)
        if RAW_BODY.search(source):
            raw.append(route.endpoint)
        for param in inspect.signature(route.endpoint).parameters.values():
            assert param.annotation not in (UploadFile, bytes), f"{route.path} takes a file"

    assert raw == [upload_photo]


def test_no_other_module_reads_files_from_requests() -> None:
    found = sorted(
        path.name for path in SRC.glob("*.py") if RAW_BODY.search(path.read_text(encoding="utf-8"))
    )
    assert found == ["photo_api.py"]
