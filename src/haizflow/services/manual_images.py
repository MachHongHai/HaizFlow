"""Independent still-image layers for Manual projects."""

import os
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps

from haizflow.core.title_entrance import is_title
from haizflow.schemas.editor import EditorAsset, EditorClip, EditorTrack
from haizflow.services import video_store
from haizflow.services.media_library import IMAGE_EXTENSIONS

TRACK_PREFIX = "manual-image-"
MAX_LAYERS = 16
MIN_DURATION = 80


def is_image_track(track_id: str) -> bool:
    return track_id.startswith(TRACK_PREFIX)


def is_image_clip(clip) -> bool:
    return bool(clip and clip.kind == "image" and is_image_track(clip.track_id))


def is_visual_track(track_id: str) -> bool:
    return track_id.startswith((TRACK_PREFIX, "manual-video-"))


def is_visual_clip(clip) -> bool:
    return bool(clip and clip.kind in {"image", "video"} and is_visual_track(clip.track_id))


def is_transform_clip(clip) -> bool:
    return is_visual_clip(clip) or is_title(clip)


def copy_image(video_id: str, source: str) -> EditorAsset:
    path = Path(source)
    if path.suffix.lower() not in IMAGE_EXTENSIONS or not path.is_file():
        raise ValueError("Unsupported or missing image.")
    with Image.open(path) as original:
        if original.width * original.height > 36_000_000:
            raise ValueError("Image is too large.")
        image = ImageOps.exif_transpose(original)
        image.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
        image = image.convert("RGBA")
    asset_id = f"asset-{uuid4().hex}"
    directory = Path(video_store.get_video_dir(video_id)) / "input" / "editor_assets"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{asset_id}.png"
    temporary = destination.with_suffix(".part")
    try:
        image.save(temporary, format="PNG", compress_level=3)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return EditorAsset(asset_id=asset_id, kind="image", name=path.stem[:120] or "Ảnh",
                       path=str(destination), width=image.width, height=image.height)


def add_image(document, asset: EditorAsset, start_ms: int) -> str:
    return add_visual(document, asset, start_ms)


def add_visual(document, asset: EditorAsset, start_ms: int, *, audio=False) -> str:
    from haizflow.schemas.editor import EditorTransform

    layers = [track for track in document.tracks if is_visual_track(track.track_id)]
    duration = document.sequence.duration_ms
    if len(layers) >= MAX_LAYERS or duration < MIN_DURATION:
        return ""
    start = min(max(0, start_ms), duration - MIN_DURATION)
    video = asset.kind == "video"
    track_id = ("manual-video-" if video else TRACK_PREFIX) + uuid4().hex
    length = min(duration - start, asset.duration_ms if video else 3000)
    document.assets.append(asset)
    document.tracks.append(EditorTrack(track_id=track_id, kind="overlay", name=asset.name,
                                       order=max(29, max((track.order for track in _visual_stack(document)), default=29)) + 1))
    document.clips.append(EditorClip(clip_id=track_id, track_id=track_id, kind=asset.kind, asset_id=asset.asset_id,
        start_ms=start, duration_ms=length, source_out_ms=length if video else 0, name=asset.name,
        muted=video, metadata={"has_audio": audio, "asset_duration_ms": asset.duration_ms} if video else {},
        transform=EditorTransform(position_x_percent=82, position_y_percent=22) if video else EditorTransform()))
    return track_id


def _visual_stack(document):
    title_tracks = {clip.track_id for clip in document.clips if is_title(clip)}
    title_tracks.add("subtitles")
    if any(clip.clip_id == "watermark-1" and clip.track_id == "overlays" for clip in document.clips):
        title_tracks.add("overlays")
    return sorted((track for track in document.tracks if is_visual_track(track.track_id)
                   or track.track_id in title_tracks),
                  key=lambda track: (track.order, track.track_id))


def deferred_visual_stages(document, active):
    """Which legacy drawing stages must run after the source has been composed."""
    if document is None:
        return False, False
    ranks = {row.track_id: index for index, row in enumerate(_visual_stack(document))}
    independent = {ranks[clip.track_id] for clip in active
                   if clip.track_id != "overlays" and clip.track_id in ranks}
    subtitles, watermark = ranks.get("subtitles", -1), ranks.get("overlays", -1)
    caption_late = subtitles >= 0 and (0 <= watermark < subtitles or any(rank < subtitles for rank in independent))
    return caption_late, watermark >= 0 and any(rank < watermark for rank in independent)


def _set_visual_stack(layers) -> None:
    # Keep the non-visual rows in their existing slots.
    orders = sorted(track.order for track in layers)
    for track, order in zip(layers, orders, strict=True):
        track.order = order


def reorder(document, track_id: str, direction: int) -> None:
    layers = _visual_stack(document)
    index = next((i for i, track in enumerate(layers) if track.track_id == track_id), -1)
    target = index + direction
    if index >= 0 and 0 <= target < len(layers):
        move_relative(document, track_id, layers[target].track_id, direction > 0)


def move_relative(document, track_id: str, anchor_id: str, in_front: bool) -> None:
    if track_id == anchor_id:
        return
    layers = _visual_stack(document)
    index_by_id = {track.track_id: index for index, track in enumerate(layers)}
    if track_id not in index_by_id or anchor_id not in index_by_id:
        return
    source, anchor = index_by_id[track_id], index_by_id[anchor_id]
    destination = anchor + int(in_front) - int(source < anchor)
    voice_locked = any(track.track_id == "voice" and track.locked for track in document.tracks)
    if source != destination and not any(
        track.locked or (track.track_id == "subtitles" and voice_locked)
        for track in layers[min(source, destination):max(source, destination) + 1]
    ):
        layers.insert(destination, layers.pop(source))
        _set_visual_stack(layers)


def ordered_overlays(document) -> list[EditorClip]:
    if document is None:
        return []
    visible = {track.track_id: track.order for track in document.tracks if track.visible}
    existing, layers = [], []
    for clip in document.clips:
        if clip.track_id not in visible or not clip.enabled or clip.clip_id == "watermark-1":
            continue
        if is_transform_clip(clip):
            layers.append(clip)
        elif clip.track_id == "overlays":
            existing.append(clip)
    existing.sort(key=lambda clip: (clip.start_ms, clip.clip_id))
    layers.sort(key=lambda clip: (visible[clip.track_id], clip.track_id, clip.start_ms, clip.clip_id))
    return existing + layers
