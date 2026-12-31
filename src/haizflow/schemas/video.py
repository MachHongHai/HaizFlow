from typing import Annotated, Any, Dict, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field, field_validator

from haizflow.core.subtitle_fonts import normalise_subtitle_font
from haizflow.core.model_choices import default_tts_voice
from haizflow.core.translation_models import valid_translation_model

VIDEO_METADATA_SCHEMA_VERSION = 19
VIDEO_METADATA_TYPE = "haizflow.video"
SUBTITLE_FONT_FAMILY = "Bangers"
WorkflowMode = Literal["A", "review"]
TranslatorProvider = Literal["hymt2", "gemini", "api"]
TranslationModel = Annotated[str, AfterValidator(valid_translation_model)]
GeminiTranslationStyle = Literal["balanced", "literal", "natural", "adaptive"]
TranslationReasoningEffort = Literal[
    "", "disabled", "enabled", "none", "minimal", "low", "medium", "high", "xhigh", "max",
]
TTSProvider = Literal["omnivoice", "omnivoice-gpu", "edge", "vieneu", "vieneu-gpu"]
SpeechRecognitionModel = Literal["small", "small-cpu", "small-gpu", "large-v3-turbo"]
OutputFormat = Literal["keep_ratio", "tiktok_9_16_crop", "blur_background_9_16"]
ProjectType = Literal["single", "manual", "batch"]
OriginalSubtitleRemovalMode = Literal["blur", "patch"]
SpeakerMode = Literal["single", "multiple"]
WatermarkKind = Literal["text", "image", "video"]


class MediaSource(BaseModel):
    type: Literal["local_file", "video_url", "channel"] = "local_file"
    platform: str = ""
    remote_video_id: str = ""
    source_url: str = ""
    channel_url: str = ""
    channel_name: str = ""
    import_session_id: str = ""
    imported_at: str = ""


class SubtitleStyle(BaseModel):
    # Used when OCR finds no source subtitle region. 60 is legible on the
    # standard 1080x1920 vertical export without overwhelming the frame.
    font_size: int = Field(default=60, ge=10, le=600)
    margin_bottom: int = Field(default=40, ge=0, le=1000)
    outline: int = Field(default=2, ge=0, le=40)
    max_chars_per_line: int = Field(default=32, ge=12, le=200)
    position_x_percent: int = Field(default=51, ge=0, le=100)
    position_y_percent: int = Field(default=96, ge=0, le=100)
    box_width_percent: int = Field(default=72, ge=20, le=100)
    box_height_percent: int = Field(default=6, ge=1, le=100)
    font_family: str = Field(default=SUBTITLE_FONT_FAMILY, max_length=80)
    text_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    karaoke_color: str = Field(default="#FFEF00", pattern=r"^#[0-9A-Fa-f]{6}$")
    outline_color: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    bold: bool = False
    italic: bool = False
    uppercase: bool = False
    shadow: int = Field(default=2, ge=0, le=100)
    letter_spacing: float = Field(default=0.0, ge=-20, le=100)
    alignment: Literal["left", "center", "right"] = "center"

    @field_validator("font_family", mode="before")
    @classmethod
    def bundled_subtitle_font(cls, value):
        return normalise_subtitle_font(value)


def subtitle_style_for_project(project_type: str, style: SubtitleStyle, *, overridden: bool = False) -> SubtitleStyle:
    """Choose a legible Manual starting layout without replacing user styling."""
    if project_type == "manual" and not overridden and style == SubtitleStyle():
        return style.model_copy(update={"font_size": 84, "position_y_percent": 80,
                                        "box_height_percent": 12, "position_x_percent": 50})
    return style.model_copy(deep=True)


class CropSettings(BaseModel):
    zoom_percent: int = Field(default=100, ge=1, le=400)
    pan_x_percent: int = Field(default=0, ge=-100, le=100)
    pan_y_percent: int = Field(default=0, ge=-100, le=100)
    # Edge crop is stored with sub-percent precision. One whole percent is
    # more than ten source pixels on a 1080p clip, which made the direct crop
    # frame visibly jump away from the user's pointer.
    left_percent: float = Field(default=0, ge=0, le=84)
    right_percent: float = Field(default=0, ge=0, le=84)
    top_percent: float = Field(default=0, ge=0, le=84)
    bottom_percent: float = Field(default=0, ge=0, le=84)


class WatermarkPosition(BaseModel):
    # Top-left relative to the available space after subtracting the mark size.
    x_percent: float = Field(ge=0, le=100, allow_inf_nan=False)
    y_percent: float = Field(ge=0, le=100, allow_inf_nan=False)


class VideoConfig(BaseModel):
    # Import-only reference canvas; persisted video styles use source pixels.
    batch_subtitle_reference_width: int = Field(default=0, ge=0, le=32768)
    batch_subtitle_reference_height: int = Field(default=0, ge=0, le=32768)
    mode: WorkflowMode = "A"  # A = full auto, review = pause after translation.
    source_language: str = "auto"  # Automatic detection is performed for every speech segment.
    target_language: str = "vi"
    translator_provider: TranslatorProvider = "hymt2"
    speech_recognition_model: SpeechRecognitionModel = "small"
    translation_model: TranslationModel = "q4"
    translation_reasoning_effort: TranslationReasoningEffort = ""
    gemini_translation_instructions: str = Field(default="", max_length=4000)
    gemini_translation_glossary: str = Field(default="", max_length=4000)
    gemini_translation_style: GeminiTranslationStyle = "balanced"
    # New configurations only. Persisted VideoInfo/migrations retain their
    # original provider; unsupported output languages keep OmniVoice.
    tts_provider: TTSProvider = Field(default_factory=lambda data:
        "vieneu-gpu" if data.get("target_language", "vi") == "vi" else "omnivoice")
    tts_voice: str = Field(default_factory=lambda data: default_tts_voice(data["tts_provider"]))
    speaker_mode: SpeakerMode = "single"
    subtitle_style: SubtitleStyle = Field(default_factory=SubtitleStyle)
    subtitle_layout_override: bool = False
    remove_original_subtitles: bool = True
    original_subtitle_removal_mode: OriginalSubtitleRemovalMode = "patch"
    original_subtitle_region_override: Dict[str, float] = Field(default_factory=dict)
    output_format: OutputFormat = "keep_ratio"  # The desktop workflow preserves the original aspect ratio.
    output_speed: float = Field(default=1.0, ge=0.25, le=3.0, allow_inf_nan=False)
    crop: CropSettings = Field(default_factory=CropSettings)
    enable_audio_separation: bool = True
    original_video_volume: int = Field(default=60, ge=0, le=100)
    background_music_volume: int = Field(default=30, ge=0, le=100)
    background_music_loop: bool = True
    audio_ducking_enabled: bool = False
    audio_ducking_reduction_db: float = Field(default=-12.0, ge=-36, le=0)
    tts_volume: int = Field(default=100, ge=0, le=100)
    watermark_text: str = Field(default="", max_length=80)
    # Manual and Auto share the preview transform for watermark sizing.
    watermark_scale_percent: int = Field(default=100, ge=25, le=300)
    watermark_kind: WatermarkKind = "text"
    watermark_opacity_percent: int = Field(default=46, ge=0, le=100)
    watermark_outline_percent: int = Field(default=100, ge=0, le=300)
    watermark_font_family: str = Field(default="Arial", max_length=80)
    watermark_text_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    watermark_bold: bool = True
    watermark_italic: bool = True
    watermark_moving: bool = True
    watermark_position: WatermarkPosition | None = None
    # An import request only; the selected file is copied into the workspace.
    background_music_path: str = Field(default="", exclude=True)
    voice_reference_path: str = Field(default="", exclude=True)
    watermark_image_path: str = Field(default="", exclude=True)
    watermark_video_path: str = Field(default="", exclude=True)
    project_name: str = ""
    project_directory: str = ""
    project_type: ProjectType = "single"
    project_id: str = ""
    project_key: str = ""
    review_approved: bool = False

    @field_validator("original_subtitle_region_override")
    @classmethod
    def valid_original_subtitle_region(cls, value):
        from haizflow.services.ocr_regions import normalize_region
        return normalize_region(value) if value else {}


class VideoInfo(BaseModel):
    original_subtitle_region_override: Dict[str, float] = Field(default_factory=dict)
    schema_version: int = VIDEO_METADATA_SCHEMA_VERSION
    metadata_type: str = VIDEO_METADATA_TYPE
    video_id: str
    original_filename: str
    mode: WorkflowMode
    source_language: str
    target_language: str
    # Language of the published Manual text, not the next translation choice.
    subtitle_language: str = ""
    translator_provider: TranslatorProvider = "hymt2"
    speech_recognition_model: SpeechRecognitionModel = "small"
    translation_model: TranslationModel = "q4"
    translation_reasoning_effort: TranslationReasoningEffort = ""
    gemini_translation_instructions: str = Field(default="", max_length=4000)
    gemini_translation_glossary: str = Field(default="", max_length=4000)
    gemini_translation_style: GeminiTranslationStyle = "balanced"
    tts_provider: TTSProvider = "omnivoice"
    tts_voice: str
    speaker_mode: SpeakerMode = "single"
    subtitle_style: SubtitleStyle
    subtitle_layout_override: bool = False
    remove_original_subtitles: bool = True
    original_subtitle_removal_mode: OriginalSubtitleRemovalMode = "patch"
    output_format: OutputFormat
    output_speed: float = Field(default=1.0, ge=0.25, le=3.0, allow_inf_nan=False)
    export_preset: Literal["source", "1080p", "1080p-high", "720p", "2160p"] = "source"
    export_name: str = ""
    export_history: list[dict] = Field(default_factory=list)
    crop: CropSettings = Field(default_factory=CropSettings)
    enable_audio_separation: bool = True
    original_video_volume: int = Field(default=60, ge=0, le=100)
    background_music_volume: int = Field(default=30, ge=0, le=100)
    background_music_loop: bool = True
    audio_ducking_enabled: bool = False
    audio_ducking_reduction_db: float = Field(default=-12.0, ge=-36, le=0)
    tts_volume: int = Field(default=100, ge=0, le=100)
    watermark_text: str = Field(default="", max_length=80)
    watermark_scale_percent: int = Field(default=100, ge=25, le=300)
    watermark_kind: WatermarkKind = "text"
    watermark_opacity_percent: int = Field(default=46, ge=0, le=100)
    watermark_outline_percent: int = Field(default=100, ge=0, le=300)
    watermark_font_family: str = Field(default="Arial", max_length=80)
    watermark_text_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    watermark_bold: bool = True
    watermark_italic: bool = True
    watermark_moving: bool = True
    watermark_position: WatermarkPosition | None = None
    project_name: str = ""
    project_directory: str = ""
    project_type: ProjectType = "single"
    project_id: str = ""
    project_key: str = ""
    # Linear Manual stage fields are retained for one compatibility cycle so
    # schema-v16 projects and old resumable jobs can still be opened. New
    # Manual UI/state never treats them as authoritative.
    manual_target_stage: str = ""
    # Schema v17 Manual projects dispatch one isolated tool at a time.  The
    # legacy stage fields remain readable for one migration cycle, but the UI
    # and worker use this field plus ``active_artifacts`` exclusively.
    manual_target_tool: str = ""
    manual_completed_stage: str = ""
    # Manual processing is a dependency graph rather than a linear wizard.
    # Visual work and voice/audio work may therefore be complete independently.
    manual_completed_stages: list[str] = Field(default_factory=list)
    active_artifacts: Dict[str, str] = Field(default_factory=dict)
    # Explicit Manual reruns advance only the requested cache branch. Older
    # artifact directories remain available until normal cache cleanup.
    manual_tool_generations: Dict[str, int] = Field(default_factory=dict)
    manual_artifact_migration_version: int = 0
    editor_document_schema_version: int = 0
    editor_document_revision: int = 0
    editor_document_path: str = ""
    manual_assembly_id: str = Field(default="", pattern=r"^(?:[a-f0-9]{32})?$")
    # A stable, project-local position for batch cards.  Processing updates
    # must never affect this, otherwise the queue appears to shuffle.
    batch_import_order: int = 0
    video_width: int = 0
    video_height: int = 0
    review_approved: bool = False
    media_source: MediaSource = Field(default_factory=MediaSource)
    status: str  # pending, processing, done, failed
    progress: int = 0
    step: str = "pending"
    resume_step: str = ""
    processing_configuration: Dict[str, Any] = Field(default_factory=dict)
    # Separate from pause/resume checkpoints: this records a single automatic
    # GPU-to-CPU recovery during the current run.
    runtime_recovery_step: str = ""
    gpu_recovery_attempted: bool = False
    checkpoints: Dict[str, str] = Field(default_factory=dict)
    created_at: str
    updated_at: str
    # Total wall-clock processing time from completed run sessions.  The
    # active session, when any, is represented separately by ``started_at``.
    processing_elapsed_seconds: float = Field(default=0.0, ge=0)
    started_at: Optional[str] = None
    estimated_remaining_seconds: Optional[int] = None
    step_detail: str = ""
    current_item: int = 0
    total_items: int = 0
    error: Optional[str] = None
    # Most entries are paths, but Manual artifacts also persist small,
    # versioned maps such as narrator anchors.  Treating every value as a
    # string made valid schema-v17 projects unreadable at application startup.
    files: Dict[str, Any] = Field(default_factory=dict)
