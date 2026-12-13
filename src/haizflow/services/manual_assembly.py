"""Compatibility helpers for Manual projects with a previously assembled source."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from time import monotonic
from pathlib import Path
from uuid import uuid4

from haizflow.schemas.editor import EditorDocument
from haizflow.services import editor_documents, ocr_layers, video_store
from haizflow.utils.ffmpeg import _binary, ffmpeg_filtergraph_args

FPS = 30
SAMPLE_RATE = 48_000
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


def _run_compile(args, directory, process_key, duration_ms, cancel):
    from haizflow.pipeline.process_registry import register_process, unregister_process

    if cancel.is_set():
        raise RuntimeError("Media preparation was cancelled.")
    with ffmpeg_filtergraph_args(args, directory) as command:
        deadline = monotonic() + max(120, duration_ms / 100)
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            register_process(process_key, child)
            try:
                while True:
                    if cancel.is_set() or monotonic() >= deadline:
                        raise RuntimeError("Media preparation was cancelled or timed out.")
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
