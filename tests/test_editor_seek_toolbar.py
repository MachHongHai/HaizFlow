"""Editor seek controls use the preview clock without starting playback."""
import os
from pathlib import Path

from PySide6.QtCore import QMetaObject, QObject, Q_ARG, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest


def test_short_and_long_seek_actions_are_in_the_preview_transport():
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    qml_dir = Path(__file__).parents[1] / "src/haizflow/desktop/qml"
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import QtQuick.Controls.Basic
import "{qml_dir.as_uri()}"
ApplicationWindow {{
    width: 1100; height: 440; visible: true; color: Theme.surface
    QtObject {{
        id: host
        property var manualPreviewAudio: QtObject {{
            property string nativeSource: ""
            function seek(seconds) {{}}
            function synchronize(seconds, playing, muted, embedded) {{}}
        }}
    }}
    ManualComparePreview {{
        objectName: "preview"; anchors.fill: parent; controller: host
        resultSource: "file:///seek-fixture.mp4"; sequenceDurationSeconds: 60
    }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    try:
        QTest.qWait(80)
        preview = window.findChild(QQuickItem, "preview")

        def visual_children(item):
            for child in item.childItems():
                yield child
                yield from visual_children(child)

        def seek_from(seconds):
            assert QMetaObject.invokeMethod(preview, "seekTo", Qt.DirectConnection, Q_ARG("QVariant", seconds))

        controls = {item.objectName(): item for item in visual_children(preview)}
        for offset, start, expected in [(-15, 10, 0), (15, 20, 35), (15, 55, 60)]:
            button = controls.get(f"manualSeek{offset}")
            assert button and button.property("visible") and button.property("enabled")
            assert button.property("offsetSeconds") == offset
            assert button.property("toolTipText") and button.width() >= 32
            seek_from(start)
            assert QMetaObject.invokeMethod(button, "clicked", Qt.DirectConnection)
            assert preview.property("positionSeconds") == expected
        options = controls["manualPreviewOptionsButton"]
        menu = options.findChild(QObject, "manualPreviewOptionsMenu")
        for offset, start, expected in [(-30, 38, 8), (30, 23, 53)]:
            seek_from(start)
            if not menu.property("visible"):
                assert QMetaObject.invokeMethod(options, "clicked", Qt.DirectConnection)
            QTest.qWait(30)
            action = options.findChild(QObject, f"manualSeek{offset}")
            assert action and action.property("visible")
            assert QMetaObject.invokeMethod(action, "triggered", Qt.DirectConnection)
            assert preview.property("positionSeconds") == expected
            if menu.property("visible"):
                assert QMetaObject.invokeMethod(menu, "close", Qt.DirectConnection)
            QTest.qWait(100)
        assert not preview.property("resultPlaybackRequested")
        assert not preview.property("inputPlaybackRequested")
        if directory := os.getenv("HAIZFLOW_UI_CAPTURE_DIR"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            assert window.grabWindow().save(str(Path(directory) / "editor-seek-toolbar.png"))
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()
