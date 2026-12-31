"""Check Auto navigation and layout against its production QML."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("batch", [False, True])
def test_auto_workspace_switches_preview_and_keeps_settings_reachable(tmp_path, batch):
    completed = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), str(int(batch))], capture_output=True,
                               text=True, timeout=35)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def exercise(directory, batch):
    from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPointF, Qt, QUrl
    from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest
    from haizflow.utils.ffmpeg import _binary

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication([])
    for name in ("SegUIVar.ttf", "SegoeIcons.ttf"):
        font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name
        if font.is_file():
            QFontDatabase.addApplicationFont(str(font))
    app.setFont(QFont("Segoe UI Variable"))
    if os.getenv("HAIZFLOW_TEST_ENGLISH"):
        from PySide6.QtCore import QTranslator

        translator = QTranslator()
        assert translator.load(str(Path(__file__).parents[1] / "src/haizflow/desktop/translations/haizflow_en.qm"))
        app.installTranslator(translator)
    qml_dir = Path(__file__).parents[1] / "src/haizflow/desktop/qml"
    for name, color in (("source", "red"), ("result", "blue")):
        subprocess.run([_binary("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                        f"color={color}:size=160x90:rate=15:duration=24", "-c:v", "libx264",
                        str(directory / f"{name}.mp4")], check=True, capture_output=True, timeout=12)
    source = QUrl.fromLocalFile(str(directory / "source.mp4"))
    result = QUrl.fromLocalFile(str(directory / "result.mp4"))
    values = {
        "isSelectedBatchVideo": batch, "hasOpenProject": True, "projectName": "Auto test",
        "hasSelectedVideo": True, "canEditSelectedVideo": True, "selectedVideoId": "auto-1",
        "selectedStatus": "done", "selectedElapsed": "", "selectedFailureTitle": "", "selectedStageLabel": "",
        "hasSelectedOutput": True, "selectedOutputSource": result, "selectedOutputPath": result.toLocalFile(),
        "selectedInputSource": source, "videoPath": source.toLocalFile(), "videoThumbnailSource": QUrl(),
        "isSelectedVideoProcessing": False, "isSelectedVideoQueued": False, "selectedVideoExportActive": False,
        "isProcessing": False, "videoExportBusy": False, "mediaImportBusy": False, "workflowMode": "A",
        "selectedAutoSrtAvailable": True,
        "outputFormat": "keep_ratio", "outputSpeed": 1.0, "ttsProvider": "edge", "ttsVoice": "",
        "speakerMode": "single", "voicePreviewState": "idle", "audioPreviewState": "idle", "audioPreviewSource": "",
        "translationModel": "q4", "translationReasoningEffort": "", "geminiTranslationInstructions": "",
        "geminiTranslationGlossary": "", "geminiTranslationStyle": "balanced", "targetLanguage": "vi",
        "backgroundMusicPath": "", "backgroundMusicImportBusy": False, "backgroundMusicExtractionVideoId": "",
        "backgroundMusicLoop": True, "audioDuckingEnabled": False,
        "audioDuckingReductionDb": -12, "watermarkText": "", "watermarkKind": "text", "watermarkImagePath": "",
        "watermarkVideoPath": "", "enableAudioSeparation": False, "removeOriginalSubtitles": False,
        "originalSubtitleRemovalMode": "patch", "speechRecognitionModel": "small", "cpuOnly": True,
        "speechRecognitionModelOptions": [], "speechRecognitionModelIndex": 0, "targetLanguageOptions": [],
        "ttsProviderOptions": [], "ttsProviderIndex": 0, "ttsVoiceOptions": [], "processingDevice": "cpu",
        "isSwitchingProcessingDevice": False, "selectedVideoSourceKey": "sample", "projectKey": "auto",
        "isBatchRunning": False, "settingsLanguage": "vi",
    }
    engine = QQmlEngine()
    context_object = QQmlComponent(engine)
    declarations = "\n".join(f"    property var {name}" for name in values)
    context_object.setData(("import QtQuick\nQtObject {\n" + declarations + '''
    property string capturedVideo: ""
    property string capturedMode: ""
    property string capturedCover: ""
    property int processCount: 0
    property var batchOverrides: []
    property int batchApplyCalls: 0
    property bool batchApplyAll: false
    property var appliedBatchValues: ({})
    signal sourceReplacementRequested(string videoId)
    signal selectedVideoChanged()
    signal mediaImportChanged()
    signal batchChanged()
    signal backgroundMusicImportChanged()
    signal batchBackgroundMusicFileReady(string projectKey, string path)
    function batchSettings() { return {removeOriginalSubtitles: false}; }
    function batchPreviewSources() { return [{videoId: "auto-3", fileName: "Video mẫu.mp4",
        videoSource: selectedInputSource, videoWidth: 160, videoHeight: 90}]; }
    function batchPreviewMedia(videoId) { return {videoWidth: 160, videoHeight: 90}; }
    function ttsProviderOptionsForLanguage(code) { return []; }
    function voiceOptionsForLanguageAndProvider(code, provider) { return []; }
    function batchSettingOverrides() { return batchOverrides; }
    function applyBatchSettingsValues(owner, values, forAll) {
        if (owner !== projectKey) return false;
        batchApplyCalls++;
        batchApplyAll = forAll;
        appliedBatchValues = values;
        return true;
    }
    function cancelBatchVoiceRecording() {}
    function prepareBatchBackgroundMusicFile(path) {
        backgroundMusicImportBusy = true; backgroundMusicImportChanged(); return "";
    }
    function captureVideoSettingsDraft(videoId) {
        capturedVideo = videoId; capturedMode = workflowMode;
        capturedCover = removeOriginalSubtitles ? originalSubtitleRemovalMode : "keep";
    }
    function persistVideoSettingsFor(videoId) {}
    function requestAutoProcessing() { processCount++; }
    function srtExportSettings() { return {videoId: selectedVideoId, source: true, result: true, batch: isSelectedBatchVideo}; }
}
''').encode(), QUrl())
    assert context_object.isReady(), [error.toString() for error in context_object.errors()]
    backend = context_object.create()
    for name, value in values.items():
        backend.setProperty(name, value)
    warnings = []
    engine.warnings.connect(lambda errors: warnings.extend(error.toString() for error in errors))
    engine.rootContext().setContextProperty("AppController", backend)
    component = QQmlComponent(engine)
    component.setData(b'''import QtQuick
import QtQuick.Controls.Basic
import "."
ApplicationWindow {
    width: 1260; height: 700; visible: true; color: Theme.window
    CreateVideoPage { anchors.fill: parent }
    Loader { id: batchSettingsLoader; active: false; sourceComponent: BatchSettingsDialog {} }
    function openBatchSettings() {
        batchSettingsLoader.active = true;
        batchSettingsLoader.item.open();
    }
}
''', QUrl.fromLocalFile(str(qml_dir / "AutoWorkspaceTest.qml")))
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    QTest.qWait(140)
    try:
        media = window.findChild(QQuickItem, "autoSourceMediaPanel")
        settings = window.findChild(QQuickItem, "autoDubbingSetupPanel")
        picker = window.findChild(QObject, "autoPreviewViewPicker")
        player = window.findChild(QObject, "autoVideoPreviewPlayer")
        assert picker.property("visible") and player.property("source") == source
        for _ in range(50):
            if player.property("inlineFrameReady") and not player.property("priming"):
                break
            QTest.qWait(50)
        assert player.property("inlineFrameReady") and not player.property("playing")
        transport = player.findChild(QObject, "sourcePreviewTransport")
        media_player = player.findChild(QObject, "sourcePreviewMediaPlayer")
        assert QMetaObject.invokeMethod(transport, "seekByRequested", Qt.DirectConnection, Q_ARG(float, 15.0))
        for _ in range(50):
            QTest.qWait(30)
            if media_player.property("position") == 15_000 and not player.property("priming"):
                break
        assert media_player.property("position") == 15_000 and not player.property("playing")
        assert QMetaObject.invokeMethod(transport, "speedRequested", Qt.DirectConnection, Q_ARG(float, 1.5))
        assert media_player.property("playbackRate") == 1.5
        frame_width = player.property("videoRect").width()
        assert frame_width > 0
        assert QMetaObject.invokeMethod(transport, "zoomRequested", Qt.DirectConnection, Q_ARG(float, 150.0))
        assert player.property("videoRect").width() == pytest.approx(frame_width * 1.5)
        view_result = window.findChild(QObject, "autoViewResultButton")
        assert view_result.property("visible")
        assert not window.findChild(QObject, "autoProcessButton").property("visible")
        assert QMetaObject.invokeMethod(view_result, "clicked", Qt.DirectConnection)
        for _ in range(50):
            if player.property("source") == result and player.property("inlineFrameReady"):
                break
            QTest.qWait(50)
        assert player.property("source") == result and player.property("inlineFrameReady")
        assert not player.property("playing")
        backend.setProperty("selectedVideoId", "auto-2")
        QTest.qWait(45)
        assert player.property("source") == source and picker.property("currentValue") == "source"

        export = window.findChild(QObject, "autoSrtExportButton")
        backend.setProperty("videoExportBusy", batch)
        backend.setProperty("isProcessing", batch)
        assert export.property("visible")
        assert export.property("enabled")
        assert QMetaObject.invokeMethod(export, "clicked", Qt.DirectConnection)
        for _ in range(30):
            dialog = window.findChild(QObject, "autoSrtExportDialog")
            if dialog is not None and dialog.property("opened"):
                break
            QTest.qWait(30)
        assert dialog is not None and dialog.property("opened"), warnings
        assert dialog.findChild(QObject, "confirmSrtExport").property("enabled")
        assert QMetaObject.invokeMethod(dialog, "close", Qt.DirectConnection)
        QTest.qWait(170)

        checkbox = window.findChild(QQuickItem, "autoReviewBeforeVoice")
        voice = window.findChild(QQuickItem, "autoVoiceSettingsHeader")
        visual = window.findChild(QQuickItem, "autoVisualSettingsHeader")
        audio = window.findChild(QQuickItem, "autoAudioSettingsHeader")
        form = window.findChild(QQuickItem, "autoProcessingSettingsForm")
        inspector = window.findChild(QQuickItem, "autoWorkspaceSettingsScroll")

        def click(item):
            assert item.isVisible() and item.isEnabled(), item.objectName()
            point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
            QTest.qWait(65)

        def visual_item(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                match = visual_item(child, name)
                if match is not None:
                    return match
            return None

        assert not checkbox.property("visible") and form.property("openSection") == ""
        assert visual_item(window.contentItem(), "autoCoverMode_keep") is None
        assert media.width() > settings.width() and media.height() > 350
        if os.getenv("HAIZFLOW_TEST_ENGLISH"):
            assert visual.property("text") == "Subtitles & picture"
        click(visual)
        assert visual.property("expanded") and not voice.property("expanded")
        for mode in ("keep", "blur", "patch"):
            still = visual_item(window.contentItem(), "autoCoverStill_" + mode)
            assert still is not None and still.property("loaded")
            assert still.property("source").fileName() == "auto-cover-" + mode + ".jpg"
        assert not window.findChild(QObject, "sourceCoverButton").property("visible")
        blur = visual_item(window.contentItem(), "autoCoverMode_blur")
        blur.forceActiveFocus()
        QTest.qWait(45)
        QTest.keyClick(window, Qt.Key_Space)
        QTest.qWait(65)
        assert blur.property("checked") and backend.property("capturedCover") == "blur", warnings
        assert window.findChild(QObject, "sourceCoverButton").property("visible")
        assert backend.property("processCount") == 0
        if os.getenv("HAIZFLOW_UI_PREVIEWS"):
            inspector.setProperty("contentY", 0)
            QTest.qWait(65)
            assert window.grabWindow().save(str(Path(os.environ["HAIZFLOW_UI_PREVIEWS"]) / "auto-cover-options.png"))
        patch_option = visual_item(window.contentItem(), "autoCoverMode_patch")
        keep = visual_item(window.contentItem(), "autoCoverMode_keep")
        click(patch_option)
        assert patch_option.property("checked") and backend.property("capturedCover") == "patch"
        click(keep)
        assert keep.property("checked") and backend.property("capturedCover") == "keep"
        assert not window.findChild(QObject, "sourceCoverButton").property("visible")
        assert backend.property("processCount") == 0
        inspector.setProperty("contentY", 0)
        click(voice)
        assert checkbox.property("enabled")
        assert checkbox.property("visible") and not visual.property("expanded") and not audio.property("expanded")
        assert visual_item(window.contentItem(), "autoCoverMode_keep") is None
        checkbox.forceActiveFocus()
        QTest.qWait(45)
        click(checkbox)
        assert backend.property("workflowMode") == "review", warnings
        assert backend.property("capturedVideo") == "auto-2" and backend.property("capturedMode") == "review"
        backend.setProperty("selectedStatus", "awaiting_review")
        backend.setProperty("hasSelectedOutput", False)
        QTest.qWait(25)
        assert not checkbox.property("enabled")
        assert not picker.property("visible") and export.property("visible")
        assert window.findChild(QObject, "autoReviewButton").property("visible")
        assert not view_result.property("visible")

        assert media.mapToScene(QPointF()).x() < settings.mapToScene(QPointF()).x()
        window.setWidth(760)
        window.setHeight(610)
        QTest.qWait(90)
        scroll = window.findChild(QObject, "autoWorkspaceScroll")
        assert media.mapToScene(QPointF()).y() < settings.mapToScene(QPointF()).y()
        assert scroll.property("contentHeight") > scroll.property("availableHeight")
        assert settings.width() <= scroll.property("availableWidth") + 1
        assert scroll.property("interactive") and not inspector.property("interactive")
        backend.setProperty("selectedVideoId", "auto-3")
        QTest.qWait(50)
        assert form.property("openSection") == ""
        if batch:
            assert QMetaObject.invokeMethod(window, "openBatchSettings", Qt.DirectConnection)
            QTest.qWait(180)
            dialog = window.findChild(QObject, "batchSettingsDialog")
            tabs = dialog.findChild(QObject, "batchSettingsSections")
            assert dialog.property("activeSection") == "voice"
            tabs.activated.emit("visual")
            QTest.qWait(90)
            for mode in ("keep", "blur", "patch"):
                still = visual_item(window.contentItem(), "autoCoverStill_" + mode)
                assert still is not None and still.property("loaded")
            if os.getenv("HAIZFLOW_TEST_BATCH_SCREENSHOTS"):
                assert window.grabWindow().save(str(directory / "batch-settings-visual.png"))
            patch = visual_item(window.contentItem(), "autoCoverMode_patch")
            patch.clicked.emit()
            assert dialog.property("draftRemoveOriginalSubtitles")
            assert dialog.property("draftOriginalSubtitleRemovalMode") == "patch"
            assert not backend.property("removeOriginalSubtitles")
            tabs.activated.emit("audio")
            QTest.qWait(70)
            music = dialog.findChild(QObject, "processingMusicButton")
            assert music.property("visible")
            apply = dialog.findChild(QObject, "applyBatchSettingsButton")
            apply_all = dialog.findChild(QObject, "applyAllBatchSettingsButton")
            music.libraryChosen.emit(source.toLocalFile())
            assert dialog.property("musicExtractionPending")
            assert not apply.property("enabled")
            assert not apply_all.property("enabled")
            backend.batchBackgroundMusicFileReady.emit("another-project", "wrong.flac")
            assert dialog.property("draftBackgroundMusicPath") == ""
            backend.batchBackgroundMusicFileReady.emit("auto", "draft.flac")
            backend.setProperty("backgroundMusicImportBusy", False)
            backend.backgroundMusicImportChanged.emit()
            assert dialog.property("draftBackgroundMusicPath") == "draft.flac"
            assert backend.property("backgroundMusicPath") == ""
            assert backend.property("batchApplyCalls") == 0 and apply.property("enabled")
            apply.clicked.emit()
            QTest.qWait(90)
            assert not dialog.property("visible")
            assert backend.property("batchApplyCalls") == 1 and not backend.property("batchApplyAll")
            assert backend.property("appliedBatchValues").toVariant()["backgroundMusicPath"] == "draft.flac"
            backend.setProperty("batchOverrides", [{"videoId": "auto-3", "fileName": "Video mẫu.mp4"}])
            assert QMetaObject.invokeMethod(window, "openBatchSettings", Qt.DirectConnection)
            QTest.qWait(90)
            assert dialog.property("activeSection") == "voice"
            assert not apply.property("enabled") and apply_all.property("enabled")
            apply_all.clicked.emit()
            assert backend.property("batchApplyCalls") == 2 and backend.property("batchApplyAll")
        qml_errors = [message for message in warnings if "Unable to assign" in message
                      or "Binding loop" in message or "ReferenceError" in message]
        assert not qml_errors, "\n".join(qml_errors)
    finally:
        window.close()
        app.processEvents()


if __name__ == "__main__":
    exercise(Path(sys.argv[1]), bool(int(sys.argv[2])))
