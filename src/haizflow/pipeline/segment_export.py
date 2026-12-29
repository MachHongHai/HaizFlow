"""Local bounded editor export. No inference, whole render, or cache publication."""

import math
import os
import subprocess
import tempfile
import threading
import uuid
from fractions import Fraction
from pathlib import Path

from haizflow.pipeline import manual_tools
from haizflow.pipeline.process_registry import cancel_video, clean_video, start_video
from haizflow.pipeline.sequence_compiler import (
    _active_overlays, _run, apply_overlays, resolved_subtitle_style,
    subtitle_style_overrides, write_subtitles,
)
from haizflow.services import manual_artifacts, video_store
from haizflow.services.video_export import ExportCancelled, preset_settings
from haizflow.utils.ffmpeg import (
    _binary, get_media_stream_types, get_video_dimensions, get_video_duration, validate_video_integrity,
)


def source_spans(document, start, end):
    """Intersect the edit map with one window, retaining gaps and source coordinates."""
    cursor = start
    result = []
    if not document.sequence.edit_decisions:
        return [(start, end, start)]
    for decision in sorted(document.sequence.edit_decisions, key=lambda item: item.sequence_start_ms):
        left = max(start, decision.sequence_start_ms)
        right = min(end, decision.sequence_start_ms + decision.source_end_ms - decision.source_start_ms)
        if right <= left:
            continue
        if left < cursor:
            raise ValueError("Overlapping source ranges in editor sequence.")
        if left > cursor:
            result.append((cursor, left, None))
        result.append((left, right, decision.source_start_ms + left - decision.sequence_start_ms))
        cursor = right
    if cursor < end:
        result.append((cursor, end, None))
    return result


def _source_picture(source, document, range_ms, directory, process_id, progress):
    spans = source_spans(document, *range_ms)
    if len(spans) == 1 and spans[0][2] is not None:
        return source, spans[0][2] / 1000
    width, height = get_video_dimensions(source)
    probe = subprocess.run([_binary("ffprobe"), "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=avg_frame_rate,r_frame_rate", "-of", "default=nw=1:nk=1", source],
        capture_output=True, text=True, timeout=15, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    frame_rate = None
    for raw in probe.stdout.splitlines():
        try:
            candidate = Fraction(raw.strip())
            if candidate > 0:
                frame_rate = candidate
                break
        except (ValueError, ZeroDivisionError):
            continue
    if frame_rate is None:
        raise RuntimeError("Cannot determine the source frame rate for segment assembly.")
    fps_filter = f"fps={frame_rate}"
    last_decision = max(document.sequence.edit_decisions, key=lambda item: item.sequence_start_ms, default=None)
    parts = []
    for index, (left, right, source_start) in enumerate(spans):
        part = directory / f"picture-{index}.mp4"
        duration = (right - left) / 1000
        command = [_binary("ffmpeg"), "-y", "-v", "error"]
        if source_start is None:
            last_end = (last_decision.sequence_start_ms + last_decision.source_end_ms - last_decision.source_start_ms
                        if last_decision else 0)
            if last_decision and left >= last_end:
                # The established source compiler holds the last frame when
                # voice/music extends beyond the picture. Preserve that tail.
                command += ["-ss", str(max(0, last_decision.source_end_ms / 1000 - 1 / float(frame_rate))), "-i", source]
                video_filter = f"{fps_filter},tpad=stop_mode=clone:stop_duration={duration}"
            else:
                command += ["-f", "lavfi", "-i", f"color=black:s={width}x{height}:r={frame_rate}"]
                video_filter = fps_filter
        else:
            command += ["-ss", str(source_start / 1000), "-i", source]
            video_filter = fps_filter
        command += ["-t", str(duration), "-an", "-vf", video_filter, "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(part)]
        _run(command, cwd=str(directory), process_id=process_id, label="Segment source picture",
             duration=duration, progress_callback=lambda value: progress(5 + round(10 * (index + value) / len(spans))))
        parts.append(part)
    concat = directory / "pictures.txt"
    concat.write_text("".join("file '" + part.as_posix().replace("'", "'\\''") + "'\n" for part in parts), encoding="utf-8")
    output = directory / "picture.mp4"
    _run([_binary("ffmpeg"), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
          "-an", "-c:v", "copy", str(output)], cwd=str(directory), process_id=process_id, label="Segment source assembly")
    return str(output), 0.0


def _source_bed(video, document, range_ms, directory, process_id):
    from haizflow.pipeline.audio_timeline import _decode_window, _window_fades
    from haizflow.utils.audio import AudioSegment

    start, end = range_ms
    tracks = {track.track_id: track for track in document.tracks}
    clip = next((clip for clip in document.clips if clip.track_id == "source-audio" and clip.enabled and not clip.muted), None)
    track = tracks.get("source-audio")
    if not clip or not track or not track.visible or track.muted:
        return None
    background, _, _ = manual_tools._audio_background(video)
    if "audio" not in get_media_stream_types(background):
        return None
    bed = AudioSegment.silent(duration=end - start, frame_rate=48000).set_channels(2)
    # Existing source audio is placed after the source edit map, in sequence time.
    for left, right, source_start in source_spans(document, max(0, start - clip.start_ms),
                                                max(0, min(end - clip.start_ms, clip.duration_ms))):
        if source_start is None:
            continue
        audio = _decode_window(background, source_start, right - left, process_id)
        audio = _window_fades(audio, left, clip.duration_ms, clip.fade_in_ms, clip.fade_out_ms)
        bed = bed.overlay(audio, position=max(0, left + clip.start_ms - start))
    path = directory / "source-bed.wav"
    stream = bed.export(path, format="wav")
    stream.close()
    return str(path)


def render_segment(video, document, range_ms, output, token, progress):
    """Only encode/mix the requested interval; preserve absolute subtitle clocks."""
    start, end = range_ms
    duration = (end - start) / 1000
    directory = output.parent
    process_id = "segment-" + uuid.uuid4().hex
    stop = threading.Event()
    report = progress or (lambda _value: None)

    def watch_cancel():
        while not stop.wait(.05):
            if token.is_set():
                cancel_video(process_id)
                return

    start_video(process_id)
    monitor = threading.Thread(target=watch_cancel, name="segment-cancellation", daemon=True)
    monitor.start()
    try:
        if token.is_set():
            raise ExportCancelled("Export cancelled.")
        manual_tools._audible_manual_voice_sources(video, document, range_ms=range_ms)
        video_store.log_to_video(video.video_id, f"Segment export window: {start}–{end} ms; no full-video render.")
        report(1)
        source, source_start = _source_picture(manual_tools._video_input(video), document, range_ms,
                                               directory, process_id, report)
        report(15)
        audio_path = directory / "audio.wav"
        audio = manual_artifacts.resolve(video.video_id, "audio_mix", manual_tools.audio_signature(video))
        if audio:
            from haizflow.pipeline.audio_timeline import _decode_window

            mixed = _decode_window(audio["resolved_outputs"]["audio"], start, end - start, process_id)
            stream = mixed.export(audio_path, format="wav")
            stream.close()
        else:
            bed = _source_bed(video, document, range_ms, directory, process_id)
            manual_tools._compose_manual_audio(video, audio_path, directory, document=document,
                range_ms=range_ms, bounded_video=source, bounded_background=bed, process_id=process_id)
        report(20)
        # Keep full cue durations/timestamps at window edges. This preserves
        # karaoke progress rather than restarting a partly spoken sentence.
        cues = document.model_copy(deep=True)
        cues.clips = [clip for clip in cues.clips if clip.kind != "subtitle" or (
            clip.start_ms < end and clip.start_ms + clip.duration_ms > start)]
        subtitles = directory / "subtitles.srt"
        if not write_subtitles(cues, subtitles):
            subtitles.write_text("1\n00:00:00,000 --> 00:00:00,080\n\u200b\n", encoding="utf-8")
        region = manual_tools._ocr_region(video)
        if region:
            region = {**region, "timeline_offset_seconds": start / 1000}
        quality = preset_settings(video.export_preset)["crf"]
        from haizflow.services.manual_images import deferred_visual_stages

        active = [clip for clip in _active_overlays(document)
                  if clip.start_ms < end and clip.start_ms + clip.duration_ms > start]
        fused_layers = any(deferred_visual_stages(document, active))
        has_overlays = bool(active) and not fused_layers
        base = directory / "base.mp4"
        manual_tools.render_video(source, str(audio_path), str(subtitles), str(base), video.output_format,
            resolved_subtitle_style(cues, video.subtitle_style), video.crop, video.video_id, region, video.watermark_text,
            subtitle_layout_override=bool(video.subtitle_layout_override),
            source_start_seconds=source_start, source_duration_seconds=duration, process_registry_id=process_id,
            subtitle_timeline_offset_seconds=start / 1000,
            original_subtitle_removal_mode=video.original_subtitle_removal_mode,
            subtitle_style_overrides=subtitle_style_overrides(cues), encoding_quality=quality,
            subtitle_language=str(getattr(video, "subtitle_language", "") or getattr(video, "target_language", "")),
            export_preset="source" if has_overlays else video.export_preset,
            output_speed=1.0 if has_overlays else getattr(video, "output_speed", 1.0),
            **{name: getattr(video, name) for name in (
                "watermark_scale_percent", "watermark_kind", "watermark_opacity_percent", "watermark_outline_percent",
                "watermark_font_family", "watermark_text_color", "watermark_bold", "watermark_italic", "watermark_moving")},
            watermark_image_path=str(video.files.get("watermark_image") or ""),
            watermark_video_path=str(video.files.get("watermark_video") or ""),
            watermark_position=video.watermark_position.model_dump() if video.watermark_position else None,
            **({"editor_document": document} if fused_layers else {}),
            progress_callback=lambda value: report(20 + round(65 * value)))
        overlays = directory / "overlays.mp4"
        finished = apply_overlays(str(base), str(overlays), document, process_id, encoding_quality=quality,
                       passthrough=True,
                       export_preset=video.export_preset, output_speed=getattr(video, "output_speed", 1.0),
                       timeline_offset_seconds=start / 1000,
                       progress_callback=lambda value: report(85 + round(12 * value))) if has_overlays else str(base)
        if Path(finished) != output:
            os.replace(finished, output)
        validate_video_integrity(str(output))
        if abs(get_video_duration(str(output)) - duration / getattr(video, "output_speed", 1.0)) > .25:
            raise RuntimeError("Exported result segment duration does not match its timeline.")
        report(98)
    except Exception:
        if token.is_set():
            raise ExportCancelled("Export cancelled.") from None
        raise
    finally:
        stop.set()
        monitor.join(timeout=1)
        clean_video(process_id)


def render_audio_windows(video, document, windows, output, token, progress):
    """Write the timeline mix without rendering pictures or invoking AI."""
    from haizflow.pipeline.audio_timeline import _atempo_filters
    from haizflow.services.temporary_cleanup import discard_tree

    speed = float(video.output_speed)
    if not math.isfinite(speed) or not .25 <= speed <= 3:
        raise ValueError("Output speed must be between 0.25x and 3x.")
    process_id = "audio-export-" + uuid.uuid4().hex
    directory = output.parent
    stop = threading.Event()

    def watch_cancel():
        while not stop.wait(.05):
            if token.is_set():
                cancel_video(process_id)
                return

    def run(args, label):
        if token.is_set():
            raise ExportCancelled("Export cancelled.")
        _run([_binary("ffmpeg"), "-nostdin", "-y", "-v", "error", *args],
             cwd=str(directory), process_id=process_id, label=label)

    total = sum(end - start for start, end in windows)
    completed = 0
    parts = []
    pcm = ["-vn", "-map", "0:a:0", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le"]
    start_video(process_id)
    monitor = threading.Thread(target=watch_cancel, name="audio-export-cancellation", daemon=True)
    monitor.start()
    try:
        expected = manual_tools.audio_signature(video)
        try:
            manual_artifacts.pin(video.video_id, "audio_mix", expected, process_id)
        except FileNotFoundError:
            audio = None
        else:
            audio = manual_artifacts.resolve(video.video_id, "audio_mix", expected)
        source = manual_tools._video_input(video)
        for start, end in windows:
            # Bound PCM and mixer allocations for uncached long projects.
            # A matching mix is read directly by FFmpeg with bounded memory.
            block = end - start if audio else 120_000
            for left in range(start, end, block):
                if token.is_set():
                    raise ExportCancelled("Export cancelled.")
                right = min(left + block, end)
                part = directory / f"audio-{len(parts):04}.wav"
                encode = [*pcm, "-af", "apad", "-t", f"{(right - left) / 1000:.3f}", "-rf64", "auto", str(part)]
                if audio:
                    run(["-ss", f"{left / 1000:.3f}", "-i", audio["resolved_outputs"]["audio"], *encode],
                        "Read mixed audio range")
                else:
                    work = Path(tempfile.mkdtemp(prefix=".haizflow-segment-mix-", dir=directory))
                    mixed = work / "mix.wav"
                    bed = _source_bed(video, document, (left, right), work, process_id)
                    try:
                        manual_tools._compose_manual_audio(video, mixed, work, document=document,
                            range_ms=(left, right), bounded_video=source, bounded_background=bed, process_id=process_id)
                        run(["-i", str(mixed), *encode], "Prepare audio export part")
                    finally:
                        discard_tree(work)
                parts.append(part.name)
                completed += right - left
                if progress:
                    progress(round(86 * completed / total))
        if len(parts) == 1 and speed == 1:
            os.replace(directory / parts[0], output)
        else:
            manifest = directory / "audio.ffconcat"
            manifest.write_text("ffconcat version 1.0\n" + "".join(f"file '{part}'\n" for part in parts), encoding="ascii")
            filters = ["-af", _atempo_filters(speed) + ",apad", "-t", f"{total / (1000 * speed):.6f}"] if speed != 1 else []
            run(["-f", "concat", "-safe", "1", "-i", str(manifest), *pcm, *filters,
                 "-rf64", "auto", str(output)], "Join mixed audio")
        if get_media_stream_types(str(output)) != {"audio"} or abs(get_video_duration(str(output)) - total / (1000 * speed)) > .05:
            raise RuntimeError("Exported audio does not match its timeline.")
        if progress:
            progress(93)
    except Exception:
        if token.is_set():
            raise ExportCancelled("Export cancelled.") from None
        raise
    finally:
        stop.set()
        monitor.join(timeout=1)
        clean_video(process_id)
        manual_artifacts.unpin(video.video_id, process_id)
