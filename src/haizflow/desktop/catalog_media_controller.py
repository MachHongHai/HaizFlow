"""Catalog projections, thumbnail recovery, and media metadata helpers."""

from __future__ import annotations

import os
import time

from haizflow.desktop.media import thumbnail_source
from haizflow.services import project_store, video_store


class CatalogMediaController:
    """Keeps potentially expensive catalog operations out of the QML facade."""

    def __init__(self, host):
        self._host = host

    @staticmethod
    def thumbnail_retry_signature(source_path: str) -> str:
        normalized = os.path.abspath(source_path) if source_path else "<missing-source>"
        try:
            stat = os.stat(normalized)
        except OSError:
            return f"{normalized}:missing"
        return f"{normalized}:{stat.st_mtime_ns}:{stat.st_size}"

    def missing_thumbnail_ids(self, videos) -> list[str]:
        host = self._host
        known_ids = {video.video_id for video in videos}
        with host._thumbnail_retry_lock:
            host._thumbnail_retry_failures = {
                video_id: failure for video_id, failure in host._thumbnail_retry_failures.items()
                if video_id in known_ids
            }
        missing = []
        for video in videos:
            if thumbnail_source(video.files.get("thumbnail") or ""):
                continue
            source = host._resolve_video_file(video, ("video_input", "input_video"), ("input", "video.mp4"))
            signature = self.thumbnail_retry_signature(source)
            with host._thumbnail_retry_lock:
                failure = host._thumbnail_retry_failures.get(video.video_id)
                if failure and failure[0] != signature:
                    host._thumbnail_retry_failures.pop(video.video_id, None)
                    failure = None
                if failure and (
                    failure[1] >= host._THUMBNAIL_RETRY_MAX_ATTEMPTS
                    or time.monotonic() < failure[2]
                ):
                    continue
            missing.append(video.video_id)
        return missing

    def record_thumbnail_failure(self, video_id: str, signature: str) -> None:
        host = self._host
        with host._thumbnail_retry_lock:
            previous = host._thumbnail_retry_failures.get(video_id)
            attempts = previous[1] + 1 if previous and previous[0] == signature else 1
            delay = min(300.0, host._THUMBNAIL_RETRY_INITIAL_DELAY_SECONDS * (2 ** (attempts - 1)))
            host._thumbnail_retry_failures[video_id] = (signature, attempts, time.monotonic() + delay)

    def clear_thumbnail_failure(self, video_id: str) -> None:
        with self._host._thumbnail_retry_lock:
            self._host._thumbnail_retry_failures.pop(video_id, None)

    def create_missing_thumbnails(self, video_ids) -> None:
        host = self._host
        shutdown_event = getattr(host, "_background_shutdown_event", None)
        try:
            for video_id in video_ids:
                if shutdown_event is not None and shutdown_event.is_set():
                    break
                if video_id in getattr(host, "_deleted_video_ids", ()):
                    continue
                video = video_store.get_video(video_id)
                if not video or thumbnail_source(video.files.get("thumbnail") or ""):
                    continue
                path = host._resolve_video_file(video, ("video_input", "input_video"), ("input", "video.mp4"))
                signature = self.thumbnail_retry_signature(path)
                thumbnail = host._create_video_thumbnail_path(
                    path,
                    host._video_thumbnail_path(video.video_id),
                    cancel_event=shutdown_event,
                    create_directory=False,
                )
                if thumbnail:
                    # A preview decode that started earlier must not save an
                    # old snapshot back into a workspace that was just deleted.
                    video_store.save_generated_thumbnail(video_id, thumbnail,
                        expected_input=video.files.get("video_input") or video.files.get("input_video") or "")
                    self.clear_thumbnail_failure(video.video_id)
                else:
                    self.record_thumbnail_failure(video.video_id, signature)
        finally:
            host._log_queue.put("__THUMBNAILS_READY__")

    def refresh_batch_model(self) -> None:
        host = self._host
        videos, valid_ids = [], []
        catalog = getattr(host, "_catalog_videos", {})
        deleted = getattr(host, "_deleted_video_ids", ())
        revision = getattr(host, "_last_video_metadata_revision", None)
        changes = video_store.metadata_changes_since(revision) if revision is not None and catalog else None
        changed_ids = changes[1] if changes is not None else None
        pending = getattr(getattr(host, "_project_commands", None), "_video_deletions", ())
        preparing = getattr(getattr(host, "_video_exports", None), "_preparing_video_ids", ())
        for video_id in host._batch_video_ids:
            if video_id in pending or video_id in preparing:
                valid_ids.append(video_id)
                if video_id in catalog:
                    videos.append(catalog[video_id])
                continue
            if video_id in deleted:
                continue
            video = catalog.get(video_id)
            if video is None or changed_ids is None or video_id in changed_ids:
                video = video_store.get_video(video_id)
            if video:
                valid_ids.append(video_id)
                videos.append(self.ensure_video_dimensions(video))
        host._batch_video_ids = valid_ids
        host.batch_videos.set_videos(videos)

    def ensure_video_dimensions(self, video):
        if video.video_width > 0 and video.video_height > 0:
            return video
        path = self._host._resolve_video_file(video, ("video_input", "input_video"), ("input", "video.mp4"))
        self._host._dimension_probe.request(video.video_id, path)
        return video

    def on_video_dimensions_ready(self, video_id: str, width: int, height: int) -> None:
        host = self._host
        if host._shutdown_started or video_id in host._deleted_video_ids:
            return
        changes = {"video_width": width, "video_height": height}
        video = video_store.get_video(video_id)
        if (video and video.project_type == "batch" and video.project_key
                and min(width, height) > 0 and min(video.video_width, video.video_height) <= 0):
            from haizflow.services import batch_settings
            from haizflow.schemas.video import SubtitleStyle

            project = project_store.get_project(video.project_key) or {}
            shared = (project.get("batch_settings") or {}).get("values") or {}
            style = shared.get("subtitleStyle")
            actual = {**video.subtitle_style.model_dump(), "manual": video.subtitle_layout_override}
            if style == actual:
                # Apply used the unscaled shared style before the probe finished.
                # Do not turn that into a per-video override or touch a custom style.
                sized = video.model_copy(update=changes)
                scaled = dict(batch_settings.values_for_video(shared, sized)["subtitleStyle"])
                scaled.pop("manual", None)
                changes["subtitle_style"] = SubtitleStyle.model_validate(scaled)
        video_store.update_video(video_id, **changes)
        host._log_queue.put("__VIDEO_DIMENSIONS_READY__")
