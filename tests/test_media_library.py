from pathlib import Path
import shutil
from queue import Queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from haizflow.services import desktop_videos, media_library, video_store
from haizflow.utils.ffmpeg import _binary


@pytest.fixture
def sample_media(tmp_path, monkeypatch):
    monkeypatch.setattr(media_library, "LIBRARY_ROOT", tmp_path / "library")
    image, video, audio = (tmp_path / filename for filename in ("Logo thử.png", "Chuyển cảnh.mp4", "Nhạc nền.wav"))
    Image.new("RGB", (200, 100), "#AA5599").save(image)
    for lavfi, output in (("color=c=teal:s=160x90:r=20:d=3", video), ("sine=frequency=440:duration=3", audio)):
        subprocess.run([_binary("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", lavfi, str(output)],
                       capture_output=True, check=True)
    return image, video, audio


def test_library_files_keep_originals_and_project_copies_independent(sample_media, tmp_path, monkeypatch):
    image, video, audio = sample_media
    cancel = threading.Event()
    ids = [media_library.add_file(path, cancel)[0] for path in sample_media]
    records = {record["kind"]: record for record in media_library.list_items()}
    assert set(records) == {"image", "video", "audio"}
    assert records["video"]["durationMs"] == records["audio"]["durationMs"] == 3000
    assert Image.open(records["image"]["thumbnail"]).size == (200, 100)
    assert Path(records["video"]["thumbnail"]).is_file()
    assert media_library.find_path(ids[0], "audio") == ""
    assert media_library.find_path(ids[0], "source") == ""
    assert media_library.find_path(ids[1], "watermark-video")
    assert Path(media_library.find_path(ids[1], "source")).name == video.name
    assert media_library.find_path(ids[2], "source")

    duplicate = tmp_path / "Alt name.png"
    shutil.copy2(image, duplicate)
    assert media_library.add_file(duplicate, cancel) == (ids[0], False)
    moved = image.rename(tmp_path / "Moved.png")
    assert Path(media_library.find_path(ids[0], "image")).read_bytes() == moved.read_bytes()

    workspace = tmp_path / "project"
    (workspace / "input").mkdir(parents=True)
    info = SimpleNamespace(video_id="test-library-project", files={})
    monkeypatch.setattr(video_store, "get_video_dir", lambda _: str(workspace))
    monkeypatch.setattr(video_store, "save_video", lambda _: None)
    monkeypatch.setattr(video_store, "log_to_video", lambda *_: None)
    copies = [desktop_videos.set_desktop_watermark_image(info, media_library.find_path(ids[0], "image")),
              desktop_videos.set_desktop_watermark_video(info, media_library.find_path(ids[1], "watermark-video")),
              desktop_videos.set_desktop_background_music(info, media_library.find_path(ids[2], "audio"))]
    from haizflow.desktop.media_library_controller import MediaLibraryController

    worker = SimpleNamespace(_cancel=cancel, _completed=Mock())
    MediaLibraryController._work(worker, "removing", (ids[0], ids[2]))
    [remaining] = media_library.list_items()
    assert remaining["id"] == ids[1]
    assert not worker._completed.emit.call_args.args[0].get("error")
    media_library.remove_item(ids[1])
    for copy, original in zip(copies, (moved, video, audio)):
        assert Path(copy).is_relative_to(workspace)
        assert Path(copy).read_bytes() == original.read_bytes()
    assert media_library.list_items() == []


def test_bad_type_cancelled_copy_and_unowned_id_are_not_published(sample_media, tmp_path):
    error = tmp_path / "not-video.mp4"
    error.write_text("not media", encoding="utf-8")
    with pytest.raises(ValueError):
        media_library.add_file(error, threading.Event())
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(media_library.ImportCancelled):
        media_library.add_file(sample_media[0], cancel)
    assert not list(media_library.LIBRARY_ROOT.iterdir())
    assert media_library.find_path("../outside", "all") == ""
    with pytest.raises(ValueError):
        media_library.remove_item("../outside")
    assert error.exists()


def test_video_library_music_extracts_only_audio_and_preserves_music_on_cancel_or_failure(
        sample_media, tmp_path, monkeypatch):
    import json
    from haizflow.desktop import project_import_controller as imports

    _, silent, audio = sample_media
    source = tmp_path / "video-with-audio.mp4"
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-i", str(silent), "-i", str(audio),
                    "-c:v", "copy", "-c:a", "aac", "-shortest", str(source)], check=True, capture_output=True)
    ids = [media_library.add_file(path, threading.Event())[0] for path in (source, silent)]
    library_source, silent_source = [media_library.find_path(identifier, "source") for identifier in ids]
    assert library_source and silent_source
    workspace = tmp_path / "live-project"
    (workspace / "input").mkdir(parents=True)
    previous = workspace / "input" / "background_music.wav"
    shutil.copy2(audio, previous)
    selected = SimpleNamespace(video_id="auto", files={"background_music": str(previous)},
                               project_type="single", created_at="first", manual_tool_generations={"source": 1})
    monkeypatch.setattr(video_store, "get_video", lambda key: selected if key == "auto" else None)
    monkeypatch.setattr(video_store, "get_video_dir", lambda _: str(workspace))
    monkeypatch.setattr(video_store, "save_video", Mock())
    monkeypatch.setattr(video_store, "log_to_video", Mock())
    monkeypatch.setattr(imports, "TMP_DIR", str(tmp_path / "temp"))
    warning = Mock()
    monkeypatch.setattr(imports.QMessageBox, "warning", warning)
    monkeypatch.setattr(imports, "download_audio", Mock(side_effect=AssertionError("No network")))
    host = SimpleNamespace(_selected_video_id="auto", _background_music_path=str(previous),
                           _processing_queue=SimpleNamespace(contains=lambda _: False),
                           _media_import_events=Queue(), _background_music_import_busy=False,
                           backgroundMusicImportChanged=Mock(), backgroundMusicChanged=Mock(),
                           selectedVideoChanged=Mock(), refreshVideos=Mock(),
                           _capture_video_asset_snapshot=Mock(return_value={"assets": True}),
                           _record_video_asset_change=Mock())
    controller = imports.ProjectImportController(host)

    def prepare(path):
        assert controller.set_background_music(path)
        assert controller.music_extraction_video_id == "auto"
        assert host._background_music_import_busy
        return host._media_import_events.get(timeout=15)

    controller._finish_background_music_download(prepare(silent_source))
    warning.assert_called_once()
    assert "No usable audio track" in warning.call_args.args[-1]
    assert selected.files["background_music"] == str(previous)
    assert previous.is_file()

    event = prepare(library_source)
    controller.cancel_background_music_link_import()
    controller._finish_background_music_download(event)
    assert selected.files["background_music"] == str(previous)
    assert previous.is_file()

    event = prepare(library_source)
    selected.manual_tool_generations["source"] = 2
    controller._finish_background_music_download(event)
    assert selected.files["background_music"] == str(previous)

    event = prepare(library_source)
    host._selected_video_id = "another-project"
    host._background_music_path = "other.wav"
    controller._finish_background_music_download(event)
    music = Path(selected.files["background_music"])
    assert music.is_relative_to(workspace) and music.suffix == ".flac"
    assert host._background_music_path == "other.wav"
    assert not previous.exists() and Path(library_source).is_file()
    metadata = subprocess.check_output([_binary("ffprobe"), "-v", "error", "-show_entries", "stream=codec_type",
                                        "-of", "json", str(music)], text=True)
    assert json.loads(metadata)["streams"] == [{"codec_type": "audio"}]
    host._record_video_asset_change.assert_called_once()
    assert not host._background_music_import_busy
    assert not list((tmp_path / "temp" / "background-music").iterdir())


def test_library_qml_filters_picks_and_plays_real_media(sample_media, tmp_path):
    result = subprocess.run([sys.executable, "-u", str(Path(__file__).resolve()),
                             str(tmp_path / "library"), *(str(path) for path in sample_media)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    assert result.returncode == 0, result.stdout + result.stderr


def test_batch_video_music_is_an_audio_only_draft(sample_media, tmp_path, monkeypatch):
    import json
    from haizflow.desktop import project_import_controller as imports
    from haizflow.services import project_store

    _, silent_video, audio = sample_media
    source = tmp_path / "with-audio.mp4"
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-i", str(silent_video), "-i", str(audio),
                    "-c:v", "copy", "-c:a", "aac", "-shortest", str(source)], check=True, capture_output=True)
    monkeypatch.setattr(imports, "TMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(project_store, "get_project", lambda key: {"project_type": "batch"} if key == "batch" else None)
    monkeypatch.setattr(project_store, "project_root_for_key", lambda _: str(tmp_path))
    monkeypatch.setattr(project_store, "save_batch_settings", Mock(side_effect=AssertionError("Must stay a draft")))
    warning = Mock()
    monkeypatch.setattr(imports.QMessageBox, "warning", warning)
    host = SimpleNamespace(_selected_project_key="batch", _selected_video_id="other", isBatchRunning=False,
                           _background_music_import_busy=False, _media_import_events=Queue(),
                           backgroundMusicImportChanged=Mock(), batchBackgroundMusicFileReady=Mock())
    controller = imports.ProjectImportController(host)

    assert controller.prepare_batch_background_music_file(str(audio)) == str(audio)
    assert controller.prepare_batch_background_music_file(str(silent_video)) == ""
    controller._finish_background_music_download(host._media_import_events.get(timeout=15))
    warning.assert_called_once()
    host.batchBackgroundMusicFileReady.emit.assert_not_called()
    assert controller.prepare_batch_background_music_file(str(source)) == ""
    event = host._media_import_events.get(timeout=15)
    controller.cancel_background_music_link_import()
    controller._finish_background_music_download(event)
    host.batchBackgroundMusicFileReady.emit.assert_not_called()
    assert controller.prepare_batch_background_music_file(str(source)) == ""
    controller._finish_background_music_download(host._media_import_events.get(timeout=15))
    project_key, path = host.batchBackgroundMusicFileReady.emit.call_args.args
    assert project_key == "batch" and Path(path).suffix == ".flac" and Path(path).is_file()
    metadata = subprocess.check_output([_binary("ffprobe"), "-v", "error", "-show_entries", "stream=codec_type",
                                        "-of", "json", path], text=True)
    assert json.loads(metadata)["streams"] == [{"codec_type": "audio"}]
    assert not host._background_music_import_busy


def exercise_qml(sample_media, library_root):
    import os

    from PySide6.QtCore import QObject, QPoint, QPointF, Property, Qt, QUrl, Signal, Slot
    from PySide6.QtGui import QFontDatabase, QGuiApplication, QWheelEvent
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
    from PySide6.QtMultimedia import QVideoSink
    from haizflow.desktop import media_library_controller
    from haizflow.desktop.media_library_controller import MediaLibraryController
    from haizflow.desktop.models import DownloadProjectSourceListModel
    from haizflow.desktop.project_import_controller import ProjectImportController
    from haizflow.desktop import url_import
    from haizflow.services import project_store, video_download

    media_library.LIBRARY_ROOT = library_root

    class Session(QObject):
        ready = Property(bool, lambda self: False, constant=True)
        busy = Property(bool, lambda self: False, constant=True)
        status = Property(str, lambda self: "", constant=True)

        @Slot(str, result=bool)
        def requiresSession(self, value):
            return False

        def request_error(self, value):
            return ""

    class Host(QObject):
        contextChanged = Signal()
        projectKey = Property(str, lambda self: "project:" + self.context, notify=contextChanged)
        selectedVideoId = Property(str, lambda self: "video")
        selectedVideoSourceKey = Property(str, lambda self: self.context, notify=contextChanged)
        mediaImportBusy = Property(bool, lambda self: False, constant=True)
        mediaLibrary = Property(QObject, lambda self: self.library, constant=True)
        douyinSession = Property(QObject, lambda self: self._douyin_session, constant=True)
        downloadProjectSourcesChanged = Signal()
        downloadProjectSourceModel = Property(QObject, lambda self: self.download_project_sources, constant=True)
        downloadProjectSourceSelectedCount = Property(
            int, lambda self: self.download_project_sources.selected_count, notify=downloadProjectSourcesChanged)

        @Slot(str)
        def refreshDownloadProjectSources(self, mode):
            self.imports.refresh_download_project_sources(mode)

        @Slot(bool)
        def selectVisibleDownloadProjectSources(self, selected):
            self.download_project_sources.selectVisible(selected)
            self.downloadProjectSourcesChanged.emit()

        @Slot(str, result=bool)
        def importSelectedDownloadProjectVideos(self, mode):
            return self.imports.import_selected_download_project_videos(mode)

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication([])
    if directory := os.getenv("HAIZFLOW_LIBRARY_UI_CAPTURE"):
        for font in ("SegUIVar.ttf", "SegoeIcons.ttf"):
            path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / font
            if path.is_file():
                QFontDatabase.addApplicationFont(str(path))
    host = Host()
    host.context = "source-1"
    host._douyin_session = Session(host)
    host.library = MediaLibraryController(host)
    host.download_project_sources = DownloadProjectSourceListModel()
    host.imports = ProjectImportController(host)
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("AppController", host)
    engine.rootContext().setContextProperty("layerVideoUrl", QUrl.fromLocalFile(str(sample_media[1])))
    library_ids = [media_library.add_file(path, threading.Event())[0] for path in sample_media]
    qml = (Path(__file__).resolve().parents[1] / "src/haizflow/desktop/qml").as_uri()
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import QtQuick.Controls.Basic
import "{qml}"
ApplicationWindow {{
    id: window
    width: 1120; height: 700; visible: true; color: Theme.window
    property string chosen: ""
    property bool verifyOverlay: false
    property real overlayTime: 1.1
    property bool overlayPlaying: false
    property real overlayRate: 1
    Binding {{ target: UiMetrics; property: "viewportWidth"; value: window.width }}
    RouteHost {{ anchors.fill: parent; currentRoute: "media-library" }}
    MediaLibraryPickerLoader {{ objectName: "picker"; usage: "audio"; onMediaChosen: path => {{ window.chosen = path; }} }}
    AutoMusicButton {{
        objectName: "autoMusic"; x: 370; y: 12; visible: false
        onLibraryChosen: path => {{ window.chosen = path; }}
    }}
    Loader {{
        id: overlayTest
        active: window.verifyOverlay
        anchors.fill: parent
        sourceComponent: EditorOverlayLayer {{
            videoRect: Qt.rect(0, 0, width, height)
            timeSeconds: window.overlayTime
            playing: window.overlayPlaying
            playbackRate: window.overlayRate
            imageEditingEnabled: true
            onClipSelected: id => selectedClipIds = [id]
            overlays: [{{clip_id: "manual-video-test", track_id: "manual-video-test", kind: "video",
                start_ms: 1000, source_in_ms: 500, source_out_ms: 1800, asset: {{width: 320, height: 180, sourceUrl: layerVideoUrl}}}}]
        }}
    }}
}}'''.encode("utf-8"), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert isinstance(window, QQuickWindow)

    def wait_for(check, attempts=100):
        for _ in range(attempts):
            if check():
                return
            app.processEvents()
            time.sleep(.025)
        assert check(), (host.library.state, host.library.summary)

    try:
        wait_for(lambda: window.findChild(QObject, "mediaLibraryBrowser") is not None)
        browser = window.findChild(QObject, "mediaLibraryBrowser")
        header = window.findChild(QObject, "pageHeader")
        add_button = header.findChild(QObject, "libraryPageAdd")
        search = browser.findChild(QObject, "librarySearch")
        filters = browser.findChild(QObject, "libraryTypeFilter")
        assert header.property("subtitle") == ""
        viewport_sizes = ((1120, 16), (1440, 20), (1920, 24))
        if app.platformName() == "windows":
            viewport_sizes = tuple(size for size in viewport_sizes
                                   if size[0] + 30 < window.screen().availableGeometry().width())
        for viewport_width, margin in viewport_sizes:
            window.resize(viewport_width, 700)
            QTest.qWait(40)
            assert header.mapToScene(QPointF()) == QPointF(margin, margin)
            assert browser.mapToScene(QPointF()).x() == margin
            bottom_right = browser.mapToScene(QPointF(browser.width(), browser.height()))
            assert bottom_right == QPointF(viewport_width - margin, 700 - margin)
            assert add_button.isVisible() and add_button.width() > 0
            assert search.mapToScene(QPointF()).y() == filters.mapToScene(QPointF()).y()
            assert filters.mapToScene(QPointF(filters.width(), 0)).x() < search.mapToScene(QPointF()).x()
        window.resize(1120, 700)
        player = browser.findChild(QObject, "libraryMediaPlayer")
        wait_for(lambda: len(host.library.items) == 3)
        search.setProperty("text", "no-such-library-file")
        wait_for(lambda: not browser.property("shown").toVariant())
        search.setProperty("text", Path(sample_media[0]).name.upper())
        wait_for(lambda: [item["id"] for item in browser.property("shown").toVariant()] == [library_ids[0]])
        search.setProperty("text", "")
        browser.setProperty("selectedId", library_ids[0])
        preview = browser.findChild(QObject, "libraryPreview")
        assert preview.findChild(QObject, "libraryPreviewTitle").property("text") == Path(sample_media[0]).name
        assert preview.findChild(QObject, "libraryRemoveFile").isVisible()
        assert not player.property("source").isValid()
        view = preview.findChild(QObject, "libraryMediaViewport")
        poster = preview.findChild(QObject, "libraryPreviewPoster")
        fullscreen = preview.findChild(QObject, "libraryFullscreenButton")
        zoom_in = preview.findChild(QObject, "libraryZoomIn")
        zoom_reset = preview.findChild(QObject, "libraryZoomReset")

        def click(control):
            assert control.isVisible() and control.isEnabled()
            QTest.qWait(50)
            point = control.mapToScene(QPointF(control.width() / 2, control.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)

        wait_for(poster.isVisible)
        wheel_pos = view.mapToScene(QPointF(view.width() / 2, view.height() / 2))
        event = QWheelEvent(wheel_pos, window.mapToGlobal(wheel_pos.toPoint()), QPoint(), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
        app.sendEvent(window, event)
        wait_for(lambda: view.property("zoomFactor") > 1)
        click(zoom_reset)
        click(zoom_in)
        wait_for(lambda: view.property("zoomFactor") > 1)
        while preview.property("zoomPercent") < 200:
            click(zoom_in)
        center = view.mapToScene(QPointF(view.width() / 2, view.height() / 2)).toPoint()
        offset = QPointF(40, 30).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, center)
        QTest.mouseMove(window, center + offset)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, center + offset)
        assert view.property("panX") > 0 and view.property("panY") > 0
        click(zoom_reset)
        assert preview.property("zoomPercent") == 100 and view.property("panX") == 0
        initial_mode = window.visibility()
        click(fullscreen)
        wait_for(lambda: preview.property("fullscreen") and window.visibility() == QQuickWindow.FullScreen)
        assert poster.isVisible() and not player.property("source").isValid()
        QTest.keyClick(window, Qt.Key_Escape)
        wait_for(lambda: not preview.property("fullscreen") and window.visibility() == initial_mode)
        if directory:
            Path(directory).mkdir(parents=True, exist_ok=True)
            QTest.qWait(220)
            assert window.grabWindow().save(str(Path(directory) / "library.png"))
        browser.setProperty("selectedId", library_ids[1])
        play = preview.findChild(QObject, "libraryPreviewPlay")
        output = preview.findChild(QObject, "libraryVideoOutput")
        library_sink = output.property("videoSink")
        click(play)
        wait_for(lambda: player.property("hasVideo") and player.property("position") >= 250)
        assert play.property("iconName") == "pause"
        if directory:
            assert output.width() > 0 and output.height() > 0 and output.property("contentRect").width() > 0
            assert window.grabWindow().save(str(Path(directory) / "library-video.png"))
        click(fullscreen)
        wait_for(lambda: preview.property("fullscreen") and output.property("videoSink") is library_sink)
        click(play)
        wait_for(lambda: not preview.property("playing") and play.property("iconName") == "play")
        playing_position = player.property("position")
        assert playing_position >= 250 and library_sink.videoFrame().isValid()
        click(zoom_in)
        wait_for(lambda: view.property("zoomFactor") > 1)
        if directory:
            QTest.qWait(150)
            capture = window.grabWindow()
            assert capture.save(str(Path(directory) / "library-fullscreen.png"))
            if app.platformName() == "windows":
                pixel = capture.pixelColor(capture.width() // 2, capture.height() // 2)
                assert pixel.red() < 45 and pixel.green() > 90 and pixel.blue() > 90
        click(fullscreen)
        wait_for(lambda: not preview.property("fullscreen"))
        assert player.property("position") == playing_position and library_sink.videoFrame().isValid()
        speed = preview.findChild(QObject, "previewTransportSpeed")
        assert speed.isVisible()
        click(speed)
        speed_popup = preview.findChild(QObject, "previewSpeedPopup")
        wait_for(lambda: speed_popup.property("opened"))
        QTest.keyClick(window, Qt.Key_Right)
        wait_for(lambda: player.property("playbackRate") == pytest.approx(1.05))
        QTest.keyClick(window, Qt.Key_Escape)
        wait_for(lambda: not speed_popup.property("opened"))
        assert player.property("position") == playing_position
        click(fullscreen)
        wait_for(lambda: preview.property("fullscreen"))
        assert player.property("playbackRate") == pytest.approx(1.05) and player.property("position") == playing_position
        click(fullscreen)
        wait_for(lambda: not preview.property("fullscreen"))
        browser.setProperty("selectedId", library_ids[2])
        assert not player.property("source").isValid()
        assert not fullscreen.isVisible() and not zoom_in.isVisible()
        assert not speed.isVisible()
        assert preview.property("zoomPercent") == 100
        browser.findChild(QObject, "libraryPreviewPlay").clicked.emit()
        wait_for(lambda: player.property("hasAudio") and player.property("duration") > 0)
        assert player.property("playbackRate") == 1
        window.setProperty("verifyOverlay", True)
        def visual(name, item=None):
            item = window.contentItem() if item is None else item
            if item.objectName() == name:
                return item
            return next((child for child_item in item.childItems() if (child := visual(name, child_item))), None)

        def overlay_sink():
            output = visual("timelineOverlayVideoOutput")
            sink = output.property("videoSink") if output else None
            return sink if isinstance(sink, QVideoSink) else None
        wait_for(lambda: (sink := overlay_sink()) is not None and sink.videoFrame().isValid())
        sink = overlay_sink()
        layer = visual("editorOverlay-manual-video-test")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         layer.mapToScene(QPointF(layer.width() / 2, layer.height() / 2)).toPoint())
        wait_for(lambda: visual("manualVisualRotateHandle") is not None)
        assert all(visual(f"manualVisualScaleHandle{index}") for index in range(4))
        assert overlay_sink() is sink
        start = sink.videoFrame().startTime()
        window.setProperty("overlayPlaying", True)
        wait_for(lambda: visual("manualVisualRotateHandle") is None)
        frames = []
        clock = time.monotonic()
        for _ in range(22):
            QTest.qWait(38)
            # The preview clock is reported by its own player, in discrete updates.
            elapsed = time.monotonic() - clock
            window.setProperty("overlayTime", 1.1 + int(elapsed / .24) * .24)
            frames.append(sink.videoFrame().startTime())
        assert len(set(frames)) >= 6 and frames[-1] > start + 500_000, (start, frames)
        window.setProperty("overlayPlaying", False)
        window.setProperty("overlayTime", 1.22)
        wait_for(lambda: abs(sink.videoFrame().startTime() - 720_000) <= 60_000)
        QTest.qWait(150)
        paused = sink.videoFrame().startTime()
        assert abs(paused - 720_000) <= 60_000
        window.setProperty("overlayRate", 1.5)
        window.setProperty("overlayPlaying", True)
        clock = time.monotonic()
        for _ in range(13):
            QTest.qWait(41)
            elapsed = time.monotonic() - clock
            window.setProperty("overlayTime", 1.22 + elapsed * 1.5)
        assert sink.videoFrame().startTime() >= paused + 600_000
        window.setProperty("overlayPlaying", False)
        window.setProperty("verifyOverlay", False)
        picker = window.findChild(QObject, "picker")
        picker.pick()
        wait_for(lambda: picker.property("item") is not None)
        dialog = picker.property("item")
        chooser = dialog.findChild(QObject, "mediaLibraryBrowser")
        wait_for(lambda: not host.library.state)
        assert [item["kind"] for item in chooser.property("shown").toVariant()] == ["audio"]
        chooser.setProperty("selectedId", library_ids[2])
        if directory:
            QTest.qWait(220)
            assert window.grabWindow().save(str(Path(directory) / "picker.png"))
        choose = dialog.findChild(QObject, "useLibraryMedia")
        wait_for(lambda: dialog.property("opened") and choose.property("enabled"))
        host.context = "stale-source"
        host.contextChanged.emit()
        choose.clicked.emit()
        assert not window.property("chosen")
        wait_for(lambda: not picker.property("active"))
        picker.pick()
        wait_for(lambda: picker.property("item") is not None and not host.library.state)
        dialog = picker.property("item")
        dialog.findChild(QObject, "mediaLibraryBrowser").setProperty("selectedId", library_ids[2])
        choose = dialog.findChild(QObject, "useLibraryMedia")
        wait_for(lambda: dialog.property("opened") and choose.property("enabled"))
        choose.clicked.emit()
        assert Path(window.property("chosen")).suffix == ".wav"
        wait_for(lambda: not picker.property("active"))
        music = window.findChild(QObject, "autoMusic")
        music.setProperty("visible", True)
        click(music)
        music.findChild(QObject, "autoMusicLibraryChoice").triggered.emit()
        wait_for(lambda: (dialog := music.findChild(QObject, "mediaLibraryPicker")) is not None
                 and dialog.property("opened") and not host.library.state)
        dialog = music.findChild(QObject, "mediaLibraryPicker")
        chooser = dialog.findChild(QObject, "mediaLibraryBrowser")
        assert {item["kind"] for item in chooser.property("shown").toVariant()} == {"video", "audio"}
        chooser.setProperty("selectedId", library_ids[1])
        dialog.findChild(QObject, "useLibraryMedia").clicked.emit()
        assert Path(window.property("chosen")).suffix == ".mp4"
        wait_for(lambda: not dialog.property("opened"))

        def click_library_add_entry(name):
            click(add_button)
            menu = add_button.findChild(QObject, "mediaSourceMenu")
            wait_for(lambda: menu.property("opened"))
            assert menu.property("count") == 3
            entries = [add_button.findChild(QObject, f"mediaSourceFrom{source}")
                       for source in ("File", "Link", "Downloads")]
            rows = [item.mapToScene(QPointF()).y() for item in entries]
            assert rows[1] - rows[0] == pytest.approx(rows[2] - rows[1])
            click(add_button.findChild(QObject, name))
            wait_for(lambda: not menu.property("opened"))

        with patch.object(media_library_controller.QFileDialog, "getOpenFileNames",
                          return_value=([str(sample_media[0])], "")) as browse:
            click_library_add_entry("mediaSourceFromFile")
            wait_for(lambda: host.library.summary.get("duplicates") == 1)
            browse.assert_called_once()

        with patch.object(project_store, "PROJECT_INDEX_PATH", str(library_root.parent / "downloads-index.json")):
            project = project_store.create_project("Downloaded media", str(library_root.parent / "downloads"), "download")
            download_root = Path(project_store.project_downloads_dir_for_key(project["key"]))
            originals = [download_root / "video" / "demo.mp4", download_root / "audio" / "demo.wav"]
            shutil.copy2(sample_media[1], originals[0])
            subprocess.run([_binary("ffmpeg"), "-v", "error", "-i", str(sample_media[2]),
                            "-af", "volume=0.5", str(originals[1])], check=True, capture_output=True)
            click_library_add_entry("mediaSourceFromDownloads")
            def find_dialog(name):
                found = window.findChild(QObject, name)
                return found if found and found.property("opened") else None
            wait_for(lambda: find_dialog("downloadProjectSourceDialog"))
            download_dialog = find_dialog("downloadProjectSourceDialog")
            assert {item["category"] for item in host.download_project_sources._items} == {"video", "audio"}
            host.selectVisibleDownloadProjectSources(True)
            click(download_dialog.findChild(QObject, "downloadProjectAdd"))
            wait_for(lambda: host.library.summary.get("added") == 1 and host.library.summary.get("duplicates") == 1)
            copied = Path(next(item["mediaUrl"].toLocalFile() for item in host.library.items if item["name"] == "demo.wav"))
            assert copied.is_relative_to(library_root) and copied.read_bytes() == originals[1].read_bytes()
            assert all(path.is_file() for path in originals)

        def fake_video(metadata, folder, progress, cancel, *, require_audio):
            assert not require_audio
            return str(shutil.copy2(sample_media[1], Path(folder) / "clip.mp4"))

        def fake_audio(url, destination, progress, cancel):
            video_download._normalize_downloaded_audio(sample_media[2], destination, cancel)
            return str(destination)

        def inspect(url, _cancel):
            return url_import.VideoMetadata(url, "Tư liệu thử", "YouTube", 3, "", "")

        with (patch.object(url_import, "inspect_video_url", side_effect=inspect),
              patch.object(url_import, "download_video", side_effect=fake_video) as video,
              patch.object(url_import, "download_audio", side_effect=fake_audio) as audio):
            for audio_only in (False, True):
                click_library_add_entry("mediaSourceFromLink")
                wait_for(lambda: find_dialog("urlImportDialog"))
                link_dialog = find_dialog("urlImportDialog")
                link_dialog.setProperty("audioOnly", audio_only)
                link_dialog.findChild(QObject, "urlImportField").setProperty("text", "https://www.youtube.com/watch?v=test-local")
                primary = link_dialog.findChild(QObject, "urlImportPrimary")
                click(primary)
                wait_for(lambda: host.library.urlImporter.state == "ready")
                click(primary)
                wait_for(lambda: host.library.urlImporter.state == "success")
                wait_for(lambda: not find_dialog("urlImportDialog"))
            assert video.call_count == audio.call_count == 1
        assert any(item["name"] == "Tư liệu thử.m4a" for item in host.library.items)
        assert not (library_root / ".downloads").exists()
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        host.library.shutdown()
        app.processEvents()


if __name__ == "__main__":
    exercise_qml(tuple(map(Path, sys.argv[2:])), Path(sys.argv[1]))
