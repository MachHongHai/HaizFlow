import subprocess
from base64 import b64decode
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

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


def test_opening_templates_share_artwork_between_panel_and_video(tmp_path, monkeypatch):
    from haizflow.pipeline import text_overlay_sprite

    monkeypatch.setattr(text_overlay_sprite, "RUNTIME_DATA_DIR", str(tmp_path))
    collection = manual_titles.template_catalog(True)
    assert len(collection) == 6
    assert len({item["art"] for item in collection}) == len(collection)
    assert manual_titles.template_catalog(False)[0]["example"] == "Part 1"
    doc = document()
    for option in collection:
        data = {"text": "Phần 2\nBí mật của đêm", "preset": option["key"], "size": option["size"],
                "color": option["foreground"], "start_ms": 200, "end_ms": 1500}
        clip_id = manual_titles.put_title(doc, data)
        reopened = EditorDocument.model_validate_json(doc.model_dump_json())
        clip = editor_documents.clip_by_id(reopened, clip_id)
        settings = manual_titles.title_payload(reopened, clip)
        assert settings.text == data["text"] and settings.preset == option["key"]
        dimensions = manual_titles.DRAFT_PREVIEW_CANVAS
        style = manual_titles.canvas_style(editor_documents.resolved_text_style(reopened, clip), *dimensions)
        assert style.font_family == option["font"]
        sprite = text_overlay_sprite.render_text_overlay_sprite(clip.name, style, *dimensions, settings.preset)
        draft = manual_titles.draft_preview(settings.model_dump())
        with Image.open(BytesIO(b64decode(draft.split(",", 1)[1]))) as draft_image, Image.open(sprite["path"]) as image:
            assert draft_image.size == image.size
            assert draft_image.tobytes() == image.tobytes()
            assert image.getchannel("A").getextrema()[0] == 0


@pytest.mark.parametrize("offset,preset", [(0, "plain"), (.2, "plain"), (0, "badge"), (.2, "badge"),
                                           (.2, "film_open"), (0, "retro_ticket")])
def test_ffmpeg_title_renders_only_inside_its_window(tmp_path, monkeypatch, offset, preset):
    from haizflow.pipeline import text_overlay_sprite
    from haizflow.pipeline.process_registry import clean_video, start_video

    monkeypatch.setattr(text_overlay_sprite, "RUNTIME_DATA_DIR", str(tmp_path))
    source, output = tmp_path / "base.mp4", tmp_path / "titled.mp4"
    subprocess.run([_binary("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=black:s=320x240:r=25:d=1.4", "-c:v", "libx264", str(source)],
                   check=True, capture_output=True)
    doc = document(1400)
    color = "#FFFFFF" if preset == "plain" else manual_titles.INTRO_TEMPLATES.get(
        preset, {}).get("foreground", "#20150A")
    manual_titles.put_title(doc, {"text": "PHẦN 2", "start_ms": 400, "end_ms": 900,
                                  "x": 50, "y": 20, "size": 125, "preset": preset, "color": color})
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
