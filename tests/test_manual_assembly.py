import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


from haizflow.schemas.editor import EditorAsset, MainSourceClip
from haizflow.schemas.video import VideoConfig
from haizflow.services import editor_documents, video_store
from haizflow.utils.ffmpeg import _binary


def run_ffmpeg(*args):
    return subprocess.run([_binary("ffmpeg"), "-v", "error", "-y", *map(str, args)],
                          check=True, capture_output=True, timeout=25).stdout


def test_single_source_desktop_detach_undo_redo_without_assembly(tmp_path, monkeypatch):
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest

    from haizflow.desktop.manual_assembly_controller import ManualAssemblyController
    from haizflow.desktop.manual_edit_history import AppEditHistory
    from haizflow.desktop.qml_controller import HaizFlowController
    from haizflow.services import primary_audio

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication([])
    monkeypatch.setattr(video_store, "_project_video_dir", lambda *_: str(tmp_path))
    monkeypatch.setattr(video_store, "get_video_dir", lambda *_: str(tmp_path))
    video_id = "legacy-detach"
    video = video_store.create_video(video_id, "Original.mp4", VideoConfig(project_type="manual",
        enable_audio_separation=False, remove_original_subtitles=False))
    input_path = Path(video.files["video_input"])
    run_ffmpeg("-f", "lavfi", "-i", "color=red:s=64x64:r=25:d=1", "-f", "lavfi", "-i",
               "sine=f=600:r=48000:d=1", "-c:v", "libx264", "-c:a", "aac", input_path)
    document = editor_documents.ensure(video)

    class Host(QObject):
        manualAssemblyChanged = Signal()
        manualAssemblyFailed = Signal(str)
        selectedVideoId = video_id
        projectKey = "test"
        manualMediaImportBusy = False
        _selected_video_id = video_id
        _video_source_key = staticmethod(HaizFlowController._video_source_key)
        _apply_editor_mutation = HaizFlowController._apply_editor_mutation
        _set_editor_document_payload = HaizFlowController._set_editor_document_payload

        def _editor_video(self):
            return video_store.get_video(video_id)

        def _manual_visual_owner(self, owner, source):
            latest = self._editor_video()
            return latest if owner == video_id and self._video_source_key(latest) == source else None

        def _sync_subtitle_model_from_editor_document(self, _document):
            pass

    host = Host()
    host._manual_editor_document = SimpleNamespace(document_object=document, video_id=video_id)
    host._manual_editor_document.set_document = lambda value: setattr(host._manual_editor_document, "document_object", value)
    host._manual_subtitles = SimpleNamespace(has_unpublished_save=lambda: False)
    host._manual_edit_history = AppEditHistory()
    host._manual_edit_history.select_video(video_id)
    worker = host._main_assembly = ManualAssemblyController(host)
    failures = []
    host.manualAssemblyFailed.connect(failures.append)
    try:
        before_bytes = input_path.read_bytes()
        clip_id = next(clip.clip_id for clip in document.clips if clip.track_id == "source-video")
        key = host._video_source_key(host._editor_video())
        assert worker.submit(video_id, key, clip_id)
        deadline = time.monotonic() + 15
        while worker.video_id and time.monotonic() < deadline:
            app.processEvents()
            QTest.qWait(10)
        assert not worker.video_id and not failures
        published = editor_documents.load(video_id)
        assert not published.sequence.main_source_clips and not host._editor_video().manual_assembly_id
        assert primary_audio.mute_windows(published) == ((0, 1000),)
        assert input_path.read_bytes() == before_bytes
        assert host._manual_edit_history.undo()
        assert not primary_audio.mute_windows(editor_documents.load(video_id))
        assert host._manual_edit_history.redo()
        assert primary_audio.mute_windows(editor_documents.load(video_id)) == ((0, 1000),)
    finally:
        worker.close()


def test_saved_assembly_uses_baked_video_without_original_shots(tmp_path, monkeypatch):
    """A revision saved by the old editor opens and exports as one video."""
    from haizflow.desktop.manual_editor_document_model import ManualEditorDocumentModel
    from haizflow.pipeline import manual_tools, render
    from haizflow.pipeline.sequence_compiler import export_preflight
    from haizflow.services import primary_audio

    monkeypatch.setattr(video_store, "_project_video_dir", lambda *_: str(tmp_path))
    monkeypatch.setattr(video_store, "get_video_dir", lambda *_: str(tmp_path))
    monkeypatch.setattr(render, "preferred_video_encoder", lambda *_: (
        "libx264", ["-preset", "ultrafast", "-pix_fmt", "yuv420p"]))
    video_id = "saved-assembly"
    config = VideoConfig(project_type="manual", mode="review", enable_audio_separation=False,
                         remove_original_subtitles=False)
    video_store.create_video(video_id, "Legacy.mp4", config)
    revision = "a" * 32
    folder = tmp_path / "editor" / "assemblies" / revision
    folder.mkdir(parents=True)
    baked = folder / "source.mp4"
    run_ffmpeg("-f", "lavfi", "-i", "color=red:s=96x64:r=30:d=2",
               "-f", "lavfi", "-i", "sine=f=500:r=48000:d=2", "-c:v", "libx264", "-c:a", "aac", baked)
    video_store.update_video(video_id, manual_assembly_id=revision, files={"video_input": str(baked)},
                             video_width=96, video_height=64)
    video = video_store.get_video(video_id)
    document = editor_documents.build_legacy_document(video)
    document.sequence.main_source_clips = [
        MainSourceClip(clip_id="old-first", asset_id="old-a", source_in_ms=0, frames=30, audio_detached=True),
        MainSourceClip(clip_id="old-second", asset_id="old-b", source_in_ms=0, frames=30),
    ]
    document.assets.extend([
        EditorAsset(asset_id=key, kind="video", path=str(tmp_path / f"{key}.mp4"), duration_ms=1000)
        for key in ("old-a", "old-b")
    ])
    editor_documents.save(video, document)
    video = video_store.get_video(video_id)
    model = ManualEditorDocumentModel()
    reopened = editor_documents.ensure(video)
    model.set_document(reopened)
    assert model.hasLegacyAssembly
    assert [clip["clip_id"] for clip in model.clips if clip["track_id"] == "source-video"] == ["source-1"]
    assert primary_audio.mute_windows(reopened) == ((0, 1000),)
    assert export_preflight(reopened, str(baked), str(tmp_path / "out.mp4"))["canExport"]

    reporter = Mock()
    source_bytes = baked.read_bytes()
    manual_tools._run_export(video, reporter)
    updated = video_store.get_video(video_id)
    assert Path(updated.files["final_video"]).is_file()
    assert baked.read_bytes() == source_bytes
    assert editor_documents.load(video_id).sequence.main_source_clips == reopened.sequence.main_source_clips
