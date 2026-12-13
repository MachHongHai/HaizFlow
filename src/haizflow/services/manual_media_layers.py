"""Validated timeline audio and picture-in-picture source clips."""

import json
import math
import threading
from pathlib import Path
from uuid import uuid4

from haizflow.schemas.editor import EditorClip, EditorTrack
from haizflow.services import editor_documents
from haizflow.services.media_library import _run_media
from haizflow.services.source_media import SOURCE_AUDIO_EXTENSIONS, SOURCE_VIDEO_EXTENSIONS
from haizflow.utils.ffmpeg import _binary

MAX_AUDIO_LAYERS = 16
MIN_DURATION = 80
VIDEO_PREFIX = "manual-video-"
AUDIO_PREFIX = "manual-audio-"


def is_added_audio(clip) -> bool:
    return bool(clip and clip.kind == "audio" and clip.track_id.startswith(AUDIO_PREFIX))


def set_audio_loop(document, clip, enabled: bool) -> None:
    asset = editor_documents.asset_by_id(document, clip.asset_id)
    if not asset or asset.duration_ms < MIN_DURATION or clip.loop == enabled:
        return
    remaining = document.sequence.duration_ms - clip.start_ms
    if remaining < MIN_DURATION:
        return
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


def is_media_clip(clip) -> bool:
    return bool(clip and (is_added_audio(clip)
                         or (clip.kind == "video" and clip.track_id.startswith(VIDEO_PREFIX))))


def has_audio(clip) -> bool:
    return is_media_clip(clip) and (clip.kind == "audio" or (
        clip.metadata.get("has_audio", False) and not clip.metadata.get("audio_detached")))


def import_media(video_id, source, kind, cancel=None):
    path = Path(source).resolve()
    extensions = SOURCE_VIDEO_EXTENSIONS if kind == "video" else SOURCE_AUDIO_EXTENSIONS
    if path.suffix.casefold() not in extensions or not path.is_file():
        raise ValueError("Unsupported media file.")
    info = json.loads(_run_media([_binary("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
        "-show_entries", "format=duration,format_name:stream=codec_type,width,height:stream_disposition=attached_pic",
        "-of", "json", str(path)], cancel or threading.Event()))
    container = info.get("format") or {}
    allowed = {"mov", "mp4", "matroska", "webm", "avi", "mpeg", "mpegts", "asf"} if kind == "video" else {
        "mov", "mp4", "mp3", "wav", "flac", "aac", "ogg", "asf"}
    stream = next((item for item in info.get("streams", ()) if item.get("codec_type") == kind
                   and not item.get("disposition", {}).get("attached_pic")), None)
    duration = float(container.get("duration") or 0)
    if not stream or not allowed.intersection(str(container.get("format_name", "")).split(",")) \
            or not math.isfinite(duration) or duration < MIN_DURATION / 1000:
        raise ValueError("The file has no usable media stream.")
    asset = (editor_documents.import_asset(video_id, str(path), kind, cancel=cancel) if cancel is not None
             else editor_documents.import_asset(video_id, str(path), kind))
    asset.duration_ms = round(duration * 1000)
    asset.width = int(stream.get("width") or 0)
    asset.height = int(stream.get("height") or 0)
    return asset, any(item.get("codec_type") == "audio" for item in info.get("streams", ()))


def add_audio(document, asset, start_ms):
    layers = sum(track.track_id.startswith(AUDIO_PREFIX) for track in document.tracks)
    duration = document.sequence.duration_ms
    if layers >= MAX_AUDIO_LAYERS or duration < MIN_DURATION or asset.duration_ms < MIN_DURATION:
        return ""
    start = min(max(0, start_ms), duration - MIN_DURATION)
    length = min(duration - start, asset.duration_ms)
    track_id = AUDIO_PREFIX + uuid4().hex
    document.assets.append(asset)
    document.tracks.append(EditorTrack(track_id=track_id, kind="music", name=asset.name, order=60 + layers))
    document.clips.append(EditorClip(clip_id=track_id, asset_id=asset.asset_id, track_id=track_id,
        kind="audio", name=asset.name, start_ms=start, duration_ms=length, source_out_ms=length,
        metadata={"asset_duration_ms": asset.duration_ms}))
    return track_id


def audio_layers(document):
    tracks = {track.track_id for track in document.tracks if track.visible and not track.muted}
    assets = {asset.asset_id: asset for asset in document.assets}
    return [(clip, assets[clip.asset_id]) for clip in document.clips if has_audio(clip)
            and clip.track_id in tracks and clip.enabled and not clip.muted and clip.volume_percent > 0
            and clip.asset_id in assets]
