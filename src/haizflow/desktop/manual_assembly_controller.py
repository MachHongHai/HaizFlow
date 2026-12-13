"""Extract one source's audio without replacing its video or analysis input."""

import logging
import threading
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QObject, Qt, QThreadPool, Signal, Slot

from haizflow.services import primary_audio, video_store
from haizflow.services.media_library import ImportCancelled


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

    def submit(self, video_id, source_key, clip_id):
        host = self.host
        document = host._manual_editor_document.document_object
        if (self.closed or self.video_id or not clip_id
                or not host._manual_visual_owner(video_id, source_key)
                or not document or document.video_id != video_id or document.sequence.main_source_clips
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
        asset_id = f"audio-{uuid4().hex}"

        def prepare():
            asset, error = None, ""
            try:
                asset = primary_audio.extract(video, snapshot, clip_id, asset_id, cancel)
            except primary_audio.DetachUnavailable:
                error = "primary_audio_unavailable"
            except ImportCancelled:
                cancel.set()
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                if not cancel.is_set():
                    logging.getLogger(__name__).warning("Could not extract source audio: %s", exc)
                    error = "audio_extract_failed"
            if self.closed:
                self._discard(asset)
            else:
                self.prepared.emit((video_id, source_key, snapshot.revision, clip_id, asset, error, cancel))

        QThreadPool.globalInstance().start(prepare)
        return True

    @staticmethod
    def _discard(asset):
        if asset is not None:
            try:
                Path(asset.path).unlink(missing_ok=True)
            except OSError:
                pass

    def cancel_if_switched(self):
        if self.cancel is not None and self.host.selectedVideoId != self.video_id:
            self.cancel.set()

    @Slot(object)
    def _finish(self, result):
        video_id, source_key, revision, clip_id, asset, error, cancel = result
        host = self.host
        committed = False
        try:
            if (asset is not None and not self.closed and not cancel.is_set()
                    and host._manual_visual_owner(video_id, source_key)
                    and not host._manual_subtitles.has_unpublished_save()):
                def detach(document):
                    if document.revision == revision and not document.sequence.main_source_clips:
                        primary_audio.apply(document, clip_id, asset)

                committed = host._apply_editor_mutation("detach_main_audio", detach, allow_assembly_owner=True)
        except (OSError, RuntimeError, ValueError) as exc:
            logging.getLogger(__name__).warning("Could not save source audio: %s", exc)
            error = "audio_extract_failed"
        finally:
            if not committed:
                self._discard(asset)
            self.cancel, self.video_id, self.project_key = None, "", ""
            if not self.closed:
                host.manualAssemblyChanged.emit()
                if not committed and not cancel.is_set() and host.selectedVideoId == video_id:
                    host.manualAssemblyFailed.emit(error or "stale")

    def close(self):
        self.closed = True
        if self.cancel is not None:
            self.cancel.set()
