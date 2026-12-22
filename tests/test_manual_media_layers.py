import json
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest

from haizflow.pipeline.audio_timeline import build_audio_timeline
from haizflow.pipeline.process_registry import clean_video, start_video
from haizflow.pipeline.sequence_compiler import apply_overlays
from haizflow.schemas.editor import EditorDocument, EditorSequence
from haizflow.schemas.video import VideoConfig
from haizflow.services import editor_documents, manual_images, manual_media_layers, video_store
from haizflow.utils.ffmpeg import _binary, get_media_stream_types


def _run(*args):
    return subprocess.check_output([_binary("ffmpeg"), "-nostdin", "-y", "-v", "error", *map(str, args)])


def test_video_audio_import_from_disk_or_library_keeps_only_the_audio(tmp_path, monkeypatch):
    from haizflow.services import media_library

    source, silent = tmp_path / "Music cue.mp4", tmp_path / "Silent.mp4"
    monkeypatch.setattr(video_store, "get_video_dir", lambda _: str(tmp_path / "project"))
    _run("-f", "lavfi", "-i", "color=black:s=64x64:r=25:d=2", "-an", "-c:v", "libx264", silent)
    _run("-i", silent, "-f", "lavfi", "-i", "sine=frequency=400:sample_rate=48000:duration=0.8",
         "-c:v", "copy", "-c:a", "aac", source)
    before = source.read_bytes()
    monkeypatch.setattr(media_library, "LIBRARY_ROOT", tmp_path / "library")
    cue, _ = media_library.add_file(source, threading.Event())
    picked_path = media_library.find_path(cue, "source")
    assert Path(picked_path).read_bytes() == before
    assert not media_library.find_path(cue, "audio")  # Other audio-only pickers remain unchanged.

    doc = EditorDocument(video_id="music", sequence=EditorSequence(duration_ms=2000))
    for path in (source, picked_path):
        asset, has_audio = manual_media_layers.import_media(doc.video_id, path, "audio")
        assert has_audio and asset.kind == "audio" and asset.name == "Music cue"
        assert 790 <= asset.duration_ms <= 840  # The audio stops before the picture.
        assert get_media_stream_types(asset.path) == {"audio"}
        assert Path(asset.path).suffix == ".flac"
        clip_id = manual_media_layers.add_audio(doc, asset, 500)
        assert doc.clips[-1].clip_id == clip_id and doc.clips[-1].start_ms == 500
        assert doc.clips[-1].track_id.startswith("manual-audio-")

    with pytest.raises(manual_media_layers.NoAudioStream):
        manual_media_layers.import_media(doc.video_id, silent, "audio")
    assert source.read_bytes() == before
    assert len(list((tmp_path / "project" / "input" / "editor_assets").iterdir())) == 2


def test_added_audio_headers_reorder_without_editing_the_mix():
    from haizflow.schemas.editor import EditorAsset

    doc = EditorDocument(video_id="audio-order", sequence=EditorSequence(duration_ms=2000))
    a, b = (manual_media_layers.add_audio(doc, EditorAsset(asset_id=name, kind="audio", name=name,
                                                          duration_ms=700), 400) for name in ("one", "two"))
    original = [clip.model_dump() for clip in doc.clips]
    ordered = lambda: [track.track_id for track in sorted(doc.tracks, key=lambda track: track.order)]
    doc.tracks[0].locked = True
    manual_media_layers.move_audio_track(doc, b, a, True)
    assert ordered() == [a, b]
    doc.tracks[0].locked = False
    manual_media_layers.move_audio_track(doc, b, a, True)
    assert ordered() == [b, a]
    assert [clip.model_dump() for clip in doc.clips] == original


def test_imported_audio_loops_and_ducks_with_the_same_timing_in_a_range(tmp_path, monkeypatch):
    from haizflow.desktop.manual_preview_audio_controller import mix_frames

    monkeypatch.setattr(video_store, "get_video_dir", lambda _: str(tmp_path / "project"))
    monkeypatch.setattr("haizflow.pipeline.audio_timeline.log_to_video", lambda *_: None)
    source, music = tmp_path / "main.mp4", tmp_path / "clip.wav"
    _run("-f", "lavfi", "-i", "color=black:s=64x64:r=25:d=3", "-c:v", "libx264", source)
    _run("-f", "lavfi", "-i", "aevalsrc=if(lt(t\\,0.25)\\,0.18*sin(2*PI*400*t)\\,0):s=48000:d=0.5", music)
    doc = EditorDocument(video_id="audio", sequence=EditorSequence(duration_ms=3000))
    asset, _ = manual_media_layers.import_media("audio", music, "audio")
    clip_id = manual_media_layers.add_audio(doc, asset, 200)
    clip = next(item for item in doc.clips if item.clip_id == clip_id)
    manual_media_layers.set_audio_loop(doc, clip, True)
    assert clip.loop and clip.duration_ms == 2800
    clip.metadata["duck_with_voice"] = True
    segments = tmp_path / "segments.json"
    segments.write_text(json.dumps([{"start": 1.2, "end": 1.5}]), encoding="utf-8")
    options = dict(require_voice_parts=False, timeline_duration_ms=3000,
                   added_audio_layers=manual_media_layers.audio_layers(doc))
    full, bounded = tmp_path / "full.wav", tmp_path / "bounded.wav"
    token = "added-loop"
    start_video(token)
    try:
        build_audio_timeline(str(segments), str(tmp_path), str(source), str(full), token, **options)
        build_audio_timeline(str(segments), str(tmp_path), str(source), str(bounded), token,
                             range_ms=(900, 1900), **options)
    finally:
        clean_video(token)

    def pcm(path):
        return np.frombuffer(_run("-i", path, "-ac", 2, "-ar", 48000, "-f", "s16le", "-"),
                             dtype="<i2").reshape(-1, 2).astype(float)

    samples = pcm(full)
    clip_pcm = pcm(music).astype("<i2")
    preview = np.frombuffer(mix_frames([{
        "id": clip_id, "kind": "overlay", "samples": clip_pcm, "start": 9600, "loop": True,
        "duration_frames": 134400, "duck_ranges": [(57600, 72000)], "duck_gain": 10 ** (-12 / 20),
        "duck_attack_frames": 8640, "duck_release_frames": 20160,
    }], 0, 144000, {"overlay": 1}), dtype="<i2").reshape(-1, 2).astype(float)
    peak = lambda at: np.max(np.abs(samples[round(at * 48000):round((at + .05) * 48000)]))
    assert peak(.22) > 3000 and peak(.73) > 3000
    assert peak(.50) < 10
    assert peak(1.24) < .35 * peak(.22)
    assert np.max(np.abs(pcm(bounded) - samples[43200:91200])) <= 6
    assert np.max(np.abs(preview - samples)) <= 6
    manual_media_layers.set_audio_loop(doc, clip, False)
    assert not clip.loop and clip.duration_ms == 500


def test_imported_audio_has_an_editable_timeline_row_after_reopening(tmp_path, monkeypatch):
    monkeypatch.setattr(video_store, "_project_video_dir", lambda *_: str(tmp_path))
    monkeypatch.setattr(video_store, "get_video_dir", lambda *_: str(tmp_path))
    video = video_store.create_video("audio-row", "Example.mp4", VideoConfig(project_type="manual"))
    _run("-f", "lavfi", "-i", "color=black:s=64x64:r=25:d=2", "-c:v", "libx264", video.files["video_input"])
    source = tmp_path / "Cue.wav"
    _run("-f", "lavfi", "-i", "sine=frequency=400:duration=1", source)
    asset, sound_present = manual_media_layers.import_media(video.video_id, str(source), "audio")
    assert sound_present
    document = editor_documents.ensure(video)
    clip_id = manual_media_layers.add_audio(document, asset, 500)
    editor_documents.save(video, document)

    reopened = editor_documents.load(video.video_id)
    clip = editor_documents.clip_by_id(reopened, clip_id)
    track = next(track for track in reopened.tracks if track.track_id == clip.track_id)
    assert track.visible and track.name == asset.name
    assert (clip.kind, clip.start_ms, clip.duration_ms) == ("audio", 500, 1000)
    assert Path(editor_documents.asset_by_id(reopened, clip.asset_id).path).is_file()
    clip.volume_percent = 45
    editor_documents.save(video, reopened)
    assert editor_documents.clip_by_id(editor_documents.load(video.video_id), clip_id).volume_percent == 45


def test_picture_in_picture_and_two_independent_sound_layers(tmp_path, monkeypatch):
    monkeypatch.setattr(video_store, "get_video_dir", lambda _: str(tmp_path / "project"))
    monkeypatch.setattr("haizflow.pipeline.audio_timeline.log_to_video", lambda *_: None)
    source = tmp_path / "main.mp4"
    insert = tmp_path / "insert.mp4"
    sound = tmp_path / "sound.wav"
    _run("-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=2", "-c:v", "libx264", source)
    _run("-f", "lavfi", "-i", "color=red:s=160x90:r=25:d=1.2",
         "-f", "lavfi", "-i", "sine=frequency=800:duration=1.2",
         "-shortest", "-c:v", "libx264", "-c:a", "aac", insert)
    _run("-f", "lavfi", "-i", "sine=frequency=400:duration=1.35", sound)
    doc = EditorDocument(video_id="manual", sequence=EditorSequence(duration_ms=2000))
    vid_asset, sound_present = manual_media_layers.import_media("manual", str(insert), "video")
    assert sound_present and (vid_asset.width, vid_asset.height) == (160, 90)
    pic_id = manual_images.add_visual(doc, vid_asset, 400, audio=sound_present)
    pic = next(clip for clip in doc.clips if clip.clip_id == pic_id)
    assert pic.muted and not manual_media_layers.audio_layers(doc)
    pic.muted = False
    pic.source_in_ms, pic.source_out_ms, pic.duration_ms = 125, 1025, 900
    audio_asset, _ = manual_media_layers.import_media("manual", str(sound), "audio")
    audio_id = manual_media_layers.add_audio(doc, audio_asset, 200)
    audio = next(clip for clip in doc.clips if clip.clip_id == audio_id)
    audio.volume_percent, audio.fade_in_ms, audio.fade_out_ms = 50, 400, 400
    assert [clip.kind for clip, _ in manual_media_layers.audio_layers(doc)] == ["video", "audio"]
    segments = tmp_path / "empty.json"
    segments.write_text(json.dumps([]), encoding="utf-8")
    token = "manual-layer-test"
    mix = tmp_path / "mix.wav"
    selected = tmp_path / "window.wav"
    start_video(token)
    try:
        for path, window in ((mix, None), (selected, (250, 1450))):
            build_audio_timeline(str(segments), str(tmp_path), str(source), str(path), token,
                require_voice_parts=False, timeline_duration_ms=2000, range_ms=window,
                added_audio_layers=manual_media_layers.audio_layers(doc))
        picture = tmp_path / "picture.mp4"
        apply_overlays(str(source), str(picture), doc, token)
        assert "audio" not in get_media_stream_types(str(picture))
    finally:
        clean_video(token)

    def signal(path):
        return np.frombuffer(_run("-i", path, "-ac", 1, "-ar", 48000, "-f", "f32le", "-"), dtype=np.float32)

    def amplitude(samples, frequency, at):
        points = np.arange(2400)
        return abs(np.dot(samples[int(at * 48000):int(at * 48000) + len(points)],
                          np.exp(2j * np.pi * frequency * points / 48000))) / len(points)

    whole, section = signal(mix), signal(selected)
    assert amplitude(whole, 400, .65) > 4 * amplitude(whole, 400, .23)
    assert amplitude(whole, 400, 1.47) < amplitude(whole, 400, .65) / 4
    assert amplitude(whole, 800, .65) > .02
    assert amplitude(whole, 800, 1.36) < .001
    assert abs(amplitude(section, 400, .08) - amplitude(whole, 400, .33)) < .004
    assert abs(amplitude(section, 800, .55) - amplitude(whole, 800, .8)) < .004
    frame = _run("-ss", "0.6", "-i", picture, "-frames:v", 1, "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
    offset = (40 * 320 + 262) * 3
    assert frame[offset] > 200
