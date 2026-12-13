import subprocess
from types import SimpleNamespace

import pytest

from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.pipeline.sequence_compiler import _active_overlays, apply_overlays
from haizflow.schemas.editor import EditorClip, EditorDocument, EditorSequence, EditorTextStyle, EditorTrack
from haizflow.services import editor_documents, manual_titles
from haizflow.utils.ffmpeg import _binary


def document(duration=3000):
    return EditorDocument(video_id="manual-title-test", sequence=EditorSequence(duration_ms=duration),
        tracks=[EditorTrack(track_id="subtitles", kind="subtitle", name="Subtitles")],
        styles=[EditorTextStyle(style_id="subtitle-default")], default_subtitle_style_id="subtitle-default",
        clips=[EditorClip(clip_id="sub", track_id="subtitles", kind="subtitle", name="Original caption", duration_ms=650),
               EditorClip(clip_id="watermark-1", track_id="overlays", kind="text", name="Original brand", duration_ms=650)])


def test_title_save_and_edit_never_touches_subtitle_or_watermark():
    doc = document()
    old = [clip.model_dump() for clip in doc.clips]
    clip_id = manual_titles.put_title(doc, {"text": "PHẦN 2", "start_ms": 120, "end_ms": 1300, "x": 48})
    stored = EditorDocument.model_validate_json(doc.model_dump_json())
    clip = editor_documents.clip_by_id(stored, clip_id)
    assert manual_titles.title_payload(stored, clip).text == "PHẦN 2"
    assert manual_titles.title_payload(stored, clip).preset == "plain"
    assert editor_documents.resolved_text_style(stored, clip).background_opacity_percent == 0
    assert manual_titles.title_payload(stored, clip).x == 48
    assert [item.clip_id for item in _active_overlays(stored)] == [clip_id]
    assert manual_titles.put_title(stored, {"text": "PHẦN 3", "start_ms": 160, "end_ms": 1400}, clip_id) == clip_id
    assert [item.model_dump() for item in stored.clips[:2]] == old
    with pytest.raises(ValueError):
        manual_titles.put_title(stored, {"text": "too late", "start_ms": 2000, "end_ms": 3100})


def test_title_write_rejects_stale_project_before_mutation():
    video = SimpleNamespace(video_id="current")
    fake = SimpleNamespace(_editor_video=lambda: video, _video_source_key=lambda _: "current-source")
    assert not HaizFlowController._manual_visual_owner(fake, "past-project", "past-source")
    assert not HaizFlowController._manual_visual_owner(fake, "current", "past-source")


def test_previously_applied_title_remains_editable_in_the_project():
    source = document()
    identifier = manual_titles.put_title(source, {"text": "Nhân vật", "start_ms": 120, "end_ms": 1500,
        "preset": "lower_third", "alignment": "left", "background_color": "#556677", "background_opacity": 76})
    editor_documents.clip_by_id(source, identifier).metadata["layout_slot"] = 0
    reopened = EditorDocument.model_validate_json(source.model_dump_json())
    clip, = _active_overlays(reopened)
    style = editor_documents.resolved_text_style(reopened, clip)
    assert (style.alignment, style.background_color, style.background_opacity_percent) == ("left", "#556677", 76)
    assert manual_titles.put_title(reopened, {**manual_titles.title_payload(reopened, clip).model_dump(),
                                            "text": "Tên mới"}, identifier) == identifier
    assert clip.name == "Tên mới"


@pytest.mark.parametrize("offset,preset", [(0, "plain"), (.2, "plain"), (0, "badge"), (.2, "badge")])
def test_ffmpeg_title_renders_only_inside_its_window(tmp_path, monkeypatch, offset, preset):
    from haizflow.pipeline import text_overlay_sprite
    from haizflow.pipeline.process_registry import clean_video, start_video

    monkeypatch.setattr(text_overlay_sprite, "RUNTIME_DATA_DIR", str(tmp_path))
    source, output = tmp_path / "base.mp4", tmp_path / "titled.mp4"
    subprocess.run([_binary("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=black:s=320x240:r=25:d=1.4", "-c:v", "libx264", str(source)],
                   check=True, capture_output=True)
    doc = document(1400)
    manual_titles.put_title(doc, {"text": "PHẦN 2", "start_ms": 400, "end_ms": 900,
                                  "x": 50, "y": 20, "size": 125, "preset": preset,
                                  "color": "#FFFFFF" if preset == "plain" else "#20150A"})
    process_id = f"title-{offset}"
    start_video(process_id)
    try:
        apply_overlays(str(source), str(output), doc, process_id, timeline_offset_seconds=offset)
    finally:
        clean_video(process_id)

    def bright_pixels(seconds):
        frame = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-ss", str(seconds - offset),
            "-i", str(output), "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        assert len(frame) == 320 * 240
        return sum(value > 120 for value in frame[:320 * 90])

    assert bright_pixels(.28) == 0
    assert bright_pixels(.60) > 150
    assert bright_pixels(1.10) == 0
