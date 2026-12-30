"""Deterministic text-overlay sprites shared by preview and export."""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from math import ceil, floor
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont

from haizflow.config import RUNTIME_DATA_DIR
from haizflow.pipeline.layered_title_cards import LAYERED_TEMPLATES, paint_layered_title
from haizflow.pipeline.render import _watermark_font_path
from haizflow.pipeline.title_cards import INTRO_TEMPLATES, draw_card
from haizflow.schemas.editor import EditorTextStyle


def sprite_key(text: str, style: EditorTextStyle, width: int, height: int, design: str = "") -> str:
    payload = {
        "version": 1,
        "text": str(text or ""),
        "style": style.model_dump(),
        "width": max(1, int(width)),
        "height": max(1, int(height)),
    }
    if design in INTRO_TEMPLATES:
        payload["title_design"] = design
    if design in LAYERED_TEMPLATES:
        payload["layered_design_version"] = 1
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:32]


def _rgba(value: str, opacity_percent: int = 100) -> tuple[int, int, int, int]:
    try:
        red, green, blue = ImageColor.getrgb(str(value or "#FFFFFF"))[:3]
    except ValueError:
        red, green, blue = 255, 255, 255
    return red, green, blue, round(255 * max(0, min(100, opacity_percent)) / 100)


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font, maximum_width: float) -> list[str]:
    result: list[str] = []
    for paragraph in str(text or "").splitlines() or [""]:
        words = paragraph.split()
        if not words:
            result.append("")
            continue
        line = words[0]
        for word in words[1:]:
            candidate = f"{line} {word}"
            if draw.textlength(candidate, font=font) <= maximum_width:
                line = candidate
            else:
                result.append(line)
                line = word
        result.append(line)
    return result or [""]


_NUMBERED_TITLE = re.compile(r"(phần|tập|chương|part|episode|chapter)\s+([0-9]{1,5})(?![0-9])([\s:–—.\-].*)?", re.I)


def _portrait_lines(draw, text, font, width):
    """Break uninterrupted words too, without losing accents or content."""
    lines = []
    for line in _wrap_lines(draw, unicodedata.normalize("NFC", text), font, width):
        chunk = ""
        for letter in line:
            if chunk and not unicodedata.combining(letter) and draw.textlength(chunk + letter, font=font) > width:
                lines.append(chunk)
                chunk = ""
            chunk += letter
        lines.append(chunk)
    return "\n".join(lines)


def _paint_portrait_card(text, style, width, height, design, font_path):
    font_size = max(6, round(style.font_size))
    frame_width = max(36, round(min(font_size * 2.55, width * .79)))
    frame_height = round(frame_width * 1.46)
    color = _rgba(style.text_color)
    first, _, rest = str(text).strip().partition("\n")
    numbered = _NUMBERED_TITLE.fullmatch(first.strip())
    spacing = max(1, font_size // 18)
    margin = max(2, font_size // 24)
    image = Image.new("RGBA", (frame_width + 2 * margin, frame_height + 2 * margin))
    draw = ImageDraw.Draw(image)

    def font(size):
        return ImageFont.truetype(str(font_path), max(6, round(size)))

    def fit(value, start, room_width, room_height):
        size = max(6, round(start))
        face = font(size)
        laid_out = _portrait_lines(draw, value, face, room_width)
        bounds = draw.multiline_textbbox((0, 0), laid_out, font=face, spacing=spacing, align=style.alignment)
        while size > 6 and (bounds[3] - bounds[1] > room_height or bounds[2] - bounds[0] > room_width):
            size = max(6, size * 9 // 10)
            face = font(size)
            laid_out = _portrait_lines(draw, value, face, room_width)
            bounds = draw.multiline_textbbox((0, 0), laid_out, font=face, spacing=spacing, align=style.alignment)
        return (laid_out, face, bounds)

    def place(spec, cy, ink, *, align="center"):
        value, face, (left, top, right, bottom) = spec
        box_x = (frame_width - right + left) / 2
        if align == "left":
            box_x = frame_width * .14
        elif align == "right":
            box_x = frame_width * .86 - right + left
        draw.multiline_text((margin + box_x - left, margin + cy - (top + bottom) / 2), value,
                            font=face, spacing=spacing, align=align, fill=ink)

    if style.background_opacity_percent:
        draw_card(image, design, (margin, margin, margin + frame_width, margin + frame_height),
                  fill=_rgba(style.background_color, style.background_opacity_percent),
                  opacity=style.background_opacity_percent, radius=max(0, round(style.background_radius)),
                  padding=max(10, frame_width // 12))
    rw = frame_width * .72
    if numbered:
        label, number, suffix = numbered.groups()
        caption = "\n".join(part for part in ((suffix or "").lstrip(" :–—.-"), rest.strip()) if part)
        label = label.upper()
        place(fit(label, font_size * .37, rw, frame_height * .13), frame_height * .29, color)
        # Keep a long number on one line; reduce its size instead of stacking digits.
        digits = font(font_size * 1.24)
        digits_width = draw.textlength(number, font=digits)
        if digits_width > rw:
            digits = font(digits.size * rw / digits_width * .97)
        bounds = draw.textbbox((0, 0), number, font=digits)
        place((number, digits, bounds), frame_height * (.54 if caption else .57), color)
        if caption:
            place(fit(caption, font_size * .44, rw, frame_height * .18), frame_height * .79, color,
                  align=style.alignment)
    else:
        value = text.upper() if style.uppercase else text
        place(fit(value, font_size * .84, rw, frame_height * .66), frame_height * .5, color,
              align=style.alignment)
    image.thumbnail((max(1, round(width * .94)), max(1, round(height * .84))), Image.Resampling.LANCZOS)
    return image


def paint_text_overlay(text: str, style: EditorTextStyle, reference_width: int,
                       reference_height: int, design: str = "") -> Image.Image:
    decorated = design in INTRO_TEMPLATES
    font_path = _watermark_font_path(
        style.font_family,
        style.font_weight >= 600,
        style.italic,
    )
    if design in LAYERED_TEMPLATES:
        return paint_layered_title(text, style, reference_width, reference_height, design, font_path)
    if decorated and INTRO_TEMPLATES[design].get("group") == "tall":
        return _paint_portrait_card(text, style, reference_width, reference_height, design, font_path)
    font = ImageFont.truetype(str(font_path), max(6, round(style.font_size)))
    scratch = Image.new("RGBA", (1, 1))
    draw = ImageDraw.Draw(scratch)
    content = str(text or "").upper() if style.uppercase else str(text or "")
    available_width = max(24, reference_width * style.max_width_percent / 100)
    lines = _wrap_lines(draw, content, font, available_width)
    if style.max_lines > 0:
        lines = lines[: style.max_lines]
    content = "\n".join(lines)
    spacing = max(0, round(style.font_size * (style.line_spacing - 1)))
    stroke_width = max(0, round(style.outline_width))
    bounds = draw.multiline_textbbox(
        (0, 0),
        content or " ",
        font=font,
        spacing=spacing,
        align=style.alignment,
        stroke_width=stroke_width,
    )
    bounds = (floor(bounds[0]), floor(bounds[1]), ceil(bounds[2]), ceil(bounds[3]))
    text_width = max(1, bounds[2] - bounds[0])
    text_height = max(1, bounds[3] - bounds[1])
    padding = max(0, round(style.background_padding))
    shadow_extent = max(
        0,
        round(style.shadow_blur * 2),
        abs(round(style.shadow_offset_x)),
        abs(round(style.shadow_offset_y)),
    )
    margin = stroke_width + padding + shadow_extent + 4
    if decorated:
        margin += max(2, padding // 2)
    sprite_width = text_width + 2 * margin
    sprite_height = text_height + 2 * margin
    origin = (margin - bounds[0], margin - bounds[1])

    image = Image.new("RGBA", (sprite_width, sprite_height), (0, 0, 0, 0))
    if style.background_opacity_percent > 0:
        box = (margin - padding, margin - padding, margin + text_width + padding, margin + text_height + padding)
        fill = _rgba(style.background_color, style.background_opacity_percent)
        radius = max(0, round(style.background_radius))
        if decorated:
            draw_card(image, design, box, fill=fill, radius=radius, padding=padding,
                      opacity=style.background_opacity_percent)
        else:
            ImageDraw.Draw(image).rounded_rectangle(box, radius=radius, fill=fill)

    if style.shadow_opacity_percent > 0 and (
        style.shadow_offset_x or style.shadow_offset_y or style.shadow_blur
    ):
        shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow)
        shadow_draw.multiline_text(
            (origin[0] + style.shadow_offset_x, origin[1] + style.shadow_offset_y),
            content,
            font=font,
            fill=_rgba(style.shadow_color, style.shadow_opacity_percent),
            spacing=spacing,
            align=style.alignment,
            stroke_width=stroke_width,
            stroke_fill=_rgba(style.shadow_color, style.shadow_opacity_percent),
        )
        if style.shadow_blur > 0:
            shadow = shadow.filter(ImageFilter.GaussianBlur(style.shadow_blur))
        image.alpha_composite(shadow)

    image_draw = ImageDraw.Draw(image)
    image_draw.multiline_text(
        origin,
        content,
        font=font,
        fill=_rgba(style.text_color),
        spacing=spacing,
        align=style.alignment,
        stroke_width=stroke_width,
        stroke_fill=_rgba(style.outline_color),
    )
    if decorated:
        image.thumbnail((max(1, round(reference_width * .94)), max(1, round(reference_height * .72))),
                        Image.Resampling.LANCZOS)
    return image


def render_text_overlay_sprite(text: str, style: EditorTextStyle, reference_width: int,
                               reference_height: int, design: str = "") -> dict:
    """Return an immutable RGBA sprite shared by preview and FFmpeg export."""
    reference_width = max(1, int(reference_width))
    reference_height = max(1, int(reference_height))
    key = sprite_key(text, style, reference_width, reference_height, design)
    directory = Path(RUNTIME_DATA_DIR) / "cache" / "editor-text-sprites" / key
    target = directory / "sprite.png"
    marker = directory / "complete.json"
    if marker.is_file() and target.is_file() and target.stat().st_size > 0:
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
            payload["path"] = str(target)
            return payload
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass

    directory.mkdir(parents=True, exist_ok=True)
    image = paint_text_overlay(text, style, reference_width, reference_height, design)
    temporary = target.with_suffix(".png.part")
    image.save(temporary, format="PNG")
    os.replace(temporary, target)
    payload = {
        "key": key,
        "path": str(target),
        "width": image.width,
        "height": image.height,
        "referenceWidth": reference_width,
        "referenceHeight": reference_height,
    }
    marker_tmp = marker.with_suffix(".json.part")
    marker_tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(marker_tmp, marker)
    return payload
