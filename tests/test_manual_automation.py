import json
import subprocess

import numpy as np
import pytest

from haizflow.desktop.editor_preview_controller import EditorPreviewController
from haizflow.desktop.manual_preview_audio_controller import mix_frames
from haizflow.pipeline.audio_timeline import build_audio_timeline
from haizflow.pipeline.process_registry import clean_video, start_video
from haizflow.pipeline.render import _ordered_subtitle_removal_prefix
from haizflow.schemas.editor import EditorAsset, EditorClip, EditorDocument, EditorSequence
from haizflow.services import manual_automation, manual_media_layers
from haizflow.utils.ffmpeg import _binary


def ffmpeg(*args):
    return subprocess.run([_binary("ffmpeg"), "-nostdin", "-y", "-v", "error", *map(str, args)],
                          capture_output=True, check=True).stdout


def test_points_retime_on_trim_and_keep_the_join_pose():
    clip = EditorClip(clip_id="sound", kind="audio", track_id="manual-audio-test",
                      start_ms=300, duration_ms=2000, volume_percent=80)
    manual_automation.set_point(clip, 400, {"volume_percent": 10})
    manual_automation.set_point(clip, 1400, {"volume_percent": 110})
    old = clip.model_copy(deep=True)
    clip.start_ms, clip.duration_ms = 650, 500
    manual_automation.retime_after_trim(clip, old)
    assert manual_automation.points(clip) == [
        {"time_ms": 0, "volume_percent": 35}, {"time_ms": 500, "volume_percent": 85}]
    assert manual_automation.move_point(clip, 650, 800) == 800
    manual_automation.remove_point(clip, 800)
    manual_automation.remove_point(clip, 1150)
    assert not manual_automation.points(clip) and clip.volume_percent == 85


def test_mask_points_load_legacy_sizes_interpolate_resize_and_keep_trim_geometry():
    base = {"x_percent": 5, "y_percent": 5, "width_percent": 20, "height_percent": 12}
    clip = EditorClip(clip_id="mask", kind="ocr", track_id="mask", start_ms=200, duration_ms=1100,
                      metadata={"region": base.copy(), "automation_points": [{"time_ms": 0,
                                                                           "x_percent": 5, "y_percent": 5}]})
    assert manual_automation.points(clip) == [{"time_ms": 0, **base}]
    manual_automation.set_point(clip, 1200, {"x_percent": 90, "y_percent": 80,
                                              "width_percent": 50, "height_percent": 60})
    assert manual_automation.points(clip)[1] == {"time_ms": 1000, "x_percent": 50, "y_percent": 40,
                                                  "width_percent": 50, "height_percent": 60}
    old = clip.model_copy(deep=True)
    clip.start_ms, clip.duration_ms = 700, 200
    manual_automation.retime_after_trim(clip, old)
    assert manual_automation.points(clip)[0] == {"time_ms": 0, "x_percent": 27.5, "y_percent": 22.5,
                                                 "width_percent": 35, "height_percent": 36}
    manual_automation.remove_point(clip, 900)
    manual_automation.remove_point(clip, 700)
    assert clip.metadata["region"]["width_percent"] == 35


@pytest.mark.parametrize("mode,height", [("blur", 18), ("patch", 18), ("patch", 48)])
def test_moving_mask_matches_export_in_a_cached_preview_chunk(tmp_path, mode, height):
    source = tmp_path / "stripes.mkv"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=128x96:rate=8:duration=3",
           "-vf", "drawbox=x=116:y=84:w=12:h=12:color=white:t=fill", "-c:v", "ffv1", source)
    layer = {"region": {"x_percent": 5, "y_percent": 5, "width_percent": 30, "height_percent": height},
             "mode": mode, "live_blur": mode == "blur", "start_ms": 250, "duration_ms": 2500,
             "motion_points": [{"time_ms": 0, "x_percent": 0, "y_percent": 0},
                               {"time_ms": 2250, "x_percent": 70, "y_percent": 100 - height}]}
    payload = {"treatment_layers": [layer]}
    settings = dict(video_id="motion", source_identity={}, crop={}, output_format="keep_ratio",
                    independent_manual_preview=True, remove_original_subtitles=True, removal_mode=mode,
                    watermark_text="", watermark_scale_percent=100, ocr_region=payload, preview_encoding="test")

    def read(region=None, start=0, length=3):
        filters = []
        if region:
            prefix = _ordered_subtitle_removal_prefix(region, 128, 96, mode, start, static_mask=True)
            filters = ["-filter_complex_threads", "1", "-filter_complex", prefix + "[source_without_original]null[out]",
                       "-map", "[out]"]
        data = ffmpeg("-ss", start, "-i", source, *filters, "-t", length, "-threads", "1",
                      "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        return np.frombuffer(data, dtype=np.uint8).reshape(-1, 96, 128, 3)

    full = read(payload)
    original = read()
    chunk = EditorPreviewController._mask_chunk_payload(settings, 1, 1)["ocr_region"]
    np.testing.assert_array_equal(read(chunk, 1, 1), full[8:16])
    delta = np.abs(full.astype(int) - original)
    assert np.array_equal(full[:2], original[:2]) and np.array_equal(full[22:], original[22:])
    assert delta[3, :, :43].mean() > 1 and delta[18, :, 76:].mean() > 1
    assert delta[3, :, 76:].max() == 0 and delta[18, :, :43].max() == 0
    assert delta[21, -8:, -16:].mean() > 0  # The mask can reach the bottom-right edge.


def test_cache_chunk_only_depends_on_its_bracketing_mask_points():
    layer = {"region": {}, "mode": "blur", "start_ms": 0, "duration_ms": 4000,
             "motion_points": [{"time_ms": index * 1000, "x_percent": index * 7, "y_percent": 10}
                               for index in range(4)]}
    settings = dict(video_id="motion", source_identity={}, crop={}, output_format="keep_ratio",
                    independent_manual_preview=True, remove_original_subtitles=True, removal_mode="blur",
                    watermark_text="", watermark_scale_percent=100, ocr_region={"treatment_layers": [layer]},
                    preview_encoding="test")
    before = EditorPreviewController._mask_chunk_payload(settings, 0, 1)
    layer["motion_points"][-1]["x_percent"] = 45
    assert EditorPreviewController._mask_chunk_payload(settings, 0, 1) == before


@pytest.mark.parametrize("mode,last_height", [("blur", 30), ("patch", 30), ("patch", 65)])
def test_resizing_mask_matches_preview_mid_transition_and_at_edges(tmp_path, mode, last_height):
    source = tmp_path / "source.mkv"
    width, height = 120, 96
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=8:duration=3",
           "-vf", "drawbox=x=110:y=86:w=10:h=10:color=white:t=fill", "-c:v", "ffv1", source)
    first = {"x_percent": 5, "y_percent": 8, "width_percent": 14, "height_percent": 12}
    end = {"x_percent": 52, "y_percent": 100-last_height, "width_percent": 48, "height_percent": last_height}
    layer = {"region": first, "mode": mode, "start_ms": 250, "duration_ms": 2500,
             "motion_points": [{"time_ms": 0, **first}, {"time_ms": 2250, **end}],
             "motion_size": {"width_percent": 48, "height_percent": last_height}}
    payload = {"treatment_layers": [layer]}
    settings = dict(video_id="resize", source_identity={}, crop={}, output_format="keep_ratio",
                    independent_manual_preview=True, remove_original_subtitles=True, removal_mode=mode,
                    watermark_text="", watermark_scale_percent=100, ocr_region=payload, preview_encoding="test")

    def read(region=None, start=0, length=3):
        filters = []
        if region:
            prefix = _ordered_subtitle_removal_prefix(region, width, height, mode, start, static_mask=True)
            filters = ["-filter_complex_threads", "1", "-filter_complex", prefix + "[source_without_original]null[out]",
                       "-map", "[out]"]
        raw = ffmpeg("-ss", start, "-i", source, *filters, "-t", length, "-threads", 1,
                     "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        return np.frombuffer(raw, dtype=np.uint8).reshape(-1, height, width, 3)

    full = read(payload)
    chunk = EditorPreviewController._mask_chunk_payload(settings, 1, 1)["ocr_region"]
    np.testing.assert_array_equal(read(chunk, 1, 1), full[8:16])
    original = read()
    delta = np.abs(full.astype(int) - original)
    assert not delta[:2].any() and not delta[22:].any()
    assert not delta[3, :, 44:].any() and not delta[20, :, :50].any()
    assert delta[3, 7:24, 5:30].mean() > 1 and delta[20, -12:, -18:].mean() > 1
    # A patch can copy pixels with the same RGB value; changed-pixel counts
    # are not the mask area. Check expansion without demanding an exact ratio.
    assert np.count_nonzero(delta[20]) > np.count_nonzero(delta[3])


def test_audio_envelope_preview_equals_full_and_range_wav(tmp_path, monkeypatch):
    monkeypatch.setattr("haizflow.pipeline.audio_timeline.log_to_video", lambda *_: None)
    base, tone = tmp_path / "base.mp4", tmp_path / "tone.wav"
    ffmpeg("-f", "lavfi", "-i", "color=black:s=64x64:r=25:d=2", "-c:v", "libx264", base)
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.5", "-ac", "2", tone)
    doc = EditorDocument(video_id="automated-audio", sequence=EditorSequence(duration_ms=2000))
    identifier = manual_media_layers.add_audio(doc, EditorAsset(asset_id="tone", name="tone", kind="audio",
                                                            path=str(tone), duration_ms=1500), 200)
    clip = next(item for item in doc.clips if item.clip_id == identifier)
    clip.volume_percent = 0  # A curve can raise an otherwise silent clip.
    clip.fade_in_ms, clip.fade_out_ms = 300, 350
    for when, gain in [(200, 0), (800, 90), (1400, 30)]:
        manual_automation.set_point(clip, when, {"volume_percent": gain})
    options = dict(require_voice_parts=False, timeline_duration_ms=2000,
                   added_audio_layers=manual_media_layers.audio_layers(doc))
    assert len(options["added_audio_layers"]) == 1
    full, cut = tmp_path / "full.wav", tmp_path / "cut.wav"
    segments = tmp_path / "segments.json"
    segments.write_text(json.dumps([]), encoding="utf-8")
    start_video(doc.video_id)
    try:
        build_audio_timeline(str(segments), str(tmp_path), str(base), str(full), doc.video_id, **options)
        build_audio_timeline(str(segments), str(tmp_path), str(base), str(cut), doc.video_id,
                             range_ms=(453, 1319), **options)
    finally:
        clean_video(doc.video_id)

    def pcm(path):
        return np.frombuffer(ffmpeg("-i", path, "-f", "s16le", "-ac", "2", "-ar", "48000", "-"),
                             dtype="<i2").reshape(-1, 2).astype(int)

    preview = mix_frames([{"id": identifier, "kind": "overlay", "start": 9600, "samples": pcm(tone),
                           "fade_in_frames": 300 * 48, "fade_out_frames": 350 * 48,
                           "volume_points": manual_automation.points(clip)}], 0, 96000, {"overlay": 1})
    preview = np.frombuffer(preview, dtype="<i2").reshape(-1, 2).astype(int)
    rendered = pcm(full)
    assert np.max(np.abs(rendered - preview)) <= 2
    assert np.max(np.abs(rendered[453 * 48:1319 * 48] - pcm(cut))) <= 2
