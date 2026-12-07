"""Real local inputs: validate packaged FFmpeg output without running AI."""

import subprocess
import threading
from pathlib import Path
from queue import Queue
from types import SimpleNamespace

import pytest

from haizflow.desktop import localization
from haizflow.desktop.mcp_commands import McpCommands
from haizflow.desktop.project_import_controller import ProjectImportController
from haizflow.schemas.video import VideoConfig
from haizflow.services import editor_documents, project_store, video_store
from haizflow.services.desktop_videos import create_desktop_video
from haizflow.services.source_media import SOURCE_MEDIA_EXTENSIONS, SOURCE_MEDIA_FILTER, make_audio_source_video
from haizflow.utils.ffmpeg import _binary, get_video_duration, get_media_stream_types, validate_video_integrity


@pytest.fixture
def projects(tmp_path, monkeypatch):
    monkeypatch.setattr(project_store, "PROJECT_INDEX_PATH", str(tmp_path / "projects.json"))
    monkeypatch.setattr(video_store, "LEGACY_VIDEO_WORKSPACES_DIR", str(tmp_path / "legacy"))
    return tmp_path / "projects"


def ffmpeg(*args):
    binary = _binary("ffmpeg")
    if not Path(binary).is_file():
        pytest.skip("FFmpeg is not installed")
    subprocess.run(
        [binary, "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
        capture_output=True, timeout=15, check=True,
    )


def audio_fixture(path, codec):
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=430:sample_rate=48000:duration=1.2",
           "-ac", 2, "-strict", "experimental", "-c:a", codec, path)
    return path.read_bytes()


@pytest.mark.parametrize("suffix,codec", [
    (".M4A", "aac"), (".mp3", "libmp3lame"), (".wav", "pcm_s16le"), (".flac", "flac"),
    (".aac", "aac"), (".ogg", "vorbis"), (".opus", "opus"), (".wma", "wmav2"),
])
def test_audio_input_creates_seekable_video_with_same_duration(projects, tmp_path, suffix, codec):
    source = tmp_path / f"Giọng mẫu{suffix}"
    original = audio_fixture(source, codec)
    video = create_desktop_video(str(source), VideoConfig(project_type="manual"), "Audio", str(projects))
    working = video.files["video_input"]
    assert video.original_filename == source.name
    assert source.read_bytes() == original
    assert working.endswith(".mp4")
    assert (video.video_width, video.video_height) == (1280, 720)
    assert get_media_stream_types(working) == {"video", "audio"}
    assert get_video_duration(working) == pytest.approx(1.2, abs=0.17)
    validate_video_integrity(working)
    document = editor_documents.ensure(video)
    assert document.sequence.duration_ms == pytest.approx(1200, abs=170)


@pytest.mark.parametrize("suffix,container,codec", [
    (".webm", "webm", "libvpx-vp9"),
    (".m4v", "mp4", "libx264"),
    (".avi", "avi", "mpeg4"),
    (".mpeg", "mpeg", "mpeg2video"),
    (".mpg", "mpeg", "mpeg2video"),
    (".ts", "mpegts", "mpeg2video"),
    (".mts", "mpegts", "libx264"),
    (".m2ts", "mpegts", "libx264"),
    (".wmv", "asf", "wmv2"),
])
def test_new_video_containers_import_without_transcoding(projects, tmp_path, suffix, container, codec):
    source = tmp_path / f"clip{suffix}"
    if suffix == ".webm":
        # The shipping FFmpeg decodes VP9 but does not ship libvpx encoding.
        av = pytest.importorskip("av")
        with av.open(str(source), "w", format=container) as output:
            stream = output.add_stream(codec, rate=25)
            stream.width, stream.height, stream.pix_fmt = 160, 90, "yuv420p"
            for _ in range(30):
                frame = av.VideoFrame(160, 90, "yuv420p")
                for plane, level in zip(frame.planes, (32, 128, 128)):
                    plane.update(bytes([level]) * plane.buffer_size)
                output.mux(stream.encode(frame))
            output.mux(stream.encode())
    else:
        ffmpeg("-f", "lavfi", "-i", "color=blue:size=160x90:rate=25:duration=1.2",
               "-c:v", codec, "-f", container, source)
    validate_video_integrity(str(source))
    video = create_desktop_video(str(source), VideoConfig(), "Imported", str(projects))
    assert (video.video_width, video.video_height) == (160, 90)
    assert Path(video.files["video_input"]).read_bytes() == source.read_bytes()


def test_audio_replacement_is_transactional_and_keeps_original_name(projects, tmp_path):
    source = tmp_path / "Original.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=red:size=160x90:rate=15:duration=1.2", source)
    video = create_desktop_video(str(source), VideoConfig(project_type="manual"), "Replace", str(projects))
    previous = Path(video.files["video_input"]).read_bytes()
    invalid = tmp_path / "broken.m4a"
    invalid.write_bytes(b"not audio")
    with pytest.raises(RuntimeError, match="could not be decoded"):
        video_store.replace_video_input(video.video_id, str(invalid))
    assert video_store.get_video(video.video_id).original_filename == source.name
    assert Path(video.files["video_input"]).read_bytes() == previous

    sample = tmp_path / "Mẫu thay thế.m4a"
    original = audio_fixture(sample, "aac")
    replaced = video_store.replace_video_input(video.video_id, str(sample))
    assert replaced.original_filename == sample.name
    assert get_media_stream_types(replaced.files["video_input"]) == {"audio", "video"}
    assert sample.read_bytes() == original


def test_batch_import_worker_accepts_audio_without_running_video_only_validation(projects, tmp_path):
    source = tmp_path / "voice.m4a"
    audio_fixture(source, "aac")
    host = SimpleNamespace(_media_import_events=Queue())
    controller = ProjectImportController(host)
    controller._run_import_task(7, [{
        "operation": "create", "path": str(source), "config": VideoConfig(project_type="batch"),
        "create_kwargs": {"project_name": "Batch", "project_directory": str(projects)},
    }])
    assert host._media_import_events.get_nowait()["completed"] == 1
    result = host._media_import_events.get_nowait()
    assert result["errors"] == []
    video = video_store.get_video(result["created_ids"][0])
    assert Path(video.files["thumbnail"]).is_file()


def test_audio_import_pre_cancel_does_not_touch_destination(tmp_path):
    cancel = threading.Event()
    cancel.set()
    source = tmp_path / "x.wav"
    target = tmp_path / "target.mp4"
    target.write_bytes(b"previous")
    with pytest.raises(RuntimeError, match="cancelled"):
        make_audio_source_video(str(source), str(target), cancel_event=cancel)
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.glob(".audio-import-*")) == []


def test_picker_filter_covers_all_sources_and_preserves_localized_patterns(monkeypatch):
    monkeypatch.setattr(localization, "_UI_LANGUAGE", "vi")
    localized = localization._ui_text(SOURCE_MEDIA_FILTER)
    first_group = localized.split(";;")[0]
    assert first_group.startswith("Tệp video và âm thanh")
    assert all(f"*{suffix}" in first_group.split(" (", 1)[1].rstrip(")").split()
               for suffix in SOURCE_MEDIA_EXTENSIONS)


@pytest.mark.parametrize("suffix", [".m4a", ".webm"])
def test_mcp_local_source_commands_accept_the_same_formats(tmp_path, suffix):
    path = tmp_path / f"source{suffix}"
    path.touch()
    calls = []
    importer = SimpleNamespace(
        import_video=lambda selected: calls.append(("import", selected)) or True,
        replace_video=lambda video, selected: calls.append(("replace", video, selected)) or True,
        import_batch_videos=lambda selected: calls.append(("batch", selected)) or True,
    )
    commands = McpCommands(SimpleNamespace(_project_import=importer, _catalog_videos={}), None)
    commands._current_project = lambda *args: {"project_type": "manual" if len(args) == 1 else "batch"}
    commands._selected = lambda _: SimpleNamespace(project_type="manual")
    commands._import_video("project", str(path))
    commands._replace_source("video", str(path))
    commands._batch_import("batch", [str(path)])
    assert calls == [("import", str(path)), ("replace", "video", str(path)), ("batch", [str(path)])]
