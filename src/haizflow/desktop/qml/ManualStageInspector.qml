pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

InspectorPanel {
    id: root

    property int currentStage: 0
    property var toolModel: []
    property string pendingSettingsVideoId: ""
    property var subtitleSegments: []
    property int selectedSubtitleIndex: -1
    property int currentSubtitleIndex: -1
    property real playheadSeconds: 0
    property var selectedEditorClip: ({})
    property var audioClips: []
    property var audioTracks: []
    property bool audioImportEnabled: false
    signal audioSourceRequested(string kind)
    signal audioClipRequested(string clipId)
    signal audioClipRemoveRequested(string clipId)
    signal audioClipSettingsEdited(string clipId, var values)
    property var clipVolumeEditable: null
    property var subtitleDrafts: ({})
    property var ocrRegionDraft: null
    property int ocrPointDraftTime: -1
    property bool ocrComparing: false
    property bool ocrComparisonEnabled: false
    signal ocrCompareRequested()
    property var ocrLayers: []
    property string ocrOwner: ""
    signal ocrBlurPreviewed(string clipId, int strength)
    signal ocrBlurCommitted(string clipId, int strength)
    property bool maskLayerEnabled: false
    signal maskLayerRequested(string mode)
    property var selectedOcrLayer: ({})
    property var ocrModeDrafts: ({})
    readonly property bool liveOcrSelected: Boolean(selectedOcrLayer.live_blur)
        && (ocrModeDrafts[selectedOcrLayer.clip_id] || selectedOcrLayer.mode) === "blur"
    signal ocrLayerSelected(string clipId)
    signal ocrModeDraftRequested(string clipId, string mode)
    property var exportPreflight: ({ "canExport": false, "issues": [],
        "requiredBytes": 0, "availableBytes": 0 })
    readonly property var toolIds: [
        "source", "translation", "subtitle", "image", "voice", "audio", "export", "watermark"
    ]
    readonly property string toolId: toolIds[Math.max(0, Math.min(currentStage, toolIds.length - 1))]
    readonly property var toolState: currentStage === 7
        ? ({label: qsTr("Watermark"), state: "ready", canRun: false})
        : currentStage >= 0 && currentStage < toolModel.length
        ? Object.assign({}, toolModel[currentStage], currentStage === 3 ? {label: qsTr("Che phụ đề")} : {}) : ({
            "label": "", "state": "blocked", "canRun": false,
            "blockedReason": "", "cacheHit": false, "progress": 0
        })
    readonly property bool editable: AppController.canEditSelectedVideo && AppController.hasSelectedVideo
    readonly property bool taskQueued: AppController.isSelectedVideoQueued
    readonly property bool taskProcessing: AppController.isSelectedVideoProcessing
    readonly property bool taskPaused: AppController.selectedStatus === "paused" && !taskQueued
    readonly property bool taskBelongsToTool: AppController.manualTargetTool === toolId
        || (toolId === "source" && AppController.manualTargetTool === "separation")
    readonly property bool hasPublishedVoice: Boolean(stateForTool("voice").hasPublishedArtifact)
    readonly property var selectedSubtitle: selectedSubtitleIndex >= 0
        && selectedSubtitleIndex < subtitleSegments.length
        ? subtitleSegments[selectedSubtitleIndex] : null
    readonly property ManualSubtitleEditorDialog subtitleEditorDialog:
        subtitleEditorDialogLoader.item as ManualSubtitleEditorDialog
    readonly property bool expandedSubtitleEditorVisible: subtitleEditorDialog !== null
        && subtitleEditorDialog.visible
    readonly property real panelBodyHeight: inspectorScroll.height

    signal subtitleSelected(int index)
    signal subtitleDialogSelectionRequested(int index)
    signal subtitleEditorClosed()
    signal sourceLinkRequested()
    signal settingsCommitted()
    signal exportRequested()
    signal editorSeekRequested(real seconds)
    signal toolSelected(int index)
    signal ocrRegionApplied(string clipId)
    signal ocrRegionDraftRequested(var region)
    signal ocrRegionDiscardRequested()

    function applyImageTreatment() {
        if (stageLoader.status !== Loader.Ready || !root.editable || root.taskQueued || root.liveOcrSelected)
            return false;
        const imagePane = stageLoader.item as ManualImageToolPanel;
        const clipId = String(root.selectedOcrLayer.clip_id || "ocr-source-region");
        if (!imagePane || !imagePane.applyTreatment())
            return false;
        root.ocrRegionApplied(clipId);
        root.settingsCommitted();
        return true;
    }

    function restoreDetectedOcrRegion() {
        if (!root.editable || root.taskQueued || !AppController.setOriginalSubtitleRegion({}))
            return false;
        root.ocrRegionApplied("ocr-source-region");
        root.settingsCommitted();
        return true;
    }

    function dismissTextEditor() {
        if (stageLoader.status === Loader.Ready && root.toolId === "subtitle")
            (stageLoader.item as ManualSubtitleToolPanel).dismissEditor();
        if (subtitleEditorDialogLoader.status === Loader.Ready
                && root.subtitleEditorDialog !== null)
            root.subtitleEditorDialog.closeEditor();
    }
    function focusTextEditor() {
        if (root.toolId === "subtitle" && root.selectedSubtitle && stageLoader.status === Loader.Ready)
            (stageLoader.item as ManualSubtitleToolPanel).focusEditor();
    }
    function showSubtitleStyle() {
        if (root.toolId === "subtitle" && stageLoader.status === Loader.Ready)
            (stageLoader.item as ManualSubtitleToolPanel).currentTab = "style";
    }
    function openExpandedTextEditor(findReplace) {
        if (root.toolId === "subtitle" && root.selectedSubtitle) {
            const segmentId = String(root.selectedSubtitle.segment_id || "");
            if (stageLoader.status === Loader.Ready)
                (stageLoader.item as ManualSubtitleToolPanel).dismissEditor();
            Qt.callLater(function() {
                if (root.toolId !== "subtitle" || !root.selectedSubtitle
                        || String(root.selectedSubtitle.segment_id || "") !== segmentId)
                    return;
                subtitleEditorDialogLoader.invoke("openForSelection", []);
                subtitleEditorDialogLoader.invoke("showFindReplace", [findReplace]);
            });
        }
    }

    function rememberSubtitleDraft(segmentId, text, revision) {
        if (!segmentId)
            return;
        // Draft keystrokes stay in this inspector and must not invalidate QML
        // bindings or the preview scene on every input-method composition.
        subtitleDrafts[segmentId] = { "text": text, "revision": revision };
    }

    function clearSubtitleDraft(segmentId) {
        if (!segmentId || subtitleDrafts[segmentId] === undefined)
            return;
        delete subtitleDrafts[segmentId];
    }

    title: String(toolState.label || "")
    showTitle: false
    padding: Theme.space16
    border.width: 0
    radius: 0
    onCurrentStageChanged: {
        inspectorScroll.contentY = 0;
        if (root.toolId === "export")
            root.refreshExportPreflight();
    }
    Component.onCompleted: {
        if (root.toolId === "export")
            root.refreshExportPreflight();
    }

    function formatBytes(value) {
        const bytes = Math.max(0, Number(value || 0));
        if (bytes >= 1073741824)
            return (bytes / 1073741824).toFixed(1) + " GiB";
        if (bytes >= 1048576)
            return Math.round(bytes / 1048576) + " MiB";
        return Math.round(bytes / 1024) + " KiB";
    }

    function refreshExportPreflight() {
        if (root.toolId === "export" && AppController.hasSelectedVideo)
            exportPreflightTimer.restart();
    }

    Timer {
        id: exportPreflightTimer
        interval: 120
        onTriggered: {
            if (root.visible && root.toolId === "export" && AppController.hasSelectedVideo)
                root.exportPreflight = AppController.manualExportPreflight();
        }
    }

    Component.onDestruction: {
        // Persist the latest control value when navigation tears down this
        // inspector before the short settings debounce has elapsed.
        if (settingsSaveTimer.running && pendingSettingsVideoId.length > 0) {
            settingsSaveTimer.stop();
            AppController.persistVideoSettingsFor(pendingSettingsVideoId);
            pendingSettingsVideoId = "";
        }
    }

    function scheduleSave() {
        if (!AppController.hasSelectedVideo || AppController.isSelectedVideoQueued)
            return;
        pendingSettingsVideoId = AppController.selectedVideoId;
        AppController.captureVideoSettingsDraft(pendingSettingsVideoId);
        settingsSaveTimer.restart();
    }

    function saveNow() {
        settingsSaveTimer.stop();
        if (AppController.hasSelectedVideo) {
            AppController.captureVideoSettingsDraft(AppController.selectedVideoId);
            AppController.persistVideoSettingsFor(AppController.selectedVideoId);
            settingsCommitted();
        }
        pendingSettingsVideoId = "";
    }

    function runLabel() {
        if (toolId === "translation") return toolState.cacheHit ? qsTr("Nhận dạng & dịch lại") : qsTr("Nhận dạng & dịch");
        if (toolId === "image") return qsTr("Áp dụng");
        if (toolId === "voice") return toolState.cacheHit ? qsTr("Tạo lại giọng") : qsTr("Tạo giọng");
        if (toolId === "audio") return toolState.cacheHit ? qsTr("Tạo lại bản phối") : qsTr("Tạo bản phối");
        if (toolId === "export") return toolState.cacheHit ? qsTr("Xuất lại video") : qsTr("Xuất video");
        return qsTr("Chạy công cụ");
    }

    function openVoiceDialog(segmentId) {
        const current = root.currentSubtitleIndex >= 0 && root.currentSubtitleIndex < root.subtitleSegments.length
            ? root.subtitleSegments[root.currentSubtitleIndex] : null;
        const configuration = AppController.manualVoiceConfiguration(segmentId
            || (current ? String(current.segment_id || "") : ""), true);
        voiceDialogLoader.invoke("openForVoice", [
            Boolean(configuration.hasPublishedVoice),
            Object.assign({}, configuration, {singleSentence: Boolean(segmentId)})
        ]);
    }

    function setAudioLevel(trackId, value) {
        if (!root.canSetAudioLevel(trackId))
            return;
        if (trackId === "source-audio")
            AppController.originalVolume = value;
        else if (trackId === "voice" && root.hasPublishedVoice)
            AppController.ttsVolume = value;
        else
            return;
        root.scheduleSave();
    }

    function canSetAudioLevel(trackId) {
        return root.editable && !root.taskQueued && !root.audioTracks.some(track => track.track_id === trackId && track.locked);
    }

    function openBackgroundMusicLinkDialog() {
        backgroundMusicLinkDialogLoader.invoke("openForTimeline", [Math.round(root.playheadSeconds * 1000)]);
    }

    function stateForTool(requestedToolId) {
        for (let index = 0; index < root.toolModel.length; ++index) {
            const item = root.toolModel[index]
            if (String(item.toolId || "") === requestedToolId)
                return item
        }
        return {}
    }

    function hasCurrentCache(requestedToolId) {
        return Boolean(stateForTool(requestedToolId).cacheHit)
    }

    Text {
        Layout.fillWidth: true
        text: String(root.toolState.label || "")
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.section
        font.weight: Font.DemiBold
        textFormat: Text.PlainText
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        color: Theme.divider
    }

    UserErrorNotice {
        Layout.fillWidth: true
        title: qsTr("Xử lý chưa hoàn tất")
        details: root.toolState.state === "error" ? String(root.toolState.errorMessage || qsTr("Tác vụ gặp lỗi.")) : ""
        logText: AppController.logs
        occurrenceKey: String(AppController.selectedProjectFailureRevision || "")
        notificationHandler: function(title, detail, logText) {
            AppController.presentSelectedProjectFailure(title, detail, logText);
        }
    }

    Flickable {
        id: inspectorScroll
        objectName: "manualInspectorScroll"

        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 0
        contentWidth: width
        contentHeight: stageLoader.height
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        Loader {
            id: stageLoader
            objectName: "manualInspectorStageLoader"
            width: inspectorScroll.width
            sourceComponent: [
                sourceInspectorComponent,
                translationInspectorComponent,
                subtitleInspectorComponent,
                imageInspectorComponent,
                voiceInspectorComponent,
                audioInspectorComponent,
                exportInspectorComponent,
                watermarkInspectorComponent
            ][root.currentStage]
        }

        Component {
            id: sourceInspectorComponent
            ManualSourceToolPanel { inspector: root }
        }

        Component {
            id: translationInspectorComponent
            ManualTranslationToolPanel { inspector: root }
        }

        Component {
            id: subtitleInspectorComponent
            ManualSubtitleToolPanel { inspector: root }
        }

        Component {
            id: imageInspectorComponent
            ManualImageToolPanel { inspector: root }
        }

        Component {
            id: watermarkInspectorComponent
            ManualWatermarkToolPanel { inspector: root }
        }

        Component {
            id: voiceInspectorComponent
            ManualVoiceToolPanel { inspector: root }
        }

        Component {
            id: audioInspectorComponent
            ManualAudioToolPanel { inspector: root }
        }

        Component {
            id: exportInspectorComponent
            ManualExportToolPanel { inspector: root }
        }

        ScrollBar.vertical: ScrollBar {
            policy: inspectorScroll.contentHeight > inspectorScroll.height
                ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
        }
    }

    ColumnLayout {
        id: actionFooter
        objectName: "manualInspectorActionFooter"

        Layout.fillWidth: true
        Layout.fillHeight: false
        Layout.preferredHeight: implicitHeight
        Layout.maximumHeight: implicitHeight
        visible: (
            (root.taskBelongsToTool && (root.taskQueued || root.taskPaused))
            || ["translation", "image", "voice", "export"].indexOf(root.toolId) >= 0)
        spacing: Theme.space8

        ColumnLayout {
            Layout.fillWidth: true
            visible: root.taskQueued && root.taskBelongsToTool
            ManualToolProgress {
                Layout.fillWidth: true
                status: AppController.selectedStatus
                stepId: AppController.selectedStepId
                detail: I18n.progressDetail(
                    AppController.selectedProgressDetail || AppController.selectedStep
                )
                progress: AppController.selectedProgress
            }
        }

        Text {
            Layout.fillWidth: true
            visible: !root.toolState.canRun && String(root.toolState.blockedReason || "").length > 0
            text: String(root.toolState.blockedReason || "")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
        }

        Text {
            Layout.fillWidth: true
            visible: root.taskPaused && root.taskBelongsToTool
            text: qsTr("Kết quả đã hoàn thành được giữ lại. Bạn có thể tiếp tục hoặc dùng công cụ khác.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8

            DeferredActionButton {
                objectName: "manualRestartToolButton"
                Layout.fillWidth: true
                visible: root.taskPaused && root.taskBelongsToTool
                readyText: qsTr("Chạy lại")
                variant: "secondary"
                actionEnabled: !root.taskQueued && !AppController.isSwitchingProcessingDevice
                actionContext: ({ videoId: AppController.selectedVideoId, toolId: root.toolId,
                    targetTool: AppController.manualTargetTool })
                onExecute: context => {
                    if (!context || context.videoId !== AppController.selectedVideoId
                            || context.toolId !== root.toolId || context.targetTool !== AppController.manualTargetTool
                            || !root.taskPaused || !root.taskBelongsToTool)
                        return;
                    root.saveNow();
                    AppController.restartManualTool(context.targetTool);
                }
            }

            DeferredActionButton {
                objectName: "manualResumeToolButton"
                Layout.fillWidth: true
                visible: (root.taskBelongsToTool && (root.taskQueued || root.taskPaused))
                    || (["translation", "image", "export"].indexOf(root.toolId) >= 0
                        && (root.toolId !== "image" || !root.liveOcrSelected))
                readyText: root.taskProcessing && root.taskBelongsToTool ? qsTr("Tạm dừng")
                    : root.taskQueued && root.taskBelongsToTool ? qsTr("Hủy tác vụ")
                    : root.taskPaused && root.taskBelongsToTool ? qsTr("Tiếp tục") : root.runLabel()
                iconName: root.taskProcessing && root.taskBelongsToTool ? "pause"
                    : root.taskQueued && root.taskBelongsToTool ? "stop" : "play"
                variant: (root.taskProcessing || root.taskQueued) && root.taskBelongsToTool
                    ? "danger" : "primary"
                actionEnabled: root.taskProcessing && root.taskBelongsToTool
                    || root.taskQueued && root.taskBelongsToTool
                    || root.taskPaused && root.taskBelongsToTool
                    || (root.editable && !root.taskQueued && (root.toolId === "image" || root.toolState.canRun)
                        && (root.toolId !== "export" || Boolean(root.exportPreflight.canExport)))
                actionContext: ({ videoId: AppController.selectedVideoId, toolId: root.toolId,
                    intent: (root.taskProcessing || root.taskQueued) && root.taskBelongsToTool ? "pause"
                        : root.taskPaused && root.taskBelongsToTool ? "resume" : "run" })
                onExecute: context => {
                    if (!context || context.videoId !== AppController.selectedVideoId || context.toolId !== root.toolId)
                        return;
                    if (context.intent === "pause" && (root.taskProcessing || root.taskQueued) && root.taskBelongsToTool)
                        AppController.cancelManualTool(AppController.manualTargetTool);
                    else if (context.intent === "resume" && root.taskPaused && root.taskBelongsToTool)
                        AppController.resumeSelectedVideo();
                    else if (context.intent === "run" && !root.taskProcessing && !root.taskQueued) {
                        if (root.toolId === "image") {
                            root.applyImageTreatment();
                            return;
                        }
                        root.saveNow();
                        if (root.toolId === "export") {
                            root.refreshExportPreflight();
                            AppController.requestVideoExport();
                            return;
                        }
                        const started = AppController.runManualTool(root.toolId);
                        if (root.toolId === "export" && started)
                            root.exportRequested();
                    }
                }
            }
        }
    }

    Timer {
        id: settingsSaveTimer
        interval: 450
        repeat: false
        onTriggered: {
            AppController.persistVideoSettingsFor(root.pendingSettingsVideoId);
            root.pendingSettingsVideoId = "";
            if (root.toolId !== "translation" && root.toolId !== "voice")
                root.settingsCommitted();
        }
    }

    Connections {
        target: AppController
        function onSourceReplacementRequested(videoId) {
            if (videoId !== AppController.selectedVideoId)
                return;
            settingsSaveTimer.stop();
            root.pendingSettingsVideoId = "";
            root.subtitleDrafts = ({});
        }
        function onSelectedVideoChanged() {
            if (settingsSaveTimer.running && root.pendingSettingsVideoId !== AppController.selectedVideoId) {
                settingsSaveTimer.stop();
                AppController.persistVideoSettingsFor(root.pendingSettingsVideoId);
                root.pendingSettingsVideoId = "";
            }
            if (root.toolId === "export")
                root.refreshExportPreflight();
        }
    }

    Connections {
        target: AppController.manualEditorDocumentModel
        function onChanged() {
            if (root.toolId === "export")
                root.refreshExportPreflight();
        }
    }

    LazyDialogLoader {
        id: subtitleEditorDialogLoader
        parent: root
        sourceComponent: Component {
            ManualSubtitleEditorDialog {
                segment: root.selectedSubtitle
                selectedIndex: root.selectedSubtitleIndex
                segmentCount: root.subtitleSegments.length
                hasInitialDraft: root.subtitleDrafts[segmentId] !== undefined
                initialDraftText: hasInitialDraft
                    ? String(root.subtitleDrafts[segmentId].text || "") : ""
                onPreviousRequested: root.subtitleDialogSelectionRequested(root.selectedSubtitleIndex - 1)
                onNextRequested: root.subtitleDialogSelectionRequested(root.selectedSubtitleIndex + 1)
                onSelectionRequested: function(index) { root.subtitleDialogSelectionRequested(index); }
                onCommitRequested: function(id, text, version, request) {
                    AppController.saveManualSubtitleText(id, text, version, request);
                }
                onDraftChanged: function(id, text, version) {
                    root.rememberSubtitleDraft(id, text, version);
                }
                onDraftCleared: function(id) { root.clearSubtitleDraft(id); }
                onDeleteRequested: function(id) {
                    AppController.deleteSubtitleSegment(id);
                }
                onEditingClosed: {
                    if (root.toolId === "subtitle" && stageLoader.status === Loader.Ready)
                        (stageLoader.item as ManualSubtitleToolPanel).reloadText();
                    root.subtitleEditorClosed();
                }
                onClosed: subtitleEditorDialogLoader.release()
            }
        }
    }
    LazyDialogLoader {
        id: voiceDialogLoader
        parent: root
        sourceComponent: Component {
            ManualVoiceDialog {
                onConfirmed: function(provider, voice, scope, segmentId, speakerMode, segmentIds) {
                    if (AppController.configureAndRunManualVoice(
                            provider, voice, scope, segmentId, speakerMode, segmentIds))
                        root.settingsCommitted();
                }
                onCloneRequested: voiceCloneDialogLoader.invoke("openForSelectedVideo", [])
                onClosed: voiceDialogLoader.release()
            }
        }
    }
    LazyDialogLoader {
        id: backgroundMusicLinkDialogLoader
        parent: root
        sourceComponent: Component { BackgroundMusicLinkDialog { onClosed: backgroundMusicLinkDialogLoader.release() } }
    }
    LazyDialogLoader {
        id: voiceCloneDialogLoader
        parent: root
        sourceComponent: Component {
            VoiceCloneDialog {
                preferredProvider: (voiceDialogLoader.item as ManualVoiceDialog)
                    ? (voiceDialogLoader.item as ManualVoiceDialog).draftProvider : AppController.ttsProvider
                onReferenceAccepted: function(path) {
                    // qmllint disable missing-property
                    if (voiceDialogLoader.status === Loader.Ready && voiceDialogLoader.item)
                        voiceDialogLoader.item.selectCloneReference();
                    // qmllint enable missing-property
                }
                onClosed: voiceCloneDialogLoader.release()
            }
        }
    }
}
