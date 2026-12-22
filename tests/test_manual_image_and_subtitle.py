import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.pipeline.process_registry import clean_video, start_video
from haizflow.pipeline.sequence_compiler import apply_overlays
from haizflow.schemas.editor import EditorClip, EditorDocument, EditorSequence, EditorTrack
from haizflow.services import editor_documents, manual_images, video_store
from haizflow.utils.ffmpeg import _binary


def test_insert_subtitle_uses_gap_and_only_new_voice_is_stale():
    document = EditorDocument(video_id="video", sequence=EditorSequence(duration_ms=5000),
        tracks=[EditorTrack(track_id="subtitles", kind="subtitle", name="Subtitles")],
        clips=[
            EditorClip(clip_id="existing", segment_id="existing", track_id="subtitles", kind="subtitle",
                       name="Existing", start_ms=1800, duration_ms=1200),
            EditorClip(clip_id="voice-existing", segment_id="existing", track_id="voice", kind="voice",
                       start_ms=1800, duration_ms=1200, metadata={"state": "ready"}),
        ])
    existing = [clip.model_dump() for clip in document.clips]

    def mutate(_label, callback):
        size = len(document.clips)
        callback(document)
        return len(document.clips) != size

    host = SimpleNamespace(_manual_visual_owner=lambda _, key: key == "current",
                           _manual_subtitles=SimpleNamespace(video_id="video"),
                           _manual_editor_document=Mock(), _apply_editor_mutation=mutate,
                           _editor_track_locked=lambda *_: False)
    host._insert_subtitle_segment = lambda *args: HaizFlowController._insert_subtitle_segment(host, *args)
    insert = lambda key, position: HaizFlowController.addManualSubtitle(host, "video", key, position, "  Câu mới  ")
    assert not insert("old", 800)
    assert not insert("current", 1800)
    assert not insert("current", 1750)
    identifier = insert("current", 800)
    assert identifier and len(document.clips) == 4
    assert [clip.model_dump() for clip in document.clips[:2]] == existing
    caption, voice = document.clips[2:]
    assert (caption.start_ms, caption.duration_ms, caption.name) == (800, 1000, "Câu mới")
    assert caption.segment_id == voice.segment_id == identifier
    assert not voice.enabled and voice.metadata["state"] == "stale"
    host._manual_editor_document.selectClip.assert_called_once_with(caption.clip_id, False)


def test_image_is_copied_checked_and_stays_separate_from_watermark(tmp_path, monkeypatch):
    monkeypatch.setattr(video_store, "get_video_dir", lambda _id: tmp_path / "project")
    source = tmp_path / "Ảnh minh họa.webp"
    Image.new("RGBA", (40, 20), (10, 20, 30, 128)).save(source, lossless=True)
    asset = manual_images.copy_image("current", str(source))
    source.unlink()
    assert (asset.width, asset.height) == (40, 20)
    with Image.open(asset.path) as image:
        assert image.getpixel((3, 3)) == (10, 20, 30, 128)
    invalid = tmp_path / "corrupt.png"
    invalid.write_bytes(b"not an image")
    with pytest.raises(OSError):
        manual_images.copy_image("current", str(invalid))
    document = EditorDocument(video_id="current", sequence=EditorSequence(duration_ms=2100),
        tracks=[EditorTrack(track_id="overlays", kind="overlay", name="Watermark")],
        clips=[EditorClip(clip_id="watermark-1", track_id="overlays", kind="text", name="Watermark")])
    image_id = manual_images.add_image(document, asset, 3000)
    stored = EditorDocument.model_validate_json(document.model_dump_json())
    caption, = manual_images.ordered_overlays(stored)
    assert caption.clip_id == image_id and caption.start_ms == 2020 and caption.duration_ms == 80
    assert editor_documents.clip_by_id(stored, "watermark-1").name == "Watermark"


def test_visual_track_move_is_scoped_and_does_not_change_clip_timing():
    back, middle, front, audio = ("manual-image-back", "manual-video-middle",
                                   "manual-image-front", "manual-audio-other")
    document = EditorDocument(video_id="current",
        tracks=[EditorTrack(track_id=identifier, kind=kind, name=identifier, order=order)
                for identifier, kind, order in (
                    (back, "overlay", 30), (middle, "overlay", 32),
                    (front, "overlay", 35), (audio, "music", 60))],
        clips=[EditorClip(clip_id=identifier, track_id=identifier, kind=kind, start_ms=500,
                          duration_ms=1800)
               for identifier, kind in ((back, "image"), (middle, "video"), (front, "image"))])
    original_clips = [clip.model_dump() for clip in document.clips]

    def mutate(label, callback):
        assert label == "image_order"
        before = document.model_dump()
        callback(document)
        return document.model_dump() != before

    host = SimpleNamespace(_manual_visual_owner=lambda video, key: (video, key) == ("current", "source"),
                           _apply_editor_mutation=mutate)
    move = lambda key, track, anchor, in_front: HaizFlowController.moveManualVisualTrack(
        host, "current", key, track, anchor, in_front)
    stack = lambda: [clip.clip_id for clip in manual_images.ordered_overlays(document)]
    assert not move("old", back, front, True)
    assert not move("source", back, audio, True)
    assert stack() == [back, middle, front]
    assert move("source", back, front, True)
    assert stack() == [middle, front, back]
    assert not move("source", back, front, True)
    assert move("source", back, middle, False)
    assert stack() == [back, middle, front]
    assert document.tracks[-1].order == 60
    assert [clip.model_dump() for clip in document.clips] == original_clips


def test_title_and_media_share_the_export_stack_and_cannot_shift_a_locked_layer():
    title, image, video = "titles", "manual-image-a", "manual-video-b"
    document = EditorDocument(video_id="layer-stack",
        tracks=[EditorTrack(track_id=track, kind="overlay", name=track, order=order)
                for track, order in ((title, 21), (image, 30), (video, 31))],
        clips=[EditorClip(clip_id=track, track_id=track, kind=kind, duration_ms=2000)
               for track, kind in ((title, "text"), (image, "image"), (video, "video"))])
    stack = lambda: [clip.track_id for clip in manual_images.ordered_overlays(document)]
    assert stack() == [title, image, video]
    document.tracks[1].locked = True
    manual_images.move_relative(document, title, video, True)
    assert stack() == [title, image, video]
    document.tracks[1].locked = False
    manual_images.move_relative(document, title, video, True)
    assert stack() == [image, video, title]
    assert [clip.start_ms for clip in document.clips] == [0, 0, 0]


def test_title_motion_and_opacity_survive_text_edit_and_render(tmp_path, monkeypatch):
    import numpy as np
    from haizflow.services import manual_titles

    source = tmp_path / "base.mp4"
    output = tmp_path / "animated.mp4"
    text_image = tmp_path / "text.png"
    Image.new("RGBA", (38, 16), (255, 255, 255, 255)).save(text_image)
    monkeypatch.setattr("haizflow.pipeline.sequence_compiler.render_text_overlay_sprite", lambda *_: {"path": str(text_image)})
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=2",
                    "-c:v", "libx264", str(source)], check=True, capture_output=True)
    doc = EditorDocument(video_id="title-animation", sequence=EditorSequence(duration_ms=2000))
    draft = dict(text="Title", start_ms=0, end_ms=1800, x=20, y=50)
    identifier = manual_titles.put_title(doc, draft)
    clip = editor_documents.clip_by_id(doc, identifier)

    def mutate(_label, callback, **_kwargs):
        before = clip.model_dump()
        callback(doc)
        return before != clip.model_dump()

    host = SimpleNamespace(_manual_visual_owner=lambda *_: True, _apply_editor_mutation=mutate)
    edit = lambda at, change: HaizFlowController.editManualPosition(host, "title-animation", "source", identifier, at, change, True)
    assert edit(0, {"position_x_percent": 20})
    assert edit(1000, {"position_x_percent": 80, "opacity_percent": 40, "rotation_degrees": 20, "scale_x_percent": 120})
    saved = [point.model_dump() for point in clip.keyframes]
    manual_titles.put_title(doc, {**draft, "text": "Updated"}, identifier)
    assert [point.model_dump() for point in clip.keyframes] == saved
    start_video("title-animation")
    try:
        apply_overlays(str(source), str(output), doc, "title-animation", overlay_canvas=(320, 180))
    finally:
        clean_video("title-animation")

    def pixel(second, x):
        frame = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-ss", str(second), "-i", str(output),
            "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        return np.frombuffer(frame, dtype=np.uint8).reshape(180, 320, 3)[90, x].mean()

    assert pixel(.04, 64) > 180
    assert pixel(1.2, 64) < 20
    assert 70 < pixel(1.2, 256) < 135


def test_export_image_visibility_order_and_reference_canvas(tmp_path, monkeypatch):
    monkeypatch.setattr(video_store, "get_video_dir", lambda _id: tmp_path / "project")
    source = tmp_path / "base.mp4"
    ffmpeg = _binary("ffmpeg")
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=2",
                    "-c:v", "libx264", str(source)], check=True, capture_output=True)
    doc = EditorDocument(video_id="current", sequence=EditorSequence(duration_ms=1000))
    for name, color, at in [("red", (255, 0, 0, 255), 320), ("green", (0, 255, 0, 255), 200)]:
        path = tmp_path / f"{name}.png"
        frame = Image.new("RGBA", (40, 20), color)
        frame.paste((0, 0, 0, 0), (0, 0, 10, 20))
        frame.save(path)
        identifier = manual_images.add_image(doc, manual_images.copy_image("current", str(path)), at)
        if name == "green":
            green = identifier
    doc.clips[0].duration_ms = 480
    doc.clips[1].duration_ms = 600
    # Default order is insertion order, not the order of start times.
    assert [clip.name for clip in manual_images.ordered_overlays(doc)] == ["red", "green"]
    manual_images.move_relative(doc, green, doc.clips[0].track_id, in_front=False)
    assert [clip.name for clip in manual_images.ordered_overlays(doc)] == ["green", "red"]

    output = tmp_path / "layered.mp4"
    start_video("image-export")
    try:
        apply_overlays(str(source), str(output), doc, "image-export", overlay_canvas=(320, 180))
    finally:
        clean_video("image-export")

    def pixel(second, x=160):
        frame = subprocess.check_output([ffmpeg, "-v", "error", "-ss", str(second), "-i", str(output),
            "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        offset = (320 * 90 + x) * 3
        assert len(frame) == 320 * 180 * 3
        return frame[offset:offset + 3]

    assert max(pixel(.12)) < 20
    assert pixel(.24)[1] > 160
    assert pixel(.48)[0] > 160
    assert max(pixel(.48, 132)) < 20
    assert max(pixel(.96)) < 20
