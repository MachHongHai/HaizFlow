import json
import shutil
import subprocess
import time
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from haizflow.schemas.editor import EditorAsset, EditorClip, EditorDocument, EditorSequence
from haizflow.schemas.video import VideoConfig
from haizflow.services import editor_documents, manual_assembly, video_store
from haizflow.utils.ffmpeg import _binary


def run_ffmpeg(*args):
    return subprocess.run([_binary("ffmpeg"), "-v", "error", "-y", *map(str, args)],
                          check=True, capture_output=True, timeout=25).stdout


def asset_for(path, cancel):
    info = manual_assembly._probe(str(path), cancel)
    return EditorAsset(asset_id=path.stem, kind="video", name=path.stem, path=str(path),
        fingerprint=editor_documents._fingerprint(str(path)), duration_ms=info["duration_ms"],
        width=info["width"], height=info["height"], metadata=info)


def test_compile_mixes_aspect_fps_and_silent_input_on_one_clock(tmp_path):
    red, blue = tmp_path / "red.mp4", tmp_path / "blue.mp4"
    run_ffmpeg("-f", "lavfi", "-i", "color=c=red:s=96x64:r=24:d=1.2", "-f", "lavfi", "-i",
               "sine=f=800:r=44100:d=1.2", "-c:v", "libx264", "-c:a", "aac", "-shortest", red)
    run_ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=48x80:r=60:d=0.8", "-c:v", "libx264", "-an", blue)
    cancelled = Event()
    first, second = [asset_for(path, cancelled) for path in (red, blue)]
    doc = EditorDocument(video_id="assembly", sequence=EditorSequence())
    manual_assembly.initialize(doc, first)
    assert manual_assembly.edit(doc, "insert", value=500, asset=second)
    assert [row["name"] for row in manual_assembly.clip_rows(doc)] == ["red", "blue", "red"]
    output = tmp_path / "assembly" / "source.mp4"
    duration = manual_assembly.compile_source(doc, output, (96, 64), cancelled)
    assert duration in range(1950, 2050)
    for at, channel in ((.25, 0), (.85, 2), (1.6, 0)):
        pixels = run_ffmpeg("-ss", at, "-i", output, "-frames:v", 1, "-vf", "crop=2:2",
                            "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        assert pixels[channel] > 180
    tone = np.frombuffer(run_ffmpeg("-ss", .1, "-i", output, "-t", .2, "-map", "0:a",
                                   "-f", "f32le", "-"), dtype="<f4")
    silence = np.frombuffer(run_ffmpeg("-ss", .7, "-i", output, "-t", .2, "-map", "0:a",
                                      "-f", "f32le", "-"), dtype="<f4")
    assert np.max(np.abs(tone)) > .03
    assert np.max(np.abs(silence)) < .002
    projected = manual_assembly.project_document(doc, output, duration, (96, 64))
    assert projected.sequence.duration_ms == duration
    assert editor_documents.asset_by_id(projected, "source").path == str(output)
    assert projected.sequence.edit_decisions[0].source_start_ms == 0


def test_primary_picture_packets_are_reused_when_appending_again(tmp_path, monkeypatch):
    first_path, second_path = tmp_path / "first.mp4", tmp_path / "second.mp4"
    for path, color in ((first_path, "red"), (second_path, "blue")):
        run_ffmpeg("-f", "lavfi", "-i", f"color=c={color}:s=96x64:r=30:d=0.7", "-c:v", "libx264", path)
    cancel = Event()
    doc = EditorDocument(video_id="reuse", sequence=EditorSequence())
    manual_assembly.initialize(doc, asset_for(first_path, cancel))
    original = manual_assembly._run_compile
    runs = []

    def recording(args, *rest):
        runs.append(args)
        return original(args, *rest)

    monkeypatch.setattr(manual_assembly, "_run_compile", recording)
    manual_assembly.compile_source(doc, tmp_path / "first-rev" / "source.mp4", (96, 64), cancel)
    assert len(runs) == 2 and "copy" in runs[-1]
    runs.clear()
    assert manual_assembly.edit(doc, "append", asset=asset_for(second_path, cancel))
    output = tmp_path / "second-rev" / "source.mp4"
    assert manual_assembly.compile_source(doc, output, (96, 64), cancel) == 1400
    assert len(runs) == 2 and str(first_path) not in runs[0] and "copy" in runs[-1]
    runs.clear()
    assert manual_assembly.edit(doc, "duplicate", clip_id=doc.sequence.main_source_clips[-1].clip_id)
    output = tmp_path / "third-rev" / "source.mp4"
    assert manual_assembly.compile_source(doc, output, (96, 64), cancel) == 2100
    assert len(runs) == 1 and "copy" in runs[0]
    assert manual_assembly._probe(str(output), cancel)["frame_count"] == 63


def test_assembly_preserves_only_handwritten_subtitle_and_independent_layers(tmp_path):
    output = tmp_path / "source.mp4"
    output.write_bytes(b"test")
    doc = EditorDocument(video_id="assembly", clips=[
        EditorClip(clip_id="manual", track_id="subtitles", kind="subtitle", name="Handwritten",
                   start_ms=100, duration_ms=100, metadata={"segment_payload": {"manual_origin": True}}),
        EditorClip(clip_id="generated", track_id="subtitles", kind="subtitle"),
        EditorClip(clip_id="dubbed", track_id="voice", kind="voice"),
        EditorClip(clip_id="overlay", track_id="manual-image-one", kind="image", start_ms=250, duration_ms=150),
    ])
    result = manual_assembly.project_document(doc, output, 1000, (96, 64))
    assert editor_documents.clip_by_id(result, "generated") is None
    assert editor_documents.clip_by_id(result, "dubbed") is None
    assert editor_documents.clip_by_id(result, "overlay").start_ms == 250
    assert manual_assembly.retain_handwritten(result)[0]["start"] == .1


def test_append_reuses_clean_bed_without_treating_new_audio_as_separated(tmp_path, monkeypatch):
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest

    from haizflow.desktop.manual_preview_audio_controller import ManualPreviewAudioController, RATE
    from haizflow.pipeline import manual_tools, render, segment_export
    from haizflow.services import manual_artifacts

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication([])
    monkeypatch.setattr(video_store, "_project_video_dir", lambda *_: str(tmp_path))
    monkeypatch.setattr(video_store, "get_video_dir", lambda *_: str(tmp_path))
    monkeypatch.setattr(render, "preferred_video_encoder", lambda *_: (
        "libx264", ["-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p"]))
    video_id = "assembled-clean-audio"
    original = video_store.create_video(video_id, "Input.mp4", VideoConfig(
        project_type="manual", enable_audio_separation=True, original_video_volume=100))
    source, added = Path(original.files["video_input"]), tmp_path / "added.mp4"
    clean = tmp_path / "bed.wav"
    cancel = Event()

    def tone(path, freq, duration=1):
        sound = f"sine=f={freq}:r=48000:d={duration}"
        if path.suffix == ".mp4":
            run_ffmpeg("-f", "lavfi", "-i", "color=red:s=64x64:r=30:d=1",
                       "-f", "lavfi", "-i", sound, "-c:v", "libx264", "-shortest", path)
        else:
            run_ffmpeg("-f", "lavfi", "-i", sound, "-ac", 2, path)

    def frequency(pcm):
        return round(np.argmax(abs(np.fft.rfft(pcm))) * RATE / len(pcm))

    def extract(path, at):
        return np.frombuffer(run_ffmpeg("-ss", at, "-i", path, "-t", .2, "-ac", 1, "-ar", RATE,
                                        "-f", "f32le", "-"), dtype="<f4")

    tone(source, 400)  # Original speech surrogate.
    tone(added, 1200)  # New clip retains its own sound.
    tone(clean, 800)  # Separated music/background surrogate.
    source_doc = editor_documents.ensure(original)
    old = video_store.get_video(video_id)
    old_sig = manual_tools.separation_signature(old)
    assert manual_artifacts.register_existing(video_id, "separation", old_sig,
        {"no_vocals": str(clean), "vocals": str(clean)})
    old = video_store.get_video(video_id)
    edit = source_doc.model_copy(deep=True)
    manual_assembly.initialize(edit, manual_assembly.source_asset(old, cancel))
    assert manual_assembly.edit(edit, "append", asset=manual_assembly.import_asset(video_id, str(added), cancel))
    fields = manual_assembly.prepare_revision(old, edit, "4" * 32, cancel)
    assert fields["files"]["assembly_audio_bed"]["clean_end_ms"] == 1000
    assert "separation" not in fields["active_artifacts"] and "background_audio" not in fields["files"]
    # Exercise opening assemblies saved before the fix, too.
    legacy = {**fields, "active_artifacts": {"audio_mix": "old-mix"},
              "files": {**{k: v for k, v in fields["files"].items() if k != "assembly_audio_bed"},
                        "voice_output": str(clean)}}
    _, pending = video_store.activate_manual_assembly(video_id, "", 0, old.editor_document_revision, legacy)
    old_mix_key = manual_tools.audio_signature(pending)
    assert manual_assembly.repair_append_audio(video_id)
    current = video_store.get_video(video_id)
    assert not manual_assembly.repair_append_audio(video_id)
    assert "voice_output" not in current.files and "audio_mix" not in current.active_artifacts and clean.is_file()
    assert manual_tools.audio_signature(current) != old_mix_key
    document = editor_documents.load(video_id)
    bed, coverage = manual_assembly.retained_audio_bed(current)
    assert manual_tools._audio_background(current)[0] == bed and coverage == 1000
    assert frequency(extract(current.files["video_input"], .3)) == 400
    assert frequency(extract(bed, .3)) == 800 and frequency(extract(bed, 1.3)) == 1200
    assert manual_tools._audio_background(current.model_copy(update={"enable_audio_separation": False}))[0] == (
        current.files["video_input"])
    inherited = current.model_copy(update={"active_artifacts": {"subtitle_document": "retained"},
        "files": {**current.files, "assembly_prefix_subtitle": {"end_ms": 1000, "signature": "retained"}}})
    assert manual_tools._retained_voice_background_ready(inherited)
    inherited.files = {k: v for k, v in inherited.files.items() if k != "assembly_audio_bed"}
    assert not manual_tools._retained_voice_background_ready(inherited)

    preview = ManualPreviewAudioController()
    try:
        preview.request(current, [])
        deadline = time.monotonic() + 12
        while preview._busy and time.monotonic() < deadline:
            app.processEvents()
            QTest.qWait(10)
        track = next(track for track in preview._tracks if track["kind"] == "source")
        for second, hz in ((.3, 800), (1.3, 1200)):
            first = round(second * RATE)
            assert frequency(track["samples"][first:first + RATE // 5, 0]) == hz
    finally:
        preview.close()

    work = tmp_path / "mix"
    work.mkdir()
    full = work / "full.wav"
    manual_tools._compose_manual_audio(current, full, work, document=document)
    window = tmp_path / "range.wav"
    segment_export.render_audio_windows(current, document, [(600, 1400)], window, cancel, None)
    assert [frequency(extract(full, at)) for at in (.3, 1.3)] == [800, 1200]
    assert [frequency(extract(window, at)) for at in (.1, .5)] == [800, 1200]
    movie_dir = tmp_path / "movie"
    movie_dir.mkdir()
    movie = movie_dir / "range.mp4"
    segment_export.render_segment(current, document, (600, 1400), movie, cancel, None)
    assert [frequency(extract(movie, at)) for at in (.1, .5)] == [800, 1200]

    again = document.model_copy(deep=True)
    assert manual_assembly.edit(again, "append", asset=manual_assembly.import_asset(video_id, str(added), cancel))
    again_files = manual_assembly.prepare_revision(current, again, "6" * 32, cancel)["files"]
    assert again_files["assembly_audio_bed"]["clean_end_ms"] == 1000
    again_bed = Path(again_files["video_input"]).with_name("source-bed.flac")
    assert [frequency(extract(again_bed, at)) for at in (.3, 1.3, 2.3)] == [800, 1200, 1200]

    # Reordering is not an append. It must neither attach the old bed nor
    # turn it into a whole-source separation hit for ASR.
    other = document.model_copy(deep=True)
    assert manual_assembly.edit(other, "move", clip_id=other.sequence.main_source_clips[-1].clip_id, value=0)
    assert "assembly_audio_bed" not in manual_assembly.prepare_revision(current, other, "5" * 32, cancel)["files"]
    assert manual_tools.separation_signature(current) != old_sig
    assert not manual_tools._separation_ready(current)

    all_clean = tmp_path / "all-clean.wav"
    tone(all_clean, 900, duration=2)
    assert manual_artifacts.register_existing(video_id, "separation", manual_tools.separation_signature(current),
        {"no_vocals": str(all_clean), "vocals": str(all_clean)})
    fresh = video_store.get_video(video_id)
    fresh_path = manual_tools._audio_background(fresh)[0]
    assert fresh_path != bed and frequency(extract(fresh_path, 1.3)) == 900


def test_activated_revision_drives_recognition_dubbing_and_render_and_undo(tmp_path, monkeypatch):
    from PySide6.QtCore import QUrl
    from haizflow.desktop.editor_preview_controller import EditorPreviewController
    from haizflow.desktop.media import resolve_video_file
    from haizflow.pipeline import manual_tools, omnivoice_tts, render, segment_export

    monkeypatch.setattr(video_store, "_project_video_dir", lambda *_: str(tmp_path))
    monkeypatch.setattr(video_store, "get_video_dir", lambda *_: str(tmp_path))
    video_id = "assembled-workflow"
    original = video_store.create_video(video_id, "Original.mp4", VideoConfig(project_type="manual",
        mode="review", enable_audio_separation=False, remove_original_subtitles=False,
        translator_provider="gemini", translation_model="gemini-3.5-flash-lite", tts_provider="edge",
        tts_voice="vi-VN-HoaiMyNeural"))
    red = Path(original.files["video_input"])
    blue = tmp_path / "added.mp4"
    run_ffmpeg("-f", "lavfi", "-i", "color=c=red:s=96x64:r=25:d=1", "-f", "lavfi", "-i",
               "sine=f=400:r=44100:d=1", "-c:v", "libx264", "-c:a", "aac", "-shortest", red)
    run_ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=48x80:r=60:d=1", "-c:v", "libx264", "-an", blue)
    original_bytes = red.read_bytes()
    old_caps = Path(original.files["transcript_json"])
    old_caps.write_text(json.dumps([{"text": "Old only", "start": .1, "end": .5}]), encoding="utf-8")
    original = video_store.get_video(video_id)
    before_document = editor_documents.ensure(original)
    before_video = video_store.get_video(video_id)
    baseline_signature = manual_tools.audio_signature(before_video)
    candidate = before_document.model_copy(deep=True)
    cancel = Event()
    manual_assembly.initialize(candidate, manual_assembly.source_asset(before_video, cancel))
    assert manual_assembly.edit(candidate, "append", asset=manual_assembly.import_asset(video_id, str(blue), cancel))
    revision_id = "1" * 32
    fields = manual_assembly.prepare_revision(before_video, candidate, revision_id, cancel)
    assert video_store.get_video(video_id).files["video_input"] == str(red)
    assert not video_store.activate_manual_assembly(video_id, "", 0, before_document.revision + 1, fields)
    before_fields, assembled = video_store.activate_manual_assembly(video_id, "", 0, before_document.revision, fields)
    source_path = resolve_video_file(assembled, ("video_input",), ("input", "video.mp4"))
    assert source_path == assembled.files["video_input"] != str(red)
    assert not manual_tools._load_segments(assembled)
    assert "Old only" in (Path(source_path).parent / "previous-subtitles.srt").read_text(encoding="utf-8")
    assert editor_documents.load(video_id).sequence.duration_ms == 2000
    assert all(clip.name != "Old only" for clip in editor_documents.load(video_id).clips)
    assert red.read_bytes() == original_bytes and old_caps.is_file()

    recognised = [{"text": "Hello", "start": 1.2, "end": 1.8, "segment_id": "second-clip"}]
    translated = [{**recognised[0], "text": "Xin chào"}]

    def fake_asr(path, destination, *_args, **_kwargs):
        assert path == source_path
        Path(destination).write_text(json.dumps(recognised), encoding="utf-8")

    def fake_translation(path, destination, *_args, **_kwargs):
        assert json.loads(Path(path).read_text(encoding="utf-8")) == recognised
        Path(destination).write_text(json.dumps(translated), encoding="utf-8")

    sample = tmp_path / "sample.mp3"
    run_ffmpeg("-f", "lavfi", "-i", "sine=f=1000:r=48000:d=0.35", "-c:a", "libmp3lame", sample)

    def fake_voice(path, directory, *_args, **kwargs):
        assert json.loads(Path(path).read_text(encoding="utf-8"))[0]["text"] == "Xin chào"
        assert kwargs["segment_indices"] == [1]
        shutil.copyfile(sample, Path(directory) / "voice_0001.mp3")

    monkeypatch.setattr(manual_tools, "shutdown_hymt2_worker", lambda: None)
    monkeypatch.setattr(manual_tools, "_release_recognition_runtime", lambda: None)
    monkeypatch.setattr(omnivoice_tts, "clear_runtime", lambda: None)
    monkeypatch.setattr(manual_tools, "transcribe", fake_asr)
    monkeypatch.setattr(manual_tools, "translate_segments", fake_translation)
    monkeypatch.setattr(manual_tools, "generate_voice_parts", fake_voice)
    monkeypatch.setattr(manual_tools, "ensure_narrator_anchor", lambda _: "")
    monkeypatch.setattr(render, "preferred_video_encoder", lambda *_: (
        "libx264", ["-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p"]))
    reporter = Mock()
    manual_tools._run_translation(assembled, reporter)
    translated_video = video_store.get_video(video_id)
    manual_tools._run_voice(translated_video, reporter)
    voiced = video_store.get_video(video_id)
    assert manual_tools.published_voice_record(voiced)["resolved_outputs"]["clip_1"]
    manual_tools._run_export(voiced, reporter)
    completed = video_store.get_video(video_id)
    exported = Path(completed.files["final_video"])
    signal = Event()
    preview = EditorPreviewController(SimpleNamespace(_selected_video=lambda: completed,
        _resolve_video_file=resolve_video_file, editorPreviewChanged=SimpleNamespace(emit=signal.set),
        manualPreviewAudio=object()))
    try:
        assert preview.request(json.dumps(translated), 1.1)
        deadline = time.monotonic() + 15
        while preview.busy and time.monotonic() < deadline:
            signal.wait(.1)
            signal.clear()
        assert preview.stage == "ready", preview.error
        preview_path = QUrl(preview.base_source or preview.source).toLocalFile()
        for at, channel in ((.2, 0), (1.1, 2)):
            for path in (preview_path, exported):
                center = run_ffmpeg("-ss", at, "-i", path, "-frames:v", 1, "-vf", "crop=2:2",
                                    "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
                assert center[channel] > 165
    finally:
        preview.release()
    assert manual_assembly._probe(str(exported), cancel)["duration_ms"] in range(1950, 2050)
    narrated = np.frombuffer(run_ffmpeg("-ss", 1.24, "-i", exported, "-t", .2, "-map", "0:a",
                                        "-f", "f32le", "-"), dtype="<f4")
    assert np.max(np.abs(narrated)) > .02
    wav = tmp_path / "voice-export.wav"
    segment_export.render_audio_windows(completed, editor_documents.load(video_id),
        [(1200, 1800)], wav, cancel, None)
    wav_samples = np.frombuffer(run_ffmpeg("-i", wav, "-f", "f32le", "-"), dtype="<f4")
    assert np.max(np.abs(wav_samples)) > .02

    # Older builds dropped references on append; the automatic result is
    # valid on the unchanged prefix but must never mask the appended frame.
    from haizflow.services import ocr_layers

    mask = tmp_path / "first-mask.json"
    mask.write_text(json.dumps({"x_percent": 5, "y_percent": 80, "width_percent": 90, "height_percent": 15}))
    completed = video_store.update_video(video_id, files={**completed.files, "ocr_region": str(mask)},
                                        remove_original_subtitles=True)
    timed = editor_documents.load(video_id)
    ocr_clip = editor_documents.clip_by_id(timed, ocr_layers.PRIMARY_CLIP)
    ocr_clip.start_ms, ocr_clip.duration_ms = 300, 1700
    editor_documents.save(completed, timed)
    completed = video_store.get_video(video_id)
    appended = editor_documents.load(video_id)
    assert manual_assembly.edit(appended, "append", asset=manual_assembly.import_asset(video_id, str(blue), cancel))
    appended_fields = manual_assembly.prepare_revision(completed, appended, "3" * 32, cancel)
    assert appended_fields["active_artifacts"]["subtitle_document"] == completed.active_artifacts["subtitle_document"]
    assert appended_fields["active_artifacts"]["tts_manifest"] == completed.active_artifacts["tts_manifest"]
    assert (appended_fields["files"]["assembly_prefix_ocr"]["start_ms"],
            appended_fields["files"]["assembly_prefix_ocr"]["end_ms"]) == (300, 2000)
    legacy = {**appended_fields, "active_artifacts": {}, "files": {"video_input": appended_fields["files"]["video_input"]}}
    _, pending = video_store.activate_manual_assembly(video_id, revision_id, 1, completed.editor_document_revision, legacy)
    assert manual_assembly.repair_legacy_append(video_id)
    repaired = video_store.get_video(video_id)
    assert repaired.files["video_input"] == pending.files["video_input"]
    assert manual_tools._load_segments(repaired) == translated
    assert manual_tools.active_voice_record(repaired, validate=True)
    assert ocr_layers.render_region(repaired, {})["treatment_layers"][0]["duration_ms"] == 1700
    assert not manual_assembly.repair_legacy_append(video_id)
    old_marker = {k: v for k, v in repaired.files["assembly_prefix_ocr"].items() if k != "start_ms"}
    video_store.update_video(video_id, files={**repaired.files, "assembly_prefix_ocr": old_marker})
    assert manual_assembly.repair_append_ocr_scope(video_id)
    repaired = video_store.get_video(video_id)
    assert repaired.files["assembly_prefix_ocr"]["start_ms"] == 300
    assert repaired.active_artifacts["tts_manifest"] == completed.active_artifacts["tts_manifest"]
    assert not manual_assembly.repair_append_ocr_scope(video_id)
    _, completed = video_store.activate_manual_assembly(video_id, repaired.manual_assembly_id, 2,
        repaired.editor_document_revision, manual_assembly.source_snapshot(completed))

    # A second primary edit preserves the old files and stales their automatic
    # outputs. Reopening either version has a stable source, not mixed caches.
    previous = video_store.get_video(video_id)
    ordered = editor_documents.load(video_id)
    last_clip = ordered.sequence.main_source_clips[-1]
    assert manual_assembly.edit(ordered, "move", clip_id=last_clip.clip_id, value=0)
    reordered_id = "2" * 32
    reordered_fields = manual_assembly.prepare_revision(previous, ordered, reordered_id, cancel)
    previous_assembly_fields, reordered = video_store.activate_manual_assembly(video_id, revision_id,
        previous.manual_tool_generations["source"], previous.editor_document_revision, reordered_fields)
    assert manual_tools._load_segments(reordered) == []
    assert manual_tools.published_voice_record(reordered) is None
    assert exported.is_file()
    center = run_ffmpeg("-ss", .2, "-i", reordered.files["video_input"], "-frames:v", 1,
                        "-vf", "crop=2:2", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
    assert center[2] > 165
    _, previous = video_store.activate_manual_assembly(video_id, reordered_id,
        reordered.manual_tool_generations["source"], reordered.editor_document_revision, previous_assembly_fields)
    assert manual_tools._load_segments(previous) == translated
    assert manual_tools.published_voice_record(previous)["resolved_outputs"]["clip_1"]
    # Returning to the legacy version restores its input and cache identity.
    refreshed = video_store.get_video(video_id)
    _, restored = video_store.activate_manual_assembly(video_id, revision_id,
        refreshed.manual_tool_generations["source"], refreshed.editor_document_revision, before_fields)
    assert restored.files["video_input"] == str(red)
    assert manual_tools.audio_signature(restored) == baseline_signature
    assert not editor_documents.load(video_id).sequence.main_source_clips


def test_desktop_assembly_commits_once_and_supports_undo_redo(tmp_path, monkeypatch):
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest

    from haizflow.desktop.manual_assembly_controller import ManualAssemblyController
    from haizflow.desktop.manual_edit_history import AppEditHistory
    from haizflow.desktop.qml_controller import HaizFlowController

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication([])
    monkeypatch.setattr(video_store, "_project_video_dir", lambda *_: str(tmp_path))
    monkeypatch.setattr(video_store, "get_video_dir", lambda *_: str(tmp_path))
    video_id = "assembly-desktop-worker"
    original = video_store.create_video(video_id, "Input.mp4", VideoConfig(project_type="manual"))
    input_path = original.files["video_input"]
    added = tmp_path / "Added.mp4"
    for path, color in ((input_path, "red"), (added, "blue")):
        run_ffmpeg("-f", "lavfi", "-i", f"color=c={color}:s=64x64:r=30:d=0.5", "-c:v", "libx264", path)

    class Host(QObject):
        manualAssemblyChanged = Signal()
        manualAssemblyFailed = Signal(str)
        manualToolStateChanged = Signal(str)
        selectedVideoChanged = Signal()
        selectedVideoId = video_id
        projectKey = "project-key"
        manualMediaImportBusy = False
        videoExportBusy = False
        _video_source_key = staticmethod(HaizFlowController._video_source_key)

        def _editor_video(self):
            return video_store.get_video(video_id)

        def _manual_visual_owner(self, owner, key):
            video = self._editor_video()
            return video if owner == self.selectedVideoId and key == self._video_source_key(video) else None

        def loadManualSubtitles(self):
            self._manual_editor_document.document_object = editor_documents.load(video_id)

    host = Host()
    host._manual_editor_document = SimpleNamespace(document_object=editor_documents.ensure(original))
    host._manual_subtitles = SimpleNamespace(has_unpublished_save=lambda: False, reset_source=Mock())
    host._processing_queue = SimpleNamespace(contains=lambda _id: False)
    host._manual_voice_refresh_timer = SimpleNamespace(stop=Mock())
    host.releaseEditorPreview = Mock()
    host._manual_edit_history = AppEditHistory()
    host._manual_edit_history.select_video(video_id)
    worker = ManualAssemblyController(host)
    host.selectedVideoChanged.connect(worker.cancel_if_switched)
    failures = []
    host.manualAssemblyFailed.connect(failures.append)
    try:
        key = host._video_source_key(host._editor_video())
        assert worker.submit(video_id, key, "append", "", 0, str(added))
        assert not worker.submit(video_id, key, "append", "", 0, str(added))
        deadline = time.monotonic() + 15
        while worker.video_id and time.monotonic() < deadline:
            app.processEvents()
            QTest.qWait(10)
        assert not worker.video_id and not failures
        published = host._editor_video()
        assert published.files["video_input"] != input_path
        assert len(host._manual_editor_document.document_object.sequence.main_source_clips) == 2
        assert host._manual_edit_history.undo()
        assert host._editor_video().files["video_input"] == input_path
        assert not host._manual_edit_history.canUndo
        assert host._manual_edit_history.redo()
        assert host._editor_video().files["video_input"] == published.files["video_input"]
    finally:
        worker.close()
