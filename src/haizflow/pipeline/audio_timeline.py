import json
import math
import os
import subprocess
import tempfile
import time

import numpy as np

from haizflow.core.audio_automation import apply_fades, gain_curve
from haizflow.core.audio_ducking import envelope as ducking_envelope
from haizflow.utils.audio import AudioSegment

from haizflow.config import MEDIA_PROCESS_TIMEOUT_SECONDS
from haizflow.pipeline.process_registry import check_cancellation, communicate_process
from haizflow.pipeline.speech_timing import fitted_speech_duration_ms
from haizflow.services.video_store import log_to_video
from haizflow.utils.ffmpeg import _binary, get_video_duration

_FINAL_AUDIO_TAIL_MARGIN_MS = 120
_ATOMIC_REPLACE_ATTEMPTS = 8


def _replace_exported_audio(temporary_path: str, output_path: str) -> None:
    """Replace a generated WAV after transient Windows media-handle locks clear."""
    last_error: OSError | None = None
    for attempt in range(_ATOMIC_REPLACE_ATTEMPTS):
        try:
            os.replace(temporary_path, output_path)
            return
        except PermissionError as exc:
            last_error = exc
            if attempt + 1 >= _ATOMIC_REPLACE_ATTEMPTS:
                break
            time.sleep(0.08 * (attempt + 1))
    if last_error is not None:
        raise last_error


def _apply_volume(audio: AudioSegment, volume: int, label: str, video_id: str) -> AudioSegment:
    """Apply a linear percentage without changing track selection."""
    volume = max(0, min(100, int(volume)))
    if volume == 0:
        log_to_video(video_id, f"{label} volume set to 0%. Muting this track.")
        return audio - 100
    db_change = 20 * math.log10(volume / 100.0)
    log_to_video(video_id, f"{label} volume set to {volume}%. Applying {db_change:.2f} dB.")
    return audio + db_change


def _fit_to_duration(audio: AudioSegment, duration_ms: int) -> AudioSegment:
    """Loop a non-empty music source, then trim it exactly to the video."""
    if len(audio) <= 0:
        raise RuntimeError("Background music contains no playable audio.")
    return (audio * max(1, math.ceil(duration_ms / len(audio))))[:duration_ms]


def _fade_clip(audio: AudioSegment, fade_in_ms: int, fade_out_ms: int) -> AudioSegment:
    fade_in = min(len(audio), max(0, int(fade_in_ms)))
    fade_out = min(len(audio), max(0, int(fade_out_ms)))
    if fade_in:
        audio = audio.fade_in(fade_in)
    if fade_out:
        audio = audio.fade_out(fade_out)
    return audio


def _mask_source_windows(audio, windows, origin_ms):
    if not windows:
        return audio
    data, width = audio.raw_data, audio.frame_width
    def byte_at(time_ms):
        return max(0, (time_ms - origin_ms) * audio.frame_rate // 1000) * width

    parts, cursor = [], 0
    for start, end in sorted(windows):
        left, right = max(cursor, byte_at(start)), min(len(data), byte_at(end))
        if right > left:
            parts.extend((data[cursor:left], bytes(right - left)))
            cursor = right
    if not parts:
        return audio
    parts.append(data[cursor:])
    return audio._spawn(b"".join(parts))


def _window_fades(audio, offset_ms, clip_duration_ms, fade_in_ms, fade_out_ms):
    """Continue the original fade envelope, not a new fade at the cut."""
    def db(gain):
        return 20 * math.log10(max(0.000001, gain))

    fade_in_ms = min(clip_duration_ms, max(0, fade_in_ms))
    fade_out_ms = min(clip_duration_ms, max(0, fade_out_ms))
    if fade_in_ms and offset_ms < fade_in_ms:
        duration = min(len(audio), fade_in_ms - offset_ms)
        audio = audio.fade(from_gain=db(offset_ms / fade_in_ms),
                           to_gain=db((offset_ms + duration) / fade_in_ms), start=0, duration=duration)
    fade_start = clip_duration_ms - fade_out_ms
    if fade_out_ms and offset_ms + len(audio) > fade_start:
        start = max(0, fade_start - offset_ms)
        audio = audio.fade(from_gain=db((clip_duration_ms - offset_ms - start) / fade_out_ms),
                           to_gain=db(max(0, clip_duration_ms - offset_ms - len(audio)) / fade_out_ms),
                           start=start, duration=len(audio) - start)
    return audio


def _decode_window(path, start_ms, duration_ms, process_id, *, loop=False):
    """Seek/decode only the requested audio interval with registered cancellation."""
    handle, temporary = tempfile.mkstemp(prefix=".audio-window-", suffix=".wav")
    os.close(handle)
    try:
        command = [_binary("ffmpeg"), "-y", "-v", "error"]
        if loop:
            command += ["-stream_loop", "-1"]
        command += ["-ss", str(start_ms / 1000), "-i", str(path), "-t", str(duration_ms / 1000),
                    "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", temporary]
        check_cancellation(process_id)
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _, error = communicate_process(process_id, process, label="Segment audio decode")
        if process.returncode:
            raise RuntimeError(f"Could not decode segment audio: {error[-900:]}")
        check_cancellation(process_id)
        return AudioSegment.from_file(temporary)
    finally:
        os.unlink(temporary)


def _duck_music(
    music: AudioSegment,
    voice_ranges: list[tuple[int, int]],
    reduction_db: float,
    attack_ms: int,
    release_ms: int,
) -> AudioSegment:
    """Apply deterministic range ducking without an effect-chain dependency."""
    if not voice_ranges or reduction_db >= 0:
        return music
    expanded = sorted(
        (
            max(0, int(start) - max(0, int(attack_ms))),
            min(len(music), int(end) + max(0, int(release_ms))),
        )
        for start, end in voice_ranges
        if int(end) > int(start)
    )
    merged: list[list[int]] = []
    for start, end in expanded:
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    result = music
    for start, end in merged:
        section = result[start:end]
        attack = min(max(0, int(attack_ms)), len(section))
        release = min(max(0, int(release_ms)), max(0, len(section) - attack))
        body_end = len(section) - release
        pieces: list[AudioSegment] = []
        if attack:
            pieces.append(section[:attack].fade(
                from_gain=0,
                to_gain=float(reduction_db),
                start=0,
                duration=attack,
            ))
        if body_end > attack:
            pieces.append(section[attack:body_end] + float(reduction_db))
        if release:
            pieces.append(section[body_end:].fade(
                from_gain=float(reduction_db),
                to_gain=0,
                start=0,
                duration=release,
            ))
        lowered = sum(pieces[1:], pieces[0]) if pieces else section
        result = result[:start] + lowered + result[end:]
    return result


def _segment_slot_end_ms(
    start_ms: int,
    segment_end_ms: int,
    next_start_ms: int,
    video_duration_ms: int,
    *,
    is_last: bool,
) -> int:
    """Return the end of the original spoken window for one dubbed line.

    The previous implementation used the next line's start as the slot end.
    That prevented overlap, but let translated speech occupy pauses after the
    actor had stopped speaking.  Matching the source segment's own end keeps
    both ends of the dubbed line synchronized with fast dialogue.

    Invalid legacy timestamps fall back to the next safe boundary so an old
    project remains recoverable.
    """
    video_duration_ms = max(0, video_duration_ms)
    hard_end_ms = video_duration_ms
    if next_start_ms > start_ms:
        hard_end_ms = min(hard_end_ms, next_start_ms)

    if segment_end_ms > start_ms:
        return min(hard_end_ms, segment_end_ms)

    fallback_end_ms = min(video_duration_ms, max(start_ms, next_start_ms))
    if is_last and fallback_end_ms - start_ms > _FINAL_AUDIO_TAIL_MARGIN_MS * 2:
        fallback_end_ms -= _FINAL_AUDIO_TAIL_MARGIN_MS
    return fallback_end_ms

def trim_silence(audio: AudioSegment, silence_threshold_db: float = -50.0) -> AudioSegment:
    """Trims leading and trailing silence from an AudioSegment to remove delay and trailing padding."""
    start_trim = 0
    chunk_size = 10
    for i in range(0, len(audio), chunk_size):
        chunk = audio[i:i+chunk_size]
        if chunk.dBFS > silence_threshold_db:
            # Keep a small 30ms buffer to avoid abrupt cut-off
            start_trim = max(0, i - 30)
            break
            
    end_trim = len(audio)
    for i in range(len(audio), 0, -chunk_size):
        chunk = audio[i - chunk_size : i]
        if chunk.dBFS > silence_threshold_db:
            # Keep a small 50ms buffer at the end
            end_trim = min(len(audio), i + 50)
            break
            
    if start_trim < end_trim:
        return audio[start_trim:end_trim]
    return audio


def _atempo_filters(speed_factor: float) -> str:
    """Build a quality-preserving FFmpeg tempo chain for any required speed."""
    speed_factor = max(0.01, float(speed_factor))
    filters = []
    while speed_factor < 0.5:
        filters.append("atempo=0.5")
        speed_factor /= 0.5
    while speed_factor > 2.0:
        filters.append("atempo=2.0")
        speed_factor /= 2.0
    filters.append(f"atempo={max(0.5, min(2.0, speed_factor)):.6f}")
    return ",".join(filters)


def _trim_tempo_rounding(audio: AudioSegment, max_duration_ms: int) -> AudioSegment:
    """Trim only FFmpeg's small resampling tail, never meaningful speech."""
    overflow_ms = len(audio) - max_duration_ms
    if overflow_ms <= 0:
        return audio
    tolerance_ms = max(20, int(max_duration_ms * 0.05))
    if overflow_ms > tolerance_ms:
        raise RuntimeError(
            f"FFmpeg tempo output is {len(audio)}ms, exceeding its "
            f"{max_duration_ms}ms slot by {overflow_ms}ms."
        )
    return audio[:max_duration_ms]


def fit_tempo_to_duration(
    audio: AudioSegment,
    target_duration_ms: int,
    temp_dir: str,
    video_id: str,
    *,
    allow_slowdown: bool = False,
) -> AudioSegment:
    """Fit speech to a timeline slot without changing pitch.

    Automatic projects only compress overruns. The optional slowdown mode is
    retained for callers that explicitly request it; normal dubbing must not
    stretch a short utterance across silence in a subtitle slot.
    """
    target_duration_ms = max(1, int(target_duration_ms))
    speed_factor = len(audio) / target_duration_ms
    if speed_factor <= 1.0 and not allow_slowdown:
        return audio
    if len(audio) == target_duration_ms or (not allow_slowdown and abs(len(audio) - target_duration_ms) <= 12):
        return audio[:target_duration_ms]

    input_handle, input_path = tempfile.mkstemp(prefix="tempo-input-", suffix=".wav", dir=temp_dir)
    os.close(input_handle)
    output_handle, output_path = tempfile.mkstemp(prefix="tempo-output-", suffix=".wav", dir=temp_dir)
    os.close(output_handle)
    try:
        exported_audio = audio.export(input_path, format="wav")
        exported_audio.close()
        process = subprocess.Popen(
            [
                _binary("ffmpeg"), "-y", "-v", "error", "-i", input_path,
                "-filter:a", _atempo_filters(speed_factor),
                "-ac", str(audio.channels), "-ar", str(audio.frame_rate), output_path,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        _stdout, stderr = communicate_process(
            video_id,
            process,
            label="FFmpeg speech tempo compression",
            timeout_seconds=MEDIA_PROCESS_TIMEOUT_SECONDS,
        )
        if process.returncode != 0:
            raise RuntimeError(f"FFmpeg speech tempo compression failed with exit code {process.returncode}: {stderr}")
        check_cancellation(video_id)
        fitted = AudioSegment.from_file(output_path)
        fitted = _trim_tempo_rounding(fitted, target_duration_ms)
        if allow_slowdown and len(fitted) < target_duration_ms:
            fitted += AudioSegment.silent(
                duration=target_duration_ms - len(fitted),
                frame_rate=fitted.frame_rate,
            )
        return fitted
    finally:
        for path in (input_path, output_path):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass


def compress_to_fit(audio: AudioSegment, max_duration_ms: int, temp_dir: str, video_id: str) -> AudioSegment:
    """Tempo-compress speech without deleting its ending or changing its pitch."""
    return fit_tempo_to_duration(
        audio,
        max(1, max_duration_ms - 20),
        temp_dir,
        video_id,
    )

def build_audio_timeline(
    segments_json_path: str,
    voice_parts_dir: str,
    video_path: str,
    output_wav_path: str,
    video_id: str,
    background_audio_path: str | None = None,
    original_video_volume: int = 60,
    original_audio_fade_in_ms: int = 0,
    original_audio_fade_out_ms: int = 0,
    original_audio_start_ms: int = 0,
    original_audio_duration_ms: int | None = None,
    background_music_path: str | None = None,
    background_music_volume: int = 30,
    tts_volume: int = 100,
    prepared_base_audio_path: str | None = None,
    process_registry_id: str | None = None,
    require_voice_parts: bool = True,
    fit_voice_to_slots: bool = False,
    require_background_audio: bool = True,
    background_music_start_ms: int = 0,
    background_music_duration_ms: int | None = None,
    background_music_source_in_ms: int = 0,
    background_music_loop: bool = True,
    background_music_fade_in_ms: int = 0,
    background_music_fade_out_ms: int = 0,
    ducking_enabled: bool = False,
    ducking_reduction_db: float = -12.0,
    ducking_attack_ms: int = 180,
    ducking_release_ms: int = 420,
    range_ms: tuple[int, int] | None = None,
    timeline_duration_ms: int | None = None,
    added_audio_layers=(),
    source_mute_windows=(),
):
    """Compose cached audio layers without invoking a speech model.

    ``require_voice_parts`` remains true for the automatic pipeline.  Manual
    composition can set it to false to build an original/music-only mix, so
    changing levels never becomes dependent on TTS. Only explicitly retimed
    Manual clips stretch; unedited speech still leaves natural pauses.
    """
    cancellation_id = process_registry_id or video_id
    log_to_video(video_id, "Starting build of the audio timeline...")
    
    # Retrieve duration to build the baseline silence track
    video_dur = get_video_duration(video_path)
    log_to_video(video_id, f"Base video duration: {video_dur:.2f} seconds")
    
    video_dur_ms = int(timeline_duration_ms if timeline_duration_ms is not None else video_dur * 1000)
    window_start, window_end = range_ms or (0, video_dur_ms)
    output_duration_ms = window_end - window_start
    if video_dur_ms <= 0:
        raise RuntimeError("Unable to determine a positive source-video duration for the audio timeline.")

    with open(segments_json_path, encoding="utf-8") as f:
        segments = json.load(f)
    if not isinstance(segments, list):
        raise RuntimeError("Audio timeline segments must be a JSON list.")
    if require_voice_parts and not segments:
        raise RuntimeError("Audio timeline requires at least one translated voice segment.")
        
    # Editor previews reuse this decoded/volume-adjusted base. Reopening a
    # timeline or changing one sentence no longer decodes the full source and
    # background music before every TTS overlay.
    base_cache_hit = bool(
        prepared_base_audio_path
        and os.path.isfile(prepared_base_audio_path)
        and os.path.getsize(prepared_base_audio_path) > 44
    )
    if range_ms is not None:
        # The caller supplies a source bed already bounded/mapped to this
        # sequence window. Never decode/allocate the complete source here.
        base_audio = (AudioSegment.from_file(background_audio_path)
                      if background_audio_path else AudioSegment.silent(duration=output_duration_ms))
        base_audio = _apply_volume(base_audio, original_video_volume, "Source audio", video_id)
        base_audio = base_audio.set_frame_rate(48000).set_channels(2)
        base_audio = _mask_source_windows(base_audio, source_mute_windows, window_start)
        if background_music_path:
            start = max(window_start, background_music_start_ms)
            end = min(window_end, background_music_start_ms + (
                background_music_duration_ms if background_music_duration_ms is not None else video_dur_ms))
            if end > start:
                music = _decode_window(background_music_path,
                    background_music_source_in_ms + start - background_music_start_ms,
                    end - start, cancellation_id, loop=background_music_loop)
                music = _apply_volume(music, background_music_volume, "Background music", video_id)
                music = _window_fades(music, start - background_music_start_ms,
                    background_music_duration_ms or video_dur_ms,
                    background_music_fade_in_ms, background_music_fade_out_ms)
                if ducking_enabled:
                    music = _duck_music(music, [
                        (int(float(item.get("start", 0)) * 1000) - start,
                         int(float(item.get("end", 0)) * 1000) - start)
                        for item in segments if bool(item.get("_voice_enabled", True))
                    ], ducking_reduction_db, ducking_attack_ms, ducking_release_ms)
                base_audio = base_audio.overlay(music, position=start - window_start)
    elif base_cache_hit:
        base_audio = AudioSegment.from_file(prepared_base_audio_path).set_frame_rate(48000).set_channels(2)
        log_to_video(video_id, f"Reusing prepared preview audio base: {prepared_base_audio_path}")
    elif background_audio_path:
        if not os.path.exists(background_audio_path) or os.path.getsize(background_audio_path) <= 0:
            raise FileNotFoundError(f"Required original/background audio track is missing: {background_audio_path}")
        log_to_video(video_id, f"Loading background/original audio track: {background_audio_path}")
        try:
            bg_audio = AudioSegment.from_file(background_audio_path)
            bg_audio = _apply_volume(bg_audio, original_video_volume, "Source audio", video_id)
            bg_audio = _fade_clip(
                bg_audio,
                original_audio_fade_in_ms,
                original_audio_fade_out_ms,
            )
            base_audio = bg_audio.set_frame_rate(48000).set_channels(2)
            log_to_video(video_id, f"Original/background audio loaded and pre-processed. Duration: {len(base_audio)}ms")
        except Exception as exc:
            if require_background_audio:
                raise RuntimeError(f"Could not load required original/background audio track: {exc}") from exc
            base_audio = AudioSegment.silent(duration=video_dur_ms, frame_rate=48000).set_channels(2)
            log_to_video(video_id, "Source has no decodable audio; using a silent base layer.")
    else:
        base_audio = AudioSegment.silent(duration=video_dur_ms, frame_rate=48000).set_channels(2)

    if background_audio_path and not base_cache_hit and range_ms is None:
        if original_audio_duration_ms is not None:
            base_audio = base_audio[:max(0, int(original_audio_duration_ms))]
        if original_audio_start_ms > 0:
            base_audio = AudioSegment.silent(
                duration=int(original_audio_start_ms), frame_rate=48000,
            ) + base_audio

    # The final audio must always match the video. Source tracks can occasionally
    # be a few milliseconds longer than the video container reports.
    base_audio = base_audio[:output_duration_ms]
    if len(base_audio) < output_duration_ms:
        base_audio += AudioSegment.silent(
            duration=output_duration_ms - len(base_audio),
            frame_rate=48000,
        )
    if range_ms is None and not base_cache_hit:
        base_audio = _mask_source_windows(base_audio, source_mute_windows, 0)

    # The user-selected track never enters Demucs.  AudioSegment decodes both
    # audio and video containers through FFmpeg, so MP3, MP4 and other
    # FFmpeg-supported formats follow the same safe final-mix path.
    if background_music_path and not base_cache_hit and range_ms is None:
        if not os.path.isfile(background_music_path) or os.path.getsize(background_music_path) <= 0:
            raise FileNotFoundError(f"Required background music track is missing: {background_music_path}")
        try:
            music = AudioSegment.from_file(background_music_path)
            music = music[max(0, int(background_music_source_in_ms)):]
            music_duration = max(
                0,
                min(
                    video_dur_ms - max(0, int(background_music_start_ms)),
                    int(background_music_duration_ms)
                    if background_music_duration_ms is not None
                    else video_dur_ms,
                ),
            )
            if background_music_loop:
                music = _fit_to_duration(music, music_duration)
            else:
                music = music[:music_duration]
            music = music.set_frame_rate(48000).set_channels(2)
            music = _apply_volume(music, background_music_volume, "Background music", video_id)
            music = _fade_clip(
                music,
                background_music_fade_in_ms,
                background_music_fade_out_ms,
            )
            if ducking_enabled:
                voice_ranges = [
                    (
                        max(0, int(float(item.get("start", 0) or 0) * 1000)),
                        max(0, int(float(item.get("end", 0) or 0) * 1000)),
                    )
                    for item in segments
                    if bool(item.get("_voice_enabled", True))
                ]
                # The envelope is expressed in sequence time; translate it to
                # the local music clip before applying it.
                offset = max(0, int(background_music_start_ms))
                music = _duck_music(
                    music,
                    [(start - offset, end - offset) for start, end in voice_ranges],
                    ducking_reduction_db,
                    ducking_attack_ms,
                    ducking_release_ms,
                )
            base_audio = base_audio.overlay(
                music,
                position=max(0, int(background_music_start_ms)),
            )
            log_to_video(video_id, f"Mixed background music: {background_music_path}")
        except Exception as exc:
            raise RuntimeError(f"Could not load background music: {exc}") from exc

    if prepared_base_audio_path and not base_cache_hit:
        cache_directory = os.path.dirname(os.path.abspath(prepared_base_audio_path))
        os.makedirs(cache_directory, exist_ok=True)
        cache_handle, staged_cache = tempfile.mkstemp(
            prefix=".audio-base-",
            suffix=".wav",
            dir=cache_directory,
        )
        os.close(cache_handle)
        try:
            exported_cache = base_audio[:video_dur_ms].export(
                staged_cache,
                format="wav",
                parameters=["-ac", "2", "-ar", "48000", "-c:a", "pcm_s24le"],
            )
            exported_cache.close()
            check_cancellation(cancellation_id)
            if os.path.getsize(staged_cache) <= 44:
                raise RuntimeError("Prepared audio-base cache is empty.")
            _replace_exported_audio(staged_cache, prepared_base_audio_path)
            staged_cache = ""
        finally:
            if staged_cache:
                try:
                    os.remove(staged_cache)
                except FileNotFoundError:
                    pass
    
    arguments = (segments, voice_parts_dir, video_id, cancellation_id, video_dur_ms,
                 window_start, window_end, output_duration_ms, output_wav_path, tts_volume, require_voice_parts,
                 added_audio_layers, (ducking_reduction_db, ducking_attack_ms, ducking_release_ms))
    if range_ms is None and output_duration_ms >= 120000:
        from haizflow.pipeline.disk_audio_mix import DiskAudioMix

        directory = os.path.dirname(os.path.abspath(output_wav_path))
        os.makedirs(directory, exist_ok=True)
        with DiskAudioMix(base_audio, directory, cancellation_id) as accumulator:
            del base_audio
            if "bg_audio" in locals():
                del bg_audio
            if "music" in locals():
                del music
            return _finish_audio_timeline(accumulator, *arguments, fit_voice_to_slots=fit_voice_to_slots)
    return _finish_audio_timeline(base_audio, *arguments, fit_voice_to_slots=fit_voice_to_slots)


def _finish_audio_timeline(base_audio, segments, voice_parts_dir, video_id, cancellation_id,
                           video_dur_ms, window_start, window_end, output_duration_ms,
                           output_wav_path, tts_volume, require_voice_parts, added_audio_layers=(),
                           added_ducking=(-12.0, 180, 420), *, fit_voice_to_slots=False):
    from haizflow.services.manual_automation import points

    speech = None
    for clip, asset in added_audio_layers:
        volume_points = points(clip) if clip.kind == "audio" else []
        start = max(window_start, clip.start_ms)
        end = min(window_end, clip.start_ms + clip.duration_ms)
        # Keep decode allocations bounded even for long imported files.
        for part_start in range(start, end, 30_000):
            offset = part_start - clip.start_ms
            source_offset = clip.source_in_ms + offset
            looping = clip.kind == "audio" and clip.loop and asset.duration_ms > 0
            if looping:
                source_offset %= asset.duration_ms
            samples = _decode_window(asset.path, source_offset,
                min(30_000, end - part_start), cancellation_id, loop=looping)
            if not len(samples):
                continue
            duck = bool(clip.metadata.get("duck_with_voice"))
            if duck and speech is None:
                speech = [(round(float(item["start"]) * 48_000), round(float(item["end"]) * 48_000))
                          for item in segments if bool(item.get("_voice_enabled", True))]
            if volume_points:
                pcm = np.asarray(samples.get_array_of_samples()).reshape(-1, samples.channels)
                rate = samples.frame_rate
                offset_frames = offset * rate // 1000
                gain = gain_curve(volume_points, offset_frames, len(pcm), rate)
                apply_fades(gain, offset_frames, clip.duration_ms * rate // 1000,
                            clip.fade_in_ms * rate // 1000, clip.fade_out_ms * rate // 1000)
                if duck:
                    reduction, attack, release = added_ducking
                    gain *= ducking_envelope(part_start * 48, len(pcm), speech,
                                             10 ** (reduction / 20), attack * 48, release * 48)
                limits = np.iinfo(pcm.dtype)
                samples = samples._spawn(np.clip(pcm * gain[:, None], limits.min, limits.max).astype(pcm.dtype).tobytes())
            else:
                if clip.volume_percent <= 0:
                    continue
                samples = samples + 20 * math.log10(clip.volume_percent / 100)
                samples = _window_fades(samples, offset, clip.duration_ms, clip.fade_in_ms, clip.fade_out_ms)
                if duck:
                    reduction, attack, release = added_ducking
                    pcm = np.asarray(samples.get_array_of_samples()).reshape(-1, samples.channels)
                    gain = ducking_envelope(part_start * 48, len(pcm), speech,
                                            10 ** (reduction / 20), attack * 48, release * 48)
                    samples = samples._spawn(np.rint(pcm.astype(np.float64) * gain[:, None]).astype(pcm.dtype).tobytes())
            base_audio = base_audio.overlay(samples, position=part_start - window_start)
    total = len(segments)
    for idx, seg in enumerate(segments, 1):
        if not bool(seg.get("_voice_enabled", True)):
            continue
        part_filename = f"voice_{idx:04d}.mp3"
        part_path = os.path.join(voice_parts_dir, part_filename)
        
        if not os.path.exists(part_path) or os.path.getsize(part_path) == 0:
            if not require_voice_parts:
                continue
            raise RuntimeError(f"Missing or empty generated voice segment {idx}: {part_filename}")
            
        start_ms = max(0, round(seg["start"] * 1000))
        
        if start_ms >= video_dur_ms:
            log_to_video(video_id, f"[{idx}/{total}] Skipping TTS: its slot starts after the video ends.")
            continue
        
        # Keep the dubbed line inside the source actor's spoken window. The
        # next start remains a hard boundary for malformed/overlapping timing.
        segment_end_ms = int(float(seg.get("end", seg["start"])) * 1000)
        if idx < total:
            next_start_ms = int(segments[idx]["start"] * 1000)
        else:
            next_start_ms = video_dur_ms
            
        # Keep each line anchored to its original timestamp. A long translation
        # must not push every following line later and create a cascade of cuts.
        slot_end_ms = min(video_dur_ms, int(seg["_voice_slot_end_ms"])) if (
            fit_voice_to_slots and "_voice_slot_end_ms" in seg
        ) else _segment_slot_end_ms(
            start_ms,
            segment_end_ms,
            next_start_ms,
            video_dur_ms,
            is_last=idx == total,
        )
        available_dur = slot_end_ms - start_ms
        if available_dur <= 0 or slot_end_ms <= window_start or start_ms >= window_end:
            log_to_video(video_id, f"[{idx}/{total}] Skipping TTS: no available timeline slot.")
            continue
        
        try:
            check_cancellation(cancellation_id)
            tts_segment = AudioSegment.from_file(part_path)
            # Trim leading/trailing silence from the generated TTS audio to remove delay/gaps
            tts_segment = trim_silence(tts_segment)
            clip_volume = int(seg.get("_voice_volume_percent", tts_volume))
            tts_segment = _apply_volume(tts_segment, clip_volume, "TTS", video_id)
            tts_dur = len(tts_segment)
            
            # Fit speech with FFmpeg's pitch-preserving atempo filter. Unlike
            # slicing an AudioSegment, this keeps the end of every spoken line.
            stretch = fit_voice_to_slots and bool(seg.get("_voice_stretch", seg.get("fit_voice_to_timing")))
            if stretch and tts_dur > 0:
                target = fitted_speech_duration_ms(tts_dur, available_dur, stretch=True)
                tts_segment = fit_tempo_to_duration(tts_segment, target, voice_parts_dir, cancellation_id,
                                                    allow_slowdown=True)
            elif tts_dur > available_dur:
                speed_factor = tts_dur / available_dur
                log_to_video(
                    video_id,
                    f"[{idx}/{total}] TTS overran its {available_dur}ms source-speech window. "
                    f"Applying pitch-preserving tempo {speed_factor:.2f}x without trimming.",
                )
                tts_segment = compress_to_fit(tts_segment, available_dur, voice_parts_dir, cancellation_id)

            tts_segment = _fade_clip(
                tts_segment,
                int(seg.get("_voice_fade_in_ms", 0) or 0),
                int(seg.get("_voice_fade_out_ms", 0) or 0),
            )
            offset = max(0, window_start - start_ms)
            tts_segment = tts_segment[offset:max(offset, window_end - start_ms)]
            base_audio = base_audio.overlay(tts_segment, position=max(0, start_ms - window_start))
        except Exception as exc:
            raise RuntimeError(f"Failed to overlay required voice segment {idx} ({part_filename}): {exc}") from exc

    # Publish the stereo production mix atomically for safe resume.
    check_cancellation(cancellation_id)
    output_directory = os.path.dirname(os.path.abspath(output_wav_path))
    os.makedirs(output_directory, exist_ok=True)
    handle, temporary_path = tempfile.mkstemp(
        prefix=".audio-timeline-",
        suffix=".wav",
        dir=output_directory,
    )
    os.close(handle)
    try:
        from haizflow.pipeline.disk_audio_mix import DiskAudioMix

        if isinstance(base_audio, DiskAudioMix):
            exported_timeline = base_audio.export(temporary_path, output_duration_ms)
        else:
            exported_timeline = base_audio[:output_duration_ms].export(
                temporary_path,
                format="wav",
                parameters=["-ac", "2", "-ar", "48000", "-c:a", "pcm_s24le"],
            )
        exported_timeline.close()
        check_cancellation(cancellation_id)
        if os.path.getsize(temporary_path) <= 44:
            raise RuntimeError("Audio timeline export produced an empty WAV file.")
        _replace_exported_audio(temporary_path, output_wav_path)
        temporary_path = ""
    finally:
        if temporary_path:
            try:
                os.remove(temporary_path)
            except FileNotFoundError:
                pass
    log_to_video(video_id, f"Successfully exported dubbed audio to: {output_wav_path}")
