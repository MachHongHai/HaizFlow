"""Pointer selection and repeated-save regressions using the production QML."""

import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QPointF, Qt, QUrl, Property, Slot, Signal
from PySide6.QtGui import QFontDatabase, QGuiApplication, QInputMethodEvent, QWheelEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlPropertyMap, QQmlExpression
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest


QML_DIR = Path(__file__).resolve().parents[1] / "src" / "haizflow" / "desktop" / "qml"


class SubtitleEditingUiTests(unittest.TestCase):
    __test__ = False  # Isolate Qt registration and engine lifetimes from other suites.

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        if os.environ.get("HAIZFLOW_UI_PREVIEWS") and os.name == "nt":
            # The offscreen plugin doesn't discover Windows fonts. Seed only
            # visual-QA runs so they show the same UI fonts as the native app.
            fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            for name in ("SegUIVar.ttf", "SegoeIcons.ttf"):
                path = fonts / name
                if path.is_file():
                    QFontDatabase.addApplicationFont(str(path))

    def setUp(self):
        self.engine = QQmlEngine()
        self.component = None
        self.window = None

    def tearDown(self):
        if self.window:
            self.window.close()
            self.window.deleteLater()
        self.engine.deleteLater()
        self.app.processEvents()

    def create_window(self, content, *, extra_imports=""):
        component = QQmlComponent(self.engine)
        self.component = component
        component.setData((f'''import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "{QML_DIR.as_uri()}"
{extra_imports}
ApplicationWindow {{ id: root; width: 1120; height: 720; visible: true; color: Theme.window
{content}
}}''').encode("utf-8"), QUrl())
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        self.window = component.create()
        self.assertIsNotNone(self.window, "\n".join(error.toString() for error in component.errors()))
        QQmlEngine.setObjectOwnership(self.window, QQmlEngine.CppOwnership)
        QTest.qWait(80)
        return self.window

    def test_manual_source_inspector_can_import_into_empty_project(self):
        state = QQmlPropertyMap()
        for key, value in {"hasOpenProject": True, "hasSelectedVideo": False, "canEditSelectedVideo": True,
                           "mediaImportBusy": False, "isSelectedVideoQueued": False,
                           "isSelectedVideoProcessing": False, "enableAudioSeparation": True,
                           "selectedStatus": "", "manualTargetTool": "", "selectedVideoId": "", "logs": ""}.items():
            state.insert(key, value)
        self.engine.rootContext().setContextProperty("AppController", state)
        window = self.create_window('''
            property int linkRequests: 0
            ManualStageInspector {
                width: 375; height: 540
                onSourceLinkRequested: root.linkRequests++
            }
        ''')
        buttons = [window.findChild(QQuickItem, "manualImportSource" + suffix)
                   for suffix in ("File", "Link", "Library")]
        self.assertEqual([(button.isVisible(), button.isEnabled()) if button is not None else None
                          for button in buttons], [(True, True)] * 3)
        separation = window.findChild(QQuickItem, "manualSeparateVoiceButton")
        self.assertFalse(separation.property("actionEnabled"))
        link = buttons[1]
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         link.mapToScene(QPointF(link.width() / 2, link.height() / 2)).toPoint())
        self.assertEqual(window.property("linkRequests"), 1)
        for guard, allowed in (("mediaImportBusy", False), ("isSelectedVideoQueued", False),
                               ("canEditSelectedVideo", True), ("hasOpenProject", True)):
            state.insert(guard, not allowed)
            self.app.processEvents()
            self.assertTrue(all(not button.isEnabled() for button in buttons), guard)
            state.insert(guard, allowed)
        self.app.processEvents()
        self.assertTrue(all(button.isEnabled() for button in buttons))

    def test_manual_preview_keeps_its_height_when_the_timeline_is_empty(self):
        source = (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8")
        timeline_start = source.index("                SubtitleTimeline {\n                    id: manualSubtitleTimeline")
        pane_start = source.rindex("            Item {\n", 0, timeline_start)
        timeline_end = source.index("                    onHeightChanged:", timeline_start)
        track_bindings = "\n".join(line for line in source.splitlines()
                                   if "editorTracks: root.hasSource" in line or "editorClips: root.hasSource" in line)
        notice_start = source.index('                Rectangle {\n                    objectName: "manualEmptyTimeline"')
        grip_start = source.index("        Item {\n            id: timelineResizeGrip", notice_start)
        grip_end = source.index("    LazyDialogLoader {", grip_start)
        window = self.create_window('''
            property bool hasSource: false
            property int timelineDesiredHeight: 335
            property var timelineEditorTracks: [{track_id: "source-video", kind: "source_video", name: "Video"}]
            property var timelineEditorClips: []
            Timer { id: layoutSaveTimer }
            ColumnLayout {
                anchors.fill: parent
                spacing: Theme.space8
                SplitView {
                    orientation: Qt.Vertical
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    handle: Rectangle { implicitHeight: 4 }
                    Item { objectName: "testPreviewArea"; SplitView.fillHeight: true }
        ''' + source[pane_start:timeline_end] + track_bindings + "\n}\n" + source[notice_start:grip_end])
        timeline = window.findChild(QQuickItem, "manualTimeline")
        notice = window.findChild(QQuickItem, "manualEmptyTimeline")
        grip = window.findChild(QQuickItem, "manualTimelineResizeGrip")
        preview = window.findChild(QQuickItem, "testPreviewArea")
        for window_height, timeline_height in ((720, 220), (940, 335)):
            window.setHeight(window_height)
            window.setProperty("hasSource", False)
            QTest.qWait(40)
            preview_height = preview.height()
            self.assertEqual(timeline.property("editorTracks").toVariant(), [])
            for has_source in (False, True, False):
                window.setProperty("hasSource", has_source)
                QTest.qWait(40)
                self.assertEqual(timeline.isVisible(), has_source)
                self.assertEqual(grip.isEnabled(), has_source)
                self.assertEqual(notice.isVisible(), not has_source)
                self.assertAlmostEqual(timeline.height(), timeline_height, delta=1)
                self.assertAlmostEqual(notice.height(), timeline_height, delta=1)
                self.assertAlmostEqual(preview.height(), preview_height, delta=1)

    def test_named_timeline_note_dialog_accepts_precise_time_without_touching_clip_state(self):
        window = self.create_window('''
property var submittedNote: []
TimelineTextEditDialog {
    durationMs: 3000
    onSubmitted: (request, value, ms) => { root.submittedNote = [request.kind, value, ms]; }
    Component.onCompleted: edit({kind: "note", id: "", name: "", timeMs: 1234})
}
''')
        name = window.findChild(QQuickItem, "timelineTextName")
        time_input = window.findChild(QQuickItem, "timelineTextTime")
        save = window.findChild(QQuickItem, "timelineTextSave")
        self.assertFalse(save.isEnabled())
        name.setProperty("text", "  Cảnh chính  ")
        time_input.setProperty("text", "00:03.200")
        self.assertFalse(save.isEnabled())
        time_input.setProperty("text", "00:01.234")
        self.assertTrue(save.isEnabled())
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         save.mapToScene(QPointF(save.width() / 2, save.height() / 2)).toPoint())
        self.assertEqual(window.property("submittedNote").toVariant(), ["note", "Cảnh chính", 1234])

    def test_cue_list_displays_all_rows_and_preserves_cue_indices(self):
        window = self.create_window('''
property int selectedCue: -1
SubtitleCueList {
    anchors.fill: parent
    segments: [{text: "normal"}, {text: "flag one"}, {text: "normal"}, {text: "flag two"}]
    selectedIndex: root.selectedCue
    onSegmentSelected: index => { root.selectedCue = index; }
}
''')
        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        first_flag = visual(window.contentItem(), "subtitleCue_1")
        self.assertIsNotNone(first_flag)
        self.assertIsNotNone(visual(window.contentItem(), "subtitleCue_0"))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         first_flag.mapToScene(QPointF(30, 23)).toPoint())
        self.assertEqual(window.property("selectedCue"), 1)
        first_flag.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Down)
        self.assertEqual(window.property("selectedCue"), 2)

    def test_dragging_the_source_does_not_edit_the_timeline(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property int edits: 0
SubtitleTimeline {
    anchors.fill: parent
    duration: 5
    editorClips: [
        {clip_id: "source-1", kind: "source_video", enabled: true, track_id: "source-video",
         start_ms: 0, duration_ms: 5000}
    ]
    onClipMoveCommitted: (id, ms, track) => root.edits += 1
    onClipTrimCommitted: (id, edge, ms) => root.edits += 1
}
''')
        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        source = visual(window.contentItem(), "timelineSourceClip-source-1")
        self.assertIsNotNone(source)
        start = source.mapToScene(QPointF(source.width() * .25, source.height() / 2)).toPoint()
        end = source.mapToScene(QPointF(source.width() * .75, source.height() / 2)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, end)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(window.property("edits"), 0)
        self.assertIsNotNone(visual(window.contentItem(), "timelineSourceClip-source-1"))

    def test_added_audio_is_revealed_in_a_flat_timeline_and_can_be_found_again(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property string picked: ""
function addAudio() {
    timeline.editorTracks = [...timeline.editorTracks,
        {track_id: "manual-audio-test", kind: "music", name: "Hiệu ứng", visible: true}];
    timeline.editorClips = [{clip_id: "audio-take", track_id: "manual-audio-test",
        kind: "audio", name: "Hiệu ứng", start_ms: 800, duration_ms: 2000, enabled: true}];
    timeline.selectedClipIds = ["audio-take"];
}
function clearSelection() { timeline.selectedClipIds = []; }
SubtitleTimeline {
    id: timeline
    width: parent.width; height: 200
    duration: 8
    editorTracks: [
        {track_id: "source-video", kind: "source_video", name: "Nguồn", visible: true},
        {track_id: "source-audio", kind: "source_audio", name: "Âm thanh nguồn", visible: true},
        {track_id: "music", kind: "music", name: "Nhạc nền", visible: true},
        {track_id: "manual-image-a", kind: "overlay", name: "Ảnh A", visible: true},
        {track_id: "manual-image-b", kind: "overlay", name: "Ảnh B", visible: true}
    ]
    onClipSelected: id => { root.picked = id; }
}
''')
        viewport = window.findChild(QQuickItem, "timelineViewport")
        window.addAudio()
        QTest.qWait(100)
        self.assertGreater(viewport.property("contentY"), 0)
        scroll = window.findChild(QQuickItem, "timelineVerticalScrollBar")
        self.assertTrue(scroll.property("active"))
        window.clearSelection()
        viewport.setProperty("contentY", 0)
        point = viewport.mapToScene(QPointF(45, 80))
        for _ in range(6):
            event = QWheelEvent(point, point, QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            self.app.sendEvent(window, event)
        self.assertGreater(viewport.property("contentY"), 0)

        def find_visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := find_visual(child, name))), None)

        clip = find_visual(window.contentItem(), "timelineClip-audio-take")
        self.assertIsNotNone(clip)
        click = clip.mapToScene(QPointF(clip.width() / 2, clip.height() / 2)).toPoint()
        self.assertLess(click.y(), viewport.mapToScene(QPointF(0, viewport.height())).y())
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, click)
        self.assertEqual(window.property("picked"), "audio-take")

    def test_manual_quick_actions_target_clicked_clip_or_cue_without_moving_playhead(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property string owner: "video-a"
property bool locked: false
property var request: []
property int selects: 0
property int level: 130
SubtitleTimeline {
    anchors.fill: parent
    groupedTracks: true
    quickActions: true
    quickVoiceAllowed: true
    quickVoiceAvailable: true
    positionPointOwner: root.owner
    mediaCommandsEnabled: true
    positionPointsEditable: true
    duration: 10
    position: 0.3
    segments: [
        {segment_id: "cue-a", start: 0, end: 2, text: "First"},
        {segment_id: "cue-b", start: 3, end: 5, text: "Second"}
    ]
    editorTracks: [
        {track_id: "source-video", kind: "source_video", visible: true},
        {track_id: "subtitles", kind: "subtitle", visible: true},
        {track_id: "voice", kind: "voice", visible: true},
        {track_id: "manual-audio-test", kind: "music", visible: true, muted: true, locked: root.locked}
    ]
    editorClips: [
        {clip_id: "audio-a", track_id: "manual-audio-test", kind: "audio",
         name: "Intro", start_ms: 0, duration_ms: 2000, enabled: true},
        {clip_id: "audio-b", track_id: "manual-audio-test", kind: "audio",
         name: "Cue", start_ms: 3000, duration_ms: 2000, enabled: true}
    ]
    onTrackStateRequested: (id, key, value) => root.request = [id, key, value]
    onClipVolumeRequested: (id, anchor) => {
        Qt.callLater(() => levels.openFor("clip", id, anchor));
    }
    onClipMuteRequested: (id, muted) => root.request = [id, muted]
    onSubtitleActionRequested: (action, id) => root.request = [action, id]
    onClipSelected: () => root.selects++
    onSegmentFocused: () => root.selects++
}
ManualAudioQuickPopup {
    id: levels
    owner: root.owner
    editable: !root.locked
    targetClip: ({name: "Cue", track_id: "manual-audio-test", volume_percent: root.level})
    clipTrackSilent: true
    onLevelEdited: (target, value) => {
        root.level = value;
        root.request = [target, targetId, value];
    }
}
''')

        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        def click(item, button=Qt.LeftButton):
            self.assertIsNotNone(item)
            self.assertTrue(item.isVisible())
            point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
            QTest.mouseClick(window, button, Qt.NoModifier, point)
            QTest.qWait(120)

        dialogue = visual(window.contentItem(), "timelineDialogueHeader")
        click(visual(dialogue, "trackQuickCaptionVisibility"))
        self.assertEqual(window.property("request").toVariant(), ["subtitles", "visible", False])
        voice_track = visual(window.contentItem(), "timelineTrack-voice")
        click(visual(voice_track, "trackQuickMute"))
        self.assertEqual(window.property("request").toVariant(), ["voice", "muted", True])
        cue = visual(window.contentItem(), "subtitleTimelineClip-1")
        click(cue, Qt.RightButton)
        click(window.findChild(QQuickItem, "timelineCueVoiceAction"))
        self.assertEqual(window.property("request").toVariant(), ["voice", "cue-b"])
        self.assertEqual(window.property("selects"), 0)
        audio = visual(window.contentItem(), "timelineClip-audio-b")
        click(audio, Qt.RightButton)
        click(window.findChild(QQuickItem, "timelineClipMuteAction"))
        self.assertEqual(window.property("request").toVariant(), ["audio-b", True])

        audio.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_F10, Qt.ShiftModifier)
        QTest.qWait(120)
        click(window.findChild(QQuickItem, "timelineClipVolumeAction"))
        popup = window.findChild(QObject, "manualAudioQuickPopup")
        self.assertTrue(popup.property("opened"))
        self.assertEqual(popup.property("targetId"), "audio-b")
        clip_level = popup.findChild(QQuickItem, "quickClipVolume")
        slider = clip_level.findChild(QQuickItem, "audioLevelSlider")
        self.assertEqual(slider.property("to"), 200)
        slider.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Right)
        self.assertEqual(window.property("request").toVariant(), ["clip", "audio-b", 131])
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(120)
        self.assertFalse(popup.property("visible"))
        self.assertTrue(audio.hasActiveFocus())

        click(audio, Qt.RightButton)
        click(window.findChild(QQuickItem, "timelineClipVolumeAction"))
        window.setProperty("owner", "video-b")
        QTest.qWait(120)
        self.assertFalse(popup.property("visible"))
        window.setProperty("locked", True)
        click(audio, Qt.RightButton)
        self.assertFalse(window.findChild(QQuickItem, "timelineClipMuteAction").isEnabled())
        self.assertFalse(window.findChild(QQuickItem, "timelineClipVolumeAction").isEnabled())

    def test_dialog_save_stays_open_and_footer_does_not_move_across_segments(self):
        window = self.create_window('''
QtObject {
    id: fakeController
    signal manualSubtitleSaved(string id, int revision, string requestId)
    signal manualSubtitleSaveFailed(string id, string requestId, string message)
}
ManualSubtitleEditorDialog {
    id: dialog
    controller: fakeController
    segment: ({segment_id: "first", text: "Đoạn đầu", revision: 1, start: 1, end: 2})
    segmentCount: 2
    selectedIndex: 0
    onCommitRequested: function(id, text, revision, request) {
        segment = Object.assign({}, segment, {text: text, revision: revision + 1});
        fakeController.manualSubtitleSaved(id, revision + 1, request);
    }
    Component.onCompleted: openForSelection()
}
''')
        dialog = window.findChild(QObject, "manualSubtitleEditorDialog")
        editor = window.findChild(QQuickItem, "manualSubtitleTextInput")
        save = window.findChild(QQuickItem, "manualSubtitleSaveButton")
        self.assertGreater(save.width(), 0)
        self.assertFalse(save.isEnabled())
        editor.setProperty("text", "Đổi rồi hoàn tác")
        QTest.qWait(20)
        self.assertTrue(save.isEnabled())
        editor.setProperty("text", "Đoạn đầu")
        QTest.qWait(20)
        self.assertFalse(save.isEnabled())
        original_x = save.mapToScene(QPointF()).x()
        self.assertGreater(original_x, dialog.property("x") + dialog.property("width") * 0.7)
        for index, text in enumerate(("Nội dung mới tiếng Việt", "Chỉnh thêm lần nữa", "Phụ đề thứ hai")):
            if index == 2:
                dialog.setProperty("segment", {"segment_id": "second", "text": "Đoạn sau",
                                                "revision": 1, "start": 3, "end": 5})
                dialog.setProperty("selectedIndex", 1)
                QTest.qWait(40)
                self.assertFalse(save.isEnabled())
            editor.setProperty("text", text)
            QTest.qWait(40)
            self.assertTrue(save.isEnabled())
            self.assertAlmostEqual(save.mapToScene(QPointF()).x(), original_x, delta=1)
            save.clicked.emit()
            QTest.qWait(60)
            self.assertTrue(dialog.property("visible"))
            self.assertEqual(dialog.property("segment").toVariant()["text"], text)
            self.assertEqual(editor.property("text"), text)
            self.assertFalse(save.isEnabled())
            self.assertAlmostEqual(save.mapToScene(QPointF()).x(), original_x, delta=1)
        save.clicked.emit()  # Saving unchanged text must also stay open.
        QTest.qWait(40)
        self.assertTrue(dialog.property("visible"))

    def test_manual_history_group_centers_when_space_allows_and_keeps_output_controls_clear(self):
        window = self.create_window('''
ManualEditorToolbar {
    objectName: "toolbar"; width: parent.width; hasVideo: true
    projectTitle: "Tên dự án dài để kiểm tra căn giữa độc lập"
}
''')
        group = window.findChild(QQuickItem, "manualHistoryGroup")
        output = window.findChild(QQuickItem, "manualOutputControlsGroup")
        insert = window.findChild(QQuickItem, "manualInsertButton")
        keyframe = window.findChild(QQuickItem, "manualAddPositionPoint")
        self.assertEqual(insert.parentItem(), group)
        self.assertEqual(keyframe.parentItem(), group)
        for width in (800, 1120, 1600):
            window.setWidth(width)
            QTest.qWait(30)
            if width >= 1600:
                self.assertAlmostEqual(group.mapToScene(QPointF()).x() + group.width() / 2,
                                       width / 2, delta=1)
            self.assertGreaterEqual(group.mapToScene(QPointF()).x(), 0)
            self.assertLess(group.mapToScene(QPointF()).x() + group.width(),
                            output.mapToScene(QPointF()).x())

    def test_manual_range_timecode_and_keyboard_jump(self):
        window = self.create_window('''
SubtitleTimeline {
    objectName: "testManualTimeline"
    anchors.fill: parent
    anchors.topMargin: 310
    duration: 99
    showTimelineToolbar: true
    workRangeStart: region.startMs / 1000
    workRangeEnd: region.endMs / 1000
    toolbarContent: ManualRangeTools {
        id: region
        Layout.fillWidth: true
        positionSeconds: 4.25
        durationSeconds: 99
        exportEnabled: true
        splitEnabled: true
        property int splits: 0
        onSplitRequested: splits++
        onSnappingToggled: snappingEnabled = !snappingEnabled
        property int titleIn: -1
        property int titleOut: -1
        property int exportedStart: -1
        property int excludedEnd: -1
        onTitleRequested: (start, end) => { titleIn = start; titleOut = end; }
        onRangeExportRequested: (start, end) => { exportedStart = start; }
        onRangeExcludeRequested: (start, end) => { excludedEnd = end; }
        onPositionRequested: seconds => { positionSeconds = seconds; }
    }
}
''')
        tools = window.findChild(QQuickItem, "manualRangeTools")
        toolbar = window.findChild(QQuickItem, "timelineToolbar")
        zoom = window.findChild(QQuickItem, "timelineZoomInButton")
        self.assertAlmostEqual(zoom.mapToScene(QPointF(0, zoom.height() / 2)).y(),
                               toolbar.mapToScene(QPointF(0, toolbar.height() / 2)).y(), delta=1)

        icons = [window.findChild(QQuickItem, name) for name in (
            "timelineZoomOutButton", "timelineZoomInButton", "manualSplitResultButton",
            "timelineSnapButton", "timelineJumpButton",
            "timelineMarkInButton", "timelineMarkOutButton", "timelineLoopRangeButton",
            "timelineRangeActionsButton", "timelineZoomFitButton",
        )]
        def geometry():
            QTest.qWait(40)
            return [(icon.mapToScene(QPointF()).x(), icon.width()) for icon in icons]

        initial_geometry = geometry()
        jump = tools.findChild(QQuickItem, "timelineJumpButton")
        status = tools.findChild(QQuickItem, "timelineRangeReadout")
        self.assertEqual(jump.property("text"), "00:04.250")
        self.assertEqual(status.property("text"), "Chưa đánh dấu")
        self.assertLess(jump.mapToScene(QPointF()).x(), zoom.mapToScene(QPointF()).x())

        def click(name):
            button = tools.findChild(QQuickItem, name)
            self.assertTrue(button.isEnabled(), name)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint())

        export = tools.findChild(QQuickItem, "timelineExportRangeButton")
        self.assertFalse(export.isEnabled())
        click("manualSplitResultButton")
        self.assertEqual(tools.property("splits"), 1)
        click("timelineSnapButton")
        self.assertFalse(tools.property("snappingEnabled"))
        click("timelineMarkInButton")
        self.assertIn("00:04.250", status.property("text"))
        self.assertFalse(export.isEnabled())
        self.assertEqual(geometry(), initial_geometry, "Placing one marker moved the toolbar icons.")
        tools.setProperty("positionSeconds", 15)
        click("timelineMarkOutButton")
        self.assertEqual(geometry(), initial_geometry, "Completing the range moved the toolbar icons.")
        self.assertTrue(tools.property("hasRange"))
        self.assertIn("00:15.000", status.property("text"))
        self.assertEqual((tools.property("startMs"), tools.property("endMs")), (4250, 15000))
        tools.requestTitle()
        self.assertEqual((tools.property("titleIn"), tools.property("titleOut")), (4250, 15000))
        click("timelineLoopRangeButton")
        self.assertTrue(tools.property("looping"))
        for action in ("timelineExportRangeButton", "timelineExcludeRangeButton"):
            click("timelineRangeActionsButton")
            QTest.qWait(130)
            self.assertTrue(tools.findChild(QQuickItem, action).isVisible())
            click(action)
            QTest.qWait(130)
        self.assertEqual((tools.property("exportedStart"), tools.property("excludedEnd")), (4250, 15000))
        tools.setProperty("exportEnabled", False)
        self.assertFalse(export.isEnabled())
        tools.setProperty("exportEnabled", True)
        if directory := os.getenv("HAIZFLOW_UI_PREVIEWS"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            self.assertTrue(window.grabWindow().save(str(Path(directory) / "manual-timeline-toolbar.png")))
        dialog = tools.findChild(QObject, "manualJumpDialog")
        click("timelineJumpButton")
        QTest.qWait(250)
        field = dialog.findChild(QQuickItem, "manualJumpTimecode")
        self.assertTrue(field.hasActiveFocus())
        field.setProperty("text", "01:58.125")
        QTest.keyClick(window, Qt.Key_Return)
        self.assertTrue(dialog.property("visible"))
        field.setProperty("text", "01:23,125")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(180)
        self.assertFalse(dialog.property("visible"))
        self.assertEqual(tools.property("positionSeconds"), 83.125)
        self.assertFalse(tools.property("looping"))
        click("timelineRangeActionsButton")
        QTest.qWait(130)
        click("timelineClearRangeButton")
        self.assertFalse(tools.property("hasRange"))
        self.assertEqual(geometry(), initial_geometry, "Clearing the range moved the toolbar icons.")
        tools.setProperty("positionSeconds", 98)
        tools.requestTitle()
        self.assertEqual((tools.property("titleIn"), tools.property("titleOut")), (98000, 99000))
        timeline = window.findChild(QQuickItem, "testManualTimeline")
        zoom.clicked.emit()
        QTest.qWait(80)
        self.assertGreater(timeline.property("zoomFactor"), 1)
        window.findChild(QQuickItem, "timelineZoomFitButton").clicked.emit()
        QTest.qWait(80)
        self.assertEqual(timeline.property("zoomFactor"), 1)
        for width in (680, 800, 1120, 1600):
            window.setWidth(width)
            QTest.qWait(40)
            self.assertLessEqual(zoom.mapToScene(QPointF(zoom.width(), 0)).x(), window.width(),
                                 (width, window.width(), toolbar.width(), tools.width()))
            self.assertGreaterEqual(jump.mapToScene(QPointF()).x(),
                tools.findChild(QQuickItem, "timelineRangeActionsButton").mapToScene(QPointF(34, 0)).x())
        timeline.setProperty("showTimelineToolbar", False)
        self.assertFalse(toolbar.isVisible())
        self.assertTrue(zoom.isVisible())

    def test_insert_menu_creates_caption_and_imports_image_at_playhead(self):
        window = self.create_window('''
QtObject {
    id: backend
    objectName: "insertBackend"
    property var added: []
    signal appAlertRequested(string title, string message, string severity)
    signal manualMediaImportFinished(string videoId, string sourceKey, string id)
    function addManualSubtitle(video, key, ms, text) {
        if (video !== "video" || key !== "source")
            return "";
        added = [video, key, ms, text];
        return "subtitle-1";
    }
    function chooseManualImage() { return "D:/image.png"; }
    function addManualImage(video, key, path, ms) {
        added = [video, key, path, ms];
        return "image-1";
    }
    function chooseManualLayerMedia(kind) { return "D:/" + kind + ".test"; }
    function addManualLayerMedia(video, key, kind, path, ms) {
        added = [video, key, kind, path, ms];
        return true;
    }
}
ManualInsertTools {
    x: 92; y: 20
    controller: backend
    videoId: "video"
    sourceKey: "source"
    timeMs: 2500
    titleEnabled: true
    maskEnabled: true
    property bool titleOpened: false
    property string activeLayer: ""
    property var masks: []
    onSubtitleAdded: id => { activeLayer = id; }
    onImageAdded: id => { activeLayer = id; }
    onTitleRequested: titleOpened = true
    onMaskRequested: mode => { masks = [...masks, mode]; }
}
''')
        button = window.findChild(QQuickItem, "manualInsertButton")
        backend = window.findChild(QObject, "insertBackend")
        button.clicked.emit()
        QTest.qWait(60)
        title = button.findChild(QQuickItem, "manualAddTitleAction")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         title.mapToScene(QPointF(18, title.height() / 2)).toPoint())
        self.assertTrue(button.property("titleOpened"))
        QTest.qWait(120)
        button.clicked.emit()
        QTest.qWait(60)
        action = button.findChild(QQuickItem, "manualInsertSubtitleAction")
        self.assertTrue(action.isVisible())
        self.assertGreater(action.mapToScene(QPointF()).y(), button.mapToScene(QPointF()).y())
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         action.mapToScene(QPointF(18, action.height() / 2)).toPoint())
        QTest.qWait(260)
        edit = button.findChild(QQuickItem, "manualInsertSubtitleText")
        save = button.findChild(QQuickItem, "manualInsertSubtitleSave")
        self.assertTrue(edit.hasActiveFocus())
        self.assertFalse(save.isEnabled())
        edit.setProperty("text", "Câu bị bỏ sót")
        save.clicked.emit()
        QTest.qWait(220)
        self.assertEqual(backend.property("added").toVariant(), ["video", "source", 2500, "Câu bị bỏ sót"])
        self.assertEqual(button.property("activeLayer"), "subtitle-1")
        def choose_file(kind):
            button.clicked.emit()
            QTest.qWait(70)
            category = button.findChild(QQuickItem, "manualInsertCategory-" + kind)
            self.assertIsNotNone(category, kind)
            action = button.findChild(QQuickItem, "manualInsert" + kind + "File")
            self.assertFalse(action.isVisible())
            self.assertTrue(category.isVisible())
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             category.mapToScene(QPointF(18, category.height() / 2)).toPoint())
            QTest.qWait(350)
            self.assertTrue(action.isVisible(), kind)
            library = button.findChild(QQuickItem, "manualInsert" + kind + "Library")
            self.assertTrue(library.isVisible())
            if kind == "image" and (directory := os.getenv("HAIZFLOW_UI_PREVIEWS")):
                Path(directory).mkdir(parents=True, exist_ok=True)
                self.assertTrue(window.grabWindow().save(str(Path(directory) / "compact-insert-menu.png")))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             action.mapToScene(QPointF(18, action.height() / 2)).toPoint())

        choose_file("image")
        self.assertEqual(backend.property("added").toVariant(), ["video", "source", "D:/image.png", 2500])
        self.assertEqual(button.property("activeLayer"), "image-1")
        for kind in ("video", "audio"):
            choose_file(kind)
            self.assertEqual(backend.property("added").toVariant(), ["video", "source", kind, f"D:/{kind}.test", 2500])
            previous = button.property("activeLayer")
            backend.manualMediaImportFinished.emit("video", "previous-source", "outdated")
            self.assertEqual(button.property("activeLayer"), previous)
            backend.manualMediaImportFinished.emit("video", "source", kind + "-1")
            self.assertEqual(button.property("activeLayer"), kind + "-1")
        for action_name in ("addBlurMaskAction", "addPatchMaskAction"):
            QTest.qWait(100)
            button.clicked.emit()
            QTest.qWait(80)
            category = button.findChild(QQuickItem, "manualInsertCategory-mask")
            self.assertTrue(category.isVisible() and category.isEnabled())
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             category.mapToScene(QPointF(22, category.height() / 2)).toPoint())
            QTest.qWait(180)
            action = button.findChild(QQuickItem, action_name)
            self.assertTrue(action.isVisible())
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             action.mapToScene(QPointF(22, action.height() / 2)).toPoint())
        self.assertEqual(button.property("masks").toVariant(), ["blur", "patch"])

    def test_layer_inspector_reveals_sound_fields_only_when_unmuted(self):
        window = self.create_window('''
ManualImageInspector {
    objectName: "compactLayerInspector"
    x: 30; y: 30; width: 256
    editable: true
    playheadMs: 800
    clipData: ({kind: "video", name: "Video chèn", start_ms: 300, duration_ms: 9000,
        muted: true, volume_percent: 75, fade_in_ms: 300, fade_out_ms: 200,
        metadata: {has_audio: true}, transform: {position_x_percent: 77, position_y_percent: 22},
        keyframes: [{time_ms: 500, property_name: "position_x", value: 77}]})
    onAudioEdited: patch => { clipData = Object.assign({}, clipData, patch); }
    onTransformEdited: patch => { clipData = Object.assign({}, clipData, {transform: patch}); }
    onRemovePositionPoint: timeMs => { root.removedAt = timeMs; }
}
property int removedAt: -1
''')
        inspector = window.findChild(QQuickItem, "compactLayerInspector")
        reset = inspector.findChild(QQuickItem, "manualVideoResetTransform")
        scale = inspector.findChild(QQuickItem, "manualVisualScaleField")
        rotation = inspector.findChild(QQuickItem, "manualVisualRotationField")
        self.assertAlmostEqual(scale.width(), rotation.width(), delta=1)
        self.assertTrue(reset.isVisible())
        reset.clicked.emit()
        self.assertEqual(inspector.property("clipData").toVariant()["transform"]["position_x_percent"], 82)
        remove_point = inspector.findChild(QQuickItem, "manualRemoveCompactPositionPoint")
        self.assertTrue(remove_point.isEnabled())
        remove_point.clicked.emit()
        self.assertEqual(window.property("removedAt"), 800)
        mute = inspector.findChild(QQuickItem, "manualLayerMuteButton")
        fields = inspector.findChild(QQuickItem, "manualLayerSoundFields")
        self.assertFalse(fields.isVisible())
        muted_height = inspector.implicitHeight()
        if directory := os.getenv("HAIZFLOW_UI_PREVIEWS"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            self.assertTrue(window.grabWindow().save(str(Path(directory) / "compact-layer-inspector.png")))
        mute.clicked.emit()
        QTest.qWait(50)
        self.assertTrue(fields.isVisible())
        self.assertGreater(inspector.implicitHeight(), muted_height)
        self.assertEqual(inspector.property("clipData").toVariant()["fade_in_ms"], 300)
        mute.clicked.emit()
        QTest.qWait(50)
        self.assertFalse(fields.isVisible())
        self.assertEqual(inspector.implicitHeight(), muted_height)

    def test_position_keyframe_controls_place_seek_and_remove_at_the_expected_time(self):
        window = self.create_window('''
ManualEditorToolbar {
    width: parent.width
    hasVideo: true
    atPositionPoint: controls.current >= 0
    positionPointEnabled: !atPositionPoint
    positionPointRemoveEnabled: controls.editable && atPositionPoint
    onPositionPointRequested: root.placedAt = controls.playheadMs
    onPositionPointRemoveRequested: root.toolbarRemovedAt = controls.startMs + controls.current
}
property int placedAt: -1
property int toolbarRemovedAt: -1
ManualPositionControls {
    id: controls
    y: 72
    width: 300
    playheadMs: 600
    clipData: ({start_ms: 200, duration_ms: 1400, keyframes: [
        {property_name: "position_x", time_ms: 100},
        {property_name: "position_y", time_ms: 100},
        {property_name: "position_x", time_ms: 900},
        {property_name: "position_y", time_ms: 900}]})
    property int removedAt: -1
    property int soughtTo: -1
    onRemoveRequested: timeMs => { removedAt = timeMs; }
    onSeekRequested: timeMs => { soughtTo = timeMs; }
}
''')
        controls = window.findChild(QQuickItem, "manualPositionControls")
        add = window.findChild(QQuickItem, "manualAddPositionPoint")
        remove = controls.findChild(QQuickItem, "manualRemovePositionPoint")
        self.assertTrue(add.isEnabled())
        self.assertFalse(remove.isEnabled())
        add.clicked.emit()
        self.assertEqual(window.property("placedAt"), 600)
        controls.findChild(QQuickItem, "manualNextPositionPoint").clicked.emit()
        self.assertEqual(controls.property("soughtTo"), 1100)
        controls.setProperty("playheadMs", 1108)
        self.assertTrue(add.isEnabled())
        self.assertEqual(add.property("toolTipText"), "Xóa điểm chuyển động")
        add.clicked.emit()
        self.assertEqual(window.property("toolbarRemovedAt"), 1100)
        self.assertEqual(window.property("placedAt"), 600)
        self.assertTrue(remove.isEnabled())
        remove.clicked.emit()
        self.assertEqual(controls.property("removedAt"), 1100)

    def test_subtitle_file_menu_keeps_srt_actions_separate_from_the_workflow(self):
        window = self.create_window('''
ManualToolNavigator {
    objectName: "testToolNavigator"
    width: 180; height: 350
    srtEnabled: true
    tools: [{label: "Nguồn"}, {label: "Phụ đề", stageIndex: 2}]
    property int activated: -1
    onToolSelected: index => { activated = index; }
}
''')
        navigator = window.findChild(QQuickItem, "testToolNavigator")
        menu_button = navigator.findChild(QQuickItem, "manualSrtMenuButton")
        remove = menu_button.findChild(QQuickItem, "manualSrtRemoveAction")
        self.assertFalse(remove.isEnabled())
        for name, index in (("manualSrtImportAction", 9), ("manualSrtExportAction", 8),
                            ("manualSrtRemoveAction", 10)):
            navigator.setProperty("canRemoveSrt", index == 10)
            menu_button.forceActiveFocus()
            QTest.keyClick(window, Qt.Key_Space)
            QTest.qWait(120)
            action = menu_button.findChild(QQuickItem, name)
            self.assertTrue(action.isVisible() and action.isEnabled())
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             action.mapToScene(QPointF(18, action.height() / 2)).toPoint())
            self.assertEqual(navigator.property("activated"), index)
            QTest.qWait(120)

    def test_hovering_a_track_speaker_exposes_volume_without_toggling_mute(self):
        window = self.create_window('''
property int muteClicks: 0
property int savedVolume: 60
TrackHeader {
    x: 12; y: 530; width: 200; height: 34
    kind: "source_audio"; title: "Âm thanh nguồn"
    quickActions: true; quickVolumeAvailable: true
    onVolumeHovered: anchor => audioPopup.openFor("source-audio", "source-audio", anchor, true)
    onMuteToggled: root.muteClicks++
}
ManualAudioQuickPopup {
    id: audioPopup; owner: "project"
    sourceLabel: "Âm thanh gốc"; sourceLevel: root.savedVolume
    onLevelEdited: (target, level) => { if (target === "source-audio") root.savedVolume = level; }
}
''')
        speaker = window.findChild(QQuickItem, "trackQuickMute")
        popup = window.findChild(QObject, "manualAudioQuickPopup")
        center = lambda item: item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        QTest.mouseMove(window, QPoint(5, 510))
        QTest.mouseMove(window, center(speaker))
        QTest.qWait(300)
        self.assertTrue(popup.property("opened"), (speaker.property("hovered"), speaker.property("hoverEnabled"),
                                               center(speaker), popup.property("visible")))
        self.assertEqual(window.property("muteClicks"), 0)
        self.assertTrue(popup.property("compact"))
        self.assertLessEqual(popup.property("height"), 45)
        self.assertFalse(popup.findChild(QQuickItem, "quickVolumeDetails").isVisible())
        slider = popup.findChild(QQuickItem, "compactVolumeSlider")
        point = slider.mapToScene(QPointF(slider.width() * 0.35, slider.height() / 2)).toPoint()
        QTest.mouseMove(window, point)
        QTest.qWait(340)
        self.assertTrue(popup.property("opened"))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
        self.assertLess(window.property("savedVolume"), 60)
        self.assertEqual(window.property("muteClicks"), 0)
        QTest.mouseMove(window, QPoint(510, 320))
        QTest.qWait(340)
        self.assertFalse(popup.property("visible"))
        QTest.mouseMove(window, center(speaker))
        QTest.qWait(220)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center(speaker))
        self.assertEqual(window.property("muteClicks"), 1)

    def test_voice_speaker_remains_clickable_when_timeline_edits_are_disabled(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property bool voiceMuted: false
SubtitleTimeline {
    anchors.fill: parent
    quickActions: true; quickVoicePublished: true
    voiceControlsEnabled: true; mediaCommandsEnabled: false
    editorTracks: [{track_id: "voice", kind: "voice", visible: true, muted: root.voiceMuted}]
    onTrackStateRequested: (id, property, value) => {
        if (id === "voice" && property === "muted") root.voiceMuted = value;
    }
}
''')
        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        track = visual(window.contentItem(), "timelineTrack-voice")
        speaker = visual(track, "trackQuickMute")
        self.assertTrue(speaker.isVisible() and speaker.isEnabled())
        captions = visual(window.contentItem(), "timelineDialogueHeader")
        self.assertFalse(visual(captions, "trackQuickCaptionVisibility").isEnabled())
        center = speaker.mapToScene(QPointF(speaker.width() / 2, speaker.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
        self.assertTrue(window.property("voiceMuted"))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
        self.assertFalse(window.property("voiceMuted"))

    def test_labeled_speed_and_open_speed_popup_do_not_repeat_the_tooltip(self):
        window = self.create_window('''
PlaybackSpeedButton { objectName: "labeledSpeed"; x: 20; y: 300; showSpeedLabel: true }
PlaybackSpeedButton { objectName: "iconSpeed"; x: 220; y: 300 }
StudioButton { objectName: "duplicateLabel"; x: 20; y: 400; text: "Apply"; toolTipText: "Apply"; showToolTip: true }
''')
        labeled = window.findChild(QQuickItem, "labeledSpeed")
        icon = window.findChild(QQuickItem, "iconSpeed")
        duplicate = window.findChild(QQuickItem, "duplicateLabel")
        self.assertFalse(labeled.property("showToolTip"))
        self.assertTrue(icon.property("showToolTip"))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         icon.mapToScene(QPointF(icon.width() / 2, icon.height() / 2)).toPoint())
        QTest.qWait(100)
        self.assertTrue(icon.findChild(QObject, "previewSpeedPopup").property("opened"))
        self.assertFalse(icon.property("showToolTip"))
        self.assertFalse(duplicate.property("hasExtraHint"))

    def test_timeline_drag_reorders_visual_rows_but_does_not_move_clips(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
SubtitleTimeline {
    objectName: "reorderTimeline"; anchors.fill: parent
    layerReorderEnabled: true
    groupedTracks: true
    editorTracks: [
        {track_id: "manual-image-a", kind: "overlay", name: "A", visible: true},
        {track_id: "manual-video-b", kind: "overlay", name: "B", visible: true},
        {track_id: "manual-image-c", kind: "overlay", name: "C", visible: true},
        {track_id: "manual-audio-d", kind: "music", name: "D", visible: true}]
    onLayerOrderRequested: (id, anchor, inFront) => {
        root.requests += 1; root.move = [id, anchor, inFront];
    }
    onClipMoveCommitted: () => { root.movedClip = true; }
    onTrackSelected: () => { root.selectedTrack = true; }
}
property int requests: 0
property var move
property bool movedClip: false
property bool selectedTrack: false
''')
        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        def row(name):
            return visual(window.contentItem(), "timelineTrack-manual-" + name)

        back, middle, front = row("image-a"), row("video-b"), row("image-c")
        self.assertGreater(back.y(), middle.y())
        self.assertGreater(middle.y(), front.y())
        self.assertIsNone(visual(row("audio-d"), "timelineLayerGrip"))
        grip = visual(back, "timelineLayerGrip")
        start = grip.mapToScene(QPointF(grip.width() / 2, grip.height() / 2)).toPoint()
        end = middle.mapToScene(QPointF(start.x(), middle.height() - 4)).toPoint()
        guide = visual(window.contentItem(), "timelineLayerDropGuide")
        header = visual(back, "timelineLayerHeader")
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, end)
        self.assertTrue(guide.isVisible())
        self.assertAlmostEqual(guide.y(), middle.y() - 2)
        self.assertTrue(header.property("layerDragging"))
        self.assertEqual(window.property("requests"), 0)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(window.property("requests"), 1)
        self.assertEqual(window.property("move").toVariant(), ["manual-image-a", "manual-video-b", True])
        self.assertFalse(window.property("movedClip"))
        self.assertFalse(guide.isVisible())
        self.assertFalse(header.property("layerDragging"))
        front_title = visual(front, "timelineLayerTitleDrag")
        front_start = front_title.mapToScene(QPointF(front_title.width() / 2, front_title.height() / 2)).toPoint()
        down = middle.mapToScene(QPointF(front_start.x(), 3)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, front_start)
        QTest.mouseMove(window, down)
        self.assertTrue(guide.isVisible())
        self.assertAlmostEqual(guide.y(), middle.y() + middle.height())
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, down)
        self.assertEqual(window.property("move").toVariant(), ["manual-image-c", "manual-video-b", False])
        grip.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Up)
        self.assertEqual(window.property("move").toVariant(), ["manual-image-a", "manual-video-b", True])
        menu = visual(back, "trackMenuButton")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         menu.mapToScene(QPointF(menu.width() / 2, menu.height() / 2)).toPoint())
        QTest.qWait(130)
        raise_layer = back.findChild(QQuickItem, "timelineRaiseLayerAction")
        lower_layer = back.findChild(QQuickItem, "timelineLowerLayerAction")
        self.assertTrue(raise_layer.isEnabled())
        self.assertFalse(lower_layer.isEnabled())
        self.assertFalse(window.property("selectedTrack"))
        previous = window.property("requests")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         raise_layer.mapToScene(QPointF(22, raise_layer.height() / 2)).toPoint())
        self.assertEqual(window.property("requests"), previous + 1)
        previous = window.property("requests")
        title = visual(back, "timelineLayerTitleDrag")
        start = title.mapToScene(QPointF(title.width() / 2, title.height() / 2)).toPoint()
        end = front.mapToScene(QPointF(start.x(), 3)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, end)
        self.assertTrue(visual(window.contentItem(), "timelineLayerDropGuide").isVisible())
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.mouseMove(window, end + QPoint(0, 6))
        self.assertFalse(guide.isVisible())
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end + QPoint(0, 6))
        self.assertEqual(window.property("requests"), previous)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, end)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(window.property("requests"), previous + 1)
        self.assertFalse(window.property("selectedTrack"))

    def test_manual_layer_drag_scrolls_to_offscreen_rows(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property var move: []
SubtitleTimeline {
    id: timeline
    width: parent.width; height: 300
    quickActions: true; layerReorderEnabled: true
    editorTracks: Array.from({length: 14}, (_, index) => ({
        track_id: "manual-image-" + index, kind: "overlay", name: "Layer " + index, visible: true
    }))
    onLayerOrderRequested: (id, anchor, inFront) => { root.move = [id, anchor, inFront]; }
}
''')

        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        scene = window.contentItem()
        viewport = visual(scene, "timelineViewport")
        source = visual(scene, "timelineTrack-manual-image-13")
        title = visual(source, "timelineLayerTitleDrag")
        guide = visual(scene, "timelineLayerDropGuide")
        start = title.mapToScene(QPointF(title.width() / 2, title.height() / 2)).toPoint()
        destination = viewport.mapToScene(QPointF(start.x(), viewport.height() - 14)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, destination)
        self.assertTrue(guide.isVisible())
        initial_y = guide.y()
        QTest.qWait(325)
        self.assertGreater(viewport.property("contentY"), 48)
        self.assertGreater(guide.y(), initial_y)
        self.assertEqual(window.property("move").toVariant(), [])
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, destination)
        source_id, target_id, in_front = window.property("move").toVariant()
        self.assertEqual(source_id, "manual-image-13")
        self.assertLess(int(target_id.rsplit("-", 1)[1]), 8)
        self.assertFalse(in_front)
        self.assertFalse(guide.isVisible())

    def test_compact_timeline_uses_stable_columns_and_shields_scrolled_rows(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "manual-video-v")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property string track: ""
property string clip: ""
property real seekTime: -1
property int moves: 0
property int scrubs: 0
property string deletedTrack: ""
SubtitleTimeline {
    id: timeline
    anchors.fill: parent
    quickActions: true; showTimelineToolbar: true; mediaCommandsEnabled: true
    quickVoiceAvailable: true; layerReorderEnabled: true
    duration: 27; position: 8
    toolbarContent: ManualRangeTools {
        Layout.fillWidth: true
        durationSeconds: timeline.duration
        positionSeconds: timeline.position
        splitEnabled: true
        notesEnabled: true
        snappingEnabled: true
    }
    Component.onCompleted: I18n.language = "vi"
    editorTracks: [
        {track_id: "result", name: "Kết quả", kind: "result", visible: true},
        {track_id: "source-video", name: "Video nguồn", kind: "source_video", visible: true},
        {track_id: "ocr-source", name: "Vùng nhận diện", kind: "ocr", visible: true},
        {track_id: "manual-audio-a", name: "Nhạc mở đầu", kind: "music", visible: true, locked: true},
        {track_id: "manual-image-i", name: "Ảnh giới thiệu", kind: "overlay", visible: true},
        {track_id: "ocr-mask", name: "Lớp che 1", kind: "ocr", visible: true},
        {track_id: "manual-video-v", name: "Video chèn", kind: "overlay", visible: true},
        {track_id: "source-audio", name: "Âm thanh nguồn", kind: "source_audio", visible: true},
        {track_id: "voice", name: "Giọng đọc", kind: "voice", visible: true}]
    editorClips: [
        {clip_id: "result-1", track_id: "result", kind: "result", duration_ms: 27000, enabled: true},
        {clip_id: "source-1", track_id: "source-video", kind: "video", duration_ms: 27000, enabled: true},
        {clip_id: "ocr-primary", track_id: "ocr-source", kind: "ocr", duration_ms: 27000, enabled: true},
        {clip_id: "v", track_id: "manual-video-v", kind: "video", name: "Video chèn", start_ms: 1000,
            duration_ms: 9500, enabled: true},
        {clip_id: "i", track_id: "manual-image-i", kind: "image", name: "Ảnh giới thiệu", start_ms: 2000,
            duration_ms: 12500, enabled: true},
        {clip_id: "ocr", track_id: "ocr-mask", kind: "ocr", name: "Làm mờ", start_ms: 4000,
            duration_ms: 18000, enabled: true},
        {clip_id: "a", track_id: "manual-audio-a", kind: "audio", name: "Nhạc mở đầu", start_ms: 4000,
            duration_ms: 23000, enabled: true},
        {clip_id: "voice-1", track_id: "voice", kind: "voice", start_ms: 0, duration_ms: 2400, enabled: true}]
    segments: [{start: 0, end: 2.4, text: "Phần giới thiệu"},
        {start: 5, end: 10.8, text: "Một đoạn phụ đề trên timeline"},
        {start: 14.5, end: 18.5, text: "Lời thoại tiếp theo"}]
    onTrackSelected: id => { root.track = id; }
    onClipSelected: (id, additive) => { root.clip = id; }
    onSeekRequested: seconds => { root.seekTime = seconds; }
    onLayerOrderRequested: () => { root.moves += 1; }
    onScrubStarted: () => { root.scrubs += 1; }
    onLayerDeleteRequested: id => { root.deletedTrack = id; }
}
''')

        def visual(parent, name):
            if parent.objectName() == name:
                return parent
            return next((found for child in parent.childItems() if (found := visual(child, name))), None)

        def item(name, parent=window.contentItem()):
            child = visual(parent, name)
            self.assertIsNotNone(child, name)
            return child

        def row(track_id):
            return item("timelineTrack-" + track_id)

        video = row("manual-video-v")
        image = row("manual-image-i")
        mask = row("ocr-mask")
        source = item("timelineSourceHeader")
        audio = row("source-audio")
        dialogue = item("timelineDialogueHeader")
        viewport = item("timelineViewport")
        guide = item("timelineLayerDropGuide")
        title = item("timelineTrackTitle", video)
        self.assertLess(source.y(), video.y())
        self.assertLess(video.y(), image.y())
        self.assertLess(image.y(), dialogue.y())
        self.assertLess(dialogue.y(), mask.y())
        self.assertLess(mask.y(), audio.y())
        voice = row("voice")
        self.assertLess(mask.y(), voice.y())
        self.assertTrue(item("timelineTrackPrimaryLabel", voice).isVisible())

        def label_x(header):
            return item("timelineTrackPrimaryLabel", header).mapToScene(QPointF()).x()

        for width in (960, 640):
            window.setWidth(width)
            QTest.qWait(35)
            self.assertAlmostEqual(label_x(video), label_x(source))
            self.assertAlmostEqual(label_x(video), label_x(audio))
            self.assertAlmostEqual(label_x(video), label_x(dialogue))
        window.setWidth(960)
        window.setHeight(426)
        QTest.qWait(40)
        if directory := os.getenv("HAIZFLOW_UI_PREVIEWS"):
            self.assertTrue(window.grabWindow().save(str(Path(directory) / "manual-timeline.png")))

        delete_action = "timelineDeleteLayerAction"
        for entry in (video, image, mask, row("manual-audio-a")):
            action = entry.findChild(QObject, delete_action)
            self.assertFalse(action.property("collapsed"))
            self.assertEqual(action.property("enabled"), entry != row("manual-audio-a"))
        for entry in (source, audio, dialogue, row("ocr-source")):
            self.assertTrue(entry.findChild(QObject, delete_action).property("collapsed"))

        def click(item):
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint())

        click(item("trackMenuButton", image))
        QTest.qWait(80)
        action = image.findChild(QQuickItem, delete_action)
        self.assertTrue(action.isVisible())
        click(action)
        QTest.qWait(30)
        self.assertEqual(window.property("deletedTrack"), "manual-image-i")

        playhead = item("timelinePlayhead")
        playhead_x = playhead.mapToScene(QPointF()).x()
        video_clip_y = item("timelineClip-v").mapToScene(QPointF(0, 12)).y()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(playhead_x), round(video_clip_y)))
        self.assertEqual(window.property("clip"), "v")
        self.assertEqual(window.property("scrubs"), 0)

        focus = item("timelineTrackTitleFocus", video)
        title.forceActiveFocus(Qt.TabFocusReason)
        self.assertTrue(focus.isVisible())
        start = title.mapToScene(QPointF(title.width() / 2, title.height() / 2)).toPoint()
        end = image.mapToScene(QPointF(start.x(), image.height() / 2)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, end)
        self.assertTrue(guide.isVisible())
        self.assertFalse(focus.isVisible())
        if directory := os.getenv("HAIZFLOW_UI_PREVIEWS"):
            self.assertTrue(window.grabWindow().save(str(Path(directory) / "manual-timeline-drag.png")))
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(window.property("moves"), 0)

        window.setHeight(267)
        viewport.setProperty("contentY", video.y())
        QTest.qWait(35)
        new_start = item("timelineTrackTitle", image).mapToScene(QPointF(title.width() / 2, 16)).toPoint()
        ruler = viewport.mapToScene(QPointF(new_start.x(), 14)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, new_start)
        QTest.mouseMove(window, ruler)
        self.assertFalse(guide.isVisible())
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, ruler)
        self.assertEqual(window.property("moves"), 0)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, ruler)
        self.assertEqual(window.property("track"), "")
        self.assertAlmostEqual(playhead.y() - viewport.property("contentY"), 20)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, playhead.mapToScene(QPointF(1, 3)).toPoint())
        self.assertEqual(window.property("scrubs"), 1)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         viewport.mapToScene(QPointF(520, 12)).toPoint())
        self.assertGreater(window.property("seekTime"), 8)

    def test_mask_and_audio_headers_reorder_only_inside_their_group(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property var move
SubtitleTimeline {
    anchors.fill: parent; layerReorderEnabled: true; groupedTracks: true; foldedGroups: ({})
    editorTracks: [
        {track_id: "manual-image-a", kind: "overlay", visible: true},
        {track_id: "overlays", kind: "overlay", visible: true},
        {track_id: "subtitles", kind: "subtitle", visible: true},
        {track_id: "source-audio", kind: "source_audio", visible: true},
        {track_id: "music", kind: "music", visible: true},
        {track_id: "manual-audio-a", kind: "music", visible: true},
        {track_id: "manual-audio-b", kind: "music", visible: true},
        {track_id: "manual-audio-locked", kind: "music", visible: true, locked: true},
        {track_id: "manual-audio-last", kind: "music", visible: true},
        {track_id: "ocr-blur", kind: "ocr", visible: true},
        {track_id: "ocr-patch", kind: "ocr", visible: true},
        {track_id: "ocr-source", kind: "ocr", visible: true}]
    editorClips: [{clip_id: "watermark-1", track_id: "overlays", kind: "text", duration_ms: 1000}]
    onLayerOrderRequested: (id, anchor, inFront) => { root.move = [id, anchor, inFront]; }
}
''')

        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        def row(identifier):
            name = "timelineDialogueHeader" if identifier == "subtitles" else "timelineTrack-" + identifier
            return visual(window.contentItem(), name)

        def drag(source, target):
            title = visual(row(source), "timelineLayerTitleDrag")
            start = title.mapToScene(QPointF(title.width() / 2, 16)).toPoint()
            end = row(target).mapToScene(QPointF(start.x(), 2)).toPoint()
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(window, end)
            accepted = visual(window.contentItem(), "timelineLayerDropGuide").isVisible()
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
            return accepted

        self.assertTrue(drag("overlays", "manual-image-a"))
        self.assertEqual(window.property("move").toVariant(), ["overlays", "manual-image-a", False])
        self.assertTrue(drag("subtitles", "manual-image-a"))
        self.assertEqual(window.property("move").toVariant(), ["subtitles", "manual-image-a", False])
        self.assertTrue(drag("manual-image-a", "subtitles"))
        self.assertEqual(window.property("move").toVariant(), ["manual-image-a", "subtitles", True])
        self.assertTrue(drag("ocr-source", "ocr-blur"))
        self.assertEqual(window.property("move").toVariant(), ["ocr-source", "ocr-blur", True])
        self.assertTrue(drag("ocr-patch", "ocr-blur"))
        self.assertEqual(window.property("move").toVariant(), ["ocr-patch", "ocr-blur", True])
        self.assertFalse(drag("ocr-patch", "manual-image-a"))
        self.assertEqual(window.property("move").toVariant(), ["ocr-patch", "ocr-blur", True])
        self.assertTrue(drag("manual-audio-b", "manual-audio-a"))
        self.assertEqual(window.property("move").toVariant(), ["manual-audio-b", "manual-audio-a", True])
        self.assertIsNone(visual(row("manual-audio-locked"), "timelineLayerTitleDrag"))
        self.assertFalse(drag("manual-audio-b", "manual-audio-locked"))
        self.assertFalse(drag("manual-audio-b", "manual-audio-last"))
        self.assertEqual(window.property("move").toVariant(), ["manual-audio-b", "manual-audio-a", True])
        self.assertTrue(drag("music", "source-audio"))
        self.assertEqual(window.property("move").toVariant(), ["music", "source-audio", True])

    def test_timeline_groups_fold_their_rows_without_moving_other_media(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
ManualEditorToolbar {
    width: parent.width
    projectTitle: "Dự án minh họa"
    hasVideo: true
}
SubtitleTimeline {
    objectName: "groupedTestTimeline"
    anchors.fill: parent
    anchors.topMargin: 70
    groupedTracks: true
    showTimelineToolbar: true
    layerReorderEnabled: true
    duration: 50
    editorTracks: [
        {track_id: "result", kind: "result", name: "Kết quả", visible: true},
        {track_id: "subtitles", kind: "subtitle", name: "Phụ đề", visible: true},
        {track_id: "manual-image-a", kind: "overlay", name: "Ảnh minh họa", visible: true},
        {track_id: "manual-video-b", kind: "overlay", name: "Video chèn", visible: true},
        {track_id: "voice", kind: "voice", name: "Giọng đọc", visible: true},
        {track_id: "source-audio", kind: "source_audio", name: "Âm thanh nguồn", visible: true},
        {track_id: "ocr-source", kind: "ocr", name: "Vùng nhận diện", visible: true}]
    editorClips: [
        {clip_id: "manual-image-a", track_id: "manual-image-a", kind: "image", name: "Ảnh minh họa",
            enabled: true, start_ms: 7000, duration_ms: 12000},
        {clip_id: "manual-video-b", track_id: "manual-video-b", kind: "video", name: "Video chèn",
            enabled: true, start_ms: 12000, duration_ms: 21000},
        {clip_id: "voice-1", track_id: "voice", start_ms: 4000, duration_ms: 4000, enabled: true},
        {clip_id: "ocr-source-region", track_id: "ocr-source", start_ms: 0, duration_ms: 50000,
            enabled: true, name: "Vùng nhận diện"}]
    segments: [{start: 4, end: 8, text: "Lời thoại minh họa", segment_id: "subtitle-1"}]
    toolbarContent: ManualRangeTools { durationSeconds: 50; splitEnabled: true }
    onLayerOrderRequested: () => { root.edits++; }
    onClipMoveCommitted: () => { root.edits++; }
    onTimingCommitted: () => { root.edits++; }
}
property int edits: 0
''')
        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        def item(name):
            return visual(window.contentItem(), name)

        timeline = item("groupedTestTimeline")
        names = ["picture", "visual", "audio", "mask"]
        group_y = [item("timelineGroup-" + name).parentItem().y() for name in names]
        self.assertEqual(group_y, sorted(group_y))
        self.assertIsNone(item("timelineTrack-ocr-source"))
        self.assertGreater(item("timelineTrack-voice").y(), item("subtitleTimelineClip-0").y())
        header = item("timelineDialogueHeader")
        voice_row = item("timelineTrack-voice")
        captions = visual(header, "timelineTrackPrimaryLabel")
        voice = visual(voice_row, "timelineTrackPrimaryLabel")
        self.assertEqual(captions.property("text"), "Phụ đề")
        self.assertEqual(voice.property("text"), "Giọng đọc")
        self.assertLess(captions.mapToScene(QPointF()).y(), voice.mapToScene(QPointF()).y())
        self.assertGreaterEqual(voice_row.y(), group_y[2] + 28)
        self.assertLess(voice_row.y(), group_y[3])
        height = timeline.property("trackCanvasHeight")
        media = timeline.property("editorClips").toVariant()

        if directory := os.getenv("HAIZFLOW_UI_PREVIEWS"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            self.assertTrue(window.grabWindow().save(str(Path(directory) / "manual-grouped-timeline.png")))

        def toggle_group(name):
            button = item("timelineGroup-" + name)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             button.mapToScene(QPointF(20, button.height() / 2)).toPoint())
            QTest.qWait(40)

        toggle_group("visual")
        self.assertIsNone(item("timelineTrack-manual-image-a"))
        self.assertIsNotNone(item("timelineTrack-voice"))
        self.assertIsNone(item("subtitleTimelineClip-0"))
        self.assertLess(timeline.property("trackCanvasHeight"), height)
        timeline.setProperty("selectedClipIds", ["manual-video-b"])
        QTest.qWait(40)
        self.assertIsNotNone(item("timelineTrack-manual-image-a"))
        self.assertEqual(timeline.property("trackCanvasHeight"), height)
        toggle_group("audio")
        self.assertIsNone(item("timelineTrack-voice"))
        self.assertIsNotNone(item("subtitleTimelineClip-0"))
        toggle_group("audio")

        before_y = item("timelineDialogueHeader").y()
        voice_y = item("timelineTrack-voice").y()
        cue_x = item("subtitleTimelineClip-0").x()
        voice_x = item("timelineClip-voice-1").x()
        tracks = timeline.property("editorTracks").toVariant()
        tracks.insert(3, tracks.pop(1))  # Subtitle stack is stored back-to-front.
        timeline.setProperty("editorTracks", tracks)
        QTest.qWait(40)
        self.assertLess(item("timelineDialogueHeader").y(), before_y)
        self.assertEqual(item("timelineTrack-voice").y(), voice_y)
        self.assertEqual(item("subtitleTimelineClip-0").x(), cue_x)
        self.assertEqual(item("timelineClip-voice-1").x(), voice_x)
        toggle_group("mask")
        self.assertIsNotNone(item("timelineTrack-ocr-source"))
        self.assertEqual(timeline.property("editorClips").toVariant(), media)
        self.assertEqual(window.property("edits"), 0)

    def create_position_timeline(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
Item {
    id: workspaceFixture
    anchors.fill: parent
    Keys.onDeletePressed: root.clipDeletes++
    SubtitleTimeline {
        anchors.fill: parent
        duration: 5
        positionPointsEditable: root.pointsEditable
        positionPointOwner: root.sourceKey
        editorTracks: [{track_id: "manual-image-test", kind: "overlay", name: "Layer", visible: true}]
        editorClips: [{
            clip_id: "manual-image-test", track_id: "manual-image-test", kind: "image",
            enabled: true, name: "Layer", start_ms: 500, duration_ms: 2200,
            keyframes: root.keyframes
        }]
        onClipSelected: (id, additive) => {
            root.selected = id;
            workspaceFixture.forceActiveFocus();
        }
        onSeekRequested: seconds => { root.sought = seconds; }
        onClipTrimCommitted: (id, edge, ms) => { root.trimmed = true; }
        onClipMoveCommitted: (id, ms, track) => { root.movedClips++; }
        onPositionPointMoveRequested: (id, fromMs, toMs) => {
            root.movedPoints = [...root.movedPoints, [id, fromMs, toMs]];
            root.keyframes = root.keyframes.map(point => point.time_ms === fromMs - 500
                ? Object.assign({}, point, {time_ms: toMs - 500}) : point);
        }
        onPositionPointRemoveRequested: (id, timeMs) => {
            root.deletedPoints = [...root.deletedPoints, [id, timeMs]];
            root.keyframes = root.keyframes.filter(point => point.time_ms !== timeMs - 500);
        }
    }
}
function focusClipTools() { workspaceFixture.forceActiveFocus(); }
property string sourceKey: "source-1"
property bool pointsEditable: true
property var keyframes: [{property_name: "position_x", time_ms: 700},
    {property_name: "position_y", time_ms: 700}, {property_name: "rotation", time_ms: 1400}]
property var deletedPoints: []
property var movedPoints: []
property int movedClips: 0
property int clipDeletes: 0
property string selected: ""
property real sought: -1
property bool trimmed: false
''')
        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        return window, lambda name: visual(window.contentItem(), name)

    def test_timeline_diamond_seek_delete_and_context_menu_do_not_delete_the_clip(self):
        window, visual = self.create_position_timeline()
        marker = visual("timelinePositionMark-1200")
        self.assertIsNotNone(marker)
        point = marker.mapToScene(QPointF(marker.width() / 2, marker.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
        self.assertEqual(window.property("selected"), "manual-image-test")
        self.assertEqual(window.property("sought"), 1.2)
        self.assertFalse(window.property("trimmed"))
        self.assertTrue(marker.hasActiveFocus())
        QTest.keyClick(window, Qt.Key_Delete, Qt.ShiftModifier)
        self.assertEqual(window.property("deletedPoints").toVariant(), [])
        self.assertEqual(window.property("clipDeletes"), 0)
        QTest.keyClick(window, Qt.Key_Delete)
        QTest.qWait(40)
        self.assertEqual(window.property("deletedPoints").toVariant(), [["manual-image-test", 1200]])
        self.assertIsNone(visual("timelinePositionMark-1200"))
        QTest.keyClick(window, Qt.Key_Delete)
        self.assertEqual(window.property("clipDeletes"), 0)
        second = visual("timelinePositionMark-1900")
        second_point = second.mapToScene(QPointF(second.width() / 2, second.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, second_point)
        QTest.qWait(130)
        menu = window.findChild(QObject, "timelinePositionPointMenu")
        self.assertTrue(menu.property("opened"))
        window.setProperty("sourceKey", "source-2")
        QTest.qWait(130)
        self.assertFalse(menu.property("visible"))
        self.assertEqual(len(window.property("deletedPoints").toVariant()), 1)
        QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, second_point)
        QTest.qWait(130)
        action = menu.findChild(QQuickItem, "timelineRemovePointAction")
        self.assertTrue(action.isEnabled() and action.isVisible())
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         action.mapToScene(QPointF(20, action.height() / 2)).toPoint())
        QTest.qWait(130)
        self.assertEqual(window.property("deletedPoints").toVariant(), [["manual-image-test", 1200], ["manual-image-test", 1900]])
        self.assertEqual(window.property("sought"), 1.2)
        QTest.keyClick(window, Qt.Key_Delete)
        self.assertEqual(window.property("clipDeletes"), 0)
        window.focusClipTools()
        QTest.keyClick(window, Qt.Key_Delete)
        self.assertEqual(window.property("clipDeletes"), 1)

    def test_added_audio_and_mask_use_draggable_timeline_diamonds(self):
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property var moved: []
property var removed: []
SubtitleTimeline {
    anchors.fill: parent; duration: 5; groupedTracks: true; foldedGroups: ({})
    positionPointsEditable: true; positionPointOwner: "test-source"
    editorTracks: [
        {track_id: "manual-audio-test", kind: "music", visible: true},
        {track_id: "ocr-test", kind: "ocr", visible: true}
    ]
    editorClips: [
        {clip_id: "audio-test", track_id: "manual-audio-test", kind: "audio", enabled: true,
         start_ms: 500, duration_ms: 2000, metadata: {automation_points: [{time_ms: 500, volume_percent: 70}]}},
        {clip_id: "mask-test", track_id: "ocr-test", kind: "ocr", enabled: true,
         start_ms: 500, duration_ms: 2000, metadata: {automation_points: [{time_ms: 1000, x_percent: 20, y_percent: 30}]}}
    ]
    onPositionPointMoveRequested: (id, fromMs, toMs) => { root.moved = [id, fromMs, toMs]; }
    onPositionPointRemoveRequested: (id, at) => { root.removed = [id, at]; }
}
''')

        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        for clip_id, time_ms, volume in (("audio-test", 1000, True), ("mask-test", 1500, False)):
            marker = visual(window.contentItem(), f"timelinePositionMark-{time_ms}")
            self.assertIsNotNone(marker)
            self.assertEqual(marker.property("volumePoint"), volume)
            center = marker.mapToScene(QPointF(marker.width() / 2, marker.height() / 2)).toPoint()
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, center)
            QTest.mouseMove(window, center + QPoint(48, 0))
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, center + QPoint(48, 0))
            move = window.property("moved").toVariant()
            self.assertEqual(move[:2], [clip_id, time_ms])
            self.assertGreater(move[2], time_ms)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
            QTest.keyClick(window, Qt.Key_Delete)
            self.assertEqual(window.property("removed").toVariant(), [clip_id, time_ms])

    def test_timeline_diamond_drag_previews_then_moves_once_without_moving_the_clip(self):
        window, visual = self.create_position_timeline()
        marker = visual("timelinePositionMark-1200")
        point = marker.mapToScene(QPointF(marker.width() / 2, marker.height() / 2)).toPoint()
        far = point + QPoint(100, 0)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, point)
        QTest.mouseMove(window, far)
        self.assertTrue(marker.property("dragging"))
        self.assertEqual(marker.property("displayTimeMs"), 1875)
        self.assertEqual(window.property("movedPoints").toVariant(), [])
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, far)
        QTest.qWait(35)
        self.assertEqual(window.property("movedPoints").toVariant(), [["manual-image-test", 1200, 1875]])
        self.assertIsNotNone(visual("timelinePositionMark-1875"))
        self.assertIsNotNone(visual("timelinePositionMark-1900"))
        self.assertEqual(window.property("movedClips"), 0)
        self.assertFalse(window.property("trimmed"))

    def test_timeline_diamond_escape_owner_change_and_lock_cancel_drag(self):
        window, visual = self.create_position_timeline()
        marker = visual("timelinePositionMark-1200")
        point = marker.mapToScene(QPointF(marker.width() / 2, marker.height() / 2)).toPoint()
        far = point + QPoint(24, 0)
        for cancel in (
            lambda: QTest.keyClick(window, Qt.Key_Escape),
            lambda: window.setProperty("sourceKey", "source-2"),
            lambda: window.setProperty("pointsEditable", False),
        ):
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, point)
            QTest.mouseMove(window, far)
            self.assertTrue(marker.property("dragging"))
            cancel()
            self.assertFalse(marker.property("dragging"))
            self.assertEqual(marker.property("displayTimeMs"), 1200)
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, far)
        self.assertEqual(window.property("movedPoints").toVariant(), [])
        self.assertEqual(window.property("movedClips"), 0)
        self.assertFalse(window.property("trimmed"))

    def test_manual_image_drag_commits_once_and_preserves_stacking(self):
        window = self.create_window('''
EditorOverlayLayer {
    anchors.fill: parent
    objectName: "layerStack"
    videoRect: Qt.rect(0, 0, 800, 480)
    imageEditingEnabled: true
    property var committed: []
    onImagePositionEdited: (id, x, y) => { committed = [id, x, y]; }
    overlays: [
        {clip_id: "manual-image-a", track_id: "manual-image-a", kind: "image", asset: {width: 40, height: 20}},
        {clip_id: "manual-image-b", track_id: "manual-image-b", kind: "image", asset: {width: 40, height: 20}}]
}
''')
        layer = window.findChild(QQuickItem, "layerStack")
        center = QPoint(400, 240)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, center)
        QTest.mouseMove(window, center + QPoint(120, -48), 40)
        self.assertEqual(layer.property("committed").toVariant(), [])
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, center + QPoint(120, -48))
        QTest.qWait(30)
        self.assertEqual(layer.property("committed").toVariant(), ["manual-image-b", 65, 40])

    def test_manual_image_handles_preview_and_commit_rotation_and_scale_once(self):
        window = self.create_window('''
EditorOverlayLayer {
    anchors.fill: parent
    objectName: "animatedLayer"
    videoRect: Qt.rect(0, 0, 800, 480)
    imageEditingEnabled: true
    property var edits: []
    onClipSelected: id => { selectedClipIds = [id]; }
    onImageTransformEdited: (id, patch) => { edits = [...edits, [id, patch]]; }
    overlays: [{clip_id: "manual-image-test", track_id: "manual-image-test", kind: "image",
        asset: {width: 160, height: 80}, transform: {opacity_percent: 10}}]
}
''')
        layer = window.findChild(QQuickItem, "animatedLayer")

        def find(item, name):
            if item.objectName() == name:
                return item
            return next((match for child in item.childItems() if (match := find(child, name))), None)

        center = QPoint(400, 240)
        overlay = find(layer, "editorOverlay-manual-image-test")
        self.assertIsNone(find(layer, "manualVisualRotateHandle"))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
        QTest.qWait(25)
        rotation = find(layer, "manualVisualRotateHandle")
        self.assertIsNotNone(rotation)
        grip = rotation.mapToScene(QPointF(rotation.width() / 2, rotation.height() / 2)).toPoint()
        end = center + QPoint(center.y() - grip.y(), 0)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, grip)
        QTest.mouseMove(window, end, 35)
        self.assertAlmostEqual(overlay.rotation(), 90, delta=1)
        self.assertEqual(layer.property("edits").toVariant(), [])
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(layer.property("edits").toVariant(),
                         [["manual-image-test", {"rotation_degrees": 90}]])
        corners = [find(layer, "manualVisualScaleHandle" + str(i)) for i in range(4)]
        self.assertTrue(all(corners))
        scale = corners[3]
        fixed = corners[0]
        fixed_point = fixed.mapToScene(QPointF(fixed.width() / 2, fixed.height() / 2))
        grip = scale.mapToScene(QPointF(scale.width() / 2, scale.height() / 2)).toPoint()
        end = center + (grip - center) * 3
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, grip)
        QTest.mouseMove(window, end, 35)
        self.assertAlmostEqual(overlay.property("ratioX"), 2, delta=.02)
        self.assertEqual(fixed_point, fixed.mapToScene(QPointF(fixed.width() / 2, fixed.height() / 2)))
        self.assertEqual(len(layer.property("edits").toVariant()), 1)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        clip_id, patch = layer.property("edits").toVariant()[-1]
        self.assertEqual(clip_id, "manual-image-test")
        self.assertEqual(patch["scale_x_percent"], 200)
        self.assertAlmostEqual(patch["position_x_percent"], 60)
        self.assertAlmostEqual(patch["position_y_percent"], 58.3333333333)
        end = center + (grip - center) * 2
        QTest.mousePress(window, Qt.LeftButton, Qt.AltModifier, grip)
        QTest.mouseMove(window, end, 35)
        self.assertAlmostEqual(overlay.x() + overlay.width() / 2, center.x(), delta=1)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.AltModifier, end)
        self.assertEqual(layer.property("edits").toVariant()[-1], ["manual-image-test", {"scale_x_percent": 200}])
        layer.setProperty("playing", True)
        self.assertIsNone(find(layer, "manualVisualScaleHandle3"))

    def test_manual_title_inspector_saves_only_current_project_and_fields(self):
        window = self.create_window('''
QtObject {
    id: backend
    objectName: "titleBackend"
    property string titleText: ""
    property int titleStart: -1
    property string titlePreset: ""
    property string titleEntrance: ""
    property string titleExit: ""
    function manualTitleSettings(id) { return {videoId: "manual", sourceKey: "source-1", durationMs: 3500}; }
    function saveManualTitle(video, key, id, data) {
        if (video !== "manual" || key !== "source-1" || data.end_ms !== 1500)
            return "";
        titleText = data.text;
        titleStart = data.start_ms;
        titlePreset = data.preset;
        titleEntrance = data.entrance;
        titleExit = data.exit;
        return "title-1";
    }
}
ManualTitleInspector {
    width: 284; x: parent.width - width - 18; y: 18
    controller: backend
    request: ({sourceKey: "old-source", clipId: "", startMs: 400, endMs: 1500})
    onSaved: (id, startMs) => { visible = false; }
}
''')
        dialog = window.findChild(QObject, "manualTitleInspector")
        backend = window.findChild(QObject, "titleBackend")
        button = window.findChild(QQuickItem, "saveManualTitleButton")
        self.assertTrue(dialog.property("visible"))
        self.assertFalse(button.isEnabled())
        dialog.setProperty("request", {"sourceKey": "source-1", "clipId": "", "startMs": 400, "endMs": 1500})
        title = window.findChild(QQuickItem, "manualTitleText")
        self.assertEqual(title.property("text"), "Phần 1")
        title.setProperty("text", "Phần 2")
        QTest.qWait(30)
        self.assertTrue(button.isEnabled())
        if directory := os.getenv("HAIZFLOW_UI_PREVIEWS"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            self.assertTrue(window.grabWindow().save(str(Path(directory) / "manual-title-inspector.png")))
        def find_visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := find_visual(child, name))), None)

        cinema = find_visual(window.contentItem(), "manualTitlePreset-cinema")
        self.assertIsNotNone(cinema)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         cinema.mapToScene(QPointF(cinema.width() / 2, cinema.height() / 2)).toPoint())
        self.assertEqual(dialog.property("preset"), "cinema")
        effect = window.findChild(QQuickItem, "manualTitleEntrance")
        effect.activated.emit(2)
        self.assertEqual(dialog.property("entrance"), "rise")
        ending = window.findChild(QQuickItem, "manualTitleExit")
        options = ending.property("model")
        ending.activated.emit(next(i for i, entry in enumerate(options) if entry["value"] == "cinematic"))
        self.assertEqual(dialog.property("exit"), "cinematic")
        button.clicked.emit()
        QTest.qWait(200)
        self.assertEqual(backend.property("titleText"), "Phần 2")
        self.assertEqual(backend.property("titleStart"), 400)
        self.assertEqual(backend.property("titlePreset"), "cinema")
        self.assertEqual(backend.property("titleEntrance"), "rise")
        self.assertEqual(backend.property("titleExit"), "cinematic")
        self.assertFalse(dialog.property("visible"))

    def test_existing_title_applies_only_changed_fields_without_save_button(self):
        window = self.create_window('''
QtObject {
    id: backend
    objectName: "titleAutoBackend"
    property var edits: []
    function manualTitleSettings(id) {
        return {videoId: "manual", sourceKey: "source-1", durationMs: 3500, text: "Phần 1",
                start_ms: 400, end_ms: 1500, preset: "cinema", exit: "fade"};
    }
    function updateManualTitle(video, source, id, patch) {
        if (video !== "manual" || source !== "source-1" || id !== "title-1")
            return false;
        edits = edits.concat([patch]);
        return true;
    }
}
ManualTitleInspector {
    width: 300
    controller: backend
    request: ({sourceKey: "source-1", clipId: "title-1"})
}
''')
        backend = window.findChild(QObject, "titleAutoBackend")
        self.assertEqual(backend.property("edits").toVariant(), [])
        self.assertFalse(window.findChild(QQuickItem, "saveManualTitleButton").isVisible())
        window.findChild(QQuickItem, "manualTitleExit").activated.emit(7)
        QTest.qWait(45)
        self.assertEqual(backend.property("edits").toVariant(), [{"exit": "diagonal_right"}])
        text = window.findChild(QQuickItem, "manualTitleText")
        text.setProperty("text", "")
        QTest.qWait(320)
        self.assertEqual(len(backend.property("edits").toVariant()), 1)
        text.setProperty("text", "Phần 2")
        QTest.qWait(320)
        self.assertEqual(backend.property("edits").toVariant()[-1], {"text": "Phần 2"})

    def test_title_draft_uses_catalog_rotation_and_scale(self):
        window = self.create_window('''
QtObject {
    id: backend
    function manualTitleSettings(id) {
        return {videoId: "manual", sourceKey: "current", durationMs: 3000,
                titleEffectMotion: {cinematic: {dy: 5, zoom: -0.17}, tilt_left: {dx: -3, angle: -28}}};
    }
}
ManualTitleInspector {
    width: 300
    controller: backend
    request: ({sourceKey: "current", clipId: "", startMs: 0, endMs: 2000})
}
''')
        inspector = window.findChild(QQuickItem, "manualTitleInspector")
        art = window.findChild(QQuickItem, "manualTitleEffectPreview")
        inspector.setProperty("entrance", "cinematic")
        inspector.setProperty("entrancePreviewProgress", .5)
        self.assertAlmostEqual(art.scale(), 1 - .17 * .25)
        self.assertAlmostEqual(art.opacity(), .5)
        inspector.setProperty("exit", "tilt_left")
        inspector.setProperty("previewEnding", True)
        self.assertAlmostEqual(art.rotation(), 7)
        self.assertAlmostEqual(art.scale(), 1)

    def test_manual_title_rows_are_separate_and_visual_effect_controls_are_scoped(self):
        window = self.create_window('''
property var patch: ({})
SubtitleTimeline {
    id: timeline
    objectName: "titleRows"
    width: 720; height: 420
    quickActions: true
    duration: 5
    editorTracks: [
        {track_id: "manual-title-a", kind: "overlay", name: "Phần 1", order: 21, visible: true},
        {track_id: "manual-title-b", kind: "overlay", name: "Tên phim", order: 22, visible: true}]
    editorClips: [
        {clip_id: "a", track_id: "manual-title-a", kind: "text", start_ms: 100, duration_ms: 2500},
        {clip_id: "b", track_id: "manual-title-b", kind: "text", start_ms: 100, duration_ms: 2500}]
}
ManualImageInspector {
    x: 740; width: 340
    clipData: ({kind: "video", metadata: {layer_entrance: "rise", layer_exit: "fall"}})
    editable: true
    onEffectsEdited: values => root.patch = values
}
''')
        timeline = window.findChild(QQuickItem, "titleRows")
        rows = QQmlExpression(self.engine.rootContext(), timeline, '''
            trackLayout.positions["manual-title-a"] > trackLayout.positions["manual-title-b"]
                && layerTitle(extraTracks[0]) === "Tên phim"
                && layerTitle(extraTracks[1]) === "Phần 1"
        ''')
        self.assertTrue(rows.evaluate()[0])
        inside = window.findChild(QQuickItem, "manualVisualEntrance")
        outside = window.findChild(QQuickItem, "manualVisualExit")
        self.assertEqual(inside.property("currentValue"), "rise")
        self.assertEqual(outside.property("currentValue"), "fall")
        options = outside.property("model")
        self.assertEqual({entry["value"] for entry in options},
                         {entry["value"] for entry in inside.property("model")})
        outside.activated.emit(next(i for i, entry in enumerate(options) if entry["value"] == "pop"))
        self.assertEqual(window.property("patch").toVariant(), {"exit": "pop"})
        self.assertEqual(inside.property("currentValue"), "rise")

    def test_title_opening_gallery_displays_art_and_keeps_custom_episode_text(self):
        from haizflow.services import manual_titles

        class Backend(QObject):
            @Slot(str, result="QVariantMap")
            def manualTitleSettings(self, _clip_id):
                return {"videoId": "manual", "sourceKey": "current", "durationMs": 4000,
                        "introTemplates": manual_titles.template_catalog(True)}

            @Slot("QVariantMap", result=str)
            def manualTitlePreview(self, data):
                return manual_titles.draft_preview(data)

        backend = Backend()
        self.engine.rootContext().setContextProperty("AppController", backend)
        window = self.create_window('''
ManualSelectionPanel {
    objectName: "openingTitlePanel"
    anchors.fill: parent
    canEditTitle: true
    titleRequest: ({sourceKey: "current", clipId: "", startMs: 0, endMs: 3000})
}
''')
        window.setWidth(350)
        window.setHeight(600)
        QTest.qWait(160)
        dialog = window.findChild(QQuickItem, "manualTitleInspector")
        message = window.findChild(QQuickItem, "manualTitleText")
        artwork = window.findChild(QQuickItem, "manualTitleDraftArtwork")
        self.assertEqual(dialog.property("preset"), "chapter_gold")
        self.assertEqual(message.property("text"), "Phần 1")
        image_ready = QQmlExpression(self.engine.rootContext(), artwork, "status === 1")
        self.assertTrue(image_ready.evaluate()[0])

        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := visual(child, name))), None)

        sections = visual(window.contentItem(), "manualTitleTemplateCategory")
        self.assertEqual(sections.property("currentValue"), "chapter")
        for option in manual_titles.template_catalog(True):
            card = visual(window.contentItem(), "manualTitlePreset-" + option["key"])
            self.assertEqual(card is not None, option["group"] == "chapter")

        def choose(card):
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             card.mapToScene(QPointF(card.width() / 2, card.height() / 2)).toPoint())
            QTest.qWait(120)

        book = visual(window.contentItem(), "manualTitlePreset-chapter_book")
        book.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Space)
        QTest.qWait(120)
        self.assertEqual(dialog.property("preset"), "chapter_book")
        self.assertEqual(message.property("text"), "Phần 1")

        def switch_category(x_fraction):
            point = sections.mapToScene(QPointF(sections.width() * x_fraction, sections.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
            QTest.qWait(40)

        switch_category(.625)
        self.assertEqual(sections.property("currentValue"), "opening")
        film = visual(window.contentItem(), "manualTitlePreset-film_open")
        ticket = visual(window.contentItem(), "manualTitlePreset-retro_ticket")
        choose(film)
        self.assertEqual(dialog.property("preset"), "film_open")
        self.assertEqual(message.property("text"), "Tên bộ phim")
        film_art = artwork.property("source").toString()
        message.setProperty("text", "Phần 2")
        choose(ticket)
        self.assertEqual(dialog.property("preset"), "retro_ticket")
        self.assertEqual(message.property("text"), "Phần 2")
        self.assertNotEqual(artwork.property("source").toString(), film_art)
        switch_category(.125)
        choose(visual(window.contentItem(), "manualTitlePreset-chapter_poster"))
        self.assertEqual(dialog.property("preset"), "chapter_poster")
        self.assertEqual(message.property("text"), "Phần 2")
        switch_category(.375)
        self.assertEqual(sections.property("currentValue"), "tall")
        choose(visual(window.contentItem(), "manualTitlePreset-portrait_seal"))
        self.assertEqual(dialog.property("preset"), "portrait_seal")
        self.assertEqual(message.property("text"), "Phần 2")
        layered = visual(window.contentItem(), "manualTitlePreset-layered_archive")
        self.assertEqual(layered.property("preset")["label"], "Hồ sơ phim")
        layered.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Space)
        QTest.qWait(140)
        self.assertEqual(dialog.property("preset"), "layered_archive")
        self.assertEqual(message.property("text"), "Phần 2")
        if directory := os.getenv("HAIZFLOW_UI_PREVIEWS"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            self.assertTrue(window.grabWindow().save(str(Path(directory) / "title-chapter-gallery.png")))
        footer = window.findChild(QQuickItem, "saveManualTitleFooterButton")
        self.assertTrue(footer.isVisible() and footer.isEnabled())
        bar_position = footer.mapToScene(QPointF()).y()
        panel = window.findChild(QQuickItem, "openingTitlePanel")
        window.setHeight(315)
        QTest.qWait(60)
        self.assertLess(footer.mapToScene(QPointF()).y(), bar_position)
        bar_position = footer.mapToScene(QPointF()).y()
        panel.setProperty("contentY", 90)
        self.assertAlmostEqual(footer.mapToScene(QPointF()).y(), bar_position)
        if directory := os.getenv("HAIZFLOW_UI_PREVIEWS"):
            window.setHeight(630)
            panel.setProperty("contentY", 0)
            QTest.qWait(60)
            self.assertTrue(window.grabWindow().save(str(Path(directory) / "manual-opening-title-gallery.png")))

    def test_auto_settings_fit_wide_and_use_one_scroll_area_when_needed(self):
        controller = QQmlPropertyMap()
        values = {
            "processingDevice": "cpu", "canEditSelectedVideo": True, "cpuOnly": True,
            "hasSelectedVideo": False, "isSelectedVideoQueued": False, "videoPath": "",
            "speechRecognitionModel": "small", "translationModel": "auto", "targetLanguage": "vi",
            "ttsProvider": "edge", "ttsVoice": "", "speakerMode": "single", "watermarkKind": "text",
            "removeOriginalSubtitles": True, "originalSubtitleRemovalMode": "patch",
            "enableAudioSeparation": True, "backgroundMusicPath": "", "backgroundMusicLoop": True,
            "audioDuckingEnabled": False, "audioDuckingReductionDb": -12,
            "audioPreviewSource": "", "audioPreviewState": "idle", "watermarkText": "",
            "watermarkImagePath": "", "watermarkVideoPath": "",
            "speechRecognitionModelIndex": 0, "ttsProviderIndex": 0,
        }
        for name in ("speechRecognitionModelOptions", "targetLanguageOptions", "ttsProviderOptions", "ttsVoiceOptions"):
            values[name] = []
        for filename in ("CreateVideoPage.qml", "SourceMediaPanel.qml", "VideoCommandBar.qml"):
            for name in re.findall(r"AppController\.([A-Za-z]\w*)", (QML_DIR / filename).read_text(encoding="utf-8")):
                values.setdefault(name, "")
        for name, value in values.items():
            controller.insert(name, value)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('CreateVideoPage { objectName: "autoPage"; width: parent.width; height: parent.height - 74; y: 40 }')
        form = window.findChild(QQuickItem, "autoProcessingSettingsForm")
        page = window.findChild(QQuickItem, "autoPage")
        scroll = page.findChild(QQuickItem, "autoWorkspaceScroll")
        inspector = page.findChild(QQuickItem, "autoWorkspaceSettingsScroll")
        preview = page.findChild(QQuickItem, "autoSourceMediaPanel")
        voice = page.findChild(QQuickItem, "autoVoiceSettingsHeader")
        footer = page.findChild(QQuickItem, "autoCommandBar")
        for width, height in ((1120, 720), (1440, 900), (1706, 960)):
            window.setWidth(width)
            window.setHeight(height)
            QTest.qWait(40)
            self.assertGreater(preview.width(), inspector.width())
            self.assertFalse(scroll.property("interactive"))
            self.assertTrue(inspector.property("interactive"))
            preview_directory = os.environ.get("HAIZFLOW_UI_PREVIEWS")
            if preview_directory:
                window.grabWindow().save(str(Path(preview_directory) / f"auto-settings-{width}.png"))
            voice.clicked.emit()
            QTest.qWait(30)
            self.assertEqual(form.property("openSection"), "voice")
            footer_y = footer.mapToScene(QPointF()).y()
            inspector.setProperty("contentY", max(0, inspector.property("contentHeight") - inspector.height()))
            self.assertAlmostEqual(footer.mapToScene(QPointF()).y(), footer_y)
            inspector.setProperty("contentY", 0)
            voice.clicked.emit()
        window.setWidth(770)
        window.setHeight(610)
        QTest.qWait(50)
        self.assertTrue(scroll.property("interactive"))
        self.assertFalse(inspector.property("interactive"))
        self.assertGreater(inspector.mapToScene(QPointF()).y(), preview.mapToScene(QPointF()).y())
        self.assertGreater(scroll.property("contentHeight"), scroll.height())
        footer_y = footer.mapToScene(QPointF()).y()
        scroll.setProperty("contentY", scroll.property("contentHeight") - scroll.height())
        self.assertAlmostEqual(footer.mapToScene(QPointF()).y(), footer_y)

    def test_labeled_buttons_drop_redundant_icons_but_icon_only_actions_remain(self):
        window = self.create_window('''
AppButton { objectName: "labeled"; x: 20; y: 20; text: "Xuất"; iconGlyph: "\\uE898" }
AppButton { objectName: "iconOnly"; x: 180; y: 20; iconGlyph: "\\uE768"; toolTipText: "Phát" }
''')
        labeled = window.findChild(QQuickItem, "labeled")
        icon_only = window.findChild(QQuickItem, "iconOnly")
        self.assertFalse(labeled.property("showLeadingIcon"))
        self.assertFalse(labeled.findChild(QQuickItem, "buttonLeadingIcon").isVisible())
        self.assertTrue(icon_only.property("showLeadingIcon"))
        self.assertTrue(icon_only.findChild(QQuickItem, "buttonLeadingIcon").isVisible())

    def test_settings_apply_is_explicit_and_footer_does_not_scroll(self):
        class SettingsController(QObject):
            settingsChanged = Signal()
            language = "vi"
            device = "cpu"
            warm = False
            applied = None
            settingsLanguage = Property(str, lambda self: self.language, notify=settingsChanged)
            processingDevice = Property(str, lambda self: self.device, notify=settingsChanged)
            keepModelsWarm = Property(bool, lambda self: self.warm, notify=settingsChanged)
            isProcessing = Property(bool, lambda self: False, constant=True)
            performanceProfileDetail = Property(str, lambda self: "CPU · 16 GB RAM", constant=True)
            appUpdateState = Property(str, lambda self: "idle", constant=True)
            currentAppVersion = Property(str, lambda self: "0.1.0", constant=True)
            latestAppVersion = Property(str, lambda self: "", constant=True)

            @Slot(str, str, bool, result=bool)
            def applyGeneralSettings(self, language, device, warm):
                self.applied = (language, device, warm)
                self.language, self.device, self.warm = self.applied
                self.settingsChanged.emit()
                return True

        controller = SettingsController()
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
            property int exits: 0
            function askToLeave() { guard.ask(() => { root.exits += 1; }); }
            SettingsPage { id: settings; objectName: "settingsPage"; anchors.fill: parent }
            SettingsLeaveDialog { id: guard; objectName: "settingsGuard"; generalPage: settings }
        ''')
        page = window.findChild(QQuickItem, "settingsPage")
        button = window.findChild(QQuickItem, "applyGeneralSettingsButton")
        footer = window.findChild(QQuickItem, "generalSettingsFooter")
        language = window.findChild(QQuickItem, "settingsLanguageChoice")
        initial_y = button.mapToScene(QPointF()).y()
        self.assertFalse(button.isEnabled())
        self.assertAlmostEqual(footer.mapToScene(QPointF()).x() + footer.width() / 2, window.width() / 2, delta=1)
        language.activated.emit("en")
        QTest.qWait(30)
        self.assertEqual(controller.language, "vi")
        self.assertEqual(page.property("draftLanguage"), "en")
        self.assertTrue(button.isEnabled())
        page.setVisible(False)
        page.setVisible(True)
        self.assertEqual(page.property("draftLanguage"), "en")
        self.assertTrue(page.property("hasPendingChanges"))
        self.assertAlmostEqual(button.mapToScene(QPointF()).y(), initial_y, delta=1)
        button.clicked.emit()
        QTest.qWait(30)
        self.assertEqual(controller.applied, ("en", "cpu", False))
        self.assertFalse(button.isEnabled())
        guard = window.findChild(QObject, "settingsGuard")
        stay = window.findChild(QQuickItem, "stayInSettings")
        discard = window.findChild(QQuickItem, "discardSettingsAndLeave")
        apply = window.findChild(QQuickItem, "applySettingsAndLeave")
        language.activated.emit("vi")
        window.askToLeave()
        QTest.qWait(25)
        self.assertTrue(guard.property("visible"))
        stay.clicked.emit()
        QTest.qWait(25)
        self.assertEqual(window.property("exits"), 0)
        self.assertEqual(page.property("draftLanguage"), "vi")
        window.askToLeave()
        QTest.qWait(25)
        discard.clicked.emit()
        QTest.qWait(25)
        self.assertEqual(window.property("exits"), 1)
        self.assertEqual(page.property("draftLanguage"), "en")
        language.activated.emit("vi")
        window.askToLeave()
        QTest.qWait(25)
        apply.clicked.emit()
        QTest.qWait(25)
        self.assertEqual(window.property("exits"), 2)
        self.assertEqual(controller.language, "vi")
        preview_directory = os.environ.get("HAIZFLOW_UI_PREVIEWS")
        if preview_directory:
            window.grabWindow().save(str(Path(preview_directory) / "general-settings.png"))
        window.setHeight(400)
        QTest.qWait(50)
        self.assertLess(button.mapToScene(QPointF()).y() + button.height(), window.height())

    def test_copyright_dialog_fits_content_without_unnecessary_scroll(self):
        window = self.create_window('''
CopyrightDialog { id: dialog; Component.onCompleted: open(); }
''')
        dialog = window.findChild(QObject, "copyrightDialog")
        scroll = window.findChild(QQuickItem, "copyrightScroll")
        QTest.qWait(80)
        self.assertTrue(dialog.property("opened"))
        self.assertLessEqual(scroll.property("contentHeight"), scroll.property("availableHeight") + 1)
        self.assertLessEqual(dialog.property("height"), window.height() - 48)
        preview_directory = os.environ.get("HAIZFLOW_UI_PREVIEWS")
        if preview_directory:
            window.grabWindow().save(str(Path(preview_directory) / "copyright.png"))
        # Retain scrolling when a smaller screen cannot fit all legal text.
        window.setHeight(400)
        QTest.qWait(50)
        self.assertGreater(scroll.property("contentHeight"), scroll.property("availableHeight"))

    def test_activity_strip_keeps_ready_and_task_states_visible(self):
        window = self.create_window('ActivityTray { objectName: "tray"; width: parent.width }')
        tray = window.findChild(QQuickItem, "tray")
        label = window.findChild(QQuickItem, "activityStatusLabel")
        height = tray.height()
        for state, text in (("ready", "Sẵn sàng"), ("processing", "Đang xử lý"),
                            ("paused", "Đã tạm dừng"), ("failed", "Có lỗi"), ("ready", "Sẵn sàng")):
            tray.setProperty("activityState", state)
            QTest.qWait(20)
            self.assertTrue(label.isVisible())
            self.assertEqual(label.property("text"), text)
            self.assertEqual(tray.height(), height)

    def test_old_and_new_audio_share_a_picker_and_clip_controls(self):
        class MusicModel(QObject):
            changed = Signal()
            payload = {"clips": [
                {"clip_id": "music-1", "track_id": "music", "name": "Intro.wav", "loop": True},
                {"clip_id": "audio-2", "track_id": "manual-audio-2", "name": "Cue.wav", "loop": False},
            ], "audio_ducking_enabled": False}
            document = Property("QVariantMap", lambda self: self.payload, notify=changed)

        class MusicController(QObject):
            model = MusicModel()
            originalVolume = Property(int, lambda self: 60, constant=True)
            ttsVolume = Property(int, lambda self: 100, constant=True)
            enableAudioSeparation = Property(bool, lambda self: False, constant=True)
            manualEditorDocumentModel = Property(QObject, lambda self: self.model, constant=True)
            edits = []

            @Slot(str, "QVariantMap", result=bool)
            def updateClipProperties(self, clip_id, patch):
                self.edits.append((clip_id, patch))
                for clip in self.model.payload["clips"]:
                    if clip["clip_id"] == clip_id:
                        if "duck_with_voice" in patch:
                            clip.setdefault("metadata", {})["duck_with_voice"] = patch["duck_with_voice"]
                        else:
                            clip.update(patch)
                self.model.changed.emit()
                return True

        controller = MusicController()
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
            QtObject {
                id: inspector
                objectName: "audioInspectorModel"
                property bool editable: true
                property bool hasPublishedVoice: false
                property bool audioImportEnabled: true
                property var audioClips: AppController.manualEditorDocumentModel.document.clips
                property string selectedAudioId: "music-1"
                property var selectedEditorClip: ({clip_id: selectedAudioId})
                function hasCurrentCache(stage) { return false; }
                function canSetAudioLevel(id) { return editable; }
                function scheduleSave() {}
                function audioClipRequested(id) { selectedAudioId = id; }
            }
            ManualAudioToolPanel { width: 280; inspector: inspector }
        ''')
        inspector = window.findChild(QObject, "audioInspectorModel")
        selector = window.findChild(QQuickItem, "manualAudioClipPicker")
        loop = window.findChild(QQuickItem, "manualAudioLoopSwitch")
        duck = window.findChild(QQuickItem, "manualAudioDuckingSwitch")
        self.assertEqual(selector.property("count"), 2)
        self.assertEqual(selector.property("currentText"), "Intro.wav")
        self.assertTrue(loop.property("checked"))

        def click(control):
            self.assertTrue(control.isVisible())
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             control.mapToScene(QPointF(control.width() / 2, control.height() / 2)).toPoint())
            QTest.qWait(40)

        click(loop)
        self.assertEqual(controller.edits[-1], ("music-1", {"loop": False}))
        inspector.setProperty("selectedAudioId", "audio-2")
        QTest.qWait(40)
        self.assertEqual(selector.property("currentText"), "Cue.wav")
        self.assertFalse(loop.property("checked"))
        click(loop)
        click(duck)
        self.assertEqual(controller.edits[-2:], [("audio-2", {"loop": True}), ("audio-2", {"duck_with_voice": True})])
        self.assertFalse(controller.model.payload["audio_ducking_enabled"])

    def test_voice_level_uses_published_result_even_when_current_settings_miss_cache(self):
        class LevelController(QObject):
            changed = Signal()
            drafts = []
            edit_allowed = True
            volume = 90
            canEditSelectedVideo = Property(bool, lambda self: self.edit_allowed, notify=changed)
            hasSelectedVideo = Property(bool, lambda self: True, constant=True)
            isSelectedVideoQueued = Property(bool, lambda self: False, constant=True)
            isSelectedVideoProcessing = Property(bool, lambda self: False, constant=True)
            selectedVideoId = Property(str, lambda self: "video-1", constant=True)
            selectedStatus = Property(str, lambda self: "ready", constant=True)
            manualTargetTool = Property(str, lambda self: "", constant=True)
            originalVolume = Property(int, lambda self: 50, constant=True)
            enableAudioSeparation = Property(bool, lambda self: False, constant=True)
            manualEditorDocumentModel = Property("QVariantMap", lambda self: {"document": {}}, constant=True)

            @Property(int, notify=changed)
            def ttsVolume(self):
                return self.volume

            @ttsVolume.setter
            def ttsVolume(self, value):
                if self.volume != value:
                    self.volume = value
                    self.changed.emit()

            def set_editable(self, value):
                self.edit_allowed = value
                self.changed.emit()

            @Slot(str)
            def captureVideoSettingsDraft(self, video_id):
                self.drafts.append((video_id, self.volume))

            @Slot(str)
            def persistVideoSettingsFor(self, video_id):
                pass

        controller = LevelController()
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
            ManualStageInspector {
                id: stage
                objectName: "testVoiceLevelInspector"
                width: 280
                height: 500
                currentStage: 5
                property bool published: true
                toolModel: [
                    {toolId: "source"}, {toolId: "translation"}, {toolId: "subtitle"}, {toolId: "image"},
                    {toolId: "voice", hasPublishedArtifact: published, cacheHit: false}, {toolId: "audio", label: "Audio"}
                ]
            }
            StudioButton {
                id: opener
                x: 320
                text: "Audio levels"
            }
            ManualAudioQuickPopup {
                id: levels
                owner: "test-project"
                voiceLevel: AppController.ttsVolume
                hasVoice: stage.hasPublishedVoice
                voiceEditable: stage.canSetAudioLevel("voice")
                onLevelEdited: (target, value) => stage.setAudioLevel(target, value)
            }
            function openMix() { levels.openFor("mix", "", opener); }
        ''')
        inspector = window.findChild(QQuickItem, "testVoiceLevelInspector")
        voice = inspector.findChild(QQuickItem, "manualVoiceLevel")
        self.assertIsNotNone(voice)
        self.assertTrue(voice.property("adjustable"))
        self.assertEqual(voice.property("disabledHint"), "")
        window.openMix()
        QTest.qWait(60)
        popup = window.findChild(QObject, "manualAudioQuickPopup")
        quick_voice = popup.findChild(QQuickItem, "quickVoiceVolume")
        slider = quick_voice.findChild(QQuickItem, "audioLevelSlider")
        self.assertTrue(popup.property("opened"))
        self.assertTrue(slider.isVisible() and slider.isEnabled())
        slider.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Left)
        self.assertEqual(slider.property("value"), 89)
        self.assertEqual(controller.volume, 89)
        self.assertEqual(controller.drafts[-1], ("video-1", 89))
        self.assertEqual(voice.property("volume"), 89)
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(100)
        voice.findChild(QQuickItem, "audioLevelSlider").forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Left)
        self.assertEqual(controller.drafts[-1], ("video-1", 88))
        window.openMix()
        QTest.qWait(60)
        self.assertEqual(quick_voice.property("volume"), 88)
        inspector.setProperty("audioTracks", [{"track_id": "voice", "locked": True}])
        QTest.qWait(30)
        self.assertFalse(voice.property("adjustable"))
        self.assertFalse(quick_voice.property("adjustable"))
        inspector.setProperty("audioTracks", [])
        controller.set_editable(False)
        QTest.qWait(30)
        self.assertFalse(voice.property("adjustable"))
        self.assertEqual(voice.property("disabledHint"), "")
        controller.set_editable(True)
        inspector.setProperty("published", False)
        QTest.qWait(30)
        self.assertFalse(voice.property("adjustable"))
        self.assertEqual(voice.property("disabledHint"), "Chưa tạo giọng đọc")

    def test_api_settings_switch_providers_mask_secrets_and_handle_first_install(self):
        class ApiController(QObject):
            changed = Signal()
            apiKeySettingsRequested = Signal(str)
            apiKeyGuideRequested = Signal(str)
            geminiSetupRequested = Signal()
            keys = []
            social_keys = []
            checking = False
            configured = False
            verified = False
            result = ""
            submitted = None
            checked_key = None
            @Property(QObject, constant=True)
            def translationApi(self):
                return self
            geminiBusy = Property(bool, lambda self: self.checking, notify=changed)

            @Slot(str)
            def verifyGeminiApiKey(self, key_id):
                self.checked_key = ("gemini", key_id)

            @Slot(str)
            def verifyZernioApiKey(self, key_id):
                self.checked_key = ("zernio", key_id)
            geminiApiKeys = Property("QVariantList", lambda self: self.keys, notify=changed)
            zernioApiKeys = Property("QVariantList", lambda self: self.social_keys, notify=changed)
            zernioCredentialBusy = Property(bool, lambda self: self.checking, notify=changed)
            zernioCredentialResult = Property(str, lambda self: self.result, notify=changed)
            zernioApiKeyConfigured = Property(bool, lambda self: self.configured, notify=changed)
            zernioApiKeyVerified = Property(bool, lambda self: self.verified, notify=changed)
            tiktokPublishBusy = Property(bool, lambda self: False, constant=True)
            zernioAccountSyncing = Property(bool, lambda self: False, constant=True)

            @Slot(str, str, result=bool)
            def addGeminiApiKey(self, label, key):
                self.submitted = (label, key)
                self.keys = [dict(id="one", label=label, active=True)]
                self.changed.emit()
                return True

            @Slot(str, str, result=bool)
            def addZernioApiKey(self, label, key):
                self.submitted = (label, key)
                self.checking = True
                self.changed.emit()
                return True

            @Slot(result=bool)
            def openZernioApiKeys(self):
                return True

            @Slot(result=bool)
            def openZernioSignIn(self):
                return True

            @Slot(result=bool)
            def openZernioPostingDocs(self):
                return True

        controller = ApiController()
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('ApiKeysPage { objectName: "apiPage"; anchors.fill: parent }')
        page = window.findChild(QQuickItem, "apiPage")
        name = window.findChild(QQuickItem, "apiKeyNameInput")
        secret = window.findChild(QQuickItem, "apiKeySecretInput")
        save = window.findChild(QQuickItem, "saveApiKeyButton")
        status = window.findChild(QQuickItem, "credentialStatus")
        self.assertIsNone(window.findChild(QQuickItem, "credentialStatusDot"))
        self.assertFalse(save.isEnabled())
        self.assertFalse(secret.hasActiveFocus())
        echo_mode, _ = QQmlExpression(self.engine.rootContext(), secret, "Number(echoMode)").evaluate()
        self.assertEqual(echo_mode, 2)  # TextInput.Password
        self.assertIn("cục bộ", status.property("text"))
        name.setProperty("text", "Dịch")
        secret.setProperty("text", "example-gemini-key")
        QTest.qWait(30)
        save.clicked.emit()
        QTest.qWait(30)
        self.assertEqual(controller.submitted, ("Dịch", "example-gemini-key"))
        self.assertEqual(secret.property("text"), "")
        controller.apiKeySettingsRequested.emit("zernio")
        QTest.qWait(50)
        self.assertEqual(page.property("provider"), "zernio")
        self.assertTrue(name.isVisible())
        self.assertIn("Chưa có key", status.property("text"))
        name.setProperty("text", "Đăng bài")
        secret.setProperty("text", "sk_" + "a" * 64)
        QTest.qWait(30)
        save.clicked.emit()
        QTest.qWait(50)
        self.assertTrue(controller.checking)
        self.assertEqual(secret.property("text"), "")
        self.assertFalse(save.isEnabled())
        self.assertIn("Đang kiểm tra", status.property("text"))
        controller.checking = False
        controller.configured = True
        controller.social_keys = [dict(id="social", label="Đăng bài", active=True, check_result="verified"),
                                  dict(id="second", label="Dự phòng", active=False, check_result="invalid")]
        controller.verified = True
        controller.result = "verified"
        controller.changed.emit()
        QTest.qWait(50)
        self.assertFalse(status.isVisible())
        def visual_find(item, object_name):
            if item.objectName() == object_name:
                return item
            for child in item.childItems():
                found = visual_find(child, object_name)
                if found is not None:
                    return found
            return None
        dot = visual_find(window.contentItem(), "zernioKeyStatusDot_social")
        failed_dot = visual_find(window.contentItem(), "zernioKeyStatusDot_second")
        self.assertTrue(dot.isVisible())
        self.assertTrue(failed_dot.isVisible())
        success_color = dot.property("color")
        self.assertNotEqual(success_color, failed_dot.property("color"))
        visual_find(window.contentItem(), "verifyApiKeyButton_second").clicked.emit()
        self.assertEqual(controller.checked_key, ("zernio", "second"))
        self.assertLess(save.mapToScene(QPointF()).y() + save.height(), window.height())
        preview_directory = os.environ.get("HAIZFLOW_UI_PREVIEWS")
        if preview_directory:
            window.grabWindow().save(str(Path(preview_directory) / "zernio-api-settings.png"))
        # A failed replacement attempt must not inherit the old key's green state.
        page.setProperty("editingKey", True)
        controller.result = "invalid"
        controller.changed.emit()
        QTest.qWait(30)
        self.assertIn("Kiểm tra thất bại", status.property("text"))
        self.assertEqual(success_color, dot.property("color"))  # The saved key is unchanged.
        controller.checking = True
        controller.changed.emit()
        QTest.qWait(30)
        self.assertFalse(status.isVisible())
        controller.checking = False
        controller.result = "verified"
        controller.changed.emit()
        controller.apiKeyGuideRequested.emit("zernio")
        QTest.qWait(160)
        guide = window.findChild(QObject, "zernioApiGuide")
        self.assertIsNotNone(guide)
        self.assertTrue(guide.property("visible"))
        self.assertLessEqual(guide.property("height"), window.height())
        if preview_directory:
            window.grabWindow().save(str(Path(preview_directory) / "zernio-api-guide.png"))
        guide.close()
        QTest.qWait(30)
        secret.setProperty("text", "never-retain-between-providers")
        controller.apiKeySettingsRequested.emit("gemini")
        QTest.qWait(30)
        self.assertEqual(secret.property("text"), "")
        window.findChild(QQuickItem, "editApiKeyButton").clicked.emit()
        QTest.qWait(30)
        self.assertTrue(name.isVisible())
        controller.keys = [dict(id="one", label="Dịch", active=True, check_result="invalid")]
        controller.changed.emit()
        QTest.qWait(30)
        verify = visual_find(window.contentItem(), "verifyApiKeyButton_one")
        self.assertTrue(verify.isVisible() and verify.isEnabled())
        verify.clicked.emit()
        self.assertEqual(controller.checked_key, ("gemini", "one"))
        controller.checking = True
        controller.changed.emit()
        QTest.qWait(30)
        self.assertFalse(verify.isEnabled())

    def test_batch_subtitle_draft_serializes_every_appearance_field_without_editor_writes(self):
        from haizflow.schemas.video import SubtitleStyle

        source = (QML_DIR / "BatchSettingsDialog.qml").read_text(encoding="utf-8")
        properties = re.findall(r"^    property (?:string|bool|int|real|var) draft\w+:.*$", source, re.M)
        current_draft = re.search(r"    function currentDraft\(\) \{.*?\n    \}", source, re.S)
        self.assertIsNotNone(current_draft)
        window = self.create_window("\n".join(properties) + "\n" + current_draft.group() + '''
SubtitleAppearanceControls {
    id: controls; objectName: "batchAppearance"; width: 290
    style: Object.assign({}, root.draftSubtitleStyle, {font_size: root.draftSubtitleFontSize})
    onChangeRequested: function(patch) {
        root.draftSubtitleStyle = Object.assign({}, root.draftSubtitleStyle, patch);
        if (patch.font_size !== undefined) root.draftSubtitleFontSize = Number(patch.font_size);
        if (patch.outline !== undefined) root.draftSubtitleOutline = Number(patch.outline);
    }
}
function readDraft() { return currentDraft(); }
''')
        initial = SubtitleStyle().model_dump()
        window.setProperty("draftSubtitleStyle", initial)
        controls = window.findChild(QQuickItem, "batchAppearance")
        style = dict(font_family="Arial", font_size=84, text_color="#EF5350",
                     karaoke_color="#FFEF00", outline_color="#FFFFFF", outline=8,
                     bold=True, italic=True, uppercase=True, shadow=4, letter_spacing=1.5, alignment="left")
        controls.changeRequested.emit(style)
        window.setProperty("draftSubtitleManual", True)
        draft = window.readDraft().toVariant()["subtitleStyle"]
        self.assertTrue(draft.pop("manual"))
        self.assertEqual(SubtitleStyle.model_validate(draft).model_dump(), {**initial, **style, "font_family": "Bangers"})
        self.assertIn("appearance: Object.assign({}, root.draftSubtitleStyle", source)
        self.assertNotIn("AppController.applySubtitleAppearance", source)
        self.assertIn("editable: !AppController.isBatchRunning", source)

    def test_batch_settings_save_does_not_replace_overrides_without_explicit_choice(self):
        source = (QML_DIR / "BatchSettingsDialog.qml").read_text(encoding="utf-8")
        overwrite = next(line for line in source.splitlines() if "property bool overwriteOverrides:" in line)
        changes = next(line for line in source.splitlines() if "function hasDraftChanges()" in line)
        save = re.search(r"    function saveDraft\(\) \{.*?\n    \}", source, re.S)
        self.assertIsNotNone(save)
        window = self.create_window(f'''
            property string openedProjectKey: "batch-a"
            property bool replaceOverrides: false
            property bool musicExtractionPending: false
            property var settingOverrides: [{{ videoId: "vid-a" }}]
            property string baselineSettings: JSON.stringify({{ outputSpeed: 1 }})
            property real draftSpeed: 1
            property var writes: []
            function currentDraft() {{ return {{ outputSpeed: draftSpeed }}; }}
            {overwrite}
            {changes}
            {save.group().replace("AppController", "backend")}
            QtObject {{
                id: backend
                function applyBatchSettingsValues(key, settings, replace) {{
                    root.writes = root.writes.concat([replace]);
                    return true;
                }}
                function batchSettingOverrides() {{ return root.settingOverrides; }}
            }}
        ''')
        self.assertTrue(window.saveDraft())
        self.assertEqual(window.property("writes").toVariant(), [])
        window.setProperty("draftSpeed", 1.25)
        window.setProperty("musicExtractionPending", True)
        self.assertFalse(window.saveDraft())
        self.assertEqual(window.property("writes").toVariant(), [])
        window.setProperty("musicExtractionPending", False)
        self.assertTrue(window.saveDraft())
        self.assertEqual(window.property("writes").toVariant(), [False])
        window.setProperty("replaceOverrides", True)
        self.assertTrue(window.saveDraft())
        self.assertEqual(window.property("writes").toVariant(), [False, True])

    def test_timeline_mouse_selection_updates_inspector_and_clip_selection_uses_stable_id(self):
        source = (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8")
        functions = []
        for name in ("selectSubtitle", "selectEditorClip", "selectSubtitleInDialog"):
            match = re.search(r"    function " + name + r"\([^)]*\) \{.*?\n    \}", source, re.S)
            self.assertIsNotNone(match)
            functions.append(match.group().replace("AppController", "fakeController"))
        selection_handler = re.search(r"    onSelectedEditorClipChanged: \{.*?\n    \}", source, re.S)
        self.assertIsNotNone(selection_handler)
        functions.append(selection_handler.group())
        model = QQmlPropertyMap()
        model.insert("selectedTrackId", "subtitles")
        controller = QQmlPropertyMap()
        controller.insert("manualEditorDocumentModel", model)
        self.engine.rootContext().setContextProperty("AppController", controller)
        window = self.create_window('''
property var segments: [
    {segment_id: "first", text: "Đoạn đầu", start: 0, end: 2},
    {segment_id: "second", text: "Đoạn sau", start: 3, end: 5}]
property int selectedSubtitleIndex: -1
property int selectedStageIndex: 0
property int subtitleToolIndex: 2
property bool watermarkTransformActive: false
property bool subtitleTransformActive: false
property var titleRequest: null
property string selectedMainClipId: ""
readonly property var selectedEditorClip: fakeController.manualEditorDocumentModel.selectedClip
readonly property string inspectorText: selectedSubtitleIndex >= 0 ? segments[selectedSubtitleIndex].text : ""
function activatePanel(panel, side) {}
QtObject { id: stageInspector; function dismissTextEditor() {} }
QtObject { id: comparePreview; function seekTo(seconds) {} }
QtObject {
    id: fakeController
    property string editingId: ""
    property QtObject manualEditorDocumentModel: QtObject {
        property var selectedClipIds: []
        property var selectedClip: ({})
        function selectClip(id, additive) {
            selectedClipIds = [id];
            selectedClip = {track_id: "subtitles", segment_id: id.slice(9)};
        }
    }
    function beginManualSubtitleEdit(id) { editingId = id; }
}
function selectSecondClip() { root.selectEditorClip("subtitle-second"); }
function selectFirstDirectly() { fakeController.manualEditorDocumentModel.selectClip("subtitle-first", false); }
SubtitleTimeline {
    id: manualSubtitleTimeline
    anchors.fill: parent
    segments: root.segments
    selectedIndex: root.selectedSubtitleIndex
    duration: 6
    onSegmentSelected: function(index) { root.selectSubtitle(index, true); }
    onSegmentFocused: function(index) { root.selectSubtitle(index, true); }
}
''' + "\n".join(functions), extra_imports=f'import "{(QML_DIR / "TimelineViewport.js").as_uri()}" as TimelineViewport')
        for index, expected in ((1, "Đoạn sau"), (0, "Đoạn đầu"), (1, "Đoạn sau")):
            def find_visual(item, name):
                if item.objectName() == name:
                    return item
                for child in item.childItems():
                    found = find_visual(child, name)
                    if found is not None:
                        return found
                return None

            clip = find_visual(window.contentItem(), f"subtitleTimelineClip-{index}")
            self.assertIsNotNone(clip)
            point = clip.mapToScene(QPointF(clip.width() / 2, clip.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
            QTest.qWait(40)
            self.assertEqual(window.property("selectedSubtitleIndex"), index)
            self.assertEqual(window.property("inspectorText"), expected)
        window.setProperty("selectedSubtitleIndex", 0)
        window.selectSecondClip()
        self.assertEqual(window.property("selectedSubtitleIndex"), 1)
        self.assertEqual(window.property("inspectorText"), "Đoạn sau")
        window.selectFirstDirectly()
        self.assertEqual(window.property("selectedSubtitleIndex"), 0)
        self.assertEqual(window.property("inspectorText"), "Đoạn đầu")

    def test_subtitle_box_resizes_each_axis_without_font_scaling_or_mid_drag_save(self):
        window = self.create_window('''
property int commits: 0
property int previews: 0
SubtitleTransformOverlay {
    id: transform; objectName: "transform"; anchors.fill: parent
    videoRect: Qt.rect(60, 40, 800, 450)
    sampleText: "Một câu phụ đề đủ dài để kiểm tra khung"
    fontSize: 68; positionXPercent: 50; positionYPercent: 70
    referenceWidthPixels: 1920; referenceHeightPixels: 1080
    boxWidthPercent: 72; boxHeightPercent: 12
    interactive: true; editing: true
    onLayoutPreviewChanged: root.previews += 1
    onLayoutCommitted: function(font, x, y, w, h) {
        root.commits += 1;
        fontSize = font; positionXPercent = x; positionYPercent = y;
        boxWidthPercent = w; boxHeightPercent = h;
    }
}
''')
        overlay = window.findChild(QQuickItem, "transform")
        selection = window.findChild(QQuickItem, "subtitleTransformSelection")

        def visual_find(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = visual_find(child, name)
                if found is not None:
                    return found
            return None

        right = visual_find(window.contentItem(), "subtitleBoxHandle_1_0")
        self.assertIsNotNone(right)
        left_before = selection.x()
        height_before = selection.height()
        width_before = selection.width()
        start = right.mapToScene(QPointF(right.width()/2, right.height()/2)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        previous = width_before / 800 * 100
        for delta in (15, 35, 55, 80):
            QTest.mouseMove(window, start + QPointF(delta, 0).toPoint(), 35)
            self.assertGreaterEqual(overlay.property("draftBoxWidth"), previous)
            previous = overlay.property("draftBoxWidth")
            self.assertAlmostEqual(selection.x(), left_before, delta=1)
            self.assertAlmostEqual(selection.height(), height_before, delta=1)
            self.assertEqual(window.property("commits"), 0)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPointF(80, 0).toPoint())
        QTest.qWait(30)
        self.assertAlmostEqual(overlay.property("boxWidthPercent"), round((width_before + 80) / 800 * 100), delta=1)
        self.assertEqual(overlay.property("fontSize"), 68)
        self.assertEqual(window.property("commits"), 1)
        self.assertGreater(window.property("previews"), 0)
        width_before = selection.width()
        top_before = selection.y()
        height_before = selection.height()
        bottom = visual_find(window.contentItem(), "subtitleBoxHandle_0_1")
        start = bottom.mapToScene(QPointF(bottom.width()/2, bottom.height()/2)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, start + QPointF(0, 36).toPoint(), 40)
        self.assertAlmostEqual(selection.y(), top_before, delta=1)
        self.assertAlmostEqual(selection.width(), width_before, delta=1)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPointF(0, 36).toPoint())
        QTest.qWait(30)
        self.assertAlmostEqual(overlay.property("boxHeightPercent"), round(12 * (height_before + 36) / height_before), delta=1)
        self.assertEqual(overlay.property("fontSize"), 68)
        self.assertEqual(window.property("commits"), 2)

    def test_music_link_reopening_does_not_display_old_import_result_as_error(self):
        window = self.create_window('''
QtObject {
    id: musicController; objectName: "musicController"
    property bool backgroundMusicImportBusy: false
    property string backgroundMusicImportStatus: "Background music imported"
    property string submittedUrl: ""
    signal backgroundMusicImportChanged()
    signal batchBackgroundMusicDraftReady(string path)
    function importBackgroundMusicFromLink(url) {
        submittedUrl = url;
        backgroundMusicImportStatus = "";
        backgroundMusicImportBusy = true;
        backgroundMusicImportChanged();
    }
    function cancelBackgroundMusicLinkImport() {
        backgroundMusicImportBusy = false;
        backgroundMusicImportStatus = "Download canceled";
        backgroundMusicImportChanged();
    }
}
BackgroundMusicLinkDialog { id: dialog; controller: musicController }
function openMusic() { dialog.open(); }
function completeMusic() {
    musicController.backgroundMusicImportStatus = "Background music imported";
    musicController.backgroundMusicImportBusy = false;
    musicController.backgroundMusicImportChanged();
}
function failMusic() {
    musicController.backgroundMusicImportStatus = "Network error";
    musicController.backgroundMusicImportBusy = false;
    musicController.backgroundMusicImportChanged();
}
''')
        dialog = window.findChild(QObject, "backgroundMusicLinkDialog")
        field = window.findChild(QObject, "backgroundMusicLinkField")
        controller = window.findChild(QObject, "musicController")
        window.openMusic()
        QTest.qWait(80)
        self.assertFalse(dialog.property("hasError"))
        self.assertEqual(field.property("text"), "")
        preview_directory = os.environ.get("HAIZFLOW_UI_PREVIEWS")
        if preview_directory:
            window.grabWindow().save(str(Path(preview_directory) / "music-link.png"))
        field.setProperty("text", "https://example.com/new-music")
        dialog.startImport()
        self.assertTrue(dialog.property("busy"))
        window.completeMusic()
        QTest.qWait(80)
        self.assertFalse(dialog.property("opened"))
        window.openMusic()
        QTest.qWait(80)
        self.assertFalse(dialog.property("hasError"))
        self.assertEqual(field.property("text"), "")
        field.setProperty("text", "https://example.com/failed-music")
        dialog.startImport()
        window.failMusic()
        QTest.qWait(80)
        self.assertTrue(dialog.property("hasError"))
        self.assertTrue(dialog.property("opened"))
        dialog.close()
        QTest.qWait(80)
        window.openMusic()
        QTest.qWait(80)
        self.assertFalse(dialog.property("hasError"))
        self.assertEqual(controller.property("submittedUrl"), "https://example.com/failed-music")

    def test_auto_preview_long_sample_capacity_and_cover_alignment_lock(self):
        import tempfile
        from datetime import timedelta
        import srt
        from PySide6.QtGui import QImage
        from haizflow.pipeline.render import SubtitleRegionLayout, _subtitle_parts_for_region
        from haizflow.desktop.subtitle_overlay_renderer import SubtitleOverlayRenderer
        from haizflow.schemas.video import SubtitleStyle

        class PreviewController(QObject):
            thumbnail = ""
            renderer = None
            targetLanguage = Property(str, lambda self: "vi", constant=True)
            subtitleSamplePhrase = Property(str, lambda self: "Một buổi sáng, chúng tôi cùng nhau đi qua con phố nhỏ để khám phá những câu chuyện thú vị. Mỗi câu chuyện lại mở ra một hành trình mới.", constant=True)
            subtitleAppearance = Property("QVariantMap", lambda self: SubtitleStyle(font_size=68).model_dump(), constant=True)
            subtitleSampleOverlayRenderer = Property(QObject, lambda self: self.renderer, constant=True)
            reviewPreviewMedia = Property("QVariantMap", lambda self: {"videoWidth": 720, "videoHeight": 1280}, constant=True)
            videoThumbnailSource = Property(str, lambda self: self.thumbnail, constant=True)
            subtitleFontFamily = Property(str, lambda self: "Bangers", constant=True)
            subtitlePreviewFontScale = Property(float, lambda self: 1000 / 1757, constant=True)
            subtitleTextColor = Property(str, lambda self: "yellow", constant=True)
            subtitleOutlineColor = Property(str, lambda self: "black", constant=True)
            subtitleBold = Property(bool, lambda self: False, constant=True)
            subtitleItalic = Property(bool, lambda self: False, constant=True)

            @Slot(str, str, result="QVariantMap")
            def subtitleFontSpecForText(self, text, language):
                from haizflow.desktop.subtitle_fonts import qt_subtitle_font
                return qt_subtitle_font(text, language)

            @Slot(str, str, str, result="QVariantMap")
            def subtitleFontSpecForStyle(self, text, language, family):
                from haizflow.desktop.subtitle_fonts import qt_subtitle_font
                return qt_subtitle_font(text, language, family)

            @Slot(str, result=str)
            def subtitleSamplePhraseForLanguage(self, language):
                return self.subtitleSamplePhrase

            @Slot(str, int, int, int, int, int, "QVariantMap", result=str)
            def subtitleSampleText(self, text, font, width, height, source_width, source_height, appearance):
                cue = srt.Subtitle(1, timedelta(0), timedelta(seconds=10), text)
                parts = _subtitle_parts_for_region(cue, SubtitleRegionLayout(
                    0, 0, source_width * width / 100, source_height * height / 100),
                    SubtitleStyle.model_validate({**appearance, "font_size": font}), fixed_font_size=True)
                return parts[0][2]

        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "preview.png")
            image = QImage(720, 1280, QImage.Format_RGB32)
            image.fill(Qt.black)
            image.save(path)
            controller = PreviewController()
            controller.renderer = SubtitleOverlayRenderer(controller)
            renderer_errors = []
            controller.renderer._ready.connect(lambda result: renderer_errors.append(result)
                if result[0] in ("error", "failed_frame") else None)
            self.addCleanup(controller.renderer.close)
            controller.thumbnail = QUrl.fromLocalFile(path).toString()
            self.engine.rootContext().setContextProperty("AppController", controller)
            window = self.create_window('''
property int commits: 0
property int lastWidth: 0
property int lastHeight: 0
property var lastAppearancePatch: ({})
SubtitlePreviewDialog {
    id: dialog; objectName: "autoDialog"
    coverEnabled: true; autoAlignToCover: true
    coverLayout: ({fontSize: 68, positionXPercent: 50, positionYPercent: 70,
        boxWidthPercent: 50, boxHeightPercent: 12})
    onAutoAlignmentEdited: function(enabled) { autoAlignToCover = enabled; }
    onSubtitleLayoutEdited: function(font, x, y, w, h) {
        root.commits += 1; root.lastWidth = w; root.lastHeight = h;
    }
    onSubtitleAppearanceEdited: function(patch) { root.lastAppearancePatch = patch; }
}
function openPreview() { dialog.openWithLayout(68, 50, 70, 35, 12); }
''')
            window.openPreview()
            QTest.qWait(180)
            dialog = window.findChild(QObject, "autoDialog")
            for redundant in ("subtitleFontFamilyField", "subtitleAppearanceFontSize",
                              "subtitleShadowField", "subtitleLetterSpacingField",
                              "subtitleUppercaseToggle"):
                self.assertIsNone(window.findChild(QObject, redundant))
            overlay = window.findChild(QQuickItem, "autoSubtitleTransformOverlay")
            self.assertTrue(dialog.property("layoutLocked"))
            self.assertTrue(overlay.property("editing"))
            check = window.findChild(QQuickItem, "subtitleAutoCoverCheck")
            point = check.mapToScene(QPointF(10, check.height()/2)).toPoint()
            bold = window.findChild(QQuickItem, "compactBoldToggle")
            self.assertTrue(window.findChild(QQuickItem, "subtitleFontButton").isEnabled())
            point_bold = bold.mapToScene(QPointF(10, bold.height()/2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point_bold)
            QTest.qWait(60)
            self.assertEqual(window.property("lastAppearancePatch").toVariant(), {"bold": True})
            self.assertTrue(check.property("checked"))
            self.assertEqual(window.property("commits"), 0)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point_bold)
            QTest.qWait(60)
            selection = window.findChild(QQuickItem, "subtitleTransformSelection")
            start = selection.mapToScene(QPointF(selection.width() * .7, selection.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, start)
            QTest.qWait(30)
            self.assertTrue(check.property("checked"))
            self.assertEqual(window.property("commits"), 0)
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(window, start + QPointF(35, -35).toPoint(), 40)
            self.assertEqual(window.property("commits"), 0)
            self.assertTrue(check.property("checked"))
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPointF(35, -35).toPoint())
            QTest.qWait(60)
            self.assertFalse(dialog.property("layoutLocked"))
            self.assertFalse(check.property("checked"))
            self.assertEqual(window.property("commits"), 1)
            self.assertGreater(dialog.property("draftPositionX"), 50)
            self.assertLess(dialog.property("draftPositionY"), 70)
            self.assertTrue(overlay.property("editing"))

            bold = window.findChild(QQuickItem, "compactBoldToggle")
            point_bold = bold.mapToScene(QPointF(10, bold.height()/2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point_bold)
            QTest.qWait(60)
            self.assertTrue(dialog.property("draftAppearance").toVariant()["bold"])
            self.assertEqual(window.property("lastAppearancePatch").toVariant(), {"bold": True})
            strip = window.findChild(QQuickItem, "subtitleTextColorStrip")
            def visual_items(item):
                yield item
                for child in item.childItems():
                    yield from visual_items(child)
            red = next(item for item in visual_items(strip)
                       if item.property("modelData") == "#EF5350")
            point_red = red.mapToScene(QPointF(red.width()/2, red.height()/2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point_red)
            QTest.qWait(60)
            self.assertEqual(dialog.property("draftAppearance").toVariant()["text_color"], "#EF5350")

            def find_visual(item, name):
                if item.objectName() == name:
                    return item
                for child in item.childItems():
                    found = find_visual(child, name)
                    if found is not None:
                        return found
                return None

            selection = window.findChild(QQuickItem, "subtitleTransformSelection")
            handle = find_visual(window.contentItem(), "subtitleBoxHandle_1_0")
            self.assertIsNotNone(handle)
            self.assertAlmostEqual(handle.x() + handle.width()/2, selection.width(), delta=.1)
            words_before = len(overlay.property("sampleText").split())
            handle = find_visual(window.contentItem(), "subtitleBoxHandle_-1_0")
            self.assertIsNotNone(handle)
            start = handle.mapToScene(QPointF(handle.width()/2, handle.height()/2)).toPoint()
            wider = start - QPointF(overlay.property("videoRect").width() * .45, 0).toPoint()
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(window, wider, 150)
            self.assertEqual(window.property("commits"), 1)
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, wider)
            QTest.qWait(160)
            self.assertGreater(len(overlay.property("sampleText").split()), words_before,
                               (overlay.property("boxWidthPercent"), overlay.property("boxHeightPercent"),
                                overlay.property("videoRect"), window.property("commits")))
            self.assertEqual(dialog.property("draftFontSize"), 68)
            self.assertEqual(dialog.property("draftBoxWidth"), window.property("lastWidth"))
            self.assertNotIn("\n", overlay.property("sampleText"))
            bottom = find_visual(window.contentItem(), "subtitleBoxHandle_0_1")
            start = bottom.mapToScene(QPointF(bottom.width()/2, bottom.height()/2)).toPoint()
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(window, start + QPointF(0, 75).toPoint(), 150)
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPointF(0, 75).toPoint())
            QTest.qWait(160)
            self.assertIn("\n", overlay.property("sampleText"))
            self.assertEqual(dialog.property("draftBoxHeight"), window.property("lastHeight"))
            self.assertEqual(dialog.property("draftFontSize"), 68)
            # The auto sample shows one moment on the shared sequential clock,
            # never the same percentage on every row after increasing height.
            for _attempt in range(40):
                sample_frame = overlay.property("sprite").toVariant()
                if sample_frame.get("lineCount", 0) > 1:
                    break
                time.sleep(.025)  # Release the GIL for the Python raster worker.
                QTest.qWait(25)
            self.assertGreater(sample_frame.get("lineCount", 0), 1,
                f"frame={controller.renderer.frame}; events={controller.renderer._events}; "
                f"pending={controller.renderer._pending}; errors={renderer_errors}")
            lines = sample_frame["karaokeLines"]
            elapsed_cs = sum(line["durationCs"] for line in lines) * .45
            self.assertGreater(lines[0]["progress"], 0)
            for index, line in enumerate(lines):
                expected = max(0, min(1, (elapsed_cs - line["startCs"]) / line["durationCs"]))
                self.assertAlmostEqual(line["progress"], expected)
                if index and line["progress"] > 0:
                    self.assertEqual(lines[index - 1]["progress"], 1)
            preview_directory = os.environ.get("HAIZFLOW_UI_PREVIEWS")
            if preview_directory:
                window.grabWindow().save(str(Path(preview_directory) / "auto-subtitle.png"))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
            QTest.qWait(80)
            self.assertTrue(dialog.property("layoutLocked"))
            self.assertTrue(overlay.property("editing"))
            self.assertTrue(bold.isEnabled())
            from PySide6.QtMultimedia import QMediaPlayer
            from haizflow.utils.ffmpeg import _binary
            video_directory = tempfile.TemporaryDirectory()
            self.addCleanup(video_directory.cleanup)
            sample_video = Path(video_directory.name) / "sample.mp4"
            subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=180x320:rate=15:duration=3", "-c:v", "libx264",
                            str(sample_video)], check=True, capture_output=True, timeout=15)
            dialog.setProperty("previewVideoSource", QUrl.fromLocalFile(str(sample_video)))
            player = window.findChild(QQuickItem, "autoSubtitlePreviewPlayer")
            media = player.findChild(QMediaPlayer, "sourcePreviewMediaPlayer")
            transport = player.findChild(QObject, "sourcePreviewTransport")
            for _ in range(30):
                if player.property("inlineFrameReady") and not player.property("priming"):
                    break
                QTest.qWait(50)
            self.assertTrue(player.property("inlineFrameReady"))
            self.assertEqual(media.position(), 0)
            self.assertTrue(transport.property("showSeekSteps") and transport.property("showSpeed")
                            and transport.property("showZoom") and transport.property("showFullscreen"))
            play = transport.findChild(QQuickItem, "previewPlayButton")
            play_point = play.mapToScene(QPointF(play.width() / 2, play.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, play_point)
            for _ in range(20):
                if media.position() >= 150:
                    break
                QTest.qWait(50)
            self.assertTrue(player.property("playing"))
            self.assertGreaterEqual(media.position(), 150)
            self.assertTrue(overlay.isVisible())
            self.assertFalse(overlay.property("editing"))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, play_point)
            QTest.qWait(80)
            self.assertFalse(player.property("playing"))
            self.assertTrue(overlay.property("editing"))
            dialog.close()
            QTest.qWait(80)
            self.assertEqual(controller.renderer.frame, {})

    def test_watermark_blur_commits_vietnamese_edits_once_and_repeats(self):
        from haizflow.desktop.input_method_commit_filter import InputMethodCommitFilter

        window = self.create_window('''
property int commits: 0
property string savedText: ""
AutoSaveTextField {
    objectName: "watermarkAutoSave"; x: 40; y: 40; width: 360
    onValueCommitted: function(value) { root.savedText = value; root.commits += 1; }
}
''')
        field = window.findChild(QQuickItem, "watermarkAutoSave")
        event_filter = InputMethodCommitFilter(self.app)
        self.app.installEventFilter(event_filter)
        try:
            for index, text in enumerate(("Nội dung tiếng Việt", "Dòng chữ đã sửa"), 1):
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPointF(80, 60).toPoint())
                field.selectAll()
                event = QInputMethodEvent()
                event.setCommitString(text)
                self.app.sendEvent(field, event)
                self.assertEqual(window.property("commits"), index - 1)
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPointF(800, 600).toPoint())
                QTest.qWait(20)
                self.assertEqual(window.property("savedText"), text)
                self.assertEqual(window.property("commits"), index)
                self.assertFalse(field.property("activeFocus"))
            field.setProperty("text", "Loaded from another project")
            QTest.qWait(20)
            self.assertEqual(window.property("commits"), 2)
        finally:
            self.app.removeEventFilter(event_filter)

    def test_multiline_karaoke_masks_advance_sequentially_without_recreating_delegates(self):
        import tempfile

        from haizflow.desktop.subtitle_overlay_renderer import SubtitleOverlayRenderer, export_events, rasterize

        with tempfile.TemporaryDirectory() as directory:
            layout = dict(outputWidth=720, outputHeight=1280, layoutWidth=320, layoutHeight=270,
                          fontSize=60, outline=3, positionXPercent=50, positionYPercent=65,
                          fontFamily="Bangers", shadow=0)
            header, events = export_events([dict(start=0, end=9,
                text="Những người bạn đang trò chuyện trong căn phòng vào buổi tối")],
                layout, True, Path(directory))
            event = next(event for event in events if event["body"].count(r"\N") == 2)
            frame = rasterize(header, event["body"], layout, Path(directory))
            window = self.create_window('''
SubtitleTransformOverlay {
    objectName: "transform"; anchors.fill: parent
    videoRect: Qt.rect(320, 40, 360, 640)
    fontSize: 60; positionXPercent: 50; positionYPercent: 65
    referenceWidthPixels: 720; referenceHeightPixels: 1280
}
''')
            overlay = window.findChild(QQuickItem, "transform")

            def visual_find(item, name):
                if item.objectName() == name:
                    return item
                for child in item.childItems():
                    found = visual_find(child, name)
                    if found is not None:
                        return found
                return None

            renderer = SubtitleOverlayRenderer()
            try:
                renderer._events = [event]
                renderer._cache[(0, event["body"])] = frame
                delegates = None
                for active_index in (0, 1, 2, 0):  # Includes seeking backwards.
                    clock = frame["karaokeLines"][active_index]
                    renderer.seek(event["start"] + (clock["startCs"] + clock["durationCs"] / 2) / 100)
                    overlay.setProperty("sprite", renderer.frame)
                    QTest.qWait(30)
                    masks = [visual_find(window.contentItem(), f"subtitleKaraokeLine{i}") for i in range(3)]
                    self.assertTrue(all(mask is not None for mask in masks))
                    if delegates is not None:
                        self.assertEqual(masks, delegates)
                    delegates = masks
                    for _attempt in range(40):
                        ready = all(QQmlExpression(self.engine.rootContext(), child,
                            "Number(status)").evaluate()[0] == 1
                            for mask in masks for child in mask.childItems())
                        if ready:
                            break
                        time.sleep(.025)
                        QTest.qWait(25)
                    self.assertTrue(ready, "Karaoke image did not finish loading")
                    for index, mask in enumerate(masks):
                        expected_progress = 1 if index < active_index else .5 if index == active_index else 0
                        self.assertAlmostEqual(mask.width(),
                            frame["karaokeLines"][index]["width"] / 2 * expected_progress, delta=.01)
                        if index:
                            self.assertGreaterEqual(mask.y(), masks[index - 1].y() + masks[index - 1].height())
                    screenshot = window.grabWindow()
                    if os.environ.get("HAIZFLOW_KARAOKE_PREVIEW"):
                        screenshot.save(os.environ["HAIZFLOW_KARAOKE_PREVIEW"])
                    self.assertFalse(screenshot.isNull())
                    scale_x = screenshot.width() / window.width()
                    scale_y = screenshot.height() / window.height()
                    for index, mask in enumerate(masks):
                        position = mask.mapToScene(QPointF())
                        line = frame["karaokeLines"][index]
                        yellow = 0
                        for y in range(round(position.y() * scale_y),
                                       round((position.y() + line["height"] / 2) * scale_y)):
                            for x in range(round(position.x() * scale_x),
                                           round((position.x() + line["width"] / 2) * scale_x)):
                                color = screenshot.pixelColor(x, y)
                                yellow += color.red() > 150 and color.green() > 140 and color.blue() < 80
                        if index > active_index:
                            self.assertEqual(yellow, 0)
                        else:
                            self.assertGreater(yellow, 10,
                                f"row={index}; active={active_index}; position={position}; size={screenshot.size()}")
            finally:
                renderer.close()

    def test_selection_hugs_real_caption_pixels_and_horizontal_drag_changes_capacity(self):
        import json
        import tempfile

        from haizflow.desktop.subtitle_overlay_renderer import export_events, rasterize

        with tempfile.TemporaryDirectory() as directory:
            layout = dict(outputWidth=720, outputHeight=1280, layoutWidth=640, layoutHeight=205,
                          fontSize=112, outline=10, positionXPercent=50, positionYPercent=79,
                          fontFamily="Bangers")
            header, events = export_events([dict(start=0, end=3, text="Một câu ngắn")],
                                          layout, True, Path(directory))
            frame = rasterize(header, events[0]["body"], layout, Path(directory))
            window = self.create_window('''
property int commits: 0
SubtitleTransformOverlay {
    objectName: "transform"; anchors.fill: parent
    videoRect: Qt.rect(320, 40, 360, 640)
    fontSize: 112; positionXPercent: 50; positionYPercent: 79
    referenceWidthPixels: 720; referenceHeightPixels: 1280
    boxWidthPercent: 89; boxHeightPercent: 16
    interactive: true; editing: true
    onLayoutCommitted: function(font, x, y, w, h) {
        root.commits += 1;
        fontSize = font; positionXPercent = x; positionYPercent = y;
        boxWidthPercent = w; boxHeightPercent = h;
    }
}
''')
            overlay = window.findChild(QQuickItem, "transform")
            overlay.setProperty("sprite", frame)
            QTest.qWait(60)
            selection = window.findChild(QQuickItem, "subtitleTransformSelection")
            self.assertAlmostEqual(selection.width(), frame["width"] / 2 + 6, delta=0.1)
            self.assertAlmostEqual(selection.height(), frame["height"] / 2 + 6, delta=0.1)
            self.assertAlmostEqual(selection.x(), frame["x"] / 2 - 3, delta=0.1)
            self.assertAlmostEqual(selection.y(), frame["y"] / 2 - 3, delta=0.1)
            self.assertLess(selection.width(), 360 * 0.89)
            window.setProperty("visible", True)
            preview_path = os.environ.get("HAIZFLOW_CROP_PREVIEW")
            if preview_path:
                window.grabWindow().save(preview_path)

            def visual_find(item, name):
                if item.objectName() == name:
                    return item
                for child in item.childItems():
                    found = visual_find(child, name)
                    if found is not None:
                        return found
                return None

            handle = visual_find(window.contentItem(), "subtitleBoxHandle_1_0")
            initial_width = selection.width()
            start = handle.mapToScene(QPointF(handle.width() / 2, handle.height() / 2)).toPoint()
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
            for delta in (-15, -30, -50):
                QTest.mouseMove(window, start + QPointF(delta, 0).toPoint(), 40)
                self.assertAlmostEqual(selection.width(), initial_width + delta, delta=1)
                self.assertEqual(overlay.property("draftFontSize"), 112)
                self.assertEqual(window.property("commits"), 0)
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPointF(-50, 0).toPoint())
            QTest.qWait(30)
            self.assertLess(overlay.property("boxWidthPercent"), 89)
            self.assertEqual(overlay.property("fontSize"), 112)
            self.assertEqual(window.property("commits"), 1)
            self.assertFalse(overlay.property("boxResizeActive"))
            # A real renderer update may change bounds; the resting frame must
            # still fit those bounds, never grow back to the capacity region.
            frame = dict(frame, width=frame["width"] * 0.6)
            overlay.setProperty("sprite", json.loads(json.dumps(frame)))
            QTest.qWait(30)
            self.assertAlmostEqual(selection.width(), frame["width"] / 2 + 6, delta=0.1)


def test_subtitle_editing_in_isolated_qt_process():
    completed = subprocess.run([sys.executable, str(Path(__file__).resolve())],
                               capture_output=True, text=True, timeout=45)
    assert completed.returncode == 0, completed.stdout + completed.stderr


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
