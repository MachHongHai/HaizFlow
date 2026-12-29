"""Lightweight source-only coverage previews, with no OCR/model/render work."""

import hashlib
import json
import os
from pathlib import Path

from haizflow.services.ocr_regions import normalize_region


def source_key(video) -> str:
    path = str((video.files or {}).get("video_input") or "")
    try:
        if not Path(path).is_file():
            return ""
        state = Path(path).stat()
        identity = [path, state.st_size, state.st_mtime_ns]
    except OSError:
        return ""
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def scan_preview(video, video_dir: str) -> tuple[dict, bool]:
    """Return geometry and a verified negative result, without triggering detection."""
    cache = (video.files or {}).get("ocr_region") or str(Path(video_dir) / "temp/original_subtitle_region.json")
    try:
        # This is a tiny geometry record, never a video or a model cache.
        limit = 64 * 1024
        with Path(cache).open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            return {}, False
        payload = json.loads(data.decode("utf-8"))
        if not isinstance(payload, dict):
            return {}, False
        if "source" not in payload:
            # Older projects can contain geometry without a source stamp.
            return normalize_region(payload.get("region", payload)), False
        path = os.path.abspath(video.files.get("video_input") or "")
        state = os.stat(path)
        if payload["source"] != {"path": path, "size": state.st_size, "mtime_ns": state.st_mtime_ns}:
            return {}, False
        expected = (video.checkpoints or {}).get("source_observation")
        if expected and payload.get("source_observation") != expected:
            return {}, False
        if "region" in payload and payload["region"] is None:
            return {}, True
        return normalize_region(payload.get("region")), False
    except (OSError, ValueError, TypeError):
        return {}, False
