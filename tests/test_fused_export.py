"""Real FFmpeg coverage for single-pass quality/speed and constant OCR masks."""

import json
import subprocess
from unittest.mock import Mock

import numpy as np
import pytest

from haizflow.pipeline import render, sequence_compiler
from haizflow.schemas.editor import EditorAsset, EditorClip, EditorDocument, EditorSequence, EditorTrack
from haizflow.schemas.video import CropSettings, SubtitleStyle
from haizflow.utils.ffmpeg import _binary, get_video_dimensions, get_video_duration
from haizflow.schemas.editor import SourceEditDecision


def ffmpeg(*args):
    return subprocess.run([_binary("ffmpeg"), "-y", "-v", "error", *args],
                          capture_output=True, check=True, timeout=45).stdout


@pytest.mark.parametrize("speed", [1, 2])
@pytest.mark.parametrize("overlay_audio", [False, True])
def test_source_edits_and_overlays_share_the_final_encoder(media, tmp_path, monkeypatch, speed, overlay_audio):
    source, voice, subtitles = media
    asset = tmp_path / ("overlay.mp4" if overlay_audio else "overlay.bmp")
    if overlay_audio:
        ffmpeg("-f", "lavfi", "-i", "color=red:size=24x24:rate=20:duration=2",
               "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2",
               "-c:v", "libx264", "-c:a", "aac", "-shortest", str(asset))
    else:
        ffmpeg("-f", "lavfi", "-i", "color=red:size=24x24", "-frames:v", "1", str(asset))
    document = EditorDocument(video_id="fused-editor", sequence=EditorSequence(
        source_asset_id="source", duration_ms=1600, edit_decisions=[
            SourceEditDecision(decision_id="a", source_start_ms=1400, source_end_ms=1900, sequence_start_ms=0),
            SourceEditDecision(decision_id="b", source_start_ms=0, source_end_ms=600, sequence_start_ms=700)]),
        tracks=[EditorTrack(track_id="overlays", kind="overlay", name="Overlays")],
        assets=[EditorAsset(asset_id="source", kind="source", name="Source", path=str(source), width=192, height=108),
                EditorAsset(asset_id="mark", kind="video" if overlay_audio else "image", name="Mark", path=str(asset))],
        clips=[EditorClip(clip_id="mark", track_id="overlays", kind="video" if overlay_audio else "image",
                          asset_id="mark", duration_ms=1000)])
    original, commands = subprocess.Popen, []
    def capture(command, **kwargs):
        commands.append(command)
        return original(command, **kwargs)
    monkeypatch.setattr(render.subprocess, "Popen", capture)
    output = tmp_path / "fused-edits.mp4"
    render.render_video(str(source), str(voice), str(subtitles), str(output), "keep_ratio", SubtitleStyle(),
                        CropSettings(), "fused-editor", editor_document=document, output_speed=speed)
    encodes = [command for command in commands if "-c:v" in command]
    assert len(encodes) == 1
    graph = encodes[0][encodes[0].index("-filter_complex") + 1]
    assert "concat=n=2:v=1:a=0" in graph and "overlay=x=" in graph
    assert get_video_duration(str(output)) == pytest.approx(1.6 / speed, abs=.12)
    assert get_video_dimensions(str(output)) == (192, 108)
    if overlay_audio:
        assert "[1:a]" in graph and "[3:a]" not in graph
        assert "-af" not in encodes[0] if speed != 1 else True
    assert not list(tmp_path.glob("sequence-source*"))


@pytest.fixture
def media(tmp_path, monkeypatch):
    source, voice, subtitles = [tmp_path / name for name in ("source.mp4", "voice.wav", "subtitles.srt")]
    ffmpeg("-f", "lavfi", "-i", "color=blue:size=192x108:rate=20:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source))
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2", "-ac", "2", str(voice))
    subtitles.write_text("1\n00:00:00,600 --> 00:00:01,200\nTest\n", encoding="utf-8")
    monkeypatch.setattr(render, "log_to_video", Mock())
    monkeypatch.setattr(render, "preferred_video_encoder", lambda *_: ("libx264", ["-preset", "ultrafast", "-crf", "18"]))
    return source, voice, subtitles


@pytest.mark.parametrize("preset", ["source", "720p", "1080p", "1080p-high", "2160p"])
@pytest.mark.parametrize("speed", [.5, 1, 2, 3])
def test_fused_render_one_encode_correct_dimensions_duration_and_pitch(media, tmp_path, monkeypatch, preset, speed):
    source, voice, subtitles = media
    original = subprocess.Popen
    commands = []

    def capture(command, **kwargs):
        commands.append(command)
        return original(command, **kwargs)

    monkeypatch.setattr(render.subprocess, "Popen", capture)
    progress, output = [], tmp_path / "output.mp4"
    render.render_video(str(source), str(voice), str(subtitles), str(output), "keep_ratio", SubtitleStyle(),
        CropSettings(), "fused-test", export_preset=preset, output_speed=speed, progress_callback=progress.append)
    assert len([command for command in commands if "-c:v" in command]) == 1
    assert get_video_dimensions(str(output)) == (192, 108)  # Never upscale a small source to 4K.
    assert abs(get_video_duration(str(output)) - 2 / speed) < .1
    assert progress == sorted(progress) and progress[-1] == 1
    samples = np.frombuffer(ffmpeg("-i", str(output), "-vn", "-ac", "1", "-ar", "48000",
        "-f", "f32le", "pipe:1"), np.float32)
    samples = samples[4800:-4800]
    dominant = np.fft.rfftfreq(len(samples), 1 / 48000)[np.argmax(np.abs(np.fft.rfft(samples)))]
    assert abs(dominant - 440) < 3


def test_4k_source_is_scaled_to_hd_in_first_encode(tmp_path, monkeypatch):
    source, voice, subtitles, output = [tmp_path / name for name in ("4k.mp4", "voice.wav", "subtitles.srt", "hd.mp4")]
    ffmpeg("-f", "lavfi", "-i", "color=blue:size=3840x2160:rate=5:duration=2", "-c:v", "libx264",
           "-preset", "ultrafast", str(source))
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2", str(voice))
    subtitles.write_text("1\n00:00:00,000 --> 00:00:01,000\nTest\n", encoding="utf-8")
    original, commands = subprocess.Popen, []

    def capture(command, **kwargs):
        commands.append(command)
        return original(command, **kwargs)

    monkeypatch.setattr(render.subprocess, "Popen", capture)
    monkeypatch.setattr(render, "log_to_video", Mock())
    render.render_video(str(source), str(voice), str(subtitles), str(output), "keep_ratio", SubtitleStyle(),
        CropSettings(), "4k-test", export_preset="1080p-high", output_speed=2)
    encodes = [command for command in commands if "-c:v" in command and "4k.mp4" in command]
    assert len(encodes) == 1
    assert "scale=1920:1080:flags=lanczos" in encodes[0][encodes[0].index("-vf") + 1]
    assert get_video_dimensions(str(output)) == (1920, 1080)
    assert get_video_duration(str(output)) == pytest.approx(1, abs=.2)


def test_fused_caption_clock_is_changed_only_after_drawing(media, tmp_path):
    source, voice, subtitles = media
    output = tmp_path / "clock.mp4"
    render.render_video(str(source), str(voice), str(subtitles), str(output), "keep_ratio", SubtitleStyle(),
        CropSettings(), "clock-test", output_speed=2)

    def white_pixels(at):
        frame = np.frombuffer(ffmpeg("-ss", str(at), "-i", str(output), "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"), np.uint8).reshape(108, 192, 3)
        return np.count_nonzero((frame[:, :, 0] > 150) & (frame[:, :, 1] > 150))

    assert white_pixels(.1) < 5
    assert white_pixels(.4) > 15
    assert white_pixels(.8) < 5


def test_fused_visual_transform_is_evaluated_before_output_speed(media, tmp_path):
    from haizflow.services import manual_images, manual_position

    source, voice, subtitles = media
    asset = tmp_path / "shape.png"
    ffmpeg("-f", "lavfi", "-i", "color=red:s=48x32", "-frames:v", "1", str(asset))
    doc = EditorDocument(video_id="transform-fused", sequence=EditorSequence(duration_ms=2000))
    manual_images.add_visual(doc, EditorAsset(asset_id="shape", kind="image", path=str(asset),
                                             width=48, height=32), 100)
    clip = doc.clips[0]
    manual_position.set_point(clip, 200, {"rotation_degrees": 0, "scale_x_percent": 65, "opacity_percent": 100})
    manual_position.set_point(clip, 1400, {"rotation_degrees": 90, "scale_x_percent": 150, "opacity_percent": 30})
    output = tmp_path / "transform-fused.mp4"
    render.render_video(str(source), str(voice), str(subtitles), str(output), "keep_ratio", SubtitleStyle(),
                        CropSettings(), "transform-fused", editor_document=doc, output_speed=2)

    def frame(at):
        return np.frombuffer(ffmpeg("-ss", str(at), "-i", str(output), "-frames:v", "1",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"), np.uint8).reshape(108, 192, 3)

    first, last = frame(.1), frame(.75)
    assert first[54, 96, 0] > 210
    assert int(last[54, 96, 0]) == pytest.approx(76, abs=20)
    y, x = np.where(last[:, :, 0] > 45)
    assert np.ptp(y) > np.ptp(x) + 8


def test_fused_portrait_title_uses_output_canvas_and_original_clock(media, tmp_path):
    from haizflow.schemas.editor import EditorDocument, EditorSequence
    from haizflow.services import manual_titles

    source, voice, subtitles = media
    doc = EditorDocument(video_id="title-fused", sequence=EditorSequence(duration_ms=2000))
    manual_titles.put_title(doc, {"text": "PHẦN 2", "start_ms": 400, "end_ms": 1100,
                                  "x": 42, "y": 18, "size": 65, "color": "#F000E0"})
    output = tmp_path / "portrait-title.mp4"
    render.render_video(str(source), str(voice), str(subtitles), str(output), "blur_background_9_16",
        SubtitleStyle(), CropSettings(), "title-fused", export_preset="720p", output_speed=2,
        editor_document=doc)

    def title_pixels(at):
        frame = np.frombuffer(ffmpeg("-ss", str(at), "-i", str(output), "-frames:v", "1",
                                    "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"), np.uint8).reshape(1280, 720, 3)
        return np.where((frame[:, :, 0] > 160) & (frame[:, :, 1] < 70) & (frame[:, :, 2] > 140))

    assert len(title_pixels(.1)[0]) < 5
    y, x = title_pixels(.35)
    assert len(x) > 100
    assert x.mean() == pytest.approx(720 * .42, abs=22)
    assert y.mean() == pytest.approx(1280 * .18, abs=30)
    assert len(title_pixels(.8)[0]) < 5


@pytest.mark.parametrize("mode", ["blur_background_9_16", "tiktok_9_16_crop"])
def test_portrait_patch_and_image_watermark_fuse_final_size_speed_in_one_pass(media, tmp_path, monkeypatch, mode):
    source, voice, subtitles = media
    image, output = tmp_path / "mark.bmp", tmp_path / "portrait.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=red:size=24x24", "-frames:v", "1", str(image))
    original, commands = subprocess.Popen, []

    def capture(command, **kwargs):
        commands.append(command)
        return original(command, **kwargs)

    monkeypatch.setattr(render.subprocess, "Popen", capture)
    region = {"x_percent": 10, "y_percent": 70, "width_percent": 80, "height_percent": 15}
    render.render_video(str(source), str(voice), str(subtitles), str(output), mode, SubtitleStyle(), CropSettings(),
        "portrait-fused", region, export_preset="720p", output_speed=2,
        watermark_kind="image", watermark_image_path=str(image))
    encodes = [command for command in commands if "-c:v" in command]
    assert len(encodes) == 1
    graph = encodes[0][encodes[0].index("-filter_complex") + 1]
    assert "scale=720:1280:flags=lanczos" in graph
    assert "setpts=(PTS-STARTPTS)/2.000000" in graph
    assert "alphamerge" in graph and "geq=r=" not in graph
    assert get_video_dimensions(str(output)) == (720, 1280)
    assert get_video_duration(str(output)) == pytest.approx(1, abs=.1)


@pytest.mark.parametrize("kind", ["text", "image", "video"])
@pytest.mark.parametrize("moving", [True, False])
def test_watermark_motion_matches_rendered_pixels(media, tmp_path, kind, moving):
    source, voice, subtitles = media
    output = tmp_path / "motion.mp4"
    kwargs = dict(watermark_kind=kind, watermark_moving=moving, watermark_opacity_percent=100)
    if not moving:
        kwargs["watermark_position"] = {"x_percent": 15, "y_percent": 20}
    if kind == "image":
        image = tmp_path / "mark.bmp"
        ffmpeg("-f", "lavfi", "-i", "color=red:size=24x24", "-frames:v", "1", str(image))
        kwargs["watermark_image_path"] = str(image)
    elif kind == "video":
        clip = tmp_path / "mark.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=red:size=24x24:rate=20:duration=2",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip))
        kwargs["watermark_video_path"] = str(clip)
    render.render_video(str(source), str(voice), str(subtitles), str(output), "keep_ratio", SubtitleStyle(),
                        CropSettings(), "watermark-motion", watermark_text="TEST", **kwargs)
    positions = []
    for at in (.1, 1.6):
        frame = np.frombuffer(ffmpeg("-ss", str(at), "-i", str(output), "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"), np.uint8).reshape(108, 192, 3)
        mask = ((frame[:, :, 0] > 170) & (frame[:, :, 1] > 170)) if kind == "text" else (
            (frame[:, :, 0] > 170) & (frame[:, :, 1] < 80))
        y, x = np.where(mask)
        assert len(x) > 10
        positions.append((x.mean(), y.mean()))
    distance = np.linalg.norm(np.subtract(*positions))
    assert distance > 3 if moving else distance < 1
    if not moving:
        assert positions[0][0] < 70 and positions[0][1] < 50, positions


def test_constant_patch_mask_matches_existing_feather_on_first_and_last_frames():
    decoded = []
    for static in (False, True):
        prefix = render._subtitle_patch_prefix((12, 68, 104, 18), 128, 96, static_mask=static)
        raw = ffmpeg("-f", "lavfi", "-i", "testsrc2=size=128x96:rate=10:duration=2",
            "-filter_complex", prefix + "[source_without_original]null[out]", "-map", "[out]",
            "-frames:v", "20", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1")
        decoded.append(np.frombuffer(raw, np.uint8).reshape(20, 96, 128, 3).astype(np.int16))
    for index in (0, 10, 19):
        assert np.mean(np.abs(decoded[0][index] - decoded[1][index])) < 3
        # The copied patch keeps following moving source pixels, not frame 1.
    assert not np.array_equal(decoded[1][0, 70:80], decoded[1][-1, 70:80])


@pytest.mark.parametrize("speed", [.5, 2])
def test_overlay_pass_fuses_speed_and_keeps_audio(media, tmp_path, monkeypatch, speed):
    source, _voice, _subtitles = media
    image = tmp_path / "overlay.bmp"
    ffmpeg("-f", "lavfi", "-i", "color=red:size=24x24", "-frames:v", "1", str(image))
    base = tmp_path / "base.mp4"
    ffmpeg("-i", str(source), "-i", str(_voice), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", str(base))
    document = EditorDocument(video_id="overlay-fused", sequence=EditorSequence(duration_ms=2000),
        tracks=[EditorTrack(track_id="overlays", kind="overlay", name="Overlay")],
        assets=[EditorAsset(asset_id="img", kind="image", path=str(image), width=24, height=24)],
        clips=[EditorClip(clip_id="img", track_id="overlays", kind="image", asset_id="img", start_ms=500, duration_ms=1000)])
    output, commands = tmp_path / "overlaid.mp4", []
    original = subprocess.Popen

    def capture(command, **kwargs):
        commands.append(command)
        return original(command, **kwargs)

    monkeypatch.setattr(sequence_compiler.subprocess, "Popen", capture)
    sequence_compiler.apply_overlays(str(base), str(output), document, "overlay-test", export_preset="source", output_speed=speed)
    assert len([command for command in commands if "-c:v" in command]) == 1
    assert get_video_duration(str(output)) == pytest.approx(2 / speed, abs=.1)
    info = json.loads(subprocess.check_output([_binary("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(output)]))
    durations = [float(stream["duration"]) for stream in info["streams"] if stream["codec_type"] in {"audio", "video"}]
    assert max(durations) - min(durations) < .1


@pytest.mark.parametrize("window", [False, True])
def test_watermark_can_cross_inserted_image_in_full_and_range_exports(media, tmp_path, window):
    from haizflow.services import manual_images

    source, voice, subtitles = media
    insert, watermark = tmp_path / "insert.png", tmp_path / "watermark.png"
    for color, path in (("lime", insert), ("red", watermark)):
        ffmpeg("-f", "lavfi", "-i", f"color={color}:size=28x28", "-frames:v", "1", str(path))
    doc = EditorDocument(video_id="stack-export", sequence=EditorSequence(duration_ms=2000),
        tracks=[EditorTrack(track_id="overlays", kind="overlay", name="Watermark", order=20)],
        clips=[EditorClip(clip_id="watermark-1", track_id="overlays", kind="image", duration_ms=2000)])
    clip_id = manual_images.add_visual(doc, EditorAsset(asset_id="insert", kind="image", name="Insert",
        path=str(insert), width=28, height=28), 300)
    frames = []
    for front in (False, True):
        if front:
            manual_images.move_relative(doc, "overlays", clip_id, True)
        out = tmp_path / f"stack-{front}.mp4"
        render.render_video(str(source), str(voice), str(subtitles), str(out), "keep_ratio", SubtitleStyle(),
            CropSettings(), "stack-export", watermark_kind="image", watermark_image_path=str(watermark),
            watermark_opacity_percent=100, watermark_moving=False,
            watermark_position={"x_percent": 50, "y_percent": 50}, editor_document=doc,
            **({"source_start_seconds": .5, "source_duration_seconds": 1, "subtitle_timeline_offset_seconds": .5}
               if window else {}))
        assert get_video_duration(str(out)) == pytest.approx(1 if window else 2, abs=.08)
        raw = ffmpeg("-ss", "0.4", "-i", str(out), "-frames:v", "1",
                     "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1")
        frames.append(np.frombuffer(raw, np.uint8).reshape(108, 192, 3)[54, 96].tolist())
    assert frames[0][1] > 180 and frames[0][0] < 65, frames
    assert frames[1][0] > 180 and frames[1][1] < 65, frames


@pytest.mark.parametrize("window", [False, True])
@pytest.mark.parametrize("kind", ["image", "video"])
def test_subtitle_track_can_render_above_an_inserted_overlay(media, tmp_path, window, kind):
    from haizflow.services import manual_images

    source, voice, subtitles = media
    insert = tmp_path / ("solid.png" if kind == "image" else "solid.mp4")
    if kind == "image":
        ffmpeg("-f", "lavfi", "-i", "color=lime:size=64x64", "-frames:v", "1", str(insert))
    else:
        ffmpeg("-f", "lavfi", "-i", "color=lime:size=64x64:rate=20:duration=2", "-c:v", "libx264", str(insert))
    doc = EditorDocument(video_id="subtitle-stack", sequence=EditorSequence(duration_ms=2000),
        tracks=[EditorTrack(track_id="subtitles", kind="subtitle", name="Subtitles", order=10)])
    key = manual_images.add_visual(doc, EditorAsset(asset_id="insert", kind=kind, name="Solid",
        path=str(insert), width=64, height=64, duration_ms=2000), 0)
    doc.clips[0].transform.position_x_percent = doc.clips[0].transform.position_y_percent = 50
    doc.clips[0].transform.scale_x_percent = doc.clips[0].transform.scale_y_percent = 500
    white_pixels = []
    for front in (False, True):
        if front:
            manual_images.move_relative(doc, "subtitles", key, True)
        out = tmp_path / f"subtitle-front-{front}.mp4"
        render.render_video(str(source), str(voice), str(subtitles), str(out), "keep_ratio",
            SubtitleStyle(text_color="#FFFFFF", karaoke_color="#FFFFFF"), CropSettings(), "subtitle-stack",
            editor_document=doc,
            **({"source_start_seconds": .5, "source_duration_seconds": 1, "subtitle_timeline_offset_seconds": .5}
               if window else {}))
        raw = ffmpeg("-ss", "0.4" if window else "0.9", "-i", str(out), "-frames:v", "1",
                     "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1")
        frame = np.frombuffer(raw, np.uint8).reshape(108, 192, 3)
        white_pixels.append(int(np.count_nonzero((frame > 165).all(axis=-1))))
    assert white_pixels[0] == 0 and white_pixels[1] >= 5, white_pixels


def test_manual_and_auto_do_not_call_extra_finishing_encoder():
    # Guard the production entry points, not just the isolated renderer API.
    import inspect
    from haizflow.pipeline import manual_tools, process_video, segment_export

    for function in (manual_tools._run_export, segment_export.render_segment):
        assert "finish_export_resolution(" not in inspect.getsource(function)
    assert "finish_export_resolution(" not in inspect.getsource(process_video)
