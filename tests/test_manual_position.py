import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.pipeline.process_registry import clean_video, start_video
from haizflow.pipeline.sequence_compiler import apply_overlays
from haizflow.schemas.editor import EditorAsset, EditorDocument, EditorKeyframe, EditorSequence
from haizflow.services import editor_documents, manual_images, manual_position
from haizflow.utils.ffmpeg import _binary, ffmpeg_filtergraph_args


def make_clips(tmp_path, kind="image"):
    document = EditorDocument(video_id="test", sequence=EditorSequence(duration_ms=1800))
    asset = EditorAsset(asset_id="asset", kind=kind, name="insert",
                        path=str(tmp_path / ("insert.png" if kind == "image" else "insert.mp4")),
                        width=48, height=32, duration_ms=1800)
    manual_images.add_visual(document, asset, 200)
    return document, document.clips[0], asset


def test_long_transform_graph_can_run_from_a_temporary_file(tmp_path):
    graph = "[0:v]null[out]" + " " * 32000
    command = [_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=s=16x16:d=0.08",
               "-filter_complex", graph, "-map", "[out]", "-f", "null", "-"]
    with ffmpeg_filtergraph_args(command, tmp_path) as args:
        path = Path(args[args.index("-/filter_complex") + 1])
        assert path.read_text(encoding="utf-8") == graph
        subprocess.run(args, check=True, capture_output=True)
    assert not path.exists()


def test_position_command_writes_paired_points_and_only_authorizes_current_source(tmp_path):
    doc, clip, _ = make_clips(tmp_path)
    changes = []

    def mutate(label, callback, **_):
        changes.append(label)
        callback(doc)
        return True

    fake = SimpleNamespace(_manual_visual_owner=lambda _id, key: key == "current", _apply_editor_mutation=mutate)
    edit = lambda at, fields, force=False: HaizFlowController.editManualPosition(
        fake, "test", "current", clip.clip_id, at, fields, force)
    assert edit(300, {"position_x_percent": 20})
    assert not clip.keyframes
    assert not HaizFlowController.editManualPosition(fake, "test", "stale", clip.clip_id, 300, {}, True)
    assert edit(300, {}, True)
    assert edit(1100, {"position_x_percent": 80, "position_y_percent": 70})
    assert edit(1115, {"position_y_percent": 60})
    assert manual_position.point_times(clip) == [100, 900]
    assert len(clip.keyframes) == 10
    assert editor_documents.evaluate_keyframes(clip, "position_x", 700, 50) == 50
    assert editor_documents.evaluate_keyframes(clip, "position_y", 700, 50) == 55
    assert HaizFlowController.removeManualPositionPoint(fake, "test", "current", clip.clip_id, 1100)
    assert manual_position.point_times(clip) == [100]
    assert changes == ["manual_position"] * 4 + ["manual_position_remove"]


def test_trimming_preserves_the_remaining_path_in_original_sequence_time(tmp_path):
    _, clip, _ = make_clips(tmp_path)
    manual_position.set_point(clip, 400, {"position_x_percent": 20, "rotation_degrees": -30,
                                          "opacity_percent": 100, "scale_x_percent": 80})
    manual_position.set_point(clip, 1400, {"position_x_percent": 80, "rotation_degrees": 90,
                                           "opacity_percent": 20, "scale_x_percent": 160})
    original = clip.model_copy(deep=True)
    clip.start_ms, clip.duration_ms = 650, 500
    manual_position.retime_after_trim(clip, original)
    assert manual_position.point_times(clip) == [0, 500]
    for time_ms in [650, 800, 950, 1150]:
        for name in manual_position.FIELDS:
            assert editor_documents.evaluate_keyframes(clip, name, time_ms, 0) == pytest.approx(
                editor_documents.evaluate_keyframes(original, name, time_ms, 0))


def test_move_preserves_every_channel_and_stays_between_neighbors(tmp_path):
    _, clip, _ = make_clips(tmp_path, kind="video")
    for time_ms, scale in [(400, 50), (800, 100), (1200, 200)]:
        manual_position.set_point(clip, time_ms, {"position_x_percent": scale / 3,
                                                   "scale_x_percent": scale, "rotation_degrees": -scale,
                                                   "opacity_percent": scale / 2})
    clip.keyframes[6].interpolation = "ease_in_out"
    previous = clip.model_copy(deep=True)
    assert manual_position.move_point(clip, 801, 900) is None
    assert clip == previous
    assert manual_position.move_point(clip, 800, 1500) == 1175
    assert manual_position.point_times(clip) == [200, 975, 1000]
    by_id = {frame.keyframe_id: frame for frame in clip.keyframes}
    assert set(by_id) == {frame.keyframe_id for frame in previous.keyframes}
    for frame in previous.keyframes:
        expected = frame.model_copy(update={"time_ms": 975}) if frame.time_ms == 600 else frame
        assert by_id[frame.keyframe_id] == expected
    assert (clip.start_ms, clip.duration_ms, clip.transform) == (previous.start_ms, previous.duration_ms, previous.transform)
    assert manual_position.move_point(clip, 1175, 1400) is None
    assert manual_position.move_point(clip, 1175, 100) == 425
    assert manual_position.move_point(clip, 400, 0) == clip.start_ms
    assert manual_position.move_point(clip, 1200, 5000) == clip.start_ms + clip.duration_ms - 1


def test_move_is_scoped_to_active_source_and_records_a_single_undo_step(tmp_path):
    doc, clip, _ = make_clips(tmp_path)
    manual_position.set_point(clip, 500, {})
    changes = []

    def mutate(label, callback):
        before = doc.model_dump()
        callback(doc)
        if before == doc.model_dump():
            return False
        changes.append(label)
        return True

    fake = SimpleNamespace(_manual_visual_owner=lambda _id, key: key == "current", _apply_editor_mutation=mutate)
    move = HaizFlowController.moveManualPositionPoint
    assert move(fake, "test", "stale", clip.clip_id, 500, 700) == -1
    assert move(fake, "test", "current", "not-the-clip", 500, 700) == -1
    assert move(fake, "test", "current", clip.clip_id, 500, 500) == -1
    assert move(fake, "test", "current", clip.clip_id, 500, 700) == 700
    assert changes == ["manual_position_move"]
    assert manual_position.point_times(clip) == [500]


def test_adding_transform_preserves_a_legacy_position_only_marker(tmp_path):
    _, clip, _ = make_clips(tmp_path)
    clip.keyframes = [EditorKeyframe(keyframe_id="old", property_name="position_x",
                        time_ms=200, value=25, interpolation="linear")]
    manual_position.set_point(clip, 1200, {"scale_x_percent": 200, "rotation_degrees": 90,
                                         "opacity_percent": 30})
    assert manual_position.point_times(clip) == [200, 1000]
    for name, initial, halfway in (("scale", 100, 150), ("rotation", 0, 45), ("opacity", 100, 65)):
        assert editor_documents.evaluate_keyframes(clip, name, 400, -1) == initial
        assert editor_documents.evaluate_keyframes(clip, name, 800, -1) == halfway
    manual_position.remove_point(clip, 400)
    manual_position.remove_point(clip, 1200)
    assert not clip.keyframes
    assert clip.transform.scale_x_percent == clip.transform.scale_y_percent == 200
    assert clip.transform.rotation_degrees == 90
    assert clip.transform.opacity_percent == 30


def test_preview_frame_keeps_the_transform_in_sync_with_the_playhead(tmp_path):
    from haizflow.desktop.manual_editor_document_model import ManualEditorDocumentModel
    from haizflow.desktop.manual_preview_composition_controller import ManualPreviewCompositionController

    doc, clip, _ = make_clips(tmp_path, kind="video")
    manual_position.set_point(clip, 400, {"scale_x_percent": 60, "rotation_degrees": -45})
    manual_position.set_point(clip, 1200, {"scale_x_percent": 180, "rotation_degrees": 135,
                                         "opacity_percent": 20})
    model = ManualEditorDocumentModel()
    preview = ManualPreviewCompositionController(model)
    try:
        model.set_document(doc)
        preview.setTime(.8)
        transform = preview.overlays[0]["transform"]
        assert transform["scale_x_percent"] == transform["scale_y_percent"] == 120
        assert transform["rotation_degrees"] == 45
        assert transform["opacity_percent"] == 60
        preview.setTime(1.7)
        assert preview.overlays[0]["transform"]["rotation_degrees"] == 135
    finally:
        preview.close()
        model.close()


@pytest.mark.parametrize("kind,offset", [("image", 0), ("image", .6), ("video", 0), ("video", .6)])
def test_real_export_keeps_position_keyframes_on_the_absolute_clock(tmp_path, kind, offset):
    doc, clip, asset = make_clips(tmp_path, kind)
    ffmpeg = _binary("ffmpeg")

    def run(*args):
        return subprocess.check_output([ffmpeg, "-v", "error", "-y", *map(str, args)])

    if kind == "image":
        Image.new("RGBA", (48, 32), "red").save(asset.path)
    else:
        run("-f", "lavfi", "-i", "color=red:s=48x32:r=25:d=1.8", "-c:v", "libx264", asset.path)
    manual_position.set_point(clip, 400, {"position_x_percent": 25, "position_y_percent": 50})
    manual_position.set_point(clip, 1200, {"position_x_percent": 75, "position_y_percent": 50})
    source, output = tmp_path / "base.mp4", tmp_path / "animated.mp4"
    run("-f", "lavfi", "-i", f"color=black:s=320x180:r=25:d={1.8-offset}", "-c:v", "libx264", source)
    job = f"keyframes-{kind}-{offset}"
    start_video(job)
    try:
        apply_overlays(str(source), str(output), doc, job,
                       timeline_offset_seconds=offset if offset else None)
    finally:
        clean_video(job)
    for time, expected_x in [(0.68, 136), (0.8, 160), (1.2, 240)]:
        frame = run("-ss", f"{time - offset:.3f}", "-i", output, "-frames:v", 1,
                    "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        line = frame[90 * 960:91 * 960:3]
        red = [x for x, value in enumerate(line) if value > 160]
        assert red
        assert (red[0] + red[-1]) / 2 == pytest.approx(expected_x, abs=9)


@pytest.mark.parametrize("kind,offset", [("image", 0), ("image", .6), ("video", 0), ("video", .6)])
def test_real_export_animates_scale_rotation_and_transparency(tmp_path, kind, offset):
    doc, clip, asset = make_clips(tmp_path, kind)
    ffmpeg = _binary("ffmpeg")

    def run(*args):
        return subprocess.check_output([ffmpeg, "-v", "error", "-y", *map(str, args)])

    if kind == "image":
        Image.new("RGBA", (48, 32), "red").save(asset.path)
    else:
        run("-f", "lavfi", "-i", "color=red:s=48x32:r=25:d=1.8", "-c:v", "libx264", asset.path)
    manual_position.set_point(clip, 400, {"position_x_percent": 50, "position_y_percent": 50,
        "scale_x_percent": 50, "rotation_degrees": 0, "opacity_percent": 100})
    manual_position.set_point(clip, 1200, {"position_x_percent": 50, "position_y_percent": 50,
        "scale_x_percent": 150, "rotation_degrees": 90, "opacity_percent": 40})
    source, output = tmp_path / "base.mp4", tmp_path / "animated.mp4"
    run("-f", "lavfi", "-i", f"color=black:s=320x180:r=25:d={1.8-offset}", "-c:v", "libx264", source)
    job = f"transform-{kind}-{offset}"
    start_video(job)
    try:
        apply_overlays(str(source), str(output), doc, job,
                       timeline_offset_seconds=offset if offset else None)
    finally:
        clean_video(job)
    base_width = 320 * (.20 if kind == "image" else .28)
    for at, box_factor, red_value in [(0.8, (1.18, 1.18), 178), (1.24, (1, 1.5), 102)]:
        data = run("-ss", f"{at - offset:.3f}", "-i", output, "-frames:v", 1,
                   "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        assert len(data) == 320 * 180 * 3
        frame = Image.frombytes("RGB", (320, 180), data).getchannel("R")
        left, top, right, bottom = frame.point(lambda value: 255 if value > 48 else 0).getbbox()
        assert frame.getpixel((160, 90)) == pytest.approx(red_value, abs=25)
        assert (left + right) / 2 == pytest.approx(160, abs=4)
        assert (top + bottom) / 2 == pytest.approx(90, abs=4)
        assert right - left == pytest.approx(base_width * box_factor[0], abs=9)
        assert bottom - top == pytest.approx(base_width * box_factor[1], abs=9)
