"""Clip-local volume and mask motion, stored compatibly in clip metadata."""

import math
from bisect import bisect_right

from haizflow.services.ocr_regions import normalize_region

POINTS = "automation_points"
GAP_MS = 25
MAX_POINTS = 32
MASK_FIELDS = ("x_percent", "y_percent", "width_percent", "height_percent")
MIN_MASK_SIZE = 0.01


def kind(clip):
    if clip and clip.kind == "audio" and clip.track_id.startswith("manual-audio-"):
        return "volume"
    if (clip and clip.kind == "ocr" and not clip.metadata.get("primary_ocr")
            and clip.track_id != "ocr-source" and not clip.metadata.get("pending")):
        return "mask"
    return ""


def _base(clip):
    if kind(clip) == "volume":
        return {"volume_percent": clip.volume_percent}
    if kind(clip) == "mask":
        region = normalize_region(clip.metadata.get("region") or {})
        return {field: region[field] for field in MASK_FIELDS}
    return {}


def _clamp(clip, values):
    if kind(clip) == "volume":
        return {"volume_percent": max(0.0, min(200.0, values["volume_percent"]))}
    result = {}
    for field, size in (("x_percent", "width_percent"), ("y_percent", "height_percent")):
        extent = min(100.0, max(MIN_MASK_SIZE, values[size]))
        result[field] = round(max(0.0, min(100.0 - extent, values[field])), 5)
        result[size] = round(extent, 5)
    return result


def points(clip):
    raw = clip.metadata.get(POINTS) if kind(clip) else None
    if not isinstance(raw, list) or not raw:
        return []
    result = {}
    try:
        fields = _base(clip)
    except ValueError:
        return []
    for item in raw[:MAX_POINTS]:
        try:
            time = int(item["time_ms"])
            # Legacy masks recorded position only. Missing sizes keep the base size.
            values = {field: float(item.get(field, fields[field]) if field in {"width_percent", "height_percent"}
                                   else item[field]) for field in fields}
            if 0 <= time <= clip.duration_ms and all(math.isfinite(value) for value in values.values()):
                result[time] = {"time_ms": time, **_clamp(clip, values)}
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return [result[time] for time in sorted(result)]


def evaluate(points, local_ms, fields):
    if not points:
        return fields
    right = bisect_right(points, local_ms, key=lambda item: item["time_ms"])
    if right == 0 or right == len(points):
        edge = points[0 if right == 0 else -1]
        return {field: edge[field] for field in fields}
    a, b = points[right - 1], points[right]
    part = (local_ms - a["time_ms"]) / (b["time_ms"] - a["time_ms"])
    return {field: a[field] + (b[field] - a[field]) * part for field in fields}


def _store(clip, values):
    if values:
        clip.metadata[POINTS] = sorted(values, key=lambda item: item["time_ms"])
    else:
        clip.metadata.pop(POINTS, None)


def _set_base(clip, values):
    if kind(clip) == "volume":
        clip.volume_percent = round(values["volume_percent"])
    else:
        clip.metadata["region"] = normalize_region({**clip.metadata["region"], **values})


def set_point(clip, time_ms, patch):
    local = time_ms - clip.start_ms
    if not 0 <= local < clip.duration_ms:
        return
    saved = points(clip)
    nearest = min(saved, key=lambda item: abs(item["time_ms"] - local), default=None)
    nearest = nearest if nearest and abs(local - nearest["time_ms"]) < GAP_MS else None
    if nearest is None and len(saved) >= MAX_POINTS:
        return
    at = nearest["time_ms"] if nearest else local
    values = evaluate(saved, at, _base(clip))
    try:
        values.update({field: float(patch[field]) for field in values if field in patch})
    except (TypeError, ValueError, OverflowError):
        return
    if not values or not all(math.isfinite(value) for value in values.values()):
        return
    _store(clip, [item for item in saved if item["time_ms"] != at] + [{"time_ms": at, **_clamp(clip, values)}])


def remove_point(clip, time_ms):
    local = time_ms - clip.start_ms
    saved = points(clip)
    nearest = min(saved, key=lambda item: abs(item["time_ms"] - local), default=None)
    if nearest is None or abs(nearest["time_ms"] - local) >= GAP_MS:
        return
    if len(saved) == 1:
        _set_base(clip, {field: nearest[field] for field in _base(clip)})
    _store(clip, [item for item in saved if item != nearest])


def move_point(clip, original_ms, target_ms):
    saved = points(clip)
    local = original_ms - clip.start_ms
    index = next((i for i, item in enumerate(saved) if item["time_ms"] == local), None)
    if index is None:
        return None
    lower = max(0, min(local, saved[index - 1]["time_ms"] + GAP_MS)) if index else 0
    upper = clip.duration_ms - 1
    if index + 1 < len(saved):
        upper = min(upper, max(local, saved[index + 1]["time_ms"] - GAP_MS))
    target = max(lower, min(upper, target_ms - clip.start_ms))
    if upper < lower or target == local:
        return None
    saved[index]["time_ms"] = target
    _store(clip, saved)
    return target + clip.start_ms


def retime_after_trim(clip, previous):
    saved = points(previous)
    if not saved:
        return
    left = clip.start_ms - previous.start_ms
    right = left + clip.duration_ms
    result = [{**item, "time_ms": item["time_ms"] - left} for item in saved if left <= item["time_ms"] <= right]
    times = {item["time_ms"] for item in saved}
    for edge in (left, right):
        if saved[0]["time_ms"] < edge < saved[-1]["time_ms"] and edge not in times:
            result.append({"time_ms": edge - left, **evaluate(saved, edge, _base(previous))})
    if not result:
        _set_base(clip, evaluate(saved, left, _base(previous)))
    _store(clip, result)
