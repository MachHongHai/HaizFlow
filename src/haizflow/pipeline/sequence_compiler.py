from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
import time
from threading import Event, Thread
from datetime import timedelta
from pathlib import Path

import srt

from haizflow.core import title_entrance
from haizflow.pipeline.process_registry import check_cancellation, communicate_process
from haizflow.pipeline.render import _font_path_details, font_file_fingerprint, _ffmpeg_progress_fraction
from haizflow.pipeline.text_overlay_sprite import render_text_overlay_sprite
from haizflow.schemas.editor import EditorClip, EditorDocument, EditorTextStyle
from haizflow.schemas.video import SubtitleStyle
from haizflow.services import editor_documents
from haizflow.utils.ffmpeg import (
    _binary, ffmpeg_filtergraph_args, get_media_stream_types, get_video_dimensions, get_video_duration,
)


def document_signature_payload(document: EditorDocument | None) -> dict:
    return document.model_dump(exclude={"sequence": {"main_source_clips"}}) if document else {}


def _run(command: list[str], *, cwd: str, process_id: str, label: str,
         progress_callback=None, duration: float = 0) -> None:
    check_cancellation(process_id)
    progress_path = None
    stop = Event()
    monitor = None
    if progress_callback and duration > 0:
        descriptor, path = tempfile.mkstemp(prefix=".sequence-progress-", suffix=".txt", dir=cwd)
        os.close(descriptor)
        progress_path = Path(path)
        command = [command[0], "-progress", str(progress_path), "-stats_period", "0.5", "-nostats", *command[1:]]

        def watch():
            last = -1.0
            while not stop.wait(0.3):
                try:
                    fraction = _ffmpeg_progress_fraction(progress_path.read_text(encoding="utf-8"), duration)
                except (OSError, UnicodeError):
                    continue
                if fraction is not None and fraction > last:
                    last = fraction
                    progress_callback(fraction)

        monitor = Thread(target=watch, name="sequence-progress", daemon=True)
        monitor.start()
    try:
        with ffmpeg_filtergraph_args(command, cwd) as args:
            process = subprocess.Popen(
                args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            _stdout, stderr = communicate_process(process_id, process, label=label)
        check_cancellation(process_id)
        if process.returncode != 0:
            raise RuntimeError(f"{label} failed: {stderr[-1200:]}")
        if progress_callback:
            progress_callback(1.0)
    finally:
        stop.set()
        if monitor:
            monitor.join(timeout=1)
        if progress_path:
            progress_path.unlink(missing_ok=True)


def _copy_video(input_path, output_path, process_id, progress_callback=None):
    if Path(input_path).resolve() == Path(output_path).resolve() or (
            Path(output_path).exists() and os.path.samefile(input_path, output_path)):
        raise shutil.SameFileError("Cannot copy a video onto itself.")
    size = Path(input_path).stat().st_size
    done = 0
    reported = 0.0
    with open(input_path, "rb") as source, open(output_path, "wb") as target:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
            check_cancellation(process_id)
            target.write(chunk)
            done += len(chunk)
            now = time.monotonic()
            if progress_callback and (done == size or now - reported >= 0.15):
                progress_callback(done / max(1, size))
                reported = now
    shutil.copystat(input_path, output_path)


def _run_video_encode(inputs: list[str], output_args: list[str], *, quality: int,
                      process_id: str, progress_callback=None, dimensions=None, **kwargs) -> None:
    """Use the same verified encoder selection as the main render pass."""
    from haizflow.utils.ffmpeg import mark_video_encoder_failed, preferred_export_encoder

    check_cancellation(process_id)
    encoder, options = preferred_export_encoder(quality, dimensions=dimensions, duration=kwargs.get("duration", 0))
    highest = 0.0

    def report(fraction):
        nonlocal highest
        highest = max(highest, fraction)
        if progress_callback:
            progress_callback(highest)

    def encode(name, arguments):
        _run([*inputs, "-c:v", name, *arguments, *output_args],
             process_id=process_id, progress_callback=report if progress_callback else None, **kwargs)

    try:
        encode(encoder, options)
    except RuntimeError:
        # A cancellation is never a reason to start another encoder.
        check_cancellation(process_id)
        if encoder == "libx264":
            raise
        mark_video_encoder_failed(encoder)
        encode("libx264", ["-preset", "veryfast", "-crf", str(quality)])


def has_source_edits(document: EditorDocument | None) -> bool:
    if not document or len(document.sequence.edit_decisions) != 1:
        return bool(document and document.sequence.edit_decisions)
    decision = document.sequence.edit_decisions[0]
    return not (
        decision.sequence_start_ms == 0
        and decision.source_start_ms == 0
        and abs(decision.source_end_ms - document.sequence.duration_ms) <= 1
    )


def map_source_intervals(
    document: EditorDocument | None,
    intervals: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    if not document or not has_source_edits(document):
        return intervals
    mapped: list[tuple[float, float]] = []
    for decision in document.sequence.edit_decisions:
        source_start = decision.source_start_ms / 1000
        source_end = decision.source_end_ms / 1000
        sequence_start = decision.sequence_start_ms / 1000
        for start, end in intervals:
            overlap_start = max(source_start, float(start))
            overlap_end = min(source_end, float(end))
            if overlap_end <= overlap_start:
                continue
            mapped.append(
                (
                    sequence_start + overlap_start - source_start,
                    sequence_start + overlap_end - source_start,
                )
            )
    return mapped


def _source_ranges_with_gaps(decisions):
    """Keep sequence placement instead of accidentally ripple-concatenating."""
    cursor_ms = 0
    for index, decision in enumerate(decisions):
        duration_ms = decision.source_end_ms - decision.source_start_ms
        if duration_ms <= 0:
            continue
        if decision.sequence_start_ms < cursor_ms:
            raise ValueError("Overlapping source ranges in editor sequence")
        yield (index, decision.source_start_ms / 1000, decision.source_end_ms / 1000,
               (decision.sequence_start_ms - cursor_ms) / 1000)
        cursor_ms = decision.sequence_start_ms + duration_ms


def materialize_source_sequence(
    video_path: str,
    audio_path: str,
    document: EditorDocument | None,
    output_directory: str | Path,
    process_id: str,
) -> tuple[str, str]:
    """Create one video/audio pair following the source edit decision list."""
    if not has_source_edits(document):
        return video_path, audio_path
    decisions = sorted(document.sequence.edit_decisions, key=lambda item: item.sequence_start_ms)
    if not decisions:
        raise RuntimeError("The editor sequence has no source ranges to export.")
    output_dir = Path(output_directory)
    output_dir.mkdir(parents=True, exist_ok=True)
    edited_video = output_dir / "sequence-source.mp4"
    edited_audio = output_dir / "sequence-audio.wav"
    filters: list[str] = []
    concat_inputs: list[str] = []
    for index, start, end, gap in _source_ranges_with_gaps(decisions):
        video_gap = f",tpad=start_mode=add:start_duration={gap:.6f}" if gap else ""
        audio_gap = f",adelay=delays={gap * 1000:.3f}:all=1" if gap else ""
        filters.append(
            f"[0:v]trim=start={start:.6f}:end={end:.6f},setpts=PTS-STARTPTS{video_gap}[v{index}]"
        )
        filters.append(
            f"[1:a]atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS{audio_gap}[a{index}]"
        )
        concat_inputs.append(f"[v{index}][a{index}]")
    if not concat_inputs:
        raise RuntimeError("The editor sequence contains only empty source ranges.")
    filters.append(
        f"{''.join(concat_inputs)}concat=n={len(concat_inputs)}:v=1:a=1[sequence_v][sequence_a]"
    )
    source_end_ms = max(
        decision.sequence_start_ms + decision.source_end_ms - decision.source_start_ms
        for decision in decisions
    )
    tail_seconds = max(0, document.sequence.duration_ms - source_end_ms) / 1000
    video_label = "[sequence_v]"
    audio_label = "[sequence_a]"
    if tail_seconds > 0:
        filters.append(
            f"[sequence_v]tpad=stop_mode=clone:stop_duration={tail_seconds:.6f}[padded_v]"
        )
        filters.append(
            f"[sequence_a]apad=whole_dur={document.sequence.duration_ms / 1000:.6f}"
            f",atrim=duration={document.sequence.duration_ms / 1000:.6f}[padded_a]"
        )
        video_label = "[padded_v]"
        audio_label = "[padded_a]"
    command = [
        _binary("ffmpeg"),
        "-y",
        "-i",
        os.path.abspath(video_path),
        "-i",
        os.path.abspath(audio_path),
        "-filter_complex",
        ";".join(filters),
        "-map",
        video_label,
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        str(edited_video),
        "-map",
        audio_label,
        "-vn",
        "-c:a",
        "pcm_s16le",
        str(edited_audio),
    ]
    _run(command, cwd=str(output_dir), process_id=process_id, label="Editor source sequence")
    return str(edited_video), str(edited_audio)


def materialize_source_audio(audio_path, document, output_directory, process_id):
    """Edit the source bed without encoding an unused intermediate picture."""
    if not audio_path or not has_source_edits(document):
        return audio_path
    decisions = sorted(document.sequence.edit_decisions, key=lambda item: item.sequence_start_ms)
    filters, inputs = [], []
    for index, start, end, gap in _source_ranges_with_gaps(decisions):
        delay = f",adelay=delays={gap * 1000:.3f}:all=1" if gap else ""
        filters.append(f"[0:a]atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS{delay}[a{index}]")
        inputs.append(f"[a{index}]")
    if not inputs:
        raise RuntimeError("The editor sequence contains only empty source ranges.")
    duration = document.sequence.duration_ms / 1000
    filters.append(f"{''.join(inputs)}concat=n={len(inputs)}:v=0:a=1,apad=whole_dur={duration:.6f},atrim=duration={duration:.6f}[audio]")
    output = Path(output_directory) / "sequence-audio.wav"
    _run([_binary("ffmpeg"), "-y", "-i", os.path.abspath(audio_path),
          "-filter_complex", ";".join(filters), "-map", "[audio]", "-vn",
          "-c:a", "pcm_s16le", str(output)], cwd=str(output.parent),
         process_id=process_id, label="Editor source audio")
    return str(output)


def source_video_filter(document: EditorDocument | None) -> tuple[str, str]:
    """Compile source edits into a graph that can precede the final encoder."""
    if not has_source_edits(document):
        return "", "[0:v]"
    decisions = sorted(document.sequence.edit_decisions, key=lambda item: item.sequence_start_ms)
    filters = []
    inputs = []
    for index, start, end, gap in _source_ranges_with_gaps(decisions):
        video_gap = f",tpad=start_mode=add:start_duration={gap:.6f}" if gap else ""
        filters.append(f"[0:v]trim=start={start:.6f}:end={end:.6f},setpts=PTS-STARTPTS{video_gap}[v{index}]")
        inputs.append(f"[v{index}]")
    if not inputs:
        raise RuntimeError("The editor sequence contains only empty source ranges.")
    filters.append(f"{''.join(inputs)}concat=n={len(inputs)}:v=1:a=0[sequence_v]")
    source_end_ms = max(item.sequence_start_ms + item.source_end_ms - item.source_start_ms for item in decisions)
    tail_seconds = max(0, document.sequence.duration_ms - source_end_ms) / 1000
    label = "[sequence_v]"
    if tail_seconds > 0:
        filters.append(f"[sequence_v]tpad=stop_mode=clone:stop_duration={tail_seconds:.6f}[padded_v]")
        label = "[padded_v]"
    return ";".join(filters), label


def materialize_source_video(
    video_path: str,
    document: EditorDocument | None,
    output_directory: str | Path,
    process_id: str,
    *, progress_callback=None,
) -> str:
    """Materialize only the source picture edit map.

    The audio mix is composed in sequence time after the source bed has been
    edited.  Re-trimming that finished mix with source timestamps would move
    voice and music twice, so export uses this video-only compiler.
    """
    if not has_source_edits(document):
        return video_path
    output_dir = Path(output_directory)
    output_dir.mkdir(parents=True, exist_ok=True)
    edited_video = output_dir / "sequence-source.mp4"
    graph, video_label = source_video_filter(document)
    encode_inputs = [
        _binary("ffmpeg"),
        "-y",
        "-i",
        os.path.abspath(video_path),
        "-filter_complex",
        graph,
        "-map",
        video_label,
        "-an",
    ]
    output_args = [
        "-pix_fmt",
        "yuv420p",
        str(edited_video),
    ]
    _run_video_encode(encode_inputs, output_args, quality=18,
         cwd=str(output_dir), process_id=process_id, label="Editor source video",
         progress_callback=progress_callback, duration=document.sequence.duration_ms / 1000)
    return str(edited_video)


def write_subtitles(document: EditorDocument | None, destination: str | Path) -> bool:
    if not document:
        return False
    visible = {
        track.track_id
        for track in document.tracks
        if track.visible and track.kind == "subtitle"
    }
    clips = sorted(
        (
            clip
            for clip in document.clips
            if clip.track_id in visible and clip.kind == "subtitle" and clip.enabled and clip.name
        ),
        key=lambda item: (item.start_ms, item.clip_id),
    )
    if not clips:
        return False
    from haizflow.pipeline.speech_timing import voiced_subtitle_segments

    voice_track = next((track for track in document.tracks if track.track_id == "voice"), None)
    voice_audible = bool(voice_track and voice_track.visible and not voice_track.muted)
    voices = {clip.segment_id: clip for clip in document.clips
              if clip.track_id == "voice" and clip.enabled and not clip.muted}
    assets = {asset.asset_id: asset.path for asset in document.assets}
    paths = []
    for clip in clips:
        voice = voices.get(clip.segment_id)
        compatible = bool(voice and " ".join(voice.name.split()) == " ".join(clip.name.split()))
        paths.append(assets.get(voice.asset_id, "") if voice_audible and compatible else "")
    segments = voiced_subtitle_segments([
        {"start": clip.start_ms / 1000, "end": (clip.start_ms + clip.duration_ms) / 1000, "text": clip.name}
        for clip in clips
    ], paths)
    subtitles = [
        srt.Subtitle(
            index=index,
            start=timedelta(seconds=segment["start"]),
            end=timedelta(seconds=segment["end"]),
            content=segment["text"],
        )
        for index, segment in enumerate(segments, start=1)
    ]
    Path(destination).write_text(srt.compose(subtitles), encoding="utf-8")
    return True


def resolved_subtitle_style(document: EditorDocument | None, fallback: SubtitleStyle) -> SubtitleStyle:
    if not document:
        return fallback
    style = next(
        (item for item in document.styles if item.style_id == document.default_subtitle_style_id),
        None,
    )
    if style is None:
        return fallback
    payload = fallback.model_dump()
    payload.update(
        font_family=style.font_family,
        font_size=round(style.font_size),
        text_color=style.text_color,
        karaoke_color=style.karaoke_color,
        outline_color=style.outline_color,
        outline=round(style.outline_width),
        bold=style.font_weight >= 600,
        italic=style.italic,
        uppercase=style.uppercase,
        shadow=round(max(abs(style.shadow_offset_x), abs(style.shadow_offset_y))),
        letter_spacing=style.letter_spacing,
        alignment=style.alignment,
        position_x_percent=round(style.position_x_percent),
        position_y_percent=round(style.position_y_percent),
        box_width_percent=round(style.max_width_percent),
        box_height_percent=round(style.box_height_percent),
    )
    return SubtitleStyle(**payload)


def subtitle_style_overrides(document: EditorDocument | None) -> dict[int, dict]:
    """Resolve the exact style for every exported subtitle cue."""
    if not document:
        return {}
    visible = {
        track.track_id
        for track in document.tracks
        if track.visible and track.kind == "subtitle"
    }
    clips = sorted(
        (
            clip for clip in document.clips
            if clip.track_id in visible and clip.kind == "subtitle" and clip.enabled and clip.name
        ),
        key=lambda item: (item.start_ms, item.clip_id),
    )
    return {
        index: editor_documents.resolved_text_style(document, clip).model_dump()
        for index, clip in enumerate(clips, start=1)
    }


def _number(value: float) -> str:
    if math.isclose(value, round(value), abs_tol=1e-9):
        return str(round(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _escape_expression(value: str) -> str:
    return value.replace(",", r"\,")


def keyframe_expression(clip: EditorClip, property_name: str, default: float, *, clock: str = "t") -> str:
    frames = sorted(
        (frame for frame in clip.keyframes if frame.property_name == property_name),
        key=lambda item: item.time_ms,
    )
    if not frames:
        return _number(float(default))
    if all(frame.value == frames[0].value for frame in frames):
        return _number(float(frames[0].value))
    absolute = [((clip.start_ms + frame.time_ms) / 1000, frame) for frame in frames]
    expression = _number(float(absolute[-1][1].value))
    for index in range(len(absolute) - 2, -1, -1):
        left_time, left = absolute[index]
        right_time, right = absolute[index + 1]
        span = max(0.001, right_time - left_time)
        progress = f"(({clock}-{_number(left_time)})/{_number(span)})"
        if right.interpolation == "ease_in":
            eased = f"({progress}*{progress})"
        elif right.interpolation == "ease_out":
            eased = f"(1-(1-{progress})*(1-{progress}))"
        elif right.interpolation == "ease_in_out":
            eased = (
                f"if(lt({progress},0.5),2*{progress}*{progress},"
                f"1-pow(-2*{progress}+2,2)/2)"
            )
        else:
            eased = progress
        interpolated = (
            f"({_number(float(left.value))}+"
            f"({_number(float(right.value) - float(left.value))})*{eased})"
        )
        expression = f"if(lt({clock},{_number(right_time)}),{interpolated},{expression})"
    first_time, first = absolute[0]
    expression = f"if(lt({clock},{_number(first_time)}),{_number(float(first.value))},{expression})"
    return _escape_expression(expression)


def _manual_visual_filters(clip, base_width, stage, scale, scale_y, rotation, opacity, effect_gain=""):
    chain = ["format=rgba"]
    # Keep the final rescale last: a converter inserted after a fixed-format
    # filter such as colorchannelmixer could otherwise freeze its output size.
    resize = ""
    if base_width is None:
        # Titles keep the sprite's native dimensions. Rotate the original
        # sprite first so the output bounds don't depend on animated scale.
        if rotation != "0":
            chain.append(f"rotate='{rotation}*PI/180':ow='ceil(hypot(iw,ih)/2)*2':oh=ow:c=none")
        if scale != "100" or scale_y != "100":
            resize = (f"scale=w='max(1,iw*({scale})/100)':"
                      f"h='max(1,ih*({scale_y})/100)':eval=frame")
    elif rotation != "0":
        # Keep rotate's input and output geometry fixed. Rescale the square
        # afterwards, so the axis of rotation doesn't jump as the size changes.
        keyed_scale = [frame.value for frame in clip.keyframes if frame.property_name == "scale"]
        peak_x = max(1.0, max(keyed_scale, default=clip.transform.scale_x_percent))
        peak_y = peak_x if clip.transform.lock_aspect_ratio else clip.transform.scale_y_percent
        width = _number(base_width * peak_x / 100)
        height = _number(base_width * peak_y / 100)
        chain += [
            f"scale=w='max(1,{width})':h='max(1,ih*{height}/iw)'",
            f"rotate='{rotation}*PI/180':ow='ceil(hypot(iw,ih)/2)*2':oh=ow:c=none",
        ]
        if scale != _number(peak_x) or scale_y != _number(peak_y):
            resize = (f"scale=w='max(1,iw*({scale})/{_number(peak_x)})':"
                      f"h='max(1,ih*({scale_y})/{_number(peak_y)})':eval=frame")
    else:
        width = _number(base_width)
        resize = (f"scale=w='max(1,{width}*({scale})/100)':"
                  f"h='max(1,ih*{width}/iw*({scale_y})/100)':eval=frame")
    gain = keyframe_expression(clip, "opacity", clip.transform.opacity_percent, clock="T")
    if effect_gain:
        gain = f"({gain})*{_escape_expression(effect_gain)}"
    if "T" in gain:
        # sendcmd evaluates one gain per frame; the mixer retains the source's
        # alpha channel and avoids a per-pixel expression for the fade.
        name = f"colorchannelmixer@layer_alpha_{stage}"
        gain = gain.replace("\\,", "\\\\,")
        chain += [f"sendcmd=c='0 [expr] {name} aa ({gain})/100'", name]
    elif opacity != "100":
        chain.append(f"colorchannelmixer=aa='{opacity}/100'")
    if resize:
        chain.append(resize)
    return ",".join(chain)


def _style_for_clip(document: EditorDocument, clip: EditorClip) -> EditorTextStyle:
    style = next((item for item in document.styles if item.style_id == clip.style_id), None)
    if style is None:
        style = EditorTextStyle(style_id="overlay-fallback", target_type="text_overlay")
    if not clip.style_override:
        return style
    payload = style.model_dump()
    payload.update(clip.style_override)
    return EditorTextStyle.model_validate(payload)


def _active_overlays(document: EditorDocument | None) -> list[EditorClip]:
    from haizflow.services.manual_images import ordered_overlays

    return ordered_overlays(document)


def export_preflight(
    document: EditorDocument | None,
    source_path: str,
    output_directory: str | Path,
) -> dict:
    """Validate editor resources before a potentially long export starts.

    Missing source/overlay media and insufficient temporary space are fatal.
    Stale voice and font substitutions remain warnings because Manual export
    intentionally permits the user to publish the current partial state.
    """
    issues: list[dict[str, str]] = []
    if document is None:
        issues.append({
            "severity": "error",
            "code": "missing_document",
            "title": "Không đọc được tài liệu chỉnh sửa",
            "detail": "Hãy đóng và mở lại dự án trước khi xuất.",
        })
        return {
            "canExport": False,
            "issues": issues,
            "requiredBytes": 0,
            "availableBytes": 0,
        }

    visible_tracks = {track.track_id for track in document.tracks if track.visible}
    source = Path(str(source_path or ""))
    if not source.is_file() or source.stat().st_size <= 0:
        issues.append({
            "severity": "error",
            "code": "missing_source",
            "title": "Không tìm thấy video nguồn",
            "detail": "Chọn lại video nguồn trước khi xuất.",
        })
    missing_media: list[str] = []
    media_paths: set[Path] = set()
    for clip in document.clips:
        if not clip.enabled or clip.track_id not in visible_tracks:
            continue
        if clip.kind not in {"image", "video", "audio"} or not clip.asset_id:
            continue
        asset = editor_documents.asset_by_id(document, clip.asset_id)
        path = Path(asset.path) if asset and asset.path else None
        if path is None or not path.is_file() or path.stat().st_size <= 0:
            missing_media.append(clip.name or (asset.name if asset else clip.clip_id))
        else:
            media_paths.add(path)
    if missing_media:
        names = ", ".join(dict.fromkeys(missing_media))
        issues.append({
            "severity": "error",
            "code": "missing_media",
            "title": "Thiếu tệp trong timeline",
            "detail": names,
        })

    used_styles: dict[str, EditorTextStyle] = {}
    for clip in document.clips:
        if not clip.enabled or clip.track_id not in visible_tracks:
            continue
        if clip.kind in {"subtitle", "text"}:
            style = editor_documents.resolved_text_style(document, clip)
            used_styles[style.style_id + ":" + style.font_family] = style
    for style in used_styles.values():
        bold = style.font_weight >= 600
        path, exact = _font_path_details(style.font_family, bold, style.italic)
        if not exact:
            issues.append({
                "severity": "warning",
                "code": "missing_font",
                "title": f"Không tìm thấy font {style.font_family}",
                "detail": "HaizFlow sẽ dùng font dự phòng. Chọn font khác để giữ đúng bố cục.",
            })
            continue
        if style.font_fingerprint:
            current = font_file_fingerprint(style.font_family, bold, style.italic)
            if current and current != style.font_fingerprint:
                issues.append({
                    "severity": "warning",
                    "code": "changed_font",
                    "title": f"Font {style.font_family} đã thay đổi",
                    "detail": f"Tệp font hiện tại khác bản đã dùng khi lưu style ({path.name}).",
                })

    voice_track_visible = any(
        track.track_id == "voice" and track.visible and not track.muted
        for track in document.tracks
    )
    stale_voice = [
        clip for clip in document.clips
        if voice_track_visible
        and clip.track_id == "voice"
        and (not clip.enabled or str(clip.metadata.get("state") or "") in {"stale", "error"})
    ]
    if stale_voice:
        issues.append({
            "severity": "warning",
            "code": "stale_voice",
            "title": f"{len(stale_voice)} đoạn giọng đọc chưa khớp",
            "detail": "Video vẫn có thể xuất; các đoạn này sẽ không dùng giọng đọc cũ.",
        })

    source_bytes = source.stat().st_size if source.is_file() else 0
    media_bytes = sum(path.stat().st_size for path in media_paths)
    # The source edit and final overlay passes can coexist temporarily. Keep
    # a fixed floor for FFmpeg muxing overhead and short high-bitrate videos.
    required_bytes = max(512 * 1024**2, source_bytes * 3 + media_bytes)
    output_root = Path(output_directory or source.parent or ".")
    output_root.mkdir(parents=True, exist_ok=True)
    available_bytes = shutil.disk_usage(output_root).free
    if available_bytes < required_bytes:
        issues.append({
            "severity": "error",
            "code": "disk_space",
            "title": "Không đủ dung lượng để xuất",
            "detail": "Giải phóng dung lượng trên ổ lưu đầu ra rồi thử lại.",
        })

    return {
        "canExport": not any(item["severity"] == "error" for item in issues),
        "issues": issues,
        "requiredBytes": int(required_bytes),
        "availableBytes": int(available_bytes),
    }


def apply_overlays(
    input_path: str,
    output_path: str,
    document: EditorDocument | None,
    process_id: str,
    *,
    encoding_quality: int = 20,
    progress_callback=None,
    timeline_offset_seconds: float | None = None,
    passthrough: bool = False,
    export_preset: str | None = None,
    output_speed: float = 1.0,
    overlay_canvas: tuple[int, int] | None = None,
    _return_graph: bool = False,
    _window_duration: float | None = None,
    _visual_stages=(),
    _stack_order=(),
) -> str | dict | None:
    """Return the composed path; opt-in passthrough leaves the input untouched.

    Private staging producers can honor the returned path and rename their
    own work file, avoiding an unnecessary full-video copy. Other callers
    retain the original contract of materializing output_path.
    """
    check_cancellation(process_id)
    overlays = _active_overlays(document)
    if not overlays:
        if _return_graph:
            return None
        if export_preset is not None:
            return finish_export_resolution(input_path, output_path, export_preset, process_id,
                passthrough=passthrough, output_speed=output_speed, progress_callback=progress_callback)
        if passthrough:
            if progress_callback:
                progress_callback(1.0)
            return input_path
        if os.path.abspath(input_path) != os.path.abspath(output_path):
            _copy_video(input_path, output_path, process_id, progress_callback)
        return output_path

    inputs = [_binary("ffmpeg"), "-y", "-i", os.path.abspath(input_path)]
    window_duration = _window_duration
    if window_duration is None and timeline_offset_seconds is not None:
        window_duration = get_video_duration(input_path)
    timeline_offset_seconds = float(timeline_offset_seconds or 0)
    if window_duration is not None:
        overlays = [clip for clip in overlays if clip.start_ms / 1000 < timeline_offset_seconds + window_duration
                    and (clip.start_ms + clip.duration_ms) / 1000 > timeline_offset_seconds]
    media_indices: dict[str, int] = {}
    media_with_audio: set[str] = set()
    source_asset = editor_documents.asset_by_id(document, document.sequence.source_asset_id)
    reference_width = max(1, int(source_asset.width if source_asset else 0) or 1920)
    reference_height = max(1, int(source_asset.height if source_asset else 0) or 1080)
    title_canvas = overlay_canvas
    from haizflow.services.manual_images import is_visual_clip
    for clip in overlays:
        asset = editor_documents.asset_by_id(document, clip.asset_id)
        index = len(media_indices) + 1
        if clip.kind == "text":
            style = _style_for_clip(document, clip)
            dimensions = (reference_width, reference_height)
            if title_entrance.is_title(clip):
                from haizflow.services.manual_titles import canvas_style

                if title_canvas is None:
                    title_canvas = get_video_dimensions(input_path)
                dimensions = title_canvas
                style = canvas_style(style, *dimensions)
            design = str(clip.metadata.get("title_preset") or "") if title_entrance.is_title(clip) else ""
            sprite = render_text_overlay_sprite(clip.name, style, *dimensions, design)
            media_indices[clip.clip_id] = index
            inputs.extend(["-loop", "1", *(["-framerate", "60"] if title_entrance.windows(clip) else []),
                           "-i", os.path.abspath(sprite["path"])])
            continue
        if clip.kind not in {"image", "video"} or asset is None or not os.path.isfile(asset.path):
            continue
        media_indices[clip.clip_id] = index
        if clip.kind == "video" and not is_visual_clip(clip) and "audio" in get_media_stream_types(asset.path):
            media_with_audio.add(clip.clip_id)
        if clip.kind == "image":
            inputs.extend(["-loop", "1", *(["-framerate", "60"] if title_entrance.windows(clip) else []),
                           "-i", os.path.abspath(asset.path)])
        else:
            if clip.loop:
                inputs.extend(["-stream_loop", "-1"])
            if window_duration is not None:
                skip = clip.source_in_ms / 1000 + max(0.0, timeline_offset_seconds - clip.start_ms / 1000)
                inputs.extend(["-ss", str(skip), "-t", str(window_duration)])
            inputs.extend(["-i", os.path.abspath(asset.path)])

    filters: list[str] = [f"[0:v]setpts=PTS-STARTPTS+{timeline_offset_seconds:.6f}/TB[base0]"]
    base = "base0"
    stage = 0
    overlay_audio_labels: list[str] = []

    rank = {track_id: index for index, track_id in enumerate(_stack_order)}
    remaining_stages = list(_visual_stages)

    def composite_before(track_id=None):
        nonlocal base
        while remaining_stages and (track_id is None
                or rank[remaining_stages[0][0]] <= rank.get(track_id, len(rank))):
            name, compose = remaining_stages.pop(0)
            label = f"layer_{name}_out"
            filters.append(compose(base, label))
            base = label

    for clip in overlays:
        composite_before(clip.track_id)
        start = clip.start_ms / 1000
        end = (clip.start_ms + clip.duration_ms) / 1000
        manual_visual = is_visual_clip(clip)
        enable = (f"gte(t,{start:.6f})*lt(t,{end:.6f})" if title_entrance.is_title(clip) or manual_visual
                  else f"between(t,{start:.6f},{end:.6f})")
        x_percent = keyframe_expression(clip, "position_x", clip.transform.position_x_percent)
        y_percent = keyframe_expression(clip, "position_y", clip.transform.position_y_percent)
        phases = title_entrance.windows(clip)
        gains = []
        for effect, phase_start, duration_ms, ending in phases:
            progress = title_entrance.ffmpeg_progress("T", phase_start, duration_ms)
            alpha = f"(1-{progress})" if ending else progress
            gains.append(f"{alpha}*{alpha}*(3-2*{alpha})")
            progress = _escape_expression(title_entrance.ffmpeg_progress("t", phase_start, duration_ms))
            p = progress if ending else f"(1-{progress})"
            dx, dy = title_entrance.OFFSETS[effect]
            sign = -1 if ending else 1
            if dx:
                x_percent = f"({x_percent})+({sign * dx})*{p}*{p}"
            if dy:
                y_percent = f"({y_percent})+({sign * dy})*{p}*{p}"
        opacity = keyframe_expression(clip, "opacity", clip.transform.opacity_percent)
        scale = keyframe_expression(clip, "scale", clip.transform.scale_x_percent)
        scale_y = (
            scale
            if clip.transform.lock_aspect_ratio
            else _number(float(clip.transform.scale_y_percent))
        )
        rotation = keyframe_expression(clip, "rotation", clip.transform.rotation_degrees)
        next_base = f"base{stage + 1}"
        if clip.kind in {"text", "image", "video"}:
            input_index = media_indices.get(clip.clip_id)
            if input_index is None:
                continue
            prepared = f"overlay{stage}"
            base_width = reference_width * (0.20 if clip.kind == "image" else 0.28)
            if manual_visual:
                if title_canvas is None:
                    title_canvas = get_video_dimensions(input_path)
                base_width = title_canvas[0] * (0.20 if clip.kind == "image" else 0.28)
            source_trim = ""
            skipped = max(0.0, timeline_offset_seconds - start)
            if clip.kind == "video" and window_duration is None and (clip.source_in_ms > 0 or skipped):
                source_trim = f"trim=start={clip.source_in_ms / 1000 + skipped:.6f},"
            if phases:
                remaining = end - max(start, timeline_offset_seconds)
                if window_duration is not None:
                    remaining = min(remaining, timeline_offset_seconds + window_duration - max(start, timeline_offset_seconds))
                source_trim += f"trim=duration={max(.001, remaining):.6f},"
            crop_filter = ""
            if clip.kind in {"image", "video"}:
                left = max(0.0, min(95.0, float(clip.transform.crop_left_percent)))
                right = max(0.0, min(95.0 - left, float(clip.transform.crop_right_percent)))
                top = max(0.0, min(95.0, float(clip.transform.crop_top_percent)))
                bottom = max(0.0, min(95.0 - top, float(clip.transform.crop_bottom_percent)))
                if any(value > 0 for value in (left, right, top, bottom)):
                    width_ratio = max(0.05, (100.0 - left - right) / 100.0)
                    height_ratio = max(0.05, (100.0 - top - bottom) / 100.0)
                    crop_filter = (
                        f"crop=w='iw*{_number(width_ratio)}':"
                        f"h='ih*{_number(height_ratio)}':"
                        f"x='iw*{_number(left / 100)}':"
                        f"y='ih*{_number(top / 100)}',"
                    )
            scale_filter = (
                f"scale=w='iw*({scale})/100':h='ih*({scale_y})/100':eval=frame"
                if clip.kind == "text"
                else (
                    f"scale=w='{_number(base_width)}*({scale})/100':"
                    f"h='ih*{_number(base_width)}/iw*({scale_y})/100':eval=frame"
                )
            )
            visual_filters = _manual_visual_filters(clip, base_width if manual_visual else None,
                                                     stage, scale, scale_y, rotation, opacity, "*".join(gains)) \
                if manual_visual or title_entrance.is_title(clip) else (
                    f"{scale_filter},format=rgba,colorchannelmixer=aa='{opacity}/100',"
                    f"rotate='{rotation}*PI/180':ow=rotw(iw):oh=roth(ih):c=none"
                )
            filters.append(
                f"[{input_index}:v]{source_trim}setpts=PTS-STARTPTS+{max(start, timeline_offset_seconds):.6f}/TB,"
                f"{crop_filter}{visual_filters}[{prepared}]"
            )
            x = f"main_w*({x_percent})/100-overlay_w/2"
            y = f"main_h*({y_percent})/100-overlay_h/2"
            filters.append(
                f"[{base}][{prepared}]overlay=x='{x}':y='{y}':enable='{enable}':"
                f"eof_action=pass[{next_base}]"
            )
            if clip.kind == "video" and clip.clip_id in media_with_audio and not clip.muted:
                audio_label = f"overlayaudio{stage}"
                audio_filters = [
                    f"atrim=start={0 if window_duration is not None else clip.source_in_ms / 1000:.6f}:"
                    f"duration={clip.duration_ms / 1000:.6f}",
                    f"asetpts=PTS-STARTPTS+{skipped:.6f}/TB",
                    f"volume={_number(clip.volume_percent / 100)}",
                ]
                if clip.fade_in_ms > 0:
                    audio_filters.append(
                        f"afade=t=in:st=0:d={clip.fade_in_ms / 1000:.6f}"
                    )
                if clip.fade_out_ms > 0:
                    fade_start = max(0, clip.duration_ms - clip.fade_out_ms) / 1000
                    audio_filters.append(
                        f"afade=t=out:st={fade_start:.6f}:d={clip.fade_out_ms / 1000:.6f}"
                    )
                delay = max(0, clip.start_ms - round(timeline_offset_seconds * 1000))
                if window_duration is not None:
                    audio_filters.append("asetpts=PTS-STARTPTS")
                if delay:
                    audio_filters.append(f"adelay={delay}|{delay}")
                filters.append(
                    f"[{input_index}:a]{','.join(audio_filters)}[{audio_label}]"
                )
                overlay_audio_labels.append(f"[{audio_label}]")
        base = next_base
        stage += 1

    composite_before()
    if stage == 0 and base == "base0":
        if _return_graph:
            return None
        if export_preset is not None:
            return finish_export_resolution(input_path, output_path, export_preset, process_id,
                passthrough=passthrough, output_speed=output_speed, progress_callback=progress_callback)
        if passthrough:
            if progress_callback:
                progress_callback(1.0)
            return input_path
        _copy_video(input_path, output_path, process_id, progress_callback)
        return output_path
    if window_duration is not None:
        filters.append(f"[{base}]setpts=PTS-STARTPTS[window_v]")
        base = "window_v"
    output_audio_map = "0:a?"
    audio_codec = "copy"
    if overlay_audio_labels:
        base_has_audio = _return_graph or "audio" in get_media_stream_types(input_path)
        mix_inputs = ("[0:a]" if base_has_audio else "") + "".join(overlay_audio_labels)
        input_count = len(overlay_audio_labels) + (1 if base_has_audio else 0)
        filters.append(
            f"{mix_inputs}amix=inputs={input_count}:duration="
            f"{'first' if base_has_audio else 'longest'}:normalize=0[aout]"
        )
        output_audio_map = "[aout]"
        audio_codec = "aac"
    if _return_graph:
        return {"inputs": inputs[4:], "filters": filters, "video": base,
                "audio": output_audio_map, "inputCount": len(media_indices)}
    duration = window_duration if window_duration is not None else (
        document.sequence.duration_ms / 1000 if document else get_video_duration(input_path))
    dimensions = (reference_width, reference_height)
    if export_preset is not None:
        from haizflow.services.video_export import export_transform
        transform = export_transform(*get_video_dimensions(input_path), export_preset, output_speed)
        dimensions = transform["dimensions"]
        if transform["video"]:
            filters.append(f"[{base}]{','.join(transform['video'])}[export_v]")
            base = "export_v"
        if transform["audio"] and (overlay_audio_labels or "audio" in get_media_stream_types(input_path)):
            audio_input = output_audio_map if overlay_audio_labels else "[0:a]"
            filters.append(f"{audio_input}{','.join(transform['audio'])}[export_a]")
            output_audio_map, audio_codec = "[export_a]", "aac"
        duration /= transform["speed"]
    encode_inputs = [
        *inputs,
        *(["-t", str(duration)] if window_duration is not None or export_preset is not None else []),
        "-filter_complex",
        ";".join(filters),
        "-map",
        f"[{base}]",
        "-map",
        output_audio_map,
    ]
    output_args = [
        "-c:a",
        audio_codec,
        *(["-b:a", "256k"] if audio_codec == "aac" else []),
        "-movflags",
        "+faststart",
        os.path.abspath(output_path),
    ]
    _run_video_encode(
        encode_inputs, output_args, quality=encoding_quality,
        dimensions=dimensions,
        cwd=str(Path(output_path).resolve().parent),
        process_id=process_id,
        label="Editor overlays",
        progress_callback=progress_callback,
        duration=duration,
    )
    return output_path


def finish_export_resolution(input_path: str, output_path: str, preset: str, process_id: str,
                             *, progress_callback=None, output_speed: float = 1.0,
                             passthrough: bool = False) -> str:
    """Return input on an opted-in no-op, otherwise materialize output_path."""
    from haizflow.services.video_export import output_dimensions, preset_settings
    from haizflow.utils.ffmpeg import get_video_dimensions

    check_cancellation(process_id)
    dimensions = get_video_dimensions(input_path)
    target = output_dimensions(*dimensions, preset)
    speed = float(output_speed)
    if not math.isfinite(speed) or not 0.25 <= speed <= 3.0:
        raise ValueError("Output speed must be between 0.25x and 3x.")
    if target == dimensions and speed == 1.0:
        if passthrough:
            if progress_callback:
                progress_callback(1.0)
            return input_path
        _copy_video(input_path, output_path, process_id, progress_callback)
        return output_path
    filters = []
    if target != dimensions:
        filters.append(f"scale={target[0]}:{target[1]}:flags=lanczos")
    audio_args = ["-c:a", "copy"]
    if speed != 1.0:
        from haizflow.pipeline.audio_timeline import _atempo_filters

        filters.append(f"setpts=(PTS-STARTPTS)/{speed:.6f}")
        audio_args = ["-af", f"asetpts=PTS-STARTPTS,{_atempo_filters(speed)}",
                      "-c:a", "aac", "-b:a", "256k"]
    _run_video_encode([
        _binary("ffmpeg"), "-y", "-i", os.path.abspath(input_path),
        "-map", "0:v:0", "-map", "0:a?", "-vf", ",".join(filters),
    ], [
        "-pix_fmt", "yuv420p", *audio_args, "-movflags", "+faststart", os.path.abspath(output_path),
    ], quality=preset_settings(preset)["crf"],
        dimensions=target,
        cwd=str(Path(output_path).resolve().parent), process_id=process_id, label="Export resolution",
        progress_callback=progress_callback,
        duration=get_video_duration(input_path) / speed)
    return output_path
