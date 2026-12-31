"""MCP access to supported single-source Manual editing and library operations."""

from __future__ import annotations

import hashlib
import math
from typing import Annotated, Literal

from pydantic import Field

from haizflow.core import title_entrance
from haizflow.services import editor_documents, manual_automation, manual_images, manual_media_layers, manual_position

TimeMs = Annotated[int, Field(ge=0)]


class McpEditorCommands:
    @staticmethod
    def _layer_stacks(document):
        from haizflow.services import ocr_layers

        return {
            "visual": list(reversed(manual_images._visual_stack(document))),
            "mask": ocr_layers.stack(document),
            "audio": manual_media_layers.audio_stack(document),
        }

    @staticmethod
    def _timeline_revision(video, document) -> str:
        # Editor revisions alone can repeat after undo or a source replacement.
        # Hash the snapshot and source generation without returning file paths.
        digest = hashlib.sha256(document.model_dump_json().encode("utf-8"))
        digest.update(f"{video.video_id}:{video.created_at}:{video.manual_tool_generations.get('source', 0)}".encode())
        return digest.hexdigest()

    def _library_items(
        self, usage: Literal["all", "source", "image", "video", "audio", "watermark-video"] = "all",
        offset: int = 0, limit: int = 20,
    ) -> dict:
        from haizflow.desktop.mcp_commands import page
        from haizflow.services import media_library

        return page([
            {key: row[key] for key in ("id", "name", "kind", "extension", "bytes", "durationMs")}
            for row in media_library.list_items() if media_library.accepts(row, usage)
        ], offset, min(limit, 50))

    def _editor_layers(self, video_id: str, offset: int = 0, limit: int = 20) -> dict:
        from haizflow.desktop.mcp_commands import page
        from haizflow.services import manual_titles, ocr_layers
        from haizflow.services.ocr_regions import normalized_blur_strength

        video = self._selected(video_id, idle=False, manual=True)
        document = editor_documents.load(video_id)
        if document is None:
            return {"revision": None, "items": [], "total": 0}
        tracks = {row.track_id: row for row in document.tracks}
        stacks = self._layer_stacks(document)
        positions = {row.track_id: (group, index) for group, stack in stacks.items()
                     for index, row in enumerate(stack)}

        def details(clip):
            track = tracks.get(clip.track_id)
            row = {key: getattr(clip, key) for key in
                   ("clip_id", "track_id", "kind", "name", "start_ms", "duration_ms", "enabled", "muted")}
            row.update(order=track.order if track else 0, locked=bool(track and track.locked),
                       visible=bool(track and track.visible), track_muted=bool(track and track.muted))
            group, index = positions.get(clip.track_id, (None, None))
            row.update(stack_group=group, stack_index=index)
            if clip.kind == "ocr":
                primary = clip.clip_id == ocr_layers.PRIMARY_CLIP
                raw_region = clip.metadata.get("region")
                if primary and video.original_subtitle_region_override:
                    raw_region = video.original_subtitle_region_override
                region = ({key: raw_region[key] for key in ("x_percent", "y_percent", "width_percent", "height_percent")
                           if type(raw_region.get(key)) in {int, float} and math.isfinite(raw_region[key])}
                          if isinstance(raw_region, dict) else None)
                row.update(primary=primary, pending=bool(clip.metadata.get("pending")),
                           mode=(video.original_subtitle_removal_mode if video.remove_original_subtitles else "keep")
                           if primary else clip.metadata.get("removal_mode"),
                           region=region, blur_strength=normalized_blur_strength(clip.metadata.get("blur_strength", 100)))
            if clip.kind in {"video", "audio"}:
                row["volume_percent"] = clip.volume_percent
            if manual_images.is_transform_clip(clip):
                row["transform"] = clip.transform.model_dump(mode="json")
                row["point_times_ms"] = [clip.start_ms + t for t in manual_position.point_times(clip)]
            if manual_automation.kind(clip):
                row["points"] = [{**point, "time_ms": clip.start_ms + point["time_ms"]}
                                 for point in manual_automation.points(clip)]
            if title_entrance.is_title(clip):
                row["title"] = manual_titles.title_payload(document, clip).model_dump(mode="json")
            elif title_entrance.supports_effects(clip):
                row["effects"] = title_entrance.profile(clip).model_dump(mode="json")
            return row

        clips = [c for c in document.clips if c.kind in {"ocr", "audio", "image", "video", "text"}]
        clips.sort(key=lambda c: (tracks[c.track_id].order if c.track_id in tracks else 0, c.start_ms))
        result = page(clips, offset, min(limit, 30))
        result["items"] = [details(clip) for clip in result["items"]]
        return {"revision": self._timeline_revision(video, document), "duration_ms": document.sequence.duration_ms,
                "subtitle_track": {"track_id": "subtitles", "stack_group": "visual",
                                   "stack_index": positions["subtitles"][1],
                                   "locked": any(row.locked for row in tracks.values()
                                                 if row.track_id in {"subtitles", "voice"})}
                if "subtitles" in positions else None, **result}

    def _editor_target(self, video_id, expected_revision, *clip_ids):
        video = self._selected(video_id, manual=True)
        document = editor_documents.load(video_id)
        if not document or self._timeline_revision(video, document) != expected_revision:
            raise ValueError("The editor revision changed. Read editor_layers again before editing.")
        if getattr(self.host, "manualMediaImportBusy", False):
            raise ValueError("Wait for the current layer import to finish.")
        if not (video.files or {}).get("video_input"):
            raise ValueError("Import a source before editing timeline layers.")
        clips = [editor_documents.clip_by_id(document, cid) for cid in clip_ids]
        if any(clip is None for clip in clips):
            raise ValueError("Unknown clip ID. Read editor_layers again.")
        locked = {track.track_id for track in document.tracks if track.locked}
        if any(clip.track_id in locked for clip in clips):
            raise ValueError("The requested layer is locked.")
        return video, document, clips

    def _library_source(self, project_id: str, media_id: str) -> dict:
        from haizflow.services import media_library

        project = self._current_project(project_id)
        if project["project_type"] not in {"manual", "single", "batch"}:
            raise ValueError("Choose an Automatic, Manual or Batch project.")
        path = media_library.find_path(media_id, "source")
        if not path:
            raise ValueError("Choose a compatible source ID from library_items.")
        if project["project_type"] == "batch":
            return self._batch_import(project_id, [path])
        return self._import_video(project_id, path)

    def _layer_add(
        self, video_id: str, expected_revision: str, kind: Literal["image", "video", "audio"],
        media_id: str, start_ms: TimeMs,
    ) -> dict:
        from haizflow.services import media_library

        video, document, _ = self._editor_target(video_id, expected_revision)
        if start_ms >= document.sequence.duration_ms:
            raise ValueError("The layer must start inside the timeline.")
        usage = "source" if kind == "audio" else kind
        path = media_library.find_path(media_id, usage)
        if not path:
            raise ValueError("Choose a compatible item ID from library_items.")
        source = self.host._video_source_key(video)
        if kind == "image":
            clip_id = self.host.addManualImage(video_id, source, path, start_ms)
            return {"accepted": bool(clip_id), "clip_id": clip_id or None}
        return self._accepted(self.host.addManualLayerMedia(video_id, source, kind, path, start_ms))

    def _mask_add(self, video_id: str, expected_revision: str, mode: Literal["blur", "patch"], start_ms: TimeMs) -> dict:
        video, document, _ = self._editor_target(video_id, expected_revision)
        if start_ms + 80 > document.sequence.duration_ms:
            raise ValueError("A masking layer needs at least 80 ms within the timeline.")
        clip_id = self.host.addManualMaskLayer(video_id, self.host._video_source_key(video), mode, start_ms)
        return {"accepted": bool(clip_id), "clip_id": clip_id or None, "needs_apply": bool(clip_id and mode == "patch")}

    def _mask_update(
        self, video_id: str, expected_revision: str, clip_id: str, mode: Literal["blur", "patch"],
        x: float, y: float, width: float, height: float,
    ) -> dict:
        from haizflow.services.ocr_layers import PRIMARY_CLIP
        from haizflow.services.ocr_regions import normalize_region

        _, _, (clip,) = self._editor_target(video_id, expected_revision, clip_id)
        if clip.kind != "ocr" or clip_id == PRIMARY_CLIP:
            raise ValueError("Choose an added masking layer. Use source_cover/configure for the primary region.")
        region = normalize_region({"x_percent": x, "y_percent": y, "width_percent": width, "height_percent": height})
        return self._accepted(self.host.updateOcrLayer(clip_id, region, mode))

    def _mask_range(
        self, video_id: str, expected_revision: str, clip_id: str, start_ms: TimeMs, end_ms: TimeMs,
    ) -> dict:
        _, document, (clip,) = self._editor_target(video_id, expected_revision, clip_id)
        if clip.kind != "ocr" or end_ms - start_ms < 80 or end_ms > document.sequence.duration_ms:
            raise ValueError("Choose a masking layer and a range of at least 80 ms within the timeline.")
        return self._accepted(self.host.setOcrLayerRange(clip_id, start_ms, end_ms))

    def _mask_strength(
        self, video_id: str, expected_revision: str, clip_id: str,
        strength: Annotated[int, Field(ge=10, le=200)],
    ) -> dict:
        video, _, (clip,) = self._editor_target(video_id, expected_revision, clip_id)
        if clip.kind != "ocr":
            raise ValueError("Choose a blur layer.")
        return self._accepted(self.host.setOcrBlurStrength(video_id, self.host._video_source_key(video), clip_id, strength))

    def _layer_order(
        self, video_id: str, expected_revision: str, group: Literal["visual", "mask", "audio"],
        track_id: str, anchor_id: str, in_front: bool,
    ) -> dict:
        video, document, _ = self._editor_target(video_id, expected_revision)
        tracks = {track.track_id: track for track in self._layer_stacks(document)[group]}
        if track_id == anchor_id or not {track_id, anchor_id} <= tracks.keys():
            raise ValueError("Choose distinct tracks in the requested stack. Read editor_layers for stack_group.")
        if tracks[track_id].locked or tracks[anchor_id].locked:
            raise ValueError("The requested layer is locked.")
        method = getattr(self.host, {"visual": "moveManualVisualTrack", "mask": "moveManualMaskLayer",
                                     "audio": "moveManualAudioTrack"}[group])
        return self._accepted(method(video_id, self.host._video_source_key(video), track_id, anchor_id, in_front))

    def _layer_effects(
        self, video_id: str, expected_revision: str, clip_id: str,
        entrance: title_entrance.EntranceEffect | None = None, exit: title_entrance.EntranceEffect | None = None,
        entrance_ms: Annotated[int, Field(ge=title_entrance.MIN_MS, le=title_entrance.MAX_MS)] | None = None,
        exit_ms: Annotated[int, Field(ge=title_entrance.MIN_MS, le=title_entrance.MAX_MS)] | None = None,
    ) -> dict:
        """Set entrance/exit effects on a title, inserted image or video; omitted fields are retained."""
        video, _, (clip,) = self._editor_target(video_id, expected_revision, clip_id)
        if not title_entrance.supports_effects(clip):
            raise ValueError("Choose a title, inserted image or inserted video.")
        patch = {key: value for key, value in (("entrance", entrance), ("exit", exit),
                 ("entrance_ms", entrance_ms), ("exit_ms", exit_ms)) if value is not None}
        if not patch:
            raise ValueError("Provide at least one effect field.")
        return self._accepted(self.host.updateManualLayerEffects(
            video_id, self.host._video_source_key(video), clip_id, patch))

    def _layer_point(
        self, video_id: str, expected_revision: str, clip_id: str,
        action: Literal["set", "move", "remove"], time_ms: TimeMs,
        values: dict[str, float] | None = None, new_time_ms: TimeMs | None = None,
    ) -> dict:
        video, _, (clip,) = self._editor_target(video_id, expected_revision, clip_id)
        kind = manual_automation.kind(clip)
        fields = {"mask": set(manual_automation.MASK_FIELDS), "volume": {"volume_percent"}}.get(kind)
        if fields is None:
            if not manual_images.is_transform_clip(clip):
                raise ValueError("This clip has no editable motion or volume points.")
            fields = manual_position.EDITABLE_FIELDS
        for time in (time_ms, new_time_ms):
            if time is not None and not clip.start_ms <= time < clip.start_ms + clip.duration_ms:
                raise ValueError("Use absolute timeline milliseconds inside the clip.")
        args = (video_id, self.host._video_source_key(video), clip_id, time_ms)
        if action == "set" and new_time_ms is None:
            if values and (set(values) - fields or any(not math.isfinite(v) for v in values.values())):
                raise ValueError("Use finite values for fields supported by this layer.")
            return self._accepted(self.host.editManualPosition(*args, values or {}, True))
        if action == "remove" and values is None and new_time_ms is None:
            return self._accepted(self.host.removeManualPositionPoint(*args))
        if action == "move" and values is None and new_time_ms is not None:
            position = self.host.moveManualPositionPoint(*args, new_time_ms)
            return {"accepted": position >= 0, "time_ms": position if position >= 0 else None}
        raise ValueError("Use values for set, new_time_ms for move, and neither for remove.")

    def _title_templates(self) -> dict:
        from haizflow.core import title_entrance
        from haizflow.services.manual_titles import INTRO_TEMPLATES, TITLE_BACKGROUNDS

        return {"presets": ["plain", *TITLE_BACKGROUNDS, *INTRO_TEMPLATES],
                "entrance_effects": list(title_entrance.EFFECTS),
                "exit_effects": list(title_entrance.EFFECTS),
                "intro_defaults": {key: {"size": row["size"], "color": row["foreground"]}
                                   for key, row in INTRO_TEMPLATES.items()}}

    def _title_save(self, video_id: str, expected_revision: str, title: dict, clip_id: str = "") -> dict:
        from haizflow.services import manual_titles

        video, document, clips = self._editor_target(video_id, expected_revision, *([clip_id] if clip_id else []))
        if clips and (not title_entrance.is_title(clips[0]) or any(
            track.track_id == clips[0].track_id and track.locked for track in document.tracks
        )):
            raise ValueError("Choose an editable title clip.")
        if set(title) - manual_titles.Title.model_fields.keys():
            raise ValueError("Unknown title fields.")
        data = manual_titles.Title.model_validate(title, strict=True).model_dump(
            exclude=title_entrance.LayerEffects.model_fields.keys() - title.keys())
        result = self.host.saveManualTitle(video_id, self.host._video_source_key(video), clip_id, data)
        return {"accepted": bool(result), "clip_id": result or None}

    def _subtitle_add(
        self, video_id: str, expected_revision: str, time_ms: TimeMs,
        text: Annotated[str, Field(min_length=1, max_length=1000)],
    ) -> dict:
        video, document, _ = self._editor_target(video_id, expected_revision)
        if not text.strip() or time_ms + 120 > document.sequence.duration_ms:
            raise ValueError("Enter subtitle text at a position inside the timeline.")
        if any(track.track_id == "subtitles" and track.locked for track in document.tracks):
            raise ValueError("The subtitle track is locked.")
        segment_id = self.host.addManualSubtitle(video_id, self.host._video_source_key(video), time_ms, text)
        return {"accepted": bool(segment_id), "segment_id": segment_id or None}
