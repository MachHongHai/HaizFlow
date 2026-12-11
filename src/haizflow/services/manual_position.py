"""Clip-local transform keyframes for manually inserted visuals."""

import math

from haizflow.schemas.editor import EditorKeyframe
from haizflow.services import editor_documents

FIELDS = {
    "position_x": "position_x_percent",
    "position_y": "position_y_percent",
    "scale": "scale_x_percent",
    "rotation": "rotation_degrees",
    "opacity": "opacity_percent",
}
EDITABLE_FIELDS = frozenset((*FIELDS.values(), "scale_y_percent"))
TOLERANCE_MS = 24
MAX_POINTS = 32


def point_times(clip):
    return sorted({frame.time_ms for frame in clip.keyframes if frame.property_name in FIELDS})


def nearby_point(clip, local_ms):
    times = point_times(clip)
    closest = min(times, key=lambda time: abs(time - local_ms), default=None)
    return closest if closest is not None and abs(closest - local_ms) <= TOLERANCE_MS else None


def _value(clip, name, local_ms, *, index=None):
    return editor_documents.evaluate_keyframes(clip, name, clip.start_ms + local_ms,
                                                getattr(clip.transform, FIELDS[name]), index=index)


def _write_point(clip, name, time_ms, value):
    current = next((frame for frame in clip.keyframes
                    if frame.time_ms == time_ms and frame.property_name == name), None)
    if current is not None:
        current.value = value
    else:
        clip.keyframes.append(EditorKeyframe(keyframe_id=editor_documents.new_id("keyframe"),
            property_name=name, time_ms=time_ms, value=value, interpolation="linear"))


def base_transform(clip, patch):
    values = dict(patch)
    if "scale_x_percent" in values:
        values.update(scale_y_percent=values["scale_x_percent"], lock_aspect_ratio=True)
    return type(clip.transform).model_validate({**clip.transform.model_dump(), **values})


def set_point(clip, time_ms, patch):
    local_ms = time_ms - clip.start_ms
    if not 0 <= local_ms < clip.duration_ms:
        return
    previous_times = point_times(clip)
    nearest = nearby_point(clip, local_ms)
    if nearest is None and len(previous_times) >= MAX_POINTS:
        return
    point = local_ms if nearest is None else nearest
    index = editor_documents.keyframe_index(clip)
    values = {field: float(patch[field]) if field in patch else _value(clip, name, point, index=index)
              for name, field in FIELDS.items()}
    if not all(math.isfinite(value) for value in values.values()):
        raise ValueError("Invalid transform.")
    target = base_transform(clip, values)
    for name, field in FIELDS.items():
        if name not in index:
            # Old position-only points already represent the clip's static size,
            # angle and opacity. Keep those poses before enabling a new channel.
            for previous in previous_times:
                if previous != point:
                    _write_point(clip, name, previous, getattr(clip.transform, field))
        _write_point(clip, name, point, getattr(target, field))
    if "scale_x_percent" in patch:
        clip.transform.lock_aspect_ratio = True
    clip.keyframes.sort(key=lambda frame: (frame.time_ms, frame.property_name))


def remove_point(clip, time_ms):
    local_ms = time_ms - clip.start_ms
    if not 0 <= local_ms <= clip.duration_ms:
        return
    point = nearby_point(clip, local_ms)
    if point is None:
        return
    remaining = [frame for frame in clip.keyframes if frame.property_name not in FIELDS or frame.time_ms != point]
    for name, field in FIELDS.items():
        if not any(frame.property_name == name for frame in remaining):
            value = _value(clip, name, point)
            setattr(clip.transform, field, value)
            if name == "scale" and clip.transform.lock_aspect_ratio:
                clip.transform.scale_y_percent = value
    clip.keyframes = remaining


def move_point(clip, original_time_ms, target_time_ms):
    """Retime all channels of one exact point without changing its pose."""
    original = original_time_ms - clip.start_ms
    points = point_times(clip)
    if original not in points or not 0 <= original <= clip.duration_ms:
        return None
    index = points.index(original)
    # Match PositionKeyframes.moveTarget in the timeline. Keep legacy close
    # points movable away from their neighbors without allowing them to cross.
    gap = TOLERANCE_MS + 1
    lower = max(0, min(original, points[index - 1] + gap)) if index else 0
    upper = clip.duration_ms - 1
    if index + 1 < len(points):
        upper = min(upper, max(original, points[index + 1] - gap))
    if upper < lower:
        return None
    target = max(lower, min(upper, target_time_ms - clip.start_ms))
    if target == original:
        return None
    for frame in clip.keyframes:
        if frame.time_ms == original and frame.property_name in FIELDS:
            frame.time_ms = target
    clip.keyframes.sort(key=lambda frame: (frame.time_ms, frame.property_name))
    return clip.start_ms + target


def retime_after_trim(clip, previous):
    offset = clip.start_ms - previous.start_ms
    limit = offset + clip.duration_ms
    updated = [frame for frame in clip.keyframes if frame.property_name not in FIELDS]
    for name, field in FIELDS.items():
        old = sorted((frame for frame in previous.keyframes if frame.property_name == name),
                     key=lambda frame: frame.time_ms)
        if not old:
            continue
        updated.extend(frame.model_copy(update={"time_ms": frame.time_ms - offset})
                       for frame in old if offset <= frame.time_ms <= limit)
        for edge in {offset, limit}:
            if old[0].time_ms < edge < old[-1].time_ms and not any(frame.time_ms == edge for frame in old):
                updated.append(EditorKeyframe(keyframe_id=editor_documents.new_id("keyframe"),
                    property_name=name, time_ms=edge - offset, value=_value(previous, name, edge),
                    interpolation="linear"))
        if not any(frame.property_name == name for frame in updated):
            value = _value(previous, name, offset)
            setattr(clip.transform, field, value)
            if name == "scale" and clip.transform.lock_aspect_ratio:
                clip.transform.scale_y_percent = value
    clip.keyframes = sorted(updated, key=lambda frame: (frame.time_ms, frame.property_name))
