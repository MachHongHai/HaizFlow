"""Independent render-to-user-copy jobs. No copy result mutates pipeline status."""

import errno
import queue
import threading
from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, QTimer, Signal

from haizflow.desktop.localization import QFileDialog, QMessageBox, native_media_dialog_directory
from haizflow.desktop.media import thumbnail_source
from haizflow.services import desktop_settings, video_store
from haizflow.services.video_export import (
    EXPORT_PRESETS, ExportCancelled, adopt_legacy_render, batch_filename, current_render, destination_identity,
    export_video, legacy_render_owned, preset_settings,
    suggested_export_filename, validate_batch_export_destinations, validate_export_destination,
)

_ACTIVE_JOB_STATES = {"preparing", "rendering", "exporting", "pending"}
_TERMINAL_JOB_STATES = {"done", "failed", "cancelled"}


class ExportJobModel(QAbstractListModel):
    JobRole = Qt.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def roleNames(self):
        return {self.JobRole: b"job"}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if index.isValid() and role == self.JobRole and 0 <= index.row() < len(self._rows):
            return dict(self._rows[index.row()])
        return None

    def sync(self, jobs):
        # An export's identity includes its destination; progress updates only
        # touch that row, retaining the view's delegates and scroll position.
        keys = lambda rows: [(row.get("videoId"), row.get("path")) for row in rows]
        if keys(jobs) != keys(self._rows):
            self.beginResetModel()
            self._rows = [dict(job) for job in jobs]
            self.endResetModel()
            return
        for row, job in enumerate(jobs):
            if self._rows[row] != job:
                self._rows[row] = dict(job)
                self.dataChanged.emit(self.index(row), self.index(row), [self.JobRole])


def export_job_summary(jobs):
    result = dict(count=len(jobs), done=0, failed=0, cancelled=0, waiting=False, activeJob={}, activeVideoIds=[])
    for job in jobs:
        status = job.get("status")
        if status in _TERMINAL_JOB_STATES:
            result[status] += 1
        if status in {"paused", "awaiting_review"}:
            result["waiting"] = True
        if status in _ACTIVE_JOB_STATES:
            result["activeVideoIds"].append(job.get("videoId"))
            if not result["activeJob"] or (result["activeJob"].get("queued") and not job.get("queued")):
                result["activeJob"] = dict(job)
    return result


class VideoExportController(QObject):
    batchConflictsReady = Signal(int, "QVariantMap", str)

    def __init__(self, host, *, copier=export_video):
        super().__init__(host)
        self.host = host
        self.copier = copier
        self.jobs: list[dict] = []
        self.job_model = ExportJobModel(self)
        self.dialog_job_model = ExportJobModel(self)
        self._dialog_video_ids = set()
        self.summary = export_job_summary([])
        self.cancel = threading.Event()
        self.worker: threading.Thread | None = None
        self.events = queue.Queue()
        self._last_busy = False
        self._chosen_targets = {}
        self._batch_notices = []
        self._cancelling_render_tokens = {}
        self._pending_run_cleanup = False
        self._copy_cancels = {}
        self._preparation_events = queue.Queue()
        self._preparation_worker = None
        self._preparing_video_ids = set()
        self._conflict_events = queue.Queue()
        self._conflict_worker = None
        self._conflict_request_id = 0
        self.timer = QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    @property
    def busy(self):
        from haizflow.services.processing_runs import discard_pending

        return bool((self.worker and self.worker.is_alive()) or not self.events.empty()
                    or (self._preparation_worker and self._preparation_worker.is_alive())
                    or not self._preparation_events.empty()
                    or self._pending_run_cleanup
                    or any(discard_pending(job["videoId"], job.get("runScopeId")) for job in self.jobs
                           if job["status"] == "cancelled" and job.get("runScopeId"))
                    or any(job["status"] in {"preparing", "rendering"} for job in self.jobs)
                    or any(self.host._processing_queue.token_for(key) == token
                           for key, token in self._cancelling_render_tokens.items()))

    def text(self, vi, en):
        return vi if self.host._settings_language == "vi" else en

    def changed(self):
        self.job_model.sync(self.jobs)
        self.dialog_job_model.sync([job for job in self.jobs if job["videoId"] in self._dialog_video_ids])
        self.summary = export_job_summary(self.jobs)
        result_signature = tuple((job.get("videoId"), job.get("status"), job.get("error")) for job in self.jobs)
        if result_signature != getattr(self, "_batch_result_signature", None):
            self._batch_result_signature = result_signature
            signal = getattr(self.host, "batchResultsChanged", None)
            if signal is not None:
                signal.emit()
        self.host.exportStateChanged.emit()

    def set_dialog_scope(self, video_ids):
        self._dialog_video_ids = set(map(str, video_ids))
        self.dialog_job_model.sync([job for job in self.jobs if job["videoId"] in self._dialog_video_ids])

    def summary_for(self, video_ids):
        identifiers = set(map(str, video_ids))
        return export_job_summary([job for job in self.jobs if job["videoId"] in identifiers])

    def active_for_video(self, video_id):
        if not video_id:
            return False
        for job in self.jobs:
            if job["videoId"] != str(video_id):
                continue
            if job["status"] in _ACTIVE_JOB_STATES:
                return True
        return False

    def blocked_video_removal_ids(self) -> set[str]:
        # A cancelled job can still own its workspace while the preparation
        # worker or the final run cleanup is unwinding.
        return self._preparing_video_ids | {
            job["videoId"] for job in self.jobs if job["status"] in _ACTIVE_JOB_STATES
            or (job["status"] in _TERMINAL_JOB_STATES and job.get("runScopeId") and not job.get("runSettled"))
        }

    def forget_videos(self, video_ids):
        self.jobs = [job for job in self.jobs if job["videoId"] not in video_ids]
        self._batch_notices = [[job for job in group if job["videoId"] not in video_ids]
                               for group in self._batch_notices]
        self._batch_notices = [group for group in self._batch_notices if group]
        for video_id in video_ids:
            self._copy_cancels.pop(video_id, None)
        self.changed()

    def _capture_render_owner(self, job):
        task_queue = self.host._processing_queue
        if hasattr(task_queue, "token_for"):
            job["renderToken"] = task_queue.token_for(job["videoId"])

    def _watch_batch(self, jobs):
        # Capture actual job objects, not the currently open project. Paused
        # batches survive navigation and cannot be confused with a later run.
        identifiers = {job["videoId"] for job in jobs}
        self._batch_notices = [group for group in self._batch_notices
                               if not any(job["videoId"] in identifiers for job in group)]
        self._batch_notices.append(list(jobs))

    def _report_finished_batches(self):
        from haizflow.services.batch_feedback import completion_notice

        for group in list(self._batch_notices):
            if any(job["videoId"] in self._preparing_video_ids for job in group):
                continue
            if any(job["videoId"] in self._cancelling_render_tokens for job in group):
                continue
            if any(job["status"] not in {"done", "failed", "cancelled"} for job in group):
                continue
            summary = {"succeeded": sum(job["status"] == "done" for job in group),
                       "failed": sum(job["status"] == "failed" for job in group),
                       "cancelled": sum(job["status"] == "cancelled" for job in group)}
            self._batch_notices.remove(group)
            self.host.appAlertRequested.emit(*completion_notice(summary, self.host._settings_language))

    def settings(self, video) -> dict:
        if not video:
            return {}
        from haizflow.services import editor_documents, result_segments

        document = editor_documents.load(video.video_id) if video.project_type == "manual" else None
        kept = result_segments.kept_ranges(document) if document else []
        return {
            "videoId": video.video_id,
            "batchVideo": video.project_type == "batch",
            "filename": suggested_export_filename(video),
            "preset": getattr(video, "export_preset", "source"),
            "ready": bool(current_render(video, verify=False)),
            "segments": result_segments.ranges(document) if document else [],
            "keptRangeCount": len(kept) if document and kept
                              and kept != [(0, document.sequence.duration_ms)] else 0,
            "keptDurationMs": sum(end - start for start, end in kept),
            "audioAvailable": bool(document and document.sequence.duration_ms >= result_segments.MIN_RANGE_MS),
            "sourceGeneration": int((getattr(video, "manual_tool_generations", None) or {}).get("source", 0)),
            "presets": [{"value": value, "label": item["label" if self.host._settings_language == "vi" else "en"]}
                        for value, item in EXPORT_PRESETS.items()],
        }

    def batch_settings(self) -> dict:
        from haizflow.services.batch_feedback import batch_run_kind, batch_pause_point

        deleted = getattr(self.host, "_deleted_video_ids", ())
        catalog = getattr(self.host, "_catalog_videos", {})
        revision = getattr(self.host, "_last_video_metadata_revision", None)
        changes = video_store.metadata_changes_since(revision) if revision is not None and catalog else None
        current_ids = catalog.keys() - changes[1] if changes is not None else set()
        videos = [catalog.get(key) if key in current_ids or key in self._preparing_video_ids else video_store.get_video(key)
                  for key in self.host._batch_video_ids if key not in deleted]
        videos = [video for video in videos if video]
        result = {"preset": getattr(videos[0], "export_preset", "source") if videos else "source",
                  "presets": [{"value": value, "label": self.text(item["label"], item["en"])}
                              for value, item in EXPORT_PRESETS.items()]}
        result.update(projectKey=str(self.host._selected_project_key or ""),
                      videoIds=[video.video_id for video in videos], count=len(videos),
                      videos=[{"videoId": video.video_id, "name": batch_filename(video) if getattr(video, "export_name", "") else video.original_filename,
                               "status": video.status, "step": getattr(video, "step", ""), "progress": video.progress,
                               "runKind": batch_run_kind(video), "pausePoint": batch_pause_point(video),
                               "thumbnailSource": thumbnail_source((video.files or {}).get("thumbnail") or "")}
                              for video in videos])
        return result

    def choose_batch_folder(self) -> str:
        """Pick only; QML owns overwrite confirmation and start validates jobs.

        Keep batch on the same native-profile/known-folder path as all other
        media pickers, without scanning every batch destination on selection.
        """
        return QFileDialog.getExistingDirectory(
            None, self.text("Chọn thư mục xuất video", "Choose video export folder"),
            desktop_settings.load_settings().get("last_export_directory") or native_media_dialog_directory(),
        )

    def choose_batch_directory(self) -> str:
        directory = self.choose_batch_folder()
        if not directory:
            return ""
        try:
            targets = []
            for video_id in self.host._batch_video_ids:
                if video_id in getattr(self.host, "_deleted_video_ids", ()):
                    continue
                video = video_store.get_video(video_id)
                if video:
                    target = validate_export_destination(Path(directory) / batch_filename(video))
                    targets.append((target, destination_identity(target)))
            existing = sum(target.exists() for target, _identity in targets)
            if existing and QMessageBox.question(
                None, self.text("Thay thế video đã có?", "Replace existing videos?"),
                self.text(f"Có {existing} tệp trùng tên trong thư mục đã chọn. Thay thế khi xuất?",
                          f"{existing} files already exist in the selected folder. Replace them when exporting?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return ""
            for target, identity in targets:
                self._chosen_targets[str(target)] = identity
        except (OSError, ValueError) as exc:
            self.alert(exc)
            return ""
        return str(Path(directory).resolve())

    def batch_destination_conflicts(self, project_key, video_ids, directory) -> dict[str, str]:
        return (self._scan_batch_conflicts(project_key, video_ids, directory)
                if self._owns_batch_conflict_request(project_key, video_ids, directory) else {})

    def _owns_batch_conflict_request(self, project_key, video_ids, directory) -> bool:
        ids = set(video_ids)
        return bool(project_key and project_key == str(self.host._selected_project_key or "") and directory and ids
                    and not ids.intersection(getattr(self.host, "_deleted_video_ids", ()))
                    and ids.issubset(self.host._batch_video_ids))

    @staticmethod
    def _scan_batch_conflicts(project_key, video_ids, directory) -> dict[str, str]:
        conflicts = {}
        for key in video_ids:
            video = video_store.get_video(key)
            if not video or video.project_type != "batch" or video.project_key != project_key:
                continue
            target = Path(directory) / batch_filename(video)
            try:
                identity = destination_identity(target) if target.is_file() else None
            except OSError:
                continue  # Export validation reports an unavailable destination.
            if identity is not None:
                # Keep the exact stat values across the QML boundary.
                conflicts[key] = str(identity)
        return conflicts

    def request_batch_conflicts(self, project_key, video_ids, directory) -> int:
        ids = tuple(video_ids)
        if (not self._owns_batch_conflict_request(project_key, ids, directory)
                or self._conflict_worker and self._conflict_worker.is_alive()):
            return 0
        self._conflict_request_id += 1
        token = self._conflict_request_id
        events = self._conflict_events
        scan = self._scan_batch_conflicts

        def check():
            try:
                conflicts = scan(project_key, ids, directory)
                error = None
            except Exception as exc:
                conflicts, error = {}, exc
            events.put((token, project_key, ids, directory, conflicts, error))

        self._conflict_worker = threading.Thread(target=check, name="batch-destination-check", daemon=True)
        self._conflict_worker.start()
        return token

    def _set_jobs(self, jobs):
        # Keep every live owner/destination when another Auto project queues.
        identifiers = {job["videoId"] for job in jobs}
        waiting = [job for job in self.jobs if job["status"] not in {"done", "failed", "cancelled"}
                   and job["videoId"] not in identifiers]
        self.jobs = waiting + jobs
        retained = {job["videoId"] for job in self.jobs}
        self._copy_cancels = {key: event for key, event in self._copy_cancels.items() if key in retained}

    def can_start_processing(self, video_id):
        if self._pending_run_cleanup or self._cancelling_render_tokens or (self.busy and self.cancel.is_set()):
            return False
        return not any(job["videoId"] == str(video_id) and (
            job["status"] in {"pending", "rendering", "exporting"}
            or self.busy and job["status"] in {"paused", "awaiting_review"}
        ) for job in self.jobs)

    def choose_file(self, video_id, *, audio_only=False) -> str:
        video = video_store.get_video(str(video_id))
        if not video or (audio_only and video.project_type != "manual"):
            return ""
        settings = desktop_settings.load_settings()
        directory = settings.get("last_export_directory") or native_media_dialog_directory()
        filename = suggested_export_filename(video)
        title = self.text("Chọn nơi xuất âm thanh", "Choose audio export location") if audio_only else self.text(
            "Chọn nơi xuất video", "Choose video export location")
        if audio_only:
            filename = str(Path(filename).with_suffix(".wav"))
        path, _ = QFileDialog.getSaveFileName(None, title, str(Path(directory) / filename),
                                              "WAV (*.wav)" if audio_only else "MP4 (*.mp4)")
        if not path:
            return ""
        try:
            target = validate_export_destination(path, audio_only=True) if audio_only else validate_export_destination(path)
        except (OSError, ValueError) as exc:
            self.alert(exc)
            return ""
        self._chosen_targets[str(target)] = destination_identity(target)
        return str(target)

    def alert(self, error):
        self.host.appAlertRequested.emit(
            self.text("Không thể xuất video", "Video export failed"), self.error_text(error), "warning",
        )

    def error_text(self, error) -> str:
        if isinstance(error, ExportCancelled):
            return self.text("Đã hủy xuất. Kết quả từ trước lượt này được giữ nguyên.",
                             "Export cancelled. Results from before this run are unchanged.")
        if isinstance(error, FileExistsError):
            return self.text("Tệp đích đã tồn tại. Chọn tên khác hoặc xác nhận thay thế.", "Destination exists. Choose another name or confirm replacement.")
        if isinstance(error, PermissionError):
            return self.text("Không có quyền ghi hoặc tệp đang được ứng dụng khác sử dụng. Đóng tệp hoặc chọn vị trí khác.",
                             "Write permission denied or file in use. Close the file or choose another location.")
        if isinstance(error, OSError) and error.errno == errno.ENOSPC:
            return self.text("Ổ lưu không đủ dung lượng. Chọn ổ khác và thử lại.", "Not enough disk space. Choose another drive and retry.")
        if isinstance(error, FileNotFoundError):
            return self.text("Không truy cập được thư mục hoặc bản dựng. Kết nối lại ổ đĩa; nếu bản dựng bị thiếu, dựng lại video.",
                             "Folder or render is unavailable. Reconnect the drive; rebuild the result if the render is missing.")
        return self.text("Không thể lưu ở vị trí này. Chọn thư mục ngoài dữ liệu dự án và thử lại. ",
                         "Cannot save here. Choose a folder outside managed project data and retry. ") + str(error)

    def start(self, video_id, preset, destination, *, overwrite=False, process=False, segment_id="",
              editor_range=None, source_generation=None, audio_only=False, reuse_unchanged=False) -> bool:
        assembly_busy = getattr(self.host, "_assembly_busy", None)
        if callable(assembly_busy) and assembly_busy(str(video_id or "")):
            return False
        if str(video_id) in getattr(self.host, "_deleted_video_ids", ()):
            return False
        video = video_store.get_video(str(video_id))
        queue_auto = bool(process and video and video.project_type == "single")
        if queue_auto:
            if not self.can_start_processing(video_id):
                return False
        elif self.busy:
            return False
        selected_ranges = ()
        try:
            if segment_id or editor_range is not None or audio_only:
                from haizflow.services import editor_documents, result_segments

                document = editor_documents.load(video.video_id) if video and video.project_type == "manual" else None
                if not document or process:
                    raise ValueError(self.text("Đoạn kết quả không còn hợp lệ. Mở lại cửa sổ xuất.",
                                               "The result segment changed. Reopen the export dialog."))
                current_source = int((getattr(video, "manual_tool_generations", None) or {}).get("source", 0))
                if source_generation is not None and current_source != source_generation:
                    raise ValueError(self.text("Nguồn đã thay đổi. Hãy chọn lại vùng xuất.",
                                               "The source changed. Select the export range again."))
                if editor_range is not None:
                    windows = (editor_range,)
                elif segment_id == result_segments.KEPT_EXPORT_ID:
                    windows = result_segments.kept_ranges(document)
                elif not segment_id and audio_only:
                    windows = ((0, document.sequence.duration_ms),)
                else:
                    windows = [(item["startMs"], item["endMs"]) for item in result_segments.ranges(document)
                               if item["id"] == str(segment_id)]
                if len(windows) > result_segments.MAX_JOIN_RANGES:
                    raise ValueError(self.text("Chọn tối đa 24 đoạn giữ lại mỗi lần xuất.",
                                               "Export up to 24 kept ranges at once."))
                selected_ranges = result_segments.validate_export_ranges(windows, document.sequence.duration_ms)
            if not audio_only:
                preset_settings(str(preset))
            target = (validate_export_destination(destination, audio_only=True) if audio_only
                      else validate_export_destination(destination))
            if any(job["videoId"] != str(video_id) and job["status"] not in {"done", "failed", "cancelled"}
                   and Path(job["path"]).resolve() == target.resolve() for job in self.jobs):
                raise FileExistsError("This destination is already reserved by another export job.")
            if target.exists() and not overwrite:
                raise FileExistsError(str(target))
        except (OSError, ValueError) as exc:
            self.alert(exc)
            return False
        if not video or self.host._processing_queue.contains(video.video_id):
            return False
        if process and (video.project_type not in {"single", "batch"}
                        or video.video_id != str(self.host._selected_video_id or "")):
            return False
        previous_preset = video.export_preset
        if not audio_only:
            video_store.update_video(video.video_id, export_preset=preset)
            video = video_store.get_video(video.video_id)
        job = {"videoId": video.video_id, "name": target.name, "path": str(target),
               "status": "pending", "progress": 0, "error": "", "overwrite": bool(overwrite),
               "process": bool(process),
               "queued": bool(process),
               "audioOnly": bool(audio_only),
               "rangeMs": list(selected_ranges[0]) if len(selected_ranges) == 1 else None,
               "rangesMs": selected_ranges if len(selected_ranges) > 1 else (),
               "rangeSourceGeneration": current_source if selected_ranges else None,
               "targetIdentity": self._chosen_targets.get(str(target), destination_identity(target))}
        previous_jobs = self.jobs
        self._set_jobs([job])
        if not self.busy:
            self.cancel.clear()
        ready = not selected_ranges and current_render(video, verify=False)
        legacy = str((video.files or {}).get("final_video") or "")
        legacy_candidate = (not (video.active_artifacts or {}).get("export") and video.status == "done"
                            and preset == previous_preset
                            and bool(video.checkpoints.get("render")) and legacy and Path(legacy).is_file()
                            and legacy_render_owned(video, legacy))
        if selected_ranges:
            # Segment jobs own a bounded render, never enqueue a whole-video
            # manual export merely because the full render cache is absent.
            self.launch([job])
        elif process:
            from haizflow.desktop.project_commands_controller import ProjectCommandsController
            from haizflow.services import processing_runs

            job["runScopeId"] = processing_runs.arm_export(video.video_id)
            job["renderRequired"] = True
            if not ProjectCommandsController(self.host).process_for_export(
                video.video_id, **({"reuse_unchanged": True} if reuse_unchanged else {})
            ):
                processing_runs.disarm_export(video.video_id)
                video_store.update_video(video.video_id, export_preset=previous_preset)
                self.jobs = previous_jobs
                self.changed()
                return False
            job["status"] = "rendering"
            self._capture_render_owner(job)
        elif not ready:
            # A legacy copy may be adopted only on the worker, never while QML
            # paints. If a rebuild is required, reuse upstream checkpoints.
            if legacy_candidate and video.project_type != "manual":
                self.launch([job])
            elif not self.request_render(video, job):
                video_store.update_video(video.video_id, export_preset=previous_preset)
                self.jobs = previous_jobs
                return False
        else:
            self.launch([job])
        self.changed()
        return True

    def start_batch_to(self, project_key, video_ids, preset, directory, *, overwrite=False, process=True,
                       background=False, confirmed_conflicts=None, reuse_unchanged=False) -> bool:
        """Capture a batch and check all targets before retiring any render."""
        if (self.busy or not video_ids or project_key != str(self.host._selected_project_key or "")
                or len(set(video_ids)) != len(video_ids)
                or set(video_ids).intersection(getattr(self.host, "_deleted_video_ids", set()))
                or not set(video_ids).issubset(self.host._batch_video_ids)):
            return False
        if process and background:
            return self._start_batch_preparation(project_key, tuple(video_ids), str(preset), str(directory),
                                                 overwrite, confirmed_conflicts, reuse_unchanged)
        try:
            videos, jobs = self._inspect_batch_start(project_key, video_ids, preset, directory, overwrite,
                                                     process, confirmed_conflicts, reuse_unchanged, self._chosen_targets)
        except (OSError, RuntimeError, ValueError) as exc:
            self.alert(exc)
            return False
        from haizflow.desktop.project_commands_controller import ProjectCommandsController

        if process and not ProjectCommandsController._resources_ready_for_videos(self.host, videos):
            return False
        if process:
            try:
                videos = self._prepare_batch(videos, jobs)
            except (OSError, RuntimeError, ValueError) as exc:
                self.alert(exc)
                return False
        self._set_jobs(jobs)
        self.cancel.clear()
        for video in videos:
            video_store.update_video(video.video_id, export_preset=str(preset))
        if process:
            self._enqueue_prepared_batch(videos, jobs)
        else:
            ready = []
            for job in jobs:
                video = video_store.get_video(job["videoId"])
                if current_render(video, verify=False):
                    ready.append(job)
                elif not self.request_render(video, job):
                    job.update(status="failed", error=self.text("Không thể dựng video.", "Cannot render video."))
            if ready:
                self.launch(ready)
        self.changed()
        self._watch_batch(jobs)
        return True

    def _inspect_batch_start(self, project_key, video_ids, preset, directory, overwrite, process,
                             confirmed_conflicts, reuse_unchanged, chosen_targets):
        videos = [video_store.get_video(key) for key in video_ids]
        if any(not video or video.project_type != "batch" or video.project_key != project_key
               or self.host._processing_queue.contains(video.video_id) or video.status == "processing"
               or process and video.status == "awaiting_review" for video in videos):
            raise RuntimeError(self.text("Danh sách video đã đổi hoặc đang được xử lý.",
                                         "The video selection changed or contains active work."))
        preset_settings(str(preset))
        if not Path(directory).is_dir():
            raise FileNotFoundError(directory)
        targets = validate_batch_export_destinations(Path(directory) / batch_filename(video) for video in videos)
        if len({target.name.casefold() for target in targets}) != len(targets):
            raise ValueError(self.text("Tên tệp xuất bị trùng. Hãy đổi tên một trong các video được chọn.",
                                       "Export filenames overlap. Rename one of the selected videos."))
        jobs = []
        for video, target in zip(videos, targets):
            identity = destination_identity(target)
            replace = bool(overwrite)
            if confirmed_conflicts is not None:
                replace = replace and identity is not None and confirmed_conflicts.get(video.video_id) == str(identity)
            if identity is not None and not replace:
                raise FileExistsError(str(target))
            jobs.append({"videoId": video.video_id, "name": target.name, "path": str(target),
                         "status": "rendering" if process else "pending", "progress": 0, "error": "",
                         "overwrite": replace, "process": bool(process), "queued": bool(process),
                         "reuseUnchanged": bool(process and reuse_unchanged),
                         "targetIdentity": identity if confirmed_conflicts is not None
                         else chosen_targets.get(str(target), identity)})
        return videos, jobs

    def _start_batch_preparation(self, project_key, video_ids, preset, directory, overwrite,
                                 confirmed_conflicts, reuse_unchanged) -> bool:
        from haizflow.desktop.project_commands_controller import ProjectCommandsController

        chosen = dict(self._chosen_targets)
        conflicts = None if confirmed_conflicts is None else dict(confirmed_conflicts)
        catalog = getattr(self.host, "_catalog_videos", {})
        jobs = [{"videoId": key, "name": getattr(catalog.get(key), "original_filename", key), "path": "",
                 "status": "preparing", "progress": 0, "error": "", "process": True, "queued": True}
                for key in video_ids]
        previous = {job["videoId"]: job for job in self.jobs
                    if job["videoId"] in video_ids and job["status"] in {"paused", "awaiting_review"}}
        self._set_jobs(jobs)
        self.cancel.clear()
        self._preparing_video_ids = set(video_ids)

        def prepare():
            restorable = previous
            try:
                if self.cancel.is_set():
                    raise ExportCancelled()
                videos, targets = self._inspect_batch_start(project_key, video_ids, preset, directory, overwrite,
                                                             True, conflicts, reuse_unchanged, chosen)
                if self.cancel.is_set():
                    raise ExportCancelled()
                if not ProjectCommandsController._resources_ready_for_videos(self.host, videos):
                    # The readiness check already told the user what's missing.
                    self._preparation_events.put(([], jobs, [], None, restorable))
                    return
                for target in targets:
                    target["status"] = "preparing"
                # Once a restart can replace files, the previous export job
                # no longer necessarily describes a resumable render.
                if not self.cancel.is_set():
                    restorable = {}
                prepared = self._prepare_batch(videos, targets, live_jobs=jobs)
                for video in prepared:
                    video_store.update_video(video.video_id, export_preset=preset)
                self._preparation_events.put((prepared, jobs, targets, "", restorable))
            except Exception as exc:
                self._preparation_events.put(([], jobs, [], self.error_text(exc), restorable))

        self._preparation_worker = threading.Thread(target=prepare, name="batch-restart-prepare", daemon=False)
        self.changed()
        self._preparation_worker.start()
        return True

    def _prepare_batch(self, videos, jobs, *, live_jobs=None):
        live = jobs if live_jobs is None else live_jobs
        # Validate all members before the first destructive reset.
        for video, active in zip(videos, live):
            if self.cancel.is_set():
                for job in jobs:
                    job.update(status="cancelled", error="")
                return []
            if not active.get("cancelRequested"):
                video_store.validate_video_restart(video.video_id)
        ready = []
        for video, job, active in zip(videos, jobs, live):
            if self.cancel.is_set() or active.get("cancelRequested"):
                job.update(status="cancelled", error="")
                continue
            try:
                if not job.get("reuseUnchanged"):
                    video_store.prepare_video_restart(video.video_id)
                ready.append(video)
            except (OSError, RuntimeError, ValueError) as exc:
                job.update(status="failed", error=str(exc))
        return ready

    def _enqueue_prepared_batch(self, videos, jobs):
        from haizflow.pipeline.process_registry import prepare_video_resume
        from haizflow.services import processing_runs

        ready = []
        incremental_previous = {}
        jobs_by_id = {job["videoId"]: job for job in jobs}
        for video in videos:
            job = jobs_by_id[video.video_id]
            if self.cancel.is_set() or job.get("cancelRequested"):
                job.update(status="cancelled", error="")
                continue
            job.update(status="rendering", renderRequired=True)
            job["runScopeId"] = processing_runs.arm_export(video.video_id)
            if job.get("reuseUnchanged"):
                previous = video_store.get_video(video.video_id)
                if previous is None or video_store.update_video(
                    video.video_id, status="pending", step="queued", resume_step="reuse_unchanged", error=None,
                ) is None:
                    processing_runs.disarm_export(video.video_id)
                    job.update(status="failed", error=self.text("Không tìm thấy video.", "Video not found."))
                    continue
                incremental_previous[video.video_id] = previous
            prepare_video_resume(video.video_id)
            ready.append(video.video_id)
        self.host._batch_running = bool(ready)
        self.host._batch_stop_requested = False
        count = self.host._enqueue_videos(ready) if ready else 0
        if count < len(ready):
            self.host._batch_running = bool(count)
            for job in jobs:
                if job["status"] == "rendering":
                    identifier = job["videoId"]
                    video = video_store.get_video(identifier)
                    previous = incremental_previous.get(identifier)
                    if count and (not previous or self.host._processing_queue.contains(identifier)
                                  or (video and (video.status != "pending" or video.resume_step != "reuse_unchanged"))):
                        continue
                    processing_runs.disarm_export(identifier)
                    if previous and video and video.status == "pending" and video.resume_step == "reuse_unchanged":
                        video_store.update_video(identifier, status=previous.status, step=previous.step,
                                                 step_detail=previous.step_detail, resume_step=previous.resume_step,
                                                 error=previous.error)
                    job.update(status="failed", error=str(getattr(video, "error", "") or "") or self.text(
                        "Không thể đưa video vào hàng đợi.", "Cannot enqueue video."))
        self.host.batchChanged.emit()
        self.host.refreshVideos()
        for job in jobs:
            if job["status"] == "rendering":
                self._capture_render_owner(job)

    def request_render(self, video, job):
        from haizflow.services import processing_runs

        job["manualIdleState"] = processing_runs.manual_export_state(video)
        job["renderRequired"] = True
        job["runScopeId"] = processing_runs.arm_export(video.video_id)
        if video.project_type == "manual":
            if str(self.host._selected_video_id or "") != video.video_id or not self.host.runManualTool("export"):
                processing_runs.disarm_export(video.video_id)
                return False
        else:
            from haizflow.desktop.project_commands_controller import ProjectCommandsController
            from haizflow.pipeline.process_registry import prepare_video_resume

            if not ProjectCommandsController._resources_ready(self.host, video):
                processing_runs.disarm_export(video.video_id)
                return False
            prepare_video_resume(video.video_id)
            # A resume hint enables checkpoint reuse, not stage skipping. The
            # pipeline still validates every upstream signature and output.
            video_store.update_video(video.video_id, status="pending", resume_step="rendering", error=None)
            if not self.host._enqueue_video(video.video_id):
                processing_runs.disarm_export(video.video_id)
                return False
        job["status"] = "rendering"
        job["queued"] = True
        self._capture_render_owner(job)
        return True

    def launch(self, jobs):
        for job in jobs:
            self._copy_cancels[job["videoId"]] = threading.Event()
        self.worker = threading.Thread(target=self.copy_jobs, args=(jobs,), name="haizflow-video-export", daemon=False)
        self.worker.start()

    def copy_jobs(self, jobs):
        for job in jobs:
            identifier = job["videoId"]
            if self.cancel.is_set() or job.get("cancelRequested"):
                self.events.put((identifier, "cancelled", 0, self.error_text(ExportCancelled())))
                continue
            self.events.put((identifier, "exporting", 0, ""))
            try:
                if not job.get("runScopeId"):
                    from haizflow.services.processing_runs import commit_previous_ready

                    commit_previous_ready(identifier)
                video = video_store.get_video(identifier)
                if not video:
                    raise FileNotFoundError(identifier)
                # The copier hashes the source as it streams it and verifies
                # the destination. Do not pre-read an entire large render here.
                ranged = bool(job.get("rangeMs") or job.get("rangesMs"))
                generation = job.get("rangeSourceGeneration")
                if ranged and generation is not None and generation != int((video.manual_tool_generations or {}).get("source", 0)):
                    raise ValueError("The source changed. Select the export range again.")
                if not ranged and not current_render(video, verify=False):
                    adopt_legacy_render(video)
                    video = video_store.get_video(identifier)
                arguments = {"overwrite": job["overwrite"], "cancel": self.cancel,
                             "progress": lambda value, key=identifier: self.events.put((key, "exporting", value, ""))}
                if identifier in self._copy_cancels:
                    arguments["cancel"] = self._copy_cancels[identifier]
                if self.copier is export_video:
                    arguments["expected_target"] = job.get("targetIdentity")
                    if job.get("audioOnly"):
                        arguments["audio_only"] = True
                    if job.get("rangeMs"):
                        arguments["range_ms"] = tuple(job["rangeMs"])
                    elif job.get("rangesMs"):
                        arguments["ranges_ms"] = job["rangesMs"]
                result = self.copier(video, job["path"], **arguments)
                try:
                    desktop_settings.save_settings({"last_export_directory": str(Path(result).parent)})
                except OSError:
                    pass
                self.events.put((identifier, "done", 100, ""))
            except Exception as exc:
                self.events.put((identifier, "cancelled" if isinstance(exc, ExportCancelled) else "failed", 0, self.error_text(exc)))

    def start_batch(self) -> bool:
        if self.busy:
            return False
        deleted = getattr(self.host, "_deleted_video_ids", ())
        videos = [video_store.get_video(key) for key in self.host._batch_video_ids if key not in deleted]
        videos = [video for video in videos if video]
        ready_videos = [video for video in videos if video.status == "done"
                        and not self.host._processing_queue.contains(video.video_id)
                        and (current_render(video, verify=False)
                             or (not (video.active_artifacts or {}).get("export")
                                 and video.checkpoints.get("render")
                                 and Path(str((video.files or {}).get("final_video") or "")).is_file()
                                 and legacy_render_owned(video, video.files["final_video"])))]
        if not ready_videos:
            self.alert(FileNotFoundError("No current render is available."))
            return False
        skipped = len(videos) - len(ready_videos)
        videos = ready_videos
        directory = QFileDialog.getExistingDirectory(None, self.text("Xuất các video đã dựng", "Export rendered videos"),
                                                     desktop_settings.load_settings().get("last_export_directory") or native_media_dialog_directory())
        if not directory:
            return False
        jobs = []
        for video in videos:
            try:
                target = validate_export_destination(Path(directory) / batch_filename(video))
            except (OSError, ValueError) as exc:
                self.alert(exc)
                return False
            jobs.append({"videoId": video.video_id, "name": target.name, "path": str(target), "status": "pending",
                         "progress": 0, "error": "", "overwrite": False,
                         "targetIdentity": destination_identity(target)})
        if any(Path(job["path"]).exists() for job in jobs):
            if QMessageBox.question(None, self.text("Thay thế tệp đã có?", "Replace existing files?"),
                                    self.text("Một số tệp đích đã tồn tại. Bạn muốn thay thế chúng?", "Some destination files already exist. Replace them?")) != QMessageBox.StandardButton.Yes:
                return False
            for job in jobs:
                job["overwrite"] = Path(job["path"]).exists()
        if any(job["videoId"] in getattr(self.host, "_deleted_video_ids", ()) for job in jobs):
            return False
        self.jobs = jobs
        self.cancel.clear()
        self._watch_batch(jobs)
        self.launch(jobs)
        if skipped:
            self.host.appAlertRequested.emit(
                self.text("Xuất hàng loạt", "Batch export"),
                self.text(f"Xuất {len(videos)} video đã dựng. Bỏ qua {skipped} video chưa hoàn tất hoặc cần dựng lại.",
                          f"Exporting {len(videos)} rendered videos. Skipping {skipped} unfinished or outdated videos."),
                "info",
            )
        self.changed()
        return True

    def retry_failed(self, video_ids=None):
        if self.busy:
            return False
        jobs = [job for job in self.jobs if job["status"] in {"failed", "cancelled"}
                and job["videoId"] not in getattr(self.host, "_deleted_video_ids", ())
                and (video_ids is None or job["videoId"] in video_ids)]
        if not jobs:
            return False
        for job in jobs:
            job.pop("cancelRequested", None)
            # A changed existing destination needs a new explicit confirmation,
            # not an automatic overwrite on retry.
            if job.get("overwrite") and destination_identity(job["path"]) != job.get("targetIdentity"):
                self.alert(FileExistsError(job["path"]))
                return False
        for job in jobs:
            job.update(status="pending", progress=0, error="")
            job.pop("runSettled", None)
        if any((video := video_store.get_video(job["videoId"])) and video.project_type == "batch" for job in jobs):
            self._watch_batch(jobs)
        self.cancel.clear()
        ready = []
        for job in jobs:
            video = video_store.get_video(job["videoId"])
            if video and (job.get("rangeMs") or job.get("rangesMs") or (
                    (video.project_type == "manual" or video.status == "done") and current_render(video, verify=False))):
                ready.append(job)
            elif video and not self.host._processing_queue.contains(video.video_id) and self.request_render(video, job):
                continue
            else:
                job.update(status="failed", error=self.text("Tiếp tục xử lý trong dự án trước khi xuất lại.",
                                                            "Resume processing in the project before retrying export."))
        if ready:
            self.launch(ready)
        self.changed()
        return True

    def cancel_all(self, video_ids=None):
        jobs = [job for job in self.jobs if video_ids is None or job["videoId"] in video_ids]
        if video_ids is None:
            self.cancel.set()
        for job in jobs:
            job["cancelRequested"] = True
            if job["videoId"] in self._copy_cancels:
                self._copy_cancels[job["videoId"]].set()
        task_queue = self.host._processing_queue
        tokens = {job["videoId"]: job["renderToken"] for job in jobs
                  if job.get("renderToken") is not None
                  and job["status"] in {"rendering", "paused", "awaiting_review"}}
        from haizflow.pipeline.process_registry import cancel_video
        from haizflow.services import processing_runs

        def cancel_owned(identifier):
            job = next(item for item in self.jobs if item["videoId"] == identifier)
            if job.get("runScopeId"):
                processing_runs.request_discard(identifier, job["runScopeId"])
            cancel_video(identifier)

        active, removed = task_queue.detach_owned(tokens, on_active=cancel_owned) if tokens else (None, [])
        if active:
            self._cancelling_render_tokens[active] = tokens[active]
        for identifier in [*removed, *([active] if active else [])]:
            job = next(item for item in self.jobs if item["videoId"] == identifier)
            if job.get("runScopeId"):
                processing_runs.request_discard(identifier, job["runScopeId"])
            video = video_store.get_video(identifier)
            if video:
                video_store.update_video(identifier, status="cancelled", error=None, step="cancelled",
                    resume_step="", step_detail="Đã hủy lượt xuất.")
        for job in jobs:
            if job["status"] in {"preparing", "rendering", "paused", "awaiting_review"}:
                job.update(status="cancelled", error=self.error_text(ExportCancelled()))
        self.changed()
        if active or removed:
            self.host.selectedVideoChanged.emit()
            self.host.processingChanged.emit()
            self.host.refreshVideos()

    @staticmethod
    def job_progress(job, status, value):
        """One measured meter across rendering, verification and publication."""
        if status == "done":
            return 100
        raw = max(0, min(100, int(value or 0)))
        if status == "rendering":
            return round(raw * .90)
        if status == "exporting" and job.get("renderRequired"):
            return min(99, 90 + round(raw * .09))
        return min(99, raw)

    def poll(self):
        while not self._conflict_events.empty():
            token, project_key, ids, directory, conflicts, error = self._conflict_events.get_nowait()
            if not self._owns_batch_conflict_request(project_key, ids, directory):
                self.batchConflictsReady.emit(token, {}, self.text("Dự án hoặc danh sách video đã đổi.",
                                                                  "The project or video selection has changed."))
            else:
                self.batchConflictsReady.emit(token, conflicts, self.error_text(error) if error else "")
        while not self._preparation_events.empty():
            videos, jobs, targets, error, previous = self._preparation_events.get_nowait()
            self._preparing_video_ids.difference_update(job["videoId"] for job in jobs)
            if error != "":
                failed = False
                detail = error or self.text("Kiểm tra tài nguyên chưa đạt.", "Resource check did not pass.")
                for job in jobs:
                    if job["status"] == "preparing":
                        job.update(status="failed", error=detail)
                        failed = True
                if error and failed:
                    self.host.appAlertRequested.emit(self.text("Chưa thể xử lý hàng loạt", "Batch could not start"),
                                                     detail, "warning")
                self.host.refreshVideos()
            elif not previous:
                self._watch_batch(jobs)
                try:
                    for job, target in zip(jobs, targets):
                        if not job.get("cancelRequested"):
                            job.update(target)
                    self._enqueue_prepared_batch(videos, jobs)
                except (OSError, RuntimeError, ValueError) as exc:
                    from haizflow.services import processing_runs

                    for job in jobs:
                        if (job["status"] in {"preparing", "rendering"}
                                and not self.host._processing_queue.contains(job["videoId"])):
                            processing_runs.disarm_export(job["videoId"])
                            job.update(status="failed", error=str(exc))
            if previous:
                placeholders = {id(job) for job in jobs}
                self.jobs = [previous.get(job["videoId"], job) if id(job) in placeholders else job
                             for job in self.jobs]
            self.changed()
        self._cancelling_render_tokens = {
            key: token for key, token in self._cancelling_render_tokens.items()
            if self.host._processing_queue.token_for(key) == token
        }
        changed = False
        pending_cleanup = False
        settled_run = False
        pending_method = getattr(self.host._processing_queue, "pending_ids", None)
        pending_video_ids = (set(pending_method()) if callable(pending_method)
                             and any(job.get("process") or job.get("renderRequired") for job in self.jobs)
                             else None)
        while not self.events.empty():
            identifier, status, progress, error = self.events.get_nowait()
            job = next((item for item in self.jobs if item["videoId"] == identifier), None)
            if job:
                measured_progress = self.job_progress(job, status, progress)
                if status in {"rendering", "exporting", "pending"}:
                    measured_progress = max(int(job.get("progress", 0)), measured_progress)
                job.update(status=status, progress=measured_progress, error=error)
                changed = True
                if status == "done":
                    self.host.videoExportCompleted.emit(identifier, job["path"])
        for job in self.jobs:
            if (job.get("runScopeId") and not job.get("runSettled") and job["status"] in {"done", "failed", "cancelled"}
                    and not self.host._processing_queue.contains(job["videoId"])):
                from haizflow.services import processing_runs

                if job["status"] == "cancelled":
                    processing_runs.request_discard(job["videoId"], job.get("runScopeId"))
                complete = processing_runs.settle_export(job["videoId"], job["status"], job.get("runScopeId"))
                if complete and job["status"] == "cancelled":
                    processing_runs.restore_cancelled_manual_export(job["videoId"], job.get("manualIdleState"))
                job["runSettled"] = complete
                pending_cleanup = pending_cleanup or not complete
                settled_run = settled_run or bool(job.get("runScopeId"))
            if job["status"] not in {"rendering", "paused", "awaiting_review"}:
                continue
            if (job["status"] == "rendering" and pending_video_ids is not None
                    and job["videoId"] in pending_video_ids and (job.get("process") or job.get("renderRequired"))):
                if not job.get("queued"):
                    job["queued"] = True
                    changed = True
                continue
            video = video_store.get_video(job["videoId"])
            if video and (job.get("process") or job.get("renderRequired")):
                queued = (job["videoId"] in pending_video_ids if pending_video_ids is not None
                          else video.status == "pending" or str(video.step or "") == "queued")
                if queued != bool(job.get("queued")):
                    job["queued"] = queued
                    changed = True
                if queued and self.host._processing_queue.contains(job["videoId"]):
                    # A pending queue member has no active inference/progress yet.
                    continue
            if video:
                measured = str(video.step or "") not in {
                    "extracting_audio", "separating_audio", "transcribing",
                    "creating_subtitle", "building_audio_timeline", "manual_source",
                    "manual_separation", "manual_recognition", "manual_audio",
                    "waiting_for_models", "starting",
                }
                progress = max(int(job.get("progress", 0)), self.job_progress(job, "rendering", video.progress))
                if job.get("progressMeasured") != measured or job["progress"] != progress:
                    job.update(progress=progress, progressMeasured=measured)
                    changed = True
            if self.host._processing_queue.contains(job["videoId"]):
                if job.get("runScopeId"):
                    from haizflow.services.processing_runs import current_id

                    current_scope = current_id(job["videoId"])
                    if current_scope is not None and current_scope != job["runScopeId"]:
                        if job["status"] != "paused":
                            job.update(status="paused", error=self.text("Đang xử lý lượt khác trong dự án.",
                                                                         "Another project run is active."))
                            changed = True
                        continue
                if job["status"] != "rendering":
                    job.update(status="rendering", error="")
                    self._capture_render_owner(job)
                    changed = True
                continue
            if self.worker and self.worker.is_alive():
                continue
            if video and video.status == "processing":
                # The queue must remain the owner until it detaches the item.
                continue
            if video and video.status in {"paused", "awaiting_review"}:
                if job["status"] != video.status:
                    job.update(status=video.status, error=self.text(
                        "Đang chờ tiếp tục xử lý hoặc duyệt phụ đề trong dự án.",
                        "Waiting for processing to resume or subtitles to be approved in the project."))
                    changed = True
                continue
            if video and video.status == "done" and current_render(video, verify=False):
                job["status"] = "pending"
                self.launch([job])
            else:
                job.update(status="failed", error=str(getattr(video, "error", "") or "") or self.text("Chưa hoàn tất dựng video. Tiếp tục tác vụ trong dự án rồi xuất lại.",
                                                            "Render not completed. Resume the project task, then export again."))
            changed = True
        if changed:
            self.changed()
        if pending_cleanup != self._pending_run_cleanup or settled_run:
            self._pending_run_cleanup = pending_cleanup
            if hasattr(self.host, "selectedVideoChanged"):
                self.host.selectedVideoChanged.emit()
                self.host.refreshVideos()
            self.changed()
        self._report_finished_batches()
        if self.busy != self._last_busy:
            self._last_busy = self.busy
            self.changed()

    def shutdown(self):
        self.timer.stop()
        self.cancel.set()
        for event in self._copy_cancels.values():
            event.set()
        if self._preparation_worker and self._preparation_worker.is_alive():
            self._preparation_worker.join(timeout=10)
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=10)
