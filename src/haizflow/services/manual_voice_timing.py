"""Placement and stretch policy for generated speech on the Manual timeline."""

from bisect import bisect_right


DETACHED = "voice_timing_detached"
STRETCH = "voice_stretch_to_duration"
MIN_DURATION_MS = 120


def stretches(voice, subtitle: dict) -> bool:
    if voice is not None and voice.metadata.get(DETACHED):
        return bool(voice.metadata.get(STRETCH))
    return bool(subtitle.get("fit_voice_to_timing"))


def follow_subtitle(voice, subtitle) -> None:
    voice.metadata.pop(DETACHED, None)
    voice.metadata.pop(STRETCH, None)
    voice.start_ms = subtitle.start_ms
    voice.duration_ms = subtitle.duration_ms
    voice.source_in_ms = 0
    voice.source_out_ms = voice.duration_ms


def edit(document, clip, operation: str, position: int, *, stretch: bool = False) -> None:
    start = clip.start_ms
    end = start + clip.duration_ms
    limit = max(end, document.sequence.duration_ms)
    others = sorted((item.start_ms, item.start_ms + item.duration_ms) for item in document.clips
                    if item is not clip and item.track_id == "voice" and item.enabled and not item.muted)
    if operation == "move":
        duration = clip.duration_ms
        gaps = []
        cursor = 0
        for left, right in others + [(limit, limit)]:
            if left - cursor >= duration:
                gaps.append(max(cursor, min(position, left - duration)))
            cursor = max(cursor, right)
        if not gaps:
            return
        start = min(gaps, key=lambda value: (abs(value - position), abs(value - clip.start_ms)))
        end = start + duration
    elif operation == "left":
        lower = max((right for left, right in others if left < start), default=0)
        start = max(min(lower, start), min(position, end - min(clip.duration_ms, MIN_DURATION_MS)))
    elif operation == "right":
        upper = min((left for left, _ in others if left > start), default=limit)
        minimum = min(clip.duration_ms, MIN_DURATION_MS)
        end = max(start + minimum, min(position, upper, limit))
    if start == clip.start_ms and end == clip.start_ms + clip.duration_ms:
        return
    clip.metadata[DETACHED] = True
    clip.metadata[STRETCH] = stretch if operation == "move" else True
    clip.start_ms = start
    clip.duration_ms = end - start
    clip.source_in_ms = 0
    clip.source_out_ms = clip.duration_ms


def slot_end_ms(start: int, end: int, starts: list[int], timeline_end: int) -> int:
    """A voice slot cannot consume the following enabled utterance."""
    index = bisect_right(starts, start)
    return min(end, starts[index] if index < len(starts) else timeline_end, timeline_end)
