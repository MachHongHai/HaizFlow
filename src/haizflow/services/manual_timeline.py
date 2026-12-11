"""Non-destructive commands for independently inserted timeline media."""

from bisect import bisect_right
from pathlib import Path

from haizflow.schemas.editor import EditorMarker
from haizflow.services import editor_documents, manual_images, manual_media_layers, manual_position

MIN_DURATION_MS = 80
MEDIA_KINDS = {"image", "video", "audio"}


def track(document, track_id):
    return next((row for row in document.tracks if row.track_id == track_id), None)


def media_track(track_id, kind):
    return kind in MEDIA_KINDS and track_id.startswith(f"manual-{kind}-")


def editable_media(document, clip):
    if not clip or not media_track(clip.track_id, clip.kind):
        return False
    row = track(document, clip.track_id)
    return bool(row and not row.locked)


def fits(document, clip, track_id, start_ms, duration_ms=None, *, ignore=()):
    length = clip.duration_ms if duration_ms is None else duration_ms
    if start_ms < 0 or length < MIN_DURATION_MS or start_ms + length > document.sequence.duration_ms:
        return False
    return not any(
        other.track_id == track_id and other.clip_id not in ignore
        and start_ms < other.start_ms + other.duration_ms and other.start_ms < start_ms + length
        for other in document.clips
    )


def move(document, clip, track_id, start_ms):
    if not editable_media(document, clip) or not media_track(track_id, clip.kind):
        return
    row = track(document, track_id)
    if not row or row.locked or not fits(document, clip, track_id, start_ms, ignore=(clip.clip_id,)):
        return
    if clip.track_id != track_id:
        original = clip.track_id
        clip.track_id = track_id
        if not any(other.track_id == original for other in document.clips):
            document.tracks = [item for item in document.tracks if item.track_id != original]
    clip.start_ms = start_ms


def selected_media(document, clip_ids):
    ids = set(clip_ids)
    clips = [clip for clip in document.clips if clip.clip_id in ids]
    return clips if ids and len(clips) == len(ids) and all(editable_media(document, clip) for clip in clips) else []


def capture(document, clip_ids):
    clips = selected_media(document, clip_ids)
    if not clips:
        return None
    asset_ids = {clip.asset_id for clip in clips}
    track_ids = {clip.track_id for clip in clips}
    return (
        [clip.model_copy(deep=True) for clip in clips],
        [asset.model_copy(deep=True) for asset in document.assets if asset.asset_id in asset_ids],
        [row.model_copy(deep=True) for row in document.tracks if row.track_id in track_ids],
    )


def paste(document, snapshot, start_ms):
    if not snapshot:
        return
    clips, assets, rows = snapshot
    present_assets = {asset.asset_id for asset in document.assets}
    if {clip.asset_id for clip in clips} - (present_assets | {asset.asset_id for asset in assets}):
        return
    missing = [asset for asset in assets if asset.asset_id not in present_assets]
    if any(not Path(asset.path).is_file() for asset in missing):
        return
    origin = min(clip.start_ms for clip in clips)
    if start_ms < 0 or max(clip.start_ms + clip.duration_ms for clip in clips) - origin + start_ms > document.sequence.duration_ms:
        return
    # Reuse the original rows when every destination is free. Otherwise make
    # one new row per copied row; never overwrite an unrelated clip.
    destinations = {}
    new_rows = []
    next_order = max((row.order for row in document.tracks), default=0) + 1
    for row in sorted(rows, key=lambda item: item.order):
        current = track(document, row.track_id)
        if current and current.locked:
            return
        group = [clip for clip in clips if clip.track_id == row.track_id]
        if not current or any(not fits(document, clip, row.track_id, start_ms + clip.start_ms - origin)
                              for clip in group):
            prefix = f"manual-{group[0].kind}"
            current = row.model_copy(update={
                "track_id": editor_documents.new_id(prefix), "order": next_order, "locked": False,
            })
            new_rows.append(current)
            next_order += 1
        destinations[row.track_id] = current.track_id
    visual_rows = sum(manual_images.is_visual_track(row.track_id) for row in [*document.tracks, *new_rows])
    audio_rows = sum(row.track_id.startswith(manual_media_layers.AUDIO_PREFIX) for row in [*document.tracks, *new_rows])
    if visual_rows > manual_images.MAX_LAYERS or audio_rows > manual_media_layers.MAX_AUDIO_LAYERS:
        return
    document.tracks.extend(new_rows)
    document.assets.extend(asset.model_copy(deep=True) for asset in missing)
    for clip in clips:
        duplicate = clip.model_copy(deep=True)
        duplicate.clip_id = editor_documents.new_id("clip")
        duplicate.track_id = destinations[clip.track_id]
        duplicate.start_ms = start_ms + clip.start_ms - origin
        for frame in duplicate.keyframes:
            frame.keyframe_id = editor_documents.new_id("keyframe")
        document.clips.append(duplicate)


def split(document, clip_ids, time_ms):
    clips = selected_media(document, clip_ids)
    for clip in clips:
        offset = time_ms - clip.start_ms
        if not MIN_DURATION_MS <= offset <= clip.duration_ms - MIN_DURATION_MS:
            continue
        old = clip.model_copy(deep=True)
        right = old.model_copy(deep=True)
        right.clip_id = editor_documents.new_id("clip")
        right.start_ms = time_ms
        right.duration_ms -= offset
        clip.duration_ms = offset
        if clip.kind != "image":
            right.source_in_ms += offset
            clip.source_out_ms = right.source_in_ms
        clip.fade_in_ms = min(clip.fade_in_ms, clip.duration_ms)
        clip.fade_out_ms = min(clip.duration_ms, max(0, old.fade_out_ms - right.duration_ms))
        right.fade_in_ms = min(right.duration_ms, max(0, old.fade_in_ms - offset))
        right.fade_out_ms = min(old.fade_out_ms, right.duration_ms)
        if manual_position.point_times(old):
            manual_position.retime_after_trim(clip, old)
            manual_position.retime_after_trim(right, old)
            for frame in right.keyframes:
                frame.keyframe_id = editor_documents.new_id("keyframe")
        document.clips.append(right)


def ripple_delete(document, clip_ids):
    clips = selected_media(document, clip_ids)
    if not clips or len({clip.track_id for clip in clips}) != 1:
        return
    row_id = clips[0].track_id
    ends = []
    removed = 0
    positions = [0]
    for clip in sorted(clips, key=lambda item: item.start_ms):
        ends.append(clip.start_ms + clip.duration_ms)
        removed += clip.duration_ms
        positions.append(removed)
    removed_ids = {clip.clip_id for clip in clips}
    document.clips = [clip for clip in document.clips if clip.clip_id not in removed_ids]
    for clip in document.clips:
        if clip.track_id == row_id:
            clip.start_ms -= positions[bisect_right(ends, clip.start_ms)]
    if not any(clip.track_id == row_id for clip in document.clips):
        document.tracks = [row for row in document.tracks if row.track_id != row_id]


def relink(document, asset_id, replacement, has_audio):
    original = editor_documents.asset_by_id(document, asset_id)
    if not original or original.kind != replacement.kind:
        return ""
    clips = [clip for clip in document.clips if clip.asset_id == asset_id]
    if not clips or any(not editable_media(document, clip) for clip in clips):
        return ""
    if replacement.kind != "image" and any(
        clip.source_in_ms + (1 if clip.loop else clip.duration_ms) > replacement.duration_ms for clip in clips
    ):
        return ""
    remapped = replacement.model_copy(update={"asset_id": asset_id, "name": original.name})
    document.assets = [remapped if asset is original else asset for asset in document.assets]
    for clip in clips:
        if replacement.kind != "image":
            clip.metadata["asset_duration_ms"] = remapped.duration_ms
        if clip.kind == "video":
            clip.metadata["has_audio"] = has_audio
    return clips[0].clip_id


def edit_note(document, note_id, time_ms, name, *, remove=False):
    if remove:
        document.markers = [marker for marker in document.markers if marker.marker_id != note_id]
        return
    time_ms = min(max(0, time_ms), document.sequence.duration_ms)
    name = str(name).strip()[:120]
    if not name:
        return
    if note_id:
        marker = next((item for item in document.markers if item.marker_id == note_id), None)
        if not marker:
            return
        marker.time_ms, marker.name = time_ms, name
    elif len(document.markers) < 250:
        document.markers.append(EditorMarker(marker_id=editor_documents.new_id("note"), time_ms=time_ms, name=name))
    document.markers.sort(key=lambda item: item.time_ms)
