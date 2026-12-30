"""App-owned media copies, independent of originals and project storage."""

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from time import monotonic, time_ns
from uuid import uuid4

from haizflow.config import RUNTIME_DATA_DIR
from haizflow.core.storage_ownership import owned_path, safe_tree
from haizflow.services.source_media import SOURCE_AUDIO_EXTENSIONS, SOURCE_VIDEO_EXTENSIONS
from haizflow.utils.atomic_file import atomic_json
from haizflow.utils.ffmpeg import _binary

LIBRARY_ROOT = Path(RUNTIME_DATA_DIR) / "media-library"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
WATERMARK_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}
EXTENSIONS = {"image": IMAGE_EXTENSIONS, "video": SOURCE_VIDEO_EXTENSIONS, "audio": SOURCE_AUDIO_EXTENSIONS}
_LOCK = threading.RLock()
_ID = re.compile(r"[0-9a-f]{64}")


class ImportCancelled(Exception):
    pass


def _root() -> Path:
    return owned_path(LIBRARY_ROOT, LIBRARY_ROOT, allow_root=True)


def download_root() -> Path:
    root = _root()
    owned_path(root / ".downloads", root)
    return root


def _media_kind(extension: str) -> str:
    return next((kind for kind, values in EXTENSIONS.items() if extension in values), "")


def _media_filename(name: str, suffix: str) -> str:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(name).stem).strip(" .")[:100].rstrip(" .")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if stem.split(".")[0].upper() in reserved:
        stem = "media-" + stem
    return (stem or "media") + suffix


def accepts(record, usage: str) -> bool:
    kind, extension = record["kind"], record["extension"]
    return (usage == kind or usage == "all" or usage == "source" and kind in {"video", "audio"}
            or usage == "watermark-video" and kind == "video" and extension in WATERMARK_VIDEO_EXTENSIONS)


def _record(root: Path, media_id: str) -> dict:
    if not _ID.fullmatch(media_id):
        raise ValueError("Invalid library item.")
    folder = owned_path(root / media_id, root)
    meta = owned_path(folder / "item.json", root)
    if meta.stat().st_size > 8192:
        raise ValueError("Invalid library item metadata.")
    record = json.loads(meta.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or not isinstance(record.get("extension"), str):
        raise ValueError("Invalid library item metadata.")
    extension = record["extension"]
    kind = _media_kind(extension)
    if not kind or kind != record.get("kind") or record.get("id") != media_id:
        raise ValueError("Invalid library file type.")
    name = str(record.get("name", ""))[:255]
    path = owned_path(folder / "content" / _media_filename(name, extension), root)
    if not path.is_file() or path.stat().st_size <= 0:
        raise FileNotFoundError("Library media is unavailable.")
    thumb = owned_path(folder / "thumbnail.jpg", root)
    return {"id": media_id, "name": name, "kind": kind,
            "extension": extension, "bytes": path.stat().st_size, "added": int(record.get("added", 0)),
            "durationMs": max(0, int(record.get("durationMs", 0))),
            "path": str(path), "thumbnail": str(thumb) if thumb.is_file() else ""}


def list_items() -> list[dict]:
    root = _root()
    if not root.is_dir():
        return []
    records = []
    for folder in root.iterdir():
        if not _ID.fullmatch(folder.name):
            continue
        try:
            records.append(_record(root, folder.name))
        except (OSError, ValueError, TypeError, OverflowError):
            continue
    return sorted(records, key=lambda item: (item["added"], item["id"]), reverse=True)


def find_path(media_id: str, usage: str) -> str:
    try:
        record = _record(_root(), media_id)
        return record["path"] if accepts(record, usage) else ""
    except (OSError, ValueError, TypeError, OverflowError):
        return ""


def _check_cancel(cancel):
    if cancel.is_set():
        raise ImportCancelled()


def _run_media(command, cancel, *, timeout=15):
    _check_cancel(cancel)
    deadline = monotonic() + timeout
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        try:
            while monotonic() < deadline:
                _check_cancel(cancel)
                try:
                    output, _ = child.communicate(timeout=.15)
                    if child.returncode:
                        raise ValueError("Could not open media.")
                    return output
                except subprocess.TimeoutExpired:
                    continue
            raise ValueError("Media inspection timed out.")
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()


def _inspect(path, kind, thumbnail, cancel):
    if kind == "image":
        from PIL import Image, ImageOps

        with Image.open(path) as source:
            if source.format not in {"PNG", "JPEG", "WEBP", "BMP"}:
                raise ValueError("Unsupported image format.")
            source.draft("RGB", (640, 640))
            source.thumbnail((480, 480))
            ImageOps.exif_transpose(source).convert("RGB").save(thumbnail, quality=87)
        return 0
    info = json.loads(_run_media([_binary("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
        "-show_entries", "format=duration,format_name:stream=codec_type:stream_disposition=attached_pic",
        "-of", "json", str(path)], cancel))
    media_format = info.get("format", {})
    duration = float(media_format.get("duration") or 0)
    matching_stream = any(stream.get("codec_type") == kind and not stream.get("disposition", {}).get("attached_pic")
                          for stream in info.get("streams", ()))
    if not matching_stream or not math.isfinite(duration) or duration <= 0:
        raise ValueError("No playable media stream.")
    if kind == "video":
        # The library only opens self-contained media, not playlists or scripts
        # that point at another file, device, or network resource.
        allowed = {"mov", "mp4", "matroska", "webm", "avi", "mpeg", "mpegts", "asf"}
        if not allowed.intersection(str(media_format.get("format_name", "")).split(",")):
            raise ValueError("Unsupported video container.")
        try:
            _run_media([_binary("ffmpeg"), "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file",
                "-ss", str(min(.25, duration / 3)), "-i", str(path), "-map", "0:V:0", "-frames:v", "1",
                "-vf", "scale=480:480:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-q:v", "4", str(thumbnail)], cancel)
        except ValueError:
            thumbnail.unlink(missing_ok=True)
    else:
        allowed = {"mov", "mp4", "mp3", "wav", "flac", "aac", "ogg", "asf"}
        if not allowed.intersection(str(media_format.get("format_name", "")).split(",")):
            raise ValueError("Unsupported audio container.")
    return round(duration * 1000)


def add_file(filename, cancel, *, display_title="") -> tuple[str, bool]:
    """Copy off the UI thread and publish only complete media and metadata."""
    source = Path(filename)
    suffix = source.suffix.casefold()
    kind = _media_kind(suffix)
    if not source.is_absolute() or not kind or not source.is_file():
        raise ValueError("Choose a supported local media file.")
    root = _root()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".import-", dir=root) as work:
        folder = Path(work) / "item"
        content = folder / "content"
        content.mkdir(parents=True)
        name = _media_filename(str(display_title)[:200] + suffix, suffix) if display_title else source.name[:255]
        target = content / _media_filename(name, suffix)
        digest = hashlib.sha256(kind.encode("ascii") + b"\0")
        with source.open("rb") as reader, target.open("xb") as writer:
            while True:
                _check_cancel(cancel)
                block = reader.read(1024 * 1024)
                if not block:
                    break
                writer.write(block)
                digest.update(block)
            writer.flush()
            os.fsync(writer.fileno())
        media_id = digest.hexdigest()
        published = owned_path(root / media_id, root)
        if published.is_dir():
            _record(root, media_id)
            return media_id, False
        duration = _inspect(target, kind, folder / "thumbnail.jpg", cancel)
        atomic_json(folder / "item.json", {"id": media_id, "name": name, "extension": suffix,
                                          "kind": kind, "durationMs": duration, "added": time_ns()})
        _check_cancel(cancel)
        with _LOCK:
            try:
                folder.rename(published)
            except OSError:
                if not published.is_dir():
                    raise
                _record(root, media_id)
                return media_id, False
        return media_id, True


def remove_item(media_id: str) -> None:
    # Rename out of the catalog first; no operation ever touches the original
    # file or the copies imported into project workspaces.
    root = _root()
    with _LOCK:
        record = _record(root, media_id)
        folder = safe_tree(owned_path(root / media_id, root))
        if ({item.name for item in folder.iterdir()} - {"item.json", "thumbnail.jpg", "content"}
                or list((folder / "content").iterdir()) != [Path(record["path"])]):
            raise ValueError("Unexpected library files.")
        retired = owned_path(root / (".removed-" + uuid4().hex), root)
        folder.rename(retired)
    try:
        shutil.rmtree(safe_tree(retired))
    except OSError:
        # A player/antivirus can keep an open handle briefly on Windows. Keep
        # the removed item out of the catalog; never retry against its old ID.
        pass
