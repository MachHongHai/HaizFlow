"""Bind a resumable task to its original processing settings and inputs."""

from __future__ import annotations

import json
from pathlib import Path

from haizflow.schemas.video import VideoConfig
from haizflow.core.translation_models import is_cloud_model


_IDENTITY = {"project_name", "project_directory", "project_key", "project_id", "project_type", "review_approved"}
_MANUAL_FIELDS = {
    "source": set(), "separation": set(),
    "translation": {"source_language", "target_language", "speech_recognition_model",
                    "translation_model", "translator_provider", "enable_audio_separation"},
    "recognition": {"source_language", "speech_recognition_model", "enable_audio_separation"},
    "image": {"remove_original_subtitles", "original_subtitle_removal_mode", "original_subtitle_region_override", "crop", "subtitle_style"},
    "voice": {"target_language", "tts_provider", "tts_voice", "speaker_mode"},
    "subtitle": {"subtitle_style"},
}


def configuration_snapshot(video, device: str, config=None) -> dict:
    tool = str(getattr(video, "manual_target_tool", "") or "")
    defaults = VideoConfig().model_dump(mode="json")
    # Missing fields in legacy paused records predate the new-project default.
    # Never reinterpret an existing checkpoint as a new VieNeu configuration.
    defaults.update(tts_provider="omnivoice", tts_voice="omnivoice:female")
    fields = set(defaults) - _IDENTITY
    if getattr(video, "project_type", "single") == "manual":
        fields = _MANUAL_FIELDS.get(tool, fields)
    guidance_fields = {"gemini_translation_instructions", "gemini_translation_glossary", "gemini_translation_style",
                       "translation_reasoning_effort"}
    model = getattr(config, "translation_model", getattr(video, "translation_model", ""))
    if is_cloud_model(str(model)) and (not tool or tool in {"translation", "export"}):
        fields = fields | guidance_fields
    else:
        fields = fields - guidance_fields
    if not getattr(config if config is not None else video, "translation_reasoning_effort", ""):
        fields = fields - {"translation_reasoning_effort"}  # Preserve pre-picker paused tasks and caches.
    settings = {}
    if not getattr(config if config is not None else video, "watermark_position", None):
        fields = fields - {"watermark_position"}
    if getattr(config if config is not None else video, "watermark_moving", True):
        fields = fields - {"watermark_moving"}  # Legacy tasks already used moving watermarks.
    for field in sorted(fields):
        value = getattr(config, field, getattr(video, field, defaults[field])) if config is not None else getattr(video, field, defaults[field])
        settings[field] = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    # Normalize lightweight test fixtures and persisted models identically.
    settings = json.loads(json.dumps(settings, sort_keys=True))
    if str(model).startswith("api:") and (not tool or tool in {"translation", "export"}):
        from haizflow.services.translation_connections import signature_parts

        settings["translation_connection"] = list(signature_parts(str(model)))
    files = dict(getattr(video, "files", {}) or {})
    assets = {"video_input"}
    if not tool or tool in {"voice", "audio", "export"}:
        assets.update({"voice_reference", "background_music", "watermark_image", "watermark_video"})
    inputs = {}
    for key in sorted(assets):
        path = str(files.get(key) or "")
        try:
            state = Path(path).stat() if path else None
            inputs[key] = [path, state.st_size, state.st_mtime_ns] if state else [path]
        except OSError:
            inputs[key] = [path, "missing"]
    if tool in {"voice", "audio", "export"}:
        inputs["subtitle_document"] = str((getattr(video, "active_artifacts", {}) or {}).get("subtitle_document") or "")
        inputs["voice_overrides"] = files.get("manual_voice_overrides", {})
        if tool == "voice" and "manual_voice_selection" in files:
            inputs["voice_selection"] = files["manual_voice_selection"]
        inputs["voice_reference_transcript"] = files.get("voice_reference_transcript", "")
    return {"schema": 1, "device": str(device or "cpu"), "tool": tool,
            "settings": settings, "inputs": inputs}


def resume_configuration_matches(host, video, *, current=None, check_draft=True) -> bool:
    original = getattr(video, "processing_configuration", {}) or {}
    device = str(getattr(host, "_settings_processing_device", "cpu") or "cpu")
    current = configuration_snapshot(video, device) if current is None else current
    if original and "original_subtitle_region_override" in current["settings"]:
        original = {**original, "settings": {"original_subtitle_region_override": {}, **original.get("settings", {})}}
    build = getattr(host, "_build_config", None)
    selected = str(getattr(host, "_selected_video_id", "") or "") == video.video_id
    owner = str(getattr(host, "_settings_owner_video_id", video.video_id) or "") == video.video_id
    draft_matches = (not check_draft or not (selected and owner and callable(build))
                     or configuration_snapshot(video, device, build()) == original)
    return bool(original and current == original and draft_matches)


def can_resume(host, video) -> bool:
    if getattr(video, "status", "") != "paused" or getattr(video, "project_type", "") == "batch":
        # Batch restarts from the verified source and revalidates every stage's
        # signature when its saved configuration changed (including legacy jobs).
        return True
    if resume_configuration_matches(host, video):
        return True
    original = getattr(video, "processing_configuration", {}) or {}
    vi = getattr(host, "_settings_language", "vi") == "vi"
    title = "Không thể tiếp tục" if vi else "Cannot resume"
    detail = ("Cài đặt hoặc dữ liệu đầu vào đã thay đổi từ lúc chạy tác vụ. Chọn Chạy lại để dùng cài đặt mới, hoặc khôi phục cài đặt cũ rồi Tiếp tục."
              if original else "Tác vụ cũ chưa lưu cấu hình để kiểm tra. Chọn Chạy lại để xử lý an toàn.") if vi else (
        "Settings or inputs have changed since this task started. Choose Run again to use the new settings, or restore the original settings before resuming."
        if original else "This older task has no saved configuration to verify. Choose Run again to start safely.")
    host.appAlertRequested.emit(title, detail, "warning")
    return False


def legacy_batch_gemini_failure(video) -> bool:
    """1.0.9 stored provider outages as failed rather than resumable pauses."""
    if getattr(video, "project_type", "") != "batch" or getattr(video, "status", "") != "failed":
        return False
    detail = str(getattr(video, "error", "") or "").casefold()
    if not detail.startswith("gemini") and not str(getattr(video, "translation_model", "") or "").startswith("gemini-"):
        return False
    return any(marker in detail for marker in (
        "dịch vụ google tạm thời không khả dụng", "không kết nối được gemini",
        "gemini đã hết quota", "không có hạn mức miễn phí cho key này",
    ))
