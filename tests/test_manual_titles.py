import subprocess
from base64 import b64decode
from io import BytesIO
from math import atan2, degrees, sqrt
from types import SimpleNamespace
from typing import get_args

import pytest
from PIL import Image

from haizflow.core import title_entrance
from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.pipeline.layered_title_cards import LAYERED_TEMPLATES, split_title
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


@pytest.mark.parametrize("effect", title_entrance.EFFECTS)
def test_effect_catalog_round_trips_and_keeps_a_neutral_rest_pose(effect):
    assert set(get_args(title_entrance.EntranceEffect)) == set(title_entrance.EFFECTS)
    clip = EditorClip(clip_id="title", kind="text", track_id="titles", start_ms=400, duration_ms=2000)
    options = title_entrance.LayerEffects(entrance=effect, exit=effect)
    title_entrance.store(clip, options)
    reopened = EditorClip.model_validate_json(clip.model_dump_json())
    assert title_entrance.profile(reopened) == options
    pose = title_entrance.pose(title_entrance.windows(reopened), 1400)
    assert (pose["alpha"], pose["dx"], pose["dy"], pose.get("scale", 1), pose.get("rotation", 0)) == (1, 0, 0, 1, 0)
    entered = title_entrance.sample(effect, 200, 400)
    exited = title_entrance.sample(effect, 200, 400, ending=True)
    assert entered["dx"] == -exited["dx"]
    assert entered["dy"] == -exited["dy"]
    assert entered.get("rotation", 0) == -exited.get("rotation", 0)
    assert entered.get("scale", 1) == exited.get("scale", 1)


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
    assert len(collection) == 14 + len(LAYERED_TEMPLATES)
    assert {item["key"] for item in collection if item["group"] == "chapter" and item["key"] not in LAYERED_TEMPLATES} == {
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


@pytest.mark.parametrize("text,expected", [
    ("Phần 2\nGa cuối\nTrước khi trời sáng", ("PHẦN", "02", "Ga cuối", "Trước khi trời sáng")),
    ("Tập 108: Lá thư\nMột cuộn phim cũ", ("TẬP", "108", "Lá thư", "Một cuộn phim cũ")),
    ("Chapter 4 — The Archive", ("CHAPTER", "04", "The Archive", "")),
    ("Tên bộ phim\nMột dòng phụ", ("", "", "Tên bộ phim", "Một dòng phụ")),
    ("Phần 2 của mùa hè", ("PHẦN", "02", "của mùa hè", "")),
    ("Tựa đề không có số", ("", "", "Tựa đề không có số", "")),
])
def test_layered_titles_split_only_an_explicit_episode_prefix(text, expected):
    assert split_title(text) == expected


@pytest.mark.parametrize("key", LAYERED_TEMPLATES)
def test_layered_title_content_remains_when_decorations_are_hidden(key):
    def render(opacity_percent, text):
        value = manual_titles.draft_preview({
            "text": text, "preset": key, "size": 148, "color": "#FFFFFF",
            "background_opacity": opacity_percent, "portrait": True,
        })
        return Image.open(BytesIO(b64decode(value.split(",", 1)[1]))).getchannel("A")

    long_caption = "Phần 108\n" + "MộtĐêmỞBênKiaThànhPhố" * 3 + "\nMột dòng phụ có dấu tiếng Việt"
    full, lettering = (render(alpha, long_caption) for alpha in (100, 0))
    assert full.size == lettering.size and full.width <= 540 and full.height <= 960
    left, top, right, bottom = lettering.getbbox()
    assert 0 < left < right < lettering.width
    assert 0 < top < bottom < lettering.height
    def alpha_mass(channel):
        return sum(level * count for level, count in enumerate(channel.histogram()))

    assert alpha_mass(full) > 3 * alpha_mass(lettering)
    assert lettering.tobytes() != render(0, "Phần 109\nChuyến tàu khác").tobytes()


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


@pytest.mark.parametrize("kind,enter,leave,offset", [
    ("text", "zoom_in", "tilt_right", 0),
    ("image", "sweep_left", "pop", .44),
    ("video", "cinematic", "tilt_left", 0),
    ("video", "tilt_right", "zoom_out", .44),
])
def test_new_motion_preview_and_export_follow_the_same_geometry(tmp_path, monkeypatch, kind, enter, leave, offset):
    from haizflow.desktop.manual_editor_document_model import ManualEditorDocumentModel
    from haizflow.desktop.manual_preview_composition_controller import ManualPreviewCompositionController
    from haizflow.pipeline import sequence_compiler
    from haizflow.pipeline.process_registry import clean_video, start_video
    from haizflow.services import video_store

    monkeypatch.setattr(video_store, "get_video", lambda _: None)
    monkeypatch.setattr(ManualPreviewCompositionController, "_request_sprite", lambda *_: None)
    width, height = 320, 300
    source, output = tmp_path / "source.mp4", tmp_path / "result.mp4"
    sprite = tmp_path / "reference.png"
    Image.new("RGBA", (136, 56), "white").save(sprite)

    def render(path, graph):
        subprocess.run([_binary("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", graph,
                        "-c:v", "libx264", str(path)], check=True, capture_output=True)

    render(source, f"color=black:s={width}x{height}:r=25:d={1.8 - offset}")
    project = document(1800)
    if kind == "text":
        # Use an asymmetric, known silhouette to measure the rotated sprite.
        monkeypatch.setattr(sequence_compiler, "render_text_overlay_sprite", lambda *_: {"path": str(sprite)})
        key = manual_titles.put_title(project, {"text": "Phần 9", "start_ms": 360, "end_ms": 1640})
    else:
        media = sprite
        if kind == "video":
            media = tmp_path / "insert.mp4"
            render(media, "color=white:s=136x56:r=25:d=2")
        asset = EditorAsset(asset_id="insert", kind=kind, path=str(media), name=kind,
                            width=136, height=56, duration_ms=2000 if kind == "video" else 0)
        key = manual_images.add_visual(project, asset, 360)
    clip = editor_documents.clip_by_id(project, key)
    clip.duration_ms = 1280
    clip.transform.position_x_percent = 50
    clip.transform.position_y_percent = 50
    # Make the image wide enough for an accurate pixel-based rotation/scale check.
    clip.transform.scale_x_percent = clip.transform.scale_y_percent = 145 if kind == "image" else 100
    title_entrance.store(clip, title_entrance.LayerEffects(
        entrance=enter, entrance_ms=480, exit=leave, exit_ms=480))

    model = ManualEditorDocumentModel()
    preview = ManualPreviewCompositionController(model)
    times = (.60, 1.0, 1.40)
    try:
        model.set_document(project)
        poses = []
        for time in times:
            preview.setTime(time)
            layer, = preview.overlays
            poses.append(layer["entrancePose"])
            assert layer["transform"]["scale_x_percent"] == clip.transform.scale_x_percent
            assert layer["transform"]["rotation_degrees"] == 0
    finally:
        preview.close()
        model.close()

    pid = f"new-motion-{kind}-{enter}"
    start_video(pid)
    try:
        apply_overlays(str(source), str(output), project, pid, timeline_offset_seconds=offset)
    finally:
        clean_video(pid)

    def measure(time):
        data = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-ss", f"{time - offset:.3f}",
            "-i", str(output), "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        lit = [(i % width, i // width, value) for i, value in enumerate(data) if value > 12]
        energy = sum(value for _, _, value in lit)
        assert energy > 1000
        cx = sum(x * value for x, _, value in lit) / energy
        cy = sum(y * value for _, y, value in lit) / energy
        vx = sum((x - cx) ** 2 * value for x, _, value in lit) / energy
        vy = sum((y - cy) ** 2 * value for _, y, value in lit) / energy
        cov = sum((x - cx) * (y - cy) * value for x, y, value in lit) / energy
        return energy, cx, cy, sqrt(vx + vy), degrees(atan2(2 * cov, vx - vy)) / 2

    enter_frame, settled, exit_frame = map(measure, times)
    for frame, pose in ((enter_frame, poses[0]), (exit_frame, poses[2])):
        scale = pose.get("scale", 1)
        assert frame[0] / settled[0] == pytest.approx(pose["alpha"] * scale ** 2, abs=.10)
        assert frame[1] - settled[1] == pytest.approx(width * pose["dx"] / 100, abs=2.2)
        assert frame[2] - settled[2] == pytest.approx(height * pose["dy"] / 100, abs=2.2)
        assert frame[3] / settled[3] == pytest.approx(scale, abs=.04)
        assert frame[4] - settled[4] == pytest.approx(pose.get("rotation", 0), abs=2.5)


@pytest.mark.parametrize("offset,preset", [(0, "plain"), (.2, "plain"), (0, "badge"), (.2, "badge"),
                                           (.2, "film_open"), (0, "retro_ticket"), (.2, "chapter_book"),
                                           (0, "chapter_filmstrip"), (.2, "chapter_poster"), (0, "chapter_minimal"),
                                           (0, "layered_spine"), (.2, "layered_archive")])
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
