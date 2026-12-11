import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.pipeline.sequence_compiler import _active_overlays, apply_overlays
from haizflow.schemas.editor import EditorClip, EditorDocument, EditorSequence, EditorTextStyle, EditorTrack
from haizflow.schemas.video import SubtitleStyle
from haizflow.services import editor_documents, manual_titles, video_store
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


def test_layout_reuse_clips_to_short_video_without_overwriting_manual_titles(tmp_path, monkeypatch):
    monkeypatch.setattr(manual_titles, "LAYOUT_PATH", tmp_path / "layouts.json")
    original = document()
    manual_titles.put_title(original, {"text": "PHẦN 1", "start_ms": 0, "end_ms": 2900,
                                      "color": "#FFFFFF", "preset": "cinema"})
    video = SimpleNamespace(output_format="blur_background_9_16", subtitle_layout_override=True,
                            subtitle_style=SubtitleStyle(position_y_percent=78))
    item_id = manual_titles.save_layout("Series dọc", video, original)
    with pytest.raises(ValueError):
        manual_titles.save_layout("  SERIES DỌC ", video, original)
    layout, = manual_titles.load_layouts()
    assert layout.id == item_id and layout.output_format == "blur_background_9_16"
    fresh = document(duration=1500)
    manual_titles.put_title(fresh, {"text": "Chữ riêng", "start_ms": 900, "end_ms": 1400})
    manual_titles.apply_layout(fresh, layout)
    first_state = fresh.model_dump()
    manual_titles.apply_layout(fresh, layout)
    assert fresh.model_dump() == first_state
    assert [clip.name for clip in _active_overlays(fresh)] == ["PHẦN 1", "Chữ riêng"]
    assert _active_overlays(fresh)[0].duration_ms == 1500
    title = _active_overlays(fresh)[0]
    assert manual_titles.title_payload(fresh, title).preset == "cinema"
    style = editor_documents.resolved_text_style(fresh, title)
    assert style.background_color == "#131B28" and style.outline_width == 0
    assert manual_titles.canvas_style(style, 540, 960).background_padding == 12
    subtitle = editor_documents.clip_by_id(fresh, "sub")
    assert subtitle.name == "Original caption" and subtitle.duration_ms == 650
    assert editor_documents.resolved_text_style(fresh, subtitle).position_y_percent == 78
    assert manual_titles.delete_layout(item_id)
    assert not manual_titles.load_layouts()
    assert fresh.model_dump() == first_state


def test_title_write_rejects_stale_project_before_mutation():
    video = SimpleNamespace(video_id="current")
    fake = SimpleNamespace(_editor_video=lambda: video, _video_source_key=lambda _: "current-source")
    assert not HaizFlowController._manual_visual_owner(fake, "past-project", "past-source")
    assert not HaizFlowController._manual_visual_owner(fake, "current", "past-source")


def test_title_custom_background_and_alignment_round_trip_through_saved_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(manual_titles, "LAYOUT_PATH", tmp_path / "layouts.json")
    source = document()
    manual_titles.put_title(source, {"text": "Nhân vật", "start_ms": 120, "end_ms": 1500,
        "preset": "lower_third", "alignment": "left", "background_color": "#556677", "background_opacity": 76})
    video = SimpleNamespace(output_format="keep_ratio", subtitle_layout_override=False, subtitle_style=SubtitleStyle())
    manual_titles.save_layout("Mẫu tên", video, source)
    fresh = document()
    manual_titles.apply_layout(fresh, manual_titles.load_layouts()[0])
    clip, = _active_overlays(fresh)
    style = editor_documents.resolved_text_style(fresh, clip)
    assert (style.alignment, style.background_color, style.background_opacity_percent) == ("left", "#556677", 76)


def test_apply_layout_and_undo_update_only_visual_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(manual_titles, "LAYOUT_PATH", tmp_path / "layouts.json")
    source = document()
    manual_titles.put_title(source, {"text": "Part 2", "start_ms": 0, "end_ms": 1200})
    template = SimpleNamespace(output_format="blur_background_9_16", subtitle_layout_override=True,
                                subtitle_style=SubtitleStyle(position_y_percent=74))
    identifier = manual_titles.save_layout("Vertical", template, source)
    target = document()
    state = SimpleNamespace(document=target)
    video = SimpleNamespace(video_id=target.video_id, output_format="keep_ratio", subtitle_layout_override=False,
                            subtitle_style=SubtitleStyle(), translator_provider="openrouter", watermark_text="Brand")

    def update(video_id, **fields):
        assert video_id == video.video_id
        assert set(fields) <= {"output_format", "subtitle_layout_override", "subtitle_style"}
        vars(video).update(fields)
        return video

    def persist(video, next_document):
        state.document = next_document.model_copy(update={"revision": next_document.revision + 1})
        return state.document

    monkeypatch.setattr(editor_documents, "load", lambda _: state.document)
    monkeypatch.setattr(editor_documents, "ensure", lambda _: state.document)
    monkeypatch.setattr(editor_documents, "save", persist)
    monkeypatch.setattr(video_store, "get_video", lambda _: video)
    monkeypatch.setattr(video_store, "update_video", update)
    host = SimpleNamespace(_manual_visual_owner=lambda *_: video, _manual_settings_drafts={},
        _manual_editor_document=Mock(), _manual_edit_history=Mock(), subtitleSettingsChanged=Mock(),
        manualToolStateChanged=Mock())
    host._commit_manual_layout_state = lambda *args: HaizFlowController._commit_manual_layout_state(host, *args)
    assert HaizFlowController.applyManualLayout(host, video.video_id, "active-source", identifier)
    assert host.outputFormat == "blur_background_9_16"
    assert video.subtitle_style.position_y_percent == 74
    assert [clip.name for clip in _active_overlays(state.document)] == ["Part 2"]
    _, undo, redo = host._manual_edit_history.record.call_args.args
    assert undo()
    assert host.outputFormat == "keep_ratio" and not _active_overlays(state.document)
    assert redo()
    assert host.outputFormat == "blur_background_9_16"
    assert video.translator_provider == "openrouter" and video.watermark_text == "Brand"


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
