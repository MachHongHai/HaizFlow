"""Validated timeline audio and picture-in-picture source clips."""

import json
import math
import os
import threading
from pathlib import Path
from uuid import uuid4

from haizflow.schemas.editor import EditorAsset, EditorClip, EditorTrack
from haizflow.services import editor_documents, manual_automation, video_store
from haizflow.services.media_library import _run_media
from haizflow.services.source_media import SOURCE_AUDIO_EXTENSIONS, SOURCE_VIDEO_EXTENSIONS
from haizflow.utils.ffmpeg import _binary

MAX_AUDIO_LAYERS = 16
MIN_DURATION = 80
VIDEO_PREFIX = "manual-video-"
AUDIO_PREFIX = "manual-audio-"
VIDEO_CONTAINERS = frozenset({"mov", "mp4", "matroska", "webm", "avi", "mpeg", "mpegts", "asf"})
AUDIO_CONTAINERS = frozenset({"mov", "mp4", "mp3", "wav", "flac", "aac", "ogg", "asf"})


class NoAudioStream(ValueError):
    pass


def is_added_audio(clip) -> bool:
    return bool(clip and clip.kind == "audio" and clip.track_id.startswith(AUDIO_PREFIX))


def set_audio_loop(document, clip, enabled: bool) -> None:
    asset = editor_documents.asset_by_id(document, clip.asset_id)
    if not asset or asset.duration_ms < MIN_DURATION or clip.loop == enabled:
        return
    remaining = document.sequence.duration_ms - clip.start_ms
    if remaining < MIN_DURATION:
        return
    old = clip.model_copy(deep=True) if manual_automation.points(clip) else None
    if enabled:
        next_start = min((item.start_ms for item in document.clips
                          if item.track_id == clip.track_id and item.start_ms >= clip.start_ms + clip.duration_ms),
                         default=document.sequence.duration_ms)
        clip.duration_ms = min(remaining, next_start - clip.start_ms)
    else:
        clip.source_in_ms = min(clip.source_in_ms % asset.duration_ms, asset.duration_ms - MIN_DURATION)
        clip.duration_ms = min(clip.duration_ms, asset.duration_ms - clip.source_in_ms)
    clip.loop = enabled
    clip.source_out_ms = clip.source_in_ms + clip.duration_ms
    clip.fade_in_ms = min(clip.fade_in_ms, clip.duration_ms)
    clip.fade_out_ms = min(clip.fade_out_ms, clip.duration_ms)
    if old and old.duration_ms != clip.duration_ms:
        manual_automation.retime_after_trim(clip, old)


def is_media_clip(clip) -> bool:
    return bool(clip and (is_added_audio(clip)
                         or (clip.kind == "video" and clip.track_id.startswith(VIDEO_PREFIX))))


def has_audio(clip) -> bool:
    return is_media_clip(clip) and (clip.kind == "audio" or (
        clip.metadata.get("has_audio", False) and not clip.metadata.get("audio_detached")))


def extract_audio_stream(source, destination, cancel, *, timeout=600):
    """Extract the first audio stream to a local lossless file, with no picture."""
    _run_media([_binary("ffmpeg"), "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
                "-format_whitelist", ",".join(sorted(VIDEO_CONTAINERS)),
                "-i", str(source), "-map", "0:a:0", "-vn", "-map_metadata", "-1", "-c:a", "flac",
                "-abort_on", "empty_output_stream", "-f", "flac", str(destination)], cancel, timeout=timeout)


def _extract_editor_audio(video_id, source, duration, cancel):
    asset_id = editor_documents.new_id("asset")
    directory = Path(video_store.get_video_dir(video_id)) / "input" / "editor_assets"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{asset_id}.flac"
    temporary = destination.with_suffix(".part")
    try:
        extract_audio_stream(source, temporary, cancel, timeout=max(30, min(600, duration / 2)))
        actual_duration = float(_run_media([_binary("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
            "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(temporary)], cancel))
        if not math.isfinite(actual_duration) or actual_duration < MIN_DURATION / 1000:
            raise NoAudioStream("The video has no usable audio stream.")
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return EditorAsset(asset_id=asset_id, kind="audio", name=source.stem, path=str(destination),
                       duration_ms=round(actual_duration * 1000), fingerprint=editor_documents._fingerprint(str(destination)))


def import_media(video_id, source, kind, cancel=None):
    path = Path(source).resolve()
    extract_audio = kind == "audio" and path.suffix.casefold() in SOURCE_VIDEO_EXTENSIONS
    extensions = SOURCE_VIDEO_EXTENSIONS if kind == "video" or extract_audio else SOURCE_AUDIO_EXTENSIONS
    if path.suffix.casefold() not in extensions or not path.is_file():
        raise ValueError("Unsupported media file.")
    info = json.loads(_run_media([_binary("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
        "-show_entries", "format=duration,format_name:stream=codec_type,width,height:stream_disposition=attached_pic",
        "-of", "json", str(path)], cancel or threading.Event()))
    container = info.get("format") or {}
    allowed = VIDEO_CONTAINERS if kind == "video" or extract_audio else AUDIO_CONTAINERS
    stream = next((item for item in info.get("streams", ()) if item.get("codec_type") == kind
                   and not item.get("disposition", {}).get("attached_pic")), None)
    duration = float(container.get("duration") or 0)
    if not allowed.intersection(str(container.get("format_name", "")).split(",")) \
            or not math.isfinite(duration) or duration < MIN_DURATION / 1000:
        raise ValueError("The file has no usable media stream.")
    if not stream and extract_audio:
        raise NoAudioStream("The video has no audio stream.")
    if not stream:
        raise ValueError("The file has no usable media stream.")
    if extract_audio:
        return _extract_editor_audio(video_id, path, duration, cancel or threading.Event()), True
    asset = (editor_documents.import_asset(video_id, str(path), kind, cancel=cancel) if cancel is not None
             else editor_documents.import_asset(video_id, str(path), kind))
    asset.duration_ms = round(duration * 1000)
    asset.width = int(stream.get("width") or 0)
    asset.height = int(stream.get("height") or 0)
    return asset, any(item.get("codec_type") == "audio" for item in info.get("streams", ()))


def add_audio(document, asset, start_ms):
    layers = [track for track in document.tracks if track.track_id.startswith(AUDIO_PREFIX)]
    duration = document.sequence.duration_ms
    if len(layers) >= MAX_AUDIO_LAYERS or duration < MIN_DURATION or asset.duration_ms < MIN_DURATION:
        return ""
    start = min(max(0, start_ms), duration - MIN_DURATION)
    length = min(duration - start, asset.duration_ms)
    track_id = AUDIO_PREFIX + uuid4().hex
    document.assets.append(asset)
    order = max(59, max((track.order for track in audio_stack(document)), default=59)) + 1
    document.tracks.append(EditorTrack(track_id=track_id, kind="music", name=asset.name, order=order))
    document.clips.append(EditorClip(clip_id=track_id, asset_id=asset.asset_id, track_id=track_id,
        kind="audio", name=asset.name, start_ms=start, duration_ms=length, source_out_ms=length,
        metadata={"asset_duration_ms": asset.duration_ms}))
    return track_id


def audio_stack(document):
    occupied = {clip.track_id for clip in document.clips if clip.kind == "audio"}
    return sorted((track for track in document.tracks if track.track_id in occupied
                   and (track.track_id.startswith(AUDIO_PREFIX) or track.track_id in {"source-audio", "music"})),
                  key=lambda track: (track.order, track.track_id))


def move_audio_track(document, track_id, anchor_id, before):
    rows = audio_stack(document)
    indices = {track.track_id: index for index, track in enumerate(rows)}
    if track_id == anchor_id or track_id not in indices or anchor_id not in indices:
        return
    source, anchor = indices[track_id], indices[anchor_id]
    destination = anchor + int(not before) - int(source < anchor)
    if source == destination or any(row.locked for row in rows[min(source, destination):max(source, destination) + 1]):
        return
    orders = sorted(row.order for row in rows)
    rows.insert(destination, rows.pop(source))
    for row, position in zip(rows, orders, strict=True):
        row.order = position


def audio_layers(document):
    tracks = {track.track_id for track in document.tracks if track.visible and not track.muted}
    assets = {asset.asset_id: asset for asset in document.assets}
    return [(clip, assets[clip.asset_id]) for clip in document.clips if has_audio(clip)
            and clip.track_id in tracks and clip.enabled and not clip.muted
            and (clip.volume_percent > 0 or manual_automation.points(clip))
            and clip.asset_id in assets]
