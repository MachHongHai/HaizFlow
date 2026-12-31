"""Project selection, catalog refresh, and incremental model updates."""

from __future__ import annotations

import os
import queue
import threading

from haizflow.desktop.media import thumbnail_source
from haizflow.schemas.video import CropSettings
from haizflow.services import project_store, social_publish as tiktok_publish, video_store
from haizflow.services.subtitle_language import manual_subtitle_language


class ProjectWorkspaceController:
    def __init__(self, host):
        self._host = host
        self._refresh_events = queue.Queue()
        self._refresh_running = False
        self._refresh_again = False
        self._closed = False
        self._maintenance_keys = set()
        self._catalog_members_source = None
        self._catalog_members = {}

    def _index_catalog_members(self):
        host = self._host
        self._catalog_members = {}
        for key, video in host._catalog_videos.items():
            self._catalog_members.setdefault(host._video_project_key(video), {})[key] = None
        self._catalog_members_source = host._catalog_videos

    def close(self):
        self._closed = True

    def _cleanup_batch(self, key):
        if key in self._maintenance_keys:
            return
        self._maintenance_keys.add(key)

        def cleanup():
            try:
                from haizflow.core.storage_ownership import managed_storage_guard
                with managed_storage_guard:
                    if not self._closed:
                        video_store.cleanup_batch_project_orphans(key)
            except (OSError, RuntimeError, ValueError):
                pass
            finally:
                self._refresh_events.put(("maintenance", key))

        threading.Thread(target=cleanup, daemon=True, name="batch-orphan-maintenance").start()

    def drain_events(self):
        while not self._closed:
            try:
                kind, payload = self._refresh_events.get_nowait()
            except queue.Empty:
                break
            if kind == "maintenance":
                self._maintenance_keys.discard(payload)
                continue
            self._refresh_running = False
            if kind == "error":
                import logging
                logging.getLogger(__name__).warning("Catalog refresh failed: %s", payload)
                if getattr(self._host, "_project_catalog_state", "loading") != "ready":
                    self._host._project_catalog_state = "error"
                    signal = getattr(self._host, "projectCatalogChanged", None)
                    if signal is not None:
                        signal.emit()
            elif self._refresh_again or payload[0] != video_store.metadata_revision():
                self._refresh_again = False
                self.refresh_videos()
                continue
            else:
                self._apply_catalog(*payload)
            if self._refresh_again:
                self._refresh_again = False
                self.refresh_videos()

    @staticmethod
    def _persist_current_draft(host) -> None:
        previous_video_id = str(getattr(host, "_selected_video_id", "") or "")
        settings_owner = str(getattr(host, "_settings_owner_video_id", "") or "")
        if not previous_video_id or settings_owner != previous_video_id:
            return
        project_commands = getattr(host, "_project_commands", None)
        if project_commands is not None:
            project_commands.persist_selected_video_settings(previous_video_id)

    def select_video(self, video) -> None:
        host = self._host
        previous_video_id = str(getattr(host, "_selected_video_id", "") or "")
        if previous_video_id and previous_video_id != video.video_id:
            # Commit the old editor draft before replacing the shared facade
            # fields with the next video's values.  The QML debounce can then
            # be cancelled safely without losing the user's last quick edit.
            self._persist_current_draft(host)
            overlay = getattr(host, "_subtitle_overlay", None)
            if overlay is not None:
                overlay.release()
        host._selected_video_id = video.video_id
        # Set only after selecting the source record.  Every field below is
        # loaded from this exact video, so autosave may safely target it.
        host._settings_owner_video_id = video.video_id
        project_record = project_store.get_project(str(getattr(video, "project_key", "") or ""))
        host._project_name = (project_record or {}).get("project_name") or video.project_name or os.path.splitext(video.original_filename)[0]
        host._project_directory = video.project_directory or host._project_directory
        selected_project_type = project_store.normalize_project_type(
            getattr(video, "project_type", "single")
        )
        host._project_type = (
            selected_project_type if selected_project_type in {"single", "manual", "batch"} else "single"
        )
        batch_member = host._project_type == "batch"
        host._selected_project_key = host._video_project_key(video)
        if (
            not batch_member and host._processing_queue.active_video_id != video.video_id
            and video.status != "processing"
            and video.source_language != "auto"
        ):
            video = (
                video_store.update_video(video.video_id, source_language="auto") or video
            )
        host._workflow_mode = video.mode
        host._target_language = str(video.target_language or "vi")
        from haizflow.core.model_choices import models_for_device, project_recognition_choice, project_translation_choice

        device = str(getattr(host, "_settings_processing_device", "cpu"))
        vram = (getattr(getattr(host, "_hardware_capabilities", None), "total_vram_bytes", None)
                if getattr(host, "_startup_hardware_resolved", False) else None)

        if not batch_member and not host._processing_queue.contains(video.video_id) and video.status != "processing":
            compatible = models_for_device(device,
                recognition=str(getattr(video, "speech_recognition_model", "small") or "small"),
                translation=str(getattr(video, "translation_model", "auto") or "auto"),
                voice=str(getattr(video, "tts_provider", "omnivoice") or "omnivoice"),
                total_vram_bytes=vram)
            changes = {key: value for key, value in compatible.items() if getattr(video, key, value) != value}
            if changes:
                video = video_store.update_video(video.video_id, **changes) or video

        host._speech_recognition_model = project_recognition_choice(
            str(getattr(video, "speech_recognition_model", "small") or "small"),
            str(getattr(host, "_settings_processing_device", "cpu")),
            total_vram_bytes=getattr(getattr(host, "_hardware_capabilities", None), "total_vram_bytes", None),
        )
        host._translation_model = project_translation_choice(
            str(getattr(video, "translation_model", "auto") or "auto"), device, total_vram_bytes=vram)
        host._gemini_translation_instructions = str(getattr(video, "gemini_translation_instructions", "") or "")
        host._gemini_translation_glossary = str(getattr(video, "gemini_translation_glossary", "") or "")
        host._gemini_translation_style = str(getattr(video, "gemini_translation_style", "balanced") or "balanced")
        host._translation_reasoning_effort = str(getattr(video, "translation_reasoning_effort", "") or "")
        signal = getattr(host, "geminiGuidanceChanged", None)
        if signal is not None:
            signal.emit()
        host._tts_provider = host._normalized_tts_provider(
            host._target_language, getattr(video, "tts_provider", "omnivoice")
        )
        host._tts_voice = host._normalized_voice_for_language(
            manual_subtitle_language(video) if host._project_type == "manual" else host._target_language,
            video.tts_voice, host._tts_provider
        )
        stored_speaker_mode = str(getattr(video, "speaker_mode", "single") or "single")
        host._speaker_mode = (
            "multiple"
            if host._tts_provider.startswith(("omnivoice", "vieneu")) and stored_speaker_mode == "multiple"
            else "single"
        )
        if (
            host._tts_voice != video.tts_voice
            or host._tts_provider != getattr(video, "tts_provider", "omnivoice")
            or host._speaker_mode != stored_speaker_mode
        ) and not batch_member and video.status != "processing":
            video = (
                video_store.update_video(
                    video.video_id,
                    tts_provider=host._tts_provider,
                    tts_voice=host._tts_voice,
                    speaker_mode=host._speaker_mode,
                )
                or video
            )
            video_store.log_to_video(
                video.video_id,
                "Updated incompatible saved TTS settings for the target language.",
            )
        host._enable_audio_separation = video.enable_audio_separation
        host._output_format = video.output_format
        host._output_speed = getattr(video, "output_speed", 1.0)
        host._original_volume = video.original_video_volume
        host._background_music_volume = getattr(video, "background_music_volume", 30)
        host._background_music_loop = getattr(video, "background_music_loop", True)
        host._audio_ducking_enabled = getattr(video, "audio_ducking_enabled", False)
        host._audio_ducking_reduction_db = getattr(video, "audio_ducking_reduction_db", -12.0)
        host._tts_volume = getattr(video, "tts_volume", 100)
        host._watermark_text = str(getattr(video, "watermark_text", "") or "")
        host._watermark_scale_percent = max(
            25, min(300, int(getattr(video, "watermark_scale_percent", 100) or 100))
        )
        stored_watermark_kind = str(getattr(video, "watermark_kind", "text") or "text").lower()
        host._watermark_kind = stored_watermark_kind if stored_watermark_kind in {"text", "image", "video"} else "text"
        host._watermark_opacity_percent = max(
            0, min(100, int(getattr(video, "watermark_opacity_percent", 46) or 0))
        )
        host._watermark_outline_percent = max(
            0, min(300, int(getattr(video, "watermark_outline_percent", 100) or 0))
        )
        host._watermark_font_family = str(getattr(video, "watermark_font_family", "Arial") or "Arial")
        host._watermark_text_color = str(getattr(video, "watermark_text_color", "#FFFFFF") or "#FFFFFF")
        host._watermark_bold = bool(getattr(video, "watermark_bold", True))
        host._watermark_italic = bool(getattr(video, "watermark_italic", True))
        host._watermark_moving = bool(getattr(video, "watermark_moving", True))
        position = getattr(video, "watermark_position", None)
        host._watermark_position = position.model_dump() if position is not None else {}
        host._remove_original_subtitles = bool(getattr(video, "remove_original_subtitles", True))
        host._original_subtitle_removal_mode = str(getattr(video, "original_subtitle_removal_mode", "patch") or "patch")
        host._original_subtitle_region_override = dict(getattr(video, "original_subtitle_region_override", {}) or {})
        host._subtitle_style = video.subtitle_style
        host._subtitle_layout_override = bool(getattr(video, "subtitle_layout_override", False))
        stored_crop = getattr(video, "crop", None)
        if isinstance(stored_crop, CropSettings):
            host._crop_settings = stored_crop
        else:
            try:
                host._crop_settings = CropSettings.model_validate(stored_crop or {})
            except (TypeError, ValueError):
                host._crop_settings = CropSettings()
        if (
            host._crop_settings.zoom_percent > 100
            and not any(
                (
                    host._crop_settings.left_percent,
                    host._crop_settings.right_percent,
                    host._crop_settings.top_percent,
                    host._crop_settings.bottom_percent,
                )
            )
        ):
            # Older projects stored the same rectangle as zoom + pan. Convert
            # it once in the editor facade so the direct-manipulation frame
            # matches the previous render instead of jumping back to 100%.
            visible = 10000 / host._crop_settings.zoom_percent
            hidden = 100 - visible
            left = round(hidden * (host._crop_settings.pan_x_percent + 100) / 200)
            top = round(hidden * (host._crop_settings.pan_y_percent + 100) / 200)
            host._crop_settings = CropSettings(
                left_percent=left,
                right_percent=max(0, round(hidden - left)),
                top_percent=top,
                bottom_percent=max(0, round(hidden - top)),
            )
        host._background_music_path = str((video.files or {}).get("background_music") or "")
        host._watermark_image_path = str((video.files or {}).get("watermark_image") or "")
        host._watermark_video_path = str((video.files or {}).get("watermark_video") or "")
        input_path = host._resolve_video_file(video, ("video_input", "input_video"), ("input", "video.mp4"))
        host._video_path = input_path
        host._video_thumbnail_source = thumbnail_source(video.files.get("thumbnail") or "")
        build = getattr(host, "_build_config", None)
        host._batch_editor_baseline = (video.video_id, build().model_copy(deep=True)) if batch_member and callable(build) else None
        host._replace_logs(host._read_video_logs(video.video_id))
        host.videoPathChanged.emit()
        host.videoThumbnailChanged.emit()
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
        host.audioMixOptionsChanged.emit()
        host.ttsVolumeChanged.emit()
        host.watermarkTextChanged.emit()
        host.watermarkScalePercentChanged.emit()
        host.watermarkKindChanged.emit()
        host.watermarkOpacityPercentChanged.emit()
        host.watermarkOutlinePercentChanged.emit()
        host.watermarkImageChanged.emit()
        host.watermarkVideoChanged.emit()
        host.watermarkStyleChanged.emit()
        host.subtitleSettingsChanged.emit()
        host.cropSettingsChanged.emit()
        host.backgroundMusicChanged.emit()
        host.workflowModeChanged.emit()
        host.projectSetupChanged.emit()
        host.selectedVideoChanged.emit()
        host.processingChanged.emit()
        host.logsChanged.emit()

    def open_project_summary(self, project) -> None:
        host = self._host
        commands = getattr(host, "_project_commands", None)
        if commands is not None and commands.is_deleting(project["key"]):
            host.appAlertRequested.emit("Đang xóa dự án", "Chờ dọn tệp hoàn tất.", "info")
            return
        try:
            root = project_store.project_root_for_key(project["key"])
            if not os.path.isdir(root):
                raise FileNotFoundError(root)
        except (OSError, RuntimeError, ValueError):
            host.appAlertRequested.emit(
                "Không truy cập được dự án" if host._settings_language == "vi" else "Project unavailable",
                "Thư mục dự án chưa được kết nối hoặc đã di chuyển. Kết nối lại ổ đĩa rồi thử mở lại; dữ liệu và danh sách dự án được giữ nguyên."
                if host._settings_language == "vi" else
                "Project folder is disconnected or moved. Reconnect the drive and retry; the project remains registered.", "warning",
            )
            return
        # Save before replacing project identity fields.  In particular,
        # _apply_setup_to_video also snapshots project_type, so doing this
        # after switching projects could assign the next project's type to
        # the previous video.
        self._persist_current_draft(host)
        host._settings_owner_video_id = None
        if project["project_type"] == "batch":
            self._cleanup_batch(project["key"])
        videos = project["videos"]
        host._project_name = project["project_name"]
        host._project_directory = project["project_directory"] or host._project_directory
        host._project_type = project["project_type"]
        host._selected_project_key = project["key"]
        # ``videos`` is already ordered by the persistent batch import order
        # prepared by the presenter; never rebuild this queue from status or
        # updated timestamps.
        host._batch_video_ids = [video.video_id for video in videos] if host._project_type == "batch" else []
        host._refresh_batch_model()
        publisher = getattr(host, "_tiktok_publisher", None)
        if host._project_type == "download":
            host._media_downloader.attach_project(
                host._selected_project_key,
                project_store.project_root_for_key(host._selected_project_key),
            )
        elif host._project_type == "publish":
            if publisher is not None:
                publisher.attach_project(
                    host._selected_project_key,
                    project_store.project_root_for_key(host._selected_project_key),
                )
        elif publisher is not None:
            publisher.detach_project()
        available_video = next((video for video in videos
                                if video.video_id not in getattr(host, "_deleted_video_ids", ())), None)
        if available_video is not None:
            self.select_video(available_video)
        else:
            host.videoPath = ""
            host._selected_video_id = None
            host._settings_owner_video_id = None
            importer = getattr(host, "_project_import", None)
            if importer is not None:
                importer._reset_new_project_setup()
            host._clear_logs()
            host.selectedVideoChanged.emit()
            host.logsChanged.emit()
        host._project_type = project["project_type"]
        host.projectSetupChanged.emit()
        host.batchChanged.emit()
        if host._project_type == "batch":
            host.prepareChannelImport()

    def refresh_videos(self) -> None:
        if self._closed:
            return
        if not hasattr(self._host, "_background_events_timer"):
            # Headless command/test hosts have no Qt dispatcher.
            self._apply_catalog(*self._collect_catalog())
            return
        if self._refresh_running:
            self._refresh_again = True
            return
        self._refresh_running = True

        def collect():
            try:
                snapshot = self._collect_catalog()
                if not self._closed:
                    self._refresh_events.put(("catalog", snapshot))
            except Exception as exc:
                if not self._closed:
                    self._refresh_events.put(("error", str(exc)))

        threading.Thread(target=collect, daemon=True, name="project-catalog-refresh").start()

    def _collect_catalog(self):
        host = self._host
        revision = video_store.metadata_revision()
        projects = project_store.list_projects()
        all_videos = video_store.list_videos(projects=projects)
        summaries = host._build_project_summaries(all_videos, projects)
        records = {project["key"]: project for project in projects}
        for summary in summaries:
            if summary["project_type"] != "publish":
                continue
            try:
                publish_summary = tiktok_publish.summarize(project_store.project_root_for_record(records[summary["key"]]))
            except (OSError, RuntimeError, ValueError):
                continue
            summary.update(
                video_count=publish_summary["item_count"],
                status=publish_summary["status"],
                progress=publish_summary["progress"],
                thumbnail_source=thumbnail_source(publish_summary["thumbnail_path"]),
            )
        missing = host._missing_thumbnail_ids(all_videos)
        return revision, all_videos, summaries, missing

    def _apply_catalog(self, revision, all_videos, summaries, missing_thumbnails):
        host = self._host
        batch_ids = tuple(getattr(host, "_batch_video_ids", ()))
        old_catalog = getattr(host, "_catalog_videos", {})
        previous_batch = tuple(getattr(old_catalog.get(key), "status", None) for key in batch_ids)
        previous_selection = getattr(host, "_selected_video_snapshot", None)
        if previous_selection is None:
            previous_selection = getattr(host, "_catalog_videos", {}).get(host._selected_video_id)
        for video in all_videos:
            host._ensure_video_dimensions(video)
        host._catalog_videos = {video.video_id: video for video in all_videos}
        self._index_catalog_members()
        host.videos.set_videos(all_videos[:40])
        host._project_summaries_by_key = {project["key"]: project for project in summaries}
        host.projects.set_projects(summaries)
        host.single_projects.set_projects([project for project in summaries if project["project_type"] == "single"])
        host.manual_projects.set_projects([project for project in summaries if project["project_type"] == "manual"])
        host.batch_projects.set_projects([project for project in summaries if project["project_type"] == "batch"])
        host.download_projects.set_projects([project for project in summaries if project["project_type"] == "download"])
        host.publish_projects.set_projects([project for project in summaries if project["project_type"] == "publish"])
        host._last_video_metadata_revision = revision
        host._refresh_batch_model()
        host._selected_video_snapshot = host._catalog_videos.get(host._selected_video_id)
        if getattr(host, "_project_catalog_state", "loading") != "ready":
            host._project_catalog_state = "ready"
            signal = getattr(host, "projectCatalogChanged", None)
            if signal is not None:
                signal.emit()
        if previous_selection != host._selected_video_snapshot:
            host.selectedVideoChanged.emit()
        if missing_thumbnails and not host._thumbnail_refresh_running:
            host._thumbnail_refresh_running = True
            import threading

            host._thumbnail_refresh_thread = threading.Thread(
                target=host._create_missing_thumbnails,
                args=(missing_thumbnails,),
                name="haizflow-thumbnail-refresh",
                daemon=True,
            )
            host._thumbnail_refresh_thread.start()
        if (batch_ids != tuple(getattr(host, "_batch_video_ids", ()))
                or previous_batch != tuple(getattr(host._catalog_videos.get(key), "status", None) for key in batch_ids)):
            host.batchChanged.emit()

    def apply_video_metadata_changes(self, video_ids: set[str]) -> bool:
        host = self._host
        host._batch_metadata_settings_changed = False
        host._batch_metadata_results_changed = False
        host._batch_metadata_status_changed = False
        batch_ids = set(getattr(host, "_batch_video_ids", []))
        if self._catalog_members_source is not host._catalog_videos:
            self._index_catalog_members()
        changed = []
        affected_project_keys = set()
        export_only_selected = False
        for video_id in video_ids:
            previous = host._catalog_videos.get(video_id)
            current = video_store.get_video(video_id)
            if previous is None or current is None:
                return False
            if video_id in batch_ids:
                from haizflow.services.batch_settings import FIELDS, ASSETS

                def settings_signature(video):
                    files = dict(getattr(video, "files", {}) or {})
                    return ([getattr(video, field, None) for field in FIELDS.values()],
                            getattr(video, "subtitle_style", None), getattr(video, "subtitle_layout_override", False),
                            [files.get(field) for field in (*ASSETS.values(), "video_input", "thumbnail")],
                            getattr(video, "active_artifacts", {}))
                host._batch_metadata_settings_changed |= settings_signature(previous) != settings_signature(current)
                host._batch_metadata_status_changed |= previous.status != current.status
                host._batch_metadata_results_changed |= any(getattr(previous, field, None) != getattr(current, field, None)
                    for field in ("status", "error", "step", "original_filename"))
            if video_id == host._selected_video_id and getattr(current, "project_type", "") == "manual":
                def preview_fields(video):
                    values = video.model_dump()
                    for field in ("output_speed", "updated_at"):
                        values.pop(field, None)
                    values["active_artifacts"] = {key: value for key, value in
                        dict(values.get("active_artifacts") or {}).items() if key != "export"}
                    return values
                export_only_selected = (previous.output_speed != current.output_speed
                                        and preview_fields(previous) == preview_fields(current))
            host._catalog_videos[video_id] = current
            previous_key = host._video_project_key(previous)
            current_key = host._video_project_key(current)
            if previous_key != current_key:
                self._catalog_members.get(previous_key, {}).pop(video_id, None)
            self._catalog_members.setdefault(current_key, {})[video_id] = None
            changed.append(current)
            affected_project_keys.add(host._video_project_key(previous))
            affected_project_keys.add(host._video_project_key(current))

        for video in changed:
            host.videos.update_video(video)
            host.batch_videos.update_video(video)

        for project_key in affected_project_keys:
            previous_summary = host._project_summaries_by_key.get(project_key)
            if previous_summary is None:
                return False
            project_videos = [host._catalog_videos[key] for key in self._catalog_members.get(project_key, {})]
            summaries = host._build_project_summaries(project_videos, [previous_summary])
            if len(summaries) != 1:
                return False
            summary = summaries[0]
            host._project_summaries_by_key[project_key] = summary
            typed_model = {
                "single": host.single_projects,
                "manual": host.manual_projects,
                "batch": host.batch_projects,
                "download": host.download_projects,
                "publish": host.publish_projects,
            }.get(summary["project_type"])
            if not (host.projects.update_project(summary) and typed_model and typed_model.update_project(summary)):
                return False

        if host._selected_video_id in video_ids:
            if export_only_selected:
                host._selected_video_snapshot = host._catalog_videos[host._selected_video_id]
            else:
                host._selected_video_snapshot = None
                host.selectedVideoChanged.emit()
        return True
