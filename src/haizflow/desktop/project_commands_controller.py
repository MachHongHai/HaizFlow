"""Mutating project, batch, and video commands behind the QML facade."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from queue import Empty, Queue

from haizflow.core.hardware import runtime_profile
from haizflow.desktop.localization import QFileDialog, QMessageBox, native_media_dialog_directory
from haizflow.pipeline.process_registry import cancel_video, pause_video
from haizflow.schemas.video import SubtitleStyle
from haizflow.services import project_store, video_store
from haizflow.services.batch_feedback import BATCH_UPDATE_STEP, BATCH_WAITING_PAUSE
from haizflow.services.desktop_videos import create_desktop_video, set_desktop_background_music


def _subtitle_style_items(video) -> tuple[tuple[str, object], ...]:
    style = getattr(video, "subtitle_style", None) or SubtitleStyle()
    values = style.model_dump() if hasattr(style, "model_dump") else style.dict()
    return tuple(values.items()) + (("manual", bool(getattr(video, "subtitle_layout_override", False))),)


def _batch_values_for_device(values: dict, device: str, *, total_vram_bytes: int | None = None) -> dict:
    from haizflow.core.model_choices import models_for_device

    compatible = models_for_device(device, recognition=values["speechRecognitionModel"],
                                   translation=values["translationModel"], voice=values["ttsProvider"],
                                   total_vram_bytes=total_vram_bytes)
    return {**values, "speechRecognitionModel": compatible["speech_recognition_model"],
            "translationModel": compatible["translation_model"], "ttsProvider": compatible["tts_provider"]}


def _validated_review_segments(payload: str) -> list[dict]:
    segments = json.loads(payload)
    if not isinstance(segments, list) or not segments:
        raise ValueError("The review must contain at least one translated segment.")
    for index, item in enumerate(segments, 1):
        if not isinstance(item, dict) or not str(item.get("text", "")).strip():
            raise ValueError(f"Translation segment {index} must contain text.")
        try:
            start = float(item["start"])
            end = float(item["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Translation segment {index} has invalid timestamps.") from exc
        if start < 0 or end <= start:
            raise ValueError(f"Translation segment {index} has an invalid time range.")
    return segments


def _write_json_atomic(path: str, payload) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    handle, temporary_path = tempfile.mkstemp(prefix=".haizflow-review-", suffix=".json.tmp", dir=directory)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_path, path)
    except Exception:
        try:
            os.remove(temporary_path)
        except FileNotFoundError:
            pass
        raise


class ProjectCommandsController:
    def _stop_project_processing(self, videos: list) -> bool:
        queue = self._host._processing_queue
        video_ids = {video.video_id for video in videos}
        if not video_ids:
            return True
        exports = getattr(self._host, "_video_exports", None)
        if (video_ids.intersection(getattr(self, "_video_deletions", set()))
                or exports and any(job["videoId"] in video_ids and job["status"] == "preparing"
                                   for job in exports.jobs)):
            self._host.appAlertRequested.emit(
                "Chưa thể xóa dự án", "Chờ chuẩn bị hoặc xóa video hoàn tất rồi thử lại.", "info")
            return False
        active_id, _waiting = queue.detach_pending(video_ids)
        if active_id:
            cancel_video(active_id)
            # Cancellation stops children, not the owning Python runner's
            # finally blocks. Never remove its staging/files before it exits.
            if queue.active_video_id == active_id:
                self._host.appAlertRequested.emit(
                    "Đang dừng xử lý", "Chờ tác vụ dừng xong rồi xóa dự án.", "info",
                )
                return False
        return True

    def _stop_project_url_download(self, project_key: str) -> bool:
        host = self._host
        project_import = getattr(host, "_project_import", None)
        if project_import and project_import.has_project_work(project_key):
            return False
        registry = getattr(host, "_project_url_imports", None)
        if registry is not None:
            importer = registry.existing(project_key)
            target = importer.import_target if importer else None
            if importer is None:
                return True
        else:
            target = getattr(host, "_url_import_target", None)
            if not target or target.get("project_key") != project_key:
                return True
            importer = getattr(host, "_url_importer", None)
        # A storage import may already be moving validated media; let it finish.
        if importer and importer.state == "importing":
            return False
        if importer:
            importer.cancel()
            if not importer.shutdown(timeout_seconds=0.0):
                return False
            importer.begin("single")
        if registry is not None:
            importer.import_target = None
        else:
            host._url_import_target = None
        return True

    def _release_project_preview(self, project_key: str, videos: list) -> None:
        host = self._host
        preview = getattr(host, "_editor_preview", None)
        owned_ids = {video.video_id for video in videos}
        if (getattr(host, "_selected_project_key", "") == project_key
                or getattr(preview, "_pinned_video_id", "") in owned_ids):
            release = getattr(host, "releaseEditorPreview", None)
            if callable(release):
                release()

        model = getattr(host, "_manual_editor_document", None)
        if model is not None and getattr(model, "video_id", "") in owned_ids:
            model.clear()
            host._manual_editor_warm_identity = None

    def __init__(self, host, *, create_video=None):
        self._host = host
        self._create_video = create_video or create_desktop_video
        self._deletion_events = Queue()
        self._deletions: dict[str, threading.Thread] = {}
        self._detached_deletions: set[str] = set()
        self._video_deletions: set[str] = set()
        self._video_deletion_events = Queue()

    def is_deleting(self, project_key: str) -> bool:
        return project_key in self._deletions

    def _deletion_dialog_state(self, state: str) -> None:
        signal = getattr(self._host, "projectDeletionDialogStateChanged", None)
        if signal is not None:
            signal.emit(state)

    def _project_videos_for_delete(self, project: dict) -> list:
        if isinstance(project.get("videos"), list):
            return list(project["videos"])
        catalog = getattr(self._host, "_catalog_videos", None)
        videos = list(catalog.values()) if isinstance(catalog, dict) else video_store.list_videos()
        return [video for video in videos
                if video.project_directory and self._host._video_project_key(video) == project["key"]]

    def _delete_project_files(self, project: dict, videos: list, *, background: bool) -> None:
        key = project["key"]
        # Modern videos and batch exports are already below the owned root.
        # Remove that tree once, not once per video plus once per project.
        record = project_store.get_project(key)
        root = Path(record["project_root"]).resolve() if record and record.get("project_root") else None
        external = []
        if root is not None:
            for video in videos:
                directory = Path(video_store.get_video_dir(video.video_id)).resolve()
                if not directory.is_relative_to(root):
                    external.append(video)
        if external or not background:
            project_store.validate_project_deletion_by_key(key)
        for video in external:
            video_store.delete_video(video.video_id)
        if background:
            detached = False

            def committed():
                nonlocal detached
                detached = True
                self._deletion_events.put(("detached", project, videos, ""))

            for attempt in range(4):
                try:
                    project_store.delete_project_by_key(key, on_detached=committed)
                    break
                except PermissionError:
                    # Windows may release QMediaPlayer's last handle one
                    # event after preview teardown. Retry in this worker,
                    # never while holding the catalog/storage lock.
                    if detached or attempt == 3:
                        raise
                    time.sleep(.1 * (2 ** attempt))
        else:
            project_store.delete_project_by_key(key)

    def _finish_project_delete(self, project: dict, videos: list) -> None:
        host = self._host
        for video in videos:
            host._deleted_video_ids.add(video.video_id)
        video_store.forget_deleted_project_videos(video.video_id for video in videos)
        was_selected = host._selected_project_key == project["key"]
        if was_selected:
            host._selected_video_id = None
            host._settings_owner_video_id = None
            host._selected_project_key = ""
            if project.get("project_type") == "download":
                host._media_downloader.attach_project("", "")
            elif project.get("project_type") == "publish":
                host._tiktok_publisher.detach_project()
            host._batch_video_ids = []
            host._clear_logs()
            host.videoPath = ""
            host._refresh_batch_model()
            host.selectedVideoChanged.emit()
            host.projectSetupChanged.emit()
            host.logsChanged.emit()
            host.batchChanged.emit()
        host.refreshVideos()
        if was_selected:
            host.videoDeleted.emit()

    def _drain_batch_video_deletions(self) -> None:
        host = self._host
        removed = set()
        failures = {}
        affected_projects = set()
        while True:
            try:
                project_key, results = self._video_deletion_events.get_nowait()
            except Empty:
                break
            affected_projects.add(project_key)
            for video_id, error in results:
                self._video_deletions.discard(video_id)
                if error is None:
                    removed.add(video_id)
                else:
                    host._deleted_video_ids.discard(video_id)
                    failures[video_id] = error
        if not affected_projects:
            return

        selected_project_affected = host._selected_project_key in affected_projects
        if selected_project_affected:
            host._batch_video_ids = [key for key in host._batch_video_ids if key not in removed]
            host._refresh_batch_model()
        if getattr(host, "_selected_video_id", None) in removed:
            host._selected_video_id = None
            host._settings_owner_video_id = None
            host.selectedVideoChanged.emit()
        exports = getattr(host, "_video_exports", None)
        if exports is not None and removed:
            exports.forget_videos(removed)
        if selected_project_affected:
            host.batchChanged.emit()
        elif refresh_blocks := getattr(host, "_refresh_batch_video_removal_blocks", None):
            refresh_blocks()
        if failures:
            vietnamese = getattr(host, "_settings_language", "vi") == "vi"
            title = "Không thể xóa video" if vietnamese else "Could not remove videos"
            host.appAlertRequested.emit(title, "\n".join(dict.fromkeys(failures.values())), "error")
        host.refreshVideos()

    def drain_deletion_events(self) -> None:
        self._drain_batch_video_deletions()
        while True:
            try:
                kind, project, videos, error = self._deletion_events.get_nowait()
            except Empty:
                return
            if kind == "detached":
                self._detached_deletions.add(project["key"])
                self._finish_project_delete(project, videos)
            elif kind == "done":
                self._deletions.pop(project["key"], None)
                self._detached_deletions.discard(project["key"])
                self._deletion_dialog_state("finished")
            elif kind == "error":
                self._deletions.pop(project["key"], None)
                committed = project["key"] in self._detached_deletions
                if not committed:
                    self._host._deleted_video_ids.difference_update(video.video_id for video in videos)
                self._detached_deletions.discard(project["key"])
                self._deletion_dialog_state("finished")
                message = ("Dự án đã được gỡ khỏi danh sách. Một số tệp chưa dọn được; "
                           "app sẽ dọn tiếp khi mở lại.\n" + error) if committed else error
                self._host.appAlertRequested.emit("Xóa dự án chưa hoàn tất", message,
                                                  "warning" if committed else "error")

    def remove_batch_video(self, project_key: str, video_id: str) -> bool:
        return self.remove_batch_videos(project_key, [video_id])

    def _can_remove_batch_video(self, project_key: str, video_id: str) -> bool:
        host = self._host
        if (project_key != str(host._selected_project_key or "")
                or self.is_deleting(project_key) or video_id not in host._batch_video_ids
                or video_id in host._deleted_video_ids or host._processing_queue.contains(video_id)):
            return False
        exports = getattr(host, "_video_exports", None)
        if exports and video_id in exports.blocked_video_removal_ids():
            return False
        video = video_store.get_video(video_id)
        return bool(video and video.project_type == "batch" and video.project_key == project_key
                    and video.status != "processing")

    def remove_batch_videos(self, project_key: str, video_ids: list[str]) -> bool:
        host = self._host
        ids = tuple(dict.fromkeys(video_ids))
        if not ids or not all(self._can_remove_batch_video(project_key, video_id) for video_id in ids):
            return False
        self._video_deletions.update(ids)
        host._deleted_video_ids.update(ids)

        def remove():
            from haizflow.services import processing_runs

            results = []
            for video_id in ids:
                try:
                    video_store.validate_video_restart(video_id)
                    processing_runs.forget_restarted(video_id)
                    video_store.delete_video(video_id)
                except Exception as exc:
                    results.append((video_id, str(exc) or type(exc).__name__))
                else:
                    results.append((video_id, None))
            self._video_deletion_events.put((project_key, results))

        try:
            threading.Thread(target=remove, name="batch-video-delete", daemon=False).start()
        except RuntimeError:
            self._video_deletions.difference_update(ids)
            host._deleted_video_ids.difference_update(ids)
            raise
        return True

    def _queue_project_delete(self, project: dict, videos: list) -> bool:
        return self._queue_project_deletions([(project, videos)])

    def _queue_project_deletions(self, entries: list[tuple[dict, list]]) -> bool:
        host = self._host
        if not hasattr(host, "_background_events_timer"):
            for project, videos in entries:
                self._delete_project_files(project, videos, background=False)
                self._finish_project_delete(project, videos)
            return True

        def remove():
            for project, videos in entries:
                try:
                    self._delete_project_files(project, videos, background=True)
                    self._deletion_events.put(("done", project, videos, ""))
                except Exception as exc:
                    self._deletion_events.put(("error", project, videos, str(exc)))

        worker = threading.Thread(target=remove, name="project-delete", daemon=True)
        for project, videos in entries:
            self._deletions[project["key"]] = worker
            host._deleted_video_ids.update(video.video_id for video in videos)
        try:
            worker.start()
        except Exception:
            for project, videos in entries:
                self._deletions.pop(project["key"], None)
                host._deleted_video_ids.difference_update(video.video_id for video in videos)
            raise
        return True

    def _srt_busy(self, *, editing=False) -> bool:
        host = self._host
        queue = getattr(host, "_processing_queue", None)
        subtitle_model = getattr(host, "_manual_subtitles", None)
        saving = any(state == "saving" for state in getattr(subtitle_model, "_states", {}).values())
        return bool(editing and saving or getattr(host, "isProcessing", False) or getattr(queue, "has_work", False)
                    or getattr(host, "videoExportBusy", False) or getattr(host, "mediaImportBusy", False))

    def _srt_export_busy(self, video) -> bool:
        if getattr(video, "project_type", None) != "batch":
            return self._srt_busy()
        host = self._host
        queued = getattr(getattr(host, "_processing_queue", None), "contains", None)
        exporting = getattr(getattr(host, "_video_exports", None), "active_for_video", None)
        return bool(getattr(video, "status", "") == "processing"
                    or callable(queued) and queued(video.video_id)
                    or callable(exporting) and exporting(video.video_id)
                    or getattr(host, "mediaImportBusy", False))

    def _srt_duration(self, video):
        model = getattr(self._host, "_manual_editor_document", None)
        document = model.document_object if model and model.video_id == video.video_id else None
        return max((asset.duration_ms for asset in document.assets if asset.kind == "source"), default=0) if document else 0

    def choose_srt_import_file(self) -> dict:
        from haizflow.services import subtitle_import

        host = self._host
        if self._srt_busy(editing=True):
            return {}
        video = host._selected_video()
        if not video or video.project_type != "manual":
            host.appAlertRequested.emit("Chưa có video nguồn", "Hãy nhập video trước khi nhập SRT.", "warning")
            return {}
        path, _ = QFileDialog.getOpenFileName(None, "Nhập SRT", native_media_dialog_directory(), "SubRip (*.srt)")
        if not path or self._srt_busy(editing=True) or getattr(host._selected_video(), "video_id", "") != video.video_id:
            return {}
        try:
            _data, segments = subtitle_import.inspect_srt(path, duration_ms=self._srt_duration(video))
        except (OSError, ValueError) as exc:
            host.appAlertRequested.emit("Không thể nhập SRT", str(exc), "warning")
            return {}
        return {"videoId": video.video_id, "path": path, "filename": Path(path).name,
                "count": len(segments), "language": subtitle_import.detect_language(segments)}

    def _refresh_srt_workspace(self, video_id):
        host = self._host
        timer = getattr(host, "_manual_voice_refresh_timer", None)
        if timer is not None:
            timer.stop()
        host._manual_voice_refresh_pending = False
        host._manual_voice_refresh_enabled = False
        history = getattr(host, "_manual_edit_history", None)
        if history is not None:
            history.forget_context(f"video:{video_id}")
        model = getattr(host, "_manual_subtitles", None)
        if model is not None:
            model.reset_source(video_id)
        refresh = getattr(host, "_refresh_selected_video_snapshot", None)
        if callable(refresh):
            refresh()
        video = video_store.get_video(video_id)
        if video is not None:
            voice_values = {"tts_provider": video.tts_provider, "tts_voice": video.tts_voice}
            for key, value in voice_values.items():
                if hasattr(host, "_" + key):
                    setattr(host, "_" + key, value)
            drafts = getattr(host, "_manual_settings_drafts", {})
            if video_id in drafts:
                drafts[video_id] = drafts[video_id].model_copy(update=voice_values)
            for name in ("ttsProviderChanged", "ttsVoiceChanged", "ttsProviderOptionsChanged", "ttsVoiceOptionsChanged"):
                signal = getattr(host, name, None)
                if signal is not None:
                    signal.emit()
        host.selectedVideoChanged.emit()
        loader = getattr(host, "loadManualSubtitles", None)
        if callable(loader):
            loader()
        notice = getattr(host, "manualSubtitleDocumentChanged", None)
        if notice is not None:
            notice.emit()
        host.refreshVideos()

    def import_selected_srt(self, path="", language="", video_id="") -> bool:
        from haizflow.services import subtitle_import

        host = self._host
        if self._srt_busy(editing=True):
            host.appAlertRequested.emit("Đang xử lý", "Chờ tác vụ hoàn tất trước khi nhập SRT.", "warning")
            return False
        video = host._selected_video()
        if not video or video.project_type != "manual" or video_id and video_id != video.video_id:
            host.appAlertRequested.emit("Chưa có video nguồn", "Hãy nhập video trước khi nhập SRT.", "warning")
            return False
        if not path:
            path, _ = QFileDialog.getOpenFileName(None, "Nhập SRT", native_media_dialog_directory(), "SubRip (*.srt)")
        if not path or self._srt_busy(editing=True) or getattr(host._selected_video(), "video_id", "") != video.video_id:
            return False
        selected_provider = str(getattr(host, "_tts_provider", getattr(video, "tts_provider", "")) or "")
        try:
            count = subtitle_import.import_srt(video.video_id, path, duration_ms=self._srt_duration(video), language=language)
        except (OSError, ValueError, RuntimeError) as exc:
            host.appAlertRequested.emit("Không thể nhập SRT", str(exc), "warning")
            return False
        self._refresh_srt_workspace(video.video_id)
        if selected_provider.startswith("vieneu"):
            current = video_store.get_video(video.video_id)
            from haizflow.pipeline.manual_tools import _load_segments

            ui_language = getattr(host, "_settings_language", "vi")
            try:
                notice = subtitle_import.voice_notice(current, selected_provider, _load_segments(current, validate=False),
                                                       ui_language) if current else None
            except (OSError, ValueError, RuntimeError):
                # The import has already committed. Optional diagnostics must
                # not turn a successful import into a reported failure.
                notice = None
            if notice:
                title = "Đã nhập SRT — kiểm tra ngôn ngữ giọng đọc" if ui_language == "vi" else "SRT imported — check speech language"
                prefix = f"Đã nhập {count} đoạn phụ đề. " if ui_language == "vi" else f"Imported {count} subtitle cues. "
                host.appAlertRequested.emit(title, prefix + notice[1], "warning")
                return True
        host.appAlertRequested.emit("Đã nhập SRT", f"{count} đoạn phụ đề đã hiển thị. Có thể tạo giọng hoặc dịch tiếp.", "info")
        return True

    def remove_selected_srt(self, video_id="", *, confirm=True) -> bool:
        from haizflow.services import subtitle_import

        host = self._host
        if self._srt_busy(editing=True):
            host.appAlertRequested.emit("Đang xử lý", "Chờ tác vụ hoàn tất trước khi xóa SRT.", "warning")
            return False
        video = host._selected_video()
        if not video or video_id and video.video_id != video_id or not subtitle_import.has_import(video):
            return False
        if confirm and QMessageBox.question(None, "Xóa SRT đã nhập?", "Xóa phụ đề và giọng đọc hiện tại? Video nguồn và các lớp khác được giữ nguyên.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return False
        if self._srt_busy(editing=True) or getattr(host._selected_video(), "video_id", "") != video.video_id:
            return False
        try:
            if not subtitle_import.remove_srt(video.video_id):
                return False
        except (OSError, ValueError, RuntimeError) as exc:
            host.appAlertRequested.emit("Không thể xóa SRT", str(exc), "warning")
            return False
        self._refresh_srt_workspace(video.video_id)
        host.appAlertRequested.emit("Đã xóa SRT", "Phụ đề và giọng đọc đã được xóa. Có thể xử lý lại hoặc nhập SRT khác.", "info")
        return True

    def srt_export_settings(self) -> dict:
        host = self._host
        if getattr(host, "_project_type", None) != "batch" and self._srt_busy():
            return {}
        video = host._selected_video()
        if not video or self._srt_export_busy(video):
            return {}
        from haizflow.services import subtitle_export

        model = getattr(host, "_manual_editor_document", None)
        document = model.document_object if model and model.video_id == video.video_id else None
        is_auto = getattr(video, "project_type", "manual") in {"single", "batch"}
        result = bool(subtitle_export.compose_document_srt(document)) if not is_auto else False
        rendered = False
        try:
            if not is_auto:
                original = bool(subtitle_export.compose_source_srt(video, document))
            else:
                original, result, rendered = subtitle_export.auto_subtitles(video)
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            original = False
            if not result:
                host.appAlertRequested.emit("Không thể đọc SRT", str(exc), "warning")
                return {}
        if not original and not result:
            host.appAlertRequested.emit("Chưa có phụ đề để xuất", "Nhập SRT hoặc chạy Nhận dạng & dịch trước.", "warning")
            return {}
        return {"videoId": video.video_id, "source": bool(original), "result": bool(result),
                "batch": getattr(video, "project_type", None) == "batch",
                "sourceClock": bool(is_auto and result and not rendered)}

    def export_selected_srt(self, kind: str = "result", video_id: str = "") -> bool:
        from haizflow.services import desktop_settings, subtitle_export
        from haizflow.services.video_export import batch_filename, export_filename, project_display_name

        host = self._host
        text = lambda vi, en: vi if host._settings_language == "vi" else en
        blocked = getattr(host, "_project_type", None) != "batch" and self._srt_busy()
        video = None if blocked else host._selected_video()
        if blocked or video and self._srt_export_busy(video):
            host.appAlertRequested.emit(text("Đang xử lý", "Processing in progress"),
                text("Chờ tác vụ hoàn tất trước khi xuất SRT.", "Wait for processing to finish before exporting SRT."),
                "warning")
            return False
        if not video or video_id and video.video_id != video_id or kind not in {"source", "result", "both"}:
            return False
        model = getattr(host, "_manual_editor_document", None)
        document = model.document_object if model and video and model.video_id == video.video_id else None
        # Text edits can still be publishing when the save picker opens. Take
        # their latest text, but keep the editor's authoritative timeline.
        subtitle_model = getattr(host, "_manual_subtitles", None)
        overrides = ({item["segment_id"]: item["text"] for item in subtitle_model.segments
                      if subtitle_model._states.get(item["segment_id"]) in {"saving", "error"}}
                     if subtitle_model is not None and video and subtitle_model.video_id == video.video_id else {})
        is_auto = getattr(video, "project_type", "manual") in {"single", "batch"}
        content = subtitle_export.compose_document_srt(document, overrides) if not is_auto else ""
        original = ""
        try:
            if is_auto:
                original, content, _ = subtitle_export.auto_subtitles(
                    video, include_source=kind in {"source", "both"}, include_result=kind != "source")
            elif kind in {"source", "both"}:
                original = subtitle_export.compose_source_srt(video, document)
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            host.appAlertRequested.emit(text("Không thể đọc phụ đề", "Cannot read subtitles"), str(exc), "warning")
            return False
        if kind == "source":
            content = original
        if not content or kind == "both" and not original:
            host.appAlertRequested.emit(
                text("Chưa có phụ đề để xuất", "No subtitles to export"),
                text("Nhận dạng & dịch hoặc thêm phụ đề trước khi xuất SRT.",
                     "Recognize and translate, or add subtitles before exporting SRT."), "warning",
            )
            return False
        directory = desktop_settings.load_settings().get("last_export_directory") or native_media_dialog_directory()
        name = batch_filename(video) if getattr(video, "project_type", None) == "batch" else export_filename(project_display_name(video))
        filename = Path(name).with_suffix(".srt")
        path, _ = QFileDialog.getSaveFileName(
            None, text("Xuất SRT", "Export SRT"), str(Path(directory) / filename),
            "SubRip (*.srt)", "", QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return False
        selected = host._selected_video()
        if getattr(selected, "video_id", "") != video.video_id or self._srt_export_busy(selected):
            return False
        try:
            target = subtitle_export.validate_srt_destination(path)
            targets = ([target.with_name(target.stem + ".source.srt"), target.with_name(target.stem + ".result.srt")]
                       if kind == "both" else [target])
            existing = [str(item) for item in targets if item.exists()]
            if existing and QMessageBox.question(
                None, text("Thay thế tệp SRT?", "Replace SRT file?"), "\n".join(existing),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return False
            selected = host._selected_video()
            if getattr(selected, "video_id", "") != video.video_id or self._srt_export_busy(selected):
                return False
            if is_auto:
                latest_original, latest_result, _ = subtitle_export.auto_subtitles(
                    selected, include_source=kind in {"source", "both"}, include_result=kind != "source")
                latest_content = latest_original if kind == "source" else latest_result
                if (original, content) != (latest_original, latest_content):
                    host.appAlertRequested.emit(text("Phụ đề đã thay đổi", "Subtitles changed"),
                        text("Mở lại Xuất SRT để lấy bản mới nhất.", "Reopen Export SRT to save the latest version."), "info")
                    return False
            if kind == "both":
                subtitle_export.save_srt_pair(original, content, target)
            else:
                subtitle_export.save_srt(content, target)
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            host.appAlertRequested.emit(
                text("Không thể xuất SRT", "SRT export failed"),
                text("Chọn thư mục ngoài dữ liệu dự án, có quyền ghi và đóng tệp đang mở. ",
                     "Choose a writable folder outside project data and close any open destination file. ") + str(exc),
                "warning",
            )
            return False
        host.appAlertRequested.emit(text("Đã xuất SRT", "SRT exported"), "\n".join(str(item) for item in targets), "info")
        return True

    @staticmethod
    def _resources_ready(host, video=None) -> bool:
        return ProjectCommandsController._resources_ready_for_videos(host, [video])

    @staticmethod
    def _resources_ready_for_videos(host, videos) -> bool:
        from haizflow.core.model_choices import gpu_choice_blocked, heavy_gpu_choice_blocked, models_for_device, project_translation_choice

        if getattr(getattr(host, "_resource_packs", None), "storageMoving", False):
            host.appAlertRequested.emit("Đang chuyển gói tài nguyên", "Hãy chờ chuyển vị trí hoàn tất trước khi xử lý.", "info")
            return False
        if getattr(host, "_device_switching", False):
            host.appAlertRequested.emit("Đang chuyển CPU/GPU", "Chờ chuyển bộ xử lý hoàn tất trước khi xử lý video.", "info")
            return False
        ensure_hardware = getattr(host, "_ensure_hardware_ready_for_action", None)
        if callable(ensure_hardware) and not ensure_hardware():
            return False
        videos = list(videos)
        from haizflow.core.vieneu_voices import unsupported_language_notice

        for video in videos:
            notice = unsupported_language_notice(
                getattr(video, "tts_provider", getattr(host, "_tts_provider", "omnivoice")),
                getattr(video, "target_language", getattr(host, "_target_language", "vi")),
                getattr(host, "_settings_language", "vi"),
            )
            if notice:
                host.appAlertRequested.emit(*notice, "warning")
                return False
        capabilities = getattr(host, "_hardware_capabilities", None)
        vram = getattr(capabilities, "total_vram_bytes", None)
        for index, video in enumerate(videos):
            if (video and getattr(video, "status", "") != "processing"
                    and getattr(video, "project_type", "") != "batch"):
                compatible = models_for_device(str(getattr(host, "_settings_processing_device", "cpu")),
                    recognition=getattr(video, "speech_recognition_model", "small"),
                    translation=getattr(video, "translation_model", "auto"),
                    voice=getattr(video, "tts_provider", "omnivoice"), total_vram_bytes=vram)
                changes = {key: value for key, value in compatible.items() if getattr(video, key, value) != value}
                if changes and not host._processing_queue.contains(video.video_id):
                    videos[index] = video_store.update_video(video.video_id, **changes) or video

        for video in videos:
            if gpu_choice_blocked(str(getattr(host, "_settings_processing_device", "cpu")),
                                  recognition=getattr(video, "speech_recognition_model", getattr(host, "_speech_recognition_model", "small")),
                                  translation=getattr(video, "translation_model", getattr(host, "_translation_model", "auto")),
                                  voice=getattr(video, "tts_provider", getattr(host, "_tts_provider", "omnivoice"))):
                host.appAlertRequested.emit("Đang dùng chế độ CPU", "Dự án đang chọn model GPU. Chọn model CPU hoặc chuyển sang GPU trong Cài đặt → Chung.", "warning")
                return False
        device = str(getattr(host, "_settings_processing_device", "cpu"))
        for video in videos:
            recognition = str(getattr(video, "speech_recognition_model", getattr(host, "_speech_recognition_model", "small")))
            translation = project_translation_choice(
                str(getattr(video, "translation_model", getattr(host, "_translation_model", "q4"))),
                device, total_vram_bytes=vram)
            if heavy_gpu_choice_blocked(device, capabilities, recognition=recognition, translation=translation):
                host.appAlertRequested.emit(
                    "GPU không đủ VRAM",
                    "HY-MT2 GPU đầy đủ cần ít nhất 5 GiB VRAM. Chọn HY-MT2 CPU Q4 trước khi xử lý.",
                    "warning",
                )
                return False
        if any(str(getattr(video, "translation_model", "")).startswith("gemini-") for video in videos if video):
            from haizflow.services.gemini_translation import key_configured

            if not key_configured():
                from haizflow.desktop.resource_progress import gemini_key_notice

                title, message = gemini_key_notice(getattr(host, "_settings_language", "vi"))
                host.appAlertRequested.emit(title, message, "warning")
                return False
        for video in videos:
            if video and getattr(video, "tts_voice", "") in {"omnivoice:clone", "vieneu:clone"}:
                reference = str((getattr(video, "files", None) or {}).get("voice_reference") or "")
                try:
                    has_sample = bool(reference and os.path.isfile(reference) and os.path.getsize(reference) > 0)
                except OSError:
                    has_sample = False
                if not has_sample:
                    host.appAlertRequested.emit(
                        "Chưa có mẫu giọng", "Nhập hoặc ghi mẫu giọng trong video cần nhân bản trước khi xử lý.", "warning")
                    return False
        from haizflow.core.translation_models import is_api_model
        from haizflow.services.translation_connections import resolve

        api_models = dict.fromkeys(str(getattr(video, "translation_model", "")) for video in videos if video)
        for model in api_models:
            if is_api_model(model):
                try:
                    resolve(model, with_key=True)
                except (OSError, ValueError) as exc:
                    host.appAlertRequested.emit("Kết nối dịch", str(exc), "warning")
                    return False
        resource_controller = getattr(host, "_resource_packs", None)
        if resource_controller is None:
            return True
        required = {}
        for video in videos:
            context = {
                "voice_clone": str(getattr(video, "tts_voice", "")) in {"omnivoice:clone", "vieneu:clone"},
                "device": str(getattr(host, "_settings_processing_device", "cpu") or "cpu"),
                "model": str(
                    getattr(video, "speech_recognition_model", None)
                    or getattr(host, "_speech_recognition_model", "small")
                ),
                "translation_model": str(
                    getattr(video, "translation_model", None)
                    or getattr(host, "_translation_model", "auto")
                ),
                "source_language": str(
                    getattr(video, "source_language", None) or getattr(host, "_source_language", "auto")
                ),
                "speaker_mode": str(getattr(video, "speaker_mode", "single") or "single"),
                "language": str(getattr(video, "target_language", None) or getattr(host, "_target_language", "vi")),
                "provider": str(
                    getattr(video, "tts_provider", None) or getattr(host, "_tts_provider", "omnivoice")
                ),
            }
            capabilities = ["recognition", "translation", "voice"]
            if bool(getattr(video, "enable_audio_separation", getattr(host, "_enable_audio_separation", False))):
                capabilities.append("separation")
            from haizflow.services.ocr_regions import effective_region
            if (bool(getattr(video, "remove_original_subtitles", getattr(host, "_remove_original_subtitles", False)))
                    and not effective_region(video)):
                capabilities.append("ocr")
            for capability in capabilities:
                required.update(dict.fromkeys(resource_controller.manager.required_packs(capability, context)))
        missing = []
        for pack_id in required:
            compatible, reason = resource_controller._hardware_compatibility(pack_id)
            if not compatible:
                host.appAlertRequested.emit("Máy không đáp ứng", reason, "warning")
                return False
            if resource_controller.manager.status(pack_id) not in {"installed", "bundled"}:
                missing.append(pack_id)
        if not missing:
            return True
        summary = resource_controller.manager.requirement_summary(missing)
        from haizflow.desktop.resource_progress import missing_resource_notice

        title, message = missing_resource_notice(missing, summary, getattr(host, "_settings_language", "vi"))
        host.appAlertRequested.emit(title, message, "info")
        return False

    def start_batch(self) -> None:
        from haizflow.services.batch_feedback import batch_run_kind

        host = self._host
        pending_ids = [
            video_id
            for video_id in host._batch_video_ids
            if video_id not in self._video_deletions
            and batch_run_kind(video_store.get_video(video_id)) == "new"
        ]
        if not pending_ids:
            QMessageBox.information(None, "Batch queue", "Add at least one video to the queue.")
            return
        pending_videos = [video_store.get_video(video_id) for video_id in pending_ids]
        if not self._resources_ready_for_videos(host, pending_videos):
            return
        host._batch_running = True
        host._batch_stop_requested = False
        host._batch_summary_ids = list(pending_ids)
        if not host._enqueue_videos(pending_ids):
            host._batch_running = False
            host._batch_summary_ids = []
            QMessageBox.information(None, "Batch queue", "These videos are already waiting or processing.")
            return
        host.batchChanged.emit()

    def resume_batch(self, *, confirm: bool = False, video_ids=None) -> bool:
        """Resume only unfinished members of the paused queue, optionally a subset."""
        from haizflow.services.batch_feedback import batch_run_kind, batch_pause_point
        from haizflow.services.processing_resume import can_resume

        host = self._host
        project = str(getattr(host, "_selected_project_key", "") or "")
        if confirm and (not project or host.isBatchRunning or getattr(host, "videoExportBusy", False)
                        or getattr(host, "mediaImportBusy", False)):
            return False
        selected = set(video_ids) if video_ids is not None else None
        resumable_videos = []
        for video_id in host._batch_video_ids:
            if video_id in self._video_deletions or (selected is not None and video_id not in selected):
                continue
            video = video_store.get_video(video_id)
            if batch_run_kind(video) == "resume" and not host._processing_queue.contains(video_id):
                resumable_videos.append(video)
        resumable_ids = [video.video_id for video in resumable_videos]
        if not resumable_ids or (selected is not None and set(resumable_ids) != selected):
            vi = getattr(host, "_settings_language", "vi") == "vi"
            QMessageBox.information(None, "Hàng đợi xử lý" if vi else "Batch queue",
                "Không còn video tạm dừng trong phạm vi này. Hãy kiểm tra lại danh sách." if vi
                else "There are no paused videos in this selection. Check the list and try again.")
            return False
        if confirm:
            vi = getattr(host, "_settings_language", "vi") == "vi"
            count = len(resumable_ids)
            waiting = sum(batch_pause_point(video) == "waiting" for video in resumable_videos)
            message = (f"Tiếp tục {count} video thuộc lượt đã tạm dừng? Chỉ làm lại các bước không còn khớp với cài đặt hiện tại. "
                       "Video mới và video đã hoàn tất không chạy lại." if vi else
                       f"Resume {count} videos from the paused queue? Only steps affected by the current settings are rerun. "
                       "New and completed videos will not run.")
            if waiting:
                message += (f" Trong số này có {waiting} video chưa tới lượt." if vi else
                            f" Of these, {waiting} had not started yet.")
            answer = QMessageBox.question(None,
                "Tiếp tục xử lý hàng loạt?" if vi else "Resume batch processing?",
                message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if (answer != QMessageBox.StandardButton.Yes or host._selected_project_key != project
                    or host.isBatchRunning or getattr(host, "videoExportBusy", False)
                    or getattr(host, "mediaImportBusy", False) or not set(resumable_ids).issubset(host._batch_video_ids)
                    or self._video_deletions.intersection(resumable_ids)):
                return False
            resumable_videos = [video_store.get_video(key) for key in resumable_ids]
            if any(not video or video.project_key != project
                   or batch_run_kind(video) != "resume" or host._processing_queue.contains(video.video_id)
                   for video in resumable_videos):
                return False

        if any(not can_resume(host, video) for video in resumable_videos if video):
            return False
        if not self._resources_ready_for_videos(host, resumable_videos):
            return False
        host._batch_running = True
        host._batch_stop_requested = False
        exporter = getattr(host, "_video_exports", None)
        export_owned = {job["videoId"] for job in getattr(exporter, "jobs", [])
                        if job.get("process") and job["status"] in {"rendering", "paused", "awaiting_review"}}
        host._batch_summary_ids = list(dict.fromkeys(
            [*getattr(host, "_batch_summary_ids", []),
             *(key for key in resumable_ids if key not in export_owned)]))
        queued = host._enqueue_videos(resumable_ids)
        if not queued:
            host._batch_running = False
            QMessageBox.information(None, "Batch queue", "These videos are already waiting or processing.")
            return False
        for video_id in resumable_ids:
            if host._processing_queue.contains(video_id):
                video_store.log_to_video(video_id, "Batch resumed from its saved processing state.")
        host.batchChanged.emit()
        return True

    def _batch_presentation_videos(self) -> list:
        host = self._host
        catalog = getattr(host, "_catalog_videos", {})
        revision = getattr(host, "_last_video_metadata_revision", None)
        changes = video_store.metadata_changes_since(revision) if revision is not None and catalog else None
        changed_ids = changes[1] if changes is not None else None
        preparing = getattr(getattr(host, "_video_exports", None), "_preparing_video_ids", ())
        videos = []
        for key in host._batch_video_ids:
            # The worker holds this workspace's lock, including Windows retries.
            # Never wait for it from a QML settings/results read.
            video = catalog.get(key)
            if (key not in self._video_deletions and key not in preparing
                    and (video is None or changed_ids is None or key in changed_ids)):
                video = video_store.get_video(key)
            if video is not None:
                videos.append(video)
        return videos

    def batch_settings_values(self, *, videos=None) -> dict[str, object]:
        from haizflow.services import batch_settings

        host = self._host
        videos = self._batch_presentation_videos() if videos is None else videos
        initial = self._legacy_batch_settings_values(videos)
        if not videos:
            config = host._build_config() if hasattr(host, "_build_config") else None
            if config:
                config_values = config.model_dump(mode="json")
                initial.update({key: config_values[field] for key, field in batch_settings.FIELDS.items()})
                initial["workflowMode"] = "A"
                initial.update({key: "" for key in batch_settings.ASSETS})
        values = batch_settings.stable_values(str(getattr(host, "_selected_project_key", "") or ""), initial, videos,
            normalize=lambda item: _batch_values_for_device(item, str(getattr(host, "_settings_processing_device", "cpu")),
                total_vram_bytes=getattr(getattr(host, "_hardware_capabilities", None), "total_vram_bytes", None)))
        return _batch_values_for_device(values, str(getattr(host, "_settings_processing_device", "cpu")),
                                        total_vram_bytes=getattr(getattr(host, "_hardware_capabilities", None), "total_vram_bytes", None))

    def _legacy_batch_settings_values(self, videos=None) -> dict[str, object]:
        host = self._host
        videos = self._batch_presentation_videos() if videos is None else videos
        if not videos:
            return {
                "workflowMode": "A",
                "targetLanguage": host._target_language,
                "speechRecognitionModel": getattr(host, "_speech_recognition_model", "small"),
                "translationModel": getattr(host, "_translation_model", "auto"),
                "geminiTranslationInstructions": str(getattr(host, "_gemini_translation_instructions", "") or ""),
                "geminiTranslationGlossary": str(getattr(host, "_gemini_translation_glossary", "") or ""),
                "geminiTranslationStyle": str(getattr(host, "_gemini_translation_style", "balanced") or "balanced"),
                "translationReasoningEffort": str(getattr(host, "_translation_reasoning_effort", "") or ""),
                "ttsProvider": host._tts_provider,
                "ttsVoice": host._tts_voice,
                "speakerMode": getattr(host, "_speaker_mode", "single"),
                "enableAudioSeparation": host._enable_audio_separation,
                "outputFormat": getattr(host, "_output_format", "keep_ratio"),
                "outputSpeed": getattr(host, "_output_speed", 1.0),
                "originalVolume": host._original_volume,
                "backgroundMusicVolume": host._background_music_volume,
                "ttsVolume": host._tts_volume,
                "watermarkText": host._watermark_text,
                "watermarkMoving": getattr(host, "_watermark_moving", True),
                "watermarkPosition": dict(getattr(host, "_watermark_position", {}) or {}),
                "removeOriginalSubtitles": bool(getattr(host, "_remove_original_subtitles", True)),
                "originalSubtitleRemovalMode": str(
                    getattr(host, "_original_subtitle_removal_mode", "patch") or "patch"
                ),
                "originalSubtitleRegion": dict(getattr(host, "_original_subtitle_region_override", {}) or {}),
                "subtitleStyle": {
                    **(getattr(host, "_subtitle_style", None) or SubtitleStyle()).model_dump(),
                    "manual": bool(getattr(host, "_subtitle_layout_override", False)),
                },
                "backgroundMusicPath": getattr(host, "_background_music_path", ""),
            }
        common, _count = Counter(
            (
                video.mode,
                video.target_language,
                getattr(video, "speech_recognition_model", "small"),
                getattr(video, "translation_model", "auto"),
                getattr(video, "tts_provider", "omnivoice"),
                video.tts_voice,
                getattr(video, "speaker_mode", "single"),
                video.enable_audio_separation,
                video.original_video_volume,
                getattr(video, "background_music_volume", 30),
                getattr(video, "tts_volume", 100),
                getattr(video, "watermark_text", ""),
                bool(getattr(video, "remove_original_subtitles", True)),
                str(getattr(video, "original_subtitle_removal_mode", "patch") or "patch"),
                _subtitle_style_items(video),
            )
            for video in videos
        ).most_common(1)[0]
        (
            workflow_mode,
            target_language,
            speech_recognition_model,
            translation_model,
            tts_provider,
            tts_voice,
            speaker_mode,
            audio_separation,
            original_volume,
            background_music_volume,
            tts_volume,
            watermark_text,
            remove_original_subtitles,
            original_subtitle_removal_mode,
            subtitle_style_items,
        ) = common
        baseline_video = next(
            (
                video
                for video in videos
                if (
                    video.mode,
                    video.target_language,
                    getattr(video, "speech_recognition_model", "small"),
                    getattr(video, "translation_model", "auto"),
                    getattr(video, "tts_provider", "omnivoice"),
                    video.tts_voice,
                    getattr(video, "speaker_mode", "single"),
                    video.enable_audio_separation,
                    video.original_video_volume,
                    getattr(video, "background_music_volume", 30),
                    getattr(video, "tts_volume", 100),
                    getattr(video, "watermark_text", ""),
                    bool(getattr(video, "remove_original_subtitles", True)),
                    str(getattr(video, "original_subtitle_removal_mode", "patch") or "patch"),
                    _subtitle_style_items(video),
                )
                == common
            ),
            videos[0],
        )
        background_music_path = str((baseline_video.files or {}).get("background_music") or "")
        if background_music_path and not os.path.isfile(background_music_path):
            background_music_path = ""
        target_language = str(target_language or "vi")
        tts_provider = host._normalized_tts_provider(target_language, tts_provider)
        return {
            "workflowMode": "review" if workflow_mode == "review" else "A",
            "targetLanguage": target_language,
            "speechRecognitionModel": str(speech_recognition_model or "small"),
            "translationModel": str(translation_model or "auto"),
            "geminiTranslationInstructions": str(getattr(baseline_video, "gemini_translation_instructions", "") or ""),
            "geminiTranslationGlossary": str(getattr(baseline_video, "gemini_translation_glossary", "") or ""),
            "geminiTranslationStyle": str(getattr(baseline_video, "gemini_translation_style", "balanced") or "balanced"),
            "translationReasoningEffort": str(getattr(baseline_video, "translation_reasoning_effort", "") or ""),
            "ttsProvider": tts_provider,
            "ttsVoice": host._normalized_voice_for_language(target_language, tts_voice, tts_provider),
            "speakerMode": "multiple" if speaker_mode == "multiple" else "single",
            "enableAudioSeparation": bool(audio_separation),
            "outputFormat": getattr(baseline_video, "output_format", "keep_ratio"),
            "outputSpeed": getattr(baseline_video, "output_speed", 1.0),
            "originalVolume": int(original_volume),
            "backgroundMusicVolume": int(background_music_volume),
            "ttsVolume": int(tts_volume),
            "watermarkText": str(watermark_text or ""),
            "watermarkMoving": getattr(baseline_video, "watermark_moving", True),
            "watermarkPosition": (baseline_video.watermark_position.model_dump()
                                  if getattr(baseline_video, "watermark_position", None) is not None else {}),
            "removeOriginalSubtitles": bool(remove_original_subtitles),
            "originalSubtitleRemovalMode": str(original_subtitle_removal_mode),
            "originalSubtitleRegion": dict(getattr(baseline_video, "original_subtitle_region_override", {}) or {}),
            "subtitleStyle": dict(subtitle_style_items),
            "backgroundMusicPath": background_music_path,
        }

    def batch_setting_overrides(self) -> list[dict[str, object]]:
        from haizflow.services import batch_settings

        host = self._host
        if not getattr(host, "_selected_project_key", ""):
            return self._legacy_batch_setting_overrides()
        videos = self._batch_presentation_videos()
        expected = self.batch_settings_values(videos=videos)
        result = []
        for video in videos:
            if (changed := batch_settings.differences(_batch_values_for_device(
                    batch_settings.values_for(video), str(getattr(host, "_settings_processing_device", "cpu")),
                    total_vram_bytes=getattr(getattr(host, "_hardware_capabilities", None), "total_vram_bytes", None)),
                    batch_settings.values_for_video(expected, video))):
                result.append({"videoId": video.video_id, "fileName": video.original_filename, "differences": changed})
        return result

    def batch_results(self) -> dict:
        from haizflow.services.batch_feedback import results

        host = self._host
        identifiers = set(host._batch_video_ids)
        exporter = getattr(host, "_video_exports", None)
        jobs = [job for job in getattr(exporter, "jobs", []) if job["videoId"] in identifiers]
        owned_ids = getattr(getattr(host, "_processing_queue", None), "owned_ids", None)
        return results(self._batch_presentation_videos(), jobs, owned_ids() if callable(owned_ids) else ())

    def batch_preview_sources(self) -> list[dict]:
        from PySide6.QtCore import QUrl
        from haizflow.desktop.media import thumbnail_source

        sources = []
        for key in self._host._batch_video_ids:
            if key in self._video_deletions:
                continue
            video = video_store.get_video(key)
            if not video or not os.path.isfile(str(video.files.get("video_input") or "")):
                continue
            sources.append({"videoId": key, "fileName": video.original_filename,
                            "videoSource": QUrl.fromLocalFile(os.path.abspath(video.files["video_input"])).toString(),
                            "thumbnailSource": thumbnail_source(video.files.get("thumbnail") or ""),
                            "videoWidth": video.video_width, "videoHeight": video.video_height})
        return sources

    def _legacy_batch_setting_overrides(self) -> list[dict[str, object]]:
        """List videos whose saved configuration differs from the batch default.

        The common (most frequent) configuration is the batch default.  This
        makes individual overrides visible without overwriting them or adding
        another mutable project-level copy of the settings.
        """
        host = self._host
        videos = self._batch_presentation_videos()
        if len(videos) < 2:
            return []

        def values(video) -> tuple[object, ...]:
            music_path = str((getattr(video, "files", None) or {}).get("background_music") or "")
            music_signature = (
                (os.path.splitext(music_path)[1].lower(), os.path.getsize(music_path))
                if os.path.isfile(music_path)
                else ()
            )
            return (
                "review" if getattr(video, "mode", "A") == "review" else "A",
                str(video.target_language or "vi"),
                str(getattr(video, "speech_recognition_model", "small") or "small"),
                str(getattr(video, "translation_model", "auto") or "auto"),
                str(getattr(video, "tts_provider", "omnivoice") or "omnivoice"),
                str(video.tts_voice or ""),
                str(getattr(video, "speaker_mode", "single") or "single"),
                bool(video.enable_audio_separation),
                int(video.original_video_volume),
                int(getattr(video, "background_music_volume", 30)),
                int(getattr(video, "tts_volume", 100)),
                " ".join(str(getattr(video, "watermark_text", "") or "").split())[:80],
                bool(getattr(video, "remove_original_subtitles", True)),
                str(getattr(video, "original_subtitle_removal_mode", "patch") or "patch"),
                _subtitle_style_items(video),
                music_signature,
                getattr(video, "output_speed", 1.0),
            )

        keys = (
            "workflow",
            "targetLanguage",
            "speechRecognitionModel",
            "translationModel",
            "ttsProvider",
            "voice",
            "speakers",
            "audioSource",
            "sourceVolume",
            "backgroundMusicVolume",
            "ttsVolume",
            "watermark",
            "originalSubtitles",
            "subtitleRemovalMode",
            "subtitleLayout",
            "backgroundMusic",
            "outputSpeed",
        )
        baseline, _count = Counter(values(video) for video in videos).most_common(1)[0]
        overrides = []
        for video in videos:
            differences = [key for key, value, expected in zip(keys, values(video), baseline) if value != expected]
            if differences:
                overrides.append(
                    {
                        "videoId": video.video_id,
                        "fileName": video.original_filename,
                        "differences": differences,
                    }
                )
        return overrides

    def apply_batch_settings_values(self, project_key: str, values: dict, replace_overrides: bool = False) -> bool:
        from haizflow.services import batch_settings
        from haizflow.services.desktop_videos import (
            set_desktop_voice_reference, set_desktop_watermark_image, set_desktop_watermark_video,
        )

        host = self._host
        if (project_key != str(host._selected_project_key or "")
                or self._video_deletions.intersection(host._batch_video_ids)):
            return False
        videos = [video for key in host._batch_video_ids if (video := video_store.get_video(key))]
        if any(host._processing_queue.contains(video.video_id) for video in videos):
            return False
        exports = getattr(host, "_video_exports", None)
        if (exports and any(job["status"] == "preparing" and job["videoId"] in host._batch_video_ids
                                   for job in exports.jobs)):
            return False
        ensure_hardware = getattr(host, "_ensure_hardware_ready_for_action", None)
        if callable(ensure_hardware) and not ensure_hardware():
            return False
        old_values = self.batch_settings_values()
        normalized = {**old_values, **values}
        if "subtitleStyle" in values and not (normalized.get("subtitleReferenceWidth")
                                                and normalized.get("subtitleReferenceHeight")):
            reference = next((video for video in videos if getattr(video, "video_width", 0)
                              and getattr(video, "video_height", 0)), None)
            if reference is not None:
                normalized.update(subtitleReferenceWidth=reference.video_width,
                                  subtitleReferenceHeight=reference.video_height)
        from haizflow.core.model_choices import project_translation_choice

        normalized["translationModel"] = project_translation_choice(
            str(normalized.get("translationModel") or "auto"),
            str(getattr(host, "_settings_processing_device", "cpu")),
            total_vram_bytes=getattr(getattr(host, "_hardware_capabilities", None), "total_vram_bytes", None))
        device = str(getattr(host, "_settings_processing_device", "cpu"))
        total_vram = getattr(getattr(host, "_hardware_capabilities", None), "total_vram_bytes", None)
        selected = [video for video in videos if getattr(video, "status", "") != "awaiting_review" and (
            replace_overrides or not batch_settings.differences(
                _batch_values_for_device(batch_settings.values_for(video), device, total_vram_bytes=total_vram),
                batch_settings.values_for_video(old_values, video),
            )
        )]
        before = {}
        before_state = {}
        changed_ids = []
        after = {}
        try:
            config = batch_settings.config_for(normalized)
            normalized["workflowMode"] = config.mode
            from haizflow.core.model_choices import gpu_choice_blocked

            if gpu_choice_blocked(str(getattr(host, "_settings_processing_device", "cpu")),
                                  recognition=config.speech_recognition_model,
                                  translation=config.translation_model, voice=config.tts_provider):
                raise ValueError("Chọn model CPU hoặc chuyển sang GPU trong Cài đặt → Chung.")
            from haizflow.core.model_choices import heavy_gpu_choice_blocked

            if heavy_gpu_choice_blocked(str(getattr(host, "_settings_processing_device", "cpu")),
                                        getattr(host, "_hardware_capabilities", None),
                                        recognition=config.speech_recognition_model,
                                        translation=config.translation_model):
                raise ValueError("GPU có dưới 5 GiB VRAM. Chọn HY-MT2 CPU Q4 trước khi áp dụng.")
            normalized["subtitleStyle"] = {**config.subtitle_style.model_dump(), "manual": config.subtitle_layout_override}
            for key in batch_settings.ASSETS:
                normalized[key] = batch_settings.stage_asset(project_key, key, str(normalized.get(key) or ""))
            config = batch_settings.config_for(normalized)
            before = {video.video_id: host._capture_video_asset_snapshot(video, preserve=True) for video in selected}
            before_state = {
                video.video_id: {field: getattr(video, field) for field in
                                ("status", "progress", "step", "resume_step", "error", "review_approved") if hasattr(video, field)}
                for video in selected
            }
            for video in selected:
                actual = batch_settings.values_for(video)
                effective = batch_settings.values_for_video(normalized, video)
                video_config = batch_settings.config_for(effective)
                changed = set(batch_settings.differences(actual, effective))
                if not changed:
                    continue
                changed_ids.append(video.video_id)
                fields = {field: getattr(video_config, field) for field in batch_settings.FIELDS.values()}
                if "workflowMode" in changed:
                    fields["review_approved"] = False
                fields.update(subtitle_style=video_config.subtitle_style, subtitle_layout_override=video_config.subtitle_layout_override,
                              source_language="auto", translator_provider=config.translator_provider)
                video_store.update_video(video.video_id, **fields)
                for key, setter in (("backgroundMusicPath", set_desktop_background_music),
                                    ("voiceReferencePath", set_desktop_voice_reference),
                                    ("watermarkImagePath", set_desktop_watermark_image),
                                    ("watermarkVideoPath", set_desktop_watermark_video)):
                    if batch_settings.asset_identity(actual.get(key)) != batch_settings.asset_identity(normalized[key]):
                        setter(video_store.get_video(video.video_id), normalized[key])
                if changed - {"workflowMode"} and video.status == "done":
                    video_store.update_video(video.video_id, status="pending", progress=0, error=None,
                                             step=BATCH_UPDATE_STEP, resume_step="reuse_unchanged")
            after = {video.video_id: host._capture_video_asset_snapshot(video_store.get_video(video.video_id), preserve=True)
                     for video in selected}
            project_store.save_batch_settings(project_key, normalized)
        except (OSError, ValueError, RuntimeError) as exc:
            rollback_errors = []
            for key in changed_ids:
                try:
                    if not host._restore_video_asset_snapshot(key, before[key]):
                        raise RuntimeError("Không thể khôi phục cài đặt video.")
                    video_store.update_video(key, **before_state[key])
                except (OSError, ValueError, RuntimeError) as rollback_exc:
                    rollback_errors.append(f"{key}: {rollback_exc}")
            if rollback_errors:
                exc = RuntimeError(str(exc) + "\nKhông thể hoàn tất khôi phục: " + "\n".join(rollback_errors))
            host._show_app_alert("Cài đặt hàng loạt", str(exc), "warning")
            return False
        if before or old_values != normalized:
            host._record_batch_asset_change(project_key, before, after,
                                            before_defaults=old_values, after_defaults=normalized)
        # The per-video editor facade may still hold pre-apply values. Detach
        # its autosave owner before reloading, otherwise leaving the batch can
        # write that stale draft back over the freshly applied shared settings.
        selected_id = str(getattr(host, "_selected_video_id", "") or "")
        if selected_id in changed_ids:
            selected = video_store.get_video(selected_id)
            workspace = getattr(host, "_project_workspace", None)
            if selected and workspace is not None:
                host._settings_owner_video_id = None
                workspace.select_video(selected)
        host.refreshVideos()
        host.batchChanged.emit()
        return True

    def apply_batch_settings(
        self,
        workflow_mode,
        target_language,
        tts_provider,
        tts_voice,
        enable_audio_separation,
        original_volume,
        background_music_volume=None,
        tts_volume=None,
        watermark_text=None,
        background_music_path=None,
        remove_original_subtitles=None,
        subtitle_style=None,
        original_subtitle_removal_mode=None,
        speech_recognition_model=None,
        speaker_mode=None,
        translation_model=None,
    ) -> bool:
        host = self._host
        ensure_hardware = getattr(host, "_ensure_hardware_ready_for_action", None)
        if callable(ensure_hardware) and not ensure_hardware():
            return False
        mode = "A"
        language = str(target_language or "vi")
        normalize_provider = getattr(host, "_normalized_tts_provider", None)
        provider = (
            normalize_provider(language, tts_provider)
            if normalize_provider
            else (str(tts_provider or "omnivoice").lower())
        )
        from haizflow.core.vieneu_voices import unsupported_language_notice

        notice = unsupported_language_notice(provider, language, getattr(host, "_settings_language", "vi"))
        if notice:
            show_alert = getattr(host, "_show_app_alert", None)
            if callable(show_alert):
                show_alert(*notice, "warning")
            else:
                QMessageBox.warning(None, *notice)
            return False
        asr_model = (
            str(speech_recognition_model or getattr(host, "_speech_recognition_model", "small") or "small")
            .strip()
            .lower()
        )
        if asr_model not in {"small", "small-cpu", "small-gpu", "large-v3-turbo"}:
            asr_model = "small"
        from haizflow.core.translation_models import normalize_translation_model

        selected_translation_model = normalize_translation_model(
            translation_model or getattr(host, "_translation_model", "auto"))
        from haizflow.core.model_choices import gpu_choice_blocked

        if gpu_choice_blocked(str(getattr(host, "_settings_processing_device", "cpu")),
                              recognition=asr_model, translation=selected_translation_model, voice=provider):
            QMessageBox.warning(None, "Đang dùng chế độ CPU", "Chọn model CPU hoặc chuyển sang GPU trong Cài đặt → Chung.")
            return False
        from haizflow.core.translation_models import GEMINI_MODELS, LOCAL_MODELS, is_api_model, translation_provider

        if selected_translation_model not in LOCAL_MODELS | GEMINI_MODELS and not is_api_model(selected_translation_model):
            return False
        capabilities = getattr(host, "_hardware_capabilities", None)
        from haizflow.core.model_choices import heavy_gpu_choice_blocked, project_translation_choice

        selected_translation_model = project_translation_choice(
            selected_translation_model, str(getattr(host, "_settings_processing_device", "cpu")),
            total_vram_bytes=getattr(capabilities, "total_vram_bytes", None))
        if heavy_gpu_choice_blocked(str(getattr(host, "_settings_processing_device", "cpu")),
                                    capabilities, recognition=asr_model,
                                    translation=selected_translation_model):
            host._show_app_alert("GPU không đủ VRAM", "GPU có dưới 5 GiB VRAM. Chọn HY-MT2 CPU Q4 trước khi áp dụng.", "warning")
            return False
        turbo_gpu_available = bool(
            getattr(host, "_settings_processing_device", "") == "gpu"
            and (
                (capabilities and capabilities.cuda_available)
                or getattr(host, "_active_processing_device", "") == "gpu"
                or runtime_profile().cuda_available
            )
        )
        if selected_translation_model == "full" and not turbo_gpu_available:
            show_alert = getattr(host, "_show_app_alert", None)
            if callable(show_alert):
                show_alert(
                    "Máy không đáp ứng",
                    "HY-MT2 GPU cần GPU NVIDIA tương thích. Hãy chọn HY-MT2 CPU.",
                    "warning",
                )
            return False
        turbo_model_ready = bool(getattr(host, "_whisper_turbo_model_ready", False))
        if asr_model == "large-v3-turbo" and (not turbo_gpu_available or not turbo_model_ready):
            show_alert = getattr(host, "_show_app_alert", None)
            message = (
                "Chưa cài Whisper Turbo hoặc gói chưa xác minh xong. "
                "Hãy cài trong Gói tài nguyên hoặc chọn Whisper Small."
                if turbo_gpu_available and not turbo_model_ready
                else "Whisper Turbo cần GPU NVIDIA tương thích. Hãy chọn Whisper Small."
            )
            if callable(show_alert):
                show_alert(
                    "Model nhận dạng",
                    message,
                    "warning",
                )
            else:
                QMessageBox.warning(
                    None,
                    "Model nhận dạng",
                    message,
                )
            return False
        try:
            voice = host._normalized_voice_for_language(language, tts_voice, provider)
        except TypeError:
            voice = host._normalized_voice_for_language(language, tts_voice)
        normalized_speaker_mode = (
            "multiple"
            if provider.startswith(("omnivoice", "vieneu"))
            and str(speaker_mode or getattr(host, "_speaker_mode", "single")).strip().lower()
            == "multiple"
            else "single"
        )
        apply_mix_volumes = background_music_volume is not None or tts_volume is not None
        background_music_volume = (
            getattr(host, "_background_music_volume", 30)
            if background_music_volume is None
            else int(background_music_volume)
        )
        tts_volume = getattr(host, "_tts_volume", 100) if tts_volume is None else int(tts_volume)
        apply_watermark = watermark_text is not None
        watermark_text = " ".join(str(watermark_text or "").split())[:80]
        apply_background_music = background_music_path is not None
        apply_original_subtitles = remove_original_subtitles is not None
        apply_removal_mode = original_subtitle_removal_mode is not None
        removal_mode = str(original_subtitle_removal_mode or "patch").strip().lower()
        if removal_mode == "inpaint":
            removal_mode = "patch"
        if removal_mode not in {"blur", "patch"}:
            removal_mode = "patch"
        apply_subtitle_style = subtitle_style is not None
        subtitle_style_payload = dict(subtitle_style or {})
        subtitle_layout_override = bool(subtitle_style_payload.pop("manual", False))
        normalized_subtitle_style = SubtitleStyle(**subtitle_style_payload) if apply_subtitle_style else None
        background_music_path = (
            os.path.abspath(str(background_music_path or "").strip()) if background_music_path else ""
        )
        if (
            apply_background_music
            and background_music_path
            and (not os.path.isfile(background_music_path) or os.path.getsize(background_music_path) <= 0)
        ):
            QMessageBox.warning(None, "Background music", "The selected background music is no longer available.")
            return False
        videos = [video for video_id in host._batch_video_ids if (video := video_store.get_video(video_id))]
        if not videos:
            QMessageBox.information(None, "Batch settings", "Add at least one video before applying settings.")
            return False
        if any(host._processing_queue.contains(video.video_id) for video in videos):
            QMessageBox.information(
                None,
                "Batch settings",
                "Pause the batch before changing settings for every video.",
            )
            return False

        project_key_value = str(getattr(host, "_selected_project_key", "") or "")
        snapshot_for = getattr(host, "_video_settings_snapshot", lambda _video: {})
        asset_snapshot_for = getattr(host, "_capture_video_asset_snapshot", None)
        if apply_background_music and callable(asset_snapshot_for):
            history_before = {
                video.video_id: asset_snapshot_for(video, preserve=True)
                for video in videos
            }
        else:
            history_before = {video.video_id: snapshot_for(video) for video in videos}

        updated = 0
        for video in videos:
            video_id = video.video_id
            changes = {
                "mode": mode,
                "source_language": "auto",
                "target_language": language,
                "speech_recognition_model": asr_model,
                "translation_model": selected_translation_model,
                "translator_provider": translation_provider(selected_translation_model),
                "tts_provider": provider,
                "tts_voice": voice,
                "speaker_mode": normalized_speaker_mode,
                "enable_audio_separation": bool(enable_audio_separation),
                "original_video_volume": max(0, min(100, int(original_volume))),
            }
            if apply_mix_volumes:
                changes.update(
                    background_music_volume=max(0, min(100, background_music_volume)),
                    tts_volume=max(0, min(100, tts_volume)),
                )
            if apply_watermark:
                changes["watermark_text"] = watermark_text
            if apply_original_subtitles:
                changes["remove_original_subtitles"] = bool(remove_original_subtitles)
            if apply_removal_mode:
                changes["original_subtitle_removal_mode"] = removal_mode
            if normalized_subtitle_style is not None:
                previous_style = getattr(video, "subtitle_style", None) or SubtitleStyle()
                changes["subtitle_style"] = SubtitleStyle(**{
                    **previous_style.model_dump(), **subtitle_style_payload,
                })
                changes["subtitle_layout_override"] = subtitle_layout_override
            settings_changed = any(getattr(video, name, None) != value for name, value in changes.items())
            old_music = str((getattr(video, "files", None) or {}).get("background_music") or "")
            music_changed = apply_background_music and (
                os.path.normcase(os.path.abspath(old_music)) if old_music else ""
            ) != (os.path.normcase(background_music_path) if background_music_path else "")
            if apply_background_music:
                try:
                    set_desktop_background_music(video, background_music_path)
                except (OSError, RuntimeError, ValueError) as exc:
                    QMessageBox.warning(
                        None, "Background music", f"Could not apply background music to every video: {exc}"
                    )
                    return False
            if getattr(video, "status", "") == "done" and (settings_changed or music_changed):
                changes.update(status="pending", progress=0, error=None, step=BATCH_UPDATE_STEP,
                               resume_step="reuse_unchanged", step_detail="")
            video_store.update_video(video_id, **changes)
            updated += 1
        if not updated:
            QMessageBox.information(None, "Batch settings", "Add at least one video before applying settings.")
            return False
        if apply_background_music:
            try:
                project_root = project_store.project_root_for_key(project_key_value)
                draft_assets = os.path.abspath(os.path.join(project_root, ".batch-assets"))
                shutil.rmtree(draft_assets, ignore_errors=True)
            except (OSError, ValueError):
                pass
        record_batch = getattr(
            host,
            "_record_batch_asset_change" if apply_background_music else "_record_batch_settings_change",
            None,
        )
        if callable(record_batch):
            if apply_background_music and callable(asset_snapshot_for):
                history_after = {
                    video.video_id: asset_snapshot_for(
                        video_store.get_video(video.video_id) or video,
                        preserve=True,
                    )
                    for video in videos
                }
            else:
                history_after = {
                    video.video_id: snapshot_for(video_store.get_video(video.video_id) or video)
                    for video in videos
                }
            record_batch(project_key_value, history_before, history_after)
        host.refreshVideos()
        host.batchChanged.emit()
        return True

    def load_batch_settings(self) -> None:
        self._sync_host_with_batch_settings()

    def _sync_host_with_batch_settings(self) -> None:
        host = self._host
        values = self.batch_settings_values()
        host._workflow_mode = values["workflowMode"]
        host._target_language = values["targetLanguage"]
        host._speech_recognition_model = values["speechRecognitionModel"]
        host._translation_model = values["translationModel"]
        host._gemini_translation_instructions = str(values.get("geminiTranslationInstructions") or "")
        host._gemini_translation_glossary = str(values.get("geminiTranslationGlossary") or "")
        host._gemini_translation_style = str(values.get("geminiTranslationStyle") or "balanced")
        host._translation_reasoning_effort = str(values.get("translationReasoningEffort") or "")
        signal = getattr(host, "geminiGuidanceChanged", None)
        if signal is not None:
            signal.emit()
        host._tts_provider = values["ttsProvider"]
        host._tts_voice = values["ttsVoice"]
        host._speaker_mode = values["speakerMode"]
        host._enable_audio_separation = values["enableAudioSeparation"]
        host._output_format = values.get("outputFormat", "keep_ratio")
        host._output_speed = values.get("outputSpeed", 1.0)
        host._original_volume = values["originalVolume"]
        host._background_music_volume = values["backgroundMusicVolume"]
        host._tts_volume = values["ttsVolume"]
        host._watermark_text = values["watermarkText"]
        host._watermark_moving = bool(values.get("watermarkMoving", True))
        host._watermark_position = dict(values.get("watermarkPosition") or {})
        if (signal := getattr(host, "watermarkStyleChanged", None)) is not None:
            signal.emit()
        host._remove_original_subtitles = values["removeOriginalSubtitles"]
        host._original_subtitle_removal_mode = values["originalSubtitleRemovalMode"]
        host._original_subtitle_region_override = dict(values.get("originalSubtitleRegion") or {})
        subtitle_style = dict(values["subtitleStyle"])
        host._subtitle_layout_override = bool(subtitle_style.pop("manual", False))
        host._subtitle_style = SubtitleStyle(**subtitle_style)
        host._background_music_path = str(values.get("backgroundMusicPath") or "")
        host.workflowModeChanged.emit()
        host.targetLanguageChanged.emit()
        host.speechRecognitionModelChanged.emit()
        host.translationModelChanged.emit()
        host.ttsProviderChanged.emit()
        host.ttsProviderOptionsChanged.emit()
        host.ttsVoiceChanged.emit()
        host.ttsVoiceOptionsChanged.emit()
        host.speakerModeChanged.emit()
        host.enableAudioSeparationChanged.emit()
        host.outputFormatChanged.emit()
        host.outputSpeedChanged.emit()
        host.originalVolumeChanged.emit()
        host.backgroundMusicVolumeChanged.emit()
        host.ttsVolumeChanged.emit()
        host.watermarkTextChanged.emit()
        host.subtitleSettingsChanged.emit()
        host.backgroundMusicChanged.emit()

    def save_selected_video_settings(self) -> bool:
        return self._persist_selected_video_settings(log_change=True)

    def persist_selected_video_settings(self, expected_video_id: str = "") -> bool:
        """Persist an edited selected video without adding a noisy log entry.

        The setup panel is shared by single projects and per-video batch
        editing.  Keeping this method batch-only meant a user could change the
        subtitle-removal setting or manual layout on a completed single video,
        leave the page, and still open an export made with the earlier setup.
        Store the draft for both project types as soon as the editor settles;
        rendering remains an explicit action.
        """
        return self._persist_selected_video_settings(
            log_change=False,
            expected_video_id=str(expected_video_id or ""),
        )

    def _persist_selected_video_settings(self, *, log_change: bool, expected_video_id: str = "") -> bool:
        host = self._host
        if self.is_deleting(str(getattr(host, "_selected_project_key", "") or "")):
            return False
        selected_video_id = str(host._selected_video_id or "")
        if selected_video_id in self._video_deletions or (expected_video_id and expected_video_id != selected_video_id):
            return False
        settings_owner = getattr(host, "_settings_owner_video_id", None)
        if settings_owner is not None and str(settings_owner or "") != selected_video_id:
            return False
        video = video_store.get_video(host._selected_video_id) if host._selected_video_id else None
        if not video or host._processing_queue.contains(video.video_id):
            return False
        snapshot_for = getattr(host, "_video_settings_snapshot", None)
        snapshot = snapshot_for(video) if callable(snapshot_for) else {}
        apply_batch_draft = getattr(host, "_apply_batch_video_draft", None)
        if getattr(video, "project_type", "") == "batch" and callable(apply_batch_draft):
            if not apply_batch_draft(video):
                return True
        else:
            host._apply_setup_to_video(video)
        refreshed = video_store.get_video(video.video_id)
        if refreshed and callable(snapshot_for) and snapshot == snapshot_for(refreshed):
            return True
        if refreshed:
            record = getattr(host, "_record_video_settings_change", None)
            if callable(record):
                record(video.video_id, snapshot, snapshot_for(refreshed) if callable(snapshot_for) else {})
        if log_change:
            video_store.log_to_video(video.video_id, "Per-video dubbing settings saved.")
        update_changed = getattr(host, "_apply_video_metadata_changes", None)
        if not callable(update_changed) or not update_changed({video.video_id}):
            host.refreshVideos()
            host.selectedVideoChanged.emit()
        if video.project_type == "batch":
            host.batchChanged.emit()
        return True

    def stop_batch(self, *, confirm: bool = True) -> None:
        host = self._host
        if not host.isBatchRunning:
            return
        if confirm:
            project = getattr(host, "_selected_project_key", "")
            vi = getattr(host, "_settings_language", "vi") == "vi"
            answer = QMessageBox.question(None, "Tạm dừng hàng loạt?" if vi else "Pause batch processing?",
                ("Tạm dừng video đang chạy và các video đang chờ? Bạn có thể tiếp tục sau." if vi
                 else "Pause the current video and the waiting videos? You can resume later."),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if (answer != QMessageBox.StandardButton.Yes or getattr(host, "_selected_project_key", "") != project
                    or not host.isBatchRunning):
                return
        host._batch_stop_requested = True
        active_video_id, waiting_video_ids = host._processing_queue.detach_pending(host._batch_video_ids)
        # Remove waiting items first so the worker cannot promote the next one
        # while the active subprocess tree is winding down.
        for video_id in waiting_video_ids:
            video = video_store.get_video(video_id)
            if video:
                video_store.update_video(
                    video_id,
                    status="paused",
                    error=None,
                    step="paused",
                    resume_step=video.resume_step or "",
                    step_detail=BATCH_WAITING_PAUSE,
                )
                video_store.log_to_video(video_id, "Paused while waiting in the batch queue.")
        if active_video_id in host._batch_video_ids:
            active_video = video_store.get_video(active_video_id)
            if active_video and active_video.status in {"pending", "processing"}:
                resume_step = active_video.step
                pause_video(active_video_id)
                # The worker may have completed while its child processes
                # were stopping. A successful/failed/review result wins.
                current = video_store.get_video(active_video_id)
                if current and current.status in {"pending", "processing", "paused"}:
                    video_store.update_video(
                        active_video_id,
                        status="paused",
                        error=None,
                        step="paused",
                        resume_step=(current.resume_step or resume_step) if current.status == "paused" else resume_step,
                        step_detail=f"Paused during {resume_step or 'startup'}",
                    )
                    video_store.log_to_video(active_video_id, "Batch pause requested. Active subprocesses were stopped safely.")
        host._refresh_batch_model()
        host.batchChanged.emit()
        selected = getattr(host, "_selected_video_id", None)
        if selected and selected in {*waiting_video_ids, active_video_id}:
            host._selected_video_snapshot = None
            host.selectedVideoChanged.emit()

    def clear_batch(self) -> None:
        host = self._host
        if host.isBatchRunning:
            return
        host._batch_video_ids = []
        host._refresh_batch_model()
        host.batchChanged.emit()

    def delete_current_batch(self) -> None:
        self.delete_current_project()

    def start_video(self) -> None:
        host = self._host
        if not host._video_path.strip():
            QMessageBox.critical(None, "Missing video", "Please choose an input video.")
            return
        if not self._resources_ready(host):
            return
        try:
            video = self._create_video(host._video_path, host._build_config())
        except Exception as exc:
            QMessageBox.critical(None, "Cannot start project", str(exc))
            return
        host._assign_project_thumbnail(video)
        host._selected_video_id = video.video_id
        host._settings_owner_video_id = video.video_id
        host._background_music_path = str((video.files or {}).get("background_music") or "")
        host._replace_logs(host._read_video_logs(video.video_id))
        host.selectedVideoChanged.emit()
        host.backgroundMusicChanged.emit()
        host.logsChanged.emit()
        host.refreshVideos()
        host._enqueue_video(video.video_id)

    def process_for_export(self, video_id: str, *, reuse_unchanged: bool = False) -> bool:
        """Start a fresh run or explicitly re-evaluate signed stage checkpoints."""
        host = self._host
        video = video_store.get_video(video_id)
        if (not video or video.project_type not in {"single", "batch"}
                or video_id != str(host._selected_video_id or "")
                or video_id != str(host._settings_owner_video_id or "")
                or host._processing_queue.contains(video_id) or video.status == "processing"):
            return False
        host._apply_setup_to_video(video)
        video = video_store.get_video(video_id)
        if not self._resources_ready(host, video):
            return False
        from haizflow.pipeline.process_registry import prepare_video_resume

        try:
            if reuse_unchanged:
                video_store.validate_video_restart(video_id)
                if video_store.update_video(video_id, status="pending", step="queued",
                                            resume_step="reuse_unchanged", error=None) is None:
                    return False
            elif video_store.prepare_video_restart(video_id) is None:
                return False
        except (OSError, RuntimeError, ValueError) as exc:
            host.appAlertRequested.emit("Không thể xử lý lại", str(exc), "error")
            return False
        # Clear cancellation after the fresh workspace has been prepared;
        # this does not set a checkpoint/resume hint in video metadata.
        prepare_video_resume(video_id)
        queued = bool(host._enqueue_video(video_id))
        if queued:
            host.selectedVideoChanged.emit()
            host.refreshVideos()
        elif reuse_unchanged:
            current = video_store.get_video(video_id)
            if (current and current.status == "pending" and current.resume_step == "reuse_unchanged"
                    and not host._processing_queue.contains(video_id)):
                video_store.update_video(video_id, status=video.status, step=video.step, step_detail=video.step_detail,
                                         resume_step=video.resume_step, error=video.error)
        return queued

    def start_project_video(self) -> bool:
        host = self._host
        if not host._video_path.strip():
            QMessageBox.critical(None, "Missing video", "Please choose an input video.")
            return False
        if not host._project_name.strip():
            QMessageBox.warning(None, "Project name", "Enter a project name.")
            return False
        if not host._project_directory.strip():
            QMessageBox.warning(None, "Project storage location", "Choose a location for this project.")
            return False
        selected_video = video_store.get_video(host._selected_video_id) if host._selected_video_id else None
        if not self._resources_ready(host, selected_video):
            return False
        if selected_video and host._processing_queue.contains(selected_video.video_id):
            host._status_message = "This video is already waiting or processing."
            host.statusMessageChanged.emit()
            return False
        if selected_video and selected_video.status == "pending":
            host._apply_setup_to_video(selected_video, review_approved=False)
            video_store.log_to_video(selected_video.video_id, "Processing requested for the imported video.")
            host._enqueue_video(selected_video.video_id)
            host.selectedVideoChanged.emit()
            host.refreshVideos()
            return True
        if selected_video:
            return False
        try:
            video = self._create_video(
                host._video_path,
                host._build_config(),
                project_name=host._project_name,
                project_directory=host._project_directory,
                project_key_value=host._selected_project_key,
            )
        except Exception as exc:
            QMessageBox.critical(None, "Cannot create project", str(exc))
            return False
        host._assign_project_thumbnail(video)
        host._selected_video_id = video.video_id
        host._settings_owner_video_id = video.video_id
        host._background_music_path = str((video.files or {}).get("background_music") or "")
        host._replace_logs(host._read_video_logs(video.video_id))
        host.selectedVideoChanged.emit()
        host.backgroundMusicChanged.emit()
        host.logsChanged.emit()
        host.refreshVideos()
        host._enqueue_video(video.video_id)
        return True

    def stop_video(self, *, confirm: bool = True) -> None:
        host = self._host
        selected_video_id = host._selected_video_id
        if not selected_video_id or not host._processing_queue.contains(selected_video_id):
            return
        selected_video = video_store.get_video(selected_video_id)
        if not selected_video:
            return
        if host.isSelectedBatchVideo:
            self.stop_batch()
            return
        # The Manual inspector's Pause button is already an explicit request.
        # The synchronous confirmation runs a nested QML/Qt event loop before
        # cancellation. It can outlive a rebuilt inspector; avoid that extra
        # round trip for this explicit, non-destructive Manual action.
        if confirm and getattr(selected_video, "project_type", "single") != "manual" and (
            QMessageBox.question(None, "Pause video", "Pause this video? You can resume it later from Projects.")
            != QMessageBox.StandardButton.Yes
        ):
            return
        active_id, waiting_ids = host._processing_queue.detach_pending([selected_video_id])
        if selected_video_id in waiting_ids:
            video_store.update_video(
                selected_video_id, status="paused", error=None, step="paused",
                resume_step=selected_video.resume_step or "starting",
                step_detail="Paused while waiting in the processing queue",
            )
            video_store.log_to_video(selected_video_id, "Paused while waiting in the processing queue.")
            host.selectedVideoChanged.emit()
            host.refreshVideos()
            return
        if active_id != selected_video_id:
            return
        selected_video = video_store.get_video(selected_video_id) or selected_video
        resume_step = selected_video.step
        pause_video(selected_video_id)
        video_store.update_video(
            selected_video_id,
            status="paused",
            error=None,
            step="paused",
            resume_step=resume_step,
            step_detail=f"Paused during {resume_step or 'startup'}",
        )
        video_store.log_to_video(selected_video_id, "Pause requested. Active subprocesses were stopped.")
        host.selectedVideoChanged.emit()
        host.refreshVideos()

    def resume_selected_video(self) -> None:
        from haizflow.services.processing_resume import legacy_batch_gemini_failure

        host = self._host
        video_id = str(host._selected_video_id or "")
        video = video_store.get_video(video_id) if video_id else None
        if (video and getattr(video, "project_type", "") == "batch"
                and (video.status == "paused" or legacy_batch_gemini_failure(video))):
            vi = getattr(host, "_settings_language", "vi") == "vi"
            answer = QMessageBox.question(None, "Tiếp tục xử lý video?" if vi else "Resume this video?",
                ("Dùng cài đặt hiện tại của video và chỉ xử lý lại các bước không còn khớp." if vi
                 else "Use the current video settings and rerun only stages that no longer match."),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes or video_id != host._selected_video_id:
                return
        self.resume_video(video_id)

    def resume_video(self, video_id: str) -> bool:
        from haizflow.services.processing_resume import can_resume, legacy_batch_gemini_failure

        host = self._host
        video = video_store.get_video(video_id) if video_id else None
        if (not video or (video.status != "paused" and not legacy_batch_gemini_failure(video))
                or host._processing_queue.contains(video.video_id)):
            return False
        if (getattr(video, "project_type", "") == "batch"
                and getattr(host, "_settings_owner_video_id", "") == video_id
                and getattr(host, "_selected_video_id", "") == video_id):
            self.persist_selected_video_settings(video_id)
            video = video_store.get_video(video_id)
            if not video or (video.status != "paused" and not legacy_batch_gemini_failure(video)):
                return False

        if not can_resume(host, video):
            return False
        if not self._resources_ready(host, video):
            return False
        # enqueue_video owns the paused -> queued transition because it must
        # first clear both process-registry pause and cancellation flags.
        # Pre-writing "pending" here used to skip that cleanup and strand the
        # resumed worker in a permanently cancelled state.
        if host._enqueue_video(video.video_id):
            video_store.log_to_video(video.video_id, "Resumed from the saved processing state.")
            host.selectedVideoChanged.emit()
            return True
        return False

    def restart_selected_video(self, *, confirm: bool = True) -> None:
        host = self._host
        video = video_store.get_video(host._selected_video_id) if host._selected_video_id else None
        if (
            not video
            or video.status not in {"paused", "awaiting_review", "done", "failed", "cancelled"}
            or host._processing_queue.contains(video.video_id)
        ):
            return
        if host._device_switching:
            QMessageBox.information(
                None, "Processing device", "Wait for the processing device to finish switching before restarting."
            )
            return
        if not self._resources_ready(host, video):
            return
        if confirm and (
            QMessageBox.question(None, "Restart video", "Apply the current dubbing setup and restart this project?")
            != QMessageBox.StandardButton.Yes
        ):
            return
        settings_owner = getattr(host, "_settings_owner_video_id", None)
        if settings_owner is not None and str(settings_owner or "") != video.video_id:
            host._show_app_alert(
                "Settings are still loading",
                "Reopen this video before restarting so its own settings are used.",
                "warning",
            )
            return
        host._apply_setup_to_video(video, review_approved=False)
        restarted = video_store.prepare_video_restart(video.video_id)
        if not restarted:
            return
        video_store.log_to_video(
            restarted.video_id,
            f"Restart requested with the latest dubbing setup; processing device: {getattr(host, '_settings_processing_device', 'cpu')}.",
        )
        host._enqueue_video(restarted.video_id)
        host.selectedVideoChanged.emit()

    def approve_translation_review(self, payload: str, *, continue_processing: bool = True) -> bool:
        host = self._host
        video = video_store.get_video(host._selected_video_id) if host._selected_video_id else None
        editable_states = {"awaiting_review", "manual_ready", "done"}
        if not continue_processing:
            editable_states.add("paused")
        contains = getattr(getattr(host, "_processing_queue", None), "contains", None)
        if not video or video.status not in editable_states or callable(contains) and contains(video.video_id):
            return False
        previous_segments: list[dict] = []
        try:
            segments = _validated_review_segments(payload)
            transcript_path = (video.files or {}).get("transcript_json")
            if not isinstance(transcript_path, str) or not transcript_path.strip():
                raise ValueError("Video metadata is missing its translation-review path.")
            try:
                with open(transcript_path, encoding="utf-8") as transcript_file:
                    previous_value = json.load(transcript_file)
                if isinstance(previous_value, list):
                    previous_segments = previous_value
            except (OSError, json.JSONDecodeError):
                previous_segments = []
            if getattr(video, "project_type", "single") == "manual":
                from haizflow.pipeline.manual_tools import publish_edited_subtitles

                publish_edited_subtitles(video.video_id, segments)
            else:
                _write_json_atomic(transcript_path, segments)
            draft_path = str((video.files or {}).get("translation_review_draft") or "")
            if draft_path:
                Path(draft_path).unlink(missing_ok=True)
                files = dict(video.files or {})
                files.pop("translation_review_draft", None)
                video_store.update_video(video.video_id, files=files)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            host._show_app_alert(
                "Could not approve subtitles",
                str(exc),
                "warning",
            )
            return False
        def normalized_text(item: dict) -> str:
            return " ".join(str(item.get("text", "") or "").split())
        same_segment_count = len(previous_segments) == len(segments)
        text_changed = not same_segment_count or any(
            normalized_text(item) != normalized_text(previous_segments[index])
            for index, item in enumerate(segments)
        )
        timing_changed = not same_segment_count or any(
            abs(float(item.get("start", 0) or 0) - float(previous_segments[index].get("start", 0) or 0))
            >= 0.001
            or abs(float(item.get("end", 0) or 0) - float(previous_segments[index].get("end", 0) or 0))
            >= 0.001
            for index, item in enumerate(segments)
        )
        checkpoints = dict(getattr(video, "checkpoints", {}) or {})
        if getattr(video, "project_type", "single") == "manual":
            stage_order = ["translation", "subtitles", "voice", "timeline", "render"]
            completed = set(getattr(video, "manual_completed_stages", []) or [])
            completed.add("translation")
            invalidated = set()
            if text_changed:
                invalidated.update({"subtitles", "voice", "timeline", "render"})
            elif timing_changed:
                # Existing per-line voice files remain valid. Only their
                # placement/tempo and the final render must be rebuilt.
                invalidated.update({"timeline", "render"})
            completed.difference_update(invalidated)
            for stage in invalidated:
                checkpoints.pop(stage, None)
            durable_stages = [stage for stage in stage_order if stage in completed]
            completed_stage = durable_stages[-1]
            stage_progress = {
                "translation": 62,
                "subtitles": 64,
                "voice": 82,
                "timeline": 87,
                "render": 100,
            }
            video_store.update_video(
                video.video_id,
                review_approved=True,
                status="manual_ready",
                progress=stage_progress[completed_stage],
                step=f"manual_{completed_stage}",
                resume_step="",
                runtime_recovery_step="",
                checkpoints=checkpoints,
                step_detail="Edited subtitles saved",
                manual_target_stage="",
                manual_target_tool="",
                manual_completed_stage=completed_stage,
                manual_completed_stages=durable_stages,
            )
            video_store.log_to_video(
                video.video_id,
                f"Manual subtitles saved with {len(segments)} segments; invalidated modules: "
                f"{', '.join(stage for stage in stage_order if stage in invalidated) or 'none'}.",
            )
            host.refreshVideos()
            host.selectedVideoChanged.emit()
            return True
        # Review replaces only downstream work; the original transcript and
        # its source identity still belong to this translation.
        checkpoints = {name: checkpoints[name] for name in (
            "translation", "recognition", "recognition_language", "source_observation",
        ) if checkpoints.get(name)}
        elapsed_updates = {}
        if video.status == "done":
            # A post-processing subtitle correction is a new downstream pass,
            # not a continuation of the original full pipeline duration.
            elapsed_updates = {
                "processing_elapsed_seconds": 0.0,
                "started_at": None,
                "estimated_remaining_seconds": None,
            }
        video_store.update_video(
            video.video_id,
            review_approved=True,
            status="pending" if continue_processing else "paused",
            step="queued" if continue_processing else "creating_subtitle",
            resume_step="creating_subtitle",
            runtime_recovery_step="",
            checkpoints=checkpoints,
            step_detail="Queued to create dub" if continue_processing else "Edited subtitles saved; processing not started",
            **elapsed_updates,
        )
        video_store.log_to_video(
            video.video_id,
            f"Translation review approved with {len(segments)} edited segments. "
            + ("Added to the processing queue." if continue_processing else "Saved without starting processing."),
        )
        if continue_processing:
            host._enqueue_video(video.video_id)
        elif text_changed or timing_changed:
            from haizflow.services import manual_artifacts

            manual_artifacts.deactivate(video.video_id, {"export", "visual_proxy"})
        host.selectedVideoChanged.emit()
        return True

    def save_translation_review_draft(self, payload: str) -> bool:
        host = self._host
        video = video_store.get_video(host._selected_video_id) if host._selected_video_id else None
        if not video or video.status not in {"awaiting_review", "manual_ready", "done"}:
            return False
        try:
            segments = _validated_review_segments(payload)
            draft_path = os.path.join(video_store.get_video_dir(video.video_id), "translation-review-draft.json")
            _write_json_atomic(draft_path, segments)
            files = dict(video.files or {})
            files["translation_review_draft"] = draft_path
            video_store.update_video(video.video_id, files=files)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            host._show_app_alert(
                "Could not save subtitle draft",
                str(exc),
                "warning",
            )
            return False
        host._status_message = "Translation-review draft saved."
        host.statusMessageChanged.emit()
        video_store.log_to_video(video.video_id, f"Translation review draft saved with {len(segments)} segments.")
        return True

    def delete_selected_video(self) -> None:
        host = self._host
        if not host._selected_video_id:
            QMessageBox.information(None, "No video selected", "Select a video in this batch first.")
            return
        video_id = host._selected_video_id
        video = video_store.get_video(video_id)
        label = video.original_filename if video else video_id
        if (
            QMessageBox.question(
                None,
                "Remove video",
                f"Remove this video from the batch project and delete its generated files?\n\n{label}\n\n"
                "If it is running, it will be stopped first.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        if video and (video.status == "processing" or host._processing_queue.active_video_id == video_id):
            cancel_video(video_id)
            video_store.update_video(video_id, status="cancelled", error=None, step="cancelled")
        host._deleted_video_ids.add(video_id)
        host._processing_queue.discard(video_id)
        try:
            deleted = video_store.delete_video(video_id)
            if video:
                host._remove_empty_batch_output_parents(video)
                video_store.cleanup_batch_project_orphans(host._selected_project_key)
        except Exception as exc:
            QMessageBox.critical(None, "Delete failed", str(exc))
            return
        if not deleted:
            QMessageBox.information(None, "Already removed", "Video data was already removed.")
        if video_id in host._batch_video_ids:
            host._batch_video_ids.remove(video_id)
            host._refresh_batch_model()
            host.batchChanged.emit()
        host._selected_video_id = None
        host._settings_owner_video_id = None
        host._clear_logs()
        host.selectedVideoChanged.emit()
        host.logsChanged.emit()
        host.refreshVideos()
        host.videoDeleted.emit()

    def delete_current_project(self) -> None:
        host = self._host
        if not host.hasOpenProject:
            QMessageBox.information(None, "Delete project", "Select a project first.")
            return
        key = host._selected_project_key
        project = dict(getattr(host, "_project_summaries_by_key", {}).get(key) or {
            "key": key, "project_name": host._project_name,
            "project_type": host._project_type,
        })
        self.delete_project_summary(project)

    def rename_project(self, key: str, name: str) -> bool:
        host = self._host
        if self.is_deleting(key):
            return False
        project = project_store.get_project(str(key or ""))
        if not project:
            return False
        videos = [video for video in video_store.list_videos() if host._video_project_key(video) == key]
        busy = any(host._processing_queue.contains(video.video_id) or video.status == "processing" for video in videos)
        if project["project_type"] == "download":
            busy = busy or host._media_downloader.has_project_work(key)
        if project["project_type"] == "publish":
            busy = busy or host._tiktok_publisher.has_project_work(key)
        vi = getattr(host, "_settings_language", "vi") == "vi"
        if busy:
            host.appAlertRequested.emit(
                "Chưa thể đổi tên" if vi else "Cannot rename yet",
                "Chờ tác vụ của dự án hoàn tất hoặc tạm dừng trước khi đổi tên." if vi
                else "Wait for the project's task to finish or pause it before renaming.", "info",
            )
            return False
        try:
            updated = project_store.rename_project_by_key(key, name)
        except (OSError, RuntimeError, ValueError):
            host.appAlertRequested.emit(
                "Không thể đổi tên" if vi else "Cannot rename project",
                "Kiểm tra tên dự án (tối đa 120 ký tự, không dùng ký tự cấm của Windows), quyền ghi thư mục và trạng thái tác vụ. Dữ liệu dự án vẫn được giữ nguyên."
                if vi else "Check the project name (120 characters maximum, no reserved Windows characters), folder write permissions and task status. Project data is unchanged.",
                "warning",
            )
            return False
        if host._selected_project_key == key:
            host._project_name = updated["project_name"]
            host.projectSetupChanged.emit()
            host.selectedVideoChanged.emit()
        host.refreshVideos()
        return True

    def delete_project_summary(self, project: dict) -> bool:
        """Delete the exact project represented by a browser row.

        Context-menu deletion must not first open the row: opening updates its
        activity timestamp and can re-sort the proxy model before the command
        finishes. Resolve the project once, then operate on its stable key.
        """
        project = dict(project or {})
        project_key = str(project.get("key") or "")
        project_name = str(project.get("project_name") or "")
        if not self._project_can_be_deleted(project):
            return False

        project_videos = self._project_videos_for_delete(project)
        suffix = "" if not project_videos else f"\n\nDự án có {len(project_videos)} video và các tệp đã tạo."
        queued = False
        self._deletion_dialog_state("confirming")
        try:
            if QMessageBox.question(
                None,
                "Xóa dự án",
                f"Xóa dự án '{project_name}' và toàn bộ tệp trong thư mục dự án?{suffix}",
            ) != QMessageBox.StandardButton.Yes:
                return False
            if not self._project_can_be_deleted(project):
                return False
            queued = self._delete_confirmed_project(project, project_videos)
            return queued
        finally:
            if not queued or not self.is_deleting(project_key):
                self._deletion_dialog_state("finished")

    def _project_can_be_deleted(self, project: dict, *, notify: bool = True) -> bool:
        host = self._host
        key, kind = project.get("key"), project.get("project_type")
        if not key or self.is_deleting(key):
            return False
        assembly = getattr(host, "_main_assembly", None)
        message = ""
        if assembly is not None and assembly.project_key == key:
            message = "Hãy hủy hoặc chờ chuẩn bị bản ghép hoàn tất."
        elif kind == "download" and host._media_downloader.has_project_work(key):
            message = "Hãy hủy hoặc chờ các tác vụ tải xuống hoàn tất."
        elif kind == "publish" and host._tiktok_publisher.has_project_work(key):
            message = "Hãy chờ tác vụ đăng hoặc nhập video hoàn tất."
        if notify and message:
            host.appAlertRequested.emit("Không thể xóa dự án", message, "info")
        return not message

    def delete_confirmed_projects(self, projects: list[dict]) -> bool:
        host = self._host
        entries = [(project, self._project_videos_for_delete(project)) for project in projects]
        if not entries:
            return False
        if any(not self._project_can_be_deleted(project, notify=False)
               or any(video.status == "processing" or host._processing_queue.contains(video.video_id)
                      for video in videos)
               for project, videos in entries):
            vi = getattr(host, "_settings_language", "vi") == "vi"
            host.appAlertRequested.emit(
                "Chưa thể xóa các dự án" if vi else "Cannot delete projects yet",
                "Bỏ chọn dự án đang có tác vụ, hoặc chờ tác vụ kết thúc rồi thử lại." if vi
                else "Deselect projects with active tasks, or wait for those tasks to finish and try again.",
                "info",
            )
            return False
        try:
            if not all(self._prepare_project_delete(project, videos) for project, videos in entries):
                return False
            return self._queue_project_deletions(entries)
        except Exception as exc:
            host.appAlertRequested.emit("Xóa dự án thất bại", str(exc), "error")
            return False

    def _delete_confirmed_project(self, project: dict, project_videos: list) -> bool:
        try:
            return (self._prepare_project_delete(project, project_videos)
                    and self._queue_project_delete(project, project_videos))
        except Exception as exc:
            self._host.appAlertRequested.emit("Xóa dự án thất bại", str(exc), "error")
            return False

    def _prepare_project_delete(self, project: dict, project_videos: list) -> bool:
        host = self._host
        project_key = project["key"]
        if not self._stop_project_processing(project_videos):
            return False
        subtitle_model = getattr(host, "_manual_subtitles", None)
        if (getattr(subtitle_model, "video_id", "") in {video.video_id for video in project_videos}
                and "saving" in getattr(subtitle_model, "_states", {}).values()):
            host.appAlertRequested.emit("Chưa thể xóa dự án", "Chờ lưu phụ đề hoàn tất rồi thử lại.", "info")
            return False
        if not self._stop_project_url_download(project_key):
            host.appAlertRequested.emit("Chưa thể xóa dự án", "Đang dừng tải hoặc nhập video. Hãy thử lại sau ít giây.", "info")
            return False
        if not host._channel_importer.cancel_project(project_key, timeout_seconds=0.0):
            host.appAlertRequested.emit(
                "Chưa thể xóa dự án",
                "Tác vụ tải kênh đang dừng. Hãy thử lại sau ít giây.",
                "info",
            )
            return False
        for session_id, target in tuple(host._channel_import_targets.items()):
            if target.get("project_key") == project_key:
                host._channel_import_targets.pop(session_id, None)
        self._release_project_preview(project_key, project_videos)
        return True
