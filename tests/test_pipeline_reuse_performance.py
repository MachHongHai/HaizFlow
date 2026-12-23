import json
import os
import time
import uuid
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from haizflow.pipeline import manual_tools, process_video
from haizflow.schemas.video import VideoConfig
from haizflow.services import manual_artifacts, project_store, video_export, video_store
from haizflow.utils import ffmpeg
from haizflow.utils.file_observation import change_identity


def _video(tmp_path, kind):
    project = project_store.create_project(f"Perf-{uuid.uuid4().hex[:8]}", str(tmp_path / "projects"), kind)
    video = video_store.create_video(str(uuid.uuid4()), "source.mp4", VideoConfig(
        project_name=project["project_name"], project_id=project["project_id"], project_key=project["key"],
        project_directory=str(tmp_path / "projects"), project_type=kind, tts_provider="edge",
        remove_original_subtitles=False, enable_audio_separation=False,
    ))
    Path(video.files["video_input"]).write_bytes(b"fixture-source")
    return video


def _wav(path):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(2)
        stream.setsampwidth(2)
        stream.setframerate(48000)
        stream.writeframes(bytes(48000 * 4))


def test_validation_reuses_only_same_unchanged_source(tmp_path, monkeypatch):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"old bytes")
    before = change_identity(source)
    assert before is not None
    run = Mock(return_value=SimpleNamespace(returncode=0, stderr=""))
    monkeypatch.setattr(ffmpeg.subprocess, "run", run)
    monkeypatch.setattr(ffmpeg, "_SOURCE_VALIDATION", ffmpeg.OrderedDict())
    ffmpeg.validate_video_integrity(str(source), reuse_source=True)
    ffmpeg.validate_video_integrity(str(source), reuse_source=True)
    assert run.call_count == 1
    # Even a same-size rewrite with a restored mtime is a new observation.
    timestamp = source.stat()
    time.sleep(.025)
    source.write_bytes(b"new bytes")
    os.utime(source, ns=(timestamp.st_atime_ns, timestamp.st_mtime_ns))
    assert change_identity(source) != before
    ffmpeg.validate_video_integrity(str(source), reuse_source=True)
    assert run.call_count == 2
    ffmpeg.validate_video_integrity(str(source))
    assert run.call_count == 3


def test_render_metadata_share_one_probe_for_all_fields(tmp_path, monkeypatch):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"metadata fixture")
    run = Mock(return_value=SimpleNamespace(stdout=json.dumps({
        "format": {"duration": "8.25"},
        "streams": [{"codec_type": "video", "width": 1920, "height": 1080}, {"codec_type": "audio"}],
    })))
    monkeypatch.setattr(ffmpeg.subprocess, "run", run)
    with ffmpeg.media_probe_batch():
        ffmpeg.prime_video_probe(str(source))
        assert ffmpeg.get_video_dimensions(str(source)) == (1920, 1080)
        assert ffmpeg.get_video_duration(str(source)) == 8.25
        assert ffmpeg.get_media_stream_types(str(source)) == {"video", "audio"}
        assert run.call_count == 1


def test_manual_mix_is_shared_and_does_not_publish_work_files(tmp_path, monkeypatch):
    video = _video(tmp_path, "manual")
    compose = Mock(side_effect=lambda _v, path, work, _reporter, **kw: (
        _wav(path), (work / "intermediate.json").write_text("{}"), []
    )[-1])
    monkeypatch.setattr(manual_tools, "_compose_manual_audio", compose)
    first = manual_tools._ensure_audio_mix(video, "unchanged-audio")
    updated = video.model_copy(update={"watermark_text": "Đổi phần hình"})
    reused = manual_tools._ensure_audio_mix(updated, "unchanged-audio")
    assert first["resolved_outputs"] == reused["resolved_outputs"]
    assert compose.call_count == 1
    files = {file.name for file in Path(first["resolved_outputs"]["audio"]).parent.iterdir()}
    assert files == {"mix.wav", "complete.json"}
    manual_tools._ensure_audio_mix(updated, "changed-volume")
    assert compose.call_count == 2


def test_global_cache_scan_is_coalesced_and_keeps_local_pruning(tmp_path, monkeypatch):
    timers = []

    class Timer:
        def __init__(self, delay, callback):
            self.delay = delay
            self.callback = callback
            timers.append(self)

        def start(self):
            pass

    local, global_scan = Mock(return_value=0), Mock(return_value=0)
    monkeypatch.setattr(manual_artifacts.threading, "Timer", Timer)
    monkeypatch.setattr(manual_artifacts, "prune", local)
    monkeypatch.setattr(manual_artifacts, "prune_global", global_scan)
    monkeypatch.setattr(manual_artifacts, "cache_root", lambda _: tmp_path)
    monkeypatch.setattr(manual_artifacts, "MINIMUM_FREE_BYTES", 0)
    monkeypatch.setattr(manual_artifacts, "_GLOBAL_PRUNE_TIMER", None)
    monkeypatch.setattr(manual_artifacts, "_LAST_GLOBAL_PRUNE", -float("inf"))
    for i in range(12):
        manual_artifacts.maintain(str(i))
    assert local.call_count == 12
    assert len(timers) == 1 and timers[0].daemon
    global_scan.assert_not_called()
    timers[0].callback()
    global_scan.assert_called_once()
    manual_artifacts.maintain("next-project")
    assert len(timers) == 2 and timers[1].delay > 25


def test_incremental_auto_reuses_upstream_and_publishes_owned_video_without_copy(tmp_path, monkeypatch):
    video = _video(tmp_path, "single")
    monkeypatch.setattr(process_video, "validate_video_integrity", Mock())
    monkeypatch.setattr(process_video, "_ensure_gpu_available", Mock())
    monkeypatch.setattr(process_video, "runtime_profile", lambda: SimpleNamespace(cuda_available=False, key="cpu"))
    monkeypatch.setattr(process_video, "_release_recognition_runtime", Mock())
    monkeypatch.setattr(process_video, "shutdown_hymt2_worker", Mock())
    monkeypatch.setattr(manual_artifacts, "maintain", Mock())
    monkeypatch.setattr(manual_artifacts, "register_existing", Mock(side_effect=AssertionError("fresh render copied")))
    steps = []
    outputs = []
    segment = [{"start": 0, "end": 1, "text": "Hello"}]

    def extract(_source, out, _video_id):
        steps.append("extract")
        _wav(out)

    def recognise(_source, out, _language, _video_id, **kwargs):
        steps.append("recognition")
        Path(out).write_text(json.dumps(segment), encoding="utf-8")
        return segment, "en"

    def translate(_source, out, *_args, **kwargs):
        steps.append("translation")
        Path(out).write_text(json.dumps(segment), encoding="utf-8")

    def voices(_source, folder, *_args, **kwargs):
        steps.append("voice")
        (Path(folder) / "voice_0001.mp3").write_bytes(b"voice fixture")

    def captions(_source, output, *_args, **kwargs):
        path = Path(output)
        if not path.exists():
            path.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")

    def mix(_source, _parts, _input, out, *_args, **kwargs):
        steps.append("mix")
        _wav(out)

    def render(_input, _voice, _captions, out, *_args, **kwargs):
        steps.append("render")
        outputs.append(Path(out))
        Path(out).write_bytes(b"final video fixture")

    for name, implementation in {
        "extract_audio": extract, "transcribe": recognise, "translate_segments": translate,
        "generate_voice_parts": voices, "generate_srt": captions, "build_audio_timeline": mix, "render_video": render,
    }.items():
        monkeypatch.setattr(process_video, name, implementation)

    def run(expected):
        steps.clear()
        process_video.process_video_sync(video.video_id)
        current = video_store.get_video(video.video_id)
        assert current.status == "done", current.error
        assert steps == expected
        assert video_export.current_render(current)["resolved_outputs"]["video"] == current.files["final_video"]
        return current

    first = run(["extract", "recognition", "translation", "voice", "mix", "render"])
    assert outputs[-1].parent.name.startswith(".partial-")
    assert not (Path(first.files["video_input"]).parents[1] / "temp" / "render.mp4").exists()
    video_store.update_video(video.video_id, resume_step="reuse_unchanged", watermark_text="Only picture changed")
    run(["render"])
    video_store.update_video(video.video_id, resume_step="reuse_unchanged")
    run([])
    video_store.update_video(video.video_id, resume_step="reuse_unchanged", translation_model="gemini-3.5-flash-lite")
    run(["translation", "voice", "mix", "render"])
    video_store.update_video(video.video_id, resume_step="reuse_unchanged", source_language="en")
    current = run(["recognition", "translation", "voice", "mix", "render"])
    source = Path(current.files["video_input"])
    previous = source.stat()
    source.write_bytes(b"fixture-rework")  # Same byte count, restored modification timestamp.
    os.utime(source, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    assert video_export.current_render(current) is None
    video_store.update_video(video.video_id, resume_step="reuse_unchanged")
    changed = run(["extract", "recognition", "translation", "voice", "mix", "render"])
    assert current.checkpoints["source_observation"] != changed.checkpoints["source_observation"]
    (source.parents[1] / "temp" / "audio.wav").unlink()
    video_store.update_video(video.video_id, resume_step="reuse_unchanged")
    run(["extract", "mix", "render"])
