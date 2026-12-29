import subprocess
from base64 import b64decode
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from haizflow.core import title_entrance
from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.pipeline.sequence_compiler import _active_overlays, apply_overlays
from haizflow.schemas.editor import EditorAsset, EditorClip, EditorDocument, EditorSequence, EditorTextStyle, EditorTrack
from haizflow.services import editor_documents, manual_images, manual_titles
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


def test_overlapping_titles_have_independent_rows_and_lock():
    doc = document()
    first, second = (manual_titles.put_title(
        doc, {"text": name, "start_ms": 300, "end_ms": 1400}) for name in ("Phần 1", "Tên phim"))
    a, b = (editor_documents.clip_by_id(doc, key) for key in (first, second))
    assert a.track_id != b.track_id
    tracks = {track.track_id: track for track in doc.tracks}
    assert [tracks[key].name for key in (a.track_id, b.track_id)] == ["Phần 1", "Tên phim"]
    assert [clip.clip_id for clip in _active_overlays(doc)] == [first, second]
    tracks[a.track_id].locked = True
    with pytest.raises(ValueError, match="locked"):
        manual_titles.put_title(doc, {"text": "A", "start_ms": 300, "end_ms": 1400}, first)
    manual_titles.put_title(doc, {"text": "B", "start_ms": 200, "end_ms": 1100}, second)
    assert (a.start_ms, b.start_ms, tracks[b.track_id].name) == (300, 200, "B")


def test_legacy_shared_title_row_is_split_at_load_without_rewriting_disk(tmp_path, monkeypatch):
    doc = document()
    doc.tracks.append(EditorTrack(track_id="titles", kind="overlay", name="Chữ", order=21, locked=True))
    earlier = EditorClip(clip_id="earlier", track_id="titles", kind="text", name="Phần 1",
                         start_ms=100, duration_ms=950)
    later = EditorClip(clip_id="later", track_id="titles", kind="text", name="Tên phim",
                       start_ms=450, duration_ms=1300, metadata={"title_entrance": "rise", "title_entrance_ms": 350})
    doc.clips += [later, earlier]
    path = tmp_path / "editor.json"
    payload = doc.model_dump_json()
    path.write_text(payload, encoding="utf-8")
    monkeypatch.setattr(editor_documents, "document_path", lambda *_: path)
    loaded = editor_documents.load(doc.video_id)
    a, b = _active_overlays(loaded)
    assert (a.clip_id, b.clip_id, a.track_id) == ("earlier", "later", "titles")
    assert b.track_id == title_entrance.TITLE_TRACK_PREFIX + b.clip_id
    assert (b.start_ms, b.duration_ms, title_entrance.settings(b)) == (450, 1300, ("rise", 350))
    assert all(track.locked for track in loaded.tracks if title_entrance.is_title_track(track.track_id))
    assert editor_documents.load(doc.video_id) == loaded
    assert path.read_text(encoding="utf-8") == payload


def test_short_layer_effect_windows_do_not_overlap():
    clip = EditorClip(clip_id="test", kind="text", track_id="titles", start_ms=100, duration_ms=200)
    title_entrance.store(clip, title_entrance.LayerEffects(entrance="fall", entrance_ms=450,
                                                        exit="diagonal_right", exit_ms=900))
    windows = title_entrance.windows(clip)
    assert windows == (("fall", 100, 66, False), ("diagonal_right", 166, 134, True))
    assert title_entrance.pose(windows, 166) == {"alpha": 1, "dx": 0, "dy": 0}
    assert title_entrance.pose(windows, 233) == {"alpha": .5, "dx": -.525, "dy": -.525}


def test_video_effect_edit_is_scoped_and_does_not_modify_trim_or_audio():
    doc = document()
    asset = EditorAsset(asset_id="test-video", kind="video", name="Insert", duration_ms=2400)
    identifier = manual_images.add_visual(doc, asset, 400, audio=True)
    clip = editor_documents.clip_by_id(doc, identifier)
    clip.source_in_ms, clip.source_out_ms, clip.duration_ms = 300, 2100, 1800
    clip.muted = False
    before = clip.model_dump(exclude={"metadata"})

    def apply(_label, callback):
        previous = doc.model_dump_json()
        callback(doc)
        return doc.model_dump_json() != previous

    host = SimpleNamespace(_manual_visual_owner=lambda video, source: (video, source) == ("project", "source"),
                           _apply_editor_mutation=apply, _editor_track_locked=HaizFlowController._editor_track_locked)
    edit = HaizFlowController.updateManualLayerEffects
    assert not edit(host, "other", "source", identifier, {"exit": "fade"})
    assert edit(host, "project", "source", identifier, {"entrance": "rise"})
    assert edit(host, "project", "source", identifier, {"exit": "diagonal", "exit_ms": 450})
    assert title_entrance.profile(clip).model_dump() == {
        "entrance": "rise", "entrance_ms": 600, "exit": "diagonal", "exit_ms": 450}
    assert clip.model_dump(exclude={"metadata"}) == before
    assert clip.metadata["has_audio"] and clip.metadata["asset_duration_ms"] == 2400
    next(row for row in doc.tracks if row.track_id == clip.track_id).locked = True
    assert not edit(host, "project", "source", identifier, {"exit": "none"})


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


@pytest.mark.parametrize("portrait", [False, True])
def test_opening_templates_share_artwork_between_panel_and_video(tmp_path, monkeypatch, portrait):
    from haizflow.pipeline import text_overlay_sprite

    monkeypatch.setattr(text_overlay_sprite, "RUNTIME_DATA_DIR", str(tmp_path))
    collection = manual_titles.template_catalog(True)
    assert len(collection) == 14
    assert {item["key"] for item in collection if item["group"] == "chapter"} == {
        "chapter_gold", "chapter_book", "chapter_filmstrip", "chapter_poster", "chapter_minimal", "chapter_bold",
    }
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
        dimensions = manual_titles.DRAFT_PREVIEW_CANVAS[::-1] if portrait else manual_titles.DRAFT_PREVIEW_CANVAS
        style = manual_titles.canvas_style(editor_documents.resolved_text_style(reopened, clip), *dimensions)
        assert style.font_family == option["font"]
        sprite = text_overlay_sprite.render_text_overlay_sprite(clip.name, style, *dimensions, settings.preset)
        draft = manual_titles.draft_preview({**settings.model_dump(), "portrait": portrait})
        with Image.open(BytesIO(b64decode(draft.split(",", 1)[1]))) as draft_image, Image.open(sprite["path"]) as image:
            assert draft_image.size == image.size
            assert draft_image.tobytes() == image.tobytes()
            assert image.getchannel("A").getextrema()[0] == 0
            if option["group"] == "tall":
                assert image.height > image.width * 1.35


def test_title_entrance_is_independent_of_style_and_refreshes_legacy_values():
    project = document()
    values = {"text": "Phần 2", "start_ms": 200, "end_ms": 1300, "preset": "portrait_beam"}
    identifier = manual_titles.put_title(project, values)
    clip = editor_documents.clip_by_id(project, identifier)
    assert title_entrance.settings(clip) == ("none", 600)
    assert "title_entrance" not in clip.metadata
    manual_titles.put_title(project, {**values, "entrance": "rise", "entrance_ms": 500}, identifier)
    reopened = EditorDocument.model_validate_json(project.model_dump_json())
    clip = editor_documents.clip_by_id(reopened, identifier)
    assert title_entrance.settings(clip) == ("rise", 500)
    manual_titles.put_title(reopened, {**values, "preset": "chapter_book"}, identifier)
    assert title_entrance.settings(clip) == ("rise", 500)
    assert manual_titles.title_payload(reopened, clip).preset == "chapter_book"
    manual_titles.put_title(reopened, {**values, "entrance": "none"}, identifier)
    assert "title_entrance" not in clip.metadata


def test_preview_title_entrance_follows_absolute_playhead_without_changing_transform(monkeypatch):
    from haizflow.desktop.manual_editor_document_model import ManualEditorDocumentModel
    from haizflow.desktop.manual_preview_composition_controller import ManualPreviewCompositionController
    from haizflow.services import video_store

    monkeypatch.setattr(video_store, "get_video", lambda _: None)
    monkeypatch.setattr(ManualPreviewCompositionController, "_request_sprite", lambda *_: None)
    project = document()
    manual_titles.put_title(project, {"text": "Phần 7", "start_ms": 400, "end_ms": 1400,
        "x": 47, "y": 38, "preset": "portrait_seal", "entrance": "rise", "entrance_ms": 400})
    model = ManualEditorDocumentModel()
    preview = ManualPreviewCompositionController(model)
    try:
        model.set_document(project)
        preview.setTime(.399)
        assert preview.overlays == []
        preview.setTime(.6)
        layer, = preview.overlays
        assert layer["entrancePose"] == {"alpha": .5, "dx": 0, "dy": .6}
        assert layer["transform"]["position_x_percent"] == 47
        assert layer["transform"]["position_y_percent"] == 38
        preview.setTime(1.0)
        assert preview.overlays[0]["entrancePose"] == {"alpha": 1, "dx": 0, "dy": 0}
        preview.setTime(.6)
        assert preview.overlays[0]["entrancePose"] == layer["entrancePose"]
        preview.setTime(1.4)
        assert preview.overlays == []
    finally:
        preview.close()
        model.close()


@pytest.mark.parametrize("effect,offset,preset", [("fade", 0, "chapter_gold"),
    ("rise", .52, "portrait_seal"), ("drift", 0, "portrait_marquee")])
def test_title_entrance_export_matches_timeline_at_mid_fade_and_on_range(tmp_path, monkeypatch, effect, offset, preset):
    from haizflow.pipeline import text_overlay_sprite
    from haizflow.pipeline.process_registry import clean_video, start_video

    monkeypatch.setattr(text_overlay_sprite, "RUNTIME_DATA_DIR", str(tmp_path))
    source, output = tmp_path / "base.mp4", tmp_path / "out.mp4"
    subprocess.run([_binary("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=black:s=240x360:r=25:d=1.4", "-c:v", "libx264", str(source)],
                   check=True, capture_output=True)
    project = document(1400)
    manual_titles.put_title(project, {"text": "Phần 2", "start_ms": 400, "end_ms": 1120, "x": 50, "y": 50,
        "size": 140, "preset": preset, "entrance": effect, "entrance_ms": 400, "color": "#FFFFFF"})
    pid = f"entrance-{effect}"
    start_video(pid)
    try:
        apply_overlays(str(source), str(output), project, pid, timeline_offset_seconds=offset)
    finally:
        clean_video(pid)

    def measure(time):
        data = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-ss", f"{time - offset:.3f}",
            "-i", str(output), "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        assert len(data) == 240 * 360
        energy = sum(data)
        if not energy:
            return 0, 0, 0
        return energy, sum((i % 240) * value for i, value in enumerate(data)) / energy, sum(
            (i // 240) * value for i, value in enumerate(data)) / energy

    mid, settled = measure(.60), measure(.92)
    pose = title_entrance.sample(effect, 200, 400)
    assert settled[0] > 1000
    assert mid[0] / settled[0] == pytest.approx(pose["alpha"], abs=.14)
    assert mid[1] - settled[1] == pytest.approx(240 * pose["dx"] / 100, abs=1.4)
    assert mid[2] - settled[2] == pytest.approx(360 * pose["dy"] / 100, abs=1.4)
    assert measure(1.2)[0] == 0
    if not offset:
        assert measure(.40)[0] == 0


@pytest.mark.parametrize("kind,range_export", [("text", False), ("image", False), ("video", False), ("video", True)])
def test_visual_exit_matches_preview_and_keeps_video_source_trim(tmp_path, monkeypatch, kind, range_export):
    from haizflow.desktop.manual_editor_document_model import ManualEditorDocumentModel
    from haizflow.desktop.manual_preview_composition_controller import ManualPreviewCompositionController
    from haizflow.pipeline import text_overlay_sprite
    from haizflow.pipeline.process_registry import clean_video, start_video
    from haizflow.services import video_store

    monkeypatch.setattr(video_store, "get_video", lambda _: None)
    monkeypatch.setattr(text_overlay_sprite, "RUNTIME_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(ManualPreviewCompositionController, "_request_sprite", lambda *_: None)
    source, output = tmp_path / "base.mp4", tmp_path / "out.mp4"

    def render(path, graph):
        subprocess.run([_binary("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", graph,
                        "-c:v", "libx264", str(path)], check=True, capture_output=True)

    offset = .92 if range_export else 0
    window = .8 if range_export else None
    render(source, f"color=black:s=240x360:r=25:d={window or 1.8}")
    project = document(1800)
    if kind == "text":
        key = manual_titles.put_title(project, {"text": "Phần 1", "start_ms": 400, "end_ms": 1600,
                                              "size": 140, "x": 50, "y": 50})
    else:
        media = tmp_path / ("overlay.png" if kind == "image" else "overlay.mp4")
        if kind == "image":
            Image.new("RGBA", (96, 96), "white").save(media)
        else:
            # Untrimmed source starts with 1.2 seconds of black.
            render(media, "color=white:s=96x96:r=25:d=2.5,drawbox=c=black:t=fill:enable='lt(t,1.2)'")
        asset = EditorAsset(asset_id="overlay", kind=kind, path=str(media), name=kind, width=96, height=96,
                            duration_ms=2500 if kind == "video" else 0)
        key = manual_images.add_visual(project, asset, 400)
    clip = editor_documents.clip_by_id(project, key)
    clip.duration_ms = 1200
    if kind == "video":
        clip.source_in_ms, clip.source_out_ms = 1200, 2400
    clip.transform.opacity_percent = 80
    title_entrance.store(clip, title_entrance.LayerEffects(entrance="fade", entrance_ms=400,
                                                        exit="diagonal", exit_ms=400))
    model = ManualEditorDocumentModel()
    preview = ManualPreviewCompositionController(model)
    try:
        model.set_document(project)
        preview.setTime(1.4)
        layer, = preview.overlays
        pose = layer["entrancePose"]
        assert pose == {"alpha": .5, "dx": .525, "dy": -.525}
        assert layer["transform"]["opacity_percent"] == 80
        preview.setTime(1.6)
        assert not preview.overlays
    finally:
        preview.close()
        model.close()

    pid = f"layer-fx-{kind}"
    start_video(pid)
    try:
        apply_overlays(str(source), str(output), project, pid, timeline_offset_seconds=offset if range_export else None)
    finally:
        clean_video(pid)

    def measure(time):
        data = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-ss", f"{time - offset:.3f}",
            "-i", str(output), "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        assert len(data) == 240 * 360
        energy = sum(data)
        if not energy:
            return 0, 0, 0
        return energy, sum((i % 240) * v for i, v in enumerate(data)) / energy, sum(
            (i // 240) * v for i, v in enumerate(data)) / energy

    hold, exit_mid = measure(1.04), measure(1.4)
    assert hold[0] > 1000
    assert exit_mid[0] / hold[0] == pytest.approx(pose["alpha"], abs=.14)
    assert exit_mid[1] - hold[1] == pytest.approx(240 * pose["dx"] / 100, abs=1.6)
    assert exit_mid[2] - hold[2] == pytest.approx(360 * pose["dy"] / 100, abs=1.6)
    assert measure(1.64)[0] <= 16  # H.264 can leave a few single-level pixels.
    if not range_export:
        assert measure(.60)[0] / hold[0] == pytest.approx(.5, abs=.14)


@pytest.mark.parametrize("offset,preset", [(0, "plain"), (.2, "plain"), (0, "badge"), (.2, "badge"),
                                           (.2, "film_open"), (0, "retro_ticket"), (.2, "chapter_book"),
                                           (0, "chapter_filmstrip"), (.2, "chapter_poster"), (0, "chapter_minimal")])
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
