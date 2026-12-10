"""Photos (spec §9; #52): the Author adds one photo to a Recipe in the Photo & publish step.

Upload: browser -> FastAPI -> a public Supabase Storage bucket, `photos`
(supabase/migrations/20261207140000_recipe_photos.sql). The browser loads the files straight from
Supabase's CDN at `<SUPABASE_URL>/storage/v1/object/public/photos/<name>`. Only FastAPI writes,
with the project's secret key; the bucket's objects keep row-level security with no policies, so
nobody else can list, upload, replace or delete.

- Accepted: JPEG, PNG, WebP and HEIC (the file's own bytes decide, not its name or type), up to
  20 MB. A larger upload is refused from its Content-Length before the body is read; one without
  a Content-Length is refused too, so the limit can't be dodged.
- Processing (`make_webps`), in a worker thread, never on the request loop: Pillow with the
  pillow-heif plugin turns the photo upright from its EXIF orientation and saves two WebP files,
  about 1600 px on the long edge for the recipe page and about 600 px for cards. Nothing is
  cropped or enlarged, the original isn't kept, and its metadata (EXIF, including any location)
  is dropped; the colour profile stays.
- Names and caching: a random name per upload (`new_names`), stored with
  `Cache-Control: public, max-age=31536000, immutable` and never overwritten. A replaced photo
  gets new names and the old files stay, for Milestones.

The photo belongs to the Working copy (`recipe_contents.photo_large` and `photo_small`), and a
Publish makes it live with the rest of the content.

Storage used (`storage_used`) is the sum of the bucket's object sizes; the Admin area warns at
80% of the free plan's 1 GB.
"""

import io
import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx2
import psycopg
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

logger = logging.getLogger("uvicorn.error")

register_heif_opener()

BUCKET = "photos"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
LARGE_EDGE = 1600
SMALL_EDGE = 600
WEBP_QUALITY = 82
# Pillow's names for the formats §9 accepts; pillow-heif reads HEIC as "HEIF". "MPO" is a JPEG
# carrying a second image after the photo (an iPhone HDR gain map, a camera's preview): Pillow
# opens it at the first image, which is the photo.
ACCEPTED_FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "HEIF"}
CACHE_CONTROL = "public, max-age=31536000, immutable"
# Supabase's free plan includes 1 GB of Storage; the Admin area warns at 80% of it.
STORAGE_LIMIT_BYTES = 1024**3

TOO_LARGE = "That photo is over 20 MB. Pick a smaller one."
NOT_A_PHOTO = "That file isn't a photo we can use. Pick a JPEG, PNG, WebP or HEIC."
# A 48 MP phone photo is well under this; a small file that decodes to far more pixels (a
# "decompression bomb") would take gigabytes of memory.
MAX_PIXELS = 60_000_000
TOO_MANY_PIXELS = "That photo has too many pixels (over 60 megapixels). Pick a smaller one."

Conn = psycopg.Connection[Any]


class PhotoRejected(Exception):
    """The upload can't be used: `detail` says why, for the Author."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class Webps:
    large: bytes
    small: bytes


def _resized(image: Image.Image, edge: int) -> Image.Image:
    """A copy whose long edge is at most `edge`, keeping the whole picture (never enlarged)."""
    copy = image.copy()
    copy.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    return copy


def _webp(image: Image.Image, icc_profile: bytes | None) -> bytes:
    out = io.BytesIO()
    options: dict[str, Any] = {"quality": WEBP_QUALITY, "method": 4}
    if icc_profile:
        options["icc_profile"] = icc_profile
    image.save(out, "WEBP", **options)
    return out.getvalue()


def _to_rgb(image: Image.Image, icc_profile: bytes | None) -> tuple[Image.Image, bytes | None]:
    """RGB (or RGBA when it has transparency), with the colour profile that still fits it.

    An RGB photo keeps its own profile (an iPhone's Display P3, say). Any other mode (CMYK,
    greyscale) is converted to sRGB through its profile when it has one, and then carries none,
    since its profile describes the old pixels. 16-bit greyscale is scaled to 8 bits first."""
    if image.mode in ("I;16", "I;16B", "I;16L", "I"):
        image = image.point(lambda v: v / 256).convert("L")
    elif image.mode == "F":
        image = image.convert("L")
    has_alpha = image.mode in ("RGBA", "LA", "PA") or (
        image.mode == "P" and "transparency" in image.info
    )
    target = "RGBA" if has_alpha else "RGB"
    if image.mode in ("RGB", "RGBA"):
        return image.convert(target), icc_profile
    if icc_profile and image.mode in ("CMYK", "L"):
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
            converted = ImageCms.profileToProfile(
                image, source, ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
        except ImageCms.PyCMSError:
            # A profile that doesn't fit the pixels: convert without it.
            converted = None
        if converted is not None:
            return converted, None
    return image.convert(target), None


def make_webps(data: bytes) -> Webps:
    """The two WebP files for an uploaded photo. Raises PhotoRejected for anything that isn't a
    JPEG, PNG, WebP or HEIC Pillow can read. CPU-bound: call it off the request loop."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.format not in ACCEPTED_FORMATS:
                logger.info("Photo refused: format %s", opened.format)
                raise PhotoRejected(NOT_A_PHOTO)
            width, height = opened.size
            if width * height > MAX_PIXELS:
                raise PhotoRejected(TOO_MANY_PIXELS)
            icc_profile = opened.info.get("icc_profile")
            # A JPEG can decode straight at a smaller size, which is much quicker.
            opened.draft("RGB", (LARGE_EDGE, LARGE_EDGE))
            upright = ImageOps.exif_transpose(opened)
            image, icc_profile = _to_rgb(upright, icc_profile)
    except PhotoRejected:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        logger.info("Photo refused: %s", type(exc).__name__)
        raise PhotoRejected(NOT_A_PHOTO) from exc
    large = _resized(image, LARGE_EDGE)
    small = _resized(large, SMALL_EDGE)
    return Webps(_webp(large, icc_profile), _webp(small, icc_profile))


def new_names() -> tuple[str, str]:
    """Fresh random names for one upload's two files: large, then small."""
    stem = secrets.token_urlsafe(16)
    return f"{stem}-{LARGE_EDGE}.webp", f"{stem}-{SMALL_EDGE}.webp"


# ---------- Supabase Storage ----------


class StorageUnavailable(Exception):
    """Storage refused or couldn't be reached; nothing about the Recipe changed."""


class PhotoStore(Protocol):
    def put(self, name: str, data: bytes) -> None: ...

    def public_url(self, name: str) -> str | None: ...


class SupabaseStorage:
    """The `photos` bucket, written with the project's secret key (never sent to the browser,
    never logged). Without SUPABASE_URL and SUPABASE_SECRET_KEY, uploads fail with
    StorageUnavailable."""

    def __init__(
        self, supabase_url: str | None, secret_key: str | None, http: httpx2.Client | None = None
    ) -> None:
        self.base = supabase_url.rstrip("/") if supabase_url else None
        self._key = secret_key
        self._http = http or httpx2.Client(timeout=30)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "SupabaseStorage":
        return cls(env.get("SUPABASE_URL") or None, env.get("SUPABASE_SECRET_KEY") or None)

    def put(self, name: str, data: bytes) -> None:
        if self.base is None or not self._key:
            logger.error("Photo upload refused: set SUPABASE_URL and SUPABASE_SECRET_KEY")
            raise StorageUnavailable("not configured")
        try:
            response = self._http.post(
                f"{self.base}/storage/v1/object/{BUCKET}/{name}",
                content=data,
                headers={
                    "apikey": self._key,
                    "Authorization": f"Bearer {self._key}",
                    "Content-Type": "image/webp",
                    "Cache-Control": CACHE_CONTROL,
                    # A name is never reused: refuse rather than replace.
                    "x-upsert": "false",
                },
            )
        except httpx2.HTTPError as exc:
            logger.warning("Photo upload failed: %s", type(exc).__name__)
            raise StorageUnavailable("unreachable") from exc
        if response.status_code != 200:
            logger.warning("Photo upload refused by Storage: HTTP %s", response.status_code)
            raise StorageUnavailable(f"HTTP {response.status_code}")

    def public_url(self, name: str) -> str | None:
        if self.base is None:
            logger.error("Photo not shown: set SUPABASE_URL")
            return None
        return f"{self.base}/storage/v1/object/public/{BUCKET}/{name}"


def photo_urls(store: PhotoStore, names: Mapping[str, str] | None) -> dict[str, str] | None:
    """The photo's two public URLs, `large` (1600 px) and `small` (600 px), or None (also when
    Storage isn't configured, rather than a broken image)."""
    if names is None:
        return None
    large, small = store.public_url(names["large"]), store.public_url(names["small"])
    if large is None or small is None:
        return None
    return {"large": large, "small": small}


# ---------- the Recipe's photo ----------


class NoWorkingCopy(Exception):
    """The Recipe has no Working copy to add a photo to."""


def working_copy_photo(conn: Conn, recipe_id: int) -> dict[str, str] | None:
    """The Working copy's photo names (`large`, `small`), or None. Raises NoWorkingCopy."""
    row = conn.execute(
        "select photo_large, photo_small from recipe_contents"
        " where recipe_id = %s and role = 'working_copy'",
        (recipe_id,),
    ).fetchone()
    if row is None:
        raise NoWorkingCopy(recipe_id)
    return None if row[0] is None else {"large": row[0], "small": row[1]}


def live_photo(conn: Conn, recipe_id: int) -> dict[str, str] | None:
    """The live content's photo names, or None."""
    row = conn.execute(
        "select photo_large, photo_small from recipe_contents where recipe_id = %s and role = 'live'",
        (recipe_id,),
    ).fetchone()
    return None if row is None or row[0] is None else {"large": row[0], "small": row[1]}


def set_photo(conn: Conn, recipe_id: int, large: str, small: str) -> None:
    """The Working copy's photo is now these files. The old files stay in Storage.

    `updated_at` is left alone: it is the version the draft page's 5 s check compares, and the
    photo has its own panel, so a new photo mustn't read as "Changed on another device"."""
    updated = conn.execute(
        "update recipe_contents set photo_large = %s, photo_small = %s"
        " where recipe_id = %s and role = 'working_copy'",
        (large, small, recipe_id),
    )
    if updated.rowcount != 1:
        raise NoWorkingCopy(recipe_id)


def storage_used(conn: Conn) -> int:
    """Bytes stored in the photos bucket."""
    row = conn.execute(
        "select coalesce(sum((metadata->>'size')::bigint), 0)::bigint from storage.objects"
        " where bucket_id = %s",
        (BUCKET,),
    ).fetchone()
    assert row is not None
    used: int = row[0]
    return used


def storage_report(used: int) -> dict[str, Any]:
    return {
        "used_bytes": used,
        "limit_bytes": STORAGE_LIMIT_BYTES,
        # 80%, in whole numbers.
        "warn": used * 5 >= STORAGE_LIMIT_BYTES * 4,
    }
