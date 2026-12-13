"""Independent audio takes from the primary track, without rewriting analysis input."""

from pathlib import Path

from haizflow.schemas.editor import EditorAsset, EditorClip, EditorTrack
from haizflow.services import editor_documents, manual_assembly, manual_media_layers, video_store
from haizflow.services.media_library import _run_media
from haizflow.utils.ffmpeg import _binary


class DetachUnavailable(ValueError):
    pass


def _shots(document):
    if document.sequence.main_source_clips:
        cursor = 0
        for clip in document.sequence.main_source_clips:
            left, right = manual_assembly.ms_at(cursor), manual_assembly.ms_at(cursor + clip.frames)
            yield clip, left, right, left
            cursor += clip.frames
    else:
        for clip in document.clips:
            if clip.track_id == "source-video" and clip.enabled:
                yield clip, clip.start_ms, clip.start_ms + clip.duration_ms, clip.source_in_ms


def _detached(clip):
    return bool(clip.audio_detached if hasattr(clip, "audio_detached") else clip.metadata.get("audio_detached"))


def _source_audio(document):
    return next((clip for clip in document.clips if clip.track_id == "source-audio" and clip.enabled), None)


def mute_windows(document):
    """Absolute sequence windows on the source audio bus, never on other tracks."""
    if not document:
        return ()
    source = _source_audio(document)
    if not source:
        return ()
    return tuple((left + source.start_ms, right + source.start_ms) for clip, left, right, _ in _shots(document)
                 if _detached(clip))


def _target(document, clip_id):
    shot = next((item for item in _shots(document) if item[0].clip_id == clip_id), None)
    tracks = {track.track_id: track for track in document.tracks}
    source = _source_audio(document)
    if (not shot or _detached(shot[0]) or not source or shot[2] - shot[1] < manual_media_layers.MIN_DURATION
            or any(tracks.get(key) and tracks[key].locked for key in ("source-video", "source-audio"))
            or sum(key.startswith(manual_media_layers.AUDIO_PREFIX) for key in tracks) >= manual_media_layers.MAX_AUDIO_LAYERS):
        raise DetachUnavailable()
    if source.start_ms or source.source_in_ms or source.fade_in_ms or source.fade_out_ms or source.duration_ms < shot[2]:
        # A take must not silently lose a fade that begins outside its window.
        raise DetachUnavailable()
    if document.sequence.main_source_clips:
        raise DetachUnavailable()
    return shot, source, tracks.get("source-audio")


def extract(video, document, clip_id, asset_id, cancel):
    from haizflow.pipeline.manual_tools import _audio_background

    (_, left, right, source_in), _, _ = _target(document, clip_id)
    background, _, _ = _audio_background(video)
    streams = _run_media([_binary("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
                          "-select_streams", "a:0", "-show_entries", "stream=index", "-of", "csv=p=0",
                          background], cancel)
    if not streams.strip():
        raise DetachUnavailable()
    directory = Path(video_store.get_video_dir(video.video_id)) / "input" / "editor_assets"
    filename = f"{asset_id}.flac"
    path = directory / filename
    if path.parent != directory or path.name != filename or path.exists():
        raise DetachUnavailable()
    directory.mkdir(parents=True, exist_ok=True)
    duration = right - left
    # Seek close to the cut, then decode a short preroll so AAC/Opus overlap
    # has settled before the first sample that belongs to the detached take.
    lead = max(0, source_in - 2000)
    try:
        manual_assembly._run_compile([_binary("ffmpeg"), "-nostdin", "-n", "-v", "error", "-xerror",
            *(["-ss", f"{lead / 1000:.3f}"] if lead else []), "-protocol_whitelist", "file", "-i", background,
            "-ss", f"{(source_in - lead) / 1000:.3f}",
            "-map", "0:a:0", "-vn", "-af", "apad", "-t", f"{duration / 1000:.3f}",
            "-ac", "2", "-ar", "48000", "-sample_fmt", "s16", "-c:a", "flac", str(path)],
            directory, f"detach-{video.video_id}", duration, cancel)
        if cancel.is_set() or path.stat().st_size <= 0:
            raise DetachUnavailable()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return EditorAsset(asset_id=asset_id, kind="audio", path=str(path), duration_ms=duration,
                       fingerprint=editor_documents._fingerprint(str(path)))


def apply(document, clip_id, asset):
    (clip, left, right, _), source, source_row = _target(document, clip_id)
    if asset.duration_ms != right - left:
        raise DetachUnavailable()
    original = editor_documents.asset_by_id(document, clip.asset_id)
    asset.name = (original.name if original and original.name else "Âm thanh nguồn")
    identifier = editor_documents.new_id("manual-audio")
    document.assets.append(asset)
    document.tracks.append(EditorTrack(track_id=identifier, kind="music", name=asset.name,
        order=max((track.order for track in document.tracks), default=0) + 1))
    document.clips.append(EditorClip(clip_id=identifier, track_id=identifier, kind="audio", asset_id=asset.asset_id,
        name=asset.name, start_ms=left, duration_ms=asset.duration_ms, source_out_ms=asset.duration_ms,
        volume_percent=source.volume_percent, muted=source.muted or bool(source_row and (source_row.muted or not source_row.visible)),
        metadata={"asset_duration_ms": asset.duration_ms}))
    clip.metadata["audio_detached"] = True
