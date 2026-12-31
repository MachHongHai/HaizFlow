import os
import unittest
from pathlib import Path
from unittest.mock import patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlPropertyMap
from PySide6.QtQuick import QQuickItem, QQuickView, QQuickWindow
from PySide6.QtTest import QTest


ROOT = Path(__file__).resolve().parents[1]
QML_DIR = ROOT / "src" / "haizflow" / "desktop" / "qml"


class QmlMenuTests(unittest.TestCase):
    def test_project_translation_picker_remains_editable_while_another_project_runs(self):
        for filename, indent in (("ManualTranslationToolPanel.qml", "    "),
                                 ("ProcessingSettingsForm.qml", "            ")):
            with self.subTest(panel=filename):
                source = (QML_DIR / filename).read_text(encoding="utf-8")
                picker_source = "TranslationModelCombo {" + source.split("TranslationModelCombo {", 1)[1].split(
                    "\n" + indent + "}", 1)[0] + "\n}"
                picker_source = picker_source.replace("TranslationModelCombo {", 'TranslationModelCombo { objectName: "picker";')
                engine = QQmlEngine()
                state = QQmlPropertyMap()
                for key, value in {"isProcessing": False, "isSwitchingProcessingDevice": False,
                                   "hasSelectedVideo": True, "canEditSelectedVideo": True,
                                   "translationModel": "q4"}.items():
                    state.insert(key, value)
                engine.rootContext().setContextProperty("TestController", state)
                component = QQmlComponent(engine)
                component.setData(('import QtQuick\nimport QtQuick.Layouts\nimport "."\nItem { id: root;'
                    'property bool editable: TestController.canEditSelectedVideo && TestController.hasSelectedVideo;'
                    'property var inspector: ({editable: root.editable, scheduleSave: function() {}});'
                    'property string translationModel: TestController.translationModel;'
                    'signal translationModelEdited(string value);'
                    + picker_source.replace("AppController", "TestController") + '}').encode(),
                    QUrl.fromLocalFile(str(QML_DIR / "ProjectTranslationQueueTest.qml")))
                self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
                item = component.create()
                self.assertIsNotNone(item)
                try:
                    picker = item.findChild(QQuickItem, "picker")
                    self.assertTrue(picker.isEnabled())
                    # Export/recognition in A must not lock configuration in B.
                    state.insert("isProcessing", True)
                    self.assertTrue(picker.isEnabled())
                    state.insert("translationModel", "gemini-3.5-flash-lite")
                    self.assertEqual(picker.property("currentIndex"), 1)  # Gemini provider, not a flat model index.
                    # Freeze B as soon as its immutable job enters the queue.
                    state.insert("canEditSelectedVideo", False)
                    self.assertFalse(picker.isEnabled())
                    state.insert("isProcessing", False)
                    self.assertFalse(picker.isEnabled())
                    # Navigation to an unqueued project restores editability.
                    state.insert("isProcessing", True)
                    state.insert("canEditSelectedVideo", True)
                    self.assertTrue(picker.isEnabled())
                    state.insert("isSwitchingProcessingDevice", True)
                    self.assertFalse(picker.isEnabled())
                    state.insert("isSwitchingProcessingDevice", False)
                    self.assertTrue(picker.isEnabled())
                    state.insert("hasSelectedVideo", False)
                    self.assertFalse(picker.isEnabled())
                finally:
                    item.deleteLater()
                    engine.deleteLater()
                    self.app.processEvents()

    def test_busy_progress_sweeps_the_complete_track_and_survives_resize(self):
        engine = QQmlEngine()
        component = QQmlComponent(engine)
        component.loadUrl(QUrl.fromLocalFile(str(QML_DIR / "AppProgressBar.qml")))
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        bar = component.create()
        window = QQuickWindow()
        bar.setParentItem(window.contentItem())
        bar.setWidth(400)
        bar.setHeight(6)
        bar.setProperty("indeterminate", True)
        # Keep motion stopped to inspect exact geometry at a stable phase.
        bar.setVisible(False)
        bar.setProperty("sweepPhase", 0.9)
        try:
            self.app.processEvents()
            track = bar.property("contentItem")
            fill = bar.findChild(QQuickItem, "busyProgressFill")
            self.assertIsNotNone(fill)
            for width in (400, 640, 240):
                bar.setWidth(width)
                self.app.processEvents()
                self.assertAlmostEqual(fill.x(), -fill.width() + (track.width() + fill.width()) * 0.9)
                self.assertGreater(fill.x(), track.width() * 0.8)
                self.assertGreater(fill.x() + fill.width(), track.width())
            window.resize(640, 20)
            bar.setWidth(640)
            bar.setVisible(True)
            window.show()
            positions = []
            for _ in range(44):
                QTest.qWait(40)
                positions.append(fill.x())
            self.assertLess(min(positions), 0)
            self.assertGreater(max(positions), track.width() * 0.9)
            self.assertTrue(any(after < before for before, after in zip(positions, positions[1:])))
        finally:
            bar.deleteLater()
            window.close()
            self.app.processEvents()

    def test_status_strip_only_reports_video_work_not_downloads_or_device_switches(self):
        source = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        expression = source.split('message: root.selectedTaskFailed ?', 1)[1].split('            progress:', 1)[0]
        strip = source.split('        ActivityTray {', 1)[1].split('\n    Loader {', 1)[0]
        self.assertNotIn('resourcePack', strip)
        self.assertNotIn('runtimeState', strip)
        self.assertNotIn('tiktokPublishBusy', strip)
        self.assertNotIn('downloader', strip)
        engine = QQmlEngine()
        state = QQmlPropertyMap()
        for key, value in {
            "isSwitchingProcessingDevice": True, "isProcessing": True,
            "isSelectedVideoProcessing": False, "statusMessage": "Switching processing device",
            "resourcePackBusy": False, "selectedStageLabel": "Đang nhận dạng",
            "selectedProgressDetail": "", "selectedFailureMessage": "", "tiktokPublishBusy": False,
        }.items():
            state.insert(key, value)
        engine.rootContext().setContextProperty("TestController", state)
        component = QQmlComponent(engine)
        component.setData(('import QtQuick\nimport "."\nItem { id: root\n'
            'property bool selectedTaskFailed: false;'
            'property bool exportWorking: false; property var activeExportJob: ({});'
            'property bool videoProcessing: TestController.isProcessing && !TestController.isSwitchingProcessingDevice;'
            'property bool modelStatusBusy: false; property bool selectedTaskPaused: false;'
            'property bool selectedTaskQueued: false; property string currentRoute: "settings";'
            'property string routeDownloadWorkspace: "download"; property string routePublishWorkspace: "publish";'
            'property var downloader: ({currentProjectHasWork: false});'
            'property string message: root.selectedTaskFailed ?' + expression.replace("AppController", "TestController")
            + '}').encode(), QUrl.fromLocalFile(str(QML_DIR / "StatusStripTest.qml")))
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        item = component.create()
        try:
            self.assertEqual(item.property("message"), "")
            state.insert("resourcePackBusy", True)
            self.assertEqual(item.property("message"), "")
            state.insert("isSwitchingProcessingDevice", False)
            self.assertEqual(item.property("message"), "Đang xử lý video khác")
            state.insert("isSelectedVideoProcessing", True)
            self.assertEqual(item.property("message"), "Đang nhận dạng")
            state.insert("isProcessing", False)
            self.assertEqual(item.property("message"), "")
        finally:
            item.deleteLater()
            self.app.processEvents()

    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        # These tests exercise controls, not project recovery. A QML singleton
        # must not launch an all-project migration against synthetic workspaces
        # accumulated by earlier backend tests while the GUI pumps events.
        maintenance = patch("haizflow.desktop.qml_controller.HaizFlowController._start_startup_maintenance")
        maintenance.start()
        cls.addClassCleanup(maintenance.stop)

    def test_status_strip_tracks_independent_segment_export_and_returns_to_ready(self):
        from haizflow.desktop.video_export_controller import export_job_summary

        source = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        exports = source.split('    readonly property var activeExportJob:', 1)[1].split(
            '    // qmllint disable stale-property-read', 1)[0]
        strip = source.split('        ActivityTray {', 1)[1].split('\n    Loader {', 1)[0]
        # The trailing brace belongs to Main's layout, not the tray.
        strip = strip.rsplit('\n    }', 1)[0]
        engine = QQmlEngine()
        state = QQmlPropertyMap()
        for key, value in {
            "videoExportBusy": False, "videoExportJobs": [], "isSelectedVideoProcessing": False,
            "videoExportScopeSummary": export_job_summary([]),
            "videoExportSummary": export_job_summary([]),
            "selectedStepId": "", "selectedProgress": 0, "selectedStageLabel": "",
            "selectedFailureMessage": "", "selectedProgressDetail": "",
        }.items():
            state.insert(key, value)
        engine.rootContext().setContextProperty("TestController", state)
        component = QQmlComponent(engine)
        component.setData(('import QtQuick\nimport QtQuick.Layouts\nimport "."\nItem { id: root; width: 1000; height: 40;'
            'readonly property var activeExportJob:' + exports
            + 'property bool projectWorkspaceVisible: true;'
            + 'property bool selectedTaskFailed: false; property bool videoProcessing: false;'
            'property bool selectedTaskPaused: false; property bool selectedTaskQueued: false;'
            'property bool selectedProgressMeasured: true;'
            'Item { id: videoExportJobsDialogLoader; function invoke(method, args) {} }'
            'ActivityTray {' + strip + '}').replace("AppController", "TestController").encode(),
            QUrl.fromLocalFile(str(QML_DIR / "ExportStripTest.qml")))
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        item = component.create()
        window = QQuickWindow()
        item.setParentItem(window.contentItem())
        window.resize(1000, 40)
        window.show()
        try:
            tray = item.findChild(QQuickItem, "workspaceActivityTray")
            bar = tray.findChild(QQuickItem, "activityProgressBar")
            percent = tray.findChild(QQuickItem, "activityProgressPercent")
            state.insert("videoExportBusy", True)
            for status, progress in (("pending", 0), ("exporting", 1), ("exporting", 35), ("exporting", 85)):
                jobs = [{"videoId": "long-video", "status": status,
                         "progress": progress, "rangeMs": [0, 240000]}]
                state.insert("videoExportJobs", jobs)
                state.insert("videoExportSummary", export_job_summary(jobs))
                state.insert("videoExportScopeSummary", export_job_summary(jobs))
                self.app.processEvents()
                self.assertEqual(tray.property("activityState"), "exporting")
                self.assertEqual(tray.property("message"), "Đang chuẩn bị xuất" if status == "pending" else "Đang hoàn thiện và lưu video")
                self.assertTrue(bar.property("visible"))
                self.assertFalse(tray.property("showDetails"))
                self.assertEqual(bar.property("indeterminate"), status == "pending")
                if status == "exporting":
                    self.assertAlmostEqual(tray.property("progress"), progress / 100)
                    self.assertEqual(percent.property("text"), f"{progress}%")
            for status in ("done", "cancelled", "failed"):
                jobs = [{"videoId": "long-video", "status": status, "progress": 100}]
                state.insert("videoExportJobs", jobs)
                state.insert("videoExportSummary", export_job_summary(jobs))
                state.insert("videoExportScopeSummary", export_job_summary(jobs))
                state.insert("videoExportBusy", False)
                self.app.processEvents()
                self.assertEqual(tray.property("activityState"), "ready")
                self.assertFalse(bar.property("visible"))
                self.assertFalse(tray.property("showDetails"))
        finally:
            window.close()
            item.deleteLater()
            window.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_auto_commands_match_initial_running_and_restart_states(self):
        engine = QQmlEngine()
        state = QQmlPropertyMap()
        for key, value in {
            "hasSelectedOutput": False, "hasOpenProject": True,
            "selectedOutputSource": "", "projectKey": "auto", "videoPath": "",
            "isSelectedVideoProcessing": False, "isSelectedVideoQueued": False,
            "hasSelectedVideo": False, "videoExportBusy": False,
            "selectedVideoExportActive": False,
            "selectedStatus": "pending", "selectedFailureTitle": "Failed",
            "selectedStageLabel": "Processing", "selectedElapsed": "",
        }.items():
            state.insert(key, value)
        engine.rootContext().setContextProperty("TestController", state)
        component = QQmlComponent(engine)
        component.setData((QML_DIR / "VideoCommandBar.qml").read_text(encoding="utf-8")
                          .replace("AppController", "TestController").encode(),
                          QUrl.fromLocalFile(str(QML_DIR / "VideoCommandBar.qml")))
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        item = component.create()
        window = QQuickWindow()
        window.resize(1000, 80)
        item.setParentItem(window.contentItem())
        item.setWidth(1000)
        item.setHeight(44)
        window.show()
        process = item.findChild(QObject, "autoProcessButton")
        pause = item.findChild(QObject, "autoPauseButton")
        resume = item.findChild(QObject, "autoResumeButton")
        result = item.findChild(QObject, "autoViewResultButton")
        review = item.findChild(QObject, "autoReviewButton")
        try:
            self.app.processEvents()
            self.assertFalse(process.property("visible"))
            self.assertFalse(process.property("enabled"))
            self.assertFalse(pause.property("visible"))
            state.insert("hasSelectedVideo", True)
            state.insert("videoPath", "D:/fixture.mp4")
            state.insert("selectedVideoId", "video-b")
            state.insert("videoExportBusy", True)
            state.insert("videoExportJobs", [{"videoId": "video-a", "status": "rendering"}])
            self.app.processEvents()
            self.assertTrue(process.property("enabled"))
            state.insert("videoExportJobs", [{"videoId": "video-b", "status": "rendering"}])
            state.insert("selectedVideoExportActive", True)
            self.app.processEvents()
            self.assertFalse(process.property("enabled"))
            state.insert("videoExportJobs", [])
            state.insert("selectedVideoExportActive", False)
            state.insert("videoExportBusy", False)
            for status in ("done", "failed", "cancelled"):
                state.insert("selectedStatus", status)
                self.app.processEvents()
                self.assertEqual(process.property("text"), "Xử lý lại")
                self.assertTrue(process.property("enabled"))
            state.insert("selectedStatus", "paused")
            self.app.processEvents()
            self.assertTrue(resume.property("visible"))
            self.assertFalse(process.property("visible"))
            state.insert("selectedStatus", "awaiting_review")
            self.app.processEvents()
            self.assertTrue(review.property("visible"))
            self.assertFalse(resume.property("visible"))
            state.insert("selectedStatus", "done")
            state.insert("hasSelectedOutput", True)
            state.insert("selectedOutputSource", "file:///D:/result.mp4")
            self.app.processEvents()
            self.assertTrue(result.property("visible"))
            self.assertFalse(process.property("visible"))
            state.insert("isSelectedVideoProcessing", True)
            state.insert("selectedStatus", "processing")
            self.app.processEvents()
            self.assertFalse(process.property("visible"))
            self.assertTrue(pause.property("visible"))
            self.assertFalse(result.property("visible"))
        finally:
            window.close()
            item.deleteLater()
            window.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_menu_item_keeps_its_label_after_repeated_visibility_changes(self):
        engine = QQmlEngine()
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(QML_DIR / "AppMenuItem.qml")))
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        item = component.createWithInitialProperties({"text": "Open project folder", "visible": True})
        self.assertIsNotNone(item, "\n".join(error.toString() for error in component.errors()))
        try:
            label = item.findChild(QObject, "menuItemLabel")
            self.assertIsNotNone(label)
            for collapsed in (True, False, True, False):
                item.setProperty("collapsed", collapsed)
                self.app.processEvents()
            self.assertEqual(label.property("text"), "Open project folder")
            self.assertGreater(label.property("implicitWidth"), 0)
            self.assertGreater(label.property("implicitHeight"), 0)
            item.setProperty("collapsed", True)
            self.app.processEvents()
            self.assertEqual(item.property("implicitWidth"), 0)
            self.assertEqual(item.property("implicitHeight"), 0)
        finally:
            item.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_home_search_loses_focus_outside_without_swallowing_buttons(self):
        from haizflow.desktop.models import ProjectBrowserProxyModel, ProjectListModel

        source = ProjectListModel()
        source.set_projects([dict(
            key="alpha", project_name="Alpha", project_type="manual",
            video_count=0, status="empty", progress=0, thumbnail_source="",
            updated_at="2026-10-01T13:53:00", video_size="",
        )])
        proxy = ProjectBrowserProxyModel(source)
        engine = QQmlEngine()
        engine.rootContext().setContextProperty("projectProxy", proxy)
        component = QQmlComponent(engine)
        component.setData(
            f'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    id: window
    property bool projectOpened: false
    width: 1120; height: 720; visible: true
    HomePage {{
        anchors.fill: parent; projectModel: projectProxy
        onOpenProject: window.projectOpened = true
    }}
}}'''.encode("utf-8"), QUrl(),
        )
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        window = component.create()
        self.assertIsNotNone(window)
        try:
            QTest.qWait(80)
            search = window.findChild(QQuickItem, "projectSearchField")
            button = window.findChild(QQuickItem, "newProjectButton")
            menu = window.findChild(QObject, "newProjectMenu")
            center = search.mapToScene(QPointF(search.width() / 2, search.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
            QTest.keyClick(window, Qt.Key_A)
            self.assertTrue(search.property("activeFocus"))
            self.assertEqual(proxy.query, "a")
            search.selectAll()
            QTest.mouseMove(window, QPoint(1080, 675))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(1080, 675))
            self.assertFalse(search.property("activeFocus"))
            self.assertEqual(search.property("selectedText"), "")
            self.assertEqual(proxy.query, "a")
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
            button_center = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, button_center)
            QTest.qWait(30)
            self.assertTrue(menu.property("visible"))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, button_center)
            QTest.qWait(180)
            self.assertFalse(menu.property("visible"))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, button_center)
            QTest.qWait(30)
            self.assertTrue(menu.property("visible"))
            self.assertFalse(search.property("activeFocus"))
            QTest.keyClick(window, Qt.Key_Escape)
            QTest.qWait(150)
            pending = [window.contentItem()]
            card = None
            while pending:
                item = pending.pop()
                if item.property("projectKey") == "alpha":
                    card = item
                    break
                pending.extend(item.childItems())
            self.assertIsNotNone(card)
            card_center = card.mapToScene(QPointF(card.width() / 2, card.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, card_center)
            QTest.qWait(40)
            self.assertTrue(card.findChild(QObject, "projectContextMenu").property("visible"))
            self.assertFalse(card.property("visualFocus"))
            QTest.keyClick(window, Qt.Key_Escape)
            QTest.qWait(150)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, card_center)
            self.assertTrue(window.property("projectOpened"))
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_project_deletion_keeps_browser_route_and_only_exits_workspaces(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        for handler, next_handler in (("onVideoDeleted", "onBatchDeleted"), ("onBatchDeleted", "onProjectSetupChanged")):
            body = main.split(f"function {handler}() {{", 1)[1].split(f"function {next_handler}()", 1)[0]
            self.assertIn("if (!root.projectWorkspaceVisible)", body)
            self.assertLess(body.index("return;"), body.index("root.resetRouteHistory"))

    def test_workspace_and_project_cards_only_show_keyboard_focus(self):
        engine = QQmlEngine()
        component = QQmlComponent(engine)
        component.setData(
            f'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    id: window
    width: 680; height: 720; visible: true
    property int opened: 0
    NavigationRail {{
        width: 204; height: parent.height
        onSectionRequested: function(section) {{ currentSection = section; }}
    }}
    ProjectCard {{
        objectName: "testProjectCard"
        readonly property int focusBorderWidth: background.border.width
        x: 230; y: 70; width: 240
        index: 0; projectName: "Example"; projectKey: "example"
        projectType: "batch"; videoCount: 0; status: "empty"; progress: 0
        thumbnailSource: ""; videoSize: ""
        onActivated: window.opened++
    }}
}}'''.encode("utf-8"), QUrl(),
        )
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        window = component.create()
        self.assertIsNotNone(window)
        try:
            QTest.qWait(100)
            def visual_item(name):
                pending = [window.contentItem()]
                while pending:
                    item = pending.pop()
                    if item.objectName() == name:
                        return item
                    pending.extend(item.childItems())
                self.fail(f"Missing visual item: {name}")

            home = visual_item("workspaceNav_home")
            single = visual_item("workspaceNav_single")
            home.forceActiveFocus(Qt.TabFocusReason)
            self.assertTrue(home.property("visualFocus"))
            home_center = home.mapToScene(QPointF(home.width() / 2, home.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, home_center)
            self.assertFalse(home.property("visualFocus"))
            QTest.keyClick(window, Qt.Key_Tab)
            self.assertTrue(single.property("visualFocus"))
            card = window.findChild(QQuickItem, "testProjectCard")
            menu = card.findChild(QObject, "projectContextMenu")
            card_center = card.mapToScene(QPointF(card.width() / 2, card.height() / 2)).toPoint()
            card.forceActiveFocus(Qt.TabFocusReason)
            self.assertTrue(card.property("visualFocus"))
            QTest.keyClick(window, Qt.Key_Return)
            self.assertEqual(window.property("opened"), 1)
            for _ in range(2):
                QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, card_center)
                QTest.qWait(40)
                self.assertTrue(menu.property("visible"))
                self.assertFalse(card.property("visualFocus"))
                self.assertEqual(card.property("focusBorderWidth"), 1)
                QTest.keyClick(window, Qt.Key_Escape)
                QTest.qWait(150)
                self.assertFalse(menu.property("visible"))
                self.assertFalse(card.property("visualFocus"))
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_open_menu_keeps_every_visible_item_label(self):
        engine = QQmlEngine()
        component = QQmlComponent(engine)
        qml_directory = QML_DIR.as_uri()
        component.setData(
            f'''import QtQuick
import QtQuick.Controls.Basic
import "{qml_directory}"

ApplicationWindow {{
    width: 360
    height: 240
    visible: true

    Menu {{
        id: actionMenu
        objectName: "actionMenu"
        parent: Overlay.overlay
        AppMenuItem {{ objectName: "sourceAction"; text: "Open source video"; iconGlyph: "\\uE714" }}
        AppMenuItem {{ objectName: "projectAction"; text: "Open project folder"; iconGlyph: "\\uE8B7" }}
        AppMenuItem {{ objectName: "deleteAction"; text: "Delete project"; tone: "danger"; iconGlyph: "\\uE74D" }}
    }}

    Component.onCompleted: actionMenu.open()
}}'''.encode("utf-8"),
            QUrl(),
        )
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        window = component.create()
        self.assertIsNotNone(window, "\n".join(error.toString() for error in component.errors()))
        try:
            for _ in range(3):
                self.app.processEvents()
            menu = window.findChild(QObject, "actionMenu")
            self.assertTrue(menu.property("visible"))
            for action_name, expected_text in (
                ("sourceAction", "Open source video"),
                ("projectAction", "Open project folder"),
                ("deleteAction", "Delete project"),
            ):
                action = window.findChild(QObject, action_name)
                self.assertIsNotNone(action)
                label = action.findChild(QObject, "menuItemLabel")
                self.assertIsNotNone(label)
                self.assertEqual(label.property("text"), expected_text)
                self.assertGreater(label.property("width"), 0)
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_auto_export_requires_confirmation_and_keeps_selected_preset(self):
        self._check_auto_processing_mode(reuse=False)

    def test_auto_export_passes_reuse_only_when_chosen(self):
        self._check_auto_processing_mode(reuse=True)

    def _check_auto_processing_mode(self, *, reuse):
        if os.name == "nt":
            for filename in ("SegUIVar.ttf", "segoeui.ttf", "segmdl2.ttf"):
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + filename)
        engine = QQmlEngine()
        component = QQmlComponent(engine)
        component.setData(f'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 1000; height: 800; visible: true; color: Theme.window
    QtObject {{
        id: fake; objectName: "exportController"
        readonly property bool videoExportBusy: false
        property string operation: ""
        property string chosenPreset: ""
        property bool reusesPrevious: false
        function manualExportSettings() {{
            return {{videoId: "auto-video", preset: "720p", ready: false,
                presets: [{{value: "source", label: "Theo nguồn"}}, {{value: "720p", label: "HD 720p"}}]}};
        }}
        function processVideoTo(id, preset, destination, overwrite, reuse) {{
            operation = "process"; chosenPreset = preset; reusesPrevious = reuse === true; return true;
        }}
        function exportVideoTo(id, preset, destination, overwrite) {{
            operation = "export"; chosenPreset = preset; return true;
        }}
    }}
    VideoExportDialog {{
        id: dialog; objectName: "exportDialog"; controller: fake
        Component.onCompleted: {{ openForProcessing(); destination = "D:/Exports/Project.mp4"; }}
    }}
}}'''.encode("utf-8"), QUrl())
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        window = component.create()
        self.assertIsNotNone(window, "\n".join(error.toString() for error in component.errors()))
        try:
            QTest.qWait(250)
            dialog = window.findChild(QObject, "exportDialog")
            fake = window.findChild(QObject, "exportController")
            confirm = window.findChild(QQuickItem, "confirmVideoExport")
            mode = window.findChild(QQuickItem, "exportProcessingMode")
            self.assertEqual(mode.property("currentIndex"), 0)
            if reuse:
                mode.setProperty("currentIndex", 1)
            self.assertEqual(dialog.property("reuseUnchanged"), reuse)
            self.assertEqual(fake.property("operation"), "")
            self.assertEqual(dialog.property("title"), "Xử lý và xuất video")
            self.assertTrue(confirm.property("enabled"))
            self.assertLess(dialog.property("height"), window.height() - 48)
            preview = window.grabWindow()
            if not preview.isNull():
                preview.save(str(ROOT / "build" / "auto-export-preview.png"))
            center = confirm.mapToScene(QPointF(confirm.width() / 2, confirm.height() / 2))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(center.x()), round(center.y())))
            QTest.qWait(90)  # Acknowledge first, then dispatch the captured export action.
            self.assertEqual(fake.property("operation"), "process")
            self.assertEqual(fake.property("chosenPreset"), "720p")
            self.assertEqual(fake.property("reusesPrevious"), reuse)
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_edge_popovers_stay_inside_the_window_overlay(self):
        engine = QQmlEngine()
        component = QQmlComponent(engine)
        qml_directory = QML_DIR.as_uri()
        component.setData(
            f'''import QtQuick
import QtQuick.Controls.Basic
import "{qml_directory}"

ApplicationWindow {{
    width: 420
    height: 360
    visible: true

    HelpPopover {{
        objectName: "edgeHelp"
        anchors.right: parent.right
        anchors.rightMargin: 2
        anchors.top: parent.top
        anchors.topMargin: 2
        helpText: "Long edge help content used to verify overlay placement."
    }}

    VoicePicker {{
        objectName: "edgeVoicePicker"
        width: 280
        anchors.right: parent.right
        anchors.rightMargin: 2
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 2
        currentValue: "omnivoice:male"
        model: [{{
            "voice": "omnivoice:male",
            "label": "Natural male",
            "category": "natural",
            "categoryLabel": "Tự nhiên",
            "available": true,
            "previewAvailable": true
        }}]
    }}
}}'''.encode("utf-8"),
            QUrl(),
        )
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        window = component.create()
        self.assertIsNotNone(window, "\n".join(error.toString() for error in component.errors()))
        try:
            self.app.processEvents()
            for control_name, popup_name in (
                ("edgeHelp", "helpPopoverPopup"),
                ("edgeVoicePicker", "voicePickerPopup"),
            ):
                control = window.findChild(QQuickItem, control_name)
                self.assertIsNotNone(control)
                center = control.mapToScene(QPointF(control.width() / 2, control.height() / 2))
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(center.x()), round(center.y())))
                self.app.processEvents()
                popup = window.findChild(QObject, popup_name)
                self.assertIsNotNone(popup)
                self.assertTrue(popup.property("visible"))
                self.assertGreaterEqual(float(popup.property("x")), 0)
                self.assertLessEqual(
                    float(popup.property("x")) + float(popup.property("width")),
                    float(window.width()),
                )
                self.assertGreaterEqual(float(popup.property("y")), 0)
                self.assertLessEqual(
                    float(popup.property("y")) + float(popup.property("height")),
                    float(window.height()),
                )
                if control_name == "edgeHelp":
                    control_right = control.mapToScene(QPointF(control.width(), 0)).x()
                    popup_right = float(popup.property("x")) + float(popup.property("width"))
                    self.assertAlmostEqual(popup_right, control_right, delta=12)
                popup.setProperty("visible", False)
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_batch_video_menu_does_not_offer_project_deletion(self):
        command_bar = (QML_DIR / "VideoCommandBar.qml").read_text(encoding="utf-8")
        project_actions = (QML_DIR / "ProjectHeaderActions.qml").read_text(encoding="utf-8")
        create_video_page = (QML_DIR / "CreateVideoPage.qml").read_text(encoding="utf-8")
        batch_page = (QML_DIR / "BatchPage.qml").read_text(encoding="utf-8")
        self.assertNotIn('text: qsTr("Xóa dự án")', command_bar)
        self.assertNotIn("isSelectedBatchVideo", command_bar)
        self.assertIn("ProjectHeaderActions {", batch_page)
        self.assertIn("onDeleteRequested: AppController.deleteCurrentBatch()", batch_page)
        self.assertIn("projectFolderText", project_actions)
        self.assertIn("showInputVideo", project_actions)
        self.assertNotIn("showOutputFolder", project_actions)
        self.assertNotIn("showOutputVideo", project_actions)
        self.assertNotIn('qsTr("Mở video xuất")', project_actions)
        self.assertIn("showVideoFolder", project_actions)
        self.assertIn("showTechnicalLog", project_actions)
        self.assertIn("onInputVideoRequested: AppController.openInputFile()", create_video_page)
        self.assertNotIn("AppController.openOutputFolder()", create_video_page)
        self.assertIn("readonly property bool editingBatchVideo", create_video_page)
        self.assertIn('deleteText: root.editingBatchVideo ? qsTr("Xóa video")', create_video_page)
        self.assertIn("AppController.deleteSelectedVideo()", create_video_page)
        self.assertIn("property string deleteText", project_actions)
        self.assertIn("Popup.CloseOnReleaseOutside", project_actions)
        self.assertIn("menuWasOpenOnPress || actionMenu.visible", project_actions)
        self.assertIn("closePolicy: Popup.CloseOnEscape | Popup.CloseOnReleaseOutside", project_actions)

    def test_navigation_settings_and_project_page_actions_stay_uncluttered(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        projects_page = (QML_DIR / "ProjectsPage.qml").read_text(encoding="utf-8")
        projects_hub = (QML_DIR / "ProjectsHubPage.qml").read_text(encoding="utf-8")
        navigation_rail = (QML_DIR / "NavigationRail.qml").read_text(encoding="utf-8")
        navigation_button = (QML_DIR / "TopBarNavigationButton.qml").read_text(encoding="utf-8")
        title_bar = (QML_DIR / "AppMenuBar.qml").read_text(encoding="utf-8")
        top_bar_popup = (QML_DIR / "TopBarPopupMenu.qml").read_text(encoding="utf-8")

        self.assertIn('text: qsTr("Dự án")', title_bar)
        self.assertIn('text: qsTr("Cài đặt")', title_bar)
        self.assertIn('text: qsTr("Gói tài nguyên")', title_bar)
        self.assertIn('toolTipText: qsTr("Thông tin HaizFlow")', title_bar)
        self.assertNotIn('text: I18n.t("Single projects")', title_bar)
        self.assertNotIn('text: I18n.t("Batch projects")', title_bar)
        self.assertNotIn('text: I18n.t("Download projects")', title_bar)
        self.assertIn("newDownloadProjectRequested", title_bar)
        self.assertIn("newPublishProjectRequested", title_bar)
        self.assertIn("root.toggleMenu(projectMenu, projectButton, menuWasOpenOnPress)", title_bar)
        self.assertIn("root.toggleMenu(settingsMenu, settingsButton, menuWasOpenOnPress)", title_bar)
        self.assertIn("root.settingsRequested()", title_bar)
        self.assertIn("root.aboutRequested()", title_bar)
        self.assertIn("helpMenu", title_bar)
        self.assertIn('text: qsTr("Bản quyền")', title_bar)
        self.assertIn("root.copyrightRequested()", title_bar)
        self.assertNotIn('glyph: "\\uE713"', title_bar)
        self.assertIn("parent: Overlay.overlay", title_bar)
        self.assertIn("TopBarPopupMenu {", title_bar)
        self.assertIn("border.width: 0", top_bar_popup)
        self.assertNotIn("Shortcut {", main)
        self.assertIn("NavigationRail {", main)
        self.assertNotIn("id: settingsItem", navigation_rail)
        self.assertIn('root.requestNewProject("download")', projects_hub)
        self.assertIn("GridView {", projects_hub)
        self.assertIn("AppController.deleteProjectFromBrowser(index)", projects_hub)
        self.assertIn("AppController.deleteProjectInMode(index, root.projectType)", projects_page)
        self.assertNotIn("AppController.deleteCurrentProject()", projects_page)
        self.assertIn('readonly property string routeProjects: "projects"', main)
        self.assertIn('readonly property string routeSettings: "settings"', main)
        self.assertIn('readonly property string routePackages: "packages"', main)
        self.assertIn('{ key: "home"', navigation_rail)
        for section in ("single", "manual", "batch"):
            self.assertIn(f'{{ key: "{section}"', navigation_rail)
        self.assertNotIn('{ key: "projects"', navigation_rail)
        self.assertIn('{ key: "downloads"', navigation_rail)
        self.assertIn('{ key: "social"', navigation_rail)
        self.assertNotIn('I18n.t("Single")', navigation_rail)
        self.assertNotIn('I18n.t("Manual")', navigation_rail)
        self.assertIn("SearchField {", projects_hub)
        self.assertIn("projectModel.typeFilter", projects_hub)
        self.assertIn("projectModel.statusFilter", projects_hub)
        self.assertNotIn('iconGlyph: "\\uE713"', main)
        self.assertNotIn('Layout.preferredHeight: 1\n                color: Theme.divider\n            }\n\n            StackLayout', main)
        self.assertNotIn('color: Theme.divider\n        }\n\n        RowLayout', projects_page)
        self.assertNotIn('toolTipText: I18n.t("Refresh")', projects_page)
        self.assertIn("PageHeader {", projects_page)
        self.assertNotIn('I18n.t("Recent projects")', projects_page)
        self.assertIn('objectName: "newProjectButton"', projects_page)
        self.assertEqual(projects_page.count("onClicked: root.requestNewProject()"), 1)
        self.assertNotIn('root.requestNewProject("single")', projects_hub.split("EmptyState {", 1)[1])
        self.assertNotIn('qsTr("Dự án mới")', projects_hub.split("EmptyState {", 1)[1])
        self.assertIn("StudioButton {", projects_page)
        self.assertIn("readonly property real cardWidth: Math.max(1, cellContentWidth - Theme.space20)", projects_page)
        self.assertIn('return qsTr("Dự án mới")', projects_page)
        self.assertNotIn("newProjectCardDelegate", projects_page)
        self.assertNotIn('I18n.t("Process one video")', projects_page)
        self.assertNotIn('I18n.t("Process videos in batch")', projects_page)
        create_page = (QML_DIR / "CreateVideoPage.qml").read_text(encoding="utf-8")
        self.assertIn("PageHeader {", create_page)
        for filename in ("BatchPage.qml",):
            page = (QML_DIR / filename).read_text(encoding="utf-8")
            self.assertIn("PageHeader {", page, filename)
            self.assertNotIn("anchors.margins: Theme.space20", page, filename)
        downloads = (QML_DIR / "DownloadsPage.qml").read_text(encoding="utf-8")
        self.assertIn("NavigationTabs {", downloads)
        self.assertIn("showUnderline: false", downloads)
        self.assertIn("focusPolicy: Qt.TabFocus", navigation_button)

    def test_application_menu_buttons_open_visible_overlay_popups(self):
        engine = QQmlEngine()
        component = QQmlComponent(engine)
        qml_directory = QML_DIR.as_uri()
        component.setData(
            f'''import QtQuick
import QtQuick.Controls.Basic
import "{qml_directory}"

ApplicationWindow {{
    width: 480
    height: 240
    visible: true
    AppMenuBar {{ anchors.left: parent.left; anchors.right: parent.right; height: 40 }}
}}'''.encode("utf-8"),
            QUrl(),
        )
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        window = component.create()
        self.assertIsNotNone(window, "\n".join(error.toString() for error in component.errors()))
        try:
            self.app.processEvents()
            for button_name, popup_name in (
                ("projectMenuButton", "projectMenuPopup"),
                ("settingsMenuButton", "settingsMenuPopup"),
            ):
                button = window.findChild(QQuickItem, button_name)
                popup = window.findChild(QObject, popup_name)
                self.assertIsNotNone(button)
                self.assertIsNotNone(popup)
                center = button.mapToScene(QPointF(button.property("width") / 2, button.property("height") / 2))
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(center.x()), round(center.y())))
                self.app.processEvents()
                self.assertTrue(popup.property("visible"), popup_name)
                self.assertAlmostEqual(
                    float(popup.property("width")),
                    min(float(popup.property("menuContentWidth")) + 8.0, 210.0),
                    delta=1.0,
                )
                self.assertGreaterEqual(popup.property("width"), 148)
                self.assertLess(popup.property("width"), 238)
                self.assertGreater(popup.property("height"), 1)
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(center.x()), round(center.y())))
                self.app.processEvents()
                self.assertFalse(popup.property("visible"), popup_name)
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_back_navigation_uses_the_shared_application_header(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        route_host = (QML_DIR / "RouteHost.qml").read_text(encoding="utf-8")
        title_bar = (QML_DIR / "AppMenuBar.qml").read_text(encoding="utf-8")
        downloads = (QML_DIR / "DownloadsPage.qml").read_text(encoding="utf-8")
        for filename in (
            "CreateVideoPage.qml",
            "BatchPage.qml",
            "DownloadsPage.qml",
            "ChannelDownloadPage.qml",
            "VideoDownloadPage.qml",
            "AudioDownloadPage.qml",
        ):
            source = (QML_DIR / filename).read_text(encoding="utf-8")
            self.assertNotIn("BackButton {", source, filename)
            self.assertNotIn("signal requestBack", source, filename)
        self.assertIn("signal backRequested", title_bar)
        self.assertIn("signal forwardRequested", title_bar)
        self.assertIn('glyph: "\\uE72B"', title_bar)
        self.assertIn('glyph: "\\uE72A"', title_bar)
        self.assertLess(
            title_bar.index('objectName: "homeNavigationButton"'),
            title_bar.index('objectName: "backNavigationButton"'),
        )
        self.assertLess(
            title_bar.index('objectName: "backNavigationButton"'),
            title_bar.index('objectName: "forwardNavigationButton"'),
        )
        self.assertIn("onBackRequested: root.navigateBack()", main)
        self.assertIn("onForwardRequested: root.navigateForward()", main)
        self.assertNotIn("Shortcut {", main)
        self.assertIn("function navigateBack()", main)
        self.assertIn("function navigateForward()", main)
        self.assertIn("function routeIsAvailable(route)", main)
        self.assertIn("function pruneRouteHistory()", main)
        self.assertIn("function resetRouteHistory(route)", main)
        self.assertIn("function openProjectWorkspace(projectsRoute, workspaceRoute)", main)
        self.assertIn("if (!AppController.hasOpenProject)", main)
        self.assertIn('root.workspaceRequested("single-projects", "single-workspace")', route_host)
        self.assertIn('root.workspaceRequested("batch-projects", "batch-workspace")', route_host)
        self.assertIn('root.workspaceRequested("download-projects", "download-workspace")', route_host)
        self.assertIn("readonly property bool canGoBack: false", downloads)
        self.assertIn("function navigateBack()", downloads)
        self.assertIn("function navigateForward()", downloads)
        self.assertIn("RouteHost {", main)
        self.assertIn("Layout.margins: 0", route_host)
        for filename in ("CreateVideoPage.qml", "BatchPage.qml", "DownloadsPage.qml"):
            page = (QML_DIR / filename).read_text(encoding="utf-8")
            self.assertIn("anchors.margins: UiMetrics.pageMargin", page, filename)
        self.assertNotIn("Layout.topMargin: root.width < 1400 ? 30 : 36", main)

    def test_main_uses_the_branded_window_chrome(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        navigation = (QML_DIR / "NavigationRail.qml").read_text(encoding="utf-8")
        about = (QML_DIR / "AboutDialog.qml").read_text(encoding="utf-8")
        title_bar = (QML_DIR / "AppMenuBar.qml").read_text(encoding="utf-8")

        self.assertIn(
            "flags: Qt.Window",
            main,
        )
        self.assertNotIn("Qt.FramelessWindowHint", main)
        self.assertNotIn("Qt.ExpandedClientAreaHint", main)
        self.assertNotIn("Qt.NoTitleBarBackgroundHint", main)
        self.assertNotIn("visibility: Window.FullScreen", main)
        self.assertNotIn("visibility: Window.Maximized", main)
        self.assertIn('title: ""', main)
        self.assertIn("AppMenuBar {", main)
        self.assertNotIn("WorkspaceToolbar {", main)
        self.assertFalse((QML_DIR / "WorkspaceToolbar.qml").exists())
        self.assertNotIn("visible: !root.projectWorkspaceVisible\n            Layout.fillWidth: true", main)
        self.assertNotIn("WindowResizeBorder {", main)
        self.assertNotIn("Behavior on Layout.preferredWidth", main)
        self.assertFalse((QML_DIR / "BrandMark.qml").exists())
        self.assertNotIn("BrandMark {", navigation)
        self.assertNotIn("BrandMark {", about)
        self.assertNotIn("startSystemMove()", title_bar)
        self.assertNotIn("SafeArea.margins", title_bar)
        self.assertIn("signal settingsRequested", title_bar)
        self.assertIn("AboutDialog", main)
        self.assertNotIn("HelpDialog", main)
        self.assertNotIn('readonly property string routeAbout: "about"', main)
        self.assertIn("signal newSingleProjectRequested", title_bar)
        self.assertNotIn("showMinimized()", title_bar)
        self.assertNotIn("CaptionButton", title_bar)

    def test_desktop_launcher_sets_native_window_icons_and_uses_windowed_maximize(self):
        main_py = (ROOT / "src" / "haizflow" / "desktop" / "main.py").read_text(encoding="utf-8")

        self.assertIn("LoadImageW", main_py)
        self.assertIn("wm_seticon = 0x0080", main_py)
        self.assertIn("SetClassLongPtrW", main_py)
        self.assertIn("gclp_hicon = -14", main_py)
        self.assertIn("gclp_hiconsm = -34", main_py)
        self.assertIn("_set_windows_native_window_icon(window, app_icon_path)", main_py)
        self.assertIn('if sys.platform != "win32":', main_py)
        self.assertNotIn('or not getattr(sys, "frozen", False)', main_py)
        self.assertIn('app.setApplicationDisplayName("\\u200B")', main_py)
        self.assertIn("window.showMaximized()", main_py)
        self.assertNotIn("window.showFullScreen()", main_py)

    def test_dubbing_setup_exposes_independent_audio_mix_controls(self):
        setup = (QML_DIR / "DubbingSetupPanel.qml").read_text(encoding="utf-8")
        audio_dialog = (QML_DIR / "AudioMixDialog.qml").read_text(encoding="utf-8")
        create_page = (QML_DIR / "CreateVideoPage.qml").read_text(encoding="utf-8")
        self.assertIn('audioMixDialogLoader.invoke("open", [])', setup)
        self.assertIn("AppController.browseBackgroundMusic()", setup)
        self.assertIn('backgroundMusicLinkDialogLoader.invoke("open", [])', setup)
        self.assertIn("BackgroundMusicLinkDialog", setup)
        self.assertIn("AppController.originalVolume", audio_dialog)
        self.assertIn("AppController.ttsVolume", audio_dialog)
        self.assertIn("AppController.backgroundMusicVolume", audio_dialog)
        self.assertIn("AppController.previewAudioMix()", audio_dialog)
        self.assertIn("function pausePreview()", audio_dialog)
        self.assertIn("function flushVideoSettingsSave()", audio_dialog)
        self.assertIn("flushVideoSettingsSave()", audio_dialog)
        self.assertIn("root.visible && root.previewReady", audio_dialog)
        self.assertIn("AppController.audioPreviewOriginalSource.length > 0", audio_dialog)
        self.assertIn("readonly property bool previewPlaying", audio_dialog)
        self.assertIn('actionKind: "playback"', audio_dialog)
        self.assertIn('active: root.previewPlaying', audio_dialog)
        self.assertNotIn("!AppController.enableAudioSeparation", audio_dialog)
        self.assertIn('qsTr("Âm thanh nền")', audio_dialog)
        self.assertIn("AppController.originalVolume / 100.0", audio_dialog)
        self.assertIn("AppController.ttsVolume / 100.0", audio_dialog)
        self.assertIn("AppController.backgroundMusicVolume / 100.0", audio_dialog)
        self.assertNotIn("Flickable {", create_page)
        self.assertIn("interactive: !root.wideLayout", create_page)
        self.assertIn("interactive: root.wideLayout", create_page)
        self.assertNotIn("ScrollView", setup)
        self.assertNotIn("Flickable {", setup)
        self.assertIn("availableHeight:", setup)

    def test_workspace_keeps_one_progress_card_and_moves_logs_to_header_menu(self):
        create_page = (QML_DIR / "CreateVideoPage.qml").read_text(encoding="utf-8")
        log_dialog = (QML_DIR / "ActivityLogDialog.qml").read_text(encoding="utf-8")

        self.assertIn("fillPreview: root.wideLayout", create_page)
        self.assertIn('objectName: "autoWorkspaceSettingsScroll"', create_page)
        self.assertNotIn("ActivityFeed {", create_page)
        self.assertNotIn("ActivityTray {", create_page)
        self.assertIn("showTechnicalLog: true", create_page)
        self.assertIn("ActivityLogDialog", create_page)
        self.assertIn("LogViewer", log_dialog)

    def test_translation_editor_auto_saves_and_tool_windows_have_no_minimize_control(self):
        editor = (QML_DIR / "TranslationReviewDialog.qml").read_text(encoding="utf-8")
        inspector = (QML_DIR / "SubtitleEditorInspector.qml").read_text(encoding="utf-8")
        preview = (QML_DIR / "SubtitleEditorPreview.qml").read_text(encoding="utf-8")
        workspace = (QML_DIR / "SubtitleEditorWorkspace.qml").read_text(encoding="utf-8")
        timeline = (QML_DIR / "SubtitleTimeline.qml").read_text(encoding="utf-8")
        floating_tool = (QML_DIR / "FloatingToolDialog.qml").read_text(encoding="utf-8")

        self.assertIn("modal: true", editor)
        self.assertIn("function saveDraftOnClose()", editor)
        self.assertIn("function selectSegment(index)", editor)
        self.assertNotIn("Shortcut {", editor)
        self.assertIn("function undo()", editor)
        self.assertIn("function redo()", editor)
        self.assertIn("root.commitPendingText()", editor)
        self.assertIn("SubtitleEditorWorkspace {", editor)
        self.assertIn("SubtitleEditorInspector {", workspace)
        self.assertIn("editorWorkspace.commitPendingText()", editor)
        self.assertIn("Keys.priority: Keys.BeforeItem", inspector)
        self.assertIn("event.key === Qt.Key_Z || event.key === Qt.Key_Y", inspector)
        self.assertIn("openMaximized: true", editor)
        self.assertIn("SubtitleEditorPreview {", workspace)
        self.assertIn("id: editorVideoOutput", preview)
        self.assertIn("VideoOutput.PreserveAspectFit", preview)
        self.assertIn("AppController.requestEditorPreview", editor)
        self.assertIn("AppController.editorPreviewSource", editor)
        self.assertNotIn("seekPreviewRenderTimer", editor)
        self.assertIn("Seeking never invalidates the visual cache", editor)
        self.assertNotIn("videoPlayer.source = AppController.selectedInputSource;\n            resumeAfterPreview", editor)
        self.assertIn("AppController.releaseEditorPreview();", editor)
        self.assertIn("AppController.reviewPreviewMedia", editor)
        self.assertNotIn("previewMedia.subtitleStyle", editor)
        self.assertNotIn("AppController.subtitleFontSize", editor)
        self.assertNotIn("AppController.subtitlePositionXPercent", editor)
        self.assertNotIn("AppController.subtitlePositionYPercent", editor)
        self.assertNotIn("id: watermarkPreview", editor)
        self.assertIn("id: finalMixPlayer", editor)
        self.assertIn("id: backgroundPlayer", editor)
        self.assertIn("id: musicPlayer", editor)
        self.assertIn("function reloadPreviewAudio()", editor)
        self.assertIn("root.reloadPreviewAudio();", editor)
        self.assertNotIn("OCR region", editor)
        self.assertNotIn("Vùng OCR", editor)
        self.assertIn("SplitView", workspace)
        self.assertIn("property bool videoFullscreen", editor)
        self.assertNotIn("postProcessingEdit", editor)
        self.assertNotIn('qsTr("Sửa lại phụ đề")', (QML_DIR / "VideoCommandBar.qml").read_text(encoding="utf-8"))
        self.assertIn("SubtitleTimeline", workspace)
        self.assertIn("function commitSegmentTiming", editor)
        self.assertNotIn("function addSubtitleAtPlayhead", editor)
        self.assertNotIn("function mergeSelectedWithNext", editor)
        self.assertNotIn("function deleteSelected", editor)
        self.assertNotIn("function splitSelected", editor)
        self.assertNotIn("SpinBox", editor)
        self.assertIn("WheelHandler", timeline)
        self.assertIn("target: null", timeline)
        self.assertIn("timelineGestureActive: editingClip", timeline)
        self.assertIn("interactive: !root.timelineGestureActive", timeline)
        self.assertIn("preventStealing: true", timeline)
        self.assertIn("function zoomAt", timeline)
        self.assertNotIn("function resetZoom", timeline)
        self.assertNotIn('I18n.t("Full overview")', timeline)
        self.assertNotIn('I18n.t("Selection")', timeline)
        self.assertIn("timingCommitted", timeline)
        self.assertIn("id: leftHandle", timeline)
        self.assertIn("id: rightHandle", timeline)
        self.assertIn("property real zoomFactor: 1", timeline)
        self.assertNotIn('I18n.t("Snap")', timeline)
        self.assertNotIn('I18n.t("Save draft")', editor)
        self.assertIn("function toggleMaximized()", floating_tool)
        self.assertNotIn("property bool collapsed", floating_tool)
        self.assertNotIn('I18n.t("Minimize")', floating_tool)

    def test_navigation_history_is_scoped_to_the_active_workspace(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        downloads = (QML_DIR / "DownloadsPage.qml").read_text(encoding="utf-8")

        self.assertIn("readonly property bool globalNavigationBlocked", main)
        self.assertIn("if (globalNavigationBlocked)", main)
        self.assertIn("canGoBack: root.canNavigateBack", main)
        self.assertIn("canGoForward: root.canNavigateForward", main)
        self.assertIn("function resetNavigation()", downloads)
        self.assertIn("function onWorkspaceChanged()", downloads)
        self.assertIn("root.downloader.workspaceState.page", downloads)

    def test_editor_preview_primes_a_frame_without_a_second_paused_seek(self):
        editor = (QML_DIR / "TranslationReviewDialog.qml").read_text(encoding="utf-8")
        preview = (QML_DIR / "SubtitleEditorPreview.qml").read_text(encoding="utf-8")
        workspace = (QML_DIR / "SubtitleEditorWorkspace.qml").read_text(encoding="utf-8")

        self.assertIn("id: previewPrimeTimer", editor)
        self.assertIn("playbackRate = 0.25", editor)
        self.assertIn("videoPlayer.playbackRate = root.playbackSpeed", editor)
        self.assertIn("function acceptPreviewFrame(fullscreenFrame)", editor)
        self.assertIn("function onVideoFrameChanged()", editor)
        self.assertIn("A timeout is cleanup, not proof that a frame exists", editor)
        self.assertNotIn("previewRevealTimer", editor)
        self.assertIn("property bool previewScrubbing", editor)
        self.assertIn("id: previewScrubTimer", editor)
        self.assertIn("statusVisible: root.previewStatusVisible", editor)
        self.assertIn("previewBusy: root.previewUpdateBusy", editor)
        self.assertIn("statusVisible: root.statusVisible", workspace)
        self.assertIn("visible: root.statusVisible && root.busy", preview)
        self.assertIn("property bool previewUpdateBusy", editor)
        self.assertIn("property real previewUpdateProgress", editor)
        self.assertNotIn("previewAudioStatusVisible", editor)
        self.assertNotIn('I18n.t("Updating voice")', editor)
        self.assertNotIn("BusyIndicator {", editor)

    def test_subtitle_timeline_component_loads_with_editable_segments(self):
        engine = QQmlEngine()
        warnings = []
        engine.warnings.connect(
            lambda messages: warnings.extend(message.toString() for message in messages)
        )
        component = QQmlComponent(
            engine, QUrl.fromLocalFile(str(QML_DIR / "SubtitleTimeline.qml"))
        )
        self.assertTrue(
            component.isReady(),
            "\n".join(error.toString() for error in component.errors()),
        )
        timeline = component.createWithInitialProperties(
            {
                "width": 960.0,
                "height": 250.0,
                "duration": 18.0,
                "segments": [
                    {"start": 0.5, "end": 2.4, "text": "First subtitle"},
                    {"start": 3.0, "end": 5.2, "text": "Second subtitle"},
                ],
                "editorTracks": [
                    {"track_id": "source-video", "kind": "source_video", "name": "Video"},
                    {"track_id": "subtitles", "kind": "subtitle", "name": "Subtitles"},
                    {"track_id": "music", "kind": "music", "name": "Music"},
                ],
                "editorClips": [
                    {
                        "clip_id": "music-1",
                        "track_id": "music",
                        "kind": "audio",
                        "name": "Music",
                        "start_ms": 0,
                        "duration_ms": 8000,
                        "waveform": [0.1, 0.8, 0.4, 1.0],
                    }
                ],
            }
        )
        self.assertIsNotNone(
            timeline, "\n".join(error.toString() for error in component.errors())
        )
        try:
            self.app.processEvents()
            self.assertEqual(timeline.property("zoomFactor"), 1.0)
            self.assertGreater(timeline.property("pixelsPerSecond"), 0)
            timeline.setProperty("editorClips", [])
            self.app.processEvents()
            self.assertFalse(
                [message for message in warnings if "TypeError" in message],
                "\n".join(warnings),
            )
        finally:
            timeline.deleteLater()
            engine.deleteLater()
            self.app.processEvents()

    def test_subtitle_timeline_control_wheel_zoom_keeps_clip_dragging_available(self):
        view = QQuickView()
        view.setResizeMode(QQuickView.SizeRootObjectToView)
        view.setSource(QUrl.fromLocalFile(str(QML_DIR / "SubtitleTimeline.qml")))
        self.assertEqual(view.status(), QQuickView.Ready)
        view.resize(960, 250)
        timeline = view.rootObject()
        timeline.setProperty("duration", 18.0)
        timeline.setProperty(
            "segments",
            [
                {"start": 0.5, "end": 2.4, "text": "First subtitle"},
                {"start": 3.0, "end": 5.2, "text": "Second subtitle"},
            ],
        )
        commits = []
        selections = []
        timeline.timingCommitted.connect(
            lambda index, start, end: commits.append((index, start, end))
        )
        timeline.segmentSelected.connect(selections.append)
        try:
            view.show()
            QTest.qWaitForWindowExposed(view)
            QTest.qWait(30)

            QTest.wheelEvent(
                view,
                QPoint(180, 150),
                QPoint(0, 120),
                QPoint(),
                Qt.ControlModifier,
                Qt.ScrollUpdate,
            )
            QTest.qWait(60)
            self.assertGreater(timeline.property("zoomFactor"), 1.0)

            # Drag the body of the first subtitle after zooming. A transparent
            # wheel overlay used to steal this gesture and made clips appear
            # editable only at the initial zoom level.
            # Use the rendered clip's scene coordinates. Fixed Y coordinates
            # can hit the combined voice lane under a different font/DPI.
            def find_visual(item, name):
                if item.objectName() == name:
                    return item
                for child in item.childItems():
                    match = find_visual(child, name)
                    if match is not None:
                        return match
                return None

            clip = find_visual(timeline, "subtitleTimelineClip-0")
            for _ in range(10):
                if clip is not None:
                    break
                QTest.qWait(50)
                clip = find_visual(timeline, "subtitleTimelineClip-0")
            self.assertIsNotNone(clip)
            scene_point = clip.mapToScene(QPointF(clip.width() / 2, clip.height() / 2))
            clip_x = round(scene_point.x())
            clip_y = round(scene_point.y())
            QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, QPoint(clip_x, clip_y))
            QTest.mouseMove(view, QPoint(clip_x + 60, clip_y), 20)
            QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, QPoint(clip_x + 60, clip_y))
            QTest.qWait(30)
            self.assertEqual(len(commits), 1)
            self.assertEqual(commits[0][0], 0)
            self.assertGreater(commits[0][1], 0.5)
            self.assertFalse(timeline.property("editingClip"))
            # No document controller is attached in this isolated QML test;
            # reject the edit so the clip returns to its original position.
            timeline.resolveTimingCommit(0, False)
            QTest.qWait(20)

            # A click selects the clip in place. Opening the large text editor
            # is a separate button in the inspector.
            QTest.mouseClick(
                view, Qt.LeftButton, Qt.NoModifier, QPoint(clip_x, clip_y)
            )
            QTest.qWait(30)
            self.assertEqual(selections, [0])
        finally:
            view.close()
            view.deleteLater()
            self.app.processEvents()

    def test_subtitle_can_move_past_the_source_video_end(self):
        view = QQuickView()
        view.setResizeMode(QQuickView.SizeRootObjectToView)
        view.setSource(QUrl.fromLocalFile(str(QML_DIR / "SubtitleTimeline.qml")))
        self.assertEqual(view.status(), QQuickView.Ready)
        view.resize(900, 250)
        timeline = view.rootObject()
        timeline.setProperty("duration", 4.0)
        timeline.setProperty("segments", [
            {"start": 2.0, "end": 3.0, "text": "Last line"},
        ])
        commits = []
        timeline.timingCommitted.connect(
            lambda index, start, end: commits.append((index, start, end))
        )
        try:
            view.show()
            QTest.qWaitForWindowExposed(view)
            QTest.qWait(60)

            def find_clip(item):
                if item.objectName() == "subtitleTimelineClip-0":
                    return item
                for child in item.childItems():
                    found = find_clip(child)
                    if found is not None:
                        return found
                return None

            clip = find_clip(timeline)
            # Delegate creation can be deferred when the full suite has just
            # released inference runtimes; wait for the item, not one frame.
            for _ in range(100):
                if clip is not None:
                    break
                QTest.qWait(20)
                clip = find_clip(timeline)
            self.assertIsNotNone(clip)
            center = clip.mapToScene(QPointF(clip.width() / 2, clip.height() / 2))
            start = QPoint(round(center.x()), round(center.y()))
            finish = QPoint(start.x() + 300, start.y())
            QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(view, finish, 20)
            QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, finish)
            QTest.qWait(30)
            self.assertEqual(len(commits), 1)
            self.assertGreater(commits[0][2], 4.0)
        finally:
            view.close()
            view.deleteLater()
            self.app.processEvents()

    def test_batch_workspace_uses_the_fixed_warm_graphite_accent(self):
        batch_page = (QML_DIR / "BatchPage.qml").read_text(encoding="utf-8")
        theme = (QML_DIR / "Theme.qml").read_text(encoding="utf-8")

        primary = batch_page.split('objectName: "batchProcessButton"', 1)[1].split("onExecute:", 1)[0]
        self.assertIn('variant: "primary"', primary)
        button = (QML_DIR / "AppButton.qml").read_text(encoding="utf-8")
        self.assertRegex(button, r'root\.tone === "primary" \? \([^\n]+: Theme\.interactive\)')
        self.assertIn("Theme.surfaceElevated", batch_page)
        self.assertIn("Theme.divider", batch_page)
        self.assertNotIn("Theme.blueSurface", batch_page)
        self.assertNotIn("Theme.violetSurface", batch_page)
        self.assertIn('qsTr("Hàng đợi xử lý")', batch_page)
        self.assertIn('readonly property color interactive: "#C4915E"', theme)
        self.assertNotIn('readonly property color violet:', theme)
        self.assertNotIn('readonly property color blueSurface:', theme)
        self.assertIn('readonly property color warmSurface:', theme)
        self.assertNotIn("darkMode", theme)
        settings = (QML_DIR / "SettingsPage.qml").read_text(encoding="utf-8")
        self.assertNotIn('I18n.t("Theme")', settings)
        self.assertNotIn("AppTabBar {", settings)
        self.assertNotIn("sectionIndex", settings)

    def test_background_music_link_import_stays_in_the_project_audio_flow(self):
        dialog = (QML_DIR / "BackgroundMusicLinkDialog.qml").read_text(encoding="utf-8")
        self.assertIn("controller.importBackgroundMusicFromLink", dialog)
        self.assertIn("controller.cancelBackgroundMusicLinkImport()", dialog)
        self.assertIn("controller.backgroundMusicImportBusy", dialog)
        self.assertIn("submitted = root.busy", dialog)
        self.assertIn("root.opened && root.submitted", dialog)
        self.assertNotIn("InlineBanner", dialog)

    def test_audio_download_source_switch_enables_local_file_import(self):
        page = (QML_DIR / "AudioDownloadPage.qml").read_text(encoding="utf-8")
        self.assertIn('property string sourceMode: String(downloader.workspaceState.audioMode || "link")', page)
        self.assertIn('currentValue: root.sourceMode', page)
        self.assertIn('root.sourceMode = value', page)
        self.assertIn('root.downloader.chooseAudioSource()', page)

    def test_download_workspace_uses_compact_tabs_without_legacy_choice_cards(self):
        page = (QML_DIR / "DownloadsPage.qml").read_text(encoding="utf-8")
        child_pages = [
            (QML_DIR / filename).read_text(encoding="utf-8")
            for filename in ("VideoDownloadPage.qml", "ChannelDownloadPage.qml", "AudioDownloadPage.qml")
        ]
        self.assertFalse((QML_DIR / "DownloadActionCard.qml").exists())
        self.assertNotIn("DownloadActionCard {", page)
        self.assertNotIn("AppTabBar {", page)
        self.assertIn("NavigationTabs {", page)
        self.assertIn("showUnderline: false", page)
        self.assertIn('label: qsTr("Video"), value: "video"', page)
        self.assertIn('label: qsTr("Kênh"), value: "channel"', page)
        self.assertIn('label: qsTr("Âm thanh"), value: "audio"', page)
        self.assertEqual(page.count("DownloadQueueStatus {"), 1)
        for child_page in child_pages:
            self.assertNotIn("PageHeader {", child_page)
            self.assertNotIn("Panel {", child_page)
            self.assertNotIn("DownloadQueueStatus {", child_page)

    def test_primary_pages_share_title_alignment_and_download_destination(self):
        route_host = (QML_DIR / "RouteHost.qml").read_text(encoding="utf-8")
        header = (QML_DIR / "PageHeader.qml").read_text(encoding="utf-8")
        settings_shell = (QML_DIR / "SettingsPageShell.qml").read_text(encoding="utf-8")
        self.assertIn("implicitHeight: Math.max(48", header)
        self.assertIn("PageHeader {", settings_shell)
        self.assertIn("property int horizontalInset: UiMetrics.pageMargin", settings_shell)
        home_route = route_host.split("    HomePage {", 1)[1].split("    ProjectsHubPage {", 1)[0]
        self.assertIn("Layout.margins: 0", home_route)
        self.assertIn("ProjectsHubPage {", (QML_DIR / "HomePage.qml").read_text(encoding="utf-8"))
        self.assertIn("anchors.margins: UiMetrics.pageMargin", (QML_DIR / "ProjectsHubPage.qml").read_text(encoding="utf-8"))
        self.assertNotIn("UiMetrics.pageMargin + Theme.space12", home_route)
        for filename in ("ProjectsPage.qml", "ProjectsHubPage.qml", "DownloadsPage.qml", "SocialPublishPage.qml"):
            self.assertIn("PageHeader {", (QML_DIR / filename).read_text(encoding="utf-8"), filename)
        for filename in ("VideoDownloadPage.qml", "AudioDownloadPage.qml", "ChannelDownloadPage.qml"):
            self.assertIn("DownloadDestinationRow {", (QML_DIR / filename).read_text(encoding="utf-8"), filename)

    def test_downloads_are_project_backed_and_available_from_the_project_menu(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        route_host = (QML_DIR / "RouteHost.qml").read_text(encoding="utf-8")
        menu = (QML_DIR / "AppMenuBar.qml").read_text(encoding="utf-8")
        setup = (QML_DIR / "ProjectSetupDialog.qml").read_text(encoding="utf-8")
        downloads = (QML_DIR / "DownloadsPage.qml").read_text(encoding="utf-8")

        self.assertIn('readonly property string routeDownloadProjects: "download-projects"', main)
        self.assertIn("AppController.downloadProjectModel", route_host)
        self.assertIn('root.newProjectRequested("download", "download-projects")', route_host)
        self.assertIn("signal newDownloadProjectRequested", menu)
        self.assertIn('text: qsTr("Dự án Tải xuống mới")', menu)
        self.assertIn('["batch", "manual", "download", "publish"].includes(type)', setup)
        self.assertIn("required property string projectName", downloads)
        self.assertIn("property int currentPage:", downloads)
        self.assertIn("downloader.workspaceState.page || 0", downloads)
        self.assertIn("VideoDownloadPage", downloads)
        self.assertIn("ChannelDownloadPage", downloads)
        self.assertIn("AudioDownloadPage", downloads)

    def test_edit_history_has_its_own_top_level_menu(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        menu = (QML_DIR / "AppMenuBar.qml").read_text(encoding="utf-8")
        setup = (QML_DIR / "DubbingSetupPanel.qml").read_text(encoding="utf-8")
        audio = (QML_DIR / "AudioMixDialog.qml").read_text(encoding="utf-8")

        self.assertIn('objectName: "editMenuButton"', menu)
        self.assertIn('text: qsTr("Chỉnh sửa")', menu)
        self.assertIn('text: qsTr("Hoàn tác")', menu)
        self.assertIn('text: qsTr("Làm lại")', menu)
        self.assertIn("onUndoRequested: AppController.undoEdit()", main)
        self.assertIn("onRedoRequested: AppController.redoEdit()", main)
        self.assertIn('AppController.setEditHistoryScope("settings")', main)
        self.assertIn('AppController.setEditHistoryScope("project")', main)
        self.assertIn('AppController.setEditHistoryScope("video")', main)
        self.assertNotIn("onUndoRequested: root.navigateBack()", main)
        self.assertIn("AppController.captureVideoSettingsDraft(pendingSettingsVideoId)", setup)
        self.assertIn("AppController.persistVideoSettingsFor(root.pendingSettingsVideoId)", setup)
        self.assertIn("AppController.captureVideoSettingsDraft(pendingSettingsVideoId)", audio)

    def test_download_single_batch_and_publish_workspaces_are_exposed(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        route_host = (QML_DIR / "RouteHost.qml").read_text(encoding="utf-8")
        menu = (QML_DIR / "AppMenuBar.qml").read_text(encoding="utf-8")
        setup = (QML_DIR / "ProjectSetupDialog.qml").read_text(encoding="utf-8")

        self.assertIn('readonly property string routeDownloadProjects: "download-projects"', main)
        self.assertIn('readonly property string routeSingleProjects: "single-projects"', main)
        self.assertIn('readonly property string routeBatchProjects: "batch-projects"', main)
        self.assertIn('readonly property string routePublishProjects: "publish-projects"', main)
        self.assertEqual(menu.count("signal new"), 4)
        self.assertIn("signal newSingleProjectRequested", menu)
        self.assertIn("signal newBatchProjectRequested", menu)
        self.assertIn("signal newDownloadProjectRequested", menu)
        self.assertIn("signal newPublishProjectRequested", menu)
        self.assertIn('root.newProjectRequested("download", "download-projects")', route_host)
        self.assertIn('root.newProjectRequested("publish", "publish-projects")', route_host)
        self.assertIn('["batch", "manual", "download", "publish"].includes(type)', setup)
        self.assertIn('projectType === "batch"', setup)
        self.assertIn('projectType === "download"', setup)
        self.assertIn('projectType === "publish"', setup)

    def test_social_publishing_uses_zernio_without_browser_automation(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        route_host = (QML_DIR / "RouteHost.qml").read_text(encoding="utf-8")
        page = (QML_DIR / "SocialPublishPage.qml").read_text(encoding="utf-8")
        controller = (ROOT / "src" / "haizflow" / "desktop" / "social_publish_controller.py").read_text(
            encoding="utf-8"
        )
        service = (ROOT / "src" / "haizflow" / "services" / "zernio.py").read_text(encoding="utf-8")
        connection_bar = (QML_DIR / "SocialConnectionBar.qml").read_text(encoding="utf-8")
        post_options = (QML_DIR / "ZernioPostOptionsDialog.qml").read_text(encoding="utf-8")
        row = (QML_DIR / "SocialPublishRow.qml").read_text(encoding="utf-8")
        guide = (QML_DIR / "ZernioGuideDialog.qml").read_text(encoding="utf-8")
        connections = (QML_DIR / "ZernioConnectionDialog.qml").read_text(encoding="utf-8")
        key_dialog = (QML_DIR / "ZernioApiKeyDialog.qml").read_text(encoding="utf-8")
        combined = "\n".join((main, page, connection_bar, guide, key_dialog, controller, service)).lower()

        self.assertIn('readonly property string routePublishProjects: "publish-projects"', main)
        self.assertIn("SocialPublishPage", route_host)
        self.assertIn("SocialConnectionBar", page)
        self.assertIn('qsTr("Kết nối đăng bài")', connection_bar)
        self.assertIn('qsTr("Tùy chọn bài đăng")', page)
        self.assertIn("zernioSetupPanel.openPostOptions()", page)
        self.assertIn("function openPostOptions()", connection_bar)
        self.assertFalse((QML_DIR / "ZernioAccessPanel.qml").exists())
        self.assertFalse((QML_DIR / "ZernioSetupPanel.qml").exists())
        self.assertIn('qsTr("Hướng dẫn")', connection_bar)
        self.assertIn('qsTr("API key")', connection_bar)
        self.assertNotIn("ZernioGuideDialog", page)
        self.assertIn('AppController.requestApiKeyGuide("zernio")', page)
        self.assertIn("ZernioGuideDialog", (QML_DIR / "ApiKeysPage.qml").read_text(encoding="utf-8"))
        self.assertIn("ZernioSetupStep", guide)
        self.assertIn("zernioConnectedAccountCount", connection_bar)
        self.assertNotIn('I18n.t("Zernio setup")', connection_bar)
        self.assertIn('qsTr("Thêm video")', page)
        self.assertIn('qsTr("Từ dự án")', page)
        self.assertIn('projectSourceDialogLoader.invoke("openForSelection", [])', page)
        self.assertIn('qsTr("Từ tệp")', page)
        self.assertIn('qsTr("Từ thư mục")', page)
        self.assertIn("browseSocialPublishVideos", page)
        self.assertIn("browseSocialPublishFolder", page)
        self.assertIn("menuWasOpenOnPress", page)
        self.assertIn('qsTr("Nội dung mặc định")', page)
        self.assertIn('qsTr("Chỉnh nội dung")', page)
        self.assertLess(page.index("SocialConnectionBar"), page.index('qsTr("Nội dung mặc định")'))
        self.assertLess(page.index('qsTr("Nội dung mặc định")'), page.index('qsTr("Hàng đợi đăng")'))
        self.assertNotIn("Layout.preferredWidth: 3", page)
        self.assertLess(page.index('qsTr("Nội dung mặc định")'), page.index('qsTr("Hàng đợi đăng")'))
        self.assertNotIn("Layout.fillHeight: true\n                Layout.preferredWidth", page)
        self.assertIn("Menu {", connection_bar)
        self.assertIn("apiKeyManagementRequested", connection_bar)
        self.assertIn("disconnectZernioConnection", connections)
        self.assertIn('qsTr("Ngắt kết nối")', connections)
        self.assertIn('onApiKeyManagementRequested: AppController.requestApiKeySettings("zernio")', page)
        self.assertIn("zernioConnectedAccountCount >= 2", connections)
        self.assertNotIn("showProjectAction", guide)
        self.assertNotIn("chooseConnectionRequested", guide)
        self.assertIn("onActiveChanged", main)
        self.assertIn("reconcileZernioConnections", main)
        connection_open = connections.split("Connections {", 1)[0]
        self.assertNotIn("refreshZernioConnections", connection_open)
        self.assertIn("reconcileZernioConnections", connection_open)
        self.assertIn("openZernioSignIn", guide)
        self.assertIn("openZernioApiKeys", guide)
        self.assertIn("connectZernioPlatform", connections)
        self.assertIn("selectZernioConnection", connections)
        for platform in ("tiktok", "youtube", "facebook", "instagram"):
            self.assertIn(f'"key": "{platform}"', connections)
        for platform in ("tiktok", "facebook", "instagram"):
            self.assertIn(f'root.platform === "{platform}"', post_options)
        self.assertIn("zernioPrivacyLevels", post_options)
        self.assertIn('qsTr("Làm mới")', connections)
        self.assertNotIn('I18n.t("Sync connections")', connections)
        self.assertNotIn("consentCheck", page)
        self.assertNotIn('I18n.t("Refresh status")', page)
        self.assertIn("publishConfirmationLoader", page)
        api_page = (QML_DIR / "ApiKeysPage.qml").read_text(encoding="utf-8")
        api_form = (QML_DIR / "ApiKeyEntryForm.qml").read_text(encoding="utf-8")
        self.assertIn("TextInput.Password", api_form)
        self.assertIn("removeZernioApiKey", api_page)
        self.assertNotIn("apiKeyDialogLoader", page)
        self.assertNotIn("clearZernioApiKey", page)
        self.assertNotIn("clearZernioApiKey", connection_bar)
        credential_store = (ROOT / "src" / "haizflow" / "services" / "zernio_keys.py").read_text(encoding="utf-8")
        self.assertIn("zernio_keys.add_named_key", controller)
        self.assertIn("secure_credentials.write_secret", credential_store)
        self.assertNotIn('I18n.t("Open published post")', row)
        self.assertIn('collapsed: root.published || root.publishStatus === "scheduled"', row)
        self.assertIn('"/media/presign"', service)
        self.assertIn('"/posts"', service)
        self.assertNotIn("playwright", combined)
        self.assertNotIn("selenium", combined)
        self.assertNotIn("tiktok studio", combined)

    def test_platform_selector_uses_rendered_marks_and_languages_stay_textual(self):
        platform_picker = (QML_DIR / "ChannelDownloadPage.qml").read_text(encoding="utf-8")
        language_picker = (QML_DIR / "SearchableLanguageCombo.qml").read_text(encoding="utf-8")
        settings = (QML_DIR / "SettingsPage.qml").read_text(encoding="utf-8")
        self.assertIn('logoRole: "platform"', platform_picker)
        self.assertIn("logoModel: root.platformOptions", platform_picker)
        self.assertIn("PlatformLogo", (QML_DIR / "AppComboBox.qml").read_text(encoding="utf-8"))
        self.assertIn('"youtube": { "glyph": "▶"', (QML_DIR / "PlatformLogo.qml").read_text(encoding="utf-8"))
        self.assertNotIn("LanguageFlag", language_picker)
        self.assertNotIn('"flag": "vi"', settings)

    def test_app_settings_require_explicit_apply(self):
        settings = (QML_DIR / "SettingsPage.qml").read_text(encoding="utf-8")

        self.assertIn("function applyDraft()", settings)
        self.assertNotIn("applyTimer", settings)
        self.assertNotIn("onVisibleChanged:", settings)
        self.assertIn("hasPendingChanges", settings)
        self.assertIn("applyDraft()", settings)
        self.assertIn('objectName: "applyGeneralSettingsButton"', settings)
        self.assertIn("AppController.applyGeneralSettings", settings)
        self.assertNotIn("AppController.setProcessingDevice", settings)
        self.assertNotIn("AppController.setKeepModelsWarm", settings)

    def test_language_labels_are_names_without_codes(self):
        from haizflow.desktop.presenters import language_label

        self.assertEqual(language_label("vi", "vi"), "Tiếng Việt")
        self.assertEqual(language_label("en", "en"), "English")

    def test_combo_focus_is_keyboard_only_and_language_search_is_stable(self):
        combo = (QML_DIR / "AppComboBox.qml").read_text(encoding="utf-8")
        language_picker = (QML_DIR / "SearchableLanguageCombo.qml").read_text(encoding="utf-8")
        self.assertIn("focusPolicy: Qt.TabFocus", combo)
        self.assertIn("contentItem: ColumnLayout", language_picker)
        self.assertIn("if (languagePopup.visible)", language_picker)
        self.assertIn("root.openPicker(true);", language_picker)
        self.assertNotIn("property bool userEditing", language_picker)

    def test_processing_projects_can_import_from_download_projects(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        source_panel = (QML_DIR / "SourceMediaPanel.qml").read_text(encoding="utf-8")
        source_player = (QML_DIR / "SourceVideoPlayer.qml").read_text(encoding="utf-8")
        batch_page = (QML_DIR / "BatchPage.qml").read_text(encoding="utf-8")
        dialog = (QML_DIR / "DownloadProjectSourceDialog.qml").read_text(encoding="utf-8")
        import_button = (QML_DIR / "MediaSourceImportButton.qml").read_text(encoding="utf-8")

        self.assertIn("DownloadProjectSourceDialog", main)
        self.assertIn("requestDownloadProjectImport", source_panel)
        self.assertIn("MediaSourceImportButton", source_panel)
        self.assertIn("SourceVideoPlayer", source_panel)
        self.assertIn("MediaPlayer {", source_player)
        self.assertIn("PreviewTransport {", source_player)
        self.assertIn("id: fullscreenPopup", source_player)
        self.assertIn("AppController.selectedInputSource", source_panel)
        self.assertIn("requestDownloadProjectImport", batch_page)
        self.assertIn("MediaSourceImportButton", batch_page)
        entries = [import_button.index(f'text: qsTr("{label}")')
                   for label in ("Tệp", "Liên kết", "Từ dự án tải xuống")]
        self.assertEqual(entries, sorted(entries))
        self.assertIn("model: root.includeLibrary ? 1 : 0", import_button)
        self.assertIn("sourceMenu.insertItem(2, item)", import_button)
        self.assertIn("AppController.downloadProjectSourceModel", dialog)
        self.assertIn("AppController.importSelectedDownloadProjectVideos", dialog)

    def test_model_setup_overlay_is_unloaded_after_setup_finishes(self):
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")

        self.assertIn("id: modelSetupOverlayLoader", main)
        self.assertIn("active: AppController.modelSetupVisible", main)
        self.assertIn("sourceComponent: Component", main)

    def test_voice_clone_uses_an_audio_sample_and_supports_in_app_recording(self):
        dialog = (QML_DIR / "VoiceCloneDialog.qml").read_text(encoding="utf-8")
        controller = (ROOT / "src" / "haizflow" / "desktop" / "qml_controller.py").read_text(encoding="utf-8")

        self.assertIn("startVoiceCloneRecording", dialog)
        self.assertIn("finishVoiceCloneRecording", dialog)
        self.assertIn("cancelVoiceCloneRecording", dialog)
        self.assertIn("voiceCloneReferenceAnalysis", dialog)
        self.assertIn("samplePlayer.position / playableDurationMs", dialog)
        self.assertIn("root.waveformPeaks[index]", dialog)
        self.assertIn("root.livePeaks[index]", dialog)
        self.assertIn("samplePlayer", dialog)
        self.assertIn('qsTr("Ghi lại")', dialog)
        self.assertNotIn("Math.sin", dialog)
        self.assertNotIn("TextArea", dialog)
        self.assertNotIn("Save voice", dialog)
        self.assertNotIn("Remove sample", dialog)
        self.assertIn("def startVoiceCloneRecording", controller)
        self.assertIn("def finishVoiceCloneRecording", controller)

    def test_processing_settings_use_one_multiple_speaker_option_and_close_only_help(self):
        settings = (QML_DIR / "ProcessingSettingsForm.qml").read_text(encoding="utf-8")
        help_label = (QML_DIR / "SettingLabel.qml").read_text(encoding="utf-8")
        help_popover = (QML_DIR / "HelpPopover.qml").read_text(encoding="utf-8")

        picker = (QML_DIR / "VoicePicker.qml").read_text(encoding="utf-8")
        self.assertIn('qsTr("Nhận diện nhiều người nói")', picker)
        self.assertIn('allowMultipleSpeakers: root.ttsProvider.indexOf("omnivoice") === 0', settings)
        self.assertIn('speakerModeEdited(voice === "omnivoice:multiple" ? "multiple" : "single")', settings)
        self.assertNotIn('speakerModeEdited(checked ?', settings)
        self.assertNotIn('qsTr("Một giọng")', settings)
        self.assertNotIn('qsTr("Nhiều người")', settings)
        self.assertIn("HelpPopover {", help_label)
        self.assertIn("parent: Overlay.overlay", help_popover)
        self.assertIn("function updateHelpAnchor()", help_popover)
        self.assertIn("root.mapToItem(overlay, 0, 0)", help_popover)
        self.assertIn("property real anchorX", help_popover)
        self.assertIn("parent.width - width - Theme.space8", help_popover)
        self.assertIn("parent.height - Theme.space8", help_popover)
        self.assertIn("Popup.CloseOnEscape | Popup.CloseOnReleaseOutside", help_popover)
        self.assertIn('qsTr("Đóng")', help_popover)
        self.assertNotIn("Maximize", help_label)


if __name__ == "__main__":
    unittest.main()
