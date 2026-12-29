import json
import subprocess
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest

from haizflow.desktop.manual_edit_history import AppEditHistory
from haizflow.desktop.editor_preview_controller import EditorPreviewController
from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.pipeline.render import _ordered_subtitle_removal_prefix
from haizflow.schemas.editor import EditorDocument, EditorSequence, MainSourceClip
from haizflow.services import editor_documents, ocr_layers, translation, video_store
from haizflow.utils.ffmpeg import _binary


REGION = dict(x_percent=20, y_percent=60, width_percent=60, height_percent=20)


@pytest.fixture(autouse=True)
def enable_experimental_layers(monkeypatch):
    monkeypatch.setattr(ocr_layers, "EXTRA_LAYERS_ENABLED", True)


def document():
    value = EditorDocument(video_id="layer-test", sequence=EditorSequence(duration_ms=4000))
    assert ocr_layers.ensure_primary(value)
    return value


def host_for(value):
    model = SimpleNamespace(document_object=value, selectClip=Mock(), clearSelection=Mock())
    host = SimpleNamespace(
        _manual_editor_document=model,
        _editor_video=lambda: SimpleNamespace(video_id=value.video_id),
        _processing_queue=SimpleNamespace(contains=Mock(return_value=False)),
        _editor_track_locked=lambda *_args: False,
        selectedVideoChanged=Mock(),
    )
    history = AppEditHistory()
    history.select_video(value.video_id)

    def restore(payload):
        model.document_object = EditorDocument.model_validate(deepcopy(payload))
        return True

    def mutate(label, callback, **kwargs):
        before = model.document_object.model_dump()
        callback(model.document_object)
        after = model.document_object.model_dump()
        if before == after:
            return False
        history.record(label, lambda: restore(before), lambda: restore(after), **kwargs)
        return True

    host._apply_editor_mutation = mutate
    return host, history


def test_add_multiple_layers_delete_and_undo_without_removing_detected_region():
    host, history = host_for(document())
    first = HaizFlowController.addOcrLayer(host)
    second = HaizFlowController.addOcrLayer(host)
    assert first and second and first != second
    value = host._manual_editor_document.document_object
    assert [clip.name for clip in value.clips] == ["Vùng nhận diện", "Lớp che 1", "Lớp che 2"]
    assert not HaizFlowController.removeClips(host, [ocr_layers.PRIMARY_CLIP])
    assert HaizFlowController.removeClips(host, [first])
    assert {clip.clip_id for clip in value.clips} == {ocr_layers.PRIMARY_CLIP, second}
    assert not any(track.track_id == first for track in value.tracks)
    assert history.undo()
    restored = host._manual_editor_document.document_object
    assert {clip.clip_id for clip in restored.clips} == {ocr_layers.PRIMARY_CLIP, first, second}
    assert history.redo()
    assert first not in {clip.clip_id for clip in host._manual_editor_document.document_object.clips}


def test_layers_have_independent_geometry_modes_and_timing_and_survive_save(tmp_path):
    host, _ = host_for(document())
    first, second = HaizFlowController.addOcrLayer(host), HaizFlowController.addOcrLayer(host)
    assert HaizFlowController.updateOcrLayer(host, first, REGION, "patch")
    assert HaizFlowController.setOcrLayerRange(host, first, 500, 1500)
    assert HaizFlowController.moveClip(host, first, 700, second)
    assert HaizFlowController.trimClip(host, first, "right", 1900)
    value = host._manual_editor_document.document_object
    first_clip = editor_documents.clip_by_id(value, first)
    assert first_clip.track_id == first
    assert (first_clip.start_ms, first_clip.duration_ms) == (700, 1200)
    assert first_clip.metadata["removal_mode"] == "patch"
    assert editor_documents.clip_by_id(value, second).metadata["removal_mode"] == "blur"
    video = SimpleNamespace(video_id=value.video_id)
    target = tmp_path / "document.json"
    with patch.object(editor_documents, "document_path", return_value=target), patch.object(editor_documents.video_store, "save_video"):
        stored = editor_documents.save(video, value)
        loaded = editor_documents.load(value.video_id)
    assert loaded.model_dump() == stored.model_dump()
    assert loaded.schema_version == 3


def test_add_mask_at_playhead_preserves_existing_layers_and_rejects_old_source():
    value = document()
    host, history = host_for(value)
    host.addOcrLayer = lambda mode, start, **options: HaizFlowController.addOcrLayer(host, mode, start, **options)
    host._manual_visual_owner = lambda video_id, key: video_id == value.video_id and key == "current"
    assert not HaizFlowController.addManualMaskLayer(host, value.video_id, "old", "patch", 1250)
    assert not HaizFlowController.addManualMaskLayer(host, value.video_id, "current", "invalid", 1250)
    patch_id = HaizFlowController.addManualMaskLayer(host, value.video_id, "current", "patch", 1250)
    blur_id = HaizFlowController.addManualMaskLayer(host, value.video_id, "current", "blur", 4000)
    patch_clip = editor_documents.clip_by_id(value, patch_id)
    blur_clip = editor_documents.clip_by_id(value, blur_id)
    assert patch_clip.metadata["removal_mode"] == "patch" and (patch_clip.start_ms, patch_clip.duration_ms) == (1250, 2750)
    assert blur_clip.metadata["removal_mode"] == "blur" and (blur_clip.start_ms, blur_clip.duration_ms) == (3920, 80)
    assert patch_clip.metadata["pending"] and not patch_clip.enabled
    assert blur_clip.metadata["live_blur"] and not blur_clip.metadata["pending"] and blur_clip.enabled
    assert editor_documents.clip_by_id(value, ocr_layers.PRIMARY_CLIP).duration_ms == 4000
    assert history.undo()
    assert not editor_documents.clip_by_id(host._manual_editor_document.document_object, blur_id)

def test_live_blur_geometry_edits_leave_the_baked_preview_unchanged():
    value = document()
    host, _ = host_for(value)
    live = HaizFlowController.addOcrLayer(host, "blur", 1000, live_blur=True)
    patch_id = HaizFlowController.addOcrLayer(host, "patch")
    assert HaizFlowController.updateOcrLayer(host, patch_id, REGION, "patch")
    video = SimpleNamespace(video_id=value.video_id, project_type="manual", remove_original_subtitles=False)
    with patch.object(editor_documents, "load", return_value=value):
        base = ocr_layers.render_region(video, include_live_blur=False)
        before = ocr_layers.render_region(video)
        assert [layer["clip_id"] for layer in base["treatment_layers"]] == [patch_id]
        assert [layer["clip_id"] for layer in before["treatment_layers"]] == [patch_id, live]
        assert HaizFlowController.updateOcrLayer(host, live, dict(REGION, y_percent=30), "blur")
        assert HaizFlowController.setOcrLayerRange(host, live, 1500, 2200)
        assert ocr_layers.render_region(video, include_live_blur=False) == base
        current = ocr_layers.render_region(video)["treatment_layers"][-1]
        assert current["region"]["y_percent"] == 30
        assert (current["start_ms"], current["duration_ms"]) == (1500, 700)


@pytest.mark.parametrize("primary", [False, True])
def test_blur_strength_is_saved_per_layer_and_default_keeps_old_cache(tmp_path, primary):
    value = document()
    host, history = host_for(value)
    video = SimpleNamespace(video_id=value.video_id, project_type="manual", remove_original_subtitles=primary,
                            original_subtitle_removal_mode="blur")
    host._manual_visual_owner = lambda video_id, source: video if video_id == value.video_id and source == "current" else None
    clip_id = ocr_layers.PRIMARY_CLIP if primary else HaizFlowController.addOcrLayer(host, live_blur=True)
    edit = lambda strength, key="current": HaizFlowController.setOcrBlurStrength(host, value.video_id, key, clip_id, strength)
    with patch.object(editor_documents, "load", side_effect=lambda _: host._manual_editor_document.document_object):
        before = ocr_layers.render_region(video, REGION)
        baked = ocr_layers.render_region(video, REGION, include_live_blur=False)
        assert "blur_strength" not in before["treatment_layers"][0]
        assert not edit(165, "stale")
        assert edit(165)
        after = ocr_layers.render_region(video, REGION)
        assert after["treatment_layers"][0]["blur_strength"] == 165
        chunk_settings = dict(video_id=video.video_id, source_identity={}, ocr_region=after,
            remove_original_subtitles=True, independent_manual_preview=True,
            removal_mode="blur", output_format="keep_ratio", watermark_text="", watermark_scale_percent=100,
            preview_encoding="test", crop={},
            editor_sequence={"duration_ms": 4000, "edit_decisions": [
                {"sequence_start_ms": 0, "source_start_ms": 0, "source_end_ms": 4000}
            ]})
        chunk = EditorPreviewController._mask_chunk_payload(chunk_settings, 0, 1)
        assert chunk["ocr_region"]["treatment_layers"][0]["blur_strength"] == 165
        if primary:
            assert EditorPreviewController._legacy_primary_ocr_fingerprint(chunk_settings) == ""
            baseline = dict(chunk_settings, ocr_region=before)
            assert EditorPreviewController._legacy_primary_ocr_fingerprint(baseline)
        assert ocr_layers.render_region(video, REGION, include_live_blur=False) == baked is None
        layer = ocr_layers.layers(video, value, REGION)[0]
        assert layer.get("preview_live_blur" if primary else "live_blur")
        assert "preview_live_blur" not in after["treatment_layers"][0]
        assert _ordered_subtitle_removal_prefix(after, 128, 96, "blur") != _ordered_subtitle_removal_prefix(
            before, 128, 96, "blur")
        assert history.undo()
        assert ocr_layers.render_region(video, REGION) == before
        assert history.redo()
        save_path = tmp_path / "document.json"
        stored_doc = host._manual_editor_document.document_object
        with patch.object(editor_documents, "document_path", return_value=save_path), patch.object(
                editor_documents.video_store, "save_video"):
            stored = editor_documents.save(video, stored_doc)
        loaded = EditorDocument.model_validate_json(save_path.read_text(encoding="utf-8"))
        assert editor_documents.clip_by_id(loaded, clip_id).metadata["blur_strength"] == 165
        assert stored.model_dump() == loaded.model_dump()
        assert edit(100)
        assert ocr_layers.render_region(video, REGION) == before
        host._editor_track_locked = lambda *_: True
        assert not edit(150)


def test_move_mask_orders_preview_and_export_without_moving_ranges_or_primary():
    value = document()
    host, history = host_for(value)
    host._manual_visual_owner = lambda _, key: key == "source"
    blur = HaizFlowController.addOcrLayer(host, "blur", 200, live_blur=True)
    patch_id = HaizFlowController.addOcrLayer(host, "patch", 300)
    other_blur = HaizFlowController.addOcrLayer(host, "blur", 400, live_blur=True)
    assert HaizFlowController.updateOcrLayer(host, patch_id, REGION, "patch")
    move = lambda key, source, anchor: HaizFlowController.moveManualMaskLayer(
        host, value.video_id, key, source, anchor, True)
    assert not move("old", patch_id, blur)
    timing = [(clip.clip_id, clip.start_ms, clip.duration_ms) for clip in value.clips]
    assert move("source", patch_id, blur)
    video = SimpleNamespace(video_id=value.video_id, project_type="manual", remove_original_subtitles=False)
    with patch.object(editor_documents, "load", return_value=value):
        assert [row["clip_id"] for row in ocr_layers.layers(video, value)] == [
            other_blur, patch_id, blur, ocr_layers.PRIMARY_CLIP]
        baked = ocr_layers.render_region(video, include_live_blur=False)
        export = ocr_layers.render_region(video)
        assert [row["clip_id"] for row in baked["treatment_layers"]] == [blur, patch_id]
        assert [row["clip_id"] for row in export["treatment_layers"]] == [blur, patch_id, other_blur]
    assert [(clip.clip_id, clip.start_ms, clip.duration_ms) for clip in value.clips] == timing
    rendered = _ordered_subtitle_removal_prefix(export, 128, 96, "patch")
    assert "[live_blur_sample_0]" in rendered and "[live_blur_sample_2]" in rendered
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x96:rate=4:duration=1",
                    "-filter_complex", rendered + "[source_without_original]null[out]", "-map", "[out]",
                    "-threads", "1", "-f", "null", "-"], check=True, capture_output=True)
    assert history.undo()
    assert [row["clip_id"] for row in ocr_layers.layers(video, host._manual_editor_document.document_object)][:3] == [
        other_blur, blur, patch_id]

    assert move("source", ocr_layers.PRIMARY_TRACK, other_blur)
    moved = host._manual_editor_document.document_object
    assert [row.track_id for row in ocr_layers.stack(moved)] == [
        ocr_layers.PRIMARY_TRACK, other_blur, blur, patch_id]
    assert [(clip.clip_id, clip.start_ms, clip.duration_ms) for clip in moved.clips] == timing


def test_restore_primary_preserves_added_layers_and_keep_only_disables_primary():
    host, _ = host_for(document())
    extra = HaizFlowController.addOcrLayer(host)
    assert HaizFlowController.updateOcrLayer(host, extra, REGION, "patch")
    value = host._manual_editor_document.document_object
    video = SimpleNamespace(video_id=value.video_id, project_type="manual",
        remove_original_subtitles=True, original_subtitle_removal_mode="blur",
        original_subtitle_region_override=dict(REGION, x_percent=10))
    before = ocr_layers.layers(video, value, REGION)
    video.original_subtitle_region_override = {}
    after = ocr_layers.layers(video, value, REGION)
    assert next(layer for layer in after if layer["primary"])["region"] == REGION
    assert before[0] == after[0]
    video.remove_original_subtitles = False
    with patch.object(editor_documents, "load", return_value=value):
        payload = ocr_layers.render_region(video, REGION)
    assert [layer["clip_id"] for layer in payload["treatment_layers"]] == [extra]
    value.tracks[-1].visible = False
    with patch.object(editor_documents, "load", return_value=value):
        assert ocr_layers.render_region(video, REGION) is None


def test_retained_mask_preview_matches_export_and_only_covers_original_window(tmp_path, monkeypatch):
    value = document()
    monkeypatch.setattr(editor_documents, "load", lambda *_: value)
    video = SimpleNamespace(video_id=value.video_id, project_type="manual", manual_assembly_id="assembled",
        remove_original_subtitles=True, original_subtitle_removal_mode="patch",
        original_subtitle_region_override={},
        files={"assembly_prefix_ocr": {"start_ms": 1000, "end_ms": 3000, "region": REGION}})
    missing_detection = EditorPreviewController._ocr_region(tmp_path, "", legacy=False)
    assert missing_detection == {}
    preview = ocr_layers.render_region(video, missing_detection)
    assert preview == ocr_layers.render_region(video, None)
    assert preview == ocr_layers.render_region(video, {"confidence": 0})
    settings = dict(video_id=value.video_id, source_identity={"size": 1}, crop={},
        output_format="keep_ratio", remove_original_subtitles=True, removal_mode="patch",
        watermark_text="", watermark_scale_percent=100, preview_encoding="test", ocr_region={})
    assert EditorPreviewController._source_effects_key({**settings, "ocr_region": preview}) != (
        EditorPreviewController._source_effects_key(settings))

    for offset, masked in ((0, False), (1, True), (2, True), (3, False)):
        graph = _ordered_subtitle_removal_prefix(preview, 128, 96, "patch", offset)
        args = [_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                "color=black:s=128x96:r=1:d=1,drawbox=x=30:y=60:w=66:h=12:c=white:t=fill"]
        if graph:
            args += ["-filter_complex_threads", "1", "-filter_complex", graph + "[source_without_original]null[out]",
                     "-map", "[out]"]
        pcm = subprocess.run([*args, "-threads", "1", "-frames:v", "1", "-pix_fmt", "rgb24",
                              "-f", "rawvideo", "-"], check=True, capture_output=True, timeout=15).stdout
        frame = np.frombuffer(pcm, dtype=np.uint8).reshape(96, 128, 3)
        assert (int(frame[65, 60, 0]) < 100) == masked

    video.original_subtitle_region_override = dict(REGION, x_percent=12)
    scoped = ocr_layers.render_region(video, {})["treatment_layers"][0]
    assert (scoped["start_ms"], scoped["duration_ms"], scoped["region"]["x_percent"]) == (1000, 2000, 12)
    full = ocr_layers.render_region(video, REGION)["treatment_layers"][0]
    assert (full["start_ms"], full["duration_ms"]) == (0, 4000)
    video.remove_original_subtitles = False
    assert ocr_layers.render_region(video, {}) is None


def test_retained_mask_timeline_matches_preview_without_rewriting_document(tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication

    from haizflow.desktop.manual_editor_document_model import ManualEditorDocumentModel

    app = QCoreApplication.instance()
    if app is None:
        from PySide6.QtGui import QGuiApplication

        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
        app = QGuiApplication([])
    value = document()
    value.sequence.main_source_clips = [MainSourceClip(clip_id="original", asset_id="source", source_in_ms=0, frames=120)]
    video = SimpleNamespace(video_id=value.video_id, manual_assembly_id="current", remove_original_subtitles=True,
        original_subtitle_removal_mode="patch",
        files={"assembly_prefix_ocr": {"start_ms": 1000, "end_ms": 3000, "region": REGION}})
    monkeypatch.setattr(video_store, "get_video", lambda _: video)
    model = ManualEditorDocumentModel()
    try:
        model.set_document(value)
        assert [(clip["start_ms"], clip["duration_ms"]) for clip in model.clips] == [(1000, 2000)]
        assert [(layer["start_ms"], layer["duration_ms"]) for layer in model.ocrLayers] == [(1000, 2000)]
        model.selectClip(ocr_layers.PRIMARY_CLIP)
        assert (model.selectedClip["start_ms"], model.selectedClip["duration_ms"]) == (1000, 2000)
        assert (value.clips[0].start_ms, value.clips[0].duration_ms) == (0, 4000)
        fresh = tmp_path / "ocr.json"
        fresh.write_text(json.dumps(REGION), encoding="utf-8")
        video.files["ocr_region"] = str(fresh)
        model.ocrLayersChanged.emit()
        assert [(clip["start_ms"], clip["duration_ms"]) for clip in model.clips] == [(0, 4000)]
        assert (model.selectedClip["start_ms"], model.selectedClip["duration_ms"]) == (0, 4000)
        video.files.pop("ocr_region")
        model.ocrLayersChanged.emit()
        assert [(clip["start_ms"], clip["duration_ms"]) for clip in model.clips] == [(1000, 2000)]
    finally:
        model.close()
        app.processEvents()


def test_retained_mask_trim_and_move_follow_timeline_visible_edges():
    value = document()
    host, history = host_for(value)
    host._editor_video = lambda: SimpleNamespace(video_id=value.video_id, manual_assembly_id="current",
        files={"assembly_prefix_ocr": {"start_ms": 1000, "end_ms": 3000, "region": REGION}})
    clip_id = ocr_layers.PRIMARY_CLIP
    assert HaizFlowController.trimClip(host, clip_id, "left", 1500)
    clip = editor_documents.clip_by_id(value, clip_id)
    assert (clip.start_ms, clip.duration_ms) == (1500, 1500)
    assert HaizFlowController.trimClip(host, clip_id, "right", 2500)
    assert (clip.start_ms, clip.duration_ms) == (1500, 1000)
    assert HaizFlowController.moveClip(host, clip_id, 2700, ocr_layers.PRIMARY_TRACK)
    assert (clip.start_ms, clip.duration_ms) == (2000, 1000)
    assert not HaizFlowController.trimClip(host, clip_id, "right", 3700)
    assert HaizFlowController.setOcrLayerRange(host, clip_id, 1200, 2200)
    assert (clip.start_ms, clip.duration_ms) == (1200, 1000)
    assert history.undo()
    restored = editor_documents.clip_by_id(host._manual_editor_document.document_object, clip_id)
    assert (restored.start_ms, restored.duration_ms) == (2000, 1000)


def test_invalid_regions_and_methods_do_not_mutate_document():
    host, _ = host_for(document())
    clip_id = HaizFlowController.addOcrLayer(host)
    before = host._manual_editor_document.document_object.model_dump()
    assert not HaizFlowController.updateOcrLayer(host, clip_id, dict(REGION, width_percent=120), "blur")
    assert not HaizFlowController.updateOcrLayer(host, clip_id, REGION, "unknown")
    assert not HaizFlowController.updateOcrLayer(host, ocr_layers.PRIMARY_CLIP, REGION, "blur")
    assert not HaizFlowController.setOcrLayerRange(host, clip_id, 1000, 1020)
    assert host._manual_editor_document.document_object.model_dump() == before


@pytest.mark.parametrize("primary", [False, True])
def test_reapplying_a_moved_region_replaces_the_old_mask_and_cache_key(tmp_path, primary):
    host, _ = host_for(document())
    video = SimpleNamespace(video_id="layer-test", project_type="manual",
        remove_original_subtitles=primary, original_subtitle_removal_mode="blur",
        original_subtitle_region_override={})
    clip_id = ocr_layers.PRIMARY_CLIP if primary else HaizFlowController.addOcrLayer(host)
    old = dict(x_percent=10, y_percent=10, width_percent=30, height_percent=20)
    moved = dict(old, y_percent=65)
    payloads = []
    for region in [old, moved]:
        if primary:
            video.original_subtitle_region_override = region
        else:
            assert HaizFlowController.updateOcrLayer(host, clip_id, region, "blur")
        with patch.object(editor_documents, "load", return_value=host._manual_editor_document.document_object):
            payloads.append(ocr_layers.render_region(video, old))
    for payload, region in zip(payloads, [old, moved], strict=True):
        assert len(payload["treatment_layers"]) == 1
        assert payload["treatment_layers"][0]["clip_id"] == clip_id
        assert payload["treatment_layers"][0]["region"] == region
    settings = dict(video_id=video.video_id, source_identity={"size": 1}, crop={},
        output_format="keep_ratio", remove_original_subtitles=True, removal_mode="blur",
        watermark_text="", watermark_scale_percent=100, preview_encoding="test",
        ocr_region=payloads[0])
    old_key = EditorPreviewController._source_effects_key(settings)
    updated = dict(settings, ocr_region=payloads[1])
    assert EditorPreviewController._source_effects_key(updated) != old_key
    base = tmp_path / "base-old"
    base.mkdir()
    cached = base / "preview.mp4"
    cached.write_bytes(b"old masked preview")
    EditorPreviewController._write_completion_marker(base / "preview.complete.json", cached, 4,
        base_context={"effects": old_key, "source_start": 0, "duration": 4})
    assert EditorPreviewController._reusable_treated_base(tmp_path, updated, 0, 4) is None

    def frame(payload):
        prefix = _ordered_subtitle_removal_prefix(payload, 128, 96, "blur") if payload else ""
        command = [_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
            "testsrc2=size=128x96:rate=1:duration=1"]
        if prefix:
            command += ["-filter_complex", prefix + "[source_without_original]null[out]", "-map", "[out]"]
        command += ["-threads", "1", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
        output = subprocess.run(command, check=True, capture_output=True).stdout
        return np.frombuffer(output, np.uint8).reshape(96, 128, 3).astype(float)

    raw, first, second = frame(None), frame(payloads[0]), frame(payloads[1])
    assert np.abs(first[12:26, 16:48] - raw[12:26, 16:48]).mean() > 5
    assert np.abs(second[12:26, 16:48] - raw[12:26, 16:48]).mean() < .5
    assert np.abs(second[66:78, 16:48] - raw[66:78, 16:48]).mean() > 5


def test_queued_video_blocks_all_ocr_layer_edits():
    host, _ = host_for(document())
    clip_id = HaizFlowController.addOcrLayer(host)
    host._processing_queue.contains.return_value = True
    before = host._manual_editor_document.document_object.model_dump()
    assert not HaizFlowController.addOcrLayer(host)
    assert not HaizFlowController.updateOcrLayer(host, clip_id, REGION, "patch")
    assert not HaizFlowController.setOcrLayerRange(host, clip_id, 500, 1500)
    assert not HaizFlowController.moveClip(host, clip_id, 500)
    assert not HaizFlowController.trimClip(host, clip_id, "right", 1000)
    assert not HaizFlowController.removeClips(host, [clip_id])
    assert not HaizFlowController.setTrackState(host, clip_id, "visible", False)
    assert host._manual_editor_document.document_object.model_dump() == before


def test_trim_proxy_uses_sequence_time_for_treatment_windows():
    sequence = {"edit_decisions": [{"source_start_ms": 5000, "sequence_start_ms": 0}]}
    offset = ocr_layers.render_time_offset(sequence, 6)
    assert offset == 1
    payload = {"timeline_offset_seconds": offset, "treatment_layers": [
        {"region": REGION, "start_ms": 1500, "duration_ms": 2000, "mode": "blur"}]}
    prefix = _ordered_subtitle_removal_prefix(payload, 128, 96, "patch", 6)
    assert "gte(t,0.500000)*lt(t,2.500000)" in prefix
    assert "gblur=" in prefix


@pytest.mark.parametrize(("live", "moving"), [(False, False), (True, False), (True, True)])
def test_mixed_timed_treatments_render_real_frames_without_duplicate_filter_labels(live, moving):
    payload = {"treatment_layers": [
        {"region": dict(REGION, y_percent=20), "start_ms": 1000, "duration_ms": 500, "mode": "patch"},
        {"region": REGION, "start_ms": 500, "duration_ms": 500, "mode": "blur", "live_blur": live}]}
    if moving:
        payload["treatment_layers"][1]["motion_points"] = [
            {"time_ms": 0, "x_percent": REGION["x_percent"], "y_percent": REGION["y_percent"]},
            {"time_ms": 450, "x_percent": REGION["x_percent"] + 3, "y_percent": REGION["y_percent"]},
        ]

    def frames(prefix):
        command = [_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                   "testsrc2=size=128x96:rate=4:duration=2"]
        if prefix:
            command += ["-filter_complex", prefix + "[source_without_original]drawbox=x=46:y=62:w=22:h=4:color=white:t=fill:enable='gte(t,0.5)*lt(t,1)'[out]", "-map", "[out]"]
        command += ["-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
        result = subprocess.run(command, check=True, capture_output=True)
        return np.frombuffer(result.stdout, dtype=np.uint8).reshape((-1, 96, 128, 3)).astype(float)

    original = frames("")
    payload["treatment_layers"][1]["blur_strength"] = 175
    result = frames(_ordered_subtitle_removal_prefix(payload, 128, 96, "blur"))
    payload["treatment_layers"][1]["blur_strength"] = 10
    light_blur = frames(_ordered_subtitle_removal_prefix(payload, 128, 96, "blur"))
    assert result.shape == original.shape == (8, 96, 128, 3)
    difference = np.abs(result - original)
    assert difference[[0, 1, 6, 7]].mean() < 0.5
    assert difference[2:4, 60:70, 30:90].mean() > 5
    assert difference[4:6, 25:35, 30:90].mean() > 5
    assert result[2:4, 62:66, 46:68].mean() > 245  # New foreground graphics stay sharp.
    assert np.abs(result[2:4, 68:75, 30:90] - light_blur[2:4, 68:75, 30:90]).mean() > 5


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_similarity_only_is_a_review_warning_not_a_failed_video(tmp_path, mode):
    source = tmp_path / "source.json"
    output = tmp_path / "translated.json"
    source.write_text(json.dumps([
        {"start": 0, "end": 1, "text": "The farmer gathered grass"},
        {"start": 1, "end": 2, "text": "The cattle waited nearby"}]), encoding="utf-8")
    answer = "Người nông dân gom cỏ"
    with patch.object(translation, "_translate_with_hymt2_worker", return_value=[answer, answer]) as worker, patch.object(translation, "log_to_video"):
        result = translation.translate_segments(str(source), str(output), "fixture", validation_mode=mode)
    assert worker.call_count == 3
    assert result[1]["translation_warnings"] == ["review_translation"]
    assert result[1]["text"] == answer
    assert "translation_warnings" not in result[0]
    assert json.loads(output.read_text(encoding="utf-8")) == result


@pytest.mark.parametrize("broken", ["Xin\ufffd chào", "Xin\ud800 chào", "\x00", ""])
def test_manual_keeps_editable_result_with_warning_for_invalid_text(tmp_path, broken):
    source, output = tmp_path / "source.json", tmp_path / "translated.json"
    source.write_text('[{"start":0,"end":1,"text":"Hello friend"}]', encoding="utf-8")
    with patch.object(translation, "_translate_with_hymt2_worker", return_value=[broken]), patch.object(translation, "log_to_video"):
        result = translation.translate_segments(str(source), str(output), "fixture", validation_mode="manual")
    assert result[0]["text"] and result[0]["translation_warnings"] == ["invalid_text"]
    assert "\ufffd" not in result[0]["text"] and "\ud800" not in result[0]["text"]
    assert result[0]["translation_warning_text"] == result[0]["text"]
    assert json.loads(output.read_text(encoding="utf-8")) == result


def test_auto_blocks_corrupt_text_without_overwriting_previous_output(tmp_path):
    source, output = tmp_path / "source.json", tmp_path / "translated.json"
    source.write_text('[{"start":0,"end":1,"text":"Hello friend"}]', encoding="utf-8")
    output.write_text("previous result", encoding="utf-8")
    with patch.object(translation, "_translate_with_hymt2_worker", return_value=["Xin\ufffd chào"]), patch.object(translation, "log_to_video"):
        with pytest.raises(RuntimeError, match="ký tự lỗi"):
            translation.translate_segments(str(source), str(output), "fixture")
    assert output.read_text(encoding="utf-8") == "previous result"


def test_ocr_layer_order_cannot_be_changed_by_visual_track_commands():
    from pathlib import Path

    directory = Path(__file__).resolve().parents[1] / "src/haizflow/desktop/qml"
    for filename in ("OcrLayerList.qml", "SubtitleTimeline.qml", "TrackHeader.qml", "ManualWorkspace.qml"):
        text = (directory / filename).read_text(encoding="utf-8")
        assert "moveOcrLayer" not in text
    assert not hasattr(HaizFlowController, "moveOcrLayer")
    value = document()
    host, _ = host_for(value)
    other_mask = HaizFlowController.addOcrLayer(host)
    host._manual_visual_owner = lambda *_: True
    snapshot = value.model_dump()
    assert not HaizFlowController.moveManualVisualTrack(
        host, value.video_id, "source", other_mask, ocr_layers.PRIMARY_TRACK, True)
    assert value.model_dump() == snapshot


def test_new_layer_is_a_draft_until_apply_and_does_not_change_render_request():
    value = document()
    video = SimpleNamespace(video_id=value.video_id, project_type="manual", remove_original_subtitles=True,
                            original_subtitle_removal_mode="blur", original_subtitle_region_override={})
    host, _ = host_for(value)
    with patch.object(editor_documents, "load", return_value=value):
        before = ocr_layers.render_region(video, REGION)
        clip_id = HaizFlowController.addOcrLayer(host)
        assert ocr_layers.render_region(video, REGION) == before
        row = next(layer for layer in ocr_layers.layers(video, value, REGION) if layer["clip_id"] == clip_id)
        assert row["pending"] and not row["enabled"]
        assert HaizFlowController.updateOcrLayer(host, clip_id, row["region"], row["mode"])
        assert ocr_layers.render_region(video, REGION) != before
        row = next(layer for layer in ocr_layers.layers(video, value, REGION) if layer["clip_id"] == clip_id)
        assert not row["pending"] and row["enabled"]


def test_layer_timing_cannot_extend_sequence_or_shift_audio_clock():
    value = document()
    host, _ = host_for(value)
    clip_id = HaizFlowController.addOcrLayer(host)
    assert HaizFlowController.setOcrLayerRange(host, clip_id, 500, 1500)
    assert not HaizFlowController.setOcrLayerRange(host, clip_id, 500, 5000)
    assert HaizFlowController.moveClip(host, clip_id, 3500)
    clip = editor_documents.clip_by_id(value, clip_id)
    assert (clip.start_ms, clip.duration_ms) == (3000, 1000)
    assert HaizFlowController.trimClip(host, clip_id, "left", 1000)
    assert clip.start_ms == 1000
    assert not HaizFlowController.trimClip(host, clip_id, "right", 6000)
    assert value.sequence.duration_ms == 4000


def test_primary_region_migration_is_idempotent_and_repairs_missing_clip():
    value = document()
    assert not ocr_layers.ensure_primary(value)
    value.clips = []
    assert ocr_layers.ensure_primary(value)
    assert len(value.tracks) == len(value.clips) == 1
    assert not ocr_layers.ensure_primary(value)
