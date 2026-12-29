import hashlib
import math
import os
import re
import struct
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from threading import Event, Thread
from typing import Callable

import srt

from haizflow.config import MEDIA_PROCESS_TIMEOUT_SECONDS
from haizflow.core.subtitle_fonts import (
    ass_font_family,
    bundled_font_path,
    caption_region,
    covers_text,
    resolved_subtitle_style,
)
from haizflow.pipeline.process_registry import check_cancellation, communicate_process
from haizflow.schemas.video import CropSettings, SubtitleStyle
from haizflow.services.ocr_regions import normalized_blur_strength
from haizflow.services.video_store import log_to_video
from haizflow.utils.ffmpeg import (
    ffmpeg_filtergraph_args,
    get_media_stream_types,
    get_video_dimensions,
    get_video_duration,
    inspect_preview_media,
    mark_video_encoder_failed,
    media_probe_batch,
    preferred_video_encoder,
    prime_video_probe,
)

KARAOKE_FONT_NAME = "Bangers"
KARAOKE_FONT_FILENAME = "Bangers-Regular.ttf"
WATERMARK_FONT_FILENAME = "arialbi.ttf"
_UNSPACED_KARAOKE_SCRIPT = re.compile(
    r"[\u0e00-\u0e7f\u0e80-\u0eff\u1780-\u17ff\u2e80-\u9fff"
    r"\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]"
)


def _karaoke_font_directory() -> Path:
    directory = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    font_path = directory / KARAOKE_FONT_FILENAME
    if not font_path.is_file():
        raise RuntimeError(f"Bundled karaoke subtitle font is missing: {font_path}")
    return directory


def _watermark_font_path(
    font_family: str = "Arial",
    bold: bool = True,
    italic: bool = True,
) -> Path:
    """Resolve the font selected by the editor, with a bundled safe fallback."""
    return _font_path_details(font_family, bold, italic)[0]


def _normalise_font_name(value: str) -> str:
    value = re.sub(r"\s*\([^)]*\)\s*$", "", str(value or ""))
    value = re.sub(
        r"\s+(regular|normal|medium|semibold|semi bold|demibold|demi bold|"
        r"bold|italic|oblique|bold italic|bold oblique)$",
        "",
        value,
        flags=re.IGNORECASE,
    )
    return " ".join(value.casefold().split())


@lru_cache(maxsize=1)
def _windows_font_registry_entries() -> tuple[tuple[str, bool, bool, str], ...]:
    """Return Windows font registrations without importing Qt in workers."""
    if os.name != "nt":
        return ()
    try:
        import winreg
    except ImportError:
        return ()
    entries: list[tuple[str, bool, bool, str]] = []
    keys = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
    )
    windows_fonts = Path(os.environ.get("WINDIR", r"C:\\Windows")) / "Fonts"
    for hive, key_name in keys:
        try:
            key = winreg.OpenKey(hive, key_name)
        except OSError:
            continue
        try:
            index = 0
            while True:
                try:
                    display_name, registered_path, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                candidate = Path(str(registered_path or ""))
                if not candidate.is_absolute():
                    candidate = windows_fonts / candidate
                if not candidate.is_file():
                    continue
                lowered = str(display_name or "").casefold()
                entries.append(
                    (
                        _normalise_font_name(display_name),
                        "bold" in lowered or "semibold" in lowered or "demibold" in lowered,
                        "italic" in lowered or "oblique" in lowered,
                        str(candidate),
                    )
                )
        finally:
            winreg.CloseKey(key)
    return tuple(entries)


def _font_path_details(
    font_family: str = "Arial",
    bold: bool = True,
    italic: bool = True,
) -> tuple[Path, bool]:
    """Return ``(path, exact_match)`` for preview/export font parity."""
    windows_directory = Path(os.environ.get("WINDIR", r"C:\\Windows")) / "Fonts"
    family = str(font_family or "Arial").strip().lower()
    bundled = bundled_font_path(str(font_family or "").strip())
    if bundled is not None:
        if not bundled.is_file():
            raise RuntimeError(f"Bundled subtitle font is missing: {bundled.name}")
        return bundled, True
    variants = {
        "arial": {
            (False, False): "arial.ttf", (True, False): "arialbd.ttf",
            (False, True): "ariali.ttf", (True, True): "arialbi.ttf",
        },
        "segoe ui": {
            (False, False): "segoeui.ttf", (True, False): "segoeuib.ttf",
            (False, True): "segoeuii.ttf", (True, True): "segoeuiz.ttf",
        },
        "times new roman": {
            (False, False): "times.ttf", (True, False): "timesbd.ttf",
            (False, True): "timesi.ttf", (True, True): "timesbi.ttf",
        },
        "impact": {(False, False): "impact.ttf", (True, False): "impact.ttf",
                   (False, True): "impact.ttf", (True, True): "impact.ttf"},
    }
    if family in variants:
        candidate = windows_directory / variants[family][(bool(bold), bool(italic))]
        if candidate.is_file():
            return candidate, True
    requested = _normalise_font_name(font_family)
    matches = [item for item in _windows_font_registry_entries() if item[0] == requested]
    if matches:
        selected = min(
            matches,
            key=lambda item: (item[1] != bool(bold)) + (item[2] != bool(italic)),
        )
        return Path(selected[3]), True
    # The frozen application is Windows-first, but retaining a bundled font
    # keeps command-line renders usable on a machine without Arial installed.
    return _karaoke_font_directory() / KARAOKE_FONT_FILENAME, False


def font_file_fingerprint(font_family: str, bold: bool = False, italic: bool = False) -> str:
    path, exact = _font_path_details(font_family, bold, italic)
    if not exact or not path.is_file():
        return ""
    stat = path.stat()
    return _font_file_digest(str(path), stat.st_size, stat.st_mtime_ns)


@lru_cache(maxsize=32)
def _font_file_digest(filename: str, size: int, modified: int) -> str:
    del size, modified
    digest = hashlib.sha256()
    with Path(filename).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ass_color(rgb: str) -> str:
    """Convert #RRGGBB into opaque ASS AABBGGRR form."""
    value = str(rgb or "#FFFFFF").lstrip("#")
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", value):
        value = "FFFFFF"
    return f"&H00{value[4:6]}{value[2:4]}{value[0:2]}".upper()


def _karaoke_outline(font_size: int, configured_outline: int) -> int:
    """Return a compact heavy outline suited to short-video captions."""
    return max(configured_outline, min(10, max(3, round(font_size * 0.09))))


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def _ass_timestamp(value) -> str:
    total_centiseconds = round(value.total_seconds() * 100)
    hours, remainder = divmod(total_centiseconds, 360000)
    minutes, remainder = divmod(remainder, 6000)
    seconds, centiseconds = divmod(remainder, 100)
    return f"{hours}:{minutes:02}:{seconds:02}.{centiseconds:02}"


def _karaoke_units(text: str) -> list[str]:
    """Return readable karaoke units while preserving visible spaces."""
    normalized = " ".join(text.split())
    if not normalized:
        return []
    if _UNSPACED_KARAOKE_SCRIPT.search(normalized):
        # A space in Japanese/Chinese dialogue does not turn its long phrases
        # into indivisible Latin words. Keep one geometry-independent clock;
        # combining marks and spaces belong to the preceding glyph.
        units = []
        for character in normalized:
            if units and (character.isspace() or unicodedata.category(character).startswith("M")):
                units[-1] += character
            else:
                units.append(character)
        return units
    words = normalized.split(" ")
    if len(words) > 1:
        return [word + (" " if index < len(words) - 1 else "") for index, word in enumerate(words)]
    # A one-word Latin/Vietnamese phrase is still one spoken unit. The old
    # ``len(words) == 1`` shortcut split it into characters, so a large font
    # (which creates more one-word visual phrases) accidentally lengthened
    # the karaoke clock. Only genuinely unspaced scripts use glyph units.
    return [normalized]


def _allocate_centiseconds(units: list[str], duration_seconds: float) -> list[int]:
    """Allocate one stable speech clock without cumulative rounding drift.

    Letter count alone makes karaoke trail generated speech around spaces and
    punctuation: the voice pauses there, while the old clock assigned those
    characters no time at all.  These weights mirror the duration rules used
    by the local voice engine and keep the clock independent of visual phrase
    wrapping (and therefore independent of font size).
    """
    if not units:
        return []
    total = max(len(units), round(max(0.01, duration_seconds) * 100))
    weights = []
    for unit in units:
        weight = 0.0
        for character in unit:
            category = unicodedata.category(character)
            if character.isspace() or category.startswith("Z"):
                weight += 0.5
            elif category.startswith(("P", "S")):
                # TTS punctuation introduces a real pause.  Giving it the
                # weight of roughly two Latin phonemes matched the generated
                # waveform substantially better than treating it as silent.
                weight += 2.0
            elif category.startswith("N"):
                # A written number is usually spoken as more than one sound.
                weight += 3.5
            elif category.startswith("M"):
                continue
            else:
                weight += 1.0
        weights.append(max(0.5, weight))
    remaining = total - len(units)
    weight_total = sum(weights)
    raw_extras = [remaining * weight / weight_total for weight in weights]
    durations = [1 + math.floor(value) for value in raw_extras]
    missing = total - sum(durations)
    for index in sorted(
        range(len(units)),
        key=lambda item: raw_extras[item] - math.floor(raw_extras[item]),
        reverse=True,
    )[:missing]:
        durations[index] += 1
    return durations


def _karaoke_ass_text(text: str, duration_seconds: float) -> str:
    """Create a white-to-gold left-to-right ASS karaoke sweep."""
    units = _karaoke_units(text)
    durations = _allocate_centiseconds(units, duration_seconds)
    return _karaoke_ass_from_units(units, durations)


def _karaoke_ass_from_units(units: list[str], durations: list[int]) -> str:
    """Render a pre-timed karaoke sequence without reallocating its clock."""
    return "".join(f"{{\\kf{duration}}}{_escape_ass_text(unit)}" for unit, duration in zip(units, durations))


def _karaoke_part_timelines(
    text: str,
    parts: list[str],
    duration_seconds: float,
) -> list[tuple[list[str], list[int]]]:
    """Partition one stable word clock across any visual phrase layout.

    Font size can change where a cue is split into display phrases, but it
    must never change when a spoken word is highlighted. Allocate the entire
    cue once, then hand contiguous slices of that clock to each visual part.
    """
    full_units = _karaoke_units(text)
    full_durations = _allocate_centiseconds(full_units, duration_seconds)
    timelines: list[tuple[list[str], list[int]]] = []
    cursor = 0
    for index, part in enumerate(parts):
        part_units = _karaoke_units(part)
        # Preserve visual line breaks without changing the source word clock.
        line_cursor = 0
        for line in part.split("\n")[:-1]:
            line_cursor += len(_karaoke_units(line))
            if 0 < line_cursor <= len(part_units):
                part_units[line_cursor - 1] = part_units[line_cursor - 1].rstrip() + "\n"
        count = len(part_units)
        if index == len(parts) - 1:
            durations = full_durations[cursor:]
        else:
            durations = full_durations[cursor : cursor + count]
        if len(durations) != count:
            # Defensive fallback for an unexpected tokenizer mismatch. The
            # normal phrase splitter only partitions the original text.
            durations = _allocate_centiseconds(
                part_units,
                max(0.01, duration_seconds * max(1, count) / max(1, len(full_units))),
            )
        timelines.append((part_units, durations))
        cursor += count
    return timelines


@dataclass(frozen=True)
class SubtitleRegionLayout:
    x: float
    y: float
    width: float
    height: float
    line_height: float | None = None


def _wrap_subtitle_for_region(
    text: str,
    layout: SubtitleRegionLayout,
    preferred_font_size: int,
    outline: int,
) -> tuple[str, int, int]:
    """Fit one undistorted text line inside the exact OCR region."""
    content = " ".join(text.split())
    if not content:
        return "", preferred_font_size, 100
    inner_width = max(24, layout.width - outline * 4)
    text_row_height = min(layout.height, layout.line_height or layout.height)
    inner_height = max(20, text_row_height - outline * 2)
    # Arial Bold averages about 0.48 em per character for subtitle prose. Keep
    # ScaleX at 100% so long text is fitted by a proportional font reduction,
    # never by stretching or squeezing glyph shapes.
    width_limited = int(inner_width / max(1.0, len(content) * 0.48))
    height_limited = int(inner_height / 1.05)
    font_size = max(10, min(preferred_font_size, height_limited, width_limited))
    return content, font_size, 100


def _split_subtitle_words(text: str, max_chars: int, *, strict_max_chars: bool = False) -> list[str]:
    """Split into balanced, natural phrases that each fit one line."""
    words = " ".join(text.split()).split(" ")
    if not words or words == [""]:
        return [""]
    if len(words) == 1 and len(words[0]) > max_chars:
        # Chinese and other scripts may not separate words with spaces. Keep
        # their glyph order and split into balanced timed character groups.
        characters = words[0]
        part_count = max(1, math.ceil(len(characters) / max_chars))
        base_size, remainder = divmod(len(characters), part_count)
        pieces = []
        cursor = 0
        for index in range(part_count):
            size = base_size + (1 if index < remainder else 0)
            pieces.append(characters[cursor : cursor + size])
            cursor += size
        return pieces
    content_length = len(" ".join(words))
    soft_limit = max_chars if strict_max_chars else max(max(len(word) for word in words), round(max_chars * 1.30))
    minimum_parts = max(1, math.ceil(content_length / soft_limit))

    # Find the smallest feasible phrase count, then choose the most even word
    # partition. Even phrases fill the detected row naturally and avoid a lone
    # word flashing at an oversized font between otherwise readable phrases.
    for part_count in range(minimum_parts, len(words) + 1):
        target_length = content_length / part_count
        cache: dict[tuple[int, int], tuple[float, list[str]] | None] = {}

        def solve(start: int, remaining: int) -> tuple[float, list[str]] | None:
            key = (start, remaining)
            if key in cache:
                return cache[key]
            if remaining == 0:
                return (0.0, []) if start == len(words) else None
            if len(words) - start < remaining:
                return None
            best: tuple[float, list[str]] | None = None
            last_end = len(words) - remaining + 1
            for end in range(start + 1, last_end + 1):
                phrase = " ".join(words[start:end])
                if len(phrase) > soft_limit and end > start + 1:
                    break
                tail = solve(end, remaining - 1)
                if tail is None:
                    continue
                singleton_penalty = target_length**2 if end == start + 1 and len(words) >= part_count * 2 else 0
                cost = (len(phrase) - target_length) ** 2 + singleton_penalty + tail[0]
                if best is None or cost < best[0]:
                    best = (cost, [phrase, *tail[1]])
            cache[key] = best
            return best

        result = solve(0, part_count)
        if result is not None:
            return result[1]
    return words


def _merge_contiguous_subtitles(subtitles: list[srt.Subtitle]) -> list[srt.Subtitle]:
    """Rejoin sentence fragments split only to preserve source timestamps."""
    if not subtitles:
        return []
    merged: list[srt.Subtitle] = []
    current = subtitles[0]
    for following in subtitles[1:]:
        current_text = " ".join(current.content.split())
        following_text = " ".join(following.content.split())
        gap_seconds = (following.start - current.end).total_seconds()
        combined_duration = (following.end - current.start).total_seconds()
        combined_length = len(current_text) + 1 + len(following_text)
        ends_sentence = bool(re.search(r"[.!?。！？…][\"'”’)]*$", current_text))
        if -0.12 <= gap_seconds <= 0.12 and not ends_sentence and combined_duration <= 8.0 and combined_length <= 180:
            current = srt.Subtitle(
                index=current.index,
                start=current.start,
                end=max(current.end, following.end),
                content=f"{current_text} {following_text}".strip(),
            )
        else:
            merged.append(current)
            current = following
    merged.append(current)
    return merged


def _subtitle_parts_for_region(
    subtitle,
    layout: SubtitleRegionLayout,
    subtitle_style: SubtitleStyle,
    *,
    fixed_font_size: bool = False,
):
    """Fit temporal phrases to the caption box without stretching glyphs."""
    content = " ".join(subtitle.content.split())
    inner_width = max(24, layout.width - subtitle_style.outline * 4)
    text_row_height = min(layout.height, layout.line_height or layout.height)
    inner_height = max(20, text_row_height - subtitle_style.outline * 2)
    display_font = (
        min(subtitle_style.font_size, int(max(10, text_row_height - subtitle_style.outline * 2) / 1.05))
        if fixed_font_size else min(subtitle_style.font_size, int(inner_height / 1.05))
    )
    display_font = max(10, display_font)
    # Split early enough that each phrase keeps large, normally proportioned
    # glyphs.  The phrases replace one another; they never form two rows.
    # Prefer readable multi-word phrases. If the region is narrow, the fitting
    # step reduces the font mildly instead of flashing isolated words.
    max_chars = max(10, int(inner_width / (display_font * 0.48)))
    parts = (_split_caption_lines_by_width(content, inner_width, display_font, subtitle_style)
             if fixed_font_size else _split_subtitle_words(content, max_chars))
    if fixed_font_size:
        # Standard caption boxes remain one row. Taller boxes admit up to
        # three rows; changing width/height changes phrase capacity, not audio.
        rows = max(1, min(3, int(max(20, layout.height - subtitle_style.outline * 2)
                                 / (display_font * 1.45))))
        parts = ["\n".join(parts[index:index + rows]) for index in range(0, len(parts), rows)]
    duration_seconds = max(0.0, (subtitle.end - subtitle.start).total_seconds())
    part_timelines = _karaoke_part_timelines(content, parts, duration_seconds)
    if fixed_font_size:
        cursor = subtitle.start
        result = []
        for index, (part, timeline) in enumerate(zip(parts, part_timelines)):
            if index == len(parts) - 1:
                end = subtitle.end
            else:
                end = cursor + timedelta(seconds=sum(timeline[1]) / 100)
            result.append((cursor, end, part, display_font, 100))
            cursor = end
        return result
    if len(parts) == 1:
        text, font_size, scale_x = _wrap_subtitle_for_region(
            content,
            layout,
            subtitle_style.font_size,
            subtitle_style.outline,
        )
        return [(subtitle.start, subtitle.end, text, font_size, scale_x)]

    fitted_parts = [
        _wrap_subtitle_for_region(
            part,
            layout,
            subtitle_style.font_size,
            subtitle_style.outline,
        )
        for part in parts
    ]
    # Keep one font size throughout a source cue. Changing size every few
    # words creates a distracting zoom/pulse effect even when every phrase
    # individually fits. The longest phrase establishes the stable size.
    stable_font_size = min(item[1] for item in fitted_parts)
    cursor = subtitle.start
    result = []
    for index, (part, fitted, timeline) in enumerate(zip(parts, fitted_parts, part_timelines)):
        if index == len(parts) - 1:
            end = subtitle.end
        else:
            end = cursor + timedelta(seconds=sum(timeline[1]) / 100)
        text, _font_size, _scale_x = fitted
        result.append((cursor, end, text, stable_font_size, 100))
        cursor = end
    return result


@lru_cache(maxsize=64)
def _caption_measurement_font(path: str, size: int):
    from PIL import ImageFont

    return ImageFont.truetype(path, size)


@lru_cache(maxsize=128)
def _ass_font_em_scale(path: str) -> float:
    """Convert ASS's Win ascender/descender size to a Qt/Pillow EM size."""
    try:
        with open(path, "rb") as stream:
            header = stream.read(12)
            if header[:4] == b"ttcf":
                # Pillow and our font resolver use the first collection face.
                offset = struct.unpack(">I", stream.read(4))[0]
                stream.seek(offset)
                header = stream.read(12)
            count = struct.unpack_from(">H", header, 4)[0]
            if count > 256:
                return 1.0
            tables = {}
            for _ in range(count):
                tag, _checksum, offset, length = struct.unpack(">4sIII", stream.read(16))
                tables[tag] = (offset, length)

            def read_table(tag, limit):
                offset, length = tables.get(tag, (0, 0))
                stream.seek(offset)
                return stream.read(min(length, limit))

            head = read_table(b"head", 54)
            em = struct.unpack_from(">H", head, 18)[0]
            os2 = read_table(b"OS/2", 78)
            height = sum(struct.unpack_from(">hh", os2, 74)) if len(os2) >= 78 else 0
            if height <= 0:
                hhea = read_table(b"hhea", 10)
                ascent, descent = struct.unpack_from(">hh", hhea, 4)
                height = ascent - descent
            return em / height if em > 0 and height > 0 else 1.0
    except (OSError, struct.error, ValueError):
        return 1.0


def _split_caption_lines_by_width(
    text: str, width: float, font_size: int, style: SubtitleStyle,
) -> list[str]:
    """Pack visible words by glyph advances; changing capacity never scales text."""
    style = resolved_subtitle_style(style, text)
    font_path, _exact = _font_path_details(style.font_family, style.bold, style.italic)
    # libass normalizes \fs to Win ascent+descent, not unitsPerEm. Measuring
    # at an unadjusted EM size makes narrow fonts reject words that fit on screen.
    font = _caption_measurement_font(str(font_path), 1024)
    advance_scale = font_size * _ass_font_em_scale(str(font_path)) / 1024
    units = _karaoke_units(text)
    if not units:
        return [""]
    caseless = bool(_UNSPACED_KARAOKE_SCRIPT.search(text))
    measured_text = "".join(units)
    advances = {char: max(font.getlength(char) * advance_scale,
                          font_size if unicodedata.east_asian_width(char) in {"W", "F"}
                          and not covers_text(style.font_family, char) else 0)
                for char in set(measured_text.upper() if style.uppercase else measured_text)} if caseless else {}
    # Minimum phrase count first, then avoid isolated words and balance widths.
    # This keeps a wider box from producing more temporal fragments.
    best = {len(units): ((0, 0, 0.0), [])}
    for start in range(len(units) - 1, -1, -1):
        candidate = ""
        for end in range(start + 1, len(units) + 1):
            candidate += units[end - 1]
            visible = candidate.rstrip().upper() if style.uppercase else candidate.rstrip()
            # Measure the same bundled face selected for ASS. Only use the
            # conservative full-em reserve for genuinely uncovered glyphs.
            advance = (sum(advances[char] for char in visible) if caseless
                       else font.getlength(visible) * advance_scale)
            advance += max(0, len(visible) - 1) * style.letter_spacing
            if advance > width and end > start + 1:
                break
            tail_cost, tail_lines = best[end]
            cost = (1 + tail_cost[0], int(end == start + 1) + tail_cost[1],
                    max(0, width - advance) ** 2 + tail_cost[2])
            if start not in best or cost < best[start][0]:
                best[start] = (cost, [candidate.rstrip(), *tail_lines])
    return best[0][1]


@lru_cache(maxsize=512)
def _subtitle_preview_timeline_for_layout(
    content: str,
    duration_centiseconds: int,
    font_size: int,
    layout_width: int,
    outline: int,
) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """Cache the exact phrase geometry used by one resolved ASS layout."""
    inner_width = max(24, int(layout_width) - max(0, int(outline)) * 4)
    display_font = max(10, min(240, int(font_size)))
    max_chars = max(10, int(inner_width / (display_font * 0.48)))
    parts = tuple(_split_subtitle_words(content, max_chars, strict_max_chars=True))
    if len(parts) <= 1:
        return parts, (max(1, duration_centiseconds),)
    timelines = _karaoke_part_timelines(
        content,
        list(parts),
        max(0.01, duration_centiseconds / 100),
    )
    cursor = 0
    boundaries: list[int] = []
    for _part, timeline in zip(parts, timelines):
        cursor += sum(timeline[1])
        boundaries.append(cursor)
    return parts, tuple(boundaries)


@lru_cache(maxsize=512)
def _subtitle_preview_timeline(
    content: str,
    duration_centiseconds: int,
    font_size: int,
    box_width_percent: int,
    output_width: int,
    outline: int,
) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """Cache phrase geometry; only the playhead changes during playback."""
    resolved_width = max(24, int(output_width or 0))
    layout_width = max(24.0, resolved_width * max(20, min(100, int(box_width_percent))) / 100)
    return _subtitle_preview_timeline_for_layout(
        content,
        duration_centiseconds,
        font_size,
        round(layout_width),
        outline,
    )


def subtitle_preview_fragment(
    text: str,
    start_seconds: float,
    end_seconds: float,
    playhead_seconds: float,
    font_size: int,
    box_width_percent: int,
    output_width: int,
    outline: int = 2,
) -> str:
    """Return the exact sequential phrase visible at one preview instant.

    Manual direct manipulation draws text in QML over a subtitle-free proxy.
    It must use the same phrase partition and word clock as the ASS renderer;
    otherwise a long cue appears as one huge multiline block while dragging.
    """
    return str(
        subtitle_preview_frame(
            text,
            start_seconds,
            end_seconds,
            playhead_seconds,
            font_size,
            box_width_percent,
            output_width,
            outline,
        )["text"]
    )


def subtitle_preview_frame(
    text: str,
    start_seconds: float,
    end_seconds: float,
    playhead_seconds: float,
    font_size: int,
    box_width_percent: int,
    output_width: int,
    outline: int = 2,
) -> dict[str, str | float]:
    """Return the active phrase and its renderer-compatible karaoke sweep."""
    content = " ".join(str(text or "").split())
    if not content or not float(start_seconds) <= float(playhead_seconds) < float(end_seconds):
        return {"text": "", "karaokeProgress": 0.0}
    duration = max(0.01, float(end_seconds) - float(start_seconds))
    duration_centiseconds = max(1, round(duration * 100))
    parts, boundaries = _subtitle_preview_timeline(
        content,
        duration_centiseconds,
        int(font_size),
        int(box_width_percent),
        int(output_width),
        int(outline),
    )
    elapsed_centiseconds = round(
        max(0.0, min(duration, float(playhead_seconds) - float(start_seconds))) * 100
    )
    for index, boundary in enumerate(boundaries):
        if elapsed_centiseconds < boundary or index == len(parts) - 1:
            phrase_start = boundaries[index - 1] if index > 0 else 0
            phrase_duration = max(1, boundary - phrase_start)
            progress = max(
                0.0,
                min(1.0, (elapsed_centiseconds - phrase_start) / phrase_duration),
            )
            return {"text": parts[index], "karaokeProgress": progress}
    return {"text": parts[-1], "karaokeProgress": 1.0}


def subtitle_preview_frame_for_layout(
    text: str,
    start_seconds: float,
    end_seconds: float,
    playhead_seconds: float,
    font_size: int,
    layout_width: int,
    outline: int,
) -> dict[str, str | float]:
    """Return a preview frame using an already-resolved renderer layout."""
    content = " ".join(str(text or "").split())
    if not content or not float(start_seconds) <= float(playhead_seconds) < float(end_seconds):
        return {"text": "", "karaokeProgress": 0.0}
    duration = max(0.01, float(end_seconds) - float(start_seconds))
    duration_centiseconds = max(1, round(duration * 100))
    parts, boundaries = _subtitle_preview_timeline_for_layout(
        content,
        duration_centiseconds,
        int(font_size),
        int(layout_width),
        int(outline),
    )
    elapsed_centiseconds = round(
        max(0.0, min(duration, float(playhead_seconds) - float(start_seconds))) * 100
    )
    for index, boundary in enumerate(boundaries):
        if elapsed_centiseconds < boundary or index == len(parts) - 1:
            phrase_start = boundaries[index - 1] if index > 0 else 0
            phrase_duration = max(1, boundary - phrase_start)
            progress = max(
                0.0,
                min(1.0, (elapsed_centiseconds - phrase_start) / phrase_duration),
            )
            return {"text": parts[index], "karaokeProgress": progress}
    return {"text": parts[-1], "karaokeProgress": 1.0}


def _write_positioned_ass(
    srt_path: str,
    ass_path: str,
    subtitle_style: SubtitleStyle,
    width: int,
    height: int,
    region_layout: SubtitleRegionLayout | None = None,
    fixed_font_size: bool = False,
    cue_styles: dict[int, tuple[SubtitleStyle, SubtitleRegionLayout]] | None = None,
    speech_durations: dict[int, float] | None = None,
    subtitle_language: str = "",
):
    """Convert SRT to ASS so a dragged preview position is reproduced exactly in FFmpeg."""
    subtitle_style = SubtitleStyle.model_validate(subtitle_style.model_dump())
    if cue_styles:
        cue_styles = {index: (SubtitleStyle.model_validate(style.model_dump()), layout)
                      for index, (style, layout) in cue_styles.items()}
    with open(srt_path, "r", encoding="utf-8") as file:
        subtitles = list(srt.parse(file.read()))
    if not subtitles:
        raise RuntimeError("Final render requires at least one valid subtitle cue.")
    language = subtitle_language or caption_region(" ".join(cue.content for cue in subtitles), subtitle_language,
                              subtitle_style.font_family)
    subtitle_style = resolved_subtitle_style(subtitle_style, language=language)
    style_outline = _karaoke_outline(
        subtitle_style.font_size,
        subtitle_style.outline,
    )
    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            "ScaledBorderAndShadow: yes",
            f"PlayResX: {width}",
            f"PlayResY: {height}",
            "",
            "[V4+ Styles]",
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
            # ASS karaoke renders not-yet-spoken glyphs with SecondaryColour and
            # sweeps PrimaryColour across each word. Bangers supplies the chunky,
            # naturally slanted display shape used by modern short-video captions.
            f"Style: Default,{ass_font_family(subtitle_style.font_family)},{subtitle_style.font_size},"
            f"{_ass_color(subtitle_style.karaoke_color)},{_ass_color(subtitle_style.text_color)},"
            f"{_ass_color(subtitle_style.outline_color)},&H80000000,"
            f"{-1 if subtitle_style.bold else 0},{-1 if subtitle_style.italic else 0},0,0,"
            f"100,100,{subtitle_style.letter_spacing},0,1,{style_outline},{subtitle_style.shadow},5,0,0,{subtitle_style.margin_bottom},1",
            "",
            "[Events]",
            "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
        ]
    )
    lines = [header]
    if region_layout and not cue_styles and not speech_durations:
        subtitles = _merge_contiguous_subtitles(subtitles)
    for subtitle in subtitles:
        cue_seconds = max(0.0, (subtitle.end - subtitle.start).total_seconds())
        # End presentation with the spoken clock; do not hold the fully gold
        # last phrase through the rest of the editable/SRT timestamp window.
        speech_seconds = min(cue_seconds, max(0.1,
            (speech_durations or {}).get(subtitle.index, cue_seconds)))
        cue_style, cue_layout = (cue_styles or {}).get(
            subtitle.index,
            (subtitle_style, region_layout),
        )
        cue_style = resolved_subtitle_style(cue_style, subtitle.content, language)
        x = round(width * cue_style.position_x_percent / 100)
        y = round(height * cue_style.position_y_percent / 100)
        alignment_tag = (
            4 if cue_style.alignment == "left"
            else 6 if cue_style.alignment == "right"
            else 5
        )
        if cue_layout:
            if cue_style.alignment == "left":
                x = round(x - cue_layout.width / 2)
            elif cue_style.alignment == "right":
                x = round(x + cue_layout.width / 2)
            spoken_subtitle = srt.Subtitle(index=subtitle.index, start=subtitle.start,
                end=subtitle.start + timedelta(seconds=speech_seconds), content=subtitle.content)
            visual_parts = _subtitle_parts_for_region(
                spoken_subtitle,
                cue_layout,
                cue_style,
                fixed_font_size=fixed_font_size,
            )
            timelines = _karaoke_part_timelines(
                subtitle.content,
                [part[2] for part in visual_parts],
                speech_seconds,
            )
            for (start_time, end_time, content, font_size, scale_x), (units, durations) in zip(
                visual_parts,
                timelines,
            ):
                if cue_style.uppercase:
                    units = [unit.upper() for unit in units]
                karaoke = _karaoke_ass_from_units(units, durations)
                cue_outline = _karaoke_outline(font_size, cue_style.outline)
                inline_style = (
                    f"\\fn{ass_font_family(cue_style.font_family)}"
                    f"\\1c{_ass_color(cue_style.karaoke_color)}"
                    f"\\2c{_ass_color(cue_style.text_color)}"
                    f"\\3c{_ass_color(cue_style.outline_color)}"
                    f"\\b{1 if cue_style.bold else 0}"
                    f"\\i{1 if cue_style.italic else 0}"
                    f"\\fsp{cue_style.letter_spacing}"
                )
                lines.append(
                    f"Dialogue: 0,{_ass_timestamp(start_time)},{_ass_timestamp(end_time)},Default,,0,0,0,,"
                    f"{{\\an{alignment_tag}\\pos({x},{y})\\fs{font_size}\\fscx{scale_x}{inline_style}\\bord{cue_outline}"
                    f"\\shad{cue_style.shadow}}}{karaoke}"
                )
        else:
            start_time = _ass_timestamp(subtitle.start)
            end_time = _ass_timestamp(subtitle.start + timedelta(seconds=speech_seconds))
            karaoke = _karaoke_ass_text(
                subtitle.content.upper() if cue_style.uppercase else subtitle.content,
                speech_seconds,
            )
            cue_outline = _karaoke_outline(
                cue_style.font_size,
                cue_style.outline,
            )
            lines.append(
                f"Dialogue: 0,{start_time},{end_time},Default,,0,0,0,,"
                f"{{\\an{alignment_tag}\\pos({x},{y})\\fn{ass_font_family(cue_style.font_family)}\\fsp{cue_style.letter_spacing}"
                f"\\bord{cue_outline}\\shad{cue_style.shadow}}}{karaoke}"
            )
    with open(ass_path, "w", encoding="utf-8-sig") as file:
        file.write("\n".join(lines))


def _crop_filter(crop: CropSettings) -> str | None:
    if any((crop.left_percent, crop.right_percent, crop.top_percent, crop.bottom_percent)):
        left = max(0, min(84, crop.left_percent))
        right = max(0, min(84, crop.right_percent))
        top = max(0, min(84, crop.top_percent))
        bottom = max(0, min(84, crop.bottom_percent))
        width_ratio = max(0.15, (100 - left - right) / 100)
        height_ratio = max(0.15, (100 - top - bottom) / 100)
        return (
            f"crop=trunc(iw*{width_ratio:.4f}/2)*2:trunc(ih*{height_ratio:.4f}/2)*2:"
            f"trunc(iw*{left / 100:.4f}/2)*2:trunc(ih*{top / 100:.4f}/2)*2"
        )
    if crop.zoom_percent <= 100:
        return None
    zoom = crop.zoom_percent / 100
    x_factor = max(0, min(1, (crop.pan_x_percent + 100) / 200))
    y_factor = max(0, min(1, (crop.pan_y_percent + 100) / 200))
    return f"crop=trunc(iw/{zoom}/2)*2:trunc(ih/{zoom}/2)*2:(iw-ow)*{x_factor:.4f}:(ih-oh)*{y_factor:.4f}"


def _ffmpeg_path(path: str, working_dir: str) -> str:
    """Prefer relative paths, but keep cross-drive Windows paths valid."""
    try:
        return os.path.relpath(path, start=working_dir).replace("\\", "/")
    except ValueError:
        return os.path.abspath(path).replace("\\", "/")


def _crop_geometry(width: int, height: int, crop: CropSettings) -> tuple[float, float, float, float]:
    """Mirror the crop filter closely enough to map a detected source region."""
    if any((crop.left_percent, crop.right_percent, crop.top_percent, crop.bottom_percent)):
        left = max(0, min(84, crop.left_percent)) / 100
        right = max(0, min(84, crop.right_percent)) / 100
        top = max(0, min(84, crop.top_percent)) / 100
        bottom = max(0, min(84, crop.bottom_percent)) / 100
        return width * left, height * top, width * max(0.15, 1 - left - right), height * max(0.15, 1 - top - bottom)
    if crop.zoom_percent <= 100:
        return 0, 0, width, height
    zoom = crop.zoom_percent / 100
    cropped_width, cropped_height = width / zoom, height / zoom
    x_factor = max(0, min(1, (crop.pan_x_percent + 100) / 200))
    y_factor = max(0, min(1, (crop.pan_y_percent + 100) / 200))
    return (width - cropped_width) * x_factor, (height - cropped_height) * y_factor, cropped_width, cropped_height


def effective_output_format(source_width: int, source_height: int, output_format: str,
                            crop: CropSettings | dict) -> str:
    """Already-portrait inputs keep their resolution and avoid canvas effects.

    Resolve per video, not per batch: a shared portrait preference must not
    resize/crop a portrait source or modify the next landscape item's choice.
    Explicit source crops still apply, and may themselves require reframing.
    """
    if output_format not in {"blur_background_9_16", "tiktok_9_16_crop"}:
        return output_format
    if source_width <= 0 or source_height <= 0:
        return output_format
    if isinstance(crop, dict):
        crop = CropSettings.model_validate(crop)
    _x, _y, width, height = _crop_geometry(source_width, source_height, crop)
    return "keep_ratio" if abs(width * 16 - height * 9) < 0.0001 else output_format


def _output_subtitle_region_layout(
    region: dict | None,
    source_width: int,
    source_height: int,
    output_format: str,
    crop: CropSettings,
    output_width: int,
    output_height: int,
) -> SubtitleRegionLayout | None:
    """Map the source blur rectangle into the final video coordinate system."""
    if not region:
        return None
    try:
        source_x = source_width * float(region["x_percent"]) / 100
        source_y = source_height * float(region["y_percent"]) / 100
        source_region_width = source_width * float(region["width_percent"]) / 100
        source_region_height = source_height * float(region["height_percent"]) / 100
        source_line_height = source_height * float(region.get("line_height_percent", region["height_percent"])) / 100
    except (KeyError, TypeError, ValueError):
        return None
    crop_x, crop_y, crop_width, crop_height = _crop_geometry(source_width, source_height, crop)
    x = (source_x - crop_x) / max(1, crop_width) * output_width
    y = (source_y - crop_y) / max(1, crop_height) * output_height
    width = source_region_width / max(1, crop_width) * output_width
    height = source_region_height / max(1, crop_height) * output_height
    line_height = source_line_height / max(1, crop_height) * output_height
    if output_format == "tiktok_9_16_crop":
        scale = max(1080 / crop_width, 1920 / crop_height)
        x = (source_x - crop_x) * scale - (crop_width * scale - output_width) / 2
        y = (source_y - crop_y) * scale - (crop_height * scale - output_height) / 2
        width, height = source_region_width * scale, source_region_height * scale
        line_height = source_line_height * scale
    elif output_format == "blur_background_9_16":
        scale = min(1080 / crop_width, 1920 / crop_height)
        x = (source_x - crop_x) * scale + (output_width - crop_width * scale) / 2
        y = (source_y - crop_y) * scale + (output_height - crop_height * scale) / 2
        width, height = source_region_width * scale, source_region_height * scale
        line_height = source_line_height * scale
    left, top = max(0, x), max(0, y)
    right, bottom = min(output_width, x + width), min(output_height, y + height)
    if right - left < 24 or bottom - top < 20:
        return None
    return SubtitleRegionLayout(left, top, right - left, bottom - top, line_height)


def map_subtitle_region_to_output_percent(
    region: dict | None,
    source_width: int,
    source_height: int,
    output_format: str,
    crop: CropSettings,
) -> dict:
    """Map a source OCR box to percentages in the transformed output frame.

    Preview rendering applies crop/format/removal once in a reusable base
    proxy, then burns translated captions into cached chunks. Percentages keep
    the caption box stable across the proxy's uniform resolution reduction.
    """
    output_format = effective_output_format(source_width, source_height, output_format, crop)
    _crop_x, _crop_y, cropped_width, cropped_height = _crop_geometry(
        source_width,
        source_height,
        crop,
    )
    if output_format in {"tiktok_9_16_crop", "blur_background_9_16"}:
        output_width, output_height = 1080, 1920
    else:
        output_width = max(2, int(cropped_width) // 2 * 2)
        output_height = max(2, int(cropped_height) // 2 * 2)
    layout = _output_subtitle_region_layout(
        region,
        source_width,
        source_height,
        output_format,
        crop,
        output_width,
        output_height,
    )
    if layout is None:
        return {}
    return {
        "x_percent": layout.x * 100 / output_width,
        "y_percent": layout.y * 100 / output_height,
        "width_percent": layout.width * 100 / output_width,
        "height_percent": layout.height * 100 / output_height,
        "line_height_percent": (layout.line_height or layout.height) * 100 / output_height,
    }


def _style_for_original_subtitle_region(
    subtitle_style: SubtitleStyle,
    region_layout: SubtitleRegionLayout | None,
    output_width: int,
    output_height: int,
) -> SubtitleStyle:
    """Use a stable caption preset and centre it on the detected source text."""
    short_side = max(1, min(output_width, output_height))
    aspect_ratio = output_height / max(1, output_width)
    # Fixed presets at the common 1080-pixel short edge. Only the output
    # resolution scales them; OCR box height and sentence length never do.
    # This keeps TikTok/Reels/Shorts consistent while retaining a slightly
    # calmer size for landscape YouTube-style video.
    reference_size = 74 if aspect_ratio >= 1.2 else 64 if aspect_ratio <= (1 / 1.2) else 66
    if region_layout:
        reference_size = round(reference_size * 1.25)
    font_size = max(28, min(185, round(reference_size * short_side / 1080)))
    outline = _karaoke_outline(font_size, subtitle_style.outline)
    if region_layout:
        x_percent = round(max(0, min(100, (region_layout.x + region_layout.width / 2) * 100 / output_width)))
        y_percent = round(max(0, min(100, (region_layout.y + region_layout.height / 2) * 100 / output_height)))
    else:
        x_percent = subtitle_style.position_x_percent
        y_percent = subtitle_style.position_y_percent
    return (
        subtitle_style.model_copy(
            update={
                "position_x_percent": x_percent,
                "position_y_percent": y_percent,
                "font_size": font_size,
                "outline": outline,
            }
        )
        if hasattr(subtitle_style, "model_copy")
        else replace(
            subtitle_style,
            position_x_percent=x_percent,
            position_y_percent=y_percent,
            font_size=font_size,
            outline=outline,
        )
    )


def _readable_auto_subtitle_layout(
    layout: SubtitleRegionLayout, style: SubtitleStyle, output_height: int,
) -> SubtitleRegionLayout:
    """Let translated text outgrow a thin OCR box without enlarging its cover."""
    row_height = min(output_height, style.font_size * 1.45 + style.outline * 2)
    height = min(output_height, max(layout.height, row_height))
    center_y = layout.y + layout.height / 2
    return replace(layout, y=max(0, min(output_height - height, center_y - height / 2)),
                   height=height, line_height=max(layout.line_height or 0, row_height))


def _default_subtitle_layout(
    subtitle_style: SubtitleStyle,
    output_width: int,
    output_height: int,
) -> SubtitleRegionLayout:
    """Reserve a wide single caption row when the source has no subtitles."""
    width = max(160, output_width * max(0.82, subtitle_style.box_width_percent / 100))
    height = max(72, output_height * 0.07)
    x = (output_width - width) / 2
    y = output_height * subtitle_style.position_y_percent / 100 - height / 2
    y = max(height / 2, min(output_height - height / 2, y))
    return SubtitleRegionLayout(x, y, min(width, output_width), height)


def _manual_subtitle_layout(
    subtitle_style: SubtitleStyle,
    output_width: int,
    output_height: int,
) -> SubtitleRegionLayout:
    """Map the user-edited preview frame into output-video coordinates."""
    width = max(24, output_width * subtitle_style.box_width_percent / 100)
    height = max(20, output_height * subtitle_style.box_height_percent / 100)
    width = min(width, output_width)
    height = min(height, output_height)
    center_x = output_width * subtitle_style.position_x_percent / 100
    center_y = output_height * subtitle_style.position_y_percent / 100
    x = max(0, min(output_width - width, center_x - width / 2))
    y = max(0, min(output_height - height, center_y - height / 2))
    return SubtitleRegionLayout(x, y, width, height)


def resolve_subtitle_preview_layout(
    region: dict | None,
    source_width: int,
    source_height: int,
    output_format: str,
    crop: CropSettings,
    subtitle_style: SubtitleStyle,
    subtitle_layout_override: bool,
    subtitle_language: str = "",
) -> dict[str, int]:
    """Resolve the exact subtitle geometry and style used by ``render_video``.

    The direct manipulation layer is drawn by Qt rather than libass.  It must
    still use the renderer's effective OCR region, preset font size and
    outline, otherwise a caption visibly changes the moment it is selected.
    """
    if source_width <= 0 or source_height <= 0:
        return {}
    if not isinstance(crop, CropSettings):
        crop = CropSettings(**dict(crop or {}))
    output_format = effective_output_format(source_width, source_height, output_format, crop)
    if not isinstance(subtitle_style, SubtitleStyle):
        subtitle_style = SubtitleStyle(**dict(subtitle_style or {}))
    else:
        subtitle_style = SubtitleStyle.model_validate(subtitle_style.model_dump())
    subtitle_style = resolved_subtitle_style(subtitle_style, language=subtitle_language)
    _crop_x, _crop_y, cropped_width, cropped_height = _crop_geometry(
        source_width,
        source_height,
        crop,
    )
    if output_format in {"tiktok_9_16_crop", "blur_background_9_16"}:
        output_width, output_height = 1080, 1920
    else:
        output_width = max(2, int(cropped_width) // 2 * 2)
        output_height = max(2, int(cropped_height) // 2 * 2)
    region_layout = _output_subtitle_region_layout(
        region,
        source_width,
        source_height,
        output_format,
        crop,
        output_width,
        output_height,
    )
    effective_style = (
        subtitle_style
        if subtitle_layout_override
        else _style_for_original_subtitle_region(
            subtitle_style,
            region_layout,
            output_width,
            output_height,
        )
    )
    layout = (
        _manual_subtitle_layout(effective_style, output_width, output_height)
        if subtitle_layout_override
        else (_readable_auto_subtitle_layout(region_layout, effective_style, output_height)
              if region_layout else _default_subtitle_layout(effective_style, output_width, output_height))
    )
    return {
        "outputWidth": output_width,
        "outputHeight": output_height,
        "layoutWidth": max(24, round(layout.width)),
        "layoutHeight": max(20, round(layout.height)),
        "fontSize": int(effective_style.font_size),
        "outline": int(_karaoke_outline(effective_style.font_size, effective_style.outline)),
        "positionXPercent": int(effective_style.position_x_percent),
        "positionYPercent": int(effective_style.position_y_percent),
        "boxWidthPercent": max(20, min(100, round(layout.width * 100 / output_width))),
        "boxHeightPercent": max(1, min(100, round(layout.height * 100 / output_height))),
        "fontFamily": effective_style.font_family,
        "fontLanguage": subtitle_language or caption_region(requested=effective_style.font_family),
        "textColor": effective_style.text_color,
        "karaokeColor": effective_style.karaoke_color,
        "outlineColor": effective_style.outline_color,
        "bold": effective_style.bold,
        "italic": effective_style.italic,
        "uppercase": effective_style.uppercase,
        "shadow": effective_style.shadow,
        "letterSpacing": effective_style.letter_spacing,
        "alignment": effective_style.alignment,
    }


def _source_subtitle_removal_region(
    region: dict | None, source_width: int, source_height: int
) -> tuple[int, int, int, int] | None:
    if not region:
        return None
    try:
        left = source_width * float(region["x_percent"]) / 100
        top = source_height * float(region["y_percent"]) / 100
        right = source_width * (float(region["x_percent"]) + float(region["width_percent"])) / 100
        bottom = source_height * (float(region["y_percent"]) + float(region["height_percent"])) / 100
    except (KeyError, TypeError, ValueError):
        return None

    # FFmpeg's 4:2:0 crop coordinates must be even. Quantize the two detected
    # edges independently: flooring both the origin and size can discard the
    # final 1–2 detected rows (work4: OCR bottom 671.9px became 670px). This is
    # not visual padding; it is the smallest even-pixel box that contains the
    # exact OCR interval.
    x = max(0, math.floor(left / 2) * 2)
    y = max(0, math.floor(top / 2) * 2)
    right_edge = min(source_width, math.ceil(right / 2) * 2)
    bottom_edge = min(source_height, math.ceil(bottom / 2) * 2)
    width = max(2, right_edge - x)
    height = max(2, bottom_edge - y)
    width = min(width, source_width - x)
    height = min(height, source_height - y)
    return (x, y, width, height) if width >= 2 and height >= 2 else None


def _filter_enable(expression: str) -> str:
    return f":enable='{expression}'" if expression else ""


def _subtitle_blur_filter(width: int, height: int, strength: int = 100, *, enable: str = "") -> str:
    """Build a strong blur that fully suppresses burned-in subtitle detail."""
    shortest_side = max(2, min(width, height))
    # Outlined meme captions retain a recognizable silhouette with a small
    # radius. Scale aggressively with the detected text row while keeping the
    # operation bounded because it runs only on the cropped subtitle region.
    sigma = max(3, min(64, round(shortest_side * 0.18))) * strength / 100
    return f"gblur=sigma={sigma:g}:steps=4{_filter_enable(enable)}"


def _subtitle_blur_padding(shortest_side: int, strength: int) -> int:
    base = max(4, min(96, round(shortest_side * 0.55)))
    return 2 * math.ceil(base * max(1, strength / 100) / 2)


def _feathered_blur_region(
    region: tuple[int, int, int, int],
    source_width: int,
    source_height: int,
) -> tuple[int, int, int, int, int]:
    """Keep the blur box exact and blend its edge only inside that box."""
    x, y, width, height = region
    feather = max(2, min(16, round(min(width, height) * 0.08)))
    if feather % 2:
        feather += 1
    exact_x = max(0, min(source_width - 2, x)) // 2 * 2
    exact_y = max(0, min(source_height - 2, y)) // 2 * 2
    exact_width = max(2, min(width, source_width - exact_x)) // 2 * 2
    exact_height = max(2, min(height, source_height - exact_y)) // 2 * 2
    return exact_x, exact_y, exact_width, exact_height, feather


def _subtitle_blur_prefix(
    region: tuple[int, int, int, int],
    source_width: int,
    source_height: int,
    enable_expression: str = "",
    *,
    patch_only: bool = False,
    strength: int = 100,
) -> str:
    """Build one stable blur that completely suppresses text inside the OCR box."""
    x, y, width, height, feather = _feathered_blur_region(
        region,
        source_width,
        source_height,
    )
    # The compositor already excludes these frames. Bypass the expensive
    # filters too, but keep both branches feeding frames at their original PTS.
    blur_filter = _subtitle_blur_filter(width, height, strength, enable=enable_expression)
    # Blur an expanded sample so glyphs touching an OCR-box edge can mix with
    # real neighbouring picture pixels. Crop back to the exact OCR box before
    # overlaying, so stronger removal never enlarges the visible replacement.
    sample_padding = _subtitle_blur_padding(min(width, height), strength)
    sample_x = max(0, x - sample_padding) // 2 * 2
    sample_y = max(0, y - sample_padding) // 2 * 2
    sample_right = min(source_width, x + width + sample_padding)
    sample_bottom = min(source_height, y + height + sample_padding)
    sample_width = max(2, (sample_right - sample_x) // 2 * 2)
    sample_height = max(2, (sample_bottom - sample_y) // 2 * 2)
    inner_x = x - sample_x
    inner_y = y - sample_y
    edge_distance = "min(min(X,W-1-X),min(Y,H-1-Y))"
    # Keep a subtle edge transition without restoring high-contrast source
    # glyphs. The previous zero weight at the boundary left letters visible.
    blur_weight = f"0.94+0.06*min(1,{edge_distance}/{feather})"
    overlay_enable = _filter_enable(enable_expression)
    blend_filter = f"blend=all_expr='A*(1-({blur_weight}))+B*({blur_weight})'{overlay_enable}"
    split = ("[0:v]split=2[source_region][source_blur];" if patch_only
             else "[0:v]split=3[source_clean][source_region][source_blur];")
    suffix = ("[subtitle_blended]null[source_without_original];" if patch_only else
              f"[source_clean][subtitle_blended]overlay={x}:{y}{overlay_enable}[source_without_original];")
    return (
        split +
        f"[source_region]crop={width}:{height}:{x}:{y}[original_region];"
        f"[source_blur]crop={sample_width}:{sample_height}:{sample_x}:{sample_y},"
        f"{blur_filter},crop={width}:{height}:{inner_x}:{inner_y}[subtitle_blur];"
        f"[original_region][subtitle_blur]{blend_filter}[subtitle_blended];"
        + suffix
    )


def _subtitle_patch_source_y(
    region: tuple[int, int, int, int],
    source_height: int,
) -> int | None:
    """Choose a clean adjacent strip without overlapping the subtitle box."""
    _x, y, _width, height = region
    gap = max(2, min(12, round(height * 0.08)))
    room_above = y
    room_below = source_height - (y + height)
    required_room = height + gap
    if room_above < required_room and room_below < required_room:
        return None
    # Sample toward the larger uninterrupted side. Besides avoiding frame
    # edges, this makes lower captions copy from above and upper captions copy
    # from below, where perspective and lighting are normally most similar.
    if room_above >= room_below and room_above >= required_room:
        return y - height - gap
    if room_below >= required_room:
        return y + height + gap
    return y - height - gap


def _subtitle_patch_prefix(
    region: tuple[int, int, int, int],
    source_width: int,
    source_height: int,
    enable_expression: str = "",
    *, static_mask: bool = False,
) -> str:
    """Cover the OCR box with real pixels from an adjacent picture strip."""
    x, y, width, height = region
    x = max(0, min(source_width - 2, x))
    y = max(0, min(source_height - 2, y))
    width = max(2, min(width, source_width - x))
    height = max(2, min(height, source_height - y))
    patch_y = _subtitle_patch_source_y((x, y, width, height), source_height)
    if patch_y is None:
        return _subtitle_blur_prefix(
            (x, y, width, height), source_width, source_height, enable_expression
        )
    feather = max(2, min(8, round(min(width, height) * 0.06)))
    edge_distance = "min(min(X,W-1-X),min(Y,H-1-Y))"
    overlay_enable = f":enable='{enable_expression}'" if enable_expression else ""
    if static_mask:
        # The feather mask is constant. Evaluate its pixels once and let
        # framesync repeat that frame, rather than running RGB geq per frame.
        # Source patch pixels still follow the video on every frame.
        return (
            f"[0:v]split=2[source_clean][source_patch];"
            f"[source_patch]crop={width}:{height}:{x}:{patch_y},format=yuva420p[patch_pixels];"
            f"color=c=black:s={width}x{height}:r=25:d=0.04,format=gray,"
            f"geq=lum='255*min(1,{edge_distance}/{feather})'[patch_mask];"
            f"[patch_pixels][patch_mask]alphamerge[subtitle_patch];"
            f"[source_clean][subtitle_patch]overlay={x}:{y}{overlay_enable}[source_without_original];"
        )
    return (
        f"[0:v]split=2[source_clean][source_patch];"
        f"[source_patch]crop={width}:{height}:{x}:{patch_y},format=rgba,"
        f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
        f"a='255*min(1,{edge_distance}/{feather})'[subtitle_patch];"
        f"[source_clean][subtitle_patch]overlay={x}:{y}{overlay_enable}[source_without_original];"
    )


def _subtitle_visibility_enable(
    intervals: list[tuple[float, float]] | None,
    *,
    source_start_seconds: float = 0.0,
    source_duration_seconds: float | None = None,
) -> str:
    """Legacy timing helper retained for older callers.

    Source blur/patch no longer uses speech windows: the selected OCR region
    must remain covered continuously, including silence between utterances.
    """
    if not intervals:
        return ""
    window_start = max(0.0, float(source_start_seconds or 0.0))
    window_end = (
        float("inf")
        if source_duration_seconds is None
        else window_start + max(0.0, float(source_duration_seconds or 0.0))
    )
    normalized: list[tuple[float, float]] = []
    for raw_start, raw_end in intervals:
        try:
            start = max(window_start, float(raw_start))
            end = min(window_end, float(raw_end))
        except (TypeError, ValueError):
            continue
        if end <= start + 0.01:
            continue
        local = (max(0.0, start - window_start), max(0.0, end - window_start))
        if normalized and local[0] <= normalized[-1][1] + 0.06:
            normalized[-1] = (normalized[-1][0], max(normalized[-1][1], local[1]))
        else:
            normalized.append(local)
    return "+".join(f"between(t,{start:.3f},{end:.3f})" for start, end in normalized)


def _original_subtitle_removal_prefix(
    region: tuple[int, int, int, int],
    source_width: int,
    source_height: int,
    mode: str,
    enable_expression: str = "",
    *, static_mask: bool = False, strength: int = 100,
) -> str:
    if str(mode or "").strip().lower() in {"patch", "inpaint"}:
        return _subtitle_patch_prefix(region, source_width, source_height, enable_expression, static_mask=static_mask)
    return _subtitle_blur_prefix(region, source_width, source_height, enable_expression, strength=strength)


def _moving_mask_pixels(points, field, length, start, *, clock="t"):
    def position(point):
        # Use the same coordinate snap for cropping and overlaying in 4:2:0.
        return length * float(point[field]) / 100

    expr = f"{position(points[-1]):.8f}"
    for left, right in reversed(list(zip(points, points[1:]))):
        t0, t1 = (start + point["time_ms"] / 1000 for point in (left, right))
        if t1 <= t0:
            continue
        a, b = position(left), position(right)
        expr = (f"if(lt({clock},{t1:.6f}),{a:.8f}+({b-a:.8f})*max(0,{clock}-({t0:.6f}))"
                f"/{t1-t0:.6f},{expr})")
    return expr


def _moving_mask_axis(points, field, length, extent, start):
    expr = _moving_mask_pixels(points, field, length, start)
    limit = (length - extent) // 2 * 2
    return f"2*floor(clip(({expr}),0,{limit})/2+0.5)"


def _resizing_mask_prefix(layer, width, height, start, enable, mode):
    """Filter a fixed-size tile and animate its exact inner rectangle per frame.

    Crop/overlay pads must not reconfigure their dimensions mid-stream. Only
    the grayscale alpha mask varies; both preview chunks and export use the
    same geometry, normalized to even pixels for 4:2:0.
    """
    points, maximum = layer["motion_points"], layer["motion_size"]
    width, height = width // 2 * 2, height // 2 * 2
    mw, mh = (max(2, min(length, math.floor(length * maximum[axis] / 200 + 0.5) * 2))
              for length, axis in ((width, "width_percent"), (height, "height_percent")))

    def size(field, length):
        return f"clip(2*floor(({_moving_mask_pixels(points, field, length, start)})/2+0.5),2,{length})"

    def position(field, length, limit):
        return f"clip(2*floor(({_moving_mask_pixels(points, field, length, start)})/2+0.5),0,{length}-({limit}))"

    w, h = size("width_percent", width), size("height_percent", height)
    x, y = position("x_percent", width, w), position("y_percent", height, h)
    strength = normalized_blur_strength(layer.get("blur_strength"))
    # Changing a later keyframe's size must not change the blur strength of
    # earlier frames. Use the unanimated region as the strength reference.
    reference_w, reference_h = (max(2, round(length * layer["region"][key] / 200) * 2)
                                for length, key in ((width, "width_percent"), (height, "height_percent")))
    pad = _subtitle_blur_padding(min(reference_w, reference_h), strength)
    sw, sh = min(width, mw + 2 * pad), min(height, mh + 2 * pad)
    sx, sy = f"clip(({x})-{pad},0,{width-sw})", f"clip(({y})-{pad},0,{height-sh})"

    def alpha_axis(pixel, dimension, *, patch):
        # A rectangular feather is min(horizontal, vertical). Evaluate the
        # motion on two thin strips instead of per pixel of the whole tile.
        feather = "max(2,min(8,min(ld(0),ld(1))*0.06))" if patch else "max(2,min(16,min(ld(0),ld(1))*0.08))"
        weight = "ld(4)" if patch else "0.94+0.06*ld(4)"
        expr = (f"st(0,{w});st(1,{h});st(2,{pixel});st(3,min(ld(2),ld({dimension})-1-ld(2)));"
                f"if(gte(ld(3),0),st(4,min(1,ld(3)/({feather})));255*({weight}),0)")
        return re.sub(r"\bt\b", "T", expr)

    def alpha_tile(label, tw, th, dx, dy, enabled, *, patch=False):
        horizontal = alpha_axis(dx, 0, patch=patch)
        vertical = alpha_axis(dy, 1, patch=patch)
        on = _filter_enable(enabled)
        return (f"[{label}_mask_input]format=gray,split[{label}_rows][{label}_columns];"
                f"[{label}_rows]crop=w={tw}:h=2:x=0:y=0,geq=lum='{horizontal}'{on},"
                f"scale=w={tw}:h={th}:flags=neighbor[{label}_h];"
                f"[{label}_columns]crop=w=2:h={th}:x=0:y=0,geq=lum='{vertical}'{on},"
                f"scale=w={tw}:h={th}:flags=neighbor[{label}_v];"
                f"[{label}_h][{label}_v]blend=all_mode=darken[{label}_mask];")

    def blur_tile(source, enabled):
        blur = _subtitle_blur_filter(reference_w, reference_h, strength, enable=enabled)
        return (f"{source}crop=w={sw}:h={sh}:x='{sx}':y='{sy}',split=2[soft_pixels][soft_mask_input];"
                f"[soft_pixels]{blur},format=yuv420p[blur_pixels];"
                + alpha_tile("soft", sw, sh, f"X-(({x})-({sx}))", f"Y-(({y})-({sy}))", enabled)
                + "[blur_pixels][soft_mask]alphamerge[soft];")

    if str(mode).strip().lower() in {"patch", "inpaint"}:
        gap = f"2*ceil(clip(({h})*0.08,2,12)/2)"
        below = f"({height}-({h})-({y}))"
        has_patch = f"gte(max(({y}),{below}),({h})+({gap}))"
        patch_y = f"clip(if(gte(({y}),{below}),({y})-({h})-({gap}),({y})+({h})+({gap})),0,{height})"
        patch_on, blur_on = f"({enable})*({has_patch})", f"({enable})*not({has_patch})"
        # Extra canvas is outside the sampled rectangle and gets zero alpha.
        patch_tile = (f"[patch_input]pad={width+mw}:{height+mh}:0:0,crop=w={mw}:h={mh}:x='{x}':y='{patch_y}',"
                      "split=2[patch_color_input][patch_mask_input];[patch_color_input]format=yuv420p[patch_pixels];"
                      + alpha_tile("patch", mw, mh, "X", "Y", patch_on, patch=True)
                      + "[patch_pixels][patch_mask]alphamerge[patch];")
        max_gap = 2 * math.ceil(max(2, min(12, mh * .08)) / 2)
        if (height - mh) / 2 >= mh + max_gap:
            return ("[0:v]split=2[base][patch_input];" + patch_tile
                    + f"[base][patch]overlay=x='{x}':y='{y}':enable='{patch_on}'[source_without_original];")
        return ("[0:v]split=3[base][patch_input][fallback];" + patch_tile
                + blur_tile("[fallback]", blur_on)
                + f"[base][patch]overlay=x='{x}':y='{y}':enable='{patch_on}'[patched];"
                f"[patched][soft]overlay=x='{sx}':y='{sy}':enable='{blur_on}'[source_without_original];")

    return ("[0:v]split=2[base][blur_input];" + blur_tile("[blur_input]", enable)
            + f"[base][soft]overlay=x='{sx}':y='{sy}':enable='{enable}'[source_without_original];")


def _moving_mask_prefix(layer, width, height, start, enable, mode):
    if layer.get("motion_size"):
        return _resizing_mask_prefix(layer, width, height, start, enable, mode)
    region = layer["region"]
    w = max(2, min(width // 2 * 2, round(width * region["width_percent"] / 200) * 2))
    h = max(2, min(height // 2 * 2, round(height * region["height_percent"] / 200) * 2))
    points = layer["motion_points"]
    x = _moving_mask_axis(points, "x_percent", width, w, start)
    y = _moving_mask_axis(points, "y_percent", height, h, start)
    edge = "min(min(X,W-1-X),min(Y,H-1-Y))"
    size = f"w={w}:h={h}"

    def blur_sample(in_label, out_label, strength=100, *, enabled):
        pad = _subtitle_blur_padding(min(w, h), strength)
        sw, sh = min(width // 2 * 2, w + 2 * pad), min(height // 2 * 2, h + 2 * pad)
        sx = f"clip(({x})-{pad},0,{(width-sw)//2*2})"
        sy = f"clip(({y})-{pad},0,{(height-sh)//2*2})"
        blur = _subtitle_blur_filter(w, h, strength, enable=enabled)
        return (f"{in_label}crop=w={sw}:h={sh}:x='{sx}':y='{sy}',{blur},"
                f"crop={size}:x='({x})-({sx})':y='({y})-({sy})'{out_label};")

    if str(mode).strip().lower() in {"patch", "inpaint"}:
        gap = max(2, min(12, round(h * .08)))
        gap += gap % 2
        above, below = y, f"({height-h}-({y}))"
        has_patch = f"gte(max({above},{below}),{h+gap})"
        patch_y = f"if(gte({above},{below}),({y})-{h+gap},({y})+{h+gap})"
        feather = max(2, min(8, round(min(w, h) * .06)))
        needs_fallback = (height - h) / 2 < h + gap
        prefix = "[0:v]split=3[base][moving_patch][fallback];" if needs_fallback else "[0:v]split=2[base][moving_patch];"
        prefix += (f"[moving_patch]crop={size}:x='{x}':y='{patch_y}',format=yuva420p[patch_pixels];"
                   f"color=c=black:s={w}x{h}:r=25:d=0.04,format=gray,"
                   f"geq=lum='255*min(1,{edge}/{feather})'[patch_mask];"
                   f"[patch_pixels][patch_mask]alphamerge[patch];")
        if needs_fallback:
            fallback_enable = f"({enable})*not({has_patch})"
            prefix += blur_sample("[fallback]", "[blur]", enabled=fallback_enable)
            prefix += (f"[base][patch]overlay=x='{x}':y='{y}':enable='({enable})*({has_patch})'[patched];"
                       f"[patched][blur]overlay=x='{x}':y='{y}':enable='{fallback_enable}'[source_without_original];")
        else:
            prefix += f"[base][patch]overlay=x='{x}':y='{y}':enable='{enable}'[source_without_original];"
        return prefix

    feather = max(2, min(16, round(min(w, h) * .08)))
    weight = f"0.94+0.06*min(1,{edge}/{feather})"
    return ("[0:v]split=3[base][original][moving_blur];"
            f"[original]crop={size}:x='{x}':y='{y}'[region];"
            + blur_sample("[moving_blur]", "[blur]", normalized_blur_strength(layer.get("blur_strength")),
                          enabled=enable)
            + f"[region][blur]blend=all_expr='A*(1-({weight}))+B*({weight})'{_filter_enable(enable)}[soft];"
            f"[base][soft]overlay=x='{x}':y='{y}':enable='{enable}'[source_without_original];")


def _ordered_subtitle_removal_prefix(payload, source_width, source_height, mode,
                                     source_start_seconds=0.0, *, static_mask=False):
    """Compose each timed mask onto the result of the layer below it."""
    if not payload or "treatment_layers" not in payload:
        region = _source_subtitle_removal_region(payload, source_width, source_height)
        return (_original_subtitle_removal_prefix(region, source_width, source_height, mode, static_mask=static_mask)
                if region else "")
    offset = float(payload.get("timeline_offset_seconds", source_start_seconds))
    masks = []
    for layer in payload["treatment_layers"]:
        region = _source_subtitle_removal_region(layer.get("region"), source_width, source_height)
        if not region:
            continue
        start = float(layer["start_ms"]) / 1000 - offset
        end = start + float(layer["duration_ms"]) / 1000
        if end <= 0:
            continue
        enable = f"gte(t,{max(0.0, start):.6f})*lt(t,{end:.6f})"
        masks.append((layer, region, enable, start))
    prefixes = []
    input_label = "[0:v]"
    live_end = 0
    def live_layer(layer):
        return layer.get("live_blur") and not layer.get("motion_points")

    for index, (layer, region, enable, start) in enumerate(masks):
        live = live_layer(layer)
        if live and index >= live_end:
            # Adjacent live blurs sample the same base. A patch between them
            # starts a new group whose input includes that patch.
            live_end = index + 1
            while live_end < len(masks) and live_layer(masks[live_end][0]):
                live_end += 1
            branches = "".join(f"[live_blur_sample_{slot}]" for slot in range(index, live_end))
            prefixes.append(f"{input_label}split={live_end - index + 1}[live_blur_base_{index}]{branches};")
            input_label = f"[live_blur_base_{index}]"
        if live:
            prefix = _subtitle_blur_prefix(region, source_width, source_height, enable, patch_only=True,
                                           strength=normalized_blur_strength(layer.get("blur_strength")))
            sample_label = f"[live_blur_sample_{index}]"
        elif layer.get("motion_points"):
            origin = float(layer.get("motion_origin_ms", layer["start_ms"])) / 1000 - offset
            prefix = _moving_mask_prefix(layer, source_width, source_height, origin, enable, layer.get("mode", mode))
            sample_label = input_label
        else:
            prefix = _original_subtitle_removal_prefix(
                region, source_width, source_height, layer.get("mode", mode), enable, static_mask=static_mask,
                strength=normalized_blur_strength(layer.get("blur_strength")),
            )
            sample_label = input_label
        # Namespace all temporary labels because FFmpeg forbids consuming
        # one source pad twice or defining an output label more than once.
        prefix = re.sub(r"\[([A-Za-z_][A-Za-z_0-9]*)\]",
                        lambda match: f"[ocr_{index}_{match[1]}]", prefix)
        prefix = prefix.replace("[0:v]", sample_label)
        output_label = f"[ocr_{index}_source_without_original]"
        prefixes.append(prefix)
        if live:
            x, y, _width, _height, _feather = _feathered_blur_region(region, source_width, source_height)
            prefixes.append(f"{input_label}{output_label}overlay={x}:{y}:enable='{enable}'[live_blur_{index}];")
            output_label = f"[live_blur_{index}]"
        input_label = output_label
    if not prefixes:
        return ""
    return "".join(prefixes) + f"{input_label}null[source_without_original];"


def _watermark_filter(
    text: str,
    output_width: int,
    output_height: int,
    *,
    time_offset_seconds: float = 0.0,
    scale_percent: int = 100,
    opacity_percent: int = 46,
    outline_percent: int = 100,
    font_family: str = "Arial",
    text_color: str = "#FFFFFF",
    bold: bool = True,
    italic: bool = True,
    moving: bool = True,
    position: dict | None = None,
) -> str:
    """Return a creator watermark, drifting or fixed at the initial position."""
    normalized = " ".join(str(text or "").split())[:80]
    if not normalized:
        return ""
    # Quote every character with filter-graph meaning. The text is persisted
    # as one line, so the watermark cannot inject another FFmpeg filter.
    escaped = (
        normalized.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace(":", "\\:")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace(";", "\\;")
    )
    # Keep the mark deliberately secondary to the picture: it must remain
    # recognizable after recompression, but never read like a headline in the
    # middle of the video.
    base_font_size = max(15, min(38, round(min(output_width, output_height) * 0.029)))
    normalized_scale = max(25, min(300, int(scale_percent or 100)))
    font_size = max(8, min(114, round(base_font_size * normalized_scale / 100)))
    normalized_opacity = max(0, min(100, int(opacity_percent)))
    normalized_outline = max(0, min(300, int(outline_percent)))
    border_width = max(0, min(27, round(font_size * 0.065 * normalized_outline / 100)))
    fill_alpha = normalized_opacity / 100
    border_alpha = min(1.0, fill_alpha + 0.02)
    normalized_text_color = str(text_color or "#FFFFFF").upper()
    ffmpeg_text_color = "white" if normalized_text_color == "#FFFFFF" else f"0x{normalized_text_color.lstrip('#')}"
    font_path = str(_watermark_font_path(font_family, bold, italic)).replace("\\", "/")
    escaped_font_path = (
        font_path.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace(":", "\\:")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace(";", "\\;")
    )
    # Two unequal periods keep the mark drifting through the whole frame
    # instead of settling on a predictable diagonal or covering one subject.
    timeline = "t" if abs(time_offset_seconds) < 0.0005 else f"(t+{time_offset_seconds:.6f})"
    if not moving:
        timeline = "0"
    x = f"(W-text_w)*(0.08+0.84*(0.5+0.5*sin(2*PI*{timeline}/31)))"
    y = f"(H-text_h)*(0.10+0.80*(0.5+0.5*sin(2*PI*{timeline}/43+1.2)))"
    if not moving and position:
        x, y = _fixed_watermark_coordinates(position, "text_w", "text_h")
    return (
        f"drawtext=fontfile='{escaped_font_path}':text='{escaped}':"
        f"fontsize={font_size}:fontcolor={ffmpeg_text_color}@{fill_alpha:.2f}:borderw={border_width}:"
        f"bordercolor=black@{border_alpha:.2f}:shadowx=1:shadowy=1:shadowcolor=black@0.22:"
        f"x='{x}':y='{y}'"
    )


def _fixed_watermark_coordinates(position, width: str, height: str) -> tuple[str, str]:
    from haizflow.schemas.video import WatermarkPosition

    point = WatermarkPosition.model_validate(position)
    return (f"max(0,W-{width})*{point.x_percent / 100:.8f}",
            f"max(0,H-{height})*{point.y_percent / 100:.8f}")


def _image_watermark_filter(
    input_label: str,
    output_width: int,
    output_height: int,
    *,
    time_offset_seconds: float = 0.0,
    scale_percent: int = 100,
    opacity_percent: int = 46,
    moving: bool = True,
    position: dict | None = None,
) -> str:
    """Build the still-image watermark branch for a complex FFmpeg graph."""
    normalized_scale = max(25, min(300, int(scale_percent or 100)))
    normalized_opacity = max(0, min(100, int(opacity_percent)))
    target_width = max(24, min(round(output_width * 0.72), round(output_width * 0.16 * normalized_scale / 100)))
    timeline = "t" if abs(time_offset_seconds) < 0.0005 else f"(t+{time_offset_seconds:.6f})"
    if not moving:
        timeline = "0"
    x = f"(W-w)*(0.08+0.84*(0.5+0.5*sin(2*PI*{timeline}/31)))"
    y = f"(H-h)*(0.10+0.80*(0.5+0.5*sin(2*PI*{timeline}/43+1.2)))"
    if not moving and position:
        x, y = _fixed_watermark_coordinates(position, "w", "h")
    return (
        f"{input_label}format=rgba,scale={target_width}:-1:force_original_aspect_ratio=decrease"
        f",colorchannelmixer=aa={normalized_opacity / 100:.2f}[watermark_image];"
        f"[basev][watermark_image]overlay=x='{x}':y='{y}':shortest=1[outv]"
    )


def _ffmpeg_progress_fraction(progress_text: str, duration: float) -> float | None:
    """Return the latest completed fraction from an FFmpeg progress file."""
    if duration <= 0:
        return None
    values = {}
    for line in progress_text.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values[key.strip()] = value.strip()
    try:
        if "out_time_us" in values:
            seconds = int(values["out_time_us"]) / 1_000_000
        elif "out_time_ms" in values:
            # FFmpeg retains the historical ``_ms`` name although this value
            # is expressed in microseconds in current builds.
            seconds = int(values["out_time_ms"]) / 1_000_000
        elif "out_time" in values:
            hours, minutes, seconds_part = values["out_time"].split(":")
            seconds = int(hours) * 3600 + int(minutes) * 60 + float(seconds_part)
        else:
            return None
    except (TypeError, ValueError):
        return None
    return max(0.0, min(1.0, seconds / duration))


@media_probe_batch()
def render_video(
    video_path: str,
    voice_wav_path: str,
    srt_path: str,
    output_path: str,
    output_format: str,
    subtitle_style: SubtitleStyle,
    crop: CropSettings,
    video_id: str,
    original_subtitle_region: dict | None = None,
    watermark_text: str = "",
    subtitle_layout_override: bool = False,
    progress_callback: Callable[[float], None] | None = None,
    original_subtitle_removal_mode: str = "patch",
    source_start_seconds: float = 0.0,
    source_duration_seconds: float | None = None,
    process_registry_id: str | None = None,
    compatibility_preview: bool = False,
    subtitle_region_override: dict | None = None,
    original_subtitle_intervals: list[tuple[float, float]] | None = None,
    watermark_scale_percent: int = 100,
    watermark_kind: str = "text",
    watermark_image_path: str = "",
    watermark_video_path: str = "",
    watermark_opacity_percent: int = 46,
    watermark_outline_percent: int = 100,
    watermark_font_family: str = "Arial",
    watermark_text_color: str = "#FFFFFF",
    watermark_bold: bool = True,
    watermark_italic: bool = True,
    subtitle_style_overrides: dict[int, dict] | None = None,
    encoding_quality: int | None = None,
    preview_source_scale: bool = False,
    subtitle_timeline_offset_seconds: float | None = None,
    export_preset: str = "source",
    output_speed: float = 1.0,
    watermark_moving: bool = True,
    watermark_position: dict | None = None,
    subtitle_language: str = "",
    editor_document=None,
    preview_proxy_edge: int = 0,
):
    """Render cropped video, positioned subtitles, and dubbed audio with FFmpeg."""
    subtitle_style = SubtitleStyle.model_validate(subtitle_style.model_dump())
    process_key = str(process_registry_id or video_id)
    log_to_video(video_id, f"Starting video render. Format selected: '{output_format}'")
    supported_formats = {"keep_ratio", "tiktok_9_16_crop", "blur_background_9_16"}
    if output_format not in supported_formats:
        raise ValueError(f"Unsupported output format: {output_format!r}.")
    if crop.zoom_percent <= 0:
        raise ValueError("Crop zoom must be greater than zero.")
    if not os.path.isfile(voice_wav_path) or os.path.getsize(voice_wav_path) <= 44:
        raise RuntimeError("Final render requires a non-empty dubbed WAV track.")
    if not os.path.isfile(srt_path) or os.path.getsize(srt_path) <= 0:
        raise RuntimeError("Final render requires a non-empty subtitle file.")
    video_temp_dir = os.path.dirname(os.path.abspath(srt_path))
    prime_video_probe(video_path)
    source_width, source_height = get_video_dimensions(video_path)
    requested_format = output_format
    output_format = effective_output_format(source_width, source_height, output_format, crop)
    if output_format != requested_format:
        log_to_video(video_id, f"Source already has 9:16 framing; preserving {source_width}x{source_height} without portrait resize, crop or background.", component="RENDER")
    working_scale = ""
    explicit_proxy_scale = False
    if (compatibility_preview and preview_source_scale and output_format == "keep_ratio"
            and not watermark_text and not watermark_image_path and not watermark_video_path):
        # Only the editor's subtitle-free base proxy uses this path. Filter
        # source captions at proxy resolution, rather than blurring millions
        # of source pixels and shrinking them afterwards. Export stays full-size.
        explicit_proxy_scale = preview_proxy_edge in (540, 720)
        ratio = (min(preview_proxy_edge / min(source_width, source_height),
                     1920 / max(source_width, source_height))
                 if explicit_proxy_scale else 864 / max(source_width, source_height))
        if ratio < 1:
            source_width = max(2, int(source_width * ratio) // 2 * 2)
            source_height = max(2, int(source_height * ratio) // 2 * 2)
            working_scale = f"scale={source_width}:{source_height}"
    _crop_x, _crop_y, cropped_width, cropped_height = _crop_geometry(source_width, source_height, crop)
    if output_format in {"tiktok_9_16_crop", "blur_background_9_16"}:
        subtitle_width, subtitle_height = 1080, 1920
    else:
        subtitle_width = max(2, int(cropped_width) // 2 * 2)
        subtitle_height = max(2, int(cropped_height) // 2 * 2)

    from haizflow.services.video_export import export_transform

    transform = export_transform(subtitle_width, subtitle_height, export_preset, output_speed)
    if compatibility_preview and (export_preset != "source" or transform["speed"] != 1.0):
        raise ValueError("Export transforms must not change the editor preview clock.")

    ass_path = os.path.join(video_temp_dir, "positioned_subtitles.ass")
    region_layout = _output_subtitle_region_layout(
        subtitle_region_override if subtitle_region_override is not None else original_subtitle_region,
        source_width,
        source_height,
        output_format,
        crop,
        subtitle_width,
        subtitle_height,
    )
    effective_style = (
        subtitle_style
        if subtitle_layout_override
        else _style_for_original_subtitle_region(
            subtitle_style,
            region_layout,
            subtitle_width,
            subtitle_height,
        )
    )
    # A virtual layout keeps captions in one large row even when OCR finds no
    # original subtitle box. Long text is shown as sequential phrases instead
    # of wrapping into two simultaneous lines.
    ass_layout = (
        _manual_subtitle_layout(effective_style, subtitle_width, subtitle_height)
        if subtitle_layout_override
        else (_readable_auto_subtitle_layout(region_layout, effective_style, subtitle_height)
              if region_layout else _default_subtitle_layout(effective_style, subtitle_width, subtitle_height))
    )
    cue_styles: dict[int, tuple[SubtitleStyle, SubtitleRegionLayout]] = {}
    for index, raw in (subtitle_style_overrides or {}).items():
        if not isinstance(raw, dict):
            continue
        payload = effective_style.model_dump()
        payload.update(
            font_family=raw.get("font_family", payload["font_family"]),
            font_size=round(float(raw.get("font_size", payload["font_size"]))),
            text_color=raw.get("text_color", payload["text_color"]),
            karaoke_color=raw.get("karaoke_color", payload["karaoke_color"]),
            outline_color=raw.get("outline_color", payload["outline_color"]),
            outline=round(float(raw.get("outline_width", payload["outline"]))),
            bold=int(raw.get("font_weight", 700 if payload["bold"] else 400)) >= 600,
            italic=bool(raw.get("italic", payload["italic"])),
            uppercase=bool(raw.get("uppercase", payload["uppercase"])),
            shadow=round(max(
                abs(float(raw.get("shadow_offset_x", payload["shadow"]))),
                abs(float(raw.get("shadow_offset_y", payload["shadow"]))),
            )),
            letter_spacing=float(raw.get("letter_spacing", payload.get("letter_spacing", 0))),
            alignment=str(raw.get("alignment", payload.get("alignment", "center"))),
            position_x_percent=round(float(raw.get("position_x_percent", payload["position_x_percent"]))),
            position_y_percent=round(float(raw.get("position_y_percent", payload["position_y_percent"]))),
        )
        cue_style = SubtitleStyle.model_validate(payload)
        cue_layout = SubtitleRegionLayout(
            0,
            0,
            max(24, round(subtitle_width * float(raw.get("max_width_percent", 72)) / 100)),
            max(20, round(subtitle_height * float(raw.get("box_height_percent", 12)) / 100)),
        )
        cue_styles[int(index)] = (cue_style, cue_layout)
    _write_positioned_ass(
        srt_path,
        ass_path,
        effective_style,
        subtitle_width,
        subtitle_height,
        ass_layout,
        # One style is shared by every cue. Long translations are divided into
        # sequential phrases instead of changing font size or aspect ratio.
        fixed_font_size=True,
        cue_styles=cue_styles or None,
        subtitle_language=subtitle_language,
    )
    rel_video = _ffmpeg_path(video_path, video_temp_dir)
    rel_voice = _ffmpeg_path(voice_wav_path, video_temp_dir)
    rel_ass = _ffmpeg_path(ass_path, video_temp_dir)
    # libass's Windows directory enumeration does not reliably normalize deep
    # ../ chains. It silently falls back to Arial even when the TTF exists.
    rel_font_directory = _karaoke_font_directory().resolve().as_posix()
    output_directory = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(output_directory, exist_ok=True)
    output_extension = os.path.splitext(output_path)[1] or ".mp4"
    handle, temporary_output = tempfile.mkstemp(
        prefix=".render-",
        suffix=output_extension,
        dir=output_directory,
    )
    os.close(handle)
    rel_output = _ffmpeg_path(temporary_output, video_temp_dir)
    ass_filter_path = rel_ass.replace(":", "\\:").replace("'", "'\\\\''")
    font_filter_path = rel_font_directory.replace(":", "\\:").replace("'", "'\\\\''")
    ass_filter = f"ass='{ass_filter_path}':fontsdir='{font_filter_path}'"
    if subtitle_timeline_offset_seconds is not None:
        # Keep absolute cue/karaoke clocks, including cues crossing the cut;
        # only pixels in the bounded input window are actually rendered.
        ass_filter = (f"setpts=PTS+{float(subtitle_timeline_offset_seconds):.6f}/TB,"
                      f"{ass_filter},setpts=PTS-STARTPTS")
    source_start_seconds = max(0.0, float(source_start_seconds or 0.0))
    watermark_clock_offset = (source_start_seconds if subtitle_timeline_offset_seconds is None
                              else float(subtitle_timeline_offset_seconds))
    requested_watermark_kind = str(watermark_kind or "").lower()
    normalized_watermark_kind = (
        requested_watermark_kind if requested_watermark_kind in {"text", "image", "video"} else "text"
    )
    use_image_watermark = normalized_watermark_kind == "image" and bool(
        watermark_image_path and os.path.isfile(watermark_image_path) and os.path.getsize(watermark_image_path) > 0
    )
    use_video_watermark = normalized_watermark_kind == "video" and bool(
        watermark_video_path and os.path.isfile(watermark_video_path) and os.path.getsize(watermark_video_path) > 0
    )
    use_media_watermark = use_image_watermark or use_video_watermark
    watermark_filter = _watermark_filter(
        watermark_text if not use_media_watermark else "",
        subtitle_width,
        subtitle_height,
        time_offset_seconds=watermark_clock_offset,
        scale_percent=watermark_scale_percent,
        opacity_percent=watermark_opacity_percent,
        outline_percent=watermark_outline_percent,
        font_family=watermark_font_family,
        text_color=watermark_text_color,
        bold=watermark_bold,
        italic=watermark_italic,
        moving=watermark_moving,
        position=watermark_position,
    )
    filters = []
    crop_filter = _crop_filter(crop)
    if crop_filter:
        filters.append(crop_filter)
    from haizflow.pipeline.sequence_compiler import source_video_filter

    # A range export has already materialized its source edits and seeks into
    # that picture; only the overlay stack still needs the sequence clock.
    editor_window = editor_document is not None and subtitle_timeline_offset_seconds is not None
    source_graph, source_label = source_video_filter(None if editor_window else editor_document)
    if source_graph and (source_start_seconds or source_duration_seconds is not None):
        raise ValueError("Fused editor export requires the complete sequence clock.")
    complete_source_duration = (editor_document.sequence.duration_ms / 1000
                                if source_graph else get_video_duration(video_path))
    if complete_source_duration <= 0:
        raise RuntimeError("Unable to determine the source video duration before rendering.")
    available_duration = max(0.0, complete_source_duration - source_start_seconds)
    source_duration = (
        available_duration
        if source_duration_seconds is None
        else min(available_duration, max(0.05, float(source_duration_seconds)))
    )
    if source_duration <= 0:
        raise RuntimeError("The requested preview range is outside the source video.")
    removal_region = _source_subtitle_removal_region(
        original_subtitle_region,
        source_width,
        source_height,
    )
    requested_removal_mode = str(original_subtitle_removal_mode).strip().lower()
    removal_mode = "patch" if requested_removal_mode in {"patch", "inpaint"} else "blur"
    # The detected rectangle is a source-video treatment, not a subtitle cue.
    # ASR gaps do not imply the burnt-in source caption has disappeared.
    # Keep blur/patch active for the entire clip, including its first/last frames.
    removal_prefix = _ordered_subtitle_removal_prefix(
        original_subtitle_region, source_width, source_height, removal_mode, source_start_seconds,
        static_mask=True,
    )
    if removal_region:
        x, y, width, height = removal_region
        log_to_video(
            video_id,
            f"Applying original subtitle {removal_mode} treatment to source pixels "
            f"({x},{y}) {width}x{height}; replacement-subtitle layout is independent.",
            component="RENDER",
        )
    elif original_subtitle_region and not removal_prefix:
        log_to_video(
            video_id,
            "Original subtitle removal was skipped because the detected region was outside the source frame.",
            level="WARNING",
            component="RENDER",
        )
    from haizflow.pipeline.sequence_compiler import _active_overlays, apply_overlays
    from haizflow.services.manual_images import _visual_stack, deferred_visual_stages

    overlay_clips = _active_overlays(editor_document)
    if editor_window:
        overlay_clips = [clip for clip in overlay_clips if clip.start_ms / 1000 < watermark_clock_offset + source_duration
                         and (clip.start_ms + clip.duration_ms) / 1000 > watermark_clock_offset]
    stage_subtitles, watermark_late = deferred_visual_stages(editor_document, overlay_clips)
    stage_watermark = bool((watermark_filter or use_media_watermark) and (watermark_late or stage_subtitles))
    stack_order = [row.track_id for row in _visual_stack(editor_document)] if editor_document is not None else []
    if stage_watermark and "overlays" not in stack_order:
        stack_order.insert(0, "overlays")
    subtitle_stage_filter = "null" if stage_subtitles else ass_filter
    if output_format == "blur_background_9_16":
        prefix = ",".join(filters)
        input_label = "[0:v]"
        if removal_prefix:
            input_label = "[source_without_original]"
        source = f"{input_label}{prefix + ',' if prefix else ''}split[base][fg]"
        vf_filter = (
            # Blur only a quarter-resolution background, then enlarge it.
            # The foreground remains full quality and keeps every source edge.
            f"{removal_prefix}{source};[base]scale=270:480:force_original_aspect_ratio=increase,"
            f"crop=270:480,setsar=1,boxblur=4:3,scale=1080:1920[bg];"
            f"[fg]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"setsar=1[front];[bg][front]overlay=(W-w)/2:(H-h)/2:shortest=1,{subtitle_stage_filter}"
            f"{',' + watermark_filter if watermark_filter and not stage_watermark else ''}[outv]"
        )
    else:
        if output_format == "tiktok_9_16_crop":
            filters.extend(["scale=1080:1920:force_original_aspect_ratio=increase", "crop=1080:1920", "setsar=1"])
        filters.append(subtitle_stage_filter)
        if watermark_filter and not stage_watermark:
            filters.append(watermark_filter)
        if removal_prefix:
            vf_filter = f"{removal_prefix}[source_without_original]{','.join(filters)}[outv]"
        else:
            vf_filter = ",".join(filters)

    def watermark_stage(base, out):
        if not use_media_watermark:
            return f"[{base}]{watermark_filter}[{out}]"
        return (_image_watermark_filter(
            "[2:v]", subtitle_width, subtitle_height,
            time_offset_seconds=watermark_clock_offset, scale_percent=watermark_scale_percent,
            opacity_percent=watermark_opacity_percent, moving=watermark_moving, position=watermark_position,
        ).replace("[basev]", f"[{base}]").replace("[outv]", f"[{out}]"))

    if use_media_watermark and not stage_watermark:
        if vf_filter.endswith("[outv]"):
            vf_filter = f"{vf_filter[:-6]}[basev]"
        else:
            vf_filter = f"[0:v]{vf_filter}[basev]"
        vf_filter = f"{vf_filter};{watermark_stage('basev', 'outv')}"

    if working_scale:
        if vf_filter.endswith("[outv]"):
            vf_filter = (f"[0:v]{working_scale}[preview_source];"
                         + vf_filter.replace("[0:v]", "[preview_source]"))
        else:
            vf_filter = f"{working_scale},{vf_filter}"

    if source_graph:
        if not vf_filter.endswith("[outv]"):
            vf_filter = f"[0:v]{vf_filter}[outv]"
        vf_filter = source_graph + ";" + vf_filter.replace("[0:v]", source_label)

    overlay_inputs = []
    overlay_audio = ""
    stage_filters = {
        **({"subtitles": lambda base, out: f"[{base}]{ass_filter}[{out}]"} if stage_subtitles else {}),
        **({"overlays": watermark_stage} if stage_watermark else {}),
    }
    stage_order = [(track, stage_filters[track]) for track in stack_order if track in stage_filters]
    if overlay_clips:
        def on_overlay_clock(stage, name):
            # Inside the overlay graph PTS is absolute. Return to window
            # PTS just around the watermark so motion and media seek are
            # identical to the pre-stack renderer.
            def compose(base, out):
                if not editor_window or not watermark_clock_offset:
                    graph = stage(base, out)
                else:
                    offset = f"{watermark_clock_offset:.6f}/TB"
                    relative, rendered = f"{name}_relative", f"{name}_rendered"
                    graph = (f"[{base}]setpts=PTS-{offset}[{relative}];"
                             + stage(relative, rendered) + f";[{rendered}]setpts=PTS+{offset}[{out}]")
                return graph.replace("[2:v]", "[wm_media_input]")
            return compose

        plan = apply_overlays(video_path, output_path, editor_document, process_key,
                              overlay_canvas=(subtitle_width, subtitle_height), _return_graph=True,
                              timeline_offset_seconds=watermark_clock_offset if editor_window else None,
                              _window_duration=source_duration if editor_window else None,
                              _visual_stages=[(name, on_overlay_clock(stage, name)) for name, stage in stage_order],
                              _stack_order=stack_order)
        if isinstance(plan, dict):
            import re
            first_overlay_input = 3 if use_media_watermark else 2

            def remap(match):
                index, stream = int(match.group(1)), match.group(2)
                if index == 0:
                    return "[render_base]" if stream == "v" else "[1:a]"
                return f"[{index + first_overlay_input - 1}:{stream}]"

            if vf_filter.endswith("[outv]"):
                vf_filter = vf_filter[:-6] + "[render_base]"
            else:
                vf_filter = f"[0:v]{vf_filter}[render_base]"
            overlay_graph = re.sub(r"\[(\d+):([av])\]", remap, ";".join(plan["filters"]))
            overlay_graph = overlay_graph.replace("[wm_media_input]", "[2:v]")
            vf_filter += ";" + overlay_graph + f";[{plan['video']}]null[outv]"
            overlay_inputs = plan["inputs"]
            if plan["audio"] == "[aout]":
                overlay_audio = "[aout]"
    elif stage_order:
        base = "staged_base"
        vf_filter = (vf_filter[:-6] if vf_filter.endswith("[outv]") else f"[0:v]{vf_filter}") + f"[{base}]"
        for index, (name, compose) in enumerate(stage_order):
            out = "outv" if index == len(stage_order) - 1 else f"staged_{name}"
            vf_filter += ";" + compose(base, out)
            base = out

    # Keep every overlay/caption on the original clock, then transform the
    # completed pixels in this same pass instead of re-encoding an MP4.
    if transform["video"]:
        # Match the old finishing encoder's decoder-friendly pixel format.
        tail = ",".join([*transform["video"], "format=yuv420p"])
        vf_filter = (f"{vf_filter[:-6]},{tail}[outv]" if vf_filter.endswith("[outv]")
                     else f"{vf_filter},{tail}")

    if compatibility_preview:
        # Qt Multimedia on Windows can decode some AMF preview outputs with an
        # incorrect channel/range interpretation.  Editor proxies prioritize
        # deterministic SDR colour over hardware-encoder throughput.
        # Preview proxies cover the complete timeline. Render the production
        # filter graph first, then reduce it to a decoder-friendly working
        # resolution.  This is the same proxy principle used by desktop NLEs:
        # visual fidelity is preserved while scrubbing no longer decodes and
        # filters full-resolution frames.
        preview_tail = "format=yuv420p" if explicit_proxy_scale else (
            "scale=864:864:force_original_aspect_ratio=decrease:"
            "force_divisible_by=2,format=yuv420p"
        )
        if vf_filter.endswith("[outv]"):
            vf_filter = f"{vf_filter[:-6]},{preview_tail}[outv]"
        else:
            vf_filter = f"{vf_filter},{preview_tail}"
        video_encoder = "libx264"
        video_encoder_args = [
            "-preset",
            "superfast",
            "-crf",
            "25",
            "-tune",
            "fastdecode",
            "-pix_fmt",
            "yuv420p",
            "-color_range",
            "tv",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-movflags",
            "+faststart",
        ]
    else:
        video_encoder, video_encoder_args = (
            preferred_video_encoder(encoding_quality)
            if encoding_quality is not None else preferred_video_encoder()
        )
    cmd_prefix = ["ffmpeg", "-y"]
    if source_start_seconds > 0:
        cmd_prefix.extend(["-ss", f"{source_start_seconds:.6f}"])
    cmd_prefix.extend(["-i", rel_video, "-i", rel_voice])
    if use_media_watermark:
        watermark_media_path = watermark_image_path if use_image_watermark else watermark_video_path
        rel_watermark_media = _ffmpeg_path(watermark_media_path, video_temp_dir)
        if use_image_watermark:
            cmd_prefix.extend(["-loop", "1", "-i", rel_watermark_media])
        else:
            cmd_prefix.extend(["-stream_loop", "-1"])
            if subtitle_timeline_offset_seconds is not None and watermark_clock_offset > 0:
                cmd_prefix.extend(["-ss", f"{watermark_clock_offset:.6f}"])
            cmd_prefix.extend(["-i", rel_watermark_media])
    cmd_prefix.extend(overlay_inputs)
    if (use_media_watermark or removal_prefix or output_format == "blur_background_9_16"
            or source_graph or overlay_inputs or stage_order):
        cmd_prefix.extend(["-filter_complex", vf_filter, "-map", "[outv]"])
    else:
        cmd_prefix.extend(["-map", "0:v:0", "-vf", vf_filter])
    output_duration = source_duration / transform["speed"]
    if overlay_audio and transform["audio"]:
        graph_index = cmd_prefix.index("-filter_complex") + 1
        cmd_prefix[graph_index] += f";{overlay_audio}{','.join(transform['audio'])}[final_audio]"
        overlay_audio = "[final_audio]"
    cmd_prefix.extend(["-map", overlay_audio or "1:a:0", "-t", f"{output_duration:.6f}"])
    audio_args = (["-af", ",".join(transform["audio"])] if transform["audio"] and not overlay_audio else [])
    if transform["video"]:
        audio_args += ["-movflags", "+faststart"]
    audio_args += ["-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", rel_output]

    def run_render(encoder: str, encoder_args: list[str]):
        progress_handle, progress_path = tempfile.mkstemp(
            prefix=".ffmpeg-progress-",
            suffix=".txt",
            dir=video_temp_dir,
        )
        os.close(progress_handle)
        rel_progress = _ffmpeg_path(progress_path, video_temp_dir)
        command = cmd_prefix + [
            "-progress",
            rel_progress,
            "-stats_period",
            "0.5",
            "-nostats",
            "-c:v",
            encoder,
            *encoder_args,
            *audio_args,
        ]
        log_to_video(video_id, f"Running FFmpeg render with {encoder} in Cwd: {video_temp_dir}")
        check_cancellation(process_key)
        stop_monitor = Event()

        def monitor_progress() -> None:
            last_reported = -1.0
            while not stop_monitor.wait(0.4):
                try:
                    progress_text = Path(progress_path).read_text(encoding="utf-8")
                except (OSError, UnicodeError):
                    continue
                fraction = _ffmpeg_progress_fraction(progress_text, output_duration)
                if fraction is not None and fraction - last_reported >= 0.005:
                    last_reported = fraction
                    if progress_callback:
                        progress_callback(fraction)

        monitor = Thread(target=monitor_progress, name=f"ffmpeg-progress-{process_key}", daemon=True)
        if progress_callback:
            monitor.start()
        try:
            with ffmpeg_filtergraph_args(command, video_temp_dir) as args:
                process = subprocess.Popen(
                    args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    encoding="utf-8", errors="replace", cwd=video_temp_dir,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                _stdout, process_stderr = communicate_process(
                    process_key,
                    process,
                    label="FFmpeg video render",
                    timeout_seconds=MEDIA_PROCESS_TIMEOUT_SECONDS,
                )
            check_cancellation(process_key)
            if process.returncode == 0 and progress_callback:
                progress_callback(1.0)
            return process.returncode, process_stderr
        finally:
            stop_monitor.set()
            if monitor.is_alive():
                monitor.join(timeout=1.0)
            try:
                os.remove(progress_path)
            except FileNotFoundError:
                pass

    try:
        return_code, stderr = run_render(video_encoder, video_encoder_args)
        if return_code != 0 and video_encoder != "libx264":
            mark_video_encoder_failed(video_encoder)
            log_to_video(video_id, f"Hardware encoder {video_encoder} failed; retrying with libx264.")
            return_code, stderr = run_render("libx264", ["-preset", "veryfast", "-crf", str(encoding_quality if encoding_quality is not None else 23)])
        if return_code != 0:
            log_to_video(video_id, f"FFmpeg Render Error output:\n{stderr}", level="ERROR", component="RENDER")
            raise RuntimeError(f"FFmpeg render failed with exit code {return_code}")
        if os.path.getsize(temporary_output) <= 0:
            raise RuntimeError("FFmpeg render produced an empty or unreadable video.")
        if compatibility_preview:
            preview_duration, stream_types = inspect_preview_media(temporary_output)
        else:
            prime_video_probe(temporary_output)
            preview_duration = get_video_duration(temporary_output)
        if preview_duration <= 0:
            raise RuntimeError("FFmpeg render produced an empty or unreadable video.")
        if not compatibility_preview:
            stream_types = get_media_stream_types(temporary_output)
        if not {"video", "audio"}.issubset(stream_types):
            raise RuntimeError("FFmpeg render output is missing its video or dubbed-audio stream.")
        os.replace(temporary_output, output_path)
        temporary_output = ""
    finally:
        if temporary_output:
            try:
                os.remove(temporary_output)
            except FileNotFoundError:
                pass
    log_to_video(video_id, f"Successfully rendered final video to: {output_path}")
