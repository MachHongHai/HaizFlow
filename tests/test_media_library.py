from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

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
    for identifier, copy, original in zip(ids, copies, (moved, video, audio)):
        media_library.remove_item(identifier)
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


def test_library_qml_filters_picks_and_plays_real_media(sample_media, tmp_path):
    result = subprocess.run([sys.executable, "-u", str(Path(__file__).resolve()),
                             str(tmp_path / "library"), *(str(path) for path in sample_media)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    assert result.returncode == 0, result.stdout + result.stderr


def exercise_qml(sample_media, library_root):
    import os

    from PySide6.QtCore import QObject, QPointF, Property, Qt, QUrl, Signal
    from PySide6.QtGui import QFontDatabase, QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
    from PySide6.QtMultimedia import QVideoSink
    from haizflow.desktop.media_library_controller import MediaLibraryController

    media_library.LIBRARY_ROOT = library_root

    class Host(QObject):
        contextChanged = Signal()
        projectKey = Property(str, lambda self: "project:" + self.context, notify=contextChanged)
        selectedVideoId = Property(str, lambda self: "video")
        selectedVideoSourceKey = Property(str, lambda self: self.context, notify=contextChanged)
        mediaImportBusy = Property(bool, lambda self: False, constant=True)
        mediaLibrary = Property(QObject, lambda self: self.library, constant=True)

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication([])
    if directory := os.getenv("HAIZFLOW_LIBRARY_UI_CAPTURE"):
        for font in ("SegUIVar.ttf", "SegoeIcons.ttf"):
            path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / font
            if path.is_file():
                QFontDatabase.addApplicationFont(str(path))
    host = Host()
    host.context = "source-1"
    host.library = MediaLibraryController(host)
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
        for viewport_width, margin in ((1120, 16), (1440, 20), (1920, 24)):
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
        if directory:
            Path(directory).mkdir(parents=True, exist_ok=True)
            QTest.qWait(220)
            assert window.grabWindow().save(str(Path(directory) / "library.png"))
        browser.setProperty("selectedId", library_ids[1])
        browser.findChild(QObject, "libraryPreviewPlay").clicked.emit()
        wait_for(lambda: player.property("hasVideo") and player.property("duration") > 0)
        browser.setProperty("selectedId", library_ids[2])
        assert not player.property("source").isValid()
        browser.findChild(QObject, "libraryPreviewPlay").clicked.emit()
        wait_for(lambda: player.property("hasAudio") and player.property("duration") > 0)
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
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        host.library.shutdown()
        app.processEvents()


if __name__ == "__main__":
    exercise_qml(tuple(map(Path, sys.argv[2:])), Path(sys.argv[1]))
