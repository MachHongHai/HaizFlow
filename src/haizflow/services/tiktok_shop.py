"""Read and validate HaizFlow's optional, public affiliate catalog."""

from __future__ import annotations

import io
import json
import math
import os
import re
import time
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

CATALOG_ROOT = "https://raw.githubusercontent.com/MachHongHai/HaizFlow/main/catalog/"
CATALOG_URL = CATALOG_ROOT + "tiktok-shop.json"
DIRECTORY_URL = CATALOG_ROOT + "tiktok-products.json"
VIDEO_CATALOG_URL = CATALOG_ROOT + "tiktok-shop-v3.json"
VIDEO_DIRECTORY_URL = CATALOG_ROOT + "tiktok-products-v3.json"
MAX_PRODUCTS = 6
MAX_DIRECTORY_PRODUCTS = 40
MAX_JSON = 24 * 1024
MAX_DIRECTORY_JSON = 144 * 1024
MAX_PHOTO = 192 * 1024
MAX_CACHE_AGE = 24 * 60 * 60
_PHOTO_NAME = re.compile(r"[a-zA-Z0-9_-]{1,64}\.(?:jpg|jpeg|png|webp)\Z")
_LINK_PATHS = {
    "vt.tiktok.com": r"/[A-Za-z0-9_-]+/?",
    "vm.tiktok.com": r"/[A-Za-z0-9_-]+/?",
    "shop.tiktok.com": r"/view/product/[0-9]+/?",
    "www.tiktok.com": r"/(?:t/[A-Za-z0-9_-]+|shop/p/(?:[A-Za-z0-9_%.-]+/)?[0-9]+)/?",
}
_VIDEO_LINK_PATHS = {
    "vt.tiktok.com": _LINK_PATHS["vt.tiktok.com"],
    "vm.tiktok.com": _LINK_PATHS["vm.tiktok.com"],
    "www.tiktok.com": r"/(?:@[A-Za-z0-9._]+/video/[0-9]+|t/[A-Za-z0-9_-]+)/?",
}


class _CatalogNotFound(OSError):
    pass


def valid_product_link(value: object) -> bool:
    return _valid_tiktok_link(value, _LINK_PATHS, 2048)


def valid_video_link(value: object) -> bool:
    return _valid_tiktok_link(value, _VIDEO_LINK_PATHS, 1024)


def _valid_tiktok_link(value: object, patterns: dict[str, str], limit: int) -> bool:
    if not isinstance(value, str) or not 0 < len(value) <= limit:
        return False
    if not value.startswith("https://") or any(
        not 33 <= ord(char) <= 126 or char in '\\"<>#' for char in value
    ):
        return False
    try:
        parts = urlsplit(value)
        pattern = patterns.get(parts.netloc)
        return bool(parts.scheme == "https" and pattern and re.fullmatch(pattern, parts.path))
    except ValueError:
        return False


def _plain(value: object, limit: int, *, required: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit or any(
        unicodedata.category(char).startswith("C") for char in value
    ):
        raise ValueError("Tên hoặc mô tả chứa ký tự không hợp lệ hoặc quá dài.")
    result = value.strip()
    if required and not result:
        raise ValueError("Nhập tên sản phẩm.")
    return result


def validate_catalog(value: object, *, directory: bool = False, video_links: bool = False) -> dict:
    version = 3 if video_links else (2 if directory else 1)
    maximum = MAX_DIRECTORY_PRODUCTS if directory else MAX_PRODUCTS
    fields = {"name", "description", "url", "image"}
    if video_links:
        fields.add("video_url")
    if (
        not isinstance(value, dict)
        or set(value) != {"version", "enabled", "products"}
        or type(value["version"]) is not int
        or value["version"] != version
        or type(value["enabled"]) is not bool
        or not isinstance(value["products"], list)
        or len(value["products"]) > maximum
    ):
        raise ValueError(f"Danh sách không đúng định dạng hoặc có quá {maximum} sản phẩm.")

    products = []
    seen = set()
    for number, product in enumerate(value["products"], 1):
        try:
            if (
                not isinstance(product, dict)
                or not {"name", "url"} <= set(product)
                or set(product) - fields
            ):
                raise ValueError("Thông tin sản phẩm không đúng định dạng.")
            name = _plain(product["name"], 100, required=True)
            description = _plain(product.get("description", ""), 180)
            link = product["url"]
            image = product.get("image", "")
            if not valid_product_link(link):
                raise ValueError("Dán liên kết sản phẩm TikTok Shop hợp lệ (HTTPS).")
            if link in seen:
                raise ValueError("Liên kết bị trùng.")
            if not isinstance(image, str) or (image and not _PHOTO_NAME.fullmatch(image)):
                raise ValueError("Tên ảnh không hợp lệ.")
            seen.add(link)
            row = {"name": name, "description": description, "url": link, "image": image}
            if "video_url" in product:
                video_link = product["video_url"]
                if not valid_video_link(video_link) or video_link == link:
                    raise ValueError("Liên kết video TikTok không hợp lệ hoặc trùng link sản phẩm.")
                row["video_url"] = video_link
            products.append(row)
        except ValueError as exc:
            raise ValueError(f"Sản phẩm {number}: {exc}") from exc
    return {"version": version, "enabled": value["enabled"], "products": products}


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Danh sách chứa trường trùng lặp.")
    return result


def _decode_json(data: bytes) -> object:
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Danh sách không đọc được.") from exc


def parse_catalog(data: bytes, *, directory: bool = False, video_links: bool = False) -> dict:
    if len(data) > (MAX_DIRECTORY_JSON if directory else MAX_JSON):
        raise ValueError("Danh sách quá lớn.")
    return validate_catalog(_decode_json(data), directory=directory, video_links=video_links)


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(data)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def cached_catalog(path: Path, *, now: float, directory: bool = False) -> dict | None:
    limit = (MAX_DIRECTORY_JSON if directory else MAX_JSON) + 1024
    try:
        with path.open("rb") as file:
            data = file.read(limit + 1)
        if len(data) > limit:
            return None
        cache = _decode_json(data)
        if not isinstance(cache, dict):
            return None
        timestamp = cache.get("fetched_at")
        if (
            type(timestamp) not in (float, int)
            or not math.isfinite(timestamp)
            or not 0 <= now - timestamp <= MAX_CACHE_AGE
        ):
            return None
        value = cache.get("catalog")
        return validate_catalog(value, directory=directory,
                                video_links=isinstance(value, dict) and value.get("version") == 3)
    except (OSError, ValueError, OverflowError):
        return None


def download(url: str, limit: int, deadline: float) -> bytes:
    from http.client import HTTPException
    from urllib.error import HTTPError
    from urllib.request import HTTPRedirectHandler, Request, build_opener

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    request = Request(url, headers={"Accept-Encoding": "identity", "User-Agent": "HaizFlow"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=min(3.0, remaining)) as response:
            if response.status != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Unexpected catalog response")
            data = bytearray()
            while len(data) <= limit:
                if time.monotonic() >= deadline:
                    raise TimeoutError
                chunk = response.read1(min(16_384, limit + 1 - len(data)))
                if not chunk:
                    return bytes(data)
                data.extend(chunk)
    except HTTPError as exc:
        exc.close()
        if exc.code == 404:
            raise _CatalogNotFound("Catalog not found") from exc
        raise OSError("Catalog request failed") from exc
    except HTTPException as exc:
        raise OSError("Catalog request failed") from exc
    raise ValueError("Catalog response too large")


def load_catalog(cache_path: Path, deadline: float, *, directory: bool = False) -> dict | None:
    url, limit = (DIRECTORY_URL, MAX_DIRECTORY_JSON) if directory else (CATALOG_URL, MAX_JSON)
    video_url = VIDEO_DIRECTORY_URL if directory else VIDEO_CATALOG_URL
    try:
        catalog = parse_catalog(download(video_url, limit, deadline), directory=directory, video_links=True)
    except (OSError, ValueError):
        try:
            catalog = parse_catalog(download(url, limit, deadline), directory=directory)
        except _CatalogNotFound:
            cached = cached_catalog(cache_path, now=time.time(), directory=directory)
            if cached is not None or not directory:
                return cached
            try:
                return parse_catalog(download(CATALOG_URL, MAX_JSON, deadline))
            except (OSError, ValueError):
                return None
        except (OSError, ValueError):
            return cached_catalog(cache_path, now=time.time(), directory=directory)

    try:
        data = json.dumps({"fetched_at": time.time(), "catalog": catalog}, ensure_ascii=False)
        atomic_write(cache_path, data.encode("utf-8"))
    except OSError:
        pass  # Read-only installs can still show the online catalog.
    return catalog


def thumbnail(data: bytes, *, max_pixels: int = 4_000_000) -> bytes:
    from PIL import Image, ImageOps

    try:
        source_image = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
    except Image.DecompressionBombError as exc:
        raise ValueError("Ảnh quá lớn.") from exc
    with source_image as source:
        if source.width * source.height > max_pixels or getattr(source, "n_frames", 1) != 1:
            raise ValueError("Ảnh quá lớn hoặc là ảnh động.")
        image = ImageOps.exif_transpose(source)
        image.thumbnail((256, 256), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        # Re-encode without original metadata or content outside the raster.
        rgb = Image.new("RGB", image.size, "#211f1c")
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
        else:
            rgb.paste(image.convert("RGB"))
        rgb.save(output, format="JPEG", quality=86)
        return output.getvalue()
