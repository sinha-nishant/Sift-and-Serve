"""Photos (#52, spec §9): the Author uploads a photo in Photo & publish; FastAPI checks it, makes
two WebP files and stores them in the public `photos` bucket; Readers load them from Supabase.

The image processing and the Storage client need no network (Storage is a mock transport). The
route tests use recipes-dev's database in a rolled-back transaction, with a fake store."""

import asyncio
import io
import math
import re
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from fakes import OneConnectionDatabase, the_admin
from fastapi.testclient import TestClient
from PIL import Image, ImageCms
from pillow_heif import register_heif_opener
from test_auth import (
    AUTHOR,
    FakeAuthors,
    KID,
    NO_DATABASE,
    PRIVATE_KEY,
    SOMEONE_ELSE,
    SUPABASE_URL,
    CountingJwksClient,
    claims,
    es256,
    public_jwks,
)
from test_publish import draft

from recipes_api.auth import AdminAuth, Author, TokenVerifier, require_author
from recipes_api.main import create_app
from recipes_api.photos import (
    CACHE_CONTROL,
    LARGE_EDGE,
    MAX_UPLOAD_BYTES,
    SMALL_EDGE,
    STORAGE_LIMIT_BYTES,
    Crop,
    PhotoRejected,
    StorageUnavailable,
    SupabaseStorage,
    make_webps,
    new_names,
    photo_urls,
    storage_report,
)
from recipes_api.processing import Processing
from recipes_api.recipe_states import refuse_archived
from recipes_api.revisions import Revisions

register_heif_opener()

Conn = psycopg.Connection[Any]

# The migration's check on a stored name.
NAME = re.compile(r"^[A-Za-z0-9_-]+\.webp$")


def photo(fmt: str = "JPEG", size: tuple[int, int] = (4000, 3000), mode: str = "RGB", **save: Any) -> bytes:
    # Half see-through when it has alpha.
    image = Image.new(mode, size, (180, 120, 60, 128)[: len(mode)])
    out = io.BytesIO()
    image.save(out, fmt, **save)
    return out.getvalue()


def opened(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


# ---------- the two WebP files ----------


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "HEIF"])
def test_each_accepted_format_becomes_a_1600_and_a_600_px_square_webp(fmt: str) -> None:
    webps = make_webps(photo(fmt))

    large, small = opened(webps.large), opened(webps.small)
    assert (large.format, large.size) == ("WEBP", (LARGE_EDGE, LARGE_EDGE))
    assert (small.format, small.size) == ("WEBP", (SMALL_EDGE, SMALL_EDGE))


def test_a_phone_jpeg_carrying_a_second_image_is_a_jpeg() -> None:
    # iPhone HDR and many Android cameras save a .jpg with a gain map or preview after the photo
    # (a multi-picture JPEG, which Pillow names "MPO"). The photo is the first image.
    main = Image.new("RGB", (4000, 3000), (180, 120, 60))
    extra = Image.new("RGB", (1000, 750), (0, 0, 255))
    out = io.BytesIO()
    main.save(out, "MPO", save_all=True, append_images=[extra])

    large = opened(make_webps(out.getvalue()).large)
    assert large.size == (LARGE_EDGE, LARGE_EDGE)
    pixel = large.getpixel((10, 10))
    assert isinstance(pixel, tuple) and pixel[:3] != (0, 0, 255)


def bands(size: tuple[int, int], *colours: tuple[int, int, int], across: bool = True) -> Image.Image:
    """Equal bands of colour, left to right (or top to bottom)."""
    image = Image.new("RGB", size)
    width, height = size
    for i, colour in enumerate(colours):
        if across:
            box = (i * width // len(colours), 0, (i + 1) * width // len(colours), height)
        else:
            box = (0, i * height // len(colours), width, (i + 1) * height // len(colours))
        image.paste(colour, box)
    return image


def saved(image: Image.Image, fmt: str = "PNG", **save: Any) -> bytes:
    out = io.BytesIO()
    image.save(out, fmt, **save)
    return out.getvalue()


def colour_at_middle(data: bytes) -> tuple[int, ...]:
    image = opened(data).convert("RGB")
    pixel = image.getpixel((image.width // 2, image.height // 2))
    assert isinstance(pixel, tuple)
    return pixel


def near(pixel: tuple[int, ...], colour: tuple[int, int, int]) -> bool:
    return all(abs(a - b) < 12 for a, b in zip(pixel, colour, strict=True))


RED, GREEN, BLUE = (220, 30, 30), (30, 200, 30), (30, 30, 220)


def test_without_a_crop_the_middle_square_is_kept() -> None:
    # Red, green, blue thirds of a 3:1 photo: the middle square is all green.
    webps = make_webps(saved(bands((3000, 1000), RED, GREEN, BLUE)))

    assert near(colour_at_middle(webps.large), GREEN)
    large = opened(webps.large).convert("RGB")
    assert near(large.getpixel((5, 5)), GREEN)  # type: ignore[arg-type]
    assert near(large.getpixel((large.width - 5, 5)), GREEN)  # type: ignore[arg-type]


def test_a_crop_keeps_the_square_the_author_chose() -> None:
    data = saved(bands((4000, 2000), RED, BLUE))

    left = make_webps(data, Crop(x=0, y=0, size=1))
    right = make_webps(data, Crop(x=0.5, y=0, size=1))

    assert near(colour_at_middle(left.large), RED) and near(colour_at_middle(left.small), RED)
    assert near(colour_at_middle(right.large), BLUE)
    assert opened(left.large).size == (LARGE_EDGE, LARGE_EDGE)


def test_a_tight_crop_of_a_big_jpeg_is_cut_at_full_size() -> None:
    # A quarter of a 4000 px photo is 1000 px: decoded at a quarter size first, it would be 250.
    data = saved(bands((4000, 4000), RED, BLUE, across=False), "JPEG")

    webps = make_webps(data, Crop(x=0.5, y=0.75, size=0.25))

    assert opened(webps.large).size == (1000, 1000)
    assert near(colour_at_middle(webps.large), BLUE)


def test_a_crop_is_measured_on_the_upright_photo() -> None:
    # Stored on its side: red on top, blue below. Turned upright (rotate 90° clockwise), red is
    # on the right; the left square is blue.
    exif = Image.Exif()
    exif[0x0112] = 6
    data = saved(bands((2000, 4000), RED, BLUE, across=False), "JPEG", exif=exif)

    webps = make_webps(data, Crop(x=0, y=0, size=1))

    assert near(colour_at_middle(webps.large), BLUE)


def test_a_crop_past_the_edge_is_refused() -> None:
    with pytest.raises(PhotoRejected, match="past the edge"):
        make_webps(photo(size=(4000, 3000)), Crop(x=0.5, y=0, size=1))


def test_a_small_photo_is_never_enlarged() -> None:
    webps = make_webps(photo(size=(800, 500)))

    assert opened(webps.large).size == (500, 500)
    assert opened(webps.small).size == (500, 500)


def test_a_phone_photo_is_turned_upright_from_its_exif_orientation() -> None:
    # Stored on its side: red on top, blue below. Upright, red is on the right.
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° clockwise to view
    webps = make_webps(saved(bands((800, 400), RED, BLUE, across=False), "JPEG", exif=exif))

    large = opened(webps.large).convert("RGB")
    assert near(large.getpixel((5, 200)), BLUE)  # type: ignore[arg-type]
    assert near(large.getpixel((395, 200)), RED)  # type: ignore[arg-type]


def test_metadata_such_as_location_is_not_kept() -> None:
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"
    exif[0x8825] = {1: "N", 2: (51.0, 30.0, 0.0)}  # GPS
    webps = make_webps(photo(exif=exif))

    for data in (webps.large, webps.small):
        assert not opened(data).getexif()
        assert b"PhoneMaker" not in data


def test_transparency_is_kept() -> None:
    webps = make_webps(photo("PNG", mode="RGBA"))

    assert opened(webps.large).mode == "RGBA"


@pytest.mark.parametrize("with_profile", [False, True], ids=["no-profile", "mismatched-profile"])
def test_a_cmyk_photo_becomes_rgb_without_its_cmyk_profile(with_profile: bool) -> None:
    # No CMYK ICC profile ships with Pillow; an RGB one on CMYK pixels can't be applied, so it
    # falls back to a plain conversion.
    image = Image.new("CMYK", (800, 600), (0, 0, 0, 0))  # white on paper
    out = io.BytesIO()
    if with_profile:
        image.save(out, "JPEG", icc_profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    else:
        image.save(out, "JPEG")

    large = opened(make_webps(out.getvalue()).large)

    assert large.mode == "RGB"
    assert "icc_profile" not in large.info
    assert all(channel > 240 for channel in large.getpixel((10, 10)))  # type: ignore[union-attr]


def test_a_16_bit_greyscale_photo_keeps_its_tones() -> None:
    image = Image.new("I;16", (800, 600), 32768)  # mid grey
    out = io.BytesIO()
    image.save(out, "PNG")

    pixel = opened(make_webps(out.getvalue()).large).getpixel((10, 10))

    assert all(100 < channel < 156 for channel in pixel)  # type: ignore[union-attr]


def test_a_photo_with_too_many_pixels_is_refused_before_it_is_decoded() -> None:
    with pytest.raises(PhotoRejected, match="too many pixels"):
        make_webps(photo("PNG", size=(8000, 8000), mode="L"))


@pytest.mark.parametrize(
    "data", [photo("GIF", mode="P"), photo("BMP"), b"not a photo", photo()[:500]], ids=["gif", "bmp", "text", "truncated"]
)
def test_anything_else_is_refused(data: bytes) -> None:
    with pytest.raises(PhotoRejected, match="JPEG, PNG, WebP or HEIC"):
        make_webps(data)


def test_each_upload_gets_new_random_names() -> None:
    large, small = new_names()

    assert NAME.match(large) and NAME.match(small)
    assert large.endswith("-1600.webp") and small.endswith("-600.webp")
    assert large.removesuffix("-1600.webp") == small.removesuffix("-600.webp")
    assert new_names()[0] != large


def test_storage_warns_from_80_percent_of_the_limit() -> None:
    eighty_percent = math.ceil(0.8 * STORAGE_LIMIT_BYTES)
    assert storage_report(eighty_percent - 1)["warn"] is False
    assert storage_report(eighty_percent)["warn"] is True


# ---------- Supabase Storage ----------


class StorageServer:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.status, json={"Key": "photos/x"})

    def storage(self) -> SupabaseStorage:
        http = httpx2.Client(transport=httpx2.MockTransport(self))
        return SupabaseStorage("https://ref.supabase.test/", "sb_secret_test", http)


def test_a_file_is_stored_immutable_and_never_overwritten() -> None:
    server = StorageServer()

    server.storage().put("abc-1600.webp", b"webp bytes")

    [request] = server.requests
    assert request.method == "POST"
    assert str(request.url) == "https://ref.supabase.test/storage/v1/object/photos/abc-1600.webp"
    assert request.headers["cache-control"] == CACHE_CONTROL == "public, max-age=31536000, immutable"
    assert request.headers["content-type"] == "image/webp"
    assert request.headers["x-upsert"] == "false"
    assert request.headers["apikey"] == "sb_secret_test"
    assert request.content == b"webp bytes"


def test_the_browser_loads_a_photo_from_this_site() -> None:
    assert StorageServer().storage().public_url("abc-600.webp") == "/recipes/photos/abc-600.webp"


def test_a_photo_is_fetched_from_supabases_public_url() -> None:
    server = StorageServer()

    assert server.storage().get("abc-600.webp") == b'{"Key":"photos/x"}'

    [request] = server.requests
    assert request.method == "GET"
    assert str(request.url) == "https://ref.supabase.test/storage/v1/object/public/photos/abc-600.webp"
    assert "apikey" not in request.headers and "authorization" not in request.headers


@pytest.mark.parametrize("status", [400, 404])
def test_a_missing_photo_is_none(status: int) -> None:
    assert StorageServer(status).storage().get("abc-600.webp") is None


def test_a_storage_failure_fetching_a_photo_is_unavailable() -> None:
    with pytest.raises(StorageUnavailable):
        StorageServer(500).storage().get("abc-600.webp")
    with pytest.raises(StorageUnavailable):
        SupabaseStorage(None, None).get("abc-600.webp")


def test_without_supabase_url_a_photo_isnt_shown_as_a_broken_image() -> None:
    assert photo_urls(SupabaseStorage(None, None), {"large": "a-1600.webp", "small": "a-600.webp"}) is None


def test_a_storage_refusal_or_missing_settings_fail_the_upload() -> None:
    with pytest.raises(StorageUnavailable):
        StorageServer(status=409).storage().put("abc-1600.webp", b"x")
    with pytest.raises(StorageUnavailable):
        SupabaseStorage(None, None).put("abc-1600.webp", b"x")


# ---------- only the Author uploads (no database) ----------


class FakeStore:
    """The bucket: files by name, never deleted. A name is refused if it exists."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def put(self, name: str, data: bytes) -> None:
        assert name not in self.files
        self.files[name] = data

    def public_url(self, name: str) -> str:
        return f"https://cdn.test/photos/{name}"

    def get(self, name: str) -> bytes | None:
        if name.startswith("down"):
            raise StorageUnavailable("unreachable")
        return self.files.get(name)


def auth_client(tmp_path: Path) -> TestClient:
    verifier = TokenVerifier(SUPABASE_URL, jwks_client=CountingJwksClient(public_jwks((KID, PRIVATE_KEY))))
    app = create_app(
        web_dist=tmp_path,
        database=NO_DATABASE,
        auth=AdminAuth(verifier=verifier),
        photo_store=FakeStore(),
        authors=FakeAuthors(),
    )
    return TestClient(app)


@pytest.mark.parametrize(
    ("token", "status"),
    [
        (None, 401),
        ("not-a-token", 401),
        (es256(claims(aal="aal1")), 403),
        (es256(claims(sub=SOMEONE_ELSE)), 403),
    ],
)
def test_only_the_author_signed_in_with_totp_uploads(tmp_path: Path, token: str | None, status: int) -> None:
    client = auth_client(tmp_path)
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    assert client.put("/recipes/api/admin/recipes/1/photo", content=photo(), headers=headers).status_code == status
    assert client.get("/recipes/api/admin/recipes/1/photo", headers=headers).status_code == status
    assert client.get("/recipes/api/admin/storage", headers=headers).status_code == status


def test_an_upload_over_20_mb_is_refused_before_its_body_is_read(tmp_path: Path) -> None:
    app = create_app(web_dist=tmp_path, database=NO_DATABASE, photo_store=FakeStore())
    app.dependency_overrides[require_author] = lambda: Author(AUTHOR, None, is_admin=True)
    # No database here: the archived check (#81) is tested in test_recipe_states.py.
    app.dependency_overrides[refuse_archived] = lambda: None
    sent: list[dict[str, Any]] = []
    read = []

    async def receive() -> dict[str, Any]:
        read.append(True)
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "PUT",
        "scheme": "https",
        "path": "/recipes/api/admin/recipes/1/photo",
        "raw_path": b"/recipes/api/admin/recipes/1/photo",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-length", str(MAX_UPLOAD_BYTES + 1).encode()), (b"content-type", b"image/jpeg")],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 443),
        "app": app,
    }
    asyncio.run(app(scope, receive, send))  # type: ignore[arg-type]

    assert sent[0]["status"] == 413
    assert read == []


def test_an_upload_without_its_size_is_refused(tmp_path: Path) -> None:
    app = create_app(web_dist=tmp_path, database=NO_DATABASE, photo_store=FakeStore())
    app.dependency_overrides[require_author] = lambda: Author(AUTHOR, None, is_admin=True)
    # No database here: the archived check (#81) is tested in test_recipe_states.py.
    app.dependency_overrides[refuse_archived] = lambda: None
    chunks = iter([photo()])

    response = TestClient(app).put("/recipes/api/admin/recipes/1/photo", content=chunks)

    assert response.status_code == 411


# ---------- the Recipe's photo (recipes-dev) ----------


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def client(conn: Conn, tmp_path: Path, store: FakeStore) -> TestClient:
    database = OneConnectionDatabase(conn)
    app = create_app(
        web_dist=tmp_path,
        database=database,
        auth=AdminAuth(verifier=None),
        processing=Processing(database, None, None, submit=lambda _: None),
        revisions=Revisions(database, None, None, None, submit=lambda t: t()),
        photo_store=store,
    )
    app.dependency_overrides[require_author] = lambda: the_admin(conn)
    return TestClient(app)


def working_copy_names(conn: Conn, recipe_id: int) -> tuple[Any, ...]:
    row = conn.execute(
        "select photo_large, photo_small from recipe_contents where recipe_id = %s and role = 'working_copy'",
        (recipe_id,),
    ).fetchone()
    assert row is not None
    return tuple(row)


def test_the_author_adds_a_photo_to_a_draft(conn: Conn, client: TestClient, store: FakeStore) -> None:
    recipe_id = draft(conn)
    assert client.get(f"/recipes/api/admin/recipes/{recipe_id}/photo").json() == {"photo": None}

    response = client.put(f"/recipes/api/admin/recipes/{recipe_id}/photo", content=photo("HEIF"))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    large, small = working_copy_names(conn, recipe_id)
    assert response.json() == {
        "photo": {"large": f"https://cdn.test/photos/{large}", "small": f"https://cdn.test/photos/{small}"}
    }
    assert opened(store.files[large]).size == (1600, 1600)
    assert opened(store.files[small]).size == (600, 600)
    assert client.get(f"/recipes/api/admin/recipes/{recipe_id}/photo").json() == response.json()


def test_a_replaced_photo_gets_new_names_and_its_old_files_stay(
    conn: Conn, client: TestClient, store: FakeStore
) -> None:
    recipe_id = draft(conn)
    client.put(f"/recipes/api/admin/recipes/{recipe_id}/photo", content=photo())
    first = working_copy_names(conn, recipe_id)

    assert client.put(f"/recipes/api/admin/recipes/{recipe_id}/photo", content=photo("PNG")).status_code == 200

    second = working_copy_names(conn, recipe_id)
    assert set(first).isdisjoint(second)
    assert set(store.files) == {*first, *second}


def test_the_upload_sends_the_square_to_keep(conn: Conn, client: TestClient, store: FakeStore) -> None:
    recipe_id = draft(conn)

    response = client.put(
        f"/recipes/api/admin/recipes/{recipe_id}/photo",
        params={"x": "0", "y": "0", "size": "1"},
        content=saved(bands((4000, 2000), RED, BLUE)),
    )

    assert response.status_code == 200
    large, _ = working_copy_names(conn, recipe_id)
    assert near(colour_at_middle(store.files[large]), RED)


@pytest.mark.parametrize(
    ("params", "says"),
    [
        ({"x": "0", "y": "0"}, "x, y and size"),
        ({"x": "0", "y": "0", "size": "big"}, "x, y and size"),
        ({"x": "-0.1", "y": "0", "size": "0.5"}, "x, y and size"),
        ({"x": "0", "y": "0", "size": "0"}, "x, y and size"),
        ({"x": "0", "y": "0", "size": "nan"}, "x, y and size"),
        ({"x": "0.6", "y": "0", "size": "1"}, "past the edge"),
    ],
    ids=["missing", "not-a-number", "below-0", "size-0", "nan", "past-the-edge"],
)
def test_a_bad_crop_is_refused_and_changes_nothing(
    conn: Conn, client: TestClient, store: FakeStore, params: dict[str, str], says: str
) -> None:
    recipe_id = draft(conn)

    response = client.put(f"/recipes/api/admin/recipes/{recipe_id}/photo", params=params, content=photo())

    assert response.status_code == 422
    assert says in response.json()["detail"]
    assert working_copy_names(conn, recipe_id) == (None, None)
    assert store.files == {}


def test_a_file_that_isnt_a_photo_is_refused_and_changes_nothing(
    conn: Conn, client: TestClient, store: FakeStore
) -> None:
    recipe_id = draft(conn)

    response = client.put(f"/recipes/api/admin/recipes/{recipe_id}/photo", content=b"GIF89a not really")

    assert response.status_code == 422
    assert "JPEG, PNG, WebP or HEIC" in response.json()["detail"]
    assert working_copy_names(conn, recipe_id) == (None, None)
    assert store.files == {}


def test_an_unknown_recipe_is_not_found(client: TestClient) -> None:
    assert client.put("/recipes/api/admin/recipes/999999999/photo", content=photo()).status_code == 404
    assert client.get("/recipes/api/admin/recipes/999999999/photo").status_code == 404


def test_the_photo_goes_live_with_the_publish_and_a_reader_sees_it(
    conn: Conn, client: TestClient, store: FakeStore
) -> None:
    recipe_id = draft(conn)
    client.put(f"/recipes/api/admin/recipes/{recipe_id}/photo", content=photo())
    large, small = working_copy_names(conn, recipe_id)

    published = client.post(f"/recipes/api/admin/recipes/{recipe_id}/publish")
    assert published.status_code == 200

    page = client.get(f"/recipes/api/recipes/{published.json()['recipe']['slug']}").json()
    assert page["photo"] == {"large": f"https://cdn.test/photos/{large}", "small": f"https://cdn.test/photos/{small}"}
    # Its Milestone keeps both names.
    row = conn.execute(
        "select content->'photo' from recipe_milestones where recipe_id = %s", (recipe_id,)
    ).fetchone()
    assert row is not None and row[0] == {"large": large, "small": small}
    # Published: no changes in progress to add a photo to (pending changes come later), but
    # the step still shows the live photo.
    assert client.put(f"/recipes/api/admin/recipes/{recipe_id}/photo", content=photo()).status_code == 409
    assert client.get(f"/recipes/api/admin/recipes/{recipe_id}/photo").json() == {"photo": page["photo"]}


def test_the_home_page_card_shows_the_600_px_photo(conn: Conn, client: TestClient) -> None:
    recipe_id = draft(conn)
    client.put(f"/recipes/api/admin/recipes/{recipe_id}/photo", content=photo())
    _, small = working_copy_names(conn, recipe_id)
    slug = client.post(f"/recipes/api/admin/recipes/{recipe_id}/publish").json()["recipe"]["slug"]

    cards = {c["slug"]: c for c in client.get("/recipes/api/recipes").json()["recipes"]}

    assert cards[slug]["photo"] == f"https://cdn.test/photos/{small}"


def test_a_recipe_without_a_photo_has_none(conn: Conn, client: TestClient) -> None:
    recipe_id = draft(conn)
    slug = client.post(f"/recipes/api/admin/recipes/{recipe_id}/publish").json()["recipe"]["slug"]

    assert client.get(f"/recipes/api/recipes/{slug}").json()["photo"] is None
    cards = {c["slug"]: c for c in client.get("/recipes/api/recipes").json()["recipes"]}
    assert cards[slug]["photo"] is None


def test_the_admin_area_shows_storage_used(client: TestClient) -> None:
    report = client.get("/recipes/api/admin/storage").json()

    assert report["limit_bytes"] == 1024**3
    assert report["used_bytes"] >= 0
    assert report["warn"] is (report["used_bytes"] >= 0.8 * 1024**3)


PHOTO_FILE = "dWWNyQfmU83OfZJpUZGHQx-1600.webp"


def photo_client(tmp_path: Path, store: FakeStore) -> TestClient:
    return TestClient(create_app(web_dist=tmp_path, database=NO_DATABASE, photo_store=store, authors=FakeAuthors()))


def test_this_site_serves_a_photo_cached_for_a_year(tmp_path: Path) -> None:
    store = FakeStore()
    store.put(PHOTO_FILE, b"webp bytes")
    client = photo_client(tmp_path, store)

    response = client.get(f"/recipes/photos/{PHOTO_FILE}")

    assert response.status_code == 200
    assert response.content == b"webp bytes"
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["cache-control"] == CACHE_CONTROL
    assert client.head(f"/recipes/photos/{PHOTO_FILE}").status_code == 200


@pytest.mark.parametrize(
    "name",
    ["ZZZZZZZZZZZZZZZZZZZZZZ-1600.webp", "abc-1600.webp", "dWWNyQfmU83OfZJpUZGHQx-800.webp", "..secret", "x.png"],
)
def test_a_photo_that_isnt_there_or_isnt_a_photo_name_is_not_found(tmp_path: Path, name: str) -> None:
    response = photo_client(tmp_path, FakeStore()).get(f"/recipes/photos/{name}")

    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"


def test_storage_down_is_a_retryable_503(tmp_path: Path) -> None:
    response = photo_client(tmp_path, FakeStore()).get("/recipes/photos/down_WWNyQfmU83OfZJpUZ-600.webp")

    assert response.status_code == 503
    assert response.headers["retry-after"] == "30"
    assert response.headers["cache-control"] == "no-store"
