"""Non-destructive commands for independently inserted timeline media."""

from haizflow.core.title_entrance import is_title_track
from haizflow.schemas.editor import EditorMarker
from haizflow.services import editor_documents, manual_automation, manual_position

MIN_DURATION_MS = 80
MEDIA_KINDS = {"image", "video", "audio"}
DIALOGUE_ROWS = frozenset({"subtitles", "voice"})
AV_LINK = "av_link"


def track(document, track_id):
    return next((row for row in document.tracks if row.track_id == track_id), None)


def media_track(track_id, kind):
    return kind in MEDIA_KINDS and track_id.startswith(f"manual-{kind}-")


def editable_media(document, clip):
    if not clip or not media_track(clip.track_id, clip.kind):
        return False
    row = track(document, clip.track_id)
    return bool(row and not row.locked)


def linked_members(document, clip):
    key = clip.metadata.get(AV_LINK)
    return [member for member in document.clips if member.metadata.get(AV_LINK) == key] if key else [clip]


def linked_selection(document, clips):
    keys = {clip.metadata[AV_LINK] for clip in clips if clip.metadata.get(AV_LINK)}
    selected = {clip.clip_id for clip in clips}
    return [clip for clip in document.clips if clip.clip_id in selected or clip.metadata.get(AV_LINK) in keys]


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
    if not editable_media(document, clip) or track_id != clip.track_id:
        return
    members = linked_members(document, clip)
    delta = start_ms - clip.start_ms
    destinations = [(part, part.start_ms + delta) for part in members]
    if any(not editable_media(document, part)
           or not fits(document, part, part.track_id, at, ignore=(part.clip_id,))
           for part, at in destinations):
        return
    for part, at in destinations:
        part.start_ms = at


def trim_linked(document, clip, edge, position):
    members = linked_members(document, clip)
    boundary = clip.start_ms if edge == "left" else clip.start_ms + clip.duration_ms
    delta = position - boundary
    edits = []
    for part in members:
        start = part.start_ms + (delta if edge == "left" else 0)
        length = part.duration_ms + (-delta if edge == "left" else delta)
        source_in = part.source_in_ms + (delta if edge == "left" else 0)
        asset = editor_documents.asset_by_id(document, part.asset_id)
        if (not editable_media(document, part) or source_in < 0
                or (asset and asset.duration_ms and not part.loop and source_in + length > asset.duration_ms)
                or not fits(document, part, part.track_id, start, length, ignore=(part.clip_id,))):
            return
        edits.append((part, start, length, source_in))
    for part, start, length, source_in in edits:
        old = part.model_copy(deep=True) if manual_position.point_times(part) else None
        old_automation = part.model_copy(deep=True) if manual_automation.points(part) else None
        part.start_ms, part.duration_ms = start, length
        part.source_in_ms, part.source_out_ms = source_in, source_in + length
        part.fade_in_ms = min(part.fade_in_ms, length)
        part.fade_out_ms = min(part.fade_out_ms, length)
        if old:
            manual_position.retime_after_trim(part, old)
        if old_automation:
            manual_automation.retime_after_trim(part, old_automation)


def lockable_track(track_id):
    return track_id in DIALOGUE_ROWS or is_title_track(track_id) or track_id in {"music", "source-audio", "overlays"} or track_id.startswith(
        ("manual-image-", "manual-video-", "manual-audio-", "ocr-"))


def relink(document, asset_id, replacement, has_audio):
    original = editor_documents.asset_by_id(document, asset_id)
    if not original or original.kind != replacement.kind:
        return ""
    clips = [clip for clip in document.clips if clip.asset_id == asset_id]
    if not clips or any(not editable_media(document, clip) for clip in clips):
        return ""
    if replacement.kind == "video" and not has_audio and any(clip.kind == "audio" for clip in clips):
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
