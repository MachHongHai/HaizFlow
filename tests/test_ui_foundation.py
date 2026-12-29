import os
import re
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from haizflow.desktop.models import ProjectBrowserProxyModel, ProjectListModel


ROOT = Path(__file__).resolve().parents[1]
QML_DIR = ROOT / "src" / "haizflow" / "desktop" / "qml"


class UiFoundationTests(unittest.TestCase):
    @staticmethod
    def _contrast_ratio(first: str, second: str) -> float:
        def luminance(value: str) -> float:
            channels = [int(value[index : index + 2], 16) / 255 for index in (1, 3, 5)]
            linear = [
                channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4 for channel in channels
            ]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        high, low = sorted((luminance(first), luminance(second)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    def test_english_catalog_is_complete_and_loads_at_runtime(self):
        translation_dir = ROOT / "src" / "haizflow" / "desktop" / "translations"
        catalog_source = translation_dir / "haizflow_en.ts"
        catalog_binary = translation_dir / "haizflow_en.qm"
        tree = ET.parse(catalog_source)
        unfinished = tree.findall(".//translation[@type='unfinished']")
        self.assertEqual(unfinished, [])
        self.assertTrue(catalog_binary.is_file())

        script = f"""
from PySide6.QtCore import QCoreApplication, QTranslator
app = QCoreApplication([])
translator = QTranslator(app)
assert translator.load(r'{catalog_binary}')
assert app.installTranslator(translator)
assert QCoreApplication.translate('HomePage', 'Trang chủ') == 'Home'
assert QCoreApplication.translate('ProjectSetupDialog', 'Tạo dự án') == 'Create project'
assert QCoreApplication.translate('DownloadDestinationRow', 'Lưu vào') == 'Save to'
assert QCoreApplication.translate('AppUpdatePopup', 'Thông tin chi tiết xem tại:') == 'More information:'
assert QCoreApplication.translate('AppUpdatePopup', 'Có phiên bản mới.') == 'A new version is available.'
assert QCoreApplication.translate('ManualWorkspace', 'Che phụ đề') == 'Hide source subtitles'
assert QCoreApplication.translate('ManualStageInspector', 'Che phụ đề') == 'Hide source subtitles'
assert QCoreApplication.translate('SubtitleTimeline', 'Che phụ đề') == 'Subtitle masking'
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_editor_empty_state_inputs_and_gemini_setup_flow(self):
        workspace = (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8")
        settings = (QML_DIR / "SettingsWorkspace.qml").read_text(encoding="utf-8")
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        voice = (QML_DIR / "VoiceCloneDialog.qml").read_text(encoding="utf-8")
        inspector = (QML_DIR / "ManualStageInspector.qml").read_text(encoding="utf-8")
        self.assertIn('editorTracks: root.hasSource ? root.timelineEditorTracks : []', workspace)
        self.assertIn('editorClips: root.hasSource ? root.timelineEditorClips : []', workspace)
        self.assertIn('objectName: "manualEmptyTimeline"', workspace)
        self.assertIn('showTimelineToolbar: root.hasSource', workspace)
        self.assertIn('root.timelineEditorClips.some(clip => clip.track_id === "music")', workspace)
        self.assertIn("? root.timelineEditorClips : []", workspace)
        self.assertIn("(editorModel.clips || []).filter", workspace)
        self.assertIn("SettingsPageLoader {", settings)
        self.assertIn("asynchronous: true", (QML_DIR / "SettingsPageLoader.qml").read_text(encoding="utf-8"))
        self.assertNotIn("geminiSetupDialog.open()", main)
        self.assertNotIn("function onResourcePacksRequested", main)
        self.assertNotIn("onAboutToHide: acceptReference()", voice)
        self.assertIn("controller.applyVoiceCloneReference(openedVideoId, preferredProvider)", voice)
        self.assertIn("if (root.acceptReference())", voice)
        self.assertIn("referenceAccepted(samplePath)", voice)
        self.assertIn('property string screen: "record"', voice)
        self.assertEqual(voice.count('objectName: "voiceCloneRecordButton"'), 1)
        self.assertIn('objectName: "voiceClonePlaybackButton"', voice)
        self.assertIn("selectCloneReference()", inspector)
        for control in ("AppTextField.qml", "AppTextArea.qml"):
            source = (QML_DIR / control).read_text(encoding="utf-8")
            self.assertIn("focusPolicy: Qt.StrongFocus", source)

    def test_ui_gallery_creates_offscreen(self):
        script = f"""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
engine = QQmlEngine()
engine.addImportPath(r'{QML_DIR}')
component = QQmlComponent(engine, QUrl.fromLocalFile(r'{QML_DIR / "UiGallery.qml"}'))
assert component.isReady(), '\\n'.join(error.toString() for error in component.errors())
for width, height in ((1120, 720), (1440, 900), (1920, 1080), (2560, 1440)):
    gallery = component.create()
    assert gallery is not None, '\\n'.join(error.toString() for error in component.errors())
    gallery.setProperty('width', width)
    gallery.setProperty('height', height)
    app.processEvents()
    assert gallery.property('width') == width
    assert gallery.property('height') == height
    gallery.deleteLater()
    app.processEvents()
"""
        environment = os.environ.copy()
        environment["QT_QPA_PLATFORM"] = "offscreen"
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_auto_visual_editors_compile_and_share_manual_overlays(self):
        watermark = (QML_DIR / "AutoWatermarkPreviewDialog.qml").read_text(encoding="utf-8")
        subtitle = (QML_DIR / "SubtitlePreviewDialog.qml").read_text(encoding="utf-8")
        home = (QML_DIR / "HomePage.qml").read_text(encoding="utf-8")
        manual_workspace = (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8")
        manual_audio = (QML_DIR / "ManualAudioToolPanel.qml").read_text(encoding="utf-8")
        self.assertIn("WatermarkTransformOverlay {", watermark)
        self.assertIn("SubtitleTransformOverlay {", subtitle)
        self.assertNotIn("AppSlider {", subtitle)
        self.assertIn("selectedClipIds.indexOf(clipId) < 0", manual_workspace)
        self.assertNotIn('text: qsTr("Dự án")\n                variant: "ghost"', home)
        self.assertIn('label: qsTr("Tự giảm tiếng khi có lời")', manual_audio)
        self.assertIn('objectName: "manualAudioClipPicker"', manual_audio)
        self.assertNotIn('label: qsTr("Vào / ra")', manual_audio)

        script = f"""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
engine = QQmlEngine()
engine.addImportPath(r'{QML_DIR}')
for name in ('AutoWatermarkPreviewDialog.qml', 'SubtitlePreviewDialog.qml',
             'DubbingSetupPanel.qml'):
    component = QQmlComponent(engine, QUrl.fromLocalFile(r'{QML_DIR}' + '/' + name))
    assert component.isReady(), name + ': ' + '\\n'.join(error.toString() for error in component.errors())
"""
        environment = os.environ.copy()
        environment["QT_QPA_PLATFORM"] = "offscreen"
        result = subprocess.run(
            [sys.executable, "-c", script], cwd=ROOT, env=environment,
            capture_output=True, text=True, timeout=20, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_home_reuses_the_complete_project_browser_without_old_panels(self):
        home = (QML_DIR / "HomePage.qml").read_text(encoding="utf-8")
        self.assertIn("ProjectsHubPage {", home)
        self.assertIn('pageTitle: qsTr("Trang chủ")', home)
        self.assertNotIn("RecentProjectRow", home)
        hub = (QML_DIR / "ProjectsHubPage.qml").read_text(encoding="utf-8")
        self.assertIn('qsTr("Dự án mới")', hub)
        self.assertIn("color: Theme.surfaceElevated", hub)
        self.assertIn("border.color: Theme.outlineStrong", hub)
        self.assertNotIn("id: statusFilter", hub)
        for component in ("HomeHero {", "HomeCreatorPanel {", "HomeActionButton {", "TutorialPlaceholder {"):
            self.assertNotIn(component, home)

    def test_settings_has_mcp_section_and_named_api_keys(self):
        workspace = (QML_DIR / "SettingsWorkspace.qml").read_text(encoding="utf-8")
        api_page = (QML_DIR / "ApiKeysPage.qml").read_text(encoding="utf-8")
        api_form = (QML_DIR / "ApiKeyEntryForm.qml").read_text(encoding="utf-8")
        api_row = (QML_DIR / "ApiKeyListRow.qml").read_text(encoding="utf-8")
        menu = (QML_DIR / "AppMenuBar.qml").read_text(encoding="utf-8")
        for section in ("Chung", "API Key", "Gói tài nguyên", "MCP"):
            self.assertIn(f'qsTr("{section}")', workspace)
        self.assertIn("ApiKeysPage {", workspace)
        self.assertIn("AppController.geminiApiKeys", api_page)
        self.assertIn("AppController.addGeminiApiKey", api_form)
        self.assertIn("AppController.selectGeminiApiKey", api_row)
        self.assertIn("AppController.removeGeminiApiKey", api_page)
        self.assertIn("AppController.addZernioApiKey", api_form)
        self.assertIn("AppController.zernioApiKeys", api_page)
        self.assertIn("AppController.selectZernioApiKey", api_row)
        self.assertIn("AppController.removeZernioApiKey", api_page)
        self.assertIn("AppController.verifyZernioApiKey", api_row)
        self.assertNotIn("checkAllZernioKeysButton", api_page)
        self.assertNotIn("forceActiveFocus", api_page)
        self.assertNotIn("InlineBanner", api_page)
        self.assertIn("NavigationTabs {", workspace)
        self.assertIn("NavigationTabs {", api_page)
        self.assertIn("root.apiKeysRequested()", menu)

    def test_ui_gallery_renders_at_supported_dpi_scales(self):
        script = f"""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
app = QGuiApplication([])
view = QQuickView()
view.engine().addImportPath(r'{QML_DIR}')
view.setResizeMode(QQuickView.SizeRootObjectToView)
view.setSource(QUrl.fromLocalFile(r'{QML_DIR / "UiGallery.qml"}'))
assert view.status() == QQuickView.Ready, '\\n'.join(error.toString() for error in view.errors())
for width, height in ((1120, 720), (1440, 900), (1920, 1080), (2560, 1440)):
    view.resize(width, height)
    view.show()
    for _ in range(4):
        app.processEvents()
    image = view.grabWindow()
    assert not image.isNull()
    assert image.width() >= width and image.height() >= height
view.close()
"""
        for scale in ("1", "1.25", "1.5", "1.75"):
            environment = os.environ.copy()
            environment["QT_QPA_PLATFORM"] = "offscreen"
            environment["QT_SCALE_FACTOR"] = scale
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            self.assertEqual(result.returncode, 0, f"DPI {scale}: {result.stdout}{result.stderr}")

    def test_warm_graphite_text_and_focus_contrast(self):
        theme = (QML_DIR / "Theme.qml").read_text(encoding="utf-8")
        colors = dict(re.findall(r"readonly property color (\w+): \"(#[0-9A-Fa-f]{6})\"", theme))
        for foreground, background, minimum in (
            ("text", "window", 4.5),
            ("text", "surface", 4.5),
            ("textMuted", "surface", 4.5),
            ("textOnAccent", "interactive", 4.5),
            ("focus", "window", 3.0),
        ):
            self.assertGreaterEqual(
                self._contrast_ratio(colors[foreground], colors[background]),
                minimum,
                f"{foreground} on {background}",
            )

    def test_project_browser_filters_and_sorts_without_copying_rows(self):
        source = ProjectListModel()
        browser = ProjectBrowserProxyModel(source)
        source.set_projects(
            [
                {
                    "key": "auto",
                    "project_name": "Zulu",
                    "project_type": "single",
                    "video_count": 1,
                    "status": "done",
                    "progress": 100,
                    "thumbnail_source": "",
                    "activity_at": "2026-08-01T00:00:00Z",
                },
                {
                    "key": "manual",
                    "project_name": "Alpha",
                    "project_type": "manual",
                    "video_count": 1,
                    "status": "processing",
                    "progress": 40,
                    "thumbnail_source": "",
                    "activity_at": "2026-08-27T00:00:00Z",
                },
                {
                    "key": "downloads",
                    "project_name": "Downloaded clips",
                    "project_type": "download",
                    "video_count": 3,
                    "status": "ready",
                    "progress": 0,
                    "thumbnail_source": "",
                    "activity_at": "2026-08-20T00:00:00Z",
                },
                {
                    "key": "publishing",
                    "project_name": "Publishing queue",
                    "project_type": "publish",
                    "video_count": 2,
                    "status": "ready",
                    "progress": 0,
                    "thumbnail_source": "",
                    "activity_at": "2026-08-19T00:00:00Z",
                },
            ]
        )
        self.assertEqual(browser.rowCount(), 4)
        self.assertEqual(browser.project_at(0)["project_name"], "Alpha")
        browser.typeFilter = "single"
        self.assertEqual(browser.rowCount(), 1)
        self.assertEqual(browser.project_at(0)["project_name"], "Zulu")
        browser.typeFilter = "all"
        browser.query = "alp"
        self.assertEqual(browser.rowCount(), 1)
        self.assertEqual(browser.project_at(0)["key"], "manual")
        browser.query = ""
        browser.typeFilter = "download"
        self.assertEqual(browser.rowCount(), 1)
        self.assertEqual(browser.project_at(0)["key"], "downloads")
        browser.typeFilter = "publish"
        self.assertEqual(browser.rowCount(), 1)
        self.assertEqual(browser.project_at(0)["key"], "publishing")

    def test_bundled_fluent_icons_use_the_warm_graphite_palette(self):
        icon_dir = QML_DIR / "icons"
        icons = list(icon_dir.glob("*.svg"))
        self.assertGreater(len(icons), 0)
        for icon in icons:
            source = icon.read_text(encoding="utf-8")
            self.assertNotIn("#7CC6DF", source, icon.name)
            self.assertNotIn("#A8B3C1", source, icon.name)
            expected = "#C4915E" if icon.stem.endswith("-accent") else "#B8B1A6"
            self.assertIn(expected, source, icon.name)

    def test_user_dialogs_share_the_studio_shell(self):
        migrated_dialogs = (
            "AudioMixDialog.qml",
            "BatchAudioMixDialog.qml",
            "DownloadProjectSourceDialog.qml",
            "SocialProjectSourceDialog.qml",
            "SocialDefaultsDialog.qml",
            "SocialPublishConfirmDialog.qml",
            "UrlImportDialog.qml",
            "ZernioApiKeyDialog.qml",
            "ZernioConnectionDialog.qml",
            "ZernioGuideDialog.qml",
            "ZernioPostOptionsDialog.qml",
        )
        for filename in migrated_dialogs:
            source = (QML_DIR / filename).read_text(encoding="utf-8")
            self.assertIn("AppDialog {", source, filename)
            self.assertNotIn("\nDialog {", source, filename)

        dialog_shell = (QML_DIR / "AppDialog.qml").read_text(encoding="utf-8")
        self.assertIn("readonly property int footerHeight", dialog_shell)
        self.assertIn("Layout.preferredHeight: root.footerHeight", dialog_shell)
        self.assertIn('objectName: "appDialogBackground"', dialog_shell)
        self.assertIn('objectName: "appDialogFooter"', dialog_shell)

        progress = (QML_DIR / "AppProgressBar.qml").read_text(encoding="utf-8")
        self.assertNotIn('tone === "blue"', progress)
        self.assertNotIn('tone === "violet"', progress)

    def test_user_actions_use_the_shared_studio_button(self):
        allowed_base_button_files = {"AppButton.qml", "StudioButton.qml", "UiGallery.qml"}
        legacy_uses = []
        for source_file in QML_DIR.glob("*.qml"):
            if source_file.name in allowed_base_button_files:
                continue
            if "AppButton {" in source_file.read_text(encoding="utf-8"):
                legacy_uses.append(source_file.name)
        self.assertEqual(legacy_uses, [])

    def test_app_dialog_footer_stays_inside_its_background(self):
        script = f"""
from PySide6.QtCore import QObject, QPointF, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
app = QGuiApplication([])
engine = QQmlEngine()
engine.addImportPath(r'{QML_DIR}')
component = QQmlComponent(engine)
component.setData(b'''import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 900; height: 700; visible: true
    AppDialog {{
        objectName: "testDialog"
        title: "Dialog"
        Text {{ text: "Body"; Layout.fillWidth: true }}
        footerActions: [
            StudioButton {{ text: "Cancel"; variant: "ghost" }},
            StudioButton {{ objectName: "acceptButton"; text: "Accept"; variant: "primary" }}
        ]
        Component.onCompleted: open()
    }}
}}''', QUrl())
assert component.isReady(), '\\n'.join(error.toString() for error in component.errors())
window = component.create()
assert window is not None, '\\n'.join(error.toString() for error in component.errors())
for _ in range(8):
    app.processEvents()
dialog = window.findChild(QObject, "testDialog")
background = window.findChild(QQuickItem, "appDialogBackground")
footer = window.findChild(QQuickItem, "appDialogFooter")
button = window.findChild(QQuickItem, "acceptButton")
dialog_bottom = float(dialog.property("y")) + float(dialog.property("height"))
assert abs(float(background.property("height")) - float(dialog.property("height"))) <= 0.5
assert footer.mapToScene(QPointF(0, float(footer.property("height")))).y() <= dialog_bottom + 0.5
assert button.mapToScene(QPointF(0, float(button.property("height")))).y() <= dialog_bottom + 0.5
window.close()
"""
        environment = os.environ.copy()
        environment["QT_QPA_PLATFORM"] = "offscreen"
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_static_qml_copy_uses_the_qt_catalog(self):
        legacy_calls = []
        for source_file in QML_DIR.glob("*.qml"):
            source = source_file.read_text(encoding="utf-8")
            if "I18n.t(" in source:
                legacy_calls.append(source_file.name)
        self.assertEqual(legacy_calls, [])

        runtime_text = (QML_DIR / "I18n.qml").read_text(encoding="utf-8")
        self.assertNotIn("function t(", runtime_text)
        self.assertIn("fixedVietnamese", runtime_text)
        self.assertLess(len(runtime_text.splitlines()), 400)

    def test_heavy_dialogs_are_created_on_demand(self):
        expected_loaders = {
            "Main.qml": 5,
            "DubbingSetupPanel.qml": 5,
            "ManualStageInspector.qml": 3,
            "BatchSettingsDialog.qml": 4,
            "SocialPublishPage.qml": 5,
        }
        for filename, minimum_count in expected_loaders.items():
            source = (QML_DIR / filename).read_text(encoding="utf-8")
            self.assertGreaterEqual(source.count("LazyDialogLoader {"), minimum_count, filename)
            self.assertIn(".invoke(", source, filename)

        loader = (QML_DIR / "LazyDialogLoader.qml").read_text(encoding="utf-8")
        self.assertIn("status !== Loader.Ready", loader)
        self.assertIn("active = false", loader)

    def test_manual_editor_keeps_subtitle_editing_out_of_the_visual_tool(self):
        inspector = (QML_DIR / "ManualStageInspector.qml").read_text(encoding="utf-8")
        visual_tool = (QML_DIR / "ManualImageToolPanel.qml").read_text(encoding="utf-8")
        labels = (QML_DIR / "OcrLayerLabels.js").read_text(encoding="utf-8")
        cover_picker = (QML_DIR / "SubtitleCoverPicker.qml").read_text(encoding="utf-8")
        self.assertIn("OcrLayerList {", visual_tool)
        self.assertIn("ManualMaskMenu {", visual_tool)
        self.assertIn('qsTr("Thêm vùng phụ đề")', visual_tool)
        self.assertNotIn("setOcrLayerRange", visual_tool)
        self.assertNotIn("id: subtitleTextEditor", visual_tool)
        for mode, text in (("blur", "Làm mờ"), ("patch", "Vá nền"), ("keep", "Giữ nguyên")):
            self.assertIn(f'mode: "{mode}"', cover_picker)
            self.assertIn(f'qsTr("{text}")', labels)
        self.assertIn("SubtitleCoverPicker {", visual_tool)
        self.assertIn("setManualSubtitleTreatment", visual_tool)
        self.assertIn("readonly property string draftTreatment:", visual_tool)
        activated_body = visual_tool[visual_tool.index("onModeSelected:"):]
        self.assertIn("ocrModeDraftRequested", activated_body)
        self.assertNotIn("setManualSubtitleTreatment", activated_body)
        self.assertIn('if (toolId === "image") return qsTr("Áp dụng")', inspector)
        self.assertIn("imagePane.applyTreatment()", inspector)
        self.assertNotIn('text: qsTr("Áp dụng")', visual_tool)
        self.assertNotIn('qsTr("Che phụ đề")', visual_tool)
        self.assertNotIn("helpText:", visual_tool)
        self.assertIn("id: subtitleInspectorComponent", inspector)
        self.assertIn('"source", "translation", "subtitle", "image"', inspector)

    def test_manual_source_and_audio_are_direct_controls(self):
        inspector = (QML_DIR / "ManualStageInspector.qml").read_text(encoding="utf-8")
        source_tool = (QML_DIR / "ManualSourceToolPanel.qml").read_text(encoding="utf-8")
        audio_tool = (QML_DIR / "ManualAudioToolPanel.qml").read_text(encoding="utf-8")
        image_tool = (QML_DIR / "ManualWatermarkToolPanel.qml").read_text(encoding="utf-8")
        subtitle_tool = (QML_DIR / "ManualSubtitleToolPanel.qml").read_text(encoding="utf-8")

        self.assertIn('qsTr("Từ tệp")', source_tool)
        self.assertIn('qsTr("Từ liên kết")', source_tool)
        self.assertIn('qsTr("Giữ âm thanh gốc")', source_tool)
        self.assertIn('qsTr("Tách giọng")', source_tool)
        self.assertNotIn("Chuẩn bị âm thanh", source_tool)
        self.assertEqual(audio_tool.count("AudioLevelControl"), 2)
        self.assertIn("ManualLayerAudioControls {", audio_tool)
        self.assertIn('inspector.canSetAudioLevel("voice") && root.inspector.hasPublishedVoice', audio_tool)
        self.assertNotIn("nghe thử", audio_tool.lower())
        self.assertNotIn("AudioMixDialog", inspector)
        self.assertIn("onCurrentStageChanged:", inspector)
        self.assertIn("inspectorScroll.contentY = 0", inspector)
        self.assertIn("id: stageLoader", inspector)
        self.assertIn("id: imageInspectorComponent", inspector)
        self.assertIn("id: audioInspectorComponent", inspector)
        self.assertIn('objectName: "manualInspectorScroll"', inspector)
        self.assertIn("Layout.maximumHeight: implicitHeight", inspector)
        self.assertEqual(inspector.count("parent: root\n        sourceComponent:"), 4)
        self.assertNotIn('text: qsTr("Chỉnh bố cục")', inspector)
        self.assertIn("ManualSubtitleEditorDialog", inspector)
        self.assertIn("SubtitleCueList {", subtitle_tool)
        self.assertIn("currentSubtitleIndex: root.previewSubtitleIndex", (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8"))
        voice_open = inspector.split("function openVoiceDialog(segmentId)", 1)[1].split("function setAudioLevel", 1)[0]
        self.assertIn("root.currentSubtitleIndex", voice_open)
        self.assertNotIn("root.selectedSubtitle", voice_open)
        self.assertIn("SubtitleTextEditor {", subtitle_tool)
        self.assertIn('objectName: "manualSubtitleTabs"', subtitle_tool)
        subtitle_dialog = (QML_DIR / "ManualSubtitleEditorDialog.qml").read_text(encoding="utf-8")
        self.assertIn("preferredWidth: 900", subtitle_dialog)
        self.assertIn("preferredHeight: findReplaceVisible ? 690 : 590", subtitle_dialog)
        self.assertIn("SubtitleTextEditor {", subtitle_dialog)
        compare_preview = (QML_DIR / "ManualComparePreview.qml").read_text(encoding="utf-8")
        transform_overlay = (QML_DIR / "SubtitleTransformOverlay.qml").read_text(encoding="utf-8")
        scale_handle = (QML_DIR / "CornerScaleHandle.qml").read_text(encoding="utf-8")
        watermark_overlay = (QML_DIR / "WatermarkTransformOverlay.qml").read_text(encoding="utf-8")
        watermark_dialog = (QML_DIR / "WatermarkDialog.qml").read_text(encoding="utf-8")
        text_style_bar = (QML_DIR / "CompactTextStyleBar.qml").read_text(encoding="utf-8")
        self.assertIn("SubtitleTransformOverlay {", compare_preview)
        self.assertIn("signal layoutCommitted", transform_overlay)
        self.assertIn("signal layoutPreviewChanged", transform_overlay)
        self.assertIn('objectName: "subtitleTransformSprite"', transform_overlay)
        self.assertIn("root.sprite.normal", transform_overlay)
        self.assertIn("root.sprite.karaoke", transform_overlay)

        self.assertNotIn("textMeasure", transform_overlay)
        self.assertNotIn("FontLoader", transform_overlay)
        self.assertIn("selection.rasterScale", transform_overlay)
        self.assertIn("visible: root.livePreviewVisible", transform_overlay)
        self.assertIn("signal activated()", transform_overlay)
        self.assertEqual(transform_overlay.count("ScaleHandle {"), 4)
        self.assertIn("Qt.SizeFDiagCursor : Qt.SizeBDiagCursor", scale_handle)
        self.assertIn("cursorShape: root.editing ? Qt.SizeAllCursor : Qt.PointingHandCursor", transform_overlay)
        self.assertIn("id: previewDebounce", transform_overlay)
        self.assertIn("interval: 120", transform_overlay)
        self.assertIn("HoverHandler {", scale_handle)
        self.assertEqual(watermark_overlay.count("CornerScaleHandle {"), 4)
        self.assertIn('objectName: "watermarkTransformSelection"', watermark_overlay)
        self.assertIn("Math.sin(2 * Math.PI * root.motionTimeSeconds / 31)", watermark_overlay)
        self.assertIn("Math.sin(2 * Math.PI * root.motionTimeSeconds / 43 + 1.2)", watermark_overlay)
        self.assertIn("WatermarkTransformOverlay {", compare_preview)
        self.assertNotIn("draftOpacity", watermark_dialog)
        self.assertNotIn("openWithSettings", watermark_dialog)
        self.assertIn('text: qsTr("Độ hiển thị · %1%")', image_tool)
        self.assertIn("ManualWatermarkStyleControls {", image_tool)
        self.assertNotIn('text: qsTr("Kích thước · %1%")', image_tool)
        self.assertNotIn('text: qsTr("Viền · %1%")', image_tool)
        self.assertIn("chooseWatermarkVideo", image_tool)
        self.assertNotIn("TextStyleLibraryDialog", inspector)
        self.assertNotIn("availableFontFamilies", text_style_bar)
        self.assertIn("TextColorStrip", text_style_bar)
        self.assertIn('property string watermarkKind: "text"', watermark_overlay)
        self.assertIn("watermarkImageSource", watermark_overlay)
        self.assertIn("watermarkVideoSource", watermark_overlay)
        self.assertIn("MediaPlayer {", watermark_overlay)
        self.assertNotIn("visible: root.currentStage", inspector)

        self.assertNotIn('qsTr("Cắt khung hình")', inspector)
        self.assertNotIn("CropTransformOverlay {", compare_preview)

        activity_tray = (QML_DIR / "ActivityTray.qml").read_text(encoding="utf-8")
        self.assertIn("implicitHeight: UiMetrics.activityTrayHeight", activity_tray)
        self.assertIn("visible: true", activity_tray)
        navigation_rail = (QML_DIR / "NavigationRail.qml").read_text(encoding="utf-8")
        self.assertNotIn("runtimeMessage", navigation_rail)
        self.assertNotIn("runtimeState", navigation_rail)
        self.assertNotIn("InlineBanner {", navigation_rail)

        workspace = (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8")
        timeline = (QML_DIR / "SubtitleTimeline.qml").read_text(encoding="utf-8")
        self.assertIn("function selectSubtitle(index, seek)", workspace)
        self.assertNotIn("onSegmentEditRequested:", workspace)
        self.assertNotIn("openEditor", workspace)
        self.assertIn("signal segmentFocused(int index)", timeline)
        self.assertNotIn("signal segmentEditRequested(int index)", timeline)
        self.assertIn("if (timingChanged)", timeline)
        self.assertIn("else\n                                root.segmentSelected(sourceIndex);", timeline)
        self.assertIn("subtitleInteractive: root.subtitleTrackVisible && root.previewSubtitleIndex >= 0", workspace)
        self.assertIn("subtitleTransformActive = true", workspace)
        self.assertIn("onSubtitleActivated:", workspace)
        self.assertIn("saveManualSubtitleTiming", workspace)
        self.assertNotIn("approveTranslationReview", workspace)
        self.assertIn("AppController.subtitleOverlayRenderer.frame", workspace)
        self.assertIn("AppController.manualPreviewAudio.positionSeconds", workspace)
        self.assertIn('AppController.applyTextStyle([], patch, "project")', workspace)
        self.assertIn("root.subtitleTransformDraft =", workspace)
        self.assertIn("previewMedia.subtitleRenderLayout", workspace)
        self.assertIn("subtitleAudioRefreshPending", workspace)
        activated_block = workspace[
            workspace.index("onSubtitleActivated:") : workspace.index("onSubtitleEditingDismissed:")
        ]
        self.assertNotIn("adoptSubtitlePreviewLayout", activated_block)
        self.assertIn("subtitleLivePreviewEnabled: true", workspace)
        self.assertIn(
            "effectiveResultSource: subtitleLivePreviewEnabled",
            compare_preview,
        )
        self.assertNotIn("cropEditEnabled:", workspace)
        self.assertIn("subtitleKaraokeProgress: root.previewSubtitleKaraokeProgress", workspace)
        self.assertIn("subtitleLayoutWidth: root.subtitleLayoutWidth", workspace)
        self.assertIn("subtitleLayoutHeight: root.subtitleLayoutHeight", workspace)
        self.assertIn("watermarkScalePercent: AppController.watermarkScalePercent", workspace)
        self.assertIn("recordManualWatermarkScaleChange", workspace)
        self.assertIn("editorTracks: root.hasSource ? root.timelineEditorTracks : []", workspace)
        self.assertIn("(editorModel.tracks || []).filter", workspace)
        self.assertNotIn("voiceLayerVisible:", workspace)
        self.assertNotIn("musicLayerVisible:", workspace)
        self.assertIn("editorTracks", timeline)
        self.assertIn("TrackHeader {", timeline)
        self.assertIn("Flickable.AutoFlickDirection", timeline)
        self.assertIn("ScrollBar.vertical:", timeline)
        self.assertIn('root.trackStateRequested(', timeline)
        self.assertIn("root.subtitleTransformActive = false;", workspace)
        self.assertIn("onInteractionDismissed: root.dismissSubtitleEditor()", workspace)
        committed_block = workspace[
            workspace.index("onSubtitleLayoutCommitted:") : workspace.index(
                "ManualStageInspector {"
            )
        ]
        self.assertNotIn("root.subtitleTransformActive = false", committed_block)

        panel = (QML_DIR / "InspectorPanel.qml").read_text(encoding="utf-8")
        self.assertIn("Layout.fillHeight: true", panel)

    def test_manual_subtitle_editor_dialog_is_compact_and_responsive(self):
        script = f"""
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
engine = QQmlEngine()
engine.addImportPath(r'{QML_DIR}')
source = '''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 1120
    height: 720
    visible: true
    QtObject {{
        id: fakeController
        signal manualSubtitleSaved(string id, int revision, string requestId)
        signal manualSubtitleSaveFailed(string id, string requestId, string message)
    }}
    ManualSubtitleEditorDialog {{
        id: subtitleDialog
        controller: fakeController
        segment: ({{"segment_id": "segment-1", "text": "Một đoạn phụ đề dài", "revision": 1,
            "start": 1.25, "end": 5.5}})
        selectedIndex: 0
        segmentCount: 8
        Component.onCompleted: openForSelection()
    }}
}}'''.encode('utf-8')
component = QQmlComponent(engine)
component.setData(source, QUrl())
assert component.isReady(), '\\n'.join(error.toString() for error in component.errors())
window = component.create()
assert window is not None, '\\n'.join(error.toString() for error in component.errors())
for _ in range(6):
    app.processEvents()
dialog = window.findChild(QObject, 'manualSubtitleEditorDialog')
editor = window.findChild(QObject, 'manualSubtitleTextInput')
assert dialog is not None and editor is not None
assert dialog.property('width') == 900
assert dialog.property('height') == 590
assert editor.property('height') >= 300
window.close()
window.deleteLater()
app.processEvents()
"""
        environment = os.environ.copy()
        environment["QT_QPA_PLATFORM"] = "offscreen"
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_manual_visual_and_audio_inspectors_keep_the_full_scroll_viewport(self):
        script = f"""\
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlPropertyMap

app = QGuiApplication([])
engine = QQmlEngine()
controller = QQmlPropertyMap()
for name, value in {{
    "canEditSelectedVideo": True,
    "hasSelectedVideo": True,
    "isSelectedVideoQueued": True,
    "isSelectedVideoProcessing": False,
    "selectedStatus": "queued",
    "selectedVideoId": "video-1",
    "manualTargetStage": "translation",
    "selectedProgressDetail": "Queued",
    "selectedStep": "",
    "selectedProgress": 20,
    "removeOriginalSubtitles": True,
    "originalSubtitleRemovalMode": "blur",
    "watermarkText": "HaizFlow",
    "backgroundMusicPath": "",
}}.items():
    controller.insert(name, value)
engine.rootContext().setContextProperty("AppController", controller)
component = QQmlComponent(engine)
component.setData(b'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 288
    height: 536
    visible: true
    ManualStageInspector {{
        id: inspector
        objectName: "manualInspector"
        anchors.fill: parent
        subtitleSegments: [{{"text": "Example"}}]
    }}
}}''', QUrl())
assert component.isReady(), "\\n".join(error.toString() for error in component.errors())
window = component.create()
assert window is not None, "\\n".join(error.toString() for error in component.errors())
app.processEvents()
inspector = window.findChild(QObject, "manualInspector")
scroll = window.findChild(QObject, "manualInspectorScroll")
loader = window.findChild(QObject, "manualInspectorStageLoader")
footer = window.findChild(QObject, "manualInspectorActionFooter")
for stage in range(8):
    inspector.setProperty("currentStage", stage)
    app.processEvents()
    assert float(scroll.property("height")) > 300
    assert float(scroll.property("contentHeight")) >= float(loader.property("height"))
assert float(footer.property("height")) <= float(footer.property("implicitHeight")) + 0.01
window.close()
window.deleteLater()
engine.deleteLater()
app.processEvents()
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_subtitle_transform_overlay_activates_from_a_direct_video_click(self):
        script = f"""\
from PySide6.QtCore import QPoint, QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

app = QGuiApplication([])
engine = QQmlEngine()
engine.addImportPath(r'{QML_DIR}')
component = QQmlComponent(engine)
component.setData(b'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    id: window
    width: 800
    height: 600
    visible: true
    property int activations: 0
    SubtitleTransformOverlay {{
        id: overlay
        objectName: "overlay"
        anchors.fill: parent
        videoRect: Qt.rect(100, 50, 600, 500)
        subtitleText: "Phu de tren video"
        livePreviewVisible: true
        sprite: ({{normal: "file:///nonexistent-fixture.png", karaoke: "",
            x: 680, y: 700, width: 300, height: 60, fontSize: 60,
            outputWidth: 1920, outputHeight: 1080, positionXPercent: 50, positionYPercent: 70}})
        fontSize: 60
        positionXPercent: 50
        positionYPercent: 70
        referenceHeightPixels: 1080
        interactive: true
        onActivated: {{
            window.activations += 1
            editing = true
        }}
        onEditingDismissed: editing = false
    }}
}}''', QUrl())
assert component.isReady(), "\\n".join(error.toString() for error in component.errors())
window = component.create()
assert window is not None, "\\n".join(error.toString() for error in component.errors())
app.processEvents()
overlay = window.findChild(QQuickItem, "overlay")
selection = overlay.findChild(QQuickItem, "subtitleTransformSelection")
live_text = overlay.findChild(QQuickItem, "subtitleTransformSprite")
assert overlay.isVisible() and selection.isVisible()
assert live_text.isVisible()
point = selection.mapToScene(QPointF(selection.width() / 2, selection.height() / 2))
QTest.mouseClick(
    window,
    Qt.LeftButton,
    Qt.NoModifier,
    QPoint(round(point.x()), round(point.y())),
)
app.processEvents()
assert window.property("activations") == 1
assert overlay.property("editing")
assert live_text.isVisible()
resize_handle = overlay.findChild(QQuickItem, "subtitleScaleHandle_1_1")
assert resize_handle is not None and resize_handle.isVisible()
assert resize_handle.width() >= 24 and resize_handle.height() >= 24
handle_point = resize_handle.mapToScene(QPointF(resize_handle.width() / 2, resize_handle.height() / 2))
start = QPoint(round(handle_point.x()), round(handle_point.y()))
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
QTest.mouseMove(window, QPoint(start.x() + 120, start.y() + 120), 20)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(start.x() + 120, start.y() + 120))
app.processEvents()
assert float(overlay.property("draftFontSize")) > 80
QTest.mouseClick(
    window,
    Qt.LeftButton,
    Qt.NoModifier,
    QPoint(120, 80),
)
app.processEvents()
assert not overlay.property("editing")
assert live_text.isVisible()
window.close()
window.deleteLater()
engine.deleteLater()
app.processEvents()
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_manual_preview_primes_the_first_video_frame_silently(self):
        preview = (QML_DIR / "ManualComparePreview.qml").read_text(encoding="utf-8")
        self.assertIn("function primeInputFrame()", preview)
        self.assertIn("function primeResultFrame()", preview)
        self.assertIn("paneVideoOutput.videoSink.videoSize.width", preview)
        self.assertIn("root.resultPriming", preview)
        self.assertIn("root.resultSourceSwitching", preview)
        self.assertIn("property bool resultPlaybackRequested", preview)
        self.assertIn("id: frameRefreshSafetyTimer", preview)
        self.assertIn("target: fullscreenOutput.videoSink", preview)
        self.assertIn("root.finishFrameRefresh(!root.fullscreenResult)", preview)
        self.assertIn("function closeFullscreen()", preview)
        self.assertNotIn("id: resultAudio", preview)
        self.assertNotIn("usesExternalAudio", preview)
        self.assertNotIn("resultAudioSource:", (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8"))
        self.assertIn('property url attachedInputSource: ""', preview)
        self.assertIn('property url attachedResultSource: ""', preview)
        self.assertIn("source: root.attachedInputSource", preview)
        self.assertIn("source: root.attachedResultSource", preview)
        self.assertIn("id: inputSourceSwapTimer", preview)
        self.assertIn("id: resultSourceSwapTimer", preview)
        self.assertIn('attachedResultSource = ""', preview)
        self.assertNotIn("source: root.effectiveResultSource", preview)

    def test_watermark_resizes_directly_on_the_video(self):
        script = f"""\
from PySide6.QtCore import QPoint, QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

app = QGuiApplication([])
engine = QQmlEngine()
engine.addImportPath(r'{QML_DIR}')
component = QQmlComponent(engine)
component.setData(b'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 800
    height: 600
    visible: true
    WatermarkTransformOverlay {{
        id: overlay
        objectName: "watermarkOverlay"
        anchors.fill: parent
        videoRect: Qt.rect(100, 50, 600, 500)
        watermarkText: "HaizFlow"
        scalePercent: 100
        referenceWidthPixels: 1080
        referenceHeightPixels: 1920
        interactive: true
        onActivated: editing = true
        onEditingDismissed: editing = false
        onScalePreviewChanged: function(value) {{ scalePercent = value; }}
        onPositionCommitted: function(value) {{ position = value; moving = false; }}
    }}
}}''', QUrl())
assert component.isReady(), "\\n".join(error.toString() for error in component.errors())
window = component.create()
assert window is not None, "\\n".join(error.toString() for error in component.errors())
for _ in range(4):
    app.processEvents()
overlay = window.findChild(QQuickItem, "watermarkOverlay")
label = overlay.findChild(QQuickItem, "watermarkTransformText")
point = label.mapToScene(QPointF(label.width() / 2, label.height() / 2))
QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(point.x()), round(point.y())))
app.processEvents()
assert overlay.property("editing")
handle = overlay.findChild(QQuickItem, "watermarkScaleHandle_1_1")
assert handle is not None and handle.isVisible()
point = handle.mapToScene(QPointF(handle.width() / 2, handle.height() / 2))
start = QPoint(round(point.x()), round(point.y()))
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
QTest.mouseMove(window, QPoint(start.x() + 80, start.y() + 80), 20)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(start.x() + 80, start.y() + 80))
app.processEvents()
assert float(overlay.property("draftScalePercent")) > 100
mark = overlay.findChild(QQuickItem, "watermarkTransformMark")
for kind in ("text", "image", "video"):
    overlay.setProperty("watermarkKind", kind)
    overlay.setProperty("moving", False)
    overlay.setProperty("timeSeconds", 0)
    app.processEvents()
    initial = (mark.x(), mark.y())
    overlay.setProperty("timeSeconds", 12)
    app.processEvents()
    assert (mark.x(), mark.y()) == initial, kind
    overlay.setProperty("moving", True)
    app.processEvents()
    assert (mark.x(), mark.y()) != initial, kind
overlay.setProperty("watermarkKind", "text")
overlay.setProperty("timeSeconds", 0)
app.processEvents()
point = mark.mapToScene(QPointF(mark.width() / 2, mark.height() / 2))
start = QPoint(round(point.x()), round(point.y()))
before = (mark.x(), mark.y())
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
QTest.mouseMove(window, QPoint(start.x() + 60, start.y() - 80), 20)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(start.x() + 60, start.y() - 80))
app.processEvents()
assert overlay.property("moving") is False
after = (mark.x(), mark.y())
assert after[0] > before[0] + 20 and after[1] < before[1] - 20, (before, after)
overlay.setProperty("timeSeconds", 25)
app.processEvents()
assert (mark.x(), mark.y()) == after
selection = overlay.findChild(QQuickItem, "watermarkTransformSelection")
selection.forceActiveFocus()
QTest.keyClick(window, Qt.Key_Left)
app.processEvents()
assert mark.x() < after[0]
beforeCancel = (mark.x(), mark.y())
point = mark.mapToScene(QPointF(mark.width() / 2, mark.height() / 2))
start = QPoint(round(point.x()), round(point.y()))
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
QTest.mouseMove(window, QPoint(start.x() - 30, start.y() - 30), 20)
QTest.keyClick(window, Qt.Key_Escape)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(start.x() - 30, start.y() - 30))
app.processEvents()
assert (mark.x(), mark.y()) == beforeCancel
point = mark.mapToScene(QPointF(mark.width() / 2, mark.height() / 2))
start = QPoint(round(point.x()), round(point.y()))
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
QTest.mouseMove(window, QPoint(1, 1), 20)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(1, 1))
app.processEvents()
assert abs(mark.x()) < .1 and abs(mark.y()) < .1, (mark.x(), mark.y())
window.close()
window.deleteLater()
engine.deleteLater()
app.processEvents()
"""
        environment = os.environ.copy()
        environment["QT_QPA_PLATFORM"] = "offscreen"
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_voice_library_uses_one_inline_preview_control_per_row(self):
        voice_picker = (QML_DIR / "VoicePicker.qml").read_text(encoding="utf-8")
        processing_form = (QML_DIR / "ProcessingSettingsForm.qml").read_text(encoding="utf-8")
        manual_inspector = (QML_DIR / "ManualStageInspector.qml").read_text(encoding="utf-8")
        manual_dialog = (QML_DIR / "ManualVoiceDialog.qml").read_text(encoding="utf-8")

        self.assertEqual(voice_picker.count("PreviewActionButton {"), 1)
        self.assertIn("signal previewRequested(string voice)", voice_picker)
        self.assertIn("parent: Overlay.overlay", voice_picker)
        self.assertIn("voicePopup.parent.width - voicePopup.width - Theme.space8", voice_picker)
        self.assertIn("onAboutToShow: root.positionPopup()", voice_picker)
        self.assertIn("onOpened: popupLayoutTimer.restart()", voice_picker)
        self.assertIn("signal ttsVoicePreviewRequested(string value)", processing_form)
        self.assertIn("ManualVoiceDialog", manual_inspector)
        self.assertNotIn("AppController.ttsProvider =", manual_inspector)
        self.assertNotIn("AppController.ttsVoice =", manual_inspector)
        self.assertIn("previewEnabled: true", manual_dialog)
        self.assertIn("previewVoiceSample", manual_dialog)
        self.assertIn("previewSource: AppController.audioPreviewSource", manual_dialog)
        self.assertIn("previewState: AppController.audioPreviewState", manual_dialog)
        self.assertIn("configureAndRunManualVoice", manual_inspector)
        self.assertNotIn('qsTr("Phạm vi")', manual_dialog)
        self.assertIn("ManualVoiceScope", manual_dialog)
        self.assertIn("context.scope", manual_dialog)
        self.assertIn("context.segmentIds", manual_dialog)
        self.assertIn("function selectCloneReference()", manual_dialog)
        self.assertIn('draftSpeakerMode = "single";', manual_dialog)
        self.assertNotIn('text: qsTr("Nhân bản giọng")', manual_dialog)
        self.assertNotIn('text: qsTr("Nhân bản giọng")', processing_form)
        self.assertNotIn('onClicked: root.togglePreview("omnivoice:clone")', voice_picker)
        self.assertIn("onReferenceAccepted:", manual_inspector)
        self.assertIn("root.openedVideoId", manual_dialog)
        self.assertIn('qsTr("Phát mẫu giọng")', voice_picker)
        self.assertNotIn("VoicePreviewPanel", voice_picker)

    def test_manual_export_completion_is_visible_and_loaded_on_demand(self):
        workspace = (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8")
        inspector = (QML_DIR / "ManualStageInspector.qml").read_text(encoding="utf-8")
        dialog = (QML_DIR / "ExportCompletedDialog.qml").read_text(encoding="utf-8")

        toolbar = (QML_DIR / "ManualEditorToolbar.qml").read_text(encoding="utf-8")
        self.assertNotIn('text: qsTr("Mở video xuất")', toolbar)
        self.assertIn("AppController.requestVideoExport()", workspace)
        self.assertIn("AppController.requestVideoExport()", inspector)
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")
        self.assertIn("onVideoExportStarted()", main)
        self.assertIn("VideoExportJobsDialog", main)
        self.assertIn('title: qsTr("Video đã xuất")', dialog)
        self.assertNotIn('text: qsTr("Mở video")', dialog)
        self.assertIn('text: qsTr("Mở thư mục")', dialog)
        self.assertIn("signal openVideoRequested()", dialog)

    def test_manual_workspace_flushes_drafts_before_route_teardown(self):
        workspace = (QML_DIR / "ManualWorkspace.qml").read_text(encoding="utf-8")
        inspector = (QML_DIR / "ManualStageInspector.qml").read_text(encoding="utf-8")

        destruction = workspace[workspace.index("Component.onDestruction:"):
            workspace.index("Timer {", workspace.index("Component.onDestruction:"))]
        self.assertIn("stageInspector.dismissTextEditor()", destruction)
        self.assertIn("AppController.releaseEditorPreview()", destruction)
        self.assertIn("Component.onDestruction:", inspector)
        self.assertIn("AppController.persistVideoSettingsFor(pendingSettingsVideoId)", inspector)

    def test_manual_progress_separates_queue_prepare_and_measured_work(self):
        inspector = (QML_DIR / "ManualStageInspector.qml").read_text(encoding="utf-8")
        progress = (QML_DIR / "ManualToolProgress.qml").read_text(encoding="utf-8")
        main = (QML_DIR / "Main.qml").read_text(encoding="utf-8")

        self.assertIn("ManualToolProgress {", inspector)
        self.assertIn("stepId: AppController.selectedStepId", inspector)
        self.assertIn('phase === "queued"', progress)
        self.assertIn('stepId === "waiting_for_models"', progress)
        self.assertIn('phase === "running"', progress)
        self.assertIn("visible: root.measured", progress)
        self.assertIn("TaskPresentation.label", progress)
        presentation = (QML_DIR / "TaskPresentation.qml").read_text(encoding="utf-8")
        self.assertIn('qsTr("Đang chuẩn bị")', presentation)
        self.assertIn('AppController.selectedStepId !== "waiting_for_models"', main)
        self.assertIn('AppController.selectedStepId !== "starting"', main)

    def test_unused_redesign_prototypes_are_removed(self):
        removed = (
            "BreadcrumbBar.qml",
            "BusyOverlay.qml",
            "CommandBar.qml",
            "CompactActionCard.qml",
            "WorkspaceActionCard.qml",
        )
        for filename in removed:
            self.assertFalse((QML_DIR / filename).exists(), filename)


    def test_resource_packages_present_real_install_units(self):
        page = (QML_DIR / "ResourcePacksPage.qml").read_text(encoding="utf-8")
        raw_row = (QML_DIR / "ResourcePackRow.qml").read_text(encoding="utf-8")
        settings = (QML_DIR / "SettingsPage.qml").read_text(encoding="utf-8")
        shell = (QML_DIR / "SettingsPageShell.qml").read_text(encoding="utf-8")
        workspace = (QML_DIR / "SettingsWorkspace.qml").read_text(encoding="utf-8")

        self.assertIn("AppController.resourcePackageRows", page)
        self.assertIn("SettingsPageShell {", page)
        self.assertIn("SettingsPageShell {", settings)
        self.assertIn("PageHeader {", shell)
        self.assertIn("UiMetrics.pageMargin", shell)
        self.assertIn("root.horizontalInset", shell)
        self.assertIn("AppController.setHardwareTelemetryActive(telemetryNeeded)", workspace)
        self.assertIn("ResourcePackRow", page)
        self.assertNotIn("ResourceBundleRow", page)
        self.assertNotIn("installResourceBundle", page)
        for label in ("Whisper Small", "Whisper Turbo", "HY-MT2 CPU", "HY-MT2 GPU", "OmniVoice"):
            self.assertIn(f'qsTr("{label}")', page)
        self.assertNotIn('qsTr("Bộ xử lý NVIDIA")', page)
        self.assertNotIn('qsTr("Khuyên dùng")', raw_row)
        self.assertNotIn('qsTr("Nhận diện người nói")', page)
        self.assertNotIn('qsTr("Có thay đổi chưa lưu")', settings)
        self.assertIn("AppController.installResourcePacks([context.packId])", raw_row)
        self.assertIn("DeferredActionButton", raw_row)
        self.assertIn("Layout.alignment: Qt.AlignRight | Qt.AlignVCenter", raw_row)
        self.assertNotIn("Bộ xử lý này thuộc bản cài cũ", raw_row)

    def test_auto_watermark_choice_and_progress_are_visible_in_context(self):
        form = (QML_DIR / "ProcessingSettingsForm.qml").read_text(encoding="utf-8")
        preview = (QML_DIR / "AutoWatermarkPreviewDialog.qml").read_text(encoding="utf-8")
        translation = (QML_DIR / "TranslationModelCombo.qml").read_text(encoding="utf-8")
        progress = (QML_DIR / "AppProgressBar.qml").read_text(encoding="utf-8")
        social = (QML_DIR / "SocialPublishRow.qml").read_text(encoding="utf-8")

        self.assertIn("signal watermarkKindEdited(string value)", form)
        self.assertIn('"value": "image"', form)
        self.assertIn('"value": "video"', form)
        self.assertNotIn("SegmentedControl {", preview)
        self.assertNotIn('value: "auto"', translation)
        self.assertIn('value: "q4"', translation)
        self.assertIn('value: "full"', translation)
        self.assertNotIn("property bool stalled", progress)
        self.assertIn("visible: root.indeterminate", progress)
        self.assertIn("indeterminate:", social)
        self.assertIn("AppController.removeTikTokPublishItem(root.index)", social)

    def test_dialogs_share_chrome_and_about_links_use_one_alignment(self):
        about = (QML_DIR / "AboutDialog.qml").read_text(encoding="utf-8")
        log_dialog = (QML_DIR / "ActivityLogDialog.qml").read_text(encoding="utf-8")
        subtitle_dialog = (QML_DIR / "ManualSubtitleEditorDialog.qml").read_text(encoding="utf-8")
        direct_dialogs = []
        for path in QML_DIR.glob("*.qml"):
            if re.search(r"^Dialog\s*\{", path.read_text(encoding="utf-8"), re.MULTILINE):
                direct_dialogs.append(path.name)

        self.assertEqual(sorted(direct_dialogs), ["AppDialog.qml", "FloatingToolDialog.qml"])
        self.assertEqual(about.count("AboutLinkRow {"), 5)
        self.assertIn("contentHeight: aboutContent.implicitHeight", about)
        self.assertIn("implicitHeight: aboutContent.implicitHeight", about)
        self.assertNotIn("preferredHeight: 840", about)
        self.assertIn("ScrollBar.vertical.policy: ScrollBar.AlwaysOff", about)
        self.assertIn("root.compactLayout ? Theme.space8 : Theme.space12", about)
        self.assertIn('destination: "https://haizflow.pages.dev/"', about)
        self.assertIn('label: qsTr("GitHub cá nhân")', about)
        self.assertIn('qsTr("Ủng hộ HaizFlow")', about)
        self.assertIn('label: qsTr("Email")', about)
        self.assertNotIn("SettingRow {", about)
        self.assertIn("SearchField {", log_dialog)
        self.assertIn('qsTr("Tất cả mức")', log_dialog)
        self.assertIn('title: qsTr("Chỉnh nội dung phụ đề")', subtitle_dialog)
        self.assertNotIn("Video chỉ cập nhật sau khi lưu thay đổi", subtitle_dialog)


if __name__ == "__main__":
    unittest.main()
