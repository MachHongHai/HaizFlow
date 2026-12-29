"""Stable shared Auto settings; individual overrides never redefine the batch."""

import hashlib
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

from haizflow.schemas.video import VideoConfig, SubtitleStyle
from haizflow.services import project_store
from haizflow.core.storage_ownership import owned_path
from haizflow.desktop.catalog import TARGET_LANGUAGE_CODES


FIELDS = {
    "outputFormat": "output_format",
    "outputSpeed": "output_speed",
    "workflowMode": "mode", "targetLanguage": "target_language",
    "speechRecognitionModel": "speech_recognition_model", "translationModel": "translation_model",
    "geminiTranslationInstructions": "gemini_translation_instructions",
    "geminiTranslationGlossary": "gemini_translation_glossary",
    "geminiTranslationStyle": "gemini_translation_style",
    "translationReasoningEffort": "translation_reasoning_effort",
    "ttsProvider": "tts_provider", "ttsVoice": "tts_voice", "speakerMode": "speaker_mode",
    "enableAudioSeparation": "enable_audio_separation", "originalVolume": "original_video_volume",
    "backgroundMusicVolume": "background_music_volume", "ttsVolume": "tts_volume",
    "backgroundMusicLoop": "background_music_loop", "audioDuckingEnabled": "audio_ducking_enabled",
    "audioDuckingReductionDb": "audio_ducking_reduction_db", "watermarkText": "watermark_text",
    "watermarkKind": "watermark_kind", "watermarkScalePercent": "watermark_scale_percent",
    "watermarkOpacityPercent": "watermark_opacity_percent", "watermarkOutlinePercent": "watermark_outline_percent",
    "watermarkFontFamily": "watermark_font_family", "watermarkTextColor": "watermark_text_color",
    "watermarkBold": "watermark_bold", "watermarkItalic": "watermark_italic",
    "watermarkMoving": "watermark_moving",
    "watermarkPosition": "watermark_position",
    "removeOriginalSubtitles": "remove_original_subtitles", "originalSubtitleRemovalMode": "original_subtitle_removal_mode",
    "originalSubtitleRegion": "original_subtitle_region_override",
}
ASSETS = {"backgroundMusicPath": "background_music", "voiceReferencePath": "voice_reference",
          "watermarkImagePath": "watermark_image", "watermarkVideoPath": "watermark_video"}


def values_for(video) -> dict:
    result = {key: getattr(video, field, True if field == "watermark_moving" else
                          "balanced" if field == "gemini_translation_style" else "") for key, field in FIELDS.items()}
    result["workflowMode"] = "review" if result["workflowMode"] == "review" else "A"
    position = getattr(video, "watermark_position", None)
    result["watermarkPosition"] = position.model_dump() if position is not None else {}
    result["subtitleStyle"] = {**video.subtitle_style.model_dump(), "manual": video.subtitle_layout_override}
    result.update({key: str((video.files or {}).get(field) or "") for key, field in ASSETS.items()})
    return result


@lru_cache(maxsize=256)
def _digest(path: str, size: int, modified: int) -> str:
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def asset_identity(path) -> str:
    if not path:
        return ""
    try:
        source = Path(path)
        stat = source.stat()
        return _digest(str(source.resolve()), stat.st_size, stat.st_mtime_ns)
    except OSError:
        # Missing configured assets must remain visible as an override/error.
        return "missing:" + str(path)


def differences(actual: dict, expected: dict) -> list[str]:
    return [key for key, value in actual.items() if key in expected and (
        asset_identity(value) != asset_identity(expected[key]) if key in ASSETS else value != expected[key])]


def subtitle_style_for_size(style: SubtitleStyle, reference_width: int, reference_height: int,
                            width: int, height: int) -> SubtitleStyle:
    """Keep shared batch typography proportional, positions stay percentages."""
    if min(reference_width, reference_height, width, height) <= 0:
        return style.model_copy(deep=True)
    scale = min(width, height) / min(reference_width, reference_height)
    payload = style.model_dump()
    for field, low, high in (("font_size", 10, 600), ("margin_bottom", 0, 1000),
                             ("outline", 0, 40), ("shadow", 0, 100)):
        payload[field] = max(low, min(high, round(payload[field] * scale)))
    payload["letter_spacing"] = max(-20, min(100, payload["letter_spacing"] * scale))
    return SubtitleStyle.model_validate(payload)


def values_for_video(values: dict, video) -> dict:
    width = int(getattr(video, "video_width", 0) or 0)
    height = int(getattr(video, "video_height", 0) or 0)
    reference_width = int(values.get("subtitleReferenceWidth") or 0)
    reference_height = int(values.get("subtitleReferenceHeight") or 0)
    if min(width, height, reference_width, reference_height) <= 0:
        return values
    style = dict(values.get("subtitleStyle") or {})
    manual = bool(style.pop("manual", False))
    scaled = subtitle_style_for_size(SubtitleStyle.model_validate(style), reference_width, reference_height, width, height)
    return {**values, "subtitleStyle": {**scaled.model_dump(), "manual": manual}}


def config_for(values: dict) -> VideoConfig:
    payload = {field: values[key] for key, field in FIELDS.items() if key in values}
    payload["mode"] = "review" if payload.get("mode") == "review" else "A"
    payload["watermark_position"] = payload.get("watermark_position") or None
    payload["source_language"] = "auto"
    payload["project_type"] = "batch"
    from haizflow.core.translation_models import translation_provider

    payload["translator_provider"] = translation_provider(str(values.get("translationModel", "")))
    style = dict(values.get("subtitleStyle") or {})
    payload["subtitle_layout_override"] = bool(style.pop("manual", False))
    payload["subtitle_style"] = style
    payload["batch_subtitle_reference_width"] = values.get("subtitleReferenceWidth", 0)
    payload["batch_subtitle_reference_height"] = values.get("subtitleReferenceHeight", 0)
    payload.update({field + "_path": str(values.get(key) or "") for key, field in ASSETS.items()})
    if payload.get("target_language", "vi") not in TARGET_LANGUAGE_CODES:
        raise ValueError("Choose a supported target language.")
    config = VideoConfig.model_validate(payload)
    from haizflow.core.vieneu_voices import unsupported_language_notice

    notice = unsupported_language_notice(config.tts_provider, config.target_language)
    if notice:
        raise ValueError(notice[1])
    if config.tts_voice in {"omnivoice:clone", "vieneu:clone"} and not values.get("voiceReferencePath"):
        raise ValueError("Choose a reference sample before applying the cloned voice.")
    return config


def stage_asset(project_key: str, key: str, path: str) -> str:
    """Publish immutable assets so imports and undo cannot lose their source."""
    if key not in ASSETS or not path:
        return ""
    record = project_store.get_project(project_key)
    if not record or record.get("project_type") != "batch":
        raise ValueError("The batch project is no longer available.")
    source = Path(path)
    if not source.is_file() or source.stat().st_size <= 0:
        raise FileNotFoundError(str(source))
    if key == "watermarkImagePath":
        from PIL import Image
        with Image.open(source) as image:
            image.verify()
    elif key == "watermarkVideoPath":
        from haizflow.utils.ffmpeg import get_video_dimensions
        if min(get_video_dimensions(str(source))) <= 0:
            raise ValueError("No video stream in watermark.")
    root = Path(project_store.project_root_for_key(project_key))
    directory = owned_path(root / ".batch-settings-assets", root)
    directory.mkdir(parents=True, exist_ok=True)
    target = owned_path(directory / (ASSETS[key] + "-" + asset_identity(str(source)) + source.suffix.lower()), root)
    if not target.is_file():
        from haizflow.services.desktop_videos import _copy_file_atomically
        _copy_file_atomically(str(source), str(target))
    return str(target)


def stable_values(project_key: str, initial: dict, videos: list, *, normalize=None) -> dict:
    record = project_store.get_project(project_key)
    if not record or record.get("project_type") != "batch":
        return initial
    saved = record.get("batch_settings", {}).get("values")
    if isinstance(saved, dict):
        # Older shared defaults predate hand-drawn cover regions. An individual
        # video's region must not silently become the shared batch default.
        return {**initial, "originalSubtitleRegion": {}, "geminiTranslationInstructions": "",
                "geminiTranslationGlossary": "", "geminiTranslationStyle": "balanced",
                "translationReasoningEffort": "", "watermarkMoving": True, "watermarkPosition": {}, **saved}
    if videos:
        maps = [values_for(video) for video in videos]
        signatures = [json.dumps({key: asset_identity(value) if key in ASSETS else value
                                  for key, value in item.items()}, sort_keys=True) for item in maps]
        common = Counter(signatures).most_common(1)[0][0]
        initial = maps[signatures.index(common)]
    # Do not discard missing legacy paths: readiness will explain the problem.
    if normalize is not None:
        initial = normalize(initial)
    staged = {key: stage_asset(project_key, key, value) if key in ASSETS and value and Path(value).is_file() else value
              for key, value in initial.items()}
    project_store.save_batch_settings(project_key, staged)
    return staged
