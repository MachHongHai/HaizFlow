pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

InspectorPanel {
    id: root
    property string pendingSettingsVideoId: ""
    property real settingsViewportHeight: 540
    readonly property string workspaceOwner: JSON.stringify([
        AppController.projectKey, AppController.selectedVideoId, AppController.selectedVideoSourceKey
    ])

    title: qsTr("Cài đặt xử lý")
    showTitle: false

    onWorkspaceOwnerChanged: {
        for (const loader of [subtitlePreviewDialogLoader, watermarkDialogLoader, audioMixDialogLoader, backgroundMusicLinkDialogLoader]) {
            if (loader && loader.status === Loader.Ready && loader.item)
                loader.item.close()
            else if (loader && loader.active)
                loader.release()
        }
    }

    function scheduleVideoSettingsSave() {
        if (AppController.hasSelectedVideo && !AppController.isSelectedVideoQueued) {
            pendingSettingsVideoId = AppController.selectedVideoId
            AppController.captureVideoSettingsDraft(pendingSettingsVideoId)
            videoSettingsSaveTimer.restart()
        }
    }

        ProcessingSettingsForm {
            id: settingsForm
            objectName: "autoProcessingSettingsForm"
            compactWorkspace: true
            workspaceOwner: root.workspaceOwner
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: implicitHeight
            Layout.alignment: Qt.AlignTop
            availableHeight: Math.max(0, root.settingsViewportHeight - root.padding * 2)
            editable: AppController.canEditSelectedVideo
                && !(AppController.isSelectedBatchVideo && AppController.selectedStatus === "awaiting_review")
            showReviewOption: true
            reviewEditable: editable && AppController.selectedStatus !== "awaiting_review"
            reviewEnabled: AppController.workflowMode === "review"
            onReviewEdited: enabled => {
                AppController.workflowMode = enabled ? "review" : "A";
                root.scheduleVideoSettingsSave();
            }
            cpuOnly: AppController.cpuOnly
            hasSource: AppController.videoPath.length > 0
            musicEditable: editable && hasSource && !AppController.selectedVideoExportActive
                && !AppController.backgroundMusicImportBusy && !AppController.mediaImportBusy
            extractingMusic: hasSource && String(AppController.backgroundMusicExtractionVideoId || "") === AppController.selectedVideoId
            showCloneAction: AppController.ttsProvider.indexOf("omnivoice") === 0
                || AppController.ttsProvider.indexOf("vieneu") === 0
            speechRecognitionModel: AppController.speechRecognitionModel
            translationModel: AppController.translationModel
            translationReasoningEffort: AppController.translationReasoningEffort
            onTranslationReasoningEdited: function(value) {
                AppController.translationReasoningEffort = value;
                root.scheduleVideoSettingsSave();
            }
            geminiInstructions: AppController.geminiTranslationInstructions
            geminiGlossary: AppController.geminiTranslationGlossary
            geminiStyle: AppController.geminiTranslationStyle
            geminiGuidanceSaveHandler: function(instructions, glossary, style, sourceKey) {
                return AppController.saveGeminiTranslationGuidance(AppController.projectKey,
                    AppController.selectedVideoId, instructions, glossary, style, sourceKey);
            }
            speechRecognitionOptions: AppController.speechRecognitionModelOptions
            speechRecognitionIndex: AppController.speechRecognitionModelIndex
            targetLanguage: AppController.targetLanguage
            targetLanguageOptions: AppController.targetLanguageOptions
            ttsProvider: AppController.ttsProvider
            ttsProviderOptions: AppController.ttsProviderOptions
            ttsProviderIndex: AppController.ttsProviderIndex
            ttsVoice: AppController.ttsVoice
            ttsVoiceOptions: AppController.ttsVoiceOptions
            voicePreviewSource: AppController.audioPreviewSource
            voicePreviewState: AppController.audioPreviewState
            speakerMode: AppController.speakerMode
            removeOriginalSubtitles: AppController.removeOriginalSubtitles
            subtitleRemovalMode: AppController.originalSubtitleRemovalMode
            enableAudioSeparation: AppController.enableAudioSeparation
            outputFormat: AppController.outputFormat
            outputSpeed: AppController.outputSpeed
            onOutputSpeedEdited: function(value) { AppController.outputSpeed = value; root.scheduleVideoSettingsSave(); }
            onOutputFormatEdited: function(value) { AppController.outputFormat = value; root.scheduleVideoSettingsSave(); }
            backgroundMusicPath: AppController.backgroundMusicPath
            watermarkText: AppController.watermarkText
            watermarkKind: AppController.watermarkKind
            watermarkImagePath: AppController.watermarkImagePath
            watermarkVideoPath: AppController.watermarkVideoPath
            backgroundMusicLoop: AppController.backgroundMusicLoop
            audioDuckingEnabled: AppController.audioDuckingEnabled
            audioDuckingReductionDb: AppController.audioDuckingReductionDb

            onBackgroundMusicLoopEdited: function(value) { AppController.backgroundMusicLoop = value; root.scheduleVideoSettingsSave() }
            onAudioDuckingEdited: function(value) { AppController.audioDuckingEnabled = value; root.scheduleVideoSettingsSave() }
            onAudioDuckingReductionEdited: function(value) { AppController.audioDuckingReductionDb = value; root.scheduleVideoSettingsSave() }

            onSpeechRecognitionEdited: function(value) { AppController.speechRecognitionModel = value; root.scheduleVideoSettingsSave() }
            onTranslationModelEdited: function(value) {
                AppController.translationModel = value
                if (AppController.translationModel === value)
                    root.scheduleVideoSettingsSave()
            }
            onTargetLanguageEdited: function(value) { AppController.targetLanguage = value; root.scheduleVideoSettingsSave() }
            onTtsProviderEdited: function(value) { AppController.ttsProvider = value; root.scheduleVideoSettingsSave() }
            onTtsVoiceEdited: function(value) { AppController.ttsVoice = value; root.scheduleVideoSettingsSave() }
            onTtsVoicePreviewRequested: function(value) {
                AppController.previewVoiceSample(AppController.ttsProvider, value, AppController.targetLanguage)
            }
            onCloneVoiceRequested: voiceCloneDialogLoader.invoke("openForSelectedVideo", [])
            onSpeakerModeEdited: function(value) { AppController.speakerMode = value; root.scheduleVideoSettingsSave() }
            onRemoveOriginalSubtitlesEdited: function(value) { AppController.removeOriginalSubtitles = value; root.scheduleVideoSettingsSave() }
            onSubtitleRemovalModeEdited: function(value) { AppController.originalSubtitleRemovalMode = value; root.scheduleVideoSettingsSave() }
            onCoverModeEdited: mode => {
                if (mode !== "keep")
                    AppController.originalSubtitleRemovalMode = mode
                AppController.removeOriginalSubtitles = mode !== "keep"
                root.scheduleVideoSettingsSave()
            }
            onSourceCoverRequested: sourceCoverDialogLoader.invoke("openForSource", [
                AppController.sourceCoverPreviewMedia(AppController.selectedVideoId),
                AppController.originalSubtitleRegionOverride])
            onSubtitleLayoutRequested: subtitlePreviewDialogLoader.invoke("openWithLayout", [
                AppController.subtitleFontSize,
                AppController.subtitlePositionXPercent,
                AppController.subtitlePositionYPercent,
                AppController.subtitleBoxWidthPercent,
                AppController.subtitleBoxHeightPercent])
            onAudioSeparationEdited: function(value) { AppController.enableAudioSeparation = value; root.scheduleVideoSettingsSave() }
            onAudioMixRequested: audioMixDialogLoader.invoke("open", [])
            onBackgroundMusicFileRequested: AppController.browseBackgroundMusic()
            onBackgroundMusicLibraryChosen: path => AppController.setLibraryBackgroundMusic(path)
            onBackgroundMusicLinkRequested: backgroundMusicLinkDialogLoader.invoke("open", [])
            onBackgroundMusicClearRequested: AppController.clearBackgroundMusic()
            onBackgroundMusicCancelRequested: AppController.cancelBackgroundMusicLinkImport()
            onWatermarkKindEdited: function(value) {
                AppController.watermarkKind = value
                root.scheduleVideoSettingsSave()
            }
            onWatermarkRequested: watermarkDialogLoader.invoke("openForSelectedVideo", [])
        }

    LazyDialogLoader {
        id: audioMixDialogLoader
        parent: root
        sourceComponent: Component {
            AudioMixDialog { onClosed: audioMixDialogLoader.release() }
        }
    }

    LazyDialogLoader {
        id: backgroundMusicLinkDialogLoader
        parent: root
        sourceComponent: Component {
            BackgroundMusicLinkDialog { onClosed: backgroundMusicLinkDialogLoader.release() }
        }
    }

    LazyDialogLoader {
        id: voiceCloneDialogLoader
        parent: root
        sourceComponent: Component {
            VoiceCloneDialog {
                onReferenceAccepted: function(path) {
                    // The backend has already committed this selection.
                    videoSettingsSaveTimer.stop();
                    root.pendingSettingsVideoId = "";
                }
                onClosed: voiceCloneDialogLoader.release()
            }
        }
    }

    LazyDialogLoader {
        id: watermarkDialogLoader
        parent: root
        sourceComponent: Component {
            AutoWatermarkPreviewDialog {
                onClosed: watermarkDialogLoader.release()
                onWatermarkSettingsEdited: root.scheduleVideoSettingsSave()
            }
        }
    }

    LazyDialogLoader {
        id: subtitlePreviewDialogLoader
        parent: root
        sourceComponent: Component {
            SubtitlePreviewDialog {
                editable: settingsForm.editable
                coverEnabled: AppController.removeOriginalSubtitles
                autoAlignToCover: !AppController.subtitleLayoutOverride
                coverLayout: (AppController.reviewPreviewMedia || ({})).subtitleAutoCoverLayout || ({})
                onAutoAlignmentEdited: function(enabled) {
                    AppController.subtitleLayoutOverride = !enabled;
                    root.scheduleVideoSettingsSave();
                }
                onSubtitleAppearanceEdited: function(patch) {
                    if (AppController.applySubtitleAppearance(patch)) root.scheduleVideoSettingsSave();
                }
                onClosed: subtitlePreviewDialogLoader.release()
                onSubtitleLayoutEdited: function(fontSize, positionX, positionY, boxWidth, boxHeight) {
                    AppController.subtitleLayoutOverride = true
                    AppController.subtitleFontSize = fontSize
                    AppController.subtitlePositionXPercent = positionX
                    AppController.subtitlePositionYPercent = positionY
                    AppController.subtitleBoxWidthPercent = boxWidth
                    AppController.subtitleBoxHeightPercent = boxHeight
                    root.scheduleVideoSettingsSave()
                }
            }
        }
    }

    LazyDialogLoader {
        id: sourceCoverDialogLoader
        sourceComponent: Component {
            SourceCoverDialog {
                saveHandler: function(region) {
                    const saved = AppController.saveSourceCoverRegion(media.videoId, media.projectKey, media.sourceKey, region);
                    if (saved) {
                        videoSettingsSaveTimer.stop();
                        root.pendingSettingsVideoId = "";
                    }
                    return saved;
                }
                onClosed: sourceCoverDialogLoader.release()
            }
        }
    }

    Timer {
        id: videoSettingsSaveTimer
        interval: 450
        repeat: false
        onTriggered: {
            AppController.persistVideoSettingsFor(root.pendingSettingsVideoId)
            root.pendingSettingsVideoId = ""
        }
    }

    Connections {
        target: AppController
        function onSelectedVideoChanged() {
            if (videoSettingsSaveTimer.running && root.pendingSettingsVideoId !== AppController.selectedVideoId) {
                videoSettingsSaveTimer.stop()
                AppController.persistVideoSettingsFor(root.pendingSettingsVideoId)
                root.pendingSettingsVideoId = ""
            }
        }
    }
}
