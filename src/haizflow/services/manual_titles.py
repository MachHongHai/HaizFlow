"""Timed titles and portable visual layouts for the Manual workspace."""

import json
import threading
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from haizflow.config import RUNTIME_DATA_DIR
from haizflow.schemas.editor import EditorClip, EditorTextStyle, EditorTrack, EditorTransform
from haizflow.schemas.video import OutputFormat, SubtitleStyle
from haizflow.services import editor_documents
from haizflow.utils.atomic_file import atomic_json

TRACK = "titles"
MIN_DURATION = 80
MAX_TITLES = 24
MAX_LAYOUTS = 40
LAYOUT_PATH = Path(RUNTIME_DATA_DIR) / "manual-layouts.json"
_LOCK = threading.RLock()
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
    x: float = Field(default=50, ge=5, le=95)
    y: float = Field(default=14, ge=5, le=95)
    size: int = Field(default=56, ge=16, le=160)
    color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    bold: bool = True
    preset: Literal["plain", "badge", "cinema", "ribbon", "lower_third", "corner"] = "plain"
    alignment: Literal["left", "center", "right"] = "center"
    background_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    background_opacity: int | None = Field(default=None, ge=0, le=100)


class Layout(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=48)
    output_format: OutputFormat
    subtitle_style: SubtitleStyle
    subtitle_layout_override: bool
    titles: list[Title] = Field(max_length=MAX_TITLES)


def title_payload(document, clip):
    style = editor_documents.resolved_text_style(document, clip)
    return Title(text=clip.name, start_ms=clip.start_ms, end_ms=clip.start_ms + clip.duration_ms,
                 x=clip.transform.position_x_percent, y=clip.transform.position_y_percent,
                 size=round(style.font_size), color=style.text_color, bold=style.font_weight >= 600,
                 preset=clip.metadata.get("title_preset", "plain"), alignment=style.alignment,
                 background_color=style.background_color,
                 background_opacity=style.background_opacity_percent)


def put_title(document, data, clip_id="", *, layout_slot=None):
    from haizflow.core.subtitle_fonts import subtitle_font_for_text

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
    if track is None:
        document.tracks.append(EditorTrack(track_id=TRACK, kind="overlay", name="Chữ", order=21))
    font = subtitle_font_for_text(text, "", "Be Vietnam Pro")
    clip = current or EditorClip(clip_id=editor_documents.new_id("title"), kind="text", track_id=TRACK)
    clip.name, clip.start_ms, clip.duration_ms = text, draft.start_ms, draft.end_ms - draft.start_ms
    clip.transform = EditorTransform(position_x_percent=draft.x, position_y_percent=draft.y)
    clip.style_override = {
        "font_family": font, "font_size": draft.size, "font_weight": 700 if draft.bold else 400,
        "text_color": draft.color.upper(), "outline_width": 2, "max_width_percent": 82, "max_lines": 8,
        "alignment": draft.alignment,
        **TITLE_BACKGROUNDS.get(draft.preset, {}),
    }
    if draft.background_color is not None:
        clip.style_override["background_color"] = draft.background_color.upper()
    if draft.background_opacity is not None:
        clip.style_override["background_opacity_percent"] = draft.background_opacity
    clip.metadata["title_preset"] = draft.preset
    if layout_slot is not None:
        clip.metadata["layout_slot"] = layout_slot
    if current is None:
        document.clips.append(clip)
    return clip.clip_id


def load_layouts():
    with _LOCK:
        try:
            values = json.loads(LAYOUT_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        if not isinstance(values, list) or len(values) > MAX_LAYOUTS:
            raise ValueError("Invalid saved layouts.")
        return [Layout.model_validate(item) for item in values]


def save_layout(name, video, document):
    with _LOCK:
        layouts = load_layouts()
        name = name.strip()
        if any(item.name.casefold() == name.casefold() for item in layouts) or len(layouts) >= MAX_LAYOUTS:
            raise ValueError("Layout name already exists or the list is full.")
        new = Layout(id=uuid4().hex, name=name, output_format=video.output_format,
                     subtitle_style=video.subtitle_style, subtitle_layout_override=video.subtitle_layout_override,
                     titles=[title_payload(document, clip) for clip in document.clips
                             if clip.track_id == TRACK and clip.kind == "text" and clip.enabled])
        atomic_json(LAYOUT_PATH, [item.model_dump() for item in (*layouts, new)], indent=2)
        return new.id


def delete_layout(layout_id):
    with _LOCK:
        layouts = load_layouts()
        remaining = [item for item in layouts if item.id != layout_id]
        if len(remaining) == len(layouts):
            return False
        atomic_json(LAYOUT_PATH, [item.model_dump() for item in remaining], indent=2)
        return True


def apply_layout(document, layout):
    # Replace only earlier template-generated clips. Never remove a title the
    # user added by hand or change subtitle timing, words or voice settings.
    existing = {clip.metadata["layout_slot"]: clip for clip in document.clips
                if clip.track_id == TRACK and clip.kind == "text" and "layout_slot" in clip.metadata}
    document.clips = [clip for clip in document.clips if clip.track_id != TRACK or "layout_slot" not in clip.metadata]
    for slot, title in enumerate(layout.titles):
        end = min(title.end_ms, document.sequence.duration_ms)
        if end - title.start_ms < MIN_DURATION:
            continue
        previous = existing.get(slot)
        if previous:
            document.clips.append(previous)
        put_title(document, {**title.model_dump(), "end_ms": end}, previous.clip_id if previous else "", layout_slot=slot)
    if any(clip.track_id == TRACK for clip in document.clips):
        next(track for track in document.tracks if track.track_id == TRACK).visible = True

    style = layout.subtitle_style
    current = next((item for item in document.styles if item.style_id == document.default_subtitle_style_id), None)
    if current is not None:
        restored = EditorTextStyle.model_validate({**current.model_dump(),
            "font_family": style.font_family, "font_fingerprint": "", "font_weight": 700 if style.bold else 400,
            "italic": style.italic, "uppercase": style.uppercase, "font_size": style.font_size,
            "text_color": style.text_color, "karaoke_color": style.karaoke_color, "outline_color": style.outline_color,
            "outline_width": style.outline, "shadow_offset_x": style.shadow, "shadow_offset_y": style.shadow,
            "letter_spacing": style.letter_spacing, "alignment": style.alignment,
            "position_x_percent": style.position_x_percent, "position_y_percent": style.position_y_percent,
            "max_width_percent": style.box_width_percent, "box_height_percent": max(2, style.box_height_percent),
        })
        document.styles = [restored if item is current else item for item in document.styles]
