"""Non-destructive export ranges, independent of media and inference caches."""

from haizflow.schemas.editor import EditorClip, EditorTrack

TRACK = "result"
MIN_RANGE_MS = 80
MAX_JOIN_RANGES = 24
KEPT_EXPORT_ID = "@kept"


def ensure(document) -> bool:
    if any(track.track_id == TRACK for track in document.tracks):
        return False  # An intentionally empty track stays empty.
    document.tracks.append(EditorTrack(track_id=TRACK, kind="result", name="Kết quả", order=-1000))
    document.clips.append(EditorClip(clip_id="result-1", track_id=TRACK, kind="result",
                                    name="Đoạn 1", duration_ms=max(1, document.sequence.duration_ms)))
    return True


def ranges(document) -> list[dict]:
    return [{"id": clip.clip_id, "startMs": clip.start_ms,
             "endMs": min(document.sequence.duration_ms, clip.start_ms + clip.duration_ms)}
            for clip in sorted(document.clips, key=lambda item: (item.start_ms, item.clip_id))
            if clip.kind == "result" and clip.enabled
            and min(clip.duration_ms, document.sequence.duration_ms - clip.start_ms) >= MIN_RANGE_MS]


def kept_ranges(document) -> list[tuple[int, int]]:
    """Collapse adjacent/overlapping clips so splitting alone never adds a cut."""
    result = []
    for clip in ranges(document):
        start, end = clip["startMs"], clip["endMs"]
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def exclude_window(document, start: int, end: int, new_id) -> bool:
    """Remove a time window from the export track only, retaining source clocks."""
    validate_export_ranges(((start, end),), document.sequence.duration_ms)
    kept = []
    changed = False
    for clip in document.clips:
        clip_end = clip.start_ms + clip.duration_ms
        if clip.kind != "result" or not clip.enabled or clip_end <= start or clip.start_ms >= end:
            kept.append(clip)
            continue
        changed = True
        left = start - clip.start_ms >= MIN_RANGE_MS
        if left:
            kept.append(clip.model_copy(update={"duration_ms": start - clip.start_ms}))
        if clip_end - end >= MIN_RANGE_MS:
            kept.append(clip.model_copy(update={"clip_id": new_id() if left else clip.clip_id,
                                               "start_ms": end, "duration_ms": clip_end - end}))
    if not changed or not any(
        item.kind == "result" and item.enabled and
        min(item.duration_ms, document.sequence.duration_ms - item.start_ms) >= MIN_RANGE_MS for item in kept
    ):
        return False
    document.clips = kept
    for index, item in enumerate(sorted((clip for clip in kept if clip.kind == "result"),
                                        key=lambda clip: (clip.start_ms, clip.clip_id)), 1):
        item.name = f"Đoạn {index}"
    return True


def validate_export_ranges(windows, duration_ms) -> tuple[tuple[int, int], ...]:
    if not windows or len(windows) > MAX_JOIN_RANGES:
        raise ValueError("Choose between 1 and 24 separate result ranges.")
    result = []
    for start, end in windows:
        if (type(start) is not int or type(end) is not int or start < 0
                or end - start < MIN_RANGE_MS or end > duration_ms or (result and start < result[-1][1])):
            raise ValueError("Invalid result segment boundaries.")
        result.append((start, end))
    return tuple(result)


def render_payload(document) -> dict:
    if document is None:
        return {}
    payload = document.model_dump()
    payload["revision"] = 1
    payload["tracks"] = [item for item in payload["tracks"] if item["kind"] != "result"]
    payload["clips"] = [item for item in payload["clips"] if item["kind"] != "result"]
    return payload


def split(document, clip_id, position, new_id) -> bool:
    clip = next((item for item in document.clips if item.clip_id == clip_id and item.kind == "result"), None)
    if clip is None or not clip.start_ms + 80 <= position <= clip.start_ms + clip.duration_ms - 80:
        return False
    right = clip.model_copy(deep=True)
    right.clip_id = new_id
    right.start_ms = position
    right.duration_ms = clip.start_ms + clip.duration_ms - position
    clip.duration_ms = position - clip.start_ms
    document.clips.append(right)
    for index, item in enumerate(sorted((item for item in document.clips if item.kind == "result"),
                                        key=lambda item: (item.start_ms, item.clip_id)), 1):
        item.name = f"Đoạn {index}"
    return True


def split_at(document, position, new_id) -> bool:
    """Split the result range under the playhead without requiring selection."""
    clip = next((item for item in document.clips if item.kind == "result" and item.enabled
                 and item.start_ms + 80 <= position <= item.start_ms + item.duration_ms - 80), None)
    return split(document, clip.clip_id, position, new_id) if clip else False
