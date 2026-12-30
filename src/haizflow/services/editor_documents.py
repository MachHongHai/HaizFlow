from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import uuid
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from bisect import bisect_left
from pathlib import Path

from haizflow.schemas.editor import (
    EDITOR_DOCUMENT_SCHEMA_VERSION,
    EditorAsset,
    EditorClip,
    EditorDocument,
    EditorSequence,
    EditorTextStyle,
    EditorTrack,
    EditorTransform,
    SourceEditDecision,
)
from haizflow.schemas.video import SubtitleStyle
from haizflow.services import manual_artifacts, video_store
from haizflow.services.subtitle_identity import voice_source_indices
from haizflow.utils.atomic_file import atomic_json
from haizflow.utils.ffmpeg import get_video_duration


_READ_BATCH = threading.local()


@contextmanager
def read_batch():
    """Borrow read-only documents within one UI calculation, never across it."""
    previous = getattr(_READ_BATCH, "documents", None)
    _READ_BATCH.documents = {}
    try:
        yield
    finally:
        _READ_BATCH.documents = previous

TRACKS = (
    ("source-video", "source_video", "Video nguồn", 0),
    ("subtitles", "subtitle", "Phụ đề", 10),
    ("overlays", "overlay", "Lớp phủ", 20),
    ("voice", "voice", "Giọng đọc", 30),
    ("source-audio", "source_audio", "Âm thanh nguồn", 40),
    ("music", "music", "Nhạc nền", 50),
)


def document_path(video_id: str, video=None) -> Path:
    root = Path(video_store.get_video_dir(video_id)) / "editor"
    assemblies = root / "assemblies"
    if video is None and assemblies.is_dir():
        video = video_store.get_video(video_id)
    key = str(getattr(video, "manual_assembly_id", "") or "")
    if len(key) == 32 and all(ch in "0123456789abcdef" for ch in key):
        return assemblies / key / "document.json"
    return root / "document.json"


def _atomic_write(path: Path, payload: dict) -> None:
    atomic_json(path, payload, indent=2)


def _fingerprint(path: str) -> str:
    try:
        stat = os.stat(path)
    except OSError:
        return ""
    digest = hashlib.sha256()
    digest.update(os.path.abspath(path).encode("utf-8", errors="replace"))
    digest.update(str(stat.st_size).encode("ascii"))
    digest.update(str(stat.st_mtime_ns).encode("ascii"))
    return digest.hexdigest()


def _is_nonempty_file(path: str) -> bool:
    try:
        return bool(path) and Path(path).is_file() and Path(path).stat().st_size > 0
    except OSError:
        return False


def _source_duration_ms(video, segments: list[dict]) -> int:
    source = str((video.files or {}).get("video_input") or (video.files or {}).get("input_video") or "")
    try:
        if source and os.path.isfile(source):
            return max(1, round(float(get_video_duration(source)) * 1000))
    except (OSError, RuntimeError, TypeError, ValueError):
        pass
    return max(
        1,
        max((round(float(item.get("end") or 0) * 1000) for item in segments), default=1),
    )


def _legacy_segments(video) -> list[dict]:
    try:
        from haizflow.pipeline.manual_tools import _load_segments

        segments = _load_segments(video, validate=False)
        if segments:
            return segments
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        pass
    path = str((video.files or {}).get("transcript_json") or "")
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return [dict(item) for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []


def _subtitle_style(video) -> EditorTextStyle:
    style = getattr(video, "subtitle_style", None)
    if isinstance(style, dict) or style is None:
        style = SubtitleStyle.model_validate(style or {})
    from haizflow.schemas.video import subtitle_style_for_project

    style = subtitle_style_for_project(
        getattr(video, "project_type", "single"), style,
        overridden=bool(getattr(video, "subtitle_layout_override", False)),
    )
    return EditorTextStyle(
        style_id="subtitle-default",
        name="Phụ đề mặc định",
        target_type="subtitle",
        font_family=style.font_family,
        font_weight=700 if style.bold else 400,
        italic=style.italic,
        uppercase=style.uppercase,
        font_size=style.font_size,
        text_color=style.text_color,
        karaoke_color=style.karaoke_color,
        outline_color=style.outline_color,
        outline_width=style.outline,
        shadow_offset_x=style.shadow,
        shadow_offset_y=style.shadow,
        position_x_percent=style.position_x_percent,
        position_y_percent=style.position_y_percent,
        max_width_percent=style.box_width_percent,
        box_height_percent=style.box_height_percent,
    )


def _watermark_style(video) -> EditorTextStyle:
    return EditorTextStyle(
        style_id="watermark-default",
        name="Watermark",
        target_type="watermark",
        font_family=getattr(video, "watermark_font_family", "Arial"),
        font_weight=700 if getattr(video, "watermark_bold", True) else 400,
        italic=getattr(video, "watermark_italic", True),
        text_color=getattr(video, "watermark_text_color", "#FFFFFF"),
        karaoke_color=getattr(video, "watermark_text_color", "#FFFFFF"),
        outline_width=max(0.0, float(getattr(video, "watermark_outline_percent", 100)) / 50.0),
    )


def _legacy_source_fingerprint(path, generation):
    fingerprint = _fingerprint(path)
    if generation > 0:
        return hashlib.sha256(f"{fingerprint}:source-replacement:{generation}".encode("utf-8")).hexdigest()
    return fingerprint


def _watermark_entries(video, duration_ms):
    assets, clips = [], []
    watermark_kind = str(getattr(video, "watermark_kind", "text") or "text")
    watermark_path = str((video.files or {}).get(f"watermark_{watermark_kind}") or "")
    watermark_text = str(getattr(video, "watermark_text", "") or "")
    if watermark_text or watermark_path:
        asset_id = ""
        if watermark_path:
            asset_id = "watermark-media"
            assets.append(
                EditorAsset(
                    asset_id=asset_id,
                    kind="image" if watermark_kind == "image" else "video",
                    name=Path(watermark_path).name,
                    path=watermark_path,
                    fingerprint=_fingerprint(watermark_path),
                    duration_ms=duration_ms,
                )
            )
        clips.append(
            EditorClip(
                clip_id="watermark-1",
                track_id="overlays",
                kind=watermark_kind if watermark_kind in {"text", "image", "video"} else "text",
                asset_id=asset_id,
                name=watermark_text or "Watermark",
                duration_ms=duration_ms,
                source_out_ms=duration_ms,
                style_id="watermark-default",
                transform=EditorTransform(
                    position_x_percent=50,
                    position_y_percent=50,
                    scale_x_percent=float(getattr(video, "watermark_scale_percent", 100)),
                    scale_y_percent=float(getattr(video, "watermark_scale_percent", 100)),
                    opacity_percent=float(getattr(video, "watermark_opacity_percent", 46)),
                ),
                metadata={"preset": "watermark", "legacy_motion": getattr(video, "watermark_moving", True),
                          **({"watermark_position": video.watermark_position.model_dump()}
                             if getattr(video, "watermark_position", None) else {})},
            )
        )
    return assets, clips


def reconcile_watermark(video, document) -> bool:
    assets, clips = _watermark_entries(video, document.sequence.duration_ms)
    prior_assets = [asset for asset in document.assets if asset.asset_id == "watermark-media"]
    prior_clips = [clip for clip in document.clips if clip.clip_id == "watermark-1"]
    changed = False
    if prior_assets != assets:
        document.assets = [asset for asset in document.assets if asset.asset_id != "watermark-media"] + assets
        changed = True
    if prior_clips != clips:
        document.clips = [clip for clip in document.clips if clip.clip_id != "watermark-1"] + clips
        changed = True
    if clips and not any(track.track_id == "overlays" for track in document.tracks):
        document.tracks.append(EditorTrack(track_id="overlays", kind="overlay", name="Lớp phủ", order=20))
        changed = True
    return changed


def build_legacy_document(video) -> EditorDocument:
    segments = _legacy_segments(video)
    duration_ms = _source_duration_ms(video, segments)
    source_path = str((video.files or {}).get("video_input") or (video.files or {}).get("input_video") or "")
    source_generation = int((getattr(video, "manual_tool_generations", {}) or {}).get("source", 0) or 0)
    source_fingerprint = _legacy_source_fingerprint(source_path, source_generation)
    tracks = [
        EditorTrack(track_id=track_id, kind=kind, name=name, order=order)
        for track_id, kind, name, order in TRACKS
    ]
    assets = [
        EditorAsset(
            asset_id="source",
            kind="source",
            name=str(getattr(video, "original_filename", "") or "Video nguồn"),
            path=source_path,
            fingerprint=source_fingerprint,
            duration_ms=duration_ms,
            width=max(0, int(getattr(video, "video_width", 0) or 0)),
            height=max(0, int(getattr(video, "video_height", 0) or 0)),
        )
    ]
    clips = [
        EditorClip(
            clip_id="source-1",
            track_id="source-video",
            kind="source_video",
            asset_id="source",
            name=str(getattr(video, "original_filename", "") or "Video nguồn"),
            duration_ms=duration_ms,
            source_out_ms=duration_ms,
        )
    ]
    clips.append(
        EditorClip(
            clip_id="source-audio-1",
            track_id="source-audio",
            kind="audio",
            asset_id="source",
            name="Âm thanh nguồn",
            metadata={"follow_source": True},
            duration_ms=duration_ms,
            source_out_ms=duration_ms,
            volume_percent=int(getattr(video, "original_video_volume", 100)),
        )
    )
    try:
        from haizflow.services import manual_artifacts

        has_voice = bool(manual_artifacts.active(video, "voice"))
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        has_voice = False
    for index, segment in enumerate(segments):
        start_ms = max(0, round(float(segment.get("start") or 0) * 1000))
        end_ms = max(start_ms + 1, round(float(segment.get("end") or 0) * 1000))
        segment_id = str(segment.get("segment_id") or segment.get("id") or f"segment-{index + 1}")
        clips.append(
            EditorClip(
                clip_id=f"subtitle-{segment_id}",
                track_id="subtitles",
                kind="subtitle",
                segment_id=segment_id,
                name=str(segment.get("text") or ""),
                start_ms=start_ms,
                duration_ms=end_ms - start_ms,
                style_id="subtitle-default",
                metadata={"segment_payload": deepcopy(segment)},
            )
        )
        clips.append(
            EditorClip(
                clip_id=f"voice-{segment_id}",
                track_id="voice",
                kind="voice",
                segment_id=segment_id,
                name=str(segment.get("text") or ""),
                start_ms=start_ms,
                duration_ms=end_ms - start_ms,
                enabled=has_voice,
                volume_percent=int(getattr(video, "tts_volume", 100)),
            )
        )

    background_path = str((video.files or {}).get("background_music") or "")
    if background_path:
        assets.append(
            EditorAsset(
                asset_id="background-music",
                kind="audio",
                name=Path(background_path).name,
                path=background_path,
                fingerprint=_fingerprint(background_path),
                duration_ms=duration_ms,
            )
        )
        clips.append(
            EditorClip(
                clip_id="music-1",
                track_id="music",
                kind="audio",
                asset_id="background-music",
                name="Nhạc nền",
                duration_ms=duration_ms,
                source_out_ms=duration_ms,
                loop=bool(getattr(video, "background_music_loop", True)),
                volume_percent=int(getattr(video, "background_music_volume", 30)),
            )
        )

    watermark_assets, watermark_clips = _watermark_entries(video, duration_ms)
    assets.extend(watermark_assets)
    clips.extend(watermark_clips)

    return EditorDocument(
        video_id=video.video_id,
        sequence=EditorSequence(
            duration_ms=duration_ms,
            edit_decisions=[
                SourceEditDecision(
                    decision_id="source-decision-1",
                    source_start_ms=0,
                    source_end_ms=duration_ms,
                    sequence_start_ms=0,
                )
            ],
        ),
        tracks=tracks,
        clips=clips,
        assets=assets,
        styles=[_subtitle_style(video), _watermark_style(video)],
    )


def load(video_id: str) -> EditorDocument | None:
    path = document_path(video_id)
    if not path.is_file():
        return None
    try:
        observations = getattr(_READ_BATCH, "documents", None)
        key = None
        if observations is not None:
            info = path.stat()
            key = (str(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if key in observations:
                return observations[key]
        payload = json.loads(path.read_text(encoding="utf-8"))
        document = EditorDocument.model_validate(payload)
        from haizflow.services import manual_titles

        manual_titles.partition_tracks(document)
        if observations is not None:
            observations[key] = document
        return document
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None


def _normalized_text(value: object) -> str:
    return " ".join(str(value or "").split())


def _artifact_segments(record: dict | None) -> list[dict]:
    path = str(((record or {}).get("resolved_outputs") or {}).get("segments") or "")
    if not path:
        return []
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    return [dict(item) for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []


def _published_voice_sources(video) -> tuple[dict | None, list[dict]]:
    signature = str((getattr(video, "active_artifacts", {}) or {}).get("tts_manifest") or "")
    voice = manual_artifacts.peek(video.video_id, "tts_manifest", signature) if signature else None
    subtitle_signature = next(
        (
            str(value).split(":", 1)[1]
            for value in (voice or {}).get("inputs", [])
            if str(value).startswith("subtitle_document:")
        ),
        "",
    )
    subtitle = (
        manual_artifacts.peek(video.video_id, "subtitle_document", subtitle_signature)
        if subtitle_signature
        else None
    )
    return voice, _artifact_segments(subtitle)


def _reconcile_media_assets(
    video, document: EditorDocument, *, subtitle_segments: list[dict] | None = None,
) -> EditorDocument:
    """Reattach persisted music and voice to an existing editor document.

    ``editor/document.json`` is intentionally independent from the artifact
    manifest.  Older projects, however, can gain a valid voice/music artifact
    after the editor document was first created (for example when startup
    cache recovery finishes).  Keeping this adapter cheap and deterministic
    lets project-open repair those references without running a model or
    decoding media on Qt's GUI thread.
    """

    changed = document.model_copy(deep=True)
    dirty = False

    tracks_by_id = {track.track_id: track for track in changed.tracks}
    for track_id, kind, name, order in TRACKS:
        if track_id not in tracks_by_id:
            changed.tracks.append(
                EditorTrack(track_id=track_id, kind=kind, name=name, order=order)
            )
            dirty = True

    assets_by_id = {asset.asset_id: asset for asset in changed.assets}
    music_path = str((video.files or {}).get("background_music") or "")
    music_is_valid = _is_nonempty_file(music_path)
    music_clip = next((clip for clip in changed.clips if clip.track_id == "music"), None)
    music_asset = assets_by_id.get("background-music")
    if music_is_valid:
        fingerprint = _fingerprint(music_path)
        if music_asset is None:
            music_asset = EditorAsset(
                asset_id="background-music",
                kind="audio",
                name=Path(music_path).name,
                path=music_path,
                fingerprint=fingerprint,
                duration_ms=changed.sequence.duration_ms,
            )
            changed.assets.append(music_asset)
            assets_by_id[music_asset.asset_id] = music_asset
            dirty = True
        elif (
            music_asset.path != music_path
            or music_asset.fingerprint != fingerprint
            or music_asset.name != Path(music_path).name
        ):
            music_asset.path = music_path
            music_asset.fingerprint = fingerprint
            music_asset.name = Path(music_path).name
            dirty = True
        if music_clip is None:
            changed.clips.append(
                EditorClip(
                    clip_id="music-1",
                    track_id="music",
                    kind="audio",
                    asset_id="background-music",
                    name="Nhạc nền",
                    duration_ms=changed.sequence.duration_ms,
                    source_out_ms=changed.sequence.duration_ms,
                    loop=bool(getattr(video, "background_music_loop", True)),
                    volume_percent=int(getattr(video, "background_music_volume", 30)),
                )
            )
            dirty = True
        elif music_clip.asset_id != "background-music":
            music_clip.asset_id = "background-music"
            dirty = True
    elif music_clip is not None or music_asset is not None:
        changed.clips = [clip for clip in changed.clips if clip.track_id != "music"]
        changed.assets = [asset for asset in changed.assets if asset.asset_id != "background-music"]
        dirty = True

    voice, source_segments = _published_voice_sources(video)
    resolved = dict((voice or {}).get("resolved_outputs") or {})
    # Scoped generation can publish clip_6 without clips 1–5. Keep original
    # indices: compacting the paths would attach its speech to the first cue.
    clip_outputs = {
        int(str(key).split("_", 1)[1]) - 1: value
        for key, value in resolved.items()
        if str(key).startswith("clip_") and str(key).split("_", 1)[1].isdigit()
    }
    current_segments = (
        (subtitle_segments if subtitle_segments is not None else _legacy_segments(video))
        if source_segments and clip_outputs else []
    )
    voice_by_segment = {
        clip.segment_id: clip
        for clip in changed.clips
        if clip.track_id == "voice" and clip.segment_id
    }
    subtitle_clips = sorted(
        (clip for clip in changed.clips if clip.track_id == "subtitles" and clip.segment_id),
        key=lambda clip: (clip.start_ms, clip.clip_id),
    )
    current_by_order = sorted(
        current_segments,
        key=lambda item: (float(item.get("start") or 0), float(item.get("end") or 0)),
    )
    current_by_order = [dict(item) for item in current_by_order]
    for index, current in enumerate(current_by_order):
        if not (current.get("segment_id") or current.get("id")) and index < len(subtitle_clips):
            if _normalized_text(current.get("text")) == _normalized_text(subtitle_clips[index].name):
                current["segment_id"] = subtitle_clips[index].segment_id
    source_indices = voice_source_indices(video.video_id, current_by_order, source_segments)
    subtitle_by_id = {clip.segment_id: clip for clip in subtitle_clips}
    matched_voice_segments: set[str] = set()
    for current_index, index in source_indices.items():
        if index not in clip_outputs:
            continue
        current = current_by_order[current_index]
        current_id = str(current.get("segment_id") or current.get("id") or "")
        clip = voice_by_segment.get(current_id)
        subtitle = subtitle_by_id.get(current_id)
        if (subtitle is not None
                and _normalized_text(subtitle.name) != _normalized_text(source_segments[index].get("text"))):
            # Editor commands publish subtitles asynchronously. An older
            # artifact must not re-enable a just-merged/edited timeline clip
            # during the small window before that publication completes.
            continue
        audio_path = str(clip_outputs[index] or "")
        if (
            clip is None
            or not audio_path
            or not _is_nonempty_file(audio_path)
        ):
            continue
        asset_id = f"voice-asset-{current_id}"
        asset = assets_by_id.get(asset_id)
        fingerprint = _fingerprint(audio_path)
        if asset is None:
            asset = EditorAsset(
                asset_id=asset_id,
                kind="audio",
                name=clip.name or current_id,
                path=audio_path,
                fingerprint=fingerprint,
            )
            changed.assets.append(asset)
            assets_by_id[asset_id] = asset
            dirty = True
        elif asset.path != audio_path or asset.fingerprint != fingerprint:
            asset.path = audio_path
            asset.fingerprint = fingerprint
            dirty = True
        revision = int(current.get("revision") or 0)
        if (
            clip.asset_id != asset_id
            or not clip.enabled
            or clip.metadata.get("state") != "ready"
            or int(clip.metadata.get("text_revision") or 0) != revision
        ):
            clip.asset_id = asset_id
            clip.enabled = True
            clip.metadata["state"] = "ready"
            clip.metadata["text_revision"] = revision
            dirty = True
        if clip.metadata.pop("voice_text_edited", None):
            dirty = True
        matched_voice_segments.add(current_id)

    for clip in voice_by_segment.values():
        if clip.segment_id in matched_voice_segments:
            continue
        if clip.enabled or clip.asset_id or clip.metadata.get("state") == "ready":
            clip.enabled = False
            clip.asset_id = ""
            clip.metadata["state"] = "stale"
            dirty = True

    return changed if dirty else document


def invalidate_edited_voice(clip: EditorClip, previous_text: str, text: str, revision: int) -> None:
    if (_normalized_text(previous_text) != _normalized_text(text)
            and (clip.asset_id or clip.metadata.get("state") == "ready")):
        clip.metadata["voice_text_edited"] = True
    clip.enabled = False
    clip.asset_id = ""
    clip.metadata.update(state="stale", text_revision=revision)


def save(video, document: EditorDocument, *, bump_revision: bool = True) -> EditorDocument:
    from haizflow.services import manual_titles

    if document.video_id != video.video_id:
        raise ValueError("Editor document belongs to another video.")
    stored = document.model_copy(deep=True)
    manual_titles.partition_tracks(stored)
    stored.schema_version = 4 if stored.sequence.main_source_clips else EDITOR_DOCUMENT_SCHEMA_VERSION
    if bump_revision:
        stored.revision += 1
    path = document_path(video.video_id, video)
    assembly_history = bool(getattr(video, "manual_assembly_id", "")) or (path.parent / "assemblies").is_dir()
    with video_store._video_lock(video.video_id) if assembly_history else nullcontext():
        if assembly_history:
            current = video_store.get_video(video.video_id)
            if not current or (
                current.manual_assembly_id != getattr(video, "manual_assembly_id", "")
                or (current.manual_tool_generations or {}).get("source", 0)
                != (getattr(video, "manual_tool_generations", {}) or {}).get("source", 0)
            ):
                raise ValueError("The primary video changed before the editor save.")
        _atomic_write(path, stored.model_dump())
        video.editor_document_schema_version = stored.schema_version
        video.editor_document_revision = stored.revision
        video.editor_document_path = str(path)
        # Publish only editor metadata, never an earlier subtitle or voice state.
        video_store.update_video(
            video.video_id,
            editor_document_schema_version=stored.schema_version,
            editor_document_revision=stored.revision,
            editor_document_path=str(path),
        )
    return stored


def ensure(video) -> EditorDocument:
    from haizflow.services.ocr_layers import ensure_primary
    from haizflow.services.result_segments import ensure as ensure_result

    existing = load(video.video_id)
    if existing is not None:
        current_video = video_store.get_video(video.video_id) or video
        reconciled = _reconcile_media_assets(current_video, existing)
        primary_added = ensure_primary(reconciled)
        result_added = ensure_result(reconciled)
        watermark_changed = reconcile_watermark(current_video, reconciled)
        if primary_added or result_added or watermark_changed:
            return save(video, reconciled)
        if reconciled is not existing:
            return save(video, reconciled)
        metadata_changed = (
            int(getattr(video, "editor_document_schema_version", 0) or 0) != existing.schema_version
            or int(getattr(video, "editor_document_revision", 0) or 0) != existing.revision
            or str(getattr(video, "editor_document_path", "") or "") != str(document_path(video.video_id))
        )
        if metadata_changed:
            video.editor_document_schema_version = existing.schema_version
            video.editor_document_revision = existing.revision
            video.editor_document_path = str(document_path(video.video_id))
            video_store.update_video(
                video.video_id,
                editor_document_schema_version=existing.schema_version,
                editor_document_revision=existing.revision,
                editor_document_path=str(document_path(video.video_id)),
            )
        return existing

    metadata_path = Path(video_store.get_video_json_path(video.video_id))
    backup_path = metadata_path.with_name("video.pre-editor-v2.json")
    if metadata_path.is_file() and not backup_path.exists():
        shutil.copy2(metadata_path, backup_path)
    document = build_legacy_document(video)
    ensure_primary(document)
    ensure_result(document)
    return save(video, document, bump_revision=False)


def restore(video, payload: dict) -> EditorDocument:
    document = EditorDocument.model_validate(payload)
    return save(video, document, bump_revision=False)


def mutate(video, callback: Callable[[EditorDocument], None]) -> tuple[EditorDocument, dict, dict]:
    document = ensure(video)
    before = document.model_dump()
    changed = document.model_copy(deep=True)
    callback(changed)
    after_candidate = changed.model_dump()
    if before == after_candidate:
        return document, before, before
    stored = save(video, changed)
    return stored, before, stored.model_dump()


def sync_subtitle_clips(video, segments: list[dict]) -> EditorDocument:
    """Mirror the working subtitle document into the editor timeline.

    Subtitle publication and the editor document intentionally remain separate
    atomic files.  This adapter keeps their stable IDs/timing aligned without
    making subtitle persistence depend on QML or on an open workspace. Text
    changes invalidate only the matching voice clip. A voice edited separately
    keeps its own placement and duration when captions are synchronized.
    """
    from haizflow.services import manual_voice_timing

    document = ensure(video)
    changed = document.model_copy(deep=True)
    subtitle_by_segment = {
        clip.segment_id: clip
        for clip in changed.clips
        if clip.track_id == "subtitles" and clip.segment_id
    }
    voice_by_segment = {
        clip.segment_id: clip
        for clip in changed.clips
        if clip.track_id == "voice" and clip.segment_id
    }
    retained = [
        clip
        for clip in changed.clips
        if clip.track_id not in {"subtitles", "voice"}
    ]
    subtitle_clips: list[EditorClip] = []
    voice_clips: list[EditorClip] = []
    text_changed = False
    for index, raw in enumerate(segments):
        segment_id = str(raw.get("segment_id") or raw.get("id") or f"segment-{index + 1}")
        text = str(raw.get("text") or "")
        start_ms = max(0, round(float(raw.get("start") or 0) * 1000))
        end_ms = max(start_ms + 1, round(float(raw.get("end") or 0) * 1000))
        duration_ms = end_ms - start_ms

        subtitle = subtitle_by_segment.get(segment_id)
        if subtitle is None:
            subtitle = EditorClip(
                clip_id=f"subtitle-{segment_id}",
                track_id="subtitles",
                kind="subtitle",
                segment_id=segment_id,
                style_id=changed.default_subtitle_style_id,
            )
        previous_text = subtitle.name
        subtitle.name = text
        subtitle.start_ms = start_ms
        subtitle.duration_ms = duration_ms
        subtitle.source_in_ms = 0
        subtitle.source_out_ms = duration_ms
        # Keep the complete subtitle payload with the clip.  Source ripple
        # edits can then rebuild the working subtitle document (including
        # word timing and provider metadata) and Undo can restore a removed
        # segment without guessing its original contents.
        subtitle.metadata["segment_payload"] = deepcopy(raw)
        subtitle_clips.append(subtitle)

        voice = voice_by_segment.get(segment_id)
        if voice is None:
            voice = EditorClip(
                clip_id=f"voice-{segment_id}",
                track_id="voice",
                kind="voice",
                segment_id=segment_id,
                enabled=False,
            )
        if previous_text != text:
            text_changed = True
            invalidate_edited_voice(voice, previous_text, text, int(raw.get("revision") or 0))
        voice.name = text
        if not voice.metadata.get(manual_voice_timing.DETACHED):
            manual_voice_timing.follow_subtitle(voice, subtitle)
        voice_clips.append(voice)

    changed.clips = retained + subtitle_clips + voice_clips
    if text_changed and (getattr(video, "active_artifacts", {}) or {}).get("tts_manifest"):
        # ensure() may reattach an Undo-compatible clip before its subtitle
        # name is synchronized above. Reconcile after the edit as well, using
        # the new text (not revisions alone) to revive only matching speech.
        changed = _reconcile_media_assets(video, changed, subtitle_segments=segments)
    refresh_sequence_duration(changed)
    if changed.model_dump() == document.model_dump():
        return document
    return save(video, changed)


def refresh_sequence_duration(document: EditorDocument) -> None:
    """Keep the output as long as its source picture or enabled layers need."""
    source_end = max(
        (decision.sequence_start_ms + decision.source_end_ms - decision.source_start_ms
         for decision in document.sequence.edit_decisions),
        default=0,
    )
    if not document.sequence.edit_decisions and not any(
        clip.track_id == "source-video" and clip.enabled for clip in document.clips
    ):
        source_end = document.sequence.duration_ms
    clip_end = max(
        (clip.start_ms + clip.duration_ms for clip in document.clips if clip.enabled and clip.kind != "result"),
        default=0,
    )
    document.sequence.duration_ms = max(source_end, clip_end)


def mark_voice_clips_ready(
    video,
    segments: list[dict],
    clip_paths: dict[str, str] | None = None,
) -> EditorDocument:
    """Publish voice readiness into the shared editor document.

    A voice manifest is complete only after every requested clip has been
    committed.  Updating the document at that boundary prevents preview and
    export from reviving stale speech for an edited sentence.
    """
    document = ensure(video)
    changed = document.model_copy(deep=True)
    subtitle_clips = sorted(
        (clip for clip in changed.clips if clip.track_id == "subtitles" and clip.segment_id),
        key=lambda clip: (clip.start_ms, clip.clip_id),
    )
    revision_by_segment: dict[str, int] = {}
    resolved_paths: dict[str, str] = {}
    clip_paths = {str(key): str(value) for key, value in (clip_paths or {}).items()}
    for index, item in enumerate(segments):
        segment_id = str(item.get("segment_id") or item.get("id") or "")
        if not segment_id and index < len(subtitle_clips):
            subtitle_clip = subtitle_clips[index]
            if _normalized_text(subtitle_clip.name) == _normalized_text(item.get("text")):
                segment_id = subtitle_clip.segment_id
        if segment_id:
            revision_by_segment[segment_id] = int(item.get("revision") or 0)
            resolved_paths[segment_id] = clip_paths.get(segment_id) or clip_paths.get(
                f"index:{index + 1}", ""
            )
    did_change = False
    for clip in changed.clips:
        if clip.track_id != "voice" or not clip.segment_id:
            continue
        if clip.segment_id not in revision_by_segment:
            continue
        revision = revision_by_segment[clip.segment_id]
        if (
            not clip.enabled
            or clip.metadata.get("state") != "ready"
            or int(clip.metadata.get("text_revision") or 0) != revision
        ):
            clip.enabled = True
            clip.metadata["state"] = "ready"
            clip.metadata["text_revision"] = revision
            did_change = True
        if clip.metadata.pop("voice_text_edited", None):
            did_change = True
        audio_path = resolved_paths.get(clip.segment_id, "")
        if audio_path and Path(audio_path).is_file():
            asset_id = f"voice-asset-{clip.segment_id}"
            asset = next(
                (item for item in changed.assets if item.asset_id == asset_id),
                None,
            )
            if asset is None:
                changed.assets.append(EditorAsset(
                    asset_id=asset_id,
                    kind="audio",
                    name=clip.name or clip.segment_id,
                    path=audio_path,
                    fingerprint=_fingerprint(audio_path),
                ))
                did_change = True
            else:
                fingerprint = _fingerprint(audio_path)
                if (asset.name != (clip.name or clip.segment_id)
                        or asset.path != audio_path or asset.fingerprint != fingerprint):
                    asset.name = clip.name or clip.segment_id
                    asset.path = audio_path
                    asset.fingerprint = fingerprint
                    did_change = True
            if clip.asset_id != asset_id:
                clip.asset_id = asset_id
                did_change = True
    return save(video, changed) if did_change else document


def asset_by_id(document: EditorDocument, asset_id: str) -> EditorAsset | None:
    return next((item for item in document.assets if item.asset_id == asset_id), None)


def clip_by_id(document: EditorDocument, clip_id: str) -> EditorClip | None:
    return next((item for item in document.clips if item.clip_id == clip_id), None)


def resolved_text_style(document: EditorDocument, clip: EditorClip) -> EditorTextStyle:
    style = next((item for item in document.styles if item.style_id == clip.style_id), None)
    if style is None and clip.kind == "subtitle":
        style = next(
            (item for item in document.styles if item.style_id == document.default_subtitle_style_id),
            None,
        )
    if style is None:
        target = "subtitle" if clip.kind == "subtitle" else "text_overlay"
        style = EditorTextStyle(style_id=f"fallback-{target}", target_type=target)
    if not clip.style_override and clip.kind != "subtitle":
        return style
    payload = style.model_dump()
    payload.update(clip.style_override)
    if clip.kind == "subtitle":
        payload["target_type"] = "subtitle"
    return EditorTextStyle.model_validate(payload)


def import_asset(video_id: str, source_path: str, kind: str, *, cancel=None) -> EditorAsset:
    source = Path(str(source_path or "")).resolve()
    if kind not in {"image", "video", "audio", "font"}:
        raise ValueError("Unsupported editor asset type.")
    if not source.is_file() or source.stat().st_size <= 0:
        raise ValueError("Choose an available, non-empty asset.")
    asset_id = f"asset-{uuid.uuid4().hex}"
    destination_dir = Path(video_store.get_video_dir(video_id)) / "input" / "editor_assets"
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / f"{asset_id}{source.suffix.lower()}"
    temporary = destination.with_suffix(destination.suffix + ".part")
    try:
        if cancel is None:
            shutil.copy2(source, temporary)
        else:
            with source.open("rb") as incoming, temporary.open("xb") as outgoing:
                initial = os.fstat(incoming.fileno())
                while not cancel.is_set():
                    chunk = incoming.read(1024 * 1024)
                    if not chunk:
                        break
                    outgoing.write(chunk)
                final = os.fstat(incoming.fileno())
            if cancel.is_set():
                raise RuntimeError("Asset import cancelled.")
            if (initial.st_size, initial.st_mtime_ns) != (final.st_size, final.st_mtime_ns):
                raise OSError("Asset changed while it was being imported.")
            # Preserve the timestamp for the owned copy, not a read-only
            # permission bit that would prevent cleanup on Windows.
            os.utime(temporary, ns=(initial.st_atime_ns, initial.st_mtime_ns))
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Asset import cancelled.")
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return EditorAsset(
        asset_id=asset_id,
        kind=kind,
        name=source.stem,
        path=str(destination),
        fingerprint=_fingerprint(str(destination)),
    )


def keyframe_index(clip: EditorClip) -> dict:
    groups = {}
    for frame in clip.keyframes:
        groups.setdefault(frame.property_name, []).append(frame)
    return {name: (tuple(frame.time_ms for frame in frames), tuple(frames))
            for name, values in groups.items()
            for frames in [sorted(values, key=lambda frame: frame.time_ms)]}


def evaluate_keyframes(clip: EditorClip, property_name: str, time_ms: int, default: float, *, index=None) -> float:
    frames = sorted(
        (frame for frame in clip.keyframes if frame.property_name == property_name),
        key=lambda item: item.time_ms,
    ) if index is None else index.get(property_name, ((), ()))[1]
    if not frames:
        return float(default)
    local_time = max(0, int(time_ms) - clip.start_ms)
    if local_time <= frames[0].time_ms:
        return float(frames[0].value)
    if local_time >= frames[-1].time_ms:
        return float(frames[-1].value)
    times = [frame.time_ms for frame in frames] if index is None else index[property_name][0]
    right_index = bisect_left(times, local_time)
    left, right = frames[right_index - 1], frames[right_index]
    span = max(1, right.time_ms - left.time_ms)
    progress = (local_time - left.time_ms) / span
    interpolation = right.interpolation
    if interpolation == "ease_in":
        progress *= progress
    elif interpolation == "ease_out":
        progress = 1 - (1 - progress) * (1 - progress)
    elif interpolation == "ease_in_out":
        progress = 2 * progress * progress if progress < 0.5 else 1 - ((-2 * progress + 2) ** 2) / 2
    return float(left.value + (right.value - left.value) * progress)


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def snapshot(document: EditorDocument) -> dict:
    return deepcopy(document.model_dump())
