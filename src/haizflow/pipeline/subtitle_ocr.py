"""Conservative full-frame detection of burned-in source subtitles.

This is deliberately not a general text detector. It samples the complete
video frame, accepts centred text only when it occurs in several frames, and
rejects static overlays and watermarks.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from haizflow.config import MODELS_DIR
from haizflow.core.model_integrity import verify_subtitle_ocr_models
from haizflow.pipeline.process_registry import check_cancellation, communicate_process
from haizflow.services.video_store import log_to_video
from haizflow.utils.atomic_file import atomic_json
from haizflow.utils.ffmpeg import _binary, get_video_dimensions, get_video_duration

# The detector only needs enough uniformly distributed observations to find
# the largest reliable subtitle envelope. It deliberately does not build a
# frame-by-frame mask: one stable region renders faster and does not pulse as
# source captions change length.
SAMPLE_COUNT = 36
MIN_CONFIDENCE = 0.68
DETECTOR_CACHE_VERSION = 24
OCR_FRAME_MAX_WIDTH = 720
OCR_SEEK_MIN_DURATION = 300
OCR_SAMPLE_TIMEOUT_SECONDS = 600


class _SamplingUnavailable(RuntimeError):
    """The source needs the compatibility FFmpeg sampler."""


@dataclass(frozen=True)
class TextCandidate:
    frame: int
    x: float
    y: float
    width: float
    height: float
    text: str
    confidence: float


def _normalise_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()


def _is_meaningful(text: str) -> bool:
    return sum(character.isalnum() for character in text) >= 2


def _looks_like_creator_watermark(text: str) -> bool:
    """Identify social handles that must not enlarge a subtitle block.

    Moving creator handles often sit immediately below a one-line caption and
    can have almost the same glyph height. Geometry alone therefore cannot
    reliably keep the two rows separate. Handles are not discarded globally:
    keeping them as their own candidates still lets the temporal/static-text
    checks reject them without hiding a legitimate caption elsewhere.
    """
    normalised = _normalise_text(text)
    return "@" in normalised or normalised.startswith(("douyin ", "tiktok "))


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("A percentile needs at least one value.")
    index = round((len(ordered) - 1) * fraction)
    return ordered[max(0, min(len(ordered) - 1, index))]


def _merge_frame_lines(candidates: list[TextCandidate]) -> list[TextCandidate]:
    """Join OCR word boxes that belong to the same subtitle line."""
    by_frame: dict[int, list[TextCandidate]] = {}
    for item in candidates:
        if item.confidence >= MIN_CONFIDENCE and _is_meaningful(item.text):
            by_frame.setdefault(item.frame, []).append(item)

    merged: list[TextCandidate] = []
    for frame, frame_items in by_frame.items():
        lines: list[list[TextCandidate]] = []
        for item in sorted(frame_items, key=lambda value: value.x):
            item_centre_y = item.y + item.height / 2
            for line in lines:
                line_centre_y = sum(value.y + value.height / 2 for value in line) / len(line)
                line_right = max(value.x + value.width for value in line)
                if abs(item_centre_y - line_centre_y) <= 2.5 and item.x - line_right <= 8:
                    line.append(item)
                    break
            else:
                lines.append([item])

        for line in lines:
            left = min(item.x for item in line)
            top = min(item.y for item in line)
            right = max(item.x + item.width for item in line)
            bottom = max(item.y + item.height for item in line)
            ordered = sorted(line, key=lambda value: value.x)
            merged.append(TextCandidate(
                frame=frame,
                x=left,
                y=top,
                width=right - left,
                height=bottom - top,
                text=" ".join(item.text for item in ordered),
                confidence=sum(item.confidence for item in line) / len(line),
            ))
    return merged


def _merge_frame_blocks(lines: list[TextCandidate]) -> list[TextCandidate]:
    """Join vertically adjacent subtitle lines into one per-frame block."""
    by_frame: dict[int, list[TextCandidate]] = {}
    for item in lines:
        by_frame.setdefault(item.frame, []).append(item)

    merged: list[TextCandidate] = []
    for frame, frame_lines in by_frame.items():
        blocks: list[list[TextCandidate]] = []
        for item in sorted(frame_lines, key=lambda value: (value.y, value.x)):
            item_bottom = item.y + item.height
            item_centre_x = item.x + item.width / 2
            for block in blocks:
                left = min(value.x for value in block)
                top = min(value.y for value in block)
                right = max(value.x + value.width for value in block)
                bottom = max(value.y + value.height for value in block)
                block_centre_x = (left + right) / 2
                block_line_height = _percentile(
                    [value.height for value in block], 0.50,
                )
                vertical_gap = max(0.0, item.y - bottom, top - item_bottom)
                combined_height = max(bottom, item_bottom) - min(top, item.y)
                line_height_ratio = min(item.height, block_line_height) / max(
                    item.height, block_line_height,
                )
                if (
                    vertical_gap <= 2.5
                    # Genuine multiline captions normally share a centre and
                    # font size. A moving creator watermark immediately below
                    # the caption is commonly much smaller and horizontally
                    # offset; merging it was the main source of oversized blur.
                    and abs(item_centre_x - block_centre_x) <= 10
                    and line_height_ratio >= 0.55
                    and combined_height <= 20
                    and not _looks_like_creator_watermark(item.text)
                    and not any(_looks_like_creator_watermark(value.text) for value in block)
                ):
                    block.append(item)
                    break
            else:
                blocks.append([item])

        for block in blocks:
            left = min(item.x for item in block)
            top = min(item.y for item in block)
            right = max(item.x + item.width for item in block)
            bottom = max(item.y + item.height for item in block)
            ordered = sorted(block, key=lambda value: (value.y, value.x))
            merged.append(TextCandidate(
                frame=frame,
                x=left,
                y=top,
                width=right - left,
                height=bottom - top,
                text=" ".join(item.text for item in ordered),
                confidence=sum(item.confidence for item in block) / len(block),
            ))
    return merged


def _reject_moving_scene_labels(candidates: list[TextCandidate], sample_count: int) -> list[TextCandidate]:
    """Separate text on moving objects from a stable, changing caption band.

    Reject before joining rows: after a shirt/sign has been merged with a
    changing caption, its static text is hidden inside apparently changing
    observations. Repeated words inside the caption band remain eligible.
    """
    eligible = [item for item in candidates if item.confidence >= MIN_CONFIDENCE
                and _is_meaningful(item.text) and 12 <= item.width <= 95
                and 1 <= item.height <= 20 and 25 <= item.x + item.width / 2 <= 75]
    if not eligible:
        return candidates
    minimum_frames = max(3, min(12, math.ceil(sample_count * 0.12)))
    anchor = max(eligible, key=lambda item: len({other.frame for other in eligible
        if abs(other.y + other.height / 2 - item.y - item.height / 2) <= 2.5}))
    band = [item for item in eligible
            if abs(item.y + item.height / 2 - anchor.y - anchor.height / 2) <= 2.5]
    if (len({item.frame for item in band}) < max(minimum_frames, math.ceil(sample_count * 0.25))
            or len({_normalise_text(item.text) for item in band}) < 3):
        return candidates
    centre = _percentile([item.y + item.height / 2 for item in band], 0.5)
    tolerance = max(2.5, _percentile([item.height for item in band], 0.5) * 0.65)
    labels: dict[str, list[TextCandidate]] = {}
    for item in candidates:
        if item.confidence >= MIN_CONFIDENCE and _is_meaningful(item.text):
            labels.setdefault(_normalise_text(item.text), []).append(item)
    rejected = set()
    for observations in labels.values():
        if len({item.frame for item in observations}) < minimum_frames:
            continue
        centres = [item.y + item.height / 2 for item in observations]
        # Sparse labels can be recognised on only a handful of sampled frames.
        # A 10/90 range drops both extremes in that case and hides real motion
        # of a second clothing/sign row. Keep the 5/95 range, while still
        # requiring repeated observations outside the changing caption band.
        drift = _percentile(centres, 0.95) - _percentile(centres, 0.05)
        height = _percentile([item.height for item in observations], 0.5)
        outside = [item for item in observations if abs(item.y + item.height / 2 - centre) > tolerance]
        if drift > max(3.0, height * 0.75) and len({item.frame for item in outside}) >= minimum_frames:
            rejected.update(id(item) for item in outside)
    return [item for item in candidates if id(item) not in rejected]


def select_subtitle_region(candidates: list[TextCandidate], sample_count: int = SAMPLE_COUNT) -> dict | None:
    """Return a high-confidence normalised subtitle region, or ``None``.

    Coordinates are percentages of the complete source frame. Vertical
    placement is intentionally unrestricted so captions can appear at the
    top, centre, or bottom of a video.
    """
    candidates = _reject_moving_scene_labels(candidates, sample_count)
    # Scene text (books, signs, classroom boards) can sit immediately beside
    # a caption and have the same glyph height. When a repeatedly changing
    # caption band has a strong uppercase convention, do not join title-case
    # scene labels into its multi-line rectangle.
    # Filter before merging: a scene label can overlap a caption's baseline,
    # so filtering an already merged observation is too late.
    meaningful_lines = [line for line in candidates if _is_meaningful(line.text)
                        and 12 <= line.width <= 95 and 25 <= line.x + line.width / 2 <= 75]
    if meaningful_lines:
        anchor = max(meaningful_lines, key=lambda candidate: len({line.frame for line in meaningful_lines
            if abs(line.y + line.height / 2 - candidate.y - candidate.height / 2) <= 2.5}))
        band = [line for line in meaningful_lines
                if abs(line.y + line.height / 2 - anchor.y - anchor.height / 2) <= 8]

        def uppercase_fraction(line):
            letters = [letter for letter in line.text if letter.isalpha()]
            return sum(letter.isupper() for letter in letters) / max(1, len(letters))

        upper = [line for line in band if uppercase_fraction(line) >= 0.8]
        if (len(upper) >= len(band) * 0.8
                and len({line.frame for line in upper}) >= max(3, min(12, math.ceil(sample_count * 0.12)))):
            rejected = {id(line) for line in candidates
                        if abs(line.y + line.height / 2 - anchor.y - anchor.height / 2) <= 8
                        and uppercase_fraction(line) < 0.65}
            candidates = [line for line in candidates if id(line) not in rejected]
    merged_lines = _merge_frame_lines(candidates)
    frame_blocks = _merge_frame_blocks(merged_lines)
    filtered = [
        item for item in frame_blocks
        if (
            item.confidence >= MIN_CONFIDENCE
            and _is_meaningful(item.text)
            # Subtitle lines normally span a useful width around the horizontal
            # centre. Vertical position is not used as a signal: creators may
            # place burned-in captions anywhere in the frame.
            and 12 <= item.width <= 95
            and 1 <= item.height <= 20
            and 25 <= item.x + item.width / 2 <= 75
            and 0 <= item.y
            and item.y + item.height <= 100
        )
    ]
    if not filtered:
        return None

    clusters: list[list[TextCandidate]] = []
    for item in sorted(filtered, key=lambda value: (value.y, value.x, value.frame)):
        centre_x, centre_y = item.x + item.width / 2, item.y + item.height / 2
        for cluster in clusters:
            reference = cluster[0]
            ref_x, ref_y = reference.x + reference.width / 2, reference.y + reference.height / 2
            if abs(centre_x - ref_x) <= 10 and abs(centre_y - ref_y) <= 6:
                cluster.append(item)
                break
        else:
            clusters.append([item])

    # Long videos may contain dialogue only intermittently. Requiring a fixed
    # percentage of every sampled frame would reject valid captions simply
    # because the video also contains quiet shots.
    minimum_frames = max(3, min(12, math.ceil(sample_count * 0.12)))
    viable: list[tuple[tuple[int, float], list[TextCandidate]]] = []
    for cluster in clusters:
        by_frame: dict[int, TextCandidate] = {}
        for item in cluster:
            previous = by_frame.get(item.frame)
            if previous is None or item.confidence > previous.confidence:
                by_frame[item.frame] = item
        values = list(by_frame.values())
        if len(values) < minimum_frames:
            continue
        labels = [_normalise_text(item.text) for item in values]
        # A logo/lower-third tends to be identical in nearly every sample;
        # subtitles naturally change over time.  The precision bias here is
        # intentional: no uncertain region is blurred.
        if len(set(labels)) < 2 or max(labels.count(label) for label in set(labels)) / len(labels) > 0.80:
            continue
        viable.append(((len(values), sum(item.confidence for item in values) / len(values)), values))
    if not viable:
        return None

    _rank, selected = max(viable, key=lambda item: item[0])
    def contained_lines(block: TextCandidate) -> list[TextCandidate]:
        return [
            line
            for line in merged_lines
            if (
                block.frame == line.frame
                and line.x >= block.x - 0.5
                and line.y >= block.y - 0.5
                and line.x + line.width <= block.x + block.width + 0.5
                and line.y + line.height <= block.y + block.height + 0.5
            )
        ]

    # Use one real OCR observation for every coordinate. Combining the width
    # of one cue with the height/position of another can create a rectangle
    # that never existed in the video. A genuine multiline block must retain
    # all of its rows. For one-line captions, reject the low-confidence tail
    # before comparing complete observed areas. This removes occasional padded
    # detector boxes without mistaking a very wide but short overlay for the
    # largest source caption.
    multiline_blocks = [item for item in selected if len(contained_lines(item)) > 1]
    if multiline_blocks:
        largest_block = max(
            multiline_blocks,
            key=lambda item: (
                item.width * item.height,
                item.confidence,
                item.width,
            ),
        )
    else:
        median_confidence = _percentile(
            [item.confidence for item in selected], 0.50,
        )
        confidence_floor = max(MIN_CONFIDENCE, median_confidence - 0.05)
        trustworthy_blocks = [
            item for item in selected
            if item.confidence >= confidence_floor
        ]
        largest_block = max(
            trustworthy_blocks or selected,
            key=lambda item: (
                item.width * item.height,
                item.width,
                item.height,
                item.confidence,
            ),
        )
    left = max(0.0, largest_block.x)
    top = max(0.0, largest_block.y)
    right = min(100.0, largest_block.x + largest_block.width)
    bottom = min(100.0, largest_block.y + largest_block.height)
    selected_lines = contained_lines(largest_block)
    line_height = _percentile(
        [line.height for line in selected_lines] or [item.height for item in selected],
        0.90,
    )
    return {
        "x_percent": round(left, 2),
        "y_percent": round(top, 2),
        "width_percent": round(max(1.0, right - left), 2),
        "height_percent": round(max(1.0, bottom - top), 2),
        # Keep replacement glyph size tied to one original text row. The full
        # region may be two or three rows tall and is only used for removal.
        "line_height_percent": round(max(1.0, line_height), 2),
        "confidence": round(sum(item.confidence for item in selected) / len(selected), 3),
        "samples": len(selected),
    }


@lru_cache(maxsize=1)
def _ocr_engine():
    from haizflow.pipeline.ocr_runtime import SubtitleOCRRuntime

    model_dir = verify_subtitle_ocr_models(Path(MODELS_DIR) / "subtitle-ocr")
    return SubtitleOCRRuntime(model_dir)


def _ocr_candidates(frame_path: Path, frame: int, source_width: int, source_height: int) -> list[TextCandidate]:
    output = _ocr_engine()(str(frame_path))
    boxes = getattr(output, "boxes", None)
    texts = getattr(output, "txts", None)
    scores = getattr(output, "scores", None)
    boxes = [] if boxes is None else boxes
    texts = [] if texts is None else texts
    scores = [] if scores is None else scores
    candidates: list[TextCandidate] = []
    for box, text, score in zip(boxes, texts, scores):
        try:
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
            x, y = min(xs), min(ys)
            width, height = max(xs) - x, max(ys) - y
            candidates.append(TextCandidate(
                frame=frame,
                x=100 * x / source_width,
                y=100 * y / source_height,
                width=100 * width / source_width,
                height=100 * height / source_height,
                text=str(text),
                confidence=float(score),
            ))
        except (TypeError, ValueError, IndexError):
            continue
    return candidates


def _source_state(video_path: str) -> dict[str, int | str]:
    state = os.stat(video_path)
    return {"path": os.path.abspath(video_path), "size": state.st_size, "mtime_ns": state.st_mtime_ns}


def _sample_frames_with_av(video_path: str, frame_dir: str, video_id: str, *, duration: float,
                           ocr_width: int, ocr_height: int, sample_count: int) -> list[Path]:
    """Reuse one demuxer/decoder, seeking from keyframes at the same midpoints.

    Keep only the current decoded frame in memory. Do not skip reference or
    B frames: OCR still receives the first presented frame at each target.
    """
    try:
        import av
    except ImportError as exc:
        raise _SamplingUnavailable("PyAV is not installed in this engine") from exc
    started = time.monotonic()

    def checkpoint():
        check_cancellation(video_id)
        if time.monotonic() - started > OCR_SAMPLE_TIMEOUT_SECONDS:
            raise RuntimeError("Original subtitle frame sampling timed out.")

    checkpoint()
    # PyAV does not consistently forward a stream's display matrix to decoded
    # frames. One small metadata probe is cheaper than 36 decoder launches and
    # keeps phone rotation/reflection on the proven FFmpeg autorotation path.
    command = [_binary("ffprobe"), "-v", "error", "-select_streams", "v:0",
               "-show_entries", "stream_tags=rotate:stream_side_data", "-of", "json", video_path]
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   encoding="utf-8", errors="replace",
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        metadata, error = communicate_process(video_id, process, label="OCR display metadata", timeout_seconds=15)
    except (OSError, RuntimeError) as exc:
        check_cancellation(video_id)
        raise _SamplingUnavailable("Display metadata probe unavailable") from exc
    checkpoint()
    try:
        streams = json.loads(metadata).get("streams", [])
        if process.returncode or not streams:
            raise _SamplingUnavailable(f"Cannot verify video display transform: {error[-200:]}")
        stream_info = streams[0]
        if (float(stream_info.get("tags", {}).get("rotate", 0)) != 0
                or any(item.get("side_data_type") == "Display Matrix"
                       for item in stream_info.get("side_data_list", []))):
            raise _SamplingUnavailable("Display transform requires FFmpeg autorotation")
    except (ValueError, TypeError, AttributeError) as exc:
        raise _SamplingUnavailable("Cannot verify video display transform") from exc
    try:
        with av.open(video_path, timeout=(15, 30)) as container:
            if len(container.streams.video) != 1:
                raise _SamplingUnavailable("Video stream selection requires FFmpeg compatibility")
            stream = container.streams.video[0]
            if not stream.time_base:
                raise _SamplingUnavailable("Video stream has no time base")
            stream.codec_context.thread_count = 2
            stream.codec_context.thread_type = "AUTO"
            jpeg = av.CodecContext.create("mjpeg", "w")
            jpeg.width, jpeg.height = ocr_width, ocr_height
            jpeg.pix_fmt = "yuvj420p"
            jpeg.time_base = Fraction(1, 1)
            jpeg.thread_count = 2
            jpeg.qscale = True
            jpeg.global_quality = 4  # Same QP as the compatibility -q:v 4.
            origin = (float(container.start_time) / av.time_base if container.start_time is not None
                      else float((stream.start_time or 0) * stream.time_base))
            paths = []
            for index in range(sample_count):
                checkpoint()
                target = float(f"{min(duration - .05, (index + .5) * duration / sample_count):.6f}") + origin
                container.seek(int(target / stream.time_base), backward=True, any_frame=False, stream=stream)
                selected = None
                for packet in container.demux(stream):
                    checkpoint()
                    for frame in packet.decode():
                        checkpoint()
                        if frame.pts is None or frame.time_base is None:
                            raise _SamplingUnavailable("Decoded video frame has no presentation time")
                        if float(frame.pts * frame.time_base) + 1e-7 >= target:
                            selected = frame
                            break
                    if selected is not None:
                        break
                if selected is None:
                    # Some containers have an audio tail after their last
                    # picture. Preserve successful samples, not fake repeats.
                    continue
                if (getattr(selected, "rotation", 0)
                        or any(item.type.name == "DISPLAYMATRIX" for item in selected.side_data)):
                    raise _SamplingUnavailable("Display transform requires FFmpeg autorotation")
                checkpoint()
                destination = Path(frame_dir) / f"frame-{index + 1:03d}.jpg"
                scaled = selected.reformat(width=ocr_width, height=ocr_height,
                                           format="yuvj420p", interpolation="BICUBIC", threads=2)
                scaled.pts, scaled.time_base = index, Fraction(1, 1)
                packets = jpeg.encode(scaled)
                if len(packets) != 1:
                    raise _SamplingUnavailable("JPEG encoder did not publish one complete sampled frame")
                destination.write_bytes(bytes(packets[0]))
                paths.append(destination)
                selected = scaled = None
            checkpoint()
            if not paths:
                raise _SamplingUnavailable("Seek decoder did not produce usable video frames")
            return paths
    except (av.error.FFmpegError, OSError, ValueError, TypeError, AttributeError) as exc:
        if isinstance(exc, OSError) and exc.errno in {13, 28, 122}:
            raise
        raise _SamplingUnavailable(str(exc)) from exc


def _sample_frames(video_path: str, frame_dir: str, video_id: str, *, duration: float,
                   source_width: int, source_height: int, ocr_width: int, ocr_height: int,
                   sample_count: int) -> list[Path]:
    """Bounded sampling with one reusable decoder and a cancellable fallback."""
    check_cancellation(video_id)
    if duration >= OCR_SEEK_MIN_DURATION:
        # Private staging prevents a failed native attempt from mixing its
        # partial observations with the compatibility sampler's frames.
        with tempfile.TemporaryDirectory(prefix=".seek-", dir=frame_dir) as staging:
            try:
                paths = _sample_frames_with_av(video_path, staging, video_id, duration=duration,
                    ocr_width=ocr_width, ocr_height=ocr_height, sample_count=sample_count)
            except _SamplingUnavailable as exc:
                check_cancellation(video_id)
                log_to_video(video_id, f"OCR frame sampler: using FFmpeg compatibility path ({exc}).")
            else:
                result = []
                for path in paths:
                    check_cancellation(video_id)
                    target = Path(frame_dir) / path.name
                    os.replace(path, target)
                    result.append(target)
                log_to_video(video_id, f"OCR frame sampler: reused one decoder for {len(result)} frames (2 threads).")
                return result
    seek_samples = duration >= OCR_SEEK_MIN_DURATION and source_width * source_height >= 1280 * 720
    if seek_samples:
        # Midpoints match the uniform coverage of the existing fps sampler.
        # Run serially: parallel 4K decoder contexts would waste RAM/VRAM.
        commands = [
            ["ffmpeg", "-y", "-loglevel", "error", "-ss",
             f"{min(duration - .05, (index + .5) * duration / sample_count):.6f}",
             "-threads", "2", "-i", video_path, "-an", "-vf", f"scale={ocr_width}:{ocr_height}",
             "-q:v", "4", "-frames:v", "1", str(Path(frame_dir) / f"frame-{index + 1:03d}.jpg")]
            for index in range(sample_count)
        ]
    else:
        commands = [[
            "ffmpeg", "-y", "-loglevel", "error", "-i", video_path, "-an", "-vf",
            f"fps={sample_count / duration:.8f},scale={ocr_width}:{ocr_height}", "-q:v", "4",
            "-frames:v", str(sample_count), str(Path(frame_dir) / "frame-%03d.jpg"),
        ]]
    for command in commands:
        check_cancellation(video_id)
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _stdout, stderr = communicate_process(video_id, process, label="Original subtitle scan",
                                             timeout_seconds=OCR_SAMPLE_TIMEOUT_SECONDS)
        check_cancellation(video_id)
        if process.returncode != 0:
            raise RuntimeError(f"Unable to sample frames for original subtitle detection: {stderr[-500:]}")
        # Container duration can exceed video duration (e.g. a longer audio
        # tail). Like the old fps sampler, retain available frames instead of
        # failing an otherwise valid video on an empty near-EOF seek.
    return sorted(Path(frame_dir).glob("frame-*.jpg"))


def detect_original_subtitle_region(
    video_path: str,
    temp_dir: str,
    video_id: str,
    progress_callback: Callable[[int, int], None] | None = None,
    *,
    source_observation: str = "",
) -> dict | None:
    """Sample the full frame and return a region suitable for final rendering.

    Detection is cached per source file inside the project workspace.  This
    function runs in the pipeline worker, never on Qt's GUI thread.
    """
    cache_path = Path(temp_dir) / "original_subtitle_region.json"
    source_state = _source_state(video_path)
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if (cached.get("version") == DETECTOR_CACHE_VERSION and cached.get("source") == source_state
                and (not source_observation or cached.get("source_observation") == source_observation)):
            return cached.get("region")
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass

    duration = get_video_duration(video_path)
    source_width, source_height = get_video_dimensions(video_path)
    if duration <= 0 or source_width <= 0 or source_height <= 0:
        raise RuntimeError("Unable to inspect the source video for original subtitles.")
    Path(temp_dir).mkdir(parents=True, exist_ok=True)
    sample_count = SAMPLE_COUNT
    # RapidOCR normalises its detector input internally, but decoding and
    # preprocessing full-resolution portrait frames still doubles the scan
    # time on common 1080x1920 inputs. Preserve aspect ratio and never upscale.
    ocr_width = min(source_width, OCR_FRAME_MAX_WIDTH)
    ocr_height = max(2, round(source_height * ocr_width / source_width))
    ocr_height -= ocr_height % 2
    scan_started = time.monotonic()
    log_to_video(video_id, f"Scanning {sample_count} frames for original subtitles.")
    if progress_callback:
        progress_callback(0, sample_count)
    with tempfile.TemporaryDirectory(prefix="subtitle-ocr-", dir=temp_dir) as frame_dir:
        frame_paths = _sample_frames(video_path, frame_dir, video_id, duration=duration,
            source_width=source_width, source_height=source_height, ocr_width=ocr_width, ocr_height=ocr_height,
            sample_count=sample_count)
        candidates: list[TextCandidate] = []
        frame_results: dict[bytes, list[TextCandidate]] = {}
        reused_frames = 0
        if not frame_paths:
            raise RuntimeError("Original subtitle scan did not produce any video frames.")
        update_interval = max(1, len(frame_paths) // 20)
        runtime_detail = ""
        for index, frame_path in enumerate(frame_paths, 1):
            check_cancellation(video_id)
            with frame_path.open("rb") as stream:
                fingerprint = hashlib.file_digest(stream, "sha256").digest()
            if fingerprint in frame_results:
                # Keep the temporal evidence at every sample index. Only
                # identical image bytes share inference, never similar frames
                # that might differ by one subtitle character.
                candidates.extend(replace(item, frame=index) for item in frame_results[fingerprint])
                reused_frames += 1
            else:
                observed = _ocr_candidates(frame_path, index, ocr_width, ocr_height)
                frame_results[fingerprint] = observed
                candidates.extend(observed)
            # Do not initialise a runtime just for status (or on a cache hit).
            detail = getattr(_ocr_engine(), "detail", "") if _ocr_engine.cache_info().currsize else ""
            if detail and detail != runtime_detail:
                runtime_detail = detail
                log_to_video(video_id, detail)
            if progress_callback and (index == len(frame_paths) or index % update_interval == 0):
                progress_callback(index, len(frame_paths))
        if reused_frames:
            log_to_video(video_id, f"Reused OCR inference for {reused_frames} byte-identical sampled frames.")
    check_cancellation(video_id)
    region = select_subtitle_region(candidates, sample_count)
    check_cancellation(video_id)
    if _source_state(video_path) != source_state:
        raise RuntimeError("Source video changed during original subtitle detection.")
    payload = {"version": DETECTOR_CACHE_VERSION, "source": source_state, "region": region}
    if source_observation:
        payload["source_observation"] = source_observation
    atomic_json(cache_path, payload)
    elapsed = time.monotonic() - scan_started
    if region:
        log_to_video(
            video_id,
            f"Detected a high-confidence burned-in subtitle region in {elapsed:.1f}s.",
        )
    else:
        log_to_video(
            video_id,
            f"No reliable burned-in subtitle region was found after {elapsed:.1f}s; "
            "source subtitles were left unchanged.",
        )
    return region
