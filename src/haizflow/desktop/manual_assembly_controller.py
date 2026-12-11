"""Serialize desktop edits to the primary track and publish only complete revisions."""

import logging
import threading
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QObject, Qt, QThreadPool, Signal, Slot

from haizflow.services import manual_assembly, video_store


class ManualAssemblyController(QObject):
    prepared = Signal(object)

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.video_id = ""
        self.project_key = ""
        self.cancel = None
        self.closed = False
        self.prepared.connect(self._finish, Qt.ConnectionType.QueuedConnection)

    def submit(self, video_id, source_key, command, clip_id, value, input_path):
        host = self.host
        video = host._manual_visual_owner(video_id, source_key)
        document = host._manual_editor_document.document_object
        imported = command in {"append", "insert"}
        if (self.closed or self.video_id or not video or not document or document.video_id != video_id
                or not (input_path if imported else document.sequence.main_source_clips)
                or host._manual_subtitles.has_unpublished_save() or host.manualMediaImportBusy):
            return False
        video = video_store.get_video(video_id)
        if not video or host._video_source_key(video) != source_key or video.editor_document_revision != document.revision:
            return False
        cancel = threading.Event()
        self.cancel, self.video_id = cancel, video_id
        self.project_key = str(host.projectKey)
        host.manualAssemblyChanged.emit()
        snapshot = document.model_copy(deep=True)
        revision = uuid4().hex
        folder = Path(video_store.get_video_dir(video_id)) / "editor" / "assemblies" / revision

        def prepare():
            imported_asset = None
            candidate = None
            error = ""
            try:
                if not snapshot.sequence.main_source_clips:
                    manual_assembly.initialize(snapshot, manual_assembly.source_asset(video, cancel))
                if imported:
                    imported_asset = manual_assembly.import_asset(video_id, input_path, cancel)
                if manual_assembly.edit(snapshot, command, clip_id=clip_id, value=value, asset=imported_asset):
                    candidate = manual_assembly.prepare_revision(video, snapshot, revision, cancel)
                else:
                    error = "invalid_edit"
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                if not cancel.is_set():
                    logging.getLogger(__name__).warning("Primary track: %s", exc)
                    error = "assembly_failed"
            result = (video, source_key, candidate, folder, imported_asset, error, cancel.is_set())
            if cancel.is_set():
                self._discard(folder, imported_asset)
            if not self.closed:
                self.prepared.emit(result)

        QThreadPool.globalInstance().start(prepare)
        return True

    @staticmethod
    def _discard(folder, asset):
        # These are unique staging targets owned by this one request.
        for path in (folder / "handwritten.json", folder / "document.json", folder / "previous.json",
                     folder / "previous-subtitles.srt", folder / "source-bed.flac",
                     folder / "source.mp4", folder / "source.part.mp4", Path(asset.path) if asset else None):
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        try:
            folder.rmdir()
        except OSError:
            pass

    def _activate(self, current, target, expected_revision=None):
        return video_store.activate_manual_assembly(current.video_id, current.manual_assembly_id,
            int((current.manual_tool_generations or {}).get("source", 0)), expected_revision, target)

    def cancel_if_switched(self):
        if self.cancel is not None and self.host.selectedVideoId != self.video_id:
            self.cancel.set()

    def _refresh(self, video):
        host = self.host
        host._manual_voice_refresh_pending = False
        host._manual_voice_refresh_enabled = False
        host._manual_voice_refresh_timer.stop()
        host._manual_subtitles.reset_source(video.video_id)
        host._manual_editor_warm_identity = None
        host.releaseEditorPreview()
        host._selected_video_snapshot = video
        host.selectedVideoChanged.emit()
        host.loadManualSubtitles()
        host.manualToolStateChanged.emit("")

    def _history_switch(self, video_id, states, direction):
        host = self.host
        current = host._editor_video()
        if (self.video_id or not current or current.video_id != video_id or host.videoExportBusy
                or host._processing_queue.contains(video_id) or host._manual_subtitles.has_unpublished_save()):
            return False
        other = 1 - direction
        if current.manual_assembly_id != states[other]["manual_assembly_id"]:
            return False
        try:
            activated = self._activate(current, states[direction])
        except (OSError, ValueError):
            return False
        if activated is None:
            return False
        states[other], video = activated
        self._refresh(video)
        return True

    @Slot(object)
    def _finish(self, result):
        before, source_key, candidate, folder, asset, error, cancelled = result
        host = self.host
        activated = None
        cancelled = cancelled or bool(self.cancel and self.cancel.is_set())
        try:
            if (not self.closed and not cancelled and candidate is not None
                    and host._manual_visual_owner(before.video_id, source_key)
                    and not host._manual_subtitles.has_unpublished_save()):
                activated = self._activate(before, candidate, before.editor_document_revision)
                if activated:
                    old, video = activated
                    states = [old, manual_assembly.source_snapshot(video)]
                    self._refresh(video)
                    host._manual_edit_history.record("manual_assembly",
                        lambda: self._history_switch(video.video_id, states, 0),
                        lambda: self._history_switch(video.video_id, states, 1),
                        context_id=f"video:{video.video_id}")
                else:
                    error = "stale"
        except (OSError, RuntimeError, ValueError) as exc:
            logging.getLogger(__name__).warning("Could not publish primary track: %s", exc)
            error = "assembly_failed"
        finally:
            if activated is None:
                self._discard(folder, asset)
            self.cancel, self.video_id, self.project_key = None, "", ""
            if not self.closed:
                host.manualAssemblyChanged.emit()
                if activated is None and not cancelled and host.selectedVideoId == before.video_id:
                    host.manualAssemblyFailed.emit(error or "stale")

    def close(self):
        self.closed = True
        if self.cancel is not None:
            self.cancel.set()
