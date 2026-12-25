"""Timed source-caption treatments in the saved editor document."""

import json
from pathlib import Path

from haizflow.schemas.editor import EditorClip, EditorTrack
from haizflow.services import manual_automation
from haizflow.services.ocr_regions import effective_region, normalize_region, normalized_blur_strength

PRIMARY_TRACK = "ocr-source"
PRIMARY_CLIP = "ocr-source-region"
EXTRA_LAYERS_ENABLED = True


def _live_blur(clip):
    return bool(clip and clip.metadata.get("live_blur") and clip.metadata.get("removal_mode") == "blur")


def _extra_stack(document, clips):
    primary = clips.get(PRIMARY_TRACK)
    custom = bool(primary and primary.metadata.get("custom_mask_order"))
    return sorted((track for track in document.tracks if track.kind == "ocr" and track.track_id != PRIMARY_TRACK
                   and track.track_id in clips),
                  key=lambda track: (not _live_blur(clips[track.track_id]) if not custom else False,
                                     track.order, track.track_id))


def move_relative(document, track_id, anchor_id, in_front):
    if not EXTRA_LAYERS_ENABLED or track_id == anchor_id:
        return
    clips = {clip.track_id: clip for clip in document.clips if clip.kind == "ocr"}
    if PRIMARY_TRACK not in clips:
        return
    stack = _extra_stack(document, clips)
    indices = {track.track_id: index for index, track in enumerate(stack)}
    if track_id not in indices or anchor_id not in indices:
        return
    source, anchor = indices[track_id], indices[anchor_id]
    target = anchor + int(not in_front) - int(source < anchor)
    if target == source or any(track.locked for track in stack[min(source, target):max(source, target) + 1]):
        return
    stack.insert(target, stack.pop(source))
    # The primary region is fixed. Leave all non-mask track orders untouched.
    last_order = next(track.order for track in document.tracks if track.track_id == PRIMARY_TRACK)
    for index, track in enumerate(stack):
        track.order = last_order - len(stack) + index
    clips[PRIMARY_TRACK].metadata = {**clips[PRIMARY_TRACK].metadata, "custom_mask_order": True}


def _valid_region(value):
    try:
        return normalize_region(value)
    except ValueError:
        return None


def retained_prefix(video):
    prefix = (getattr(video, "files", {}) or {}).get("assembly_prefix_ocr")
    if not isinstance(prefix, dict):
        return None
    try:
        start, end = int(prefix.get("start_ms", 0)), int(prefix["end_ms"])
        region = normalize_region(prefix["region"])
    except (KeyError, TypeError, ValueError):
        return None
    return {"start_ms": start, "end_ms": end, "region": region} if 0 <= start < end else None


def detected_region(video):
    from haizflow.services import video_store

    path = str((getattr(video, "files", {}) or {}).get("ocr_region") or "")
    if not path and getattr(video, "manual_assembly_id", ""):
        return None
    path = path or str(Path(video_store.get_video_dir(video.video_id)) / "temp" / "original_subtitle_region.json")
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return payload.get("region", payload) if isinstance(payload, dict) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def retained_edit_bounds(video, duration_ms):
    """Limits for editing a retained OCR mask until full OCR is available."""
    prefix = retained_prefix(video)
    if not prefix or _valid_region(detected_region(video)):
        return None
    start, end = prefix["start_ms"], min(prefix["end_ms"], duration_ms)
    return (start, end) if start < end else None


def intersect_timing(start_ms, duration_ms, bounds):
    end = min(start_ms + duration_ms, bounds[1])
    start = max(start_ms, bounds[0])
    return start, max(0, end - start)


def edit_retained_timing(clip, bounds, operation, time_ms, end_ms=None):
    """Edit the visible portion instead of the underlying full-length row."""
    lower, upper = bounds
    start, duration = intersect_timing(clip.start_ms, clip.duration_ms, bounds)
    end = start + duration
    if operation == "range":
        left, right = max(lower, time_ms), min(upper, end_ms)
    else:
        if duration < 80:
            return
        left, right = start, end
        if operation == "left":
            left = min(end - 80, max(lower, time_ms))
        elif operation == "right":
            right = max(start + 80, min(upper, time_ms))
        elif operation == "move":
            left = min(upper - duration, max(lower, time_ms))
            right = left + duration
    if right - left >= 80 and (left, right) != (start, end):
        clip.start_ms, clip.duration_ms = left, right - left


def ensure_primary(document) -> bool:
    changed = False
    if not any(track.track_id == PRIMARY_TRACK for track in document.tracks):
        document.tracks.append(EditorTrack(
            track_id=PRIMARY_TRACK, kind="ocr", name="Vùng nhận diện", order=-1,
        ))
        changed = True
    if not any(clip.clip_id == PRIMARY_CLIP for clip in document.clips):
        document.clips.append(EditorClip(
            clip_id=PRIMARY_CLIP, track_id=PRIMARY_TRACK, kind="ocr",
            name="Vùng nhận diện", duration_ms=max(1, document.sequence.duration_ms),
            metadata={"primary_ocr": True},
        ))
        changed = True
    return changed


def layers(video, document, detected=None) -> list[dict]:
    """Topmost first, matching the panel and timeline track order."""
    tracks = {track.track_id: track for track in document.tracks if track.kind == "ocr"}
    clips = {clip.track_id: clip for clip in document.clips if clip.kind == "ocr"}
    ranks = {track.track_id: index for index, track in enumerate(_extra_stack(document, clips))}
    full_region = _valid_region(detected)
    prefix = retained_prefix(video) if not full_region else None
    primary_region = effective_region(video, full_region or (prefix["region"] if prefix else None))
    result = []
    for clip in sorted(document.clips, key=lambda clip: (
        ranks.get(clip.track_id, len(ranks)), clip.start_ms, clip.clip_id,
    )):
        if clip.kind != "ocr" or clip.track_id not in tracks:
            continue
        primary = bool(clip.metadata.get("primary_ocr"))
        if not primary and not EXTRA_LAYERS_ENABLED:
            continue
        region = primary_region if primary else clip.metadata.get("region", {})
        region = _valid_region(region) or {}
        start = clip.start_ms if EXTRA_LAYERS_ENABLED else 0
        duration = clip.duration_ms if EXTRA_LAYERS_ENABLED else document.sequence.duration_ms
        if EXTRA_LAYERS_ENABLED and primary and prefix:
            start, duration = intersect_timing(start, duration,
                (prefix["start_ms"], min(prefix["end_ms"], document.sequence.duration_ms)))
        motion_points = manual_automation.points(clip)
        size_fields = ("width_percent", "height_percent")
        motion_size = ({field: max(point[field] for point in motion_points) for field in size_fields}
                       if any(any(point[field] != region.get(field) for field in size_fields)
                              for point in motion_points) else None)
        if motion_points and motion_size is None:
            # Preserve the static-size filter/cache format for old motion paths.
            motion_points = [{key: value for key, value in point.items() if key not in size_fields}
                             for point in motion_points]
        if primary:
            mode = (str(getattr(video, "original_subtitle_removal_mode", "patch"))
                    if getattr(video, "remove_original_subtitles", True) else "keep")
        else:
            mode = str(clip.metadata.get("removal_mode", "blur"))
        strength = normalized_blur_strength(clip.metadata.get("blur_strength"))
        result.append({
            "clip_id": clip.clip_id, "track_id": clip.track_id,
            "name": clip.name, "primary": primary, "region": region,
            "visible": tracks[clip.track_id].visible,
            **({"locked": True} if tracks[clip.track_id].locked else {}),
            "pending": bool(clip.metadata.get("pending", False)),
            **({"live_blur": True} if not primary and _live_blur(clip) else {}),
            **({"motion_points": motion_points} if motion_points else {}),
            **({"motion_size": motion_size} if motion_size else {}),
            "mode": mode,
            **({"blur_strength": strength} if mode == "blur" and strength != 100 else {}),
            "start_ms": start,
            "duration_ms": duration,
            "enabled": (clip.enabled and tracks[clip.track_id].visible
                and (bool(getattr(video, "remove_original_subtitles", True)) if primary else True))
                if EXTRA_LAYERS_ENABLED else bool(getattr(video, "remove_original_subtitles", True)),
        })
    # The first applied static blur, including the automatic region, can be
    # composed over the preview base. Keep the layers below a promoted blur
    # in that base: a legacy blur samples the already-composited pixels below.
    baked_above = False
    found_applied = False
    for item in result:
        if not item["enabled"] or not item["region"] or not item["duration_ms"]:
            continue
        if (not found_applied and item["mode"] == "blur"
                and not item.get("live_blur") and not item.get("motion_points")):
            item["preview_live_blur"] = True
        found_applied = True
        if not item.get("live_blur") or item.get("motion_points"):
            baked_above = True
        if item.get("live_blur") and baked_above:
            item["baked_in_preview"] = True
    return result


def render_region(video, detected=None, *, include_live_blur=True) -> dict | None:
    """Keep OCR layout geometry separate from the ordered render treatments."""
    from haizflow.services import editor_documents

    # Keep detector metadata (e.g. line height) only for an actual rectangle.
    if not _valid_region(detected):
        detected = None
    primary = effective_region(video, detected)
    if not EXTRA_LAYERS_ENABLED:
        return primary if getattr(video, "remove_original_subtitles", True) else None
    if getattr(video, "project_type", "single") != "manual":
        return primary if getattr(video, "remove_original_subtitles", True) else None
    document = editor_documents.load(video.video_id)
    if document is None:
        return primary if getattr(video, "remove_original_subtitles", True) else None
    ensure_primary(document)
    treatments = [{key: value for key, value in item.items()
                   if key not in {"baked_in_preview", "preview_live_blur", "locked"}}
                  for item in reversed(layers(video, document, detected))
                  if item["enabled"] and item["region"] and item["duration_ms"] > 0
                  and (include_live_blur or (not item.get("preview_live_blur")
                       and (not item.get("live_blur") or item.get("baked_in_preview"))))]
    return {**(primary or {}), "treatment_layers": treatments} if treatments else None


def render_time_offset(sequence: dict, source_start: float) -> float:
    """A direct trim proxy reads source time but treatments live in sequence time."""
    decisions = sequence.get("edit_decisions", []) if sequence else []
    if len(decisions) == 1:
        return (float(decisions[0].get("sequence_start_ms", 0))
                - float(decisions[0].get("source_start_ms", 0))) / 1000 + source_start
    return source_start
