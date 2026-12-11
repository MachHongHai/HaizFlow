"""Actual Qt UI for export ranges and the non-destructive result track."""
import os
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QPointF, Property, QMetaObject, Qt, QUrl, Slot, Q_ARG
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

QML_DIR = Path(__file__).parents[1] / "src/haizflow/desktop/qml"


def _visual_child(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        if found := _visual_child(child, name):
            return found
    return None


class Backend(QObject):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.kept_count = 0

    @Property(bool, constant=True)
    def videoExportBusy(self):
        return False

    videoExportJobs = Property("QVariantList", lambda self: [], constant=True)
    isSelectedVideoProcessing = Property(bool, lambda self: False, constant=True)
    isSelectedVideoQueued = Property(bool, lambda self: False, constant=True)

    @Property("QVariantMap", constant=True)
    def manualEditorDocumentModel(self):
        return {"selectedTrackId": "result"}

    @Slot(result="QVariantMap")
    def manualExportSettings(self):
        return {"videoId": "video", "filename": "result.mp4", "preset": "source", "ready": True,
                "keptRangeCount": self.kept_count, "keptDurationMs": 2700, "sourceGeneration": 2,
                "audioAvailable": True,
                "presets": [{"value": "source", "label": "Theo nguồn"}],
                "segments": [{"id": "first", "startMs": 0, "endMs": 2000},
                             {"id": "second", "startMs": 2000, "endMs": 4000}]}

    @Slot(str, str, str, bool, str, result=bool)
    def exportVideoSegmentTo(self, video_id, preset, destination, overwrite, segment):
        self.calls.append((video_id, preset, destination, overwrite, segment))
        return True

    @Slot(str, str, bool, str, int, int, int, result=bool)
    def exportManualAudioTo(self, video_id, destination, overwrite, segment, start, end, generation):
        self.calls.append((video_id, destination, overwrite, segment, start, end, generation))
        return True


def test_result_track_and_export_range_selector(tmp_path):
    app = QGuiApplication.instance() or QGuiApplication([])
    if os.getenv("HAIZFLOW_UI_CAPTURE_DIR") and os.name == "nt":
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("SegUIVar.ttf", "SegoeIcons.ttf"):
            if (path := fonts / name).is_file():
                QFontDatabase.addApplicationFont(str(path))
    engine = QQmlEngine()
    backend = Backend()
    engine.rootContext().setContextProperty("testBackend", backend)
    engine.rootContext().setContextProperty("AppController", backend)
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 1100; height: 740; visible: true; color: Theme.surface
    ManualEditorToolbar {{ width: parent.width; hasVideo: true; resultSelected: true; projectTitle: "Video dài" }}
    SubtitleTimeline {{
        y: 54; width: parent.width; height: 310; duration: 4; position: 2
        showTimelineToolbar: true
        toolbarContent: ManualRangeTools {{ durationSeconds: 4; exportEnabled: true }}
        editorTracks: [{{track_id: "result", kind: "result", name: "Kết quả", visible: true}},
                       {{track_id: "source-video", kind: "source_video", name: "Video nguồn", visible: true}}]
        editorClips: [{{clip_id: "first", track_id: "result", kind: "result", enabled: true, start_ms: 0, duration_ms: 2000}},
                      {{clip_id: "second", track_id: "result", kind: "result", enabled: true, start_ms: 2000, duration_ms: 2000}}]
    }}
    VideoExportDialog {{ objectName: "exportDialog"; controller: testBackend }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    try:
        QTest.qWait(100)
        result_track = _visual_child(window.contentItem(), "timelineTrack-result")
        source_header = _visual_child(window.contentItem(), "timelineSourceHeader")
        assert result_track is not None and source_header is not None
        assert result_track.y() + result_track.height() <= source_header.y()
        dialog = window.findChild(QObject, "exportDialog")
        assert QMetaObject.invokeMethod(dialog, "openForSelection", Qt.DirectConnection, Q_ARG("QVariant", False))
        QTest.qWait(150)
        selector = window.findChild(QQuickItem, "exportRange")
        assert selector.property("count") == 3
        assert selector.property("currentIndex") == 0
        assert selector.property("currentValue") == ""
        selector.setProperty("currentIndex", 2)
        assert selector.property("currentValue") == "second"
        dialog.setProperty("destination", str(tmp_path / "out.mp4"))
        button = window.findChild(QObject, "confirmVideoExport")
        assert QMetaObject.invokeMethod(button, "clicked", Qt.DirectConnection)
        QTest.qWait(90)
        assert backend.calls[-1][-1] == "second"
        assert QMetaObject.invokeMethod(dialog, "openForSelection", Qt.DirectConnection, Q_ARG("QVariant", False))
        QTest.qWait(100)
        assert selector.property("currentIndex") == 0  # No cut: default to the entire video.
        dialog.close()
        QTest.qWait(160)
        backend.kept_count = 2
        assert QMetaObject.invokeMethod(dialog, "openForSelection", Qt.DirectConnection, Q_ARG("QVariant", False))
        QTest.qWait(100)
        assert selector.property("currentValue") == "@kept"
        dialog.close()
        QTest.qWait(160)
        for generation in (1, 2):
            assert QMetaObject.invokeMethod(dialog, "openForManualRange", Qt.DirectConnection,
                *(Q_ARG("QVariant", item) for item in ("video", 500, 1750, generation)))
            assert bool(dialog.property("visible")) == (generation == 2)
        selector = window.findChild(QQuickItem, "exportRange")
        assert selector.property("currentValue") == "@range"
        format_selector = window.findChild(QQuickItem, "exportFormat")
        format_selector.setProperty("currentIndex", 1)
        assert bool(dialog.property("audioOnly"))
        assert selector.property("currentValue") == "@range"
        assert window.findChild(QQuickItem, "exportFilename").property("text") == "result.wav"
        if directory := os.getenv("HAIZFLOW_UI_CAPTURE_DIR"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            QTest.qWait(160)
            assert window.grabWindow().save(str(Path(directory) / "result-export-dialog.png"))
        dialog.setProperty("destination", str(tmp_path / "out.wav"))
        assert QMetaObject.invokeMethod(button, "clicked", Qt.DirectConnection)
        QTest.qWait(160)
        assert backend.calls[-1] == ("video", str(tmp_path / "out.wav"), False, "@range", 500, 1750, 2)
        if directory:
            QTest.qWait(150)
            assert window.grabWindow().save(str(Path(directory) / "result-timeline.png"))
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()


def test_main_clip_drag_shows_insertion_guide_before_committing():
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    backend = Backend()
    engine.rootContext().setContextProperty("AppController", backend)
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    id: window
    width: 1100; height: 360; visible: true
    property string command: ""
    property int destination: -1
    SubtitleTimeline {{
        anchors.fill: parent
        duration: 8
        groupedTracks: true
        mainTrackEditable: true
        editorTracks: [{{track_id: "source-video", kind: "source_video", name: "Video nguồn", visible: true}}]
        editorClips: [
            {{clip_id: "first", track_id: "source-video", name: "Đầu", main_source: true,
              kind: "source_video", start_ms: 0, duration_ms: 4000}},
            {{clip_id: "second", track_id: "source-video", name: "Cuối", main_source: true,
              kind: "source_video", start_ms: 4000, duration_ms: 4000}}
        ]
        onMainClipSelected: id => selectedMainClip = id
        onMainClipCommand: (kind, id, value) => {{
            window.command = kind + ":" + id;
            window.destination = value;
        }}
    }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    try:
        QTest.qWait(90)
        first, second, guide = (_visual_child(window.contentItem(), name) for name in
            ("timelineSourceClip-first", "timelineSourceClip-second", "mainTrackInsertionGuide"))
        assert first is not None and second is not None and not guide.isVisible()
        start = first.mapToScene(QPointF(first.width() / 2, first.height() / 2)).toPoint()
        end = second.mapToScene(QPointF(second.width() * .8, second.height() / 2)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, QPoint(end), 15)
        assert guide.isVisible()
        assert window.property("command") == ""
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        assert not guide.isVisible()
        assert (window.property("command"), window.property("destination")) == ("move:first", 1)
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()
