"""Exercise actual project card selection and confirmation in an isolated Qt process."""

import os
import subprocess
import sys
from pathlib import Path


def test_bulk_selection_qml():
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve())],
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


if __name__ == "__main__":
    from PySide6.QtCore import QObject, Property, QPointF, Qt, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest

    from haizflow.desktop.models import ProjectBrowserProxyModel, ProjectListModel

    class Controller(QObject):
        def __init__(self):
            super().__init__()
            self.removed = []

        @Property(str, constant=True)
        def projectCatalogState(self):
            return "ready"

        @Slot("QVariantList", result=bool)
        def deleteProjectsByKey(self, ids):
            self.removed.append(list(ids))
            return True

    app = QGuiApplication([])
    engine = QQmlEngine()
    warnings = []
    engine.warnings.connect(lambda errors: warnings.extend(item.toString() for item in errors))
    catalog = ProjectListModel()
    catalog.set_projects([{
        "key": f"project-{index}", "project_name": f"{'Match' if index < 28 else 'Other'} {index:02}",
        "project_type": "manual", "video_count": 0, "status": "empty",
        "progress": 0, "thumbnail_source": "", "activity_at": f"{index:02}",
    } for index in range(40)])
    proxy = ProjectBrowserProxyModel(catalog)
    controller = Controller()
    engine.rootContext().setContextProperty("AppController", controller)
    engine.rootContext().setContextProperty("projectProxy", proxy)
    directory = Path(__file__).resolve().parents[1] / "src/haizflow/desktop/qml"
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import QtQuick.Controls.Basic
import "{directory.as_uri()}"
ApplicationWindow {{
    width: 980; height: 620; visible: true
    property int opened: 0
    ProjectsHubPage {{
        anchors.fill: parent
        projectModel: projectProxy
        onOpenProject: (index, projectType) => opened++
    }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    QTest.qWait(80)

    def descendants(item):
        for child in item.childItems():
            yield child
            yield from descendants(child)

    def click(name):
        for item in descendants(window.contentItem()):
            if item.objectName() != name or not item.isVisible() or not item.isEnabled():
                continue
            point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
            if 0 <= point.x() < window.width() and 0 <= point.y() < window.height():
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
                break
        else:
            raise AssertionError(name)
        QTest.qWait(60)

    def selection_count():
        return len(window.findChild(QQuickItem, "bulkSelectionBar").property("selectedIds").toVariant())

    proxy.query = "Match"
    toggle = window.findChild(QQuickItem, "bulkSelectionStart")
    position = toggle.mapToScene(QPointF())
    width = toggle.width()
    click("bulkSelectionStart")
    assert toggle.objectName() == "bulkSelectionDone"
    assert abs(toggle.mapToScene(QPointF()).x() - position.x()) <= 1
    assert abs(toggle.width() - width) <= 1
    click("bulkSelectionAll")
    assert selection_count() == 28  # Includes cards outside the viewport.
    click("bulkSelectionAll")
    assert selection_count() == 0
    click("projectCardBackground")
    assert selection_count() == 1, (selection_count(), window.property("opened"), warnings)
    assert window.property("opened") == 0
    click("bulkSelectionAll")
    search = window.findChild(QQuickItem, "projectSearchField")
    search.forceActiveFocus(Qt.OtherFocusReason)
    QTest.keyClick(window, Qt.Key_Delete)
    QTest.qWait(90)
    dialog = window.findChild(QObject, "bulkRemovalDialog")
    assert not dialog.property("visible")
    click("bulkSelectionAll")
    click("bulkSelectionAll")
    QTest.keyClick(window, Qt.Key_Delete)
    QTest.qWait(90)
    assert dialog.property("visible")
    assert not controller.removed
    QTest.keyClick(window, Qt.Key_Escape)
    QTest.qWait(90)
    assert not controller.removed
    assert selection_count() == 28

    # Reordering while confirmation is open cannot change which IDs are sent.
    click("bulkSelectionRemove")
    proxy.sortMode = "name"
    click("bulkRemovalConfirm")
    assert len(controller.removed) == 1
    assert set(controller.removed[0]) == {f"project-{index}" for index in range(28)}
    assert not window.findChild(QQuickItem, "bulkSelectionBar").property("active")

    # Filtering out the selection prevents a now-hidden item from being removed.
    click("bulkSelectionStart")
    click("bulkSelectionAll")
    click("bulkSelectionRemove")
    proxy.query = "Other"
    QTest.qWait(60)
    assert selection_count() == 0
    assert not window.findChild(QQuickItem, "bulkRemovalConfirm").isEnabled()
    assert len(controller.removed) == 1
    assert not warnings, warnings
    window.close()
    window.deleteLater()
    app.processEvents()
