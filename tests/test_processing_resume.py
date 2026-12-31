from types import SimpleNamespace
from queue import Queue
from unittest.mock import Mock, patch

import pytest

from haizflow.desktop.processing_lifecycle_controller import ProcessingLifecycleController
from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.desktop.project_commands_controller import ProjectCommandsController
from haizflow.schemas.video import VideoConfig
from haizflow.services.processing_resume import can_resume, configuration_snapshot


def fixture():
    video = SimpleNamespace(**VideoConfig(project_type="manual").model_dump(), video_id="fixture",
                            status="paused", manual_target_tool="translation", files={})
    video.processing_configuration = configuration_snapshot(video, "cpu")
    host = SimpleNamespace(_selected_video_id="fixture", _settings_language="vi",
                           _settings_processing_device="cpu", appAlertRequested=Mock())
    return host, video


@pytest.mark.parametrize("field,value", [("translation_model", "full"), ("target_language", "en"),
                                        ("speech_recognition_model", "small-gpu"), ("enable_audio_separation", False)])
def test_changed_processing_setting_blocks_resume(field, value):
    host, video = fixture()
    setattr(video, field, value)
    assert not can_resume(host, video)
    assert host.appAlertRequested.emit.call_args.args[2] == "warning"


def test_device_change_and_unsaved_draft_block_resume_but_restoring_settings_allows_it():
    host, video = fixture()
    assert can_resume(host, video)
    host._settings_processing_device = "gpu"
    assert not can_resume(host, video)
    host._settings_processing_device = "cpu"
    host._build_config = lambda: VideoConfig(project_type="manual", target_language="en")
    assert not can_resume(host, video)
    host._build_config = lambda: VideoConfig(project_type="manual")
    assert can_resume(host, video)


def test_identity_and_unrelated_manual_settings_do_not_block_translation():
    host, video = fixture()
    video.project_name = "Renamed"
    video.watermark_text = "Another watermark"
    video.tts_voice = "omnivoice:male"
    assert can_resume(host, video)


def test_scoped_voice_resume_requires_the_same_sentence_selection():
    host, video = fixture()
    video.manual_target_tool = "voice"
    video.files["manual_voice_selection"] = ["a", "c"]
    video.files["manual_voice_overrides"] = {"a": {"generation": "first"}}
    video.processing_configuration = configuration_snapshot(video, "cpu")
    assert can_resume(host, video)
    video.files["manual_voice_selection"] = ["b"]
    assert not can_resume(host, video)
    video.files["manual_voice_selection"] = ["a", "c"]
    assert can_resume(host, video)


def test_legacy_pause_without_snapshot_is_not_silently_resumed():
    host, video = fixture()
    video.processing_configuration = {}
    assert not can_resume(host, video)
    assert "Tác vụ cũ" in host.appAlertRequested.emit.call_args.args[1]


def test_direct_enqueue_cannot_bypass_resume_guard():
    host, video = fixture()
    video.target_language = "en"
    host._processing_queue = SimpleNamespace(contains=lambda _: False, enqueue=Mock())
    with patch("haizflow.desktop.processing_lifecycle_controller.video_store.get_video", return_value=video):
        assert not ProcessingLifecycleController(host).enqueue_video("fixture")
    host._processing_queue.enqueue.assert_not_called()


def test_batch_resume_is_atomic_when_one_videos_settings_changed():
    host, video = fixture()
    video.target_language = "en"
    other = SimpleNamespace(video_id="new", status="pending")
    host._batch_video_ids = [video.video_id, other.video_id]
    host._processing_queue = SimpleNamespace(contains=lambda _: False)
    host._enqueue_videos = Mock()
    with patch("haizflow.desktop.project_commands_controller.video_store.get_video", side_effect=lambda key: video if key == video.video_id else other):
        ProjectCommandsController(host).resume_batch()
    host._enqueue_videos.assert_not_called()


@pytest.mark.parametrize("legacy_error", [False, True])
def test_batch_resume_uses_current_overrides_and_revalidates_checkpoint_signatures(monkeypatch, legacy_error):
    from haizflow.services import project_store, video_store

    host, video = fixture()
    video.project_type = "batch"
    video.manual_target_tool = ""
    video.processing_configuration = configuration_snapshot(video, "cpu")
    video.resume_step = "" if legacy_error else "creating_subtitle"
    if legacy_error:
        video.status = "failed"
        video.translation_model = "gemini-3.5-flash-lite"
        video.error = "Gemini 3.5 Flash-Lite: dịch vụ Google tạm thời không khả dụng (HTTP 503)."
        monkeypatch.setattr("haizflow.services.gemini_translation.key_configured", lambda: True)
    video.original_video_volume = 42
    video.checkpoints = {"recognition": "cached", "translation": "cached"}
    host._processing_queue = SimpleNamespace(contains=lambda _: False, enqueue=Mock(return_value=True),
                                             pending_ids=lambda: [])
    host._log_queue = Queue()
    host.processingChanged = Mock()
    host.selectedVideoChanged = Mock()
    update = Mock()
    monkeypatch.setattr(video_store, "get_video", lambda key: video)
    monkeypatch.setattr(video_store, "update_video", update)
    monkeypatch.setattr(video_store, "log_to_video", Mock())
    monkeypatch.setattr(project_store, "touch_project_by_key", Mock())
    assert ProcessingLifecycleController(host).enqueue_video(video.video_id)
    assert update.call_args.kwargs["resume_step"] == "reuse_unchanged"
    assert update.call_args.kwargs["processing_configuration"]["settings"]["original_video_volume"] == 42
    assert video.checkpoints == {"recognition": "cached", "translation": "cached"}
    host.appAlertRequested.emit.assert_not_called()


def test_batch_resume_confirmation_cannot_affect_another_project(monkeypatch):
    from haizflow.desktop.localization import QMessageBox
    from haizflow.services import video_store

    host, video = fixture()
    video.project_type, video.project_key = "batch", "owned"
    host._selected_project_key = "owned"
    host._batch_video_ids = [video.video_id]
    host._enqueue_videos = Mock(return_value=1)
    host._processing_queue = SimpleNamespace(contains=lambda _: False)
    host.batchChanged = Mock()
    host.isBatchRunning = False
    commands = ProjectCommandsController(host)
    monkeypatch.setattr(video_store, "get_video", lambda _: video)
    monkeypatch.setattr(commands, "_resources_ready_for_videos", Mock(return_value=True))

    def navigated(*_args):
        host._selected_project_key = "other"
        return QMessageBox.StandardButton.Yes

    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as prompt:
        commands.resume_batch(confirm=True)
        assert prompt.call_args.args[1] == "Tiếp tục xử lý hàng loạt?"
    with patch.object(QMessageBox, "question", side_effect=navigated):
        commands.resume_batch(confirm=True)
    host._enqueue_videos.assert_not_called()
    host._selected_project_key = "owned"
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
        commands.resume_batch(confirm=True)
    host._enqueue_videos.assert_called_once_with([video.video_id])


def test_resume_selected_members_never_adds_others_or_edited_completed_videos(monkeypatch):
    from haizflow.desktop.localization import QMessageBox
    from haizflow.services import video_store
    from haizflow.services.batch_feedback import BATCH_UPDATE_STEP, BATCH_WAITING_PAUSE, results

    host, video = fixture()
    video.project_type, video.project_key = "batch", "owned"
    video.step = "paused"
    video.resume_step = "translating"
    video.original_filename = "paused.mp4"
    video.error = ""
    waiting = dict(project_type="batch", project_key="owned", original_filename="sample.mp4", status="paused",
                   step="paused", error="", step_detail=BATCH_WAITING_PAUSE)
    other = SimpleNamespace(video_id="waiting", **waiting)
    old = SimpleNamespace(video_id="old", **{**waiting, "status": "pending", "step": BATCH_UPDATE_STEP})
    new = SimpleNamespace(video_id="new", **{**waiting, "status": "pending", "step": "pending"})
    group = {item.video_id: item for item in (video, other, old, new)}
    host._selected_project_key = "owned"
    host._batch_video_ids = list(group)
    host._processing_queue = SimpleNamespace(contains=lambda _: False)
    host.isBatchRunning = False
    host.batchChanged = Mock()
    host._enqueue_videos = Mock(return_value=1)
    commands = ProjectCommandsController(host)
    monkeypatch.setattr(video_store, "get_video", group.get)
    monkeypatch.setattr(video_store, "log_to_video", Mock())
    monkeypatch.setattr(commands, "_resources_ready_for_videos", Mock(return_value=True))
    counts = results(list(group.values()), jobs=[{"videoId": old.video_id, "status": "done"}])
    assert counts["actions"] == {"resume": [video.video_id, other.video_id], "new": ["new"],
                                  "update": ["old"], "retry": []}
    assert counts["rows"][1]["pausePoint"] == "waiting"
    assert counts["rows"][2]["status"] == "pending"
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
            patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok):
        assert not commands.resume_batch(confirm=True, video_ids=[video.video_id, old.video_id])
        assert commands.resume_batch(confirm=True, video_ids=[video.video_id])
    host._enqueue_videos.assert_called_once_with([video.video_id])


def test_input_changes_block_resume(tmp_path):
    host, video = fixture()
    source = tmp_path / "video.mp4"
    source.write_bytes(b"initial input")
    video.files["video_input"] = str(source)
    video.processing_configuration = configuration_snapshot(video, "cpu")
    source.write_bytes(b"a different source")
    assert not can_resume(host, video)


def test_manual_restart_confirmation_cannot_discard_progress_on_rejection():
    host, video = fixture()
    host._selected_video = lambda: video
    host._processing_queue = SimpleNamespace(contains=lambda _: False)
    host.runManualTool = Mock(return_value=True)
    from haizflow.desktop.localization import QMessageBox

    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
        assert not HaizFlowController.restartManualTool(host, "translation")
    host.runManualTool.assert_not_called()
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
        assert HaizFlowController.restartManualTool(host, "translation")
    host.runManualTool.assert_called_once_with("translation")


def test_explicit_restart_invalidates_an_unfinished_branch_without_deleting_outputs():
    from haizflow.pipeline import manual_tools

    _, video = fixture()
    video.manual_tool_generations = {"voice": 2}
    video.active_artifacts = {"subtitle_document": "kept"}
    with (
        patch.object(manual_tools.video_store, "get_video", return_value=video),
        patch.object(manual_tools.video_store, "update_video") as update,
        patch.object(manual_tools.video_store, "log_to_video"),
        patch.object(manual_tools, "_requested_artifact", side_effect=AssertionError("No final artifact required")),
    ):
        assert manual_tools.prepare_manual_rerun("fixture", "voice", force=True)
    assert update.call_args.kwargs == {"manual_tool_generations": {"voice": 3}}
    assert video.active_artifacts == {"subtitle_document": "kept"}
