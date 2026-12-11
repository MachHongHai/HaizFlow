"""Edit and normalize a Manual project's primary picture and sound as one source."""

from __future__ import annotations

import json
import hashlib
import logging
import math
import os
import subprocess
import threading
from datetime import timedelta
from time import monotonic
from pathlib import Path
from uuid import uuid4

from haizflow.schemas.editor import EditorAsset, EditorClip, EditorDocument, MainSourceClip, SourceEditDecision
from haizflow.services import editor_documents, manual_media_layers, ocr_layers, result_segments, video_store
from haizflow.services.media_library import _run_media
from haizflow.utils.atomic_file import atomic_json
from haizflow.utils.ffmpeg import _binary, ffmpeg_filtergraph_args

FPS = 30
SAMPLE_RATE = 48_000
MIN_FRAMES = 3
MAX_CLIPS = 32
PICTURE_CACHE_BYTES = 1024 ** 3
SOURCE_FIELDS = (
    "manual_assembly_id", "files", "video_width", "video_height", "original_subtitle_region_override",
    "editor_document_path", "editor_document_revision", "editor_document_schema_version",
    "active_artifacts", "manual_tool_generations", "manual_artifact_migration_version", "subtitle_language",
    "review_approved", "manual_target_tool", "manual_target_stage", "manual_completed_stage",
    "manual_completed_stages", "status", "progress", "step", "resume_step", "step_detail", "error",
    "current_item", "total_items", "checkpoints", "started_at", "processing_elapsed_seconds",
    "estimated_remaining_seconds", "processing_configuration", "runtime_recovery_step",
)
ASSET_FILES = {"background_music", "watermark_image", "watermark_video",
               "voice_reference", "voice_reference_transcript"}
PREFIX_FILES = {"transcript_json", "voice_parts_dir", "manual_voice_overrides",
                "tts_narrator_anchor_text", "tts_narrator_anchor_config", "tts_narrator_anchors"}


def ms_at(frame: int) -> int:
    return round(frame * 1000 / FPS)


def frame_at(ms: int) -> int:
    return round(ms * FPS / 1000)


def available_frames(asset: EditorAsset, start_ms: int = 0) -> int:
    return max(0, (asset.duration_ms - start_ms) * FPS // 1000)


def clip_rows(document) -> list[dict]:
    assets = {asset.asset_id: asset for asset in document.assets}
    cursor = 0
    result = []
    for clip in document.sequence.main_source_clips:
        start_ms, end_ms = ms_at(cursor), ms_at(cursor + clip.frames)
        asset = assets.get(clip.asset_id)
        result.append({
            "clip_id": clip.clip_id, "track_id": "source-video", "kind": "source_video",
            "name": asset.name if asset else "", "start_ms": start_ms, "duration_ms": end_ms - start_ms,
            "source_in_ms": clip.source_in_ms, "asset_duration_ms": asset.duration_ms if asset else 0,
            "main_source": True, "enabled": True,
        })
        cursor += clip.frames
    return result


def _probe(path: str, cancel: threading.Event) -> dict:
    args = [_binary("ffprobe"), "-v", "error", "-protocol_whitelist", "file", "-show_streams",
            "-show_format", "-of", "json", path]
    data = json.loads(_run_media(args, cancel))
    picture = next((stream for stream in data.get("streams", []) if stream.get("codec_type") == "video"
                    and not stream.get("disposition", {}).get("attached_pic")), None)
    if not picture:
        raise ValueError("Missing video stream.")
    duration = picture.get("duration")
    if duration in (None, "N/A", ""):
        duration = (data.get("format") or {}).get("duration", 0)
    duration_s = float(duration)
    if not math.isfinite(duration_s) or duration_s < MIN_FRAMES / FPS:
        raise ValueError("Video is too short.")
    width, height = int(picture["width"]), int(picture["height"])
    if width < 2 or height < 2:
        raise ValueError("Invalid video frame size.")
    sar = str(picture.get("sample_aspect_ratio") or "1:1").split(":")
    if len(sar) == 2 and all(value.isdecimal() and int(value) for value in sar):
        width = round(width * int(sar[0]) / int(sar[1]))
    angle = next((item["rotation"] for item in picture.get("side_data_list", []) if "rotation" in item), 0)
    if round(float(angle)) % 180 == 90:
        width, height = height, width
    audio = next((stream for stream in data.get("streams", []) if stream.get("codec_type") == "audio"), None)
    def start(stream):
        return float(stream["start_time"]) if stream and stream.get("start_time") not in ("N/A", None, "") else 0.0

    count = str(picture.get("nb_frames") or "")
    return {"duration_ms": round(duration_s * 1000), "width": width, "height": height,
            "frame_count": int(count) if count.isdecimal() else None,
            "video_stream": int(picture["index"]), "audio_stream": int(audio["index"]) if audio else None,
            "audio_offset": start(audio) - start(picture) if audio else 0.0}


def source_asset(video, cancel: threading.Event) -> EditorAsset:
    path = str((video.files or {}).get("video_input") or "")
    if not path or not Path(path).is_file():
        raise ValueError("Missing original video.")
    info = _probe(path, cancel)
    return EditorAsset(asset_id=editor_documents.new_id("primary"), kind="video",
        name=video.original_filename or Path(path).name, path=path, fingerprint=editor_documents._fingerprint(path),
        duration_ms=info["duration_ms"], width=info["width"], height=info["height"], metadata=info)


def import_asset(video_id: str, path: str, cancel: threading.Event) -> EditorAsset:
    asset, _ = manual_media_layers.import_media(video_id, path, "video", cancel)
    info = _probe(asset.path, cancel)
    asset.duration_ms, asset.width, asset.height = info["duration_ms"], info["width"], info["height"]
    asset.metadata.update(info)
    return asset


def initialize(document, asset):
    if document.sequence.main_source_clips:
        return
    ranges = sorted(document.sequence.edit_decisions, key=lambda row: row.sequence_start_ms)
    if not ranges:
        ranges = [SourceEditDecision(decision_id="source", source_start_ms=0, source_end_ms=asset.duration_ms,
                                     sequence_start_ms=0)]
    prepared = []
    cursor = 0
    for row in ranges:
        if abs(row.sequence_start_ms - cursor) > 1:
            raise ValueError("The legacy source contains gaps.")
        frames = min(available_frames(asset, row.source_start_ms),
                     frame_at(row.source_end_ms - row.source_start_ms))
        if frames < MIN_FRAMES:
            raise ValueError("A source segment is too short.")
        prepared.append(MainSourceClip(clip_id=editor_documents.new_id("primary"),
            asset_id=asset.asset_id, source_in_ms=row.source_start_ms, frames=frames))
        cursor += row.source_end_ms - row.source_start_ms
    if len(prepared) > MAX_CLIPS:
        raise ValueError("Too many primary clips.")
    document.assets.append(asset)
    document.sequence.main_source_clips = prepared


def edit(document, command, *, clip_id="", value=0, asset=None):
    clips = document.sequence.main_source_clips
    target = next((index for index, item in enumerate(clips) if item.clip_id == clip_id), -1)
    if command in {"append", "insert"} and asset:
        frames = available_frames(asset)
        if frames < MIN_FRAMES or len(clips) >= MAX_CLIPS:
            return False
        item = MainSourceClip(clip_id=editor_documents.new_id("primary"), asset_id=asset.asset_id,
                              source_in_ms=0, frames=frames)
        destination = len(clips)
        if command == "insert":
            frame = max(0, frame_at(value))
            cursor = 0
            for index, clip in enumerate(clips):
                offset = frame - cursor
                if offset < clip.frames:
                    if MIN_FRAMES <= offset <= clip.frames - MIN_FRAMES:
                        if len(clips) >= MAX_CLIPS - 1:
                            return False
                        _split(clips, index, offset)
                        destination = index + 1
                    else:
                        destination = index + int(offset > clip.frames / 2)
                    break
                cursor += clip.frames
        document.assets.append(asset)
        clips.insert(destination, item)
        return True
    if target < 0:
        return False
    clip = clips[target]
    if command == "delete" and len(clips) > 1:
        del clips[target]
    elif command == "duplicate" and len(clips) < MAX_CLIPS:
        clips.insert(target + 1, clip.model_copy(update={"clip_id": editor_documents.new_id("primary")}))
    elif command == "move" and 0 <= value < len(clips) and target != value:
        clips.insert(value, clips.pop(target))
    elif command == "split" and len(clips) < MAX_CLIPS:
        offset = frame_at(value) - sum(part.frames for part in clips[:target])
        if not MIN_FRAMES <= offset <= clip.frames - MIN_FRAMES:
            return False
        _split(clips, target, offset)
    elif command in {"trim_left", "trim_right"}:
        origin = sum(part.frames for part in clips[:target])
        offset = frame_at(value) - origin
        asset = editor_documents.asset_by_id(document, clip.asset_id)
        if asset is None:
            return False
        if command == "trim_left":
            next_in = max(0, min(clip.source_in_ms + ms_at(clip.frames - MIN_FRAMES),
                                 clip.source_in_ms + ms_at(offset)))
            frames = min(available_frames(asset, next_in), clip.frames - frame_at(next_in - clip.source_in_ms))
        else:
            next_in = clip.source_in_ms
            frames = min(available_frames(asset, next_in), max(MIN_FRAMES, offset))
        if frames < MIN_FRAMES or (next_in, frames) == (clip.source_in_ms, clip.frames):
            return False
        clip.source_in_ms, clip.frames = next_in, frames
    else:
        return False
    return True


def _split(clips, index, offset):
    part = clips[index]
    right = part.model_copy(update={"clip_id": editor_documents.new_id("primary"),
        "source_in_ms": part.source_in_ms + ms_at(offset), "frames": part.frames - offset})
    part.frames = offset
    clips.insert(index + 1, right)


def canvas_for(asset):
    factor = min(1.0, 1920 / max(asset.width, asset.height))
    return max(2, round(asset.width * factor / 2) * 2), max(2, round(asset.height * factor / 2) * 2)


def _picture_filter(stream, clip, canvas):
    width, height = canvas
    length = clip.frames / FPS
    return (f"{stream}setpts=PTS-STARTPTS,trim=start={clip.source_in_ms / 1000:.6f}:duration={length:.6f},"
            f"setpts=PTS-STARTPTS,fps={FPS}:round=near,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,"
            f"tpad=stop_mode=clone:stop_duration={length:.6f},trim=end_frame={clip.frames},setpts=N/({FPS}*TB)")


def _run_compile(args, directory, process_key, duration_ms, cancel):
    from haizflow.pipeline.process_registry import register_process, unregister_process

    if cancel.is_set():
        raise RuntimeError("Primary video assembly was cancelled.")
    with ffmpeg_filtergraph_args(args, directory) as command:
        deadline = monotonic() + max(120, duration_ms / 100)
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            register_process(process_key, child)
            try:
                while True:
                    if cancel.is_set() or monotonic() >= deadline:
                        raise RuntimeError("Primary video assembly was cancelled or timed out.")
                    try:
                        _, stderr = child.communicate(timeout=.25)
                        if child.returncode:
                            raise RuntimeError(stderr.decode("utf-8", errors="replace")[-1200:])
                        return
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate()
                unregister_process(process_key, child)


def _cached_picture(asset, clip, canvas, cache, process_key, cancel):
    key = hashlib.sha256(repr(("picture-v1", asset.fingerprint, asset.metadata["video_stream"],
        clip.source_in_ms, clip.frames, canvas, FPS)).encode()).hexdigest()
    path = cache / f"{key}.mp4"
    if path.is_file() and path.stat().st_size > 0:
        try:
            os.utime(path, None)
        except OSError:
            pass
        return path
    tmp = path.with_suffix(f".{uuid4().hex}.part.mp4")
    try:
        _run_compile([_binary("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-y",
            "-filter_complex_threads", "2", "-threads", "2", "-protocol_whitelist", "file", "-i", asset.path,
            "-filter_complex", _picture_filter(f"[0:{asset.metadata['video_stream']}]", clip, canvas) + "[picture]",
            "-map", "[picture]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
            "-threads", "4", "-bf", "0", "-video_track_timescale", "30000", str(tmp)],
            cache, process_key, ms_at(clip.frames), cancel)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def _trim_picture_cache(cache):
    try:
        rows = sorted((p.stat().st_mtime_ns, p.stat().st_size, p) for p in cache.glob("*.mp4")
                      if len(p.stem) == 64 and all(ch in "0123456789abcdef" for ch in p.stem))
        remaining = sum(row[1] for row in rows)
        for _, size, path in rows:
            if remaining <= PICTURE_CACHE_BYTES:
                break
            path.unlink(missing_ok=True)
            remaining -= size
    except OSError:
        pass


def compile_source(document, output: Path, canvas, cancel: threading.Event) -> int:
    """Reuse normalized picture packets; encode continuous audio on the exact frame clock."""
    try:
        return _compile_source(document, output, canvas, cancel, reuse_picture=True)
    except (OSError, RuntimeError, ValueError):
        if cancel.is_set():
            raise
        logging.getLogger(__name__).info("Primary picture reuse unavailable; rendering a fresh assembly.",
                                        exc_info=True)
        return _compile_source(document, output, canvas, cancel, reuse_picture=False)


def _compile_source(document, output, canvas, cancel, *, reuse_picture):
    parts = document.sequence.main_source_clips
    if not parts or len(parts) > MAX_CLIPS:
        raise ValueError("No valid primary clips.")
    assets = {asset.asset_id: asset for asset in document.assets}
    process_key = f"assembly-{document.video_id}"
    output.parent.mkdir(parents=True, exist_ok=True)
    cache = output.parent.parent / "picture-cache"
    if reuse_picture:
        cache.mkdir(parents=True, exist_ok=True)
    pictures = []
    args = [_binary("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-y", "-filter_complex_threads", "2"]
    filters, streams = [], []
    inputs = {}
    for index, clip in enumerate(parts):
        asset = assets.get(clip.asset_id)
        if asset is None or not asset.path or editor_documents._fingerprint(asset.path) != asset.fingerprint:
            raise ValueError("A primary clip's media is missing or has changed.")
        # A rounding remainder of under one frame is held by tpad. No actual
        # extension beyond the selected file is permitted by the edit commands.
        if clip.frames > available_frames(asset, clip.source_in_ms) + 1:
            raise ValueError("A primary clip goes past its source.")
        if (not reuse_picture or asset.metadata.get("audio_stream") is not None) and asset.asset_id not in inputs:
            inputs[asset.asset_id] = len(inputs)
            args.extend(["-threads", "2", "-protocol_whitelist", "file", "-i", asset.path])
        input_index = inputs.get(asset.asset_id)
        start = clip.source_in_ms / 1000
        in_video = asset.metadata["video_stream"]
        if reuse_picture:
            pictures.append(_cached_picture(asset, clip, canvas, cache, process_key, cancel))
        else:
            filters.append(_picture_filter(f"[{input_index}:{in_video}]", clip, canvas) + f"[v{index}]")
        samples = clip.frames * (SAMPLE_RATE // FPS)
        in_audio = asset.metadata.get("audio_stream")
        if in_audio is None:
            audio = f"anullsrc=r={SAMPLE_RATE}:cl=stereo"
        else:
            offset = float(asset.metadata.get("audio_offset", 0))
            trim_start = max(0.0, start - offset)
            delay_samples = max(0, round((offset - start) * SAMPLE_RATE))
            delay = f",adelay={delay_samples}S:all=1" if delay_samples else ""
            audio = (
                f"[{input_index}:{in_audio}]asetpts=PTS-STARTPTS,atrim=start={trim_start:.6f},"
                f"asetpts=PTS-STARTPTS,aresample={SAMPLE_RATE}:async=1:first_pts=0,"
                f"aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo{delay},apad"
            )
        filters.append(f"{audio},atrim=end_sample={samples},asetpts=N/SR/TB[a{index}]")
        streams.append(f"[a{index}]" if reuse_picture else f"[v{index}][a{index}]")
    filters.append("".join(streams) + (f"concat=n={len(parts)}:v=0:a=1[maina]" if reuse_picture
                   else f"concat=n={len(parts)}:v=1:a=1[mainv][maina]"))
    graph = ";".join(filters)
    tmp = output.with_suffix(".part.mp4")
    manifest = output.parent / "picture.ffconcat"
    expected_frames = sum(clip.frames for clip in parts)
    expected = ms_at(expected_frames)
    try:
        if reuse_picture:
            # Only our hex-named, project-owned media can enter the concat list.
            cursor = 0
            lines = ["ffconcat version 1.0"]
            for clip, picture in zip(parts, pictures):
                end = cursor + clip.frames
                seconds = (round(end * 1_000_000 / FPS) - round(cursor * 1_000_000 / FPS)) / 1_000_000
                lines.extend((f"file '../picture-cache/{picture.name}'", f"duration {seconds:.6f}"))
                cursor = end
            manifest.write_text("\n".join(lines) + "\n", encoding="ascii")
            args.extend(["-f", "concat", "-safe", "0", "-protocol_whitelist", "file", "-i", str(manifest)])
            picture_args = ["-map", f"{len(inputs)}:v:0", "-c:v", "copy"]
        else:
            picture_args = ["-map", "[mainv]", "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "16", "-threads", "4"]
        _run_compile([*args, "-filter_complex", graph, *picture_args, "-map", "[maina]",
                      "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(tmp)],
                     output.parent, process_key, expected, cancel)
        info = _probe(str(tmp), cancel)
        if (abs(info["duration_ms"] - expected) > ms_at(1) or info["audio_stream"] is None
                or info["frame_count"] not in (None, expected_frames)):
            raise ValueError("The assembled source does not match the timeline.")
        os.replace(tmp, output)
    finally:
        tmp.unlink(missing_ok=True)
        manifest.unlink(missing_ok=True)
        if reuse_picture:
            _trim_picture_cache(cache)
    return expected


def project_document(document, source: Path, duration_ms: int, dimensions, *,
                     preserve_subtitles=False, preserve_voice=False):
    """Project the normalized source onto the old, single-input pipeline."""
    width, height = dimensions
    document.assets = [asset for asset in document.assets if asset.asset_id != "source"]
    document.assets.append(EditorAsset(asset_id="source", kind="source", name="Bản ghép",
        path=str(source), fingerprint=editor_documents._fingerprint(str(source)),
        duration_ms=duration_ms, width=width, height=height))
    document.sequence.source_asset_id = "source"
    document.sequence.duration_ms = duration_ms
    document.sequence.edit_decisions = [SourceEditDecision(decision_id="assembly",
        source_start_ms=0, source_end_ms=duration_ms, sequence_start_ms=0)]
    source_audio = next((clip for clip in document.clips if clip.track_id == "source-audio"), None)
    retained = []
    for clip in document.clips:
        if clip.track_id in {"source-video", "source-audio", "result"}:
            continue
        if clip.track_id == "voice" and not preserve_voice:
            continue
        if (clip.kind == "subtitle" and not preserve_subtitles
                and not (clip.metadata.get("segment_payload") or {}).get("manual_origin")):
            continue
        if clip.clip_id == ocr_layers.PRIMARY_CLIP:
            clip.start_ms, clip.duration_ms = 0, duration_ms
        retained.append(clip)
    document.clips = retained
    document.clips.append(EditorClip(clip_id="source-1", track_id="source-video", kind="source_video",
        name="Bản ghép", asset_id="source", duration_ms=duration_ms, source_out_ms=duration_ms))
    document.clips.append(EditorClip(clip_id="source-audio-1", track_id="source-audio", kind="audio", asset_id="source",
        name="Âm thanh nguồn", duration_ms=duration_ms, source_out_ms=duration_ms,
        volume_percent=source_audio.volume_percent if source_audio else 100,
        enabled=source_audio.enabled if source_audio else True, muted=source_audio.muted if source_audio else False,
        fade_in_ms=min(duration_ms, source_audio.fade_in_ms) if source_audio else 0,
        fade_out_ms=min(duration_ms, source_audio.fade_out_ms) if source_audio else 0,
        metadata={"follow_source": True}))
    ocr_layers.ensure_primary(document)
    result_segments.ensure(document)
    return document


def source_snapshot(video):
    fields = video.model_dump()
    return {key: fields[key] for key in SOURCE_FIELDS}


def retain_handwritten(document):
    segments = []
    for clip in document.clips:
        if clip.kind != "subtitle" or not clip.enabled:
            continue
        payload = dict(clip.metadata.get("segment_payload") or {})
        if payload.get("manual_origin"):
            segments.append({**payload, "segment_id": clip.segment_id, "text": clip.name,
                "start": clip.start_ms / 1000, "end": (clip.start_ms + clip.duration_ms) / 1000})
    return sorted(segments, key=lambda item: item["start"])


def archive_subtitles(video, folder):
    import srt

    files = video.files or {}
    path = str(files.get("translation_review_draft") or files.get("transcript_json") or "")
    try:
        segments = json.loads(Path(path).read_text(encoding="utf-8")) if path else []
    except (OSError, UnicodeError, ValueError):
        return
    cues = []
    for segment in segments if isinstance(segments, list) else []:
        try:
            start, end = float(segment["start"]), float(segment["end"])
            text = str(segment["text"]).strip()
            if math.isfinite(start) and math.isfinite(end) and 0 <= start < end and text:
                cues.append(srt.Subtitle(len(cues) + 1, timedelta(seconds=start), timedelta(seconds=end), text))
        except (KeyError, OverflowError, TypeError, ValueError):
            continue
    if cues:
        (folder / "previous-subtitles.srt").write_text(srt.compose(cues), encoding="utf-8")


def _append_prefix(before, after, canvas, previous_video, *, require_same_geometry=True):
    """Prove the entire previous sequence remains at the same time and geometry."""
    if before is None:
        return 0
    assets = {asset.asset_id: asset for asset in after.assets}
    new = after.sequence.main_source_clips
    old = before.sequence.main_source_clips
    if old:
        previous_asset = editor_documents.asset_by_id(before, before.sequence.source_asset_id)
        if (not previous_asset
                or (require_same_geometry and (previous_asset.width, previous_asset.height) != tuple(canvas))
                or len(new) <= len(old)):
            return 0
        previous_assets = {asset.asset_id: asset for asset in before.assets}
        for a, b in zip(old, new):
            if (a.asset_id, a.source_in_ms, a.frames) != (b.asset_id, b.source_in_ms, b.frames):
                return 0
        for key in {clip.asset_id for clip in old}:
            previous, current = previous_assets.get(key), assets.get(key)
            if (not previous or not current or current.fingerprint != previous.fingerprint
                    or editor_documents._fingerprint(current.path) != current.fingerprint):
                return 0
        return ms_at(sum(clip.frames for clip in old))
    old_ranges = before.sequence.edit_decisions
    original = editor_documents.asset_by_id(before, before.sequence.source_asset_id)
    if not original or not old_ranges or len(new) <= len(old_ranges):
        return 0
    first = assets.get(new[0].asset_id)
    if not first or (require_same_geometry
                     and tuple(canvas) != (original.width or first.width, original.height or first.height)):
        return 0
    generation = int((previous_video.manual_tool_generations or {}).get("source", 0) or 0)
    if original.fingerprint != editor_documents._legacy_source_fingerprint(original.path, generation):
        return 0
    cursor = 0
    for index, (old_range, clip) in enumerate(zip(old_ranges, new)):
        source = assets.get(clip.asset_id)
        # CFR may round the tail of the final legacy range by one frame.
        # Internal cut points still need to line up; we cannot move old cues.
        tolerance = ms_at(1) if index == len(old_ranges) - 1 else 1
        if (not source or source.path != original.path
                or source.fingerprint != editor_documents._fingerprint(source.path)
                or clip.source_in_ms != old_range.source_start_ms
                or abs(ms_at(cursor) - old_range.sequence_start_ms) > 1
                or abs(ms_at(cursor + clip.frames) - (old_range.sequence_start_ms
                       + old_range.source_end_ms - old_range.source_start_ms)) > tolerance):
            return 0
        cursor += clip.frames
    return ms_at(cursor)


def retained_audio_bed(video):
    """An editor-only bed, tied to a single committed assembly source."""
    files = getattr(video, "files", {}) or {}
    bed = files.get("assembly_audio_bed")
    source = str(files.get("video_input") or "")
    if not isinstance(bed, dict) or not source or not getattr(video, "manual_assembly_id", ""):
        return "", 0
    path = Path(source).with_name("source-bed.flac")
    try:
        end = int(bed["clean_end_ms"])
        if (end > 0 and path.stat().st_size > 0
                and bed.get("source_fingerprint") == editor_documents._fingerprint(source)
                and bed.get("fingerprint") == editor_documents._fingerprint(str(path))):
            return str(path), end
    except (KeyError, OSError, TypeError, ValueError):
        pass
    return "", 0


def _build_prefix_audio_bed(video, before, source, prefix_ms, total_ms, cancel):
    """Put the verified no-vocals stem on the prefix and native sound after it."""
    if not before or not 0 < prefix_ms < total_ms:
        return None
    from haizflow.pipeline.manual_tools import _separated_background

    separated = _separated_background(video)
    if separated:
        previous_path, coverage = str(separated["resolved_outputs"]["no_vocals"]), prefix_ms
    else:
        previous_path, coverage = retained_audio_bed(video)
        coverage = min(prefix_ms, coverage)
    if not previous_path or coverage <= 0:
        return None
    samples_per_frame = SAMPLE_RATE // FPS
    clean_frames, total_frames = frame_at(coverage), frame_at(total_ms)
    # The previous legacy stem is still in its original source coordinates.
    # Use exactly the edit decisions that proved this was an unchanged prefix.
    decision_spans = sorted(before.sequence.edit_decisions, key=lambda row: row.sequence_start_ms)
    if not decision_spans or not 0 < clean_frames < total_frames:
        return None
    normalize = "[0:a:0]aresample=48000,aformat=channel_layouts=stereo,asetpts=N/SR/TB"
    if len(decision_spans) > 1:
        labels = "".join(f"[in{i}]" for i in range(len(decision_spans)))
        filters = [f"{normalize},asplit={len(decision_spans)}{labels}"]
    else:
        filters = [f"{normalize}[in0]"]
    pieces = []
    cursor = 0
    for index, item in enumerate(decision_spans):
        start_frame = frame_at(item.sequence_start_ms)
        end_frame = min(clean_frames, frame_at(item.sequence_start_ms + item.source_end_ms - item.source_start_ms))
        if end_frame <= start_frame:
            filters.append(f"[in{index}]anullsink")
            continue
        if start_frame != cursor:
            return None
        cursor = end_frame
        count = (end_frame - start_frame) * samples_per_frame
        start = item.source_start_ms * SAMPLE_RATE // 1000
        filters.append(f"[in{index}]atrim=start_sample={start},asetpts=N/SR/TB,"
                       f"apad=whole_len={count},atrim=end_sample={count}[cut{index}]")
        pieces.append(f"[cut{index}]")
    if not pieces or cursor != clean_frames:
        return None
    end_sample = clean_frames * samples_per_frame
    tail_samples = total_frames * samples_per_frame - end_sample
    filters.append("[1:a:0]aresample=48000,aformat=channel_layouts=stereo,asetpts=N/SR/TB,"
                   f"atrim=start_sample={end_sample},asetpts=N/SR/TB,"
                   f"apad=whole_len={tail_samples},atrim=end_sample={tail_samples}[tail]")
    filters.append("".join(pieces) + f"[tail]concat=n={len(pieces) + 1}:v=0:a=1[bed]")
    source = Path(source)
    output = source.with_name("source-bed.flac")
    staged = output.with_suffix(f".{uuid4().hex}.part.flac")
    try:
        _run_compile([_binary("ffmpeg"), "-nostdin", "-v", "error", "-xerror", "-y", "-filter_complex_threads", "2",
                      "-protocol_whitelist", "file", "-i", previous_path,
                      "-protocol_whitelist", "file", "-i", str(source),
                      "-filter_complex", ";".join(filters), "-map", "[bed]", "-c:a", "flac",
                      "-compression_level", "1", str(staged)],
                     source.parent, f"assembly-audio-{video.video_id}", total_ms, cancel)
        source_fingerprint = editor_documents._fingerprint(str(source))
        os.replace(staged, output)
    finally:
        staged.unlink(missing_ok=True)
    return {"clean_end_ms": ms_at(clean_frames), "source_fingerprint": source_fingerprint,
            "fingerprint": editor_documents._fingerprint(str(output))}


def _prefix_cache(video, prefix_ms, previous_document):
    from haizflow.pipeline import manual_tools
    from haizflow.services import manual_artifacts

    files, active = {}, {}
    if prefix_ms <= 0:
        return files, active
    if mask := _prefix_ocr(video, prefix_ms, previous_document):
        files["assembly_prefix_ocr"] = mask
    subtitle = manual_artifacts.active(video, "subtitle_document")
    segments = manual_tools._record_segments(subtitle)
    try:
        in_range = segments and all(0 <= float(item["start"]) < float(item["end"]) <= (prefix_ms + 1) / 1000
                                    for item in segments)
    except (KeyError, TypeError, ValueError):
        in_range = False
    if in_range:
        files.update({key: value for key, value in (video.files or {}).items() if key in PREFIX_FILES})
        files["transcript_json"] = subtitle["resolved_outputs"]["segments"]
        carried = (video.files or {}).get("assembly_prefix_subtitle")
        covered = prefix_ms
        if isinstance(carried, dict) and carried.get("signature") == subtitle["signature"]:
            try:
                covered = min(prefix_ms, int(carried["end_ms"]))
            except (KeyError, TypeError, ValueError):
                pass
        files["assembly_prefix_subtitle"] = {"end_ms": covered, "signature": subtitle["signature"]}
        active["subtitle_document"] = subtitle["signature"]
        voice = manual_tools.active_voice_record(video, validate=True)
        if voice:
            active["tts_manifest"] = voice["signature"]
        else:
            files.pop("voice_parts_dir", None)
    return files, active


def _prefix_ocr(video, prefix_ms, previous_document):
    if not previous_document or prefix_ms <= 0:
        return None
    for row in ocr_layers.layers(video, previous_document, ocr_layers.detected_region(video)):
        if row["primary"] and row["region"]:
            start, end = row["start_ms"], min(prefix_ms, row["start_ms"] + row["duration_ms"])
            if start < end:
                return {"start_ms": start, "end_ms": end, "region": row["region"]}
    return None


def _previous_append(video, *, require_same_geometry=True):
    """Prove a saved assembly was appended to, using only owned documents."""
    path = Path(str((video.files or {}).get("video_input") or ""))
    current = editor_documents.load(video.video_id)
    if (not video.manual_assembly_id or current is None or path !=
            editor_documents.document_path(video.video_id, video).with_name("source.mp4")):
        return None
    try:
        previous_fields = json.loads(path.with_name("previous.json").read_text(encoding="utf-8"))
        if not isinstance(previous_fields, dict):
            return None
        previous = video.model_copy(update={key: previous_fields[key] for key in SOURCE_FIELDS if key in previous_fields})
        before = EditorDocument.model_validate_json(
            editor_documents.document_path(video.video_id, previous).read_text(encoding="utf-8"))
        if before.video_id != video.video_id:
            return None
        prefix = _append_prefix(before, current, (video.video_width, video.video_height), previous,
                                require_same_geometry=require_same_geometry)
    except (OSError, TypeError, ValueError, KeyError):
        return None
    if not prefix:
        return None
    return previous, before, current, prefix, path


def recover_append_cache(video):
    baseline = _previous_append(video)
    if not baseline:
        return None
    previous, before, _current, prefix, _path = baseline
    files, refs = _prefix_cache(previous, prefix, before)
    if not files and not refs:
        return None
    return files, refs, previous.subtitle_language


def repair_append_ocr_scope(video_id):
    video = video_store.get_video(video_id)
    if not video or not video.manual_assembly_id or video.status == "processing":
        return False
    raw = (video.files or {}).get("assembly_prefix_ocr")
    if not isinstance(raw, dict) or "start_ms" in raw:
        return False
    baseline = _previous_append(video)
    if not baseline:
        return False
    previous, previous_document, _current, prefix, _path = baseline
    scope = _prefix_ocr(previous, prefix, previous_document)
    if not scope:
        return False
    snapshot = source_snapshot(video)
    fields = {**snapshot, "files": {**video.files, "assembly_prefix_ocr": {**raw,
        "start_ms": scope["start_ms"], "end_ms": scope["end_ms"]}}}
    return bool(video_store.activate_manual_assembly(video_id, video.manual_assembly_id,
        (video.manual_tool_generations or {}).get("source", 0), video.editor_document_revision, fields,
        expected_snapshot=snapshot))


def repair_append_audio(video_id, cancel=None):
    """Upgrade older appended projects without changing picture, cues or voice."""
    from haizflow.pipeline.manual_tools import _separated_background

    video = video_store.get_video(video_id)
    if (not video or not video.manual_assembly_id or video.status == "processing"
            or retained_audio_bed(video)[0] or _separated_background(video, validate=False)):
        return False
    baseline = _previous_append(video, require_same_geometry=False)
    if not baseline:
        return False
    previous, before, current, prefix, path = baseline
    bed = _build_prefix_audio_bed(previous, before, path, prefix, current.sequence.duration_ms,
                                  cancel or threading.Event())
    if not bed:
        return False
    snapshot = source_snapshot(video)
    files = {**video.files, "assembly_audio_bed": bed}
    files.pop("voice_output", None)
    active = {key: value for key, value in video.active_artifacts.items() if key != "audio_mix"}
    fields = {**snapshot, "files": files, "active_artifacts": active}
    return bool(video_store.activate_manual_assembly(video_id, video.manual_assembly_id,
        (video.manual_tool_generations or {}).get("source", 0), video.editor_document_revision, fields,
        expected_snapshot=snapshot))


def repair_legacy_append(video_id):
    """Recover a clean old append in place, without re-encoding or running models."""
    video = video_store.get_video(video_id)
    if (not video or not video.manual_assembly_id or video.status == "processing" or video.active_artifacts
            or set(video.files) - ASSET_FILES - {"video_input"}):
        return False
    recovered = recover_append_cache(video)
    if not recovered:
        return False
    files, refs, language = recovered
    fields = source_snapshot(video)
    fields.update(files={**video.files, **files}, active_artifacts=refs,
                  subtitle_language=language if "subtitle_document" in refs else video.subtitle_language)
    patched = video_store.activate_manual_assembly(video_id, video.manual_assembly_id,
        (video.manual_tool_generations or {}).get("source", 0), video.editor_document_revision, fields,
        expected_snapshot=source_snapshot(video))
    if not patched:
        return False
    if "subtitle_document" in refs:
        from haizflow.pipeline.manual_tools import _load_segments

        updated = patched[1]
        editor_documents.sync_subtitle_clips(updated, _load_segments(updated))
    return True


def prepare_revision(video, document, revision_id, cancel):
    source = editor_documents.asset_by_id(document, document.sequence.source_asset_id)
    first = editor_documents.asset_by_id(document, document.sequence.main_source_clips[0].asset_id)
    if first is None:
        raise ValueError("Missing primary media.")
    # The original sequence's orientation and size remain stable on reorder.
    if video.manual_assembly_id and source and source.width and source.height:
        dimensions = (source.width, source.height)
    else:
        base = next((asset for asset in document.assets if asset.path == (video.files or {}).get("video_input")
                     and asset.kind == "video"), first)
        dimensions = canvas_for(base)
    folder = Path(video_store.get_video_dir(video.video_id)) / "editor" / "assemblies" / revision_id
    output = folder / "source.mp4"
    previous_document = editor_documents.load(video.video_id)
    prefix = _append_prefix(previous_document, document, dimensions, video)
    prefix_files, prefix_refs = _prefix_cache(video, prefix, previous_document)
    duration_ms = compile_source(document, output, dimensions, cancel)
    audio_prefix = prefix or _append_prefix(previous_document, document, dimensions, video,
                                           require_same_geometry=False)
    bed = _build_prefix_audio_bed(video, previous_document, output, audio_prefix, duration_ms, cancel)
    if bed:
        prefix_files["assembly_audio_bed"] = bed
    if getattr(video, "enable_audio_separation", False) and "tts_manifest" in prefix_refs:
        # Do not carry speech into a revision that would play it over raw
        # original dialogue because its matching no-vocals bed is missing.
        carried = max(prefix_files["assembly_prefix_subtitle"]["end_ms"],
                      max((clip.start_ms + clip.duration_ms for clip in document.clips
                           if clip.track_id == "voice" and clip.enabled), default=0))
        if not bed or bed["clean_end_ms"] < carried:
            prefix_refs.pop("tts_manifest")
            prefix_files.pop("voice_parts_dir", None)
    prepared = project_document(document, output, duration_ms, dimensions,
                                preserve_subtitles="subtitle_document" in prefix_refs,
                                preserve_voice="tts_manifest" in prefix_refs)
    prepared.revision += 1
    prepared.schema_version = 4
    document_file = folder / "document.json"
    atomic_json(document_file, prepared.model_dump(), indent=2)
    files = {key: value for key, value in (video.files or {}).items() if key in ASSET_FILES}
    files.update(prefix_files)
    files["video_input"] = str(output)
    handwritten = retain_handwritten(prepared)
    if handwritten and "subtitle_document" not in prefix_refs:
        transcript = folder / "handwritten.json"
        atomic_json(transcript, handwritten, indent=2)
        files["transcript_json"] = str(transcript)
    archive_subtitles(video, folder)
    before = source_snapshot(video)
    atomic_json(folder / "previous.json", before, indent=2)
    return {**before, "files": files, "manual_assembly_id": revision_id, "video_width": dimensions[0],
        "video_height": dimensions[1], "editor_document_path": str(document_file),
        "editor_document_revision": prepared.revision, "editor_document_schema_version": prepared.schema_version,
        "active_artifacts": prefix_refs, "manual_tool_generations": {
            "source": int((video.manual_tool_generations or {}).get("source", 0)) + 1},
        "manual_artifact_migration_version": 1,
        "subtitle_language": video.subtitle_language if "subtitle_document" in prefix_refs else "", "review_approved": False,
        "manual_target_tool": "", "manual_target_stage": "", "manual_completed_stage": "",
        "manual_completed_stages": [], "status": "manual_ready", "progress": 0, "step": "pending", "step_detail": "",
        "resume_step": "", "error": None, "current_item": 0, "total_items": 0, "checkpoints": {},
        "started_at": None, "processing_elapsed_seconds": 0, "estimated_remaining_seconds": None,
        "processing_configuration": {}, "runtime_recovery_step": "", "original_subtitle_region_override": {}}
