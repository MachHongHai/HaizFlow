"""Timed titles for the Manual workspace."""

from base64 import b64encode
from functools import lru_cache
from io import BytesIO
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from haizflow.pipeline.title_cards import INTRO_TEMPLATES
from haizflow.schemas.editor import EditorClip, EditorTextStyle, EditorTrack, EditorTransform
from haizflow.services import editor_documents

TRACK = "titles"
MIN_DURATION = 80
MAX_TITLES = 24
DRAFT_PREVIEW_CANVAS = (960, 540)
TITLE_BACKGROUNDS = {
    "badge": {"background_color": "#EBC084", "background_radius": 22, "background_padding": 22,
              "background_opacity_percent": 100, "outline_width": 0},
    "cinema": {"background_color": "#131B28", "background_radius": 8, "background_padding": 24,
               "background_opacity_percent": 94, "outline_width": 0},
    "ribbon": {"background_color": "#2A5364", "background_radius": 4, "background_padding": 20,
               "background_opacity_percent": 100, "outline_width": 0},
    "lower_third": {"background_color": "#18202C", "background_radius": 6, "background_padding": 20,
                    "background_opacity_percent": 94, "outline_width": 0},
    "corner": {"background_color": "#15171B", "background_radius": 12, "background_padding": 14,
               "background_opacity_percent": 80, "outline_width": 0},
}


def canvas_style(style, width, height):
    scale = min(width, height) / 1080
    return style.model_copy(update={"font_size": max(6, round(style.font_size * scale)),
                                    "outline_width": max(1, round(style.outline_width * scale)) if style.outline_width else 0,
                                    "background_radius": round(style.background_radius * scale),
                                    "background_padding": round(style.background_padding * scale)})


class Title(BaseModel):
    text: str = Field(min_length=1, max_length=160)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    x: float = Field(default=50, ge=0, le=100)
    y: float = Field(default=14, ge=0, le=100)
    size: int = Field(default=56, ge=16, le=160)
    color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    bold: bool = True
    preset: str = "plain"
    alignment: Literal["left", "center", "right"] = "center"
    background_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    background_opacity: int | None = Field(default=None, ge=0, le=100)

    @field_validator("preset")
    @classmethod
    def known_preset(cls, value):
        if value != "plain" and value not in TITLE_BACKGROUNDS and value not in INTRO_TEMPLATES:
            raise ValueError("Unknown title template.")
        return value


def _style_override(draft, text):
    from haizflow.core.subtitle_fonts import subtitle_font_for_text

    template = INTRO_TEMPLATES.get(draft.preset)
    font = subtitle_font_for_text(text, "", template["font"] if template else "Be Vietnam Pro")
    style = {
        "font_family": font, "font_size": draft.size, "font_weight": 700 if draft.bold else 400,
        "text_color": draft.color.upper(), "outline_width": 2, "max_width_percent": 82, "max_lines": 8,
        "alignment": draft.alignment,
        **TITLE_BACKGROUNDS.get(draft.preset, {}),
    }
    if template:
        style.update(background_color=template["background"], background_padding=template["padding"],
                     background_radius=template["radius"], background_opacity_percent=template["opacity"],
                     outline_width=0, shadow_opacity_percent=0, line_spacing=1.12, max_width_percent=76)
    if draft.background_color is not None:
        style["background_color"] = draft.background_color.upper()
    if draft.background_opacity is not None:
        style["background_opacity_percent"] = draft.background_opacity
    return style


def draft_preview(values):
    from haizflow.pipeline.text_overlay_sprite import paint_text_overlay

    draft = Title.model_validate({**values, "start_ms": 0, "end_ms": MIN_DURATION})
    text = draft.text.strip()
    if not text:
        return ""
    width, height = DRAFT_PREVIEW_CANVAS[::-1] if values.get("portrait") is True else DRAFT_PREVIEW_CANVAS
    style = EditorTextStyle(style_id="title-draft", target_type="text_overlay", **_style_override(draft, text))
    image = paint_text_overlay(text, canvas_style(style, width, height), width, height, draft.preset)
    buffer = BytesIO()
    image.save(buffer, format="PNG", compress_level=3)
    return "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")


@lru_cache(maxsize=2)
def template_catalog(vietnamese: bool):
    episode, film = ("Phần 1", "Tên bộ phim") if vietnamese else ("Part 1", "Film title")
    return [
        {"key": key, "x": 50, "bold": True, "alignment": "left" if key == "editorial" else "center",
         **template, "example": (film if key in {"film_open", "editorial"} else episode),
         "art": draft_preview({"preset": key, "size": template["size"], "color": template["foreground"],
                               "text": film if key in {"film_open", "editorial"} else episode})}
        for key, template in INTRO_TEMPLATES.items()
    ]


def title_payload(document, clip):
    style = editor_documents.resolved_text_style(document, clip)
    return Title(text=clip.name, start_ms=clip.start_ms, end_ms=clip.start_ms + clip.duration_ms,
                 x=clip.transform.position_x_percent, y=clip.transform.position_y_percent,
                 size=round(style.font_size), color=style.text_color, bold=style.font_weight >= 600,
                 preset=clip.metadata.get("title_preset", "plain"), alignment=style.alignment,
                 background_color=style.background_color,
                 background_opacity=style.background_opacity_percent)


def put_title(document, data, clip_id=""):
    from haizflow.services import manual_position

    draft = Title.model_validate(data)
    text = draft.text.strip()
    if (not text or draft.end_ms > document.sequence.duration_ms
            or draft.end_ms - draft.start_ms < MIN_DURATION):
        raise ValueError("Title must fit the current timeline.")
    allowed = [item for item in document.clips if item.track_id == TRACK and item.kind == "text"]
    current = next((item for item in allowed if item.clip_id == clip_id), None)
    if (clip_id and current is None) or (current is None and len(allowed) >= MAX_TITLES):
        raise ValueError("The title could not be edited or the title track is full.")
    track = next((item for item in document.tracks if item.track_id == TRACK), None)
    if track and track.locked:
        raise ValueError("The title track is locked.")
    if track is None:
        document.tracks.append(EditorTrack(track_id=TRACK, kind="overlay", name="Chữ", order=21))
    clip = current or EditorClip(clip_id=editor_documents.new_id("title"), kind="text", track_id=TRACK)
    previous = clip.model_copy(deep=True) if current and manual_position.point_times(current) else None
    clip.name, clip.start_ms, clip.duration_ms = text, draft.start_ms, draft.end_ms - draft.start_ms
    if previous and (clip.start_ms != previous.start_ms or clip.duration_ms != previous.duration_ms):
        manual_position.retime_after_trim(clip, previous)
    # Saving text/style must not reset the scale, rotation or opacity.
    if previous is None or (draft.x, draft.y) != (previous.transform.position_x_percent, previous.transform.position_y_percent):
        clip.transform = EditorTransform.model_validate({**clip.transform.model_dump(),
            "position_x_percent": draft.x, "position_y_percent": draft.y})
    clip.style_override = _style_override(draft, text)
    clip.metadata["title_preset"] = draft.preset
    if current is None:
        document.clips.append(clip)
    return clip.clip_id
