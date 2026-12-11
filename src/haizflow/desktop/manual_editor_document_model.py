from __future__ import annotations

from concurrent.futures import CancelledError, ThreadPoolExecutor
import hashlib
import json
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from pydantic_core import SchemaSerializer, core_schema

from haizflow.schemas.editor import EditorDocument
from haizflow.services import desktop_videos, editor_documents


_PAYLOAD_COPY = SchemaSerializer(core_schema.any_schema())


def _copy_payload(value):
    # These are model_dump/JSON-shaped payloads. Native Pydantic copying keeps
    # nested containers detached without Python deepcopy's per-field walk.
    return _PAYLOAD_COPY.to_python(value, mode="python")


class ManualEditorDocumentModel(QObject):
    changed = Signal()
    clipsChanged = Signal()
    waveformsChanged = Signal()
    ocrLayersChanged = Signal()
    selectionChanged = Signal()
    _waveformReady = Signal(str, str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._video_id = ""
        self._document: EditorDocument | None = None
        self._selected_clip_ids: list[str] = []
        self._selected_track_id = ""
        self._waveforms: dict[str, list[float]] = {}
        self._waveform_revision = 0
        self._clip_payloads = None
        self._ocr_timeline_bounds = None
        self._subtitle_payloads = None
        self._revision = 0
        self._asset_waveform_keys = {}
        self._waveform_pending: set[str] = set()
        self._waveform_futures: dict[str, object] = {}
        self._waveform_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="editor-waveform"
        )
        self._closed = False
        self._waveform_notifications = QTimer(self)
        self._waveform_notifications.setSingleShot(True)
        self._waveform_notifications.setInterval(250)
        self._waveform_notifications.timeout.connect(self._notify_waveforms)
        self.changed.connect(self._invalidate_clip_payloads)
        self.changed.connect(self.ocrLayersChanged)
        self.ocrLayersChanged.connect(self._refresh_ocr_timeline_bounds)
        self.changed.connect(self.clipsChanged)
        self._waveformReady.connect(self._accept_waveform)

    @property
    def document_object(self) -> EditorDocument | None:
        return self._document

    @property
    def video_id(self) -> str:
        return self._video_id

    def load(self, video) -> None:
        video_id = str(getattr(video, "video_id", "") or "") if video else ""
        document = editor_documents.ensure(video) if video_id else None
        selection_changed = video_id != self._video_id
        if selection_changed:
            self._cancel_waveforms()
        self._video_id = video_id
        self._document = document
        self._clip_payloads = self._subtitle_payloads = None
        if selection_changed:
            self._selected_clip_ids = []
            self._selected_track_id = ""
            self.selectionChanged.emit()
        self._schedule_waveforms()
        self.changed.emit()

    def clear(self) -> None:
        if not self._video_id and self._document is None:
            return
        self._video_id = ""
        self._document = None
        self._clip_payloads = self._subtitle_payloads = None
        self._selected_clip_ids = []
        self._selected_track_id = ""
        self._cancel_waveforms()
        self.selectionChanged.emit()
        self.changed.emit()

    def set_document(self, document: EditorDocument | None) -> None:
        self._document = document
        # Selection notifications can synchronously re-enter QML getters.
        # Invalidate before the first signal, not only on the final changed.
        self._clip_payloads = self._subtitle_payloads = None
        selection_payload_changed = bool(self._selected_clip_ids)
        if document is not None:
            self._video_id = document.video_id
            existing = {clip.clip_id for clip in document.clips}
            selected = [clip_id for clip_id in self._selected_clip_ids if clip_id in existing]
            if selected != self._selected_clip_ids:
                self._selected_clip_ids = selected
                self.selectionChanged.emit()
                selection_payload_changed = False
        else:
            self._video_id = ""
            self._selected_clip_ids = []
            self._selected_track_id = ""
        if selection_payload_changed:
            self.selectionChanged.emit()
        self._schedule_waveforms()
        self.changed.emit()

    @Property(str, notify=changed)
    def videoId(self) -> str:
        return self._video_id

    @Property("QVariantMap", notify=changed)
    def document(self) -> dict:
        return self._document.model_dump() if self._document else {}

    @Property("QVariantList", notify=changed)
    def sourceEditDecisions(self) -> list[dict]:
        return [item.model_dump() for item in self._document.sequence.edit_decisions] if self._document else []

    @Property("QVariantList", notify=changed)
    def mainSourceClips(self) -> list[dict]:
        if not self._document or not self._document.sequence.main_source_clips:
            return []
        from haizflow.services.manual_assembly import clip_rows

        return clip_rows(self._document)

    @Property("QVariantList", notify=changed)
    def tracks(self) -> list[dict]:
        if not self._document:
            return []
        from haizflow.services.ocr_layers import EXTRA_LAYERS_ENABLED

        return [item.model_dump() for item in sorted(self._document.tracks, key=lambda value: value.order)
                if item.kind != "ocr" or EXTRA_LAYERS_ENABLED]

    @Property("QVariantList", notify=ocrLayersChanged)
    def ocrLayers(self) -> list[dict]:
        if not self._document:
            return []
        from haizflow.services import video_store
        from haizflow.services.ocr_layers import detected_region, layers

        video = video_store.get_video(self._video_id)
        return layers(video, self._document, detected_region(video)) if video else []

    @Property("QVariantList", notify=clipsChanged)
    def clips(self) -> list[dict]:
        if not self._document:
            return []
        if self._clip_payloads is not None:
            return [{**_copy_payload(payload), **({"waveform": list(self._waveforms[key])} if key in self._waveforms else {})}
                    for payload, key in self._clip_payloads]
        order = {item.track_id: item.order for item in self._document.tracks}
        values = sorted(
            self._document.clips,
            key=lambda item: (order.get(item.track_id, 999), item.start_ms, item.clip_id),
        )
        result: list[dict] = []
        cached = []
        assets_by_id = {asset.asset_id: asset for asset in self._document.assets}
        from haizflow.services.ocr_layers import EXTRA_LAYERS_ENABLED

        for item in values:
            if item.kind == "ocr" and not EXTRA_LAYERS_ENABLED:
                continue
            payload = self._visible_clip_payload(item)
            if not payload:
                continue
            asset = assets_by_id.get(item.asset_id)
            key = ""
            if asset is not None:
                payload["asset_duration_ms"] = asset.duration_ms
                key = self._waveform_key(asset)
            cached.append((payload, key))
            result.append({**_copy_payload(payload), **({"waveform": list(self._waveforms[key])} if key in self._waveforms else {})})
        self._clip_payloads = cached
        return result

    def _visible_clip_payload(self, clip):
        payload = clip.model_dump()
        if clip.kind == "ocr" and clip.metadata.get("primary_ocr") and self._ocr_timeline_bounds:
            from haizflow.services.ocr_layers import intersect_timing

            start, duration = intersect_timing(clip.start_ms, clip.duration_ms, self._ocr_timeline_bounds)
            if not duration:
                return {}
            payload.update(start_ms=start, duration_ms=duration)
        return payload

    def _refresh_ocr_timeline_bounds(self):
        from haizflow.services import ocr_layers, video_store

        bounds = None
        if self._document and self._document.sequence.main_source_clips:
            video = video_store.get_video(self._video_id)
            if video:
                bounds = ocr_layers.retained_edit_bounds(video, self._document.sequence.duration_ms)
        if bounds != self._ocr_timeline_bounds:
            self._ocr_timeline_bounds = bounds
            if self._clip_payloads is not None:
                self._clip_payloads = None
                self.clipsChanged.emit()
                if self._selected_clip_ids == [ocr_layers.PRIMARY_CLIP]:
                    self.selectionChanged.emit()

    def _invalidate_clip_payloads(self):
        self._revision += 1
        self._clip_payloads = None
        self._subtitle_payloads = None
        self._asset_waveform_keys = {asset.asset_id: self._waveform_key(asset)
                                    for asset in self._document.assets} if self._document else {}

    def _notify_waveforms(self):
        self._waveform_revision += 1
        self.waveformsChanged.emit()

    @Property(int, notify=waveformsChanged)
    def waveformRevision(self):
        return self._waveform_revision

    @Slot(str, result="QVariantList")
    def waveformPeaks(self, asset_id):
        return list(self._waveforms.get(self._asset_waveform_keys.get(asset_id, ""), []))

    @staticmethod
    def _waveform_key(asset) -> str:
        return str(asset.fingerprint or asset.path or asset.asset_id)

    def _cancel_waveforms(self):
        for future in tuple(self._waveform_futures.values()):
            future.cancel()
        self._waveform_futures.clear()
        self._waveform_pending.clear()

    @staticmethod
    def _cached_waveform(source_path, key, directory):
        cache = directory / (hashlib.sha256(key.encode()).hexdigest() + ".json") if directory else None
        if cache:
            try:
                payload = json.loads(cache.read_text(encoding="utf-8"))
                peaks = payload.get("peaks")
                if (payload.get("version") == 1 and isinstance(peaks, list) and len(peaks) == 96
                        and all(isinstance(value, (int, float)) and 0 <= value <= 1 for value in peaks)):
                    return payload
            except (OSError, ValueError, AttributeError):
                pass
        payload = desktop_videos.analyze_voice_reference(source_path, 96)
        if cache and directory.is_dir() and payload.get("durationMs", 0) > 0:
            temporary = None
            try:
                descriptor, temporary = tempfile.mkstemp(prefix=".waveform-", suffix=".tmp", dir=directory)
                with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                    json.dump({**payload, "version": 1}, output)
                os.replace(temporary, cache)
            except OSError:
                pass  # Deleting a project must not recreate it from a worker.
            finally:
                if temporary:
                    try:
                        Path(temporary).unlink(missing_ok=True)
                    except OSError:
                        pass
        return payload

    def _schedule_waveforms(self) -> None:
        if self._closed or self._document is None:
            return
        video_id = self._document.video_id
        try:
            directory = editor_documents.document_path(video_id).parent / "waveforms"
            directory.mkdir(parents=True, exist_ok=True)
        except (OSError, RuntimeError, ValueError):
            directory = None
        for asset in self._document.assets:
            if asset.kind not in {"source", "audio"} or not asset.path:
                continue
            key = self._waveform_key(asset)
            if key in self._waveforms or key in self._waveform_pending:
                continue
            self._waveform_pending.add(key)
            future = self._waveform_executor.submit(
                self._cached_waveform, asset.path, key, directory
            )
            self._waveform_futures[key] = future

            def deliver(completed, *, expected_video=video_id, expected_key=key):
                try:
                    analysis = completed.result()
                except (CancelledError, OSError, RuntimeError, ValueError):
                    analysis = {"peaks": []}
                if not self._closed:
                    self._waveformReady.emit(expected_video, expected_key, (completed, analysis))

            future.add_done_callback(deliver)

    @Slot(str, str, object)
    def _accept_waveform(self, video_id: str, key: str, analysis) -> None:
        completed = None
        if isinstance(analysis, tuple):
            completed, analysis = analysis
        if completed is None or self._waveform_futures.get(key) is completed:
            self._waveform_pending.discard(key)
            self._waveform_futures.pop(key, None)
        if self._closed:
            return
        peaks = analysis.get("peaks", []) if isinstance(analysis, dict) else []
        if peaks:
            self._waveforms[key] = [max(0.0, min(1.0, float(value))) for value in peaks]
            while len(self._waveforms) > 1024:
                self._waveforms.pop(next(iter(self._waveforms)))
            if (self._document is not None and self._document.video_id == video_id
                    and not self._waveform_notifications.isActive()):
                self._waveform_notifications.start()

    def close(self) -> None:
        self._closed = True
        self._waveform_notifications.stop()
        self._waveform_pending.clear()
        self._waveform_futures.clear()
        self._waveform_executor.shutdown(wait=False, cancel_futures=True)

    @Property("QVariantList", notify=changed)
    def assets(self) -> list[dict]:
        return [item.model_dump() for item in self._document.assets] if self._document else []

    @Property("QVariantList", notify=changed)
    def styles(self) -> list[dict]:
        return [item.model_dump() for item in self._document.styles] if self._document else []

    @Property("QVariantMap", notify=changed)
    def defaultSubtitleStyle(self) -> dict:
        if not self._document:
            return {}
        style = next(
            (
                item for item in self._document.styles
                if item.style_id == self._document.default_subtitle_style_id
            ),
            None,
        )
        return style.model_dump() if style else {}

    @Property("QVariantList", notify=changed)
    def subtitleSegments(self) -> list[dict]:
        if not self._document:
            return []
        if self._subtitle_payloads is not None:
            return _copy_payload(self._subtitle_payloads)
        clips = sorted(
            (
                clip for clip in self._document.clips
                if clip.track_id == "subtitles" and clip.enabled and clip.segment_id
            ),
            key=lambda clip: (clip.start_ms, clip.clip_id),
        )
        result: list[dict] = []
        for clip in clips:
            stored = clip.metadata.get("segment_payload")
            segment = _copy_payload(stored) if isinstance(stored, dict) else {}
            segment.update(
                segment_id=clip.segment_id,
                text=clip.name,
                start=clip.start_ms / 1000,
                end=(clip.start_ms + clip.duration_ms) / 1000,
                _style=editor_documents.resolved_text_style(self._document, clip).model_dump(),
                _uses_style_override=bool(clip.style_override),
            )
            result.append(segment)
        self._subtitle_payloads = result
        return _copy_payload(result)

    @Property("QVariantList", notify=changed)
    def markers(self) -> list[dict]:
        return [item.model_dump() for item in self._document.markers] if self._document else []

    @Property(int, notify=changed)
    def durationMs(self) -> int:
        return int(self._document.sequence.duration_ms) if self._document else 0

    @Property("QVariantList", notify=selectionChanged)
    def selectedClipIds(self) -> list[str]:
        return list(self._selected_clip_ids)

    @Property(str, notify=selectionChanged)
    def selectedTrackId(self) -> str:
        return self._selected_track_id

    @Property("QVariantMap", notify=selectionChanged)
    def selectedClip(self) -> dict:
        if not self._document or len(self._selected_clip_ids) != 1:
            return {}
        clip = editor_documents.clip_by_id(self._document, self._selected_clip_ids[0])
        if clip is None:
            return {}
        payload = self._visible_clip_payload(clip)
        if clip.kind in {"text", "subtitle"}:
            style = editor_documents.resolved_text_style(self._document, clip)
            payload["resolved_style"] = style.model_dump()
            if clip.kind == "subtitle":
                payload["warnings"] = self._subtitle_warnings(clip)
        return payload

    def _subtitle_warnings(self, clip) -> list[dict[str, str]]:
        if self._document is None:
            return []
        warnings: list[dict[str, str]] = []
        segment = clip.metadata.get("segment_payload") or {}
        if segment.get("translation_warning_text") == clip.name:
            for code in segment.get("translation_warnings", []):
                warnings.append({"code": str(code), "message": (
                    "Bản dịch có ký tự hoặc nội dung bất thường. Hãy kiểm tra câu này."
                    if code == "invalid_text" else
                    "Câu dịch có thể cần chỉnh sửa. Hãy đối chiếu với lời thoại gốc."
                )})
        duration_seconds = max(0.001, clip.duration_ms / 1000)
        characters = len("".join(str(clip.name or "").split()))
        cps = characters / duration_seconds
        if cps > 20:
            warnings.append({
                "code": "reading_speed",
                "message": "Phụ đề hiện quá nhanh. Kéo dài đoạn hoặc rút gọn nội dung.",
            })
        clip_end = clip.start_ms + clip.duration_ms
        overlaps = any(
            other.clip_id != clip.clip_id
            and other.track_id == "subtitles"
            and other.enabled
            and clip.start_ms < other.start_ms + other.duration_ms
            and other.start_ms < clip_end
            for other in self._document.clips
        )
        if overlaps:
            warnings.append({
                "code": "overlap",
                "message": "Đoạn này đang chồng thời gian với một phụ đề khác.",
            })

        # The renderer shows long cues as successive phrases, not simultaneous
        # wrapped lines. Counting the full paragraph here reported impossible
        # 30+ line layouts even when every visible phrase fits the safe area.
        return warnings

    @Slot(str, bool)
    def selectClip(self, clip_id: str, additive: bool = False) -> None:
        clip_id = str(clip_id or "")
        if not clip_id:
            self.clearSelection()
            return
        selected = list(self._selected_clip_ids) if additive else []
        if clip_id in selected:
            selected.remove(clip_id)
        else:
            selected.append(clip_id)
        if selected == self._selected_clip_ids:
            return
        self._selected_clip_ids = selected
        if self._document:
            clip = editor_documents.clip_by_id(self._document, clip_id)
            self._selected_track_id = clip.track_id if clip else ""
        self.selectionChanged.emit()

    @Slot(str)
    def selectTrack(self, track_id: str) -> None:
        track_id = str(track_id or "")
        if track_id == self._selected_track_id and not self._selected_clip_ids:
            return
        self._selected_track_id = track_id
        self._selected_clip_ids = []
        self.selectionChanged.emit()

    @Slot()
    def clearSelection(self) -> None:
        if not self._selected_clip_ids and not self._selected_track_id:
            return
        self._selected_clip_ids = []
        self._selected_track_id = ""
        self.selectionChanged.emit()
