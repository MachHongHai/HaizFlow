pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

FloatingToolDialog {
    id: root
    objectName: "batchSettingsDialog"
    modal: true
    expandedWidth: 840
    expandedHeight: 690
    toolTitle: qsTr("Cài đặt hàng loạt")
    toolSubtitle: qsTr("Cài đặt mặc định cho mọi video trong dự án")

    property string baselineSettings: ""
    property bool draftReviewBeforeVoice: false
    property string draftTargetLanguage: "vi"
    property string draftSpeechRecognitionModel: "small"
    property string draftTranslationModel: "auto"
    property string draftTranslationReasoningEffort: ""
    property string draftGeminiInstructions: ""
    property string draftGeminiGlossary: ""
    property string draftGeminiStyle: "balanced"
    property string draftTtsProvider: "omnivoice"
    property string draftTtsVoice: ""
    property string draftSpeakerMode: "single"
    property bool draftEnableAudioSeparation: true
    property string draftOutputFormat: "keep_ratio"
    property real draftOutputSpeed: 1.0
    property int draftOriginalVolume: 60
    property int draftBackgroundMusicVolume: 30
    property int draftTtsVolume: 100
    property string draftWatermarkText: ""
    property string draftBackgroundMusicPath: ""
    property bool musicExtractionPending: false
    property bool draftRemoveOriginalSubtitles: true
    property string draftOriginalSubtitleRemovalMode: "patch"
    property var draftOriginalSubtitleRegion: ({})
    property int draftSubtitleFontSize: 60
    property int draftSubtitlePositionX: 51
    property int draftSubtitlePositionY: 96
    property int draftSubtitleBoxWidth: 72
    property int draftSubtitleBoxHeight: 6
    property bool draftSubtitleManual: false
    property int draftSubtitleReferenceWidth: 0
    property int draftSubtitleReferenceHeight: 0
    property int draftSubtitleMarginBottom: 40
    property int draftSubtitleOutline: 2
    property int draftSubtitleMaxChars: 32
    property var settingOverrides: []
    property string openedProjectKey: ""
    property string activeSection: "voice"
    readonly property bool settingsEditable: openedProjectKey.length > 0
        && AppController.projectKey === openedProjectKey && !AppController.isBatchRunning
    property bool draftBackgroundMusicLoop: true
    property bool draftAudioDuckingEnabled: false
    property int draftAudioDuckingReductionDb: -12
    property string draftVoiceReferencePath: ""
    property string draftWatermarkKind: "text"
    property string draftWatermarkImagePath: ""
    property string draftWatermarkVideoPath: ""
    property int draftWatermarkScalePercent: 100
    property int draftWatermarkOpacityPercent: 46
    property int draftWatermarkOutlinePercent: 100
    property string draftWatermarkFontFamily: "Arial"
    property string draftWatermarkTextColor: "#FFFFFF"
    property bool draftWatermarkBold: true
    property bool draftWatermarkItalic: true
    property bool draftWatermarkMoving: true
    property var draftWatermarkPosition: ({})
    property var draftSubtitleStyle: ({})
    property string draftPreviewVoice: ""
    property var previewSources: []
    property int previewIndex: 0
    property var previewMedia: ({})
    readonly property var previewSource: previewSources[previewIndex] || ({})
    readonly property real subtitlePreviewScale: Math.min(Number(previewSource.videoWidth || 1), Number(previewSource.videoHeight || 1))
        / Math.max(1, Math.min(draftSubtitleReferenceWidth, draftSubtitleReferenceHeight))
    readonly property int previewSubtitleFontSize: Math.max(10, Math.round(draftSubtitleFontSize * subtitlePreviewScale))

    function refreshPreview() {
        previewMedia = AppController.batchPreviewMedia(String(previewSource.videoId || ""));
    }

    readonly property var draftProviderOptions: localizedProviderOptions(
        draftTargetLanguage, AppController.settingsLanguage, AppController.processingDevice)
    readonly property var draftVoiceOptions: localizedVoiceOptions(
        draftTargetLanguage, draftTtsProvider, AppController.settingsLanguage)
    readonly property int draftTtsProviderIndex: findIndex(draftProviderOptions, "provider", draftTtsProvider)
    readonly property int draftSpeechRecognitionIndex: findIndex(
        AppController.speechRecognitionModelOptions, "value", draftSpeechRecognitionModel === "small"
            ? (AppController.processingDevice === "gpu" ? "small-gpu" : "small-cpu") : draftSpeechRecognitionModel)

    function findIndex(options, role, value) {
        for (let index = 0; index < options.length; ++index) {
            if (String(options[index][role]) === String(value))
                return index
        }
        return 0
    }

    function localizedProviderOptions(languageCode, interfaceLanguage, processingDevice) {
        return AppController.ttsProviderOptionsForLanguage(languageCode)
    }

    function localizedVoiceOptions(languageCode, provider, interfaceLanguage) {
        const voices = AppController.voiceOptionsForLanguageAndProvider(languageCode, provider)
            .filter(item => !item.voice.endsWith(":clone"));
        if (root.draftVoiceReferencePath.length > 0 && provider !== "edge")
            voices.push({"voice": provider.indexOf("vieneu") === 0 ? "vieneu:clone" : "omnivoice:clone", "label": qsTr("Giọng đã nhân bản"),
                "category": "clone", "categoryLabel": qsTr("Giọng của tôi"), "available": true, "previewAvailable": false});
        return voices;
    }

    function normalizedDraftVoice(languageCode, provider, preferredVoice) {
        if (preferredVoice.endsWith(":clone") && root.draftVoiceReferencePath.length > 0 && provider !== "edge")
            return provider.indexOf("vieneu") === 0 ? "vieneu:clone" : "omnivoice:clone";
        const options = AppController.voiceOptionsForLanguageAndProvider(languageCode, provider)
        for (let index = 0; index < options.length; ++index) {
            if (options[index].voice === preferredVoice && options[index].available !== false)
                return preferredVoice
        }
        for (let index = 0; index < options.length; ++index) {
            if (options[index].available !== false)
                return options[index].voice
        }
        return ""
    }

    function loadDraft() {
        const settings = AppController.batchSettings()
        draftReviewBeforeVoice = settings.workflowMode === "review";
        openedProjectKey = AppController.projectKey;
        previewSources = AppController.batchPreviewSources();
        const selected = previewSources.findIndex(item => item.videoId === AppController.selectedVideoId);
        previewIndex = Math.max(0, selected);
        refreshPreview();
        draftSubtitleReferenceWidth = Number(settings.subtitleReferenceWidth || previewSource.videoWidth || 1920);
        draftSubtitleReferenceHeight = Number(settings.subtitleReferenceHeight || previewSource.videoHeight || 1080);
        draftVoiceReferencePath = settings.voiceReferencePath || "";
        draftBackgroundMusicLoop = settings.backgroundMusicLoop !== false;
        draftAudioDuckingEnabled = Boolean(settings.audioDuckingEnabled);
        draftAudioDuckingReductionDb = Number(settings.audioDuckingReductionDb ?? -12);
        draftWatermarkKind = settings.watermarkKind || "text";
        draftWatermarkImagePath = settings.watermarkImagePath || "";
        draftWatermarkVideoPath = settings.watermarkVideoPath || "";
        draftWatermarkScalePercent = Number(settings.watermarkScalePercent ?? 100);
        draftWatermarkOpacityPercent = Number(settings.watermarkOpacityPercent ?? 46);
        draftWatermarkOutlinePercent = Number(settings.watermarkOutlinePercent ?? 100);
        draftWatermarkFontFamily = settings.watermarkFontFamily || "Arial";
        draftWatermarkTextColor = settings.watermarkTextColor || "#FFFFFF";
        draftWatermarkBold = settings.watermarkBold !== false;
        draftWatermarkItalic = settings.watermarkItalic !== false;
        draftWatermarkMoving = settings.watermarkMoving !== false;
        draftWatermarkPosition = settings.watermarkPosition || {};
        draftSubtitleStyle = settings.subtitleStyle || ({});
        draftTargetLanguage = settings.targetLanguage || "vi"
        draftSpeechRecognitionModel = settings.speechRecognitionModel || "small"
        draftTranslationModel = settings.translationModel || "q4"
        draftTranslationReasoningEffort = settings.translationReasoningEffort || "";
        draftGeminiInstructions = settings.geminiTranslationInstructions || "";
        draftGeminiGlossary = settings.geminiTranslationGlossary || "";
        draftGeminiStyle = settings.geminiTranslationStyle || "balanced";
        draftTtsProvider = settings.ttsProvider || "omnivoice"
        draftTtsVoice = normalizedDraftVoice(draftTargetLanguage, draftTtsProvider, settings.ttsVoice || "")
        draftSpeakerMode = (draftTtsProvider.indexOf("omnivoice") === 0 || draftTtsProvider.indexOf("vieneu") === 0) && settings.speakerMode === "multiple"
            ? "multiple" : "single"
        draftEnableAudioSeparation = settings.enableAudioSeparation !== undefined ? Boolean(settings.enableAudioSeparation) : true
        draftOutputFormat = settings.outputFormat || "keep_ratio"
        draftOutputSpeed = settings.outputSpeed === undefined ? 1.0 : Number(settings.outputSpeed)
        draftOriginalVolume = Number(settings.originalVolume !== undefined ? settings.originalVolume : 60)
        draftBackgroundMusicVolume = Number(settings.backgroundMusicVolume !== undefined ? settings.backgroundMusicVolume : 30)
        draftTtsVolume = Number(settings.ttsVolume !== undefined ? settings.ttsVolume : 100)
        draftWatermarkText = settings.watermarkText || ""
        draftBackgroundMusicPath = settings.backgroundMusicPath || ""
        draftRemoveOriginalSubtitles = settings.removeOriginalSubtitles !== false
        draftOriginalSubtitleRemovalMode = settings.originalSubtitleRemovalMode || "patch"
        draftOriginalSubtitleRegion = Object.assign({}, settings.originalSubtitleRegion || ({}));
        const style = settings.subtitleStyle || ({})
        draftSubtitleFontSize = Number(style.font_size !== undefined ? style.font_size : 60)
        draftSubtitlePositionX = Number(style.position_x_percent !== undefined ? style.position_x_percent : 51)
        draftSubtitlePositionY = Number(style.position_y_percent !== undefined ? style.position_y_percent : 96)
        draftSubtitleBoxWidth = Number(style.box_width_percent !== undefined ? style.box_width_percent : 72)
        draftSubtitleBoxHeight = Number(style.box_height_percent !== undefined ? style.box_height_percent : 6)
        draftSubtitleManual = Boolean(style.manual)
        draftSubtitleMarginBottom = Number(style.margin_bottom !== undefined ? style.margin_bottom : 40)
        draftSubtitleOutline = Number(style.outline !== undefined ? style.outline : 2)
        draftSubtitleMaxChars = Number(style.max_chars_per_line !== undefined ? style.max_chars_per_line : 32)
        settingOverrides = AppController.batchSettingOverrides()
        baselineSettings = JSON.stringify(currentDraft())
    }

    function currentDraft() {
        return {
            "targetLanguage": draftTargetLanguage,
            "workflowMode": draftReviewBeforeVoice ? "review" : "A",
            "speechRecognitionModel": draftSpeechRecognitionModel,
            "translationModel": draftTranslationModel,
            "translationReasoningEffort": draftTranslationReasoningEffort,
            "geminiTranslationInstructions": draftGeminiInstructions,
            "geminiTranslationGlossary": draftGeminiGlossary,
            "geminiTranslationStyle": draftGeminiStyle,
            "ttsProvider": draftTtsProvider,
            "ttsVoice": draftTtsVoice,
            "speakerMode": draftSpeakerMode,
            "enableAudioSeparation": draftEnableAudioSeparation,
            "outputFormat": draftOutputFormat,
            "outputSpeed": draftOutputSpeed,
            "originalVolume": draftOriginalVolume,
            "backgroundMusicVolume": draftBackgroundMusicVolume,
            "ttsVolume": draftTtsVolume,
            "watermarkText": draftWatermarkText,
            "backgroundMusicPath": draftBackgroundMusicPath,
            "backgroundMusicLoop": draftBackgroundMusicLoop,
            "audioDuckingEnabled": draftAudioDuckingEnabled,
            "audioDuckingReductionDb": draftAudioDuckingReductionDb,
            "voiceReferencePath": draftVoiceReferencePath,
            "watermarkKind": draftWatermarkKind,
            "watermarkImagePath": draftWatermarkImagePath,
            "watermarkVideoPath": draftWatermarkVideoPath,
            "watermarkScalePercent": draftWatermarkScalePercent,
            "watermarkOpacityPercent": draftWatermarkOpacityPercent,
            "watermarkOutlinePercent": draftWatermarkOutlinePercent,
            "watermarkFontFamily": draftWatermarkFontFamily,
            "watermarkTextColor": draftWatermarkTextColor,
            "watermarkBold": draftWatermarkBold,
            "watermarkItalic": draftWatermarkItalic,
            "watermarkMoving": draftWatermarkMoving,
            "watermarkPosition": draftWatermarkPosition,
            "removeOriginalSubtitles": draftRemoveOriginalSubtitles,
            "originalSubtitleRemovalMode": draftOriginalSubtitleRemovalMode,
            "originalSubtitleRegion": draftOriginalSubtitleRegion,
            "subtitleReferenceWidth": draftSubtitleReferenceWidth,
            "subtitleReferenceHeight": draftSubtitleReferenceHeight,
            "subtitleStyle": Object.assign({}, draftSubtitleStyle, {
                "font_size": draftSubtitleFontSize,
                "margin_bottom": draftSubtitleMarginBottom,
                "outline": draftSubtitleOutline,
                "max_chars_per_line": draftSubtitleMaxChars,
                "position_x_percent": draftSubtitlePositionX,
                "position_y_percent": draftSubtitlePositionY,
                "box_width_percent": draftSubtitleBoxWidth,
                "box_height_percent": draftSubtitleBoxHeight,
                "manual": draftSubtitleManual
            })
        }
    }

    function hasDraftChanges() { return JSON.stringify(currentDraft()) !== baselineSettings }

    function prepareMusic(path) {
        if (!path || AppController.projectKey !== openedProjectKey || AppController.backgroundMusicImportBusy)
            return;
        const audio = AppController.prepareBatchBackgroundMusicFile(path);
        if (audio)
            draftBackgroundMusicPath = audio;
        musicExtractionPending = AppController.backgroundMusicImportBusy;
    }

    function cancelMusicExtraction() {
        if (musicExtractionPending) {
            musicExtractionPending = false;
            AppController.cancelBackgroundMusicLinkImport();
        }
    }

    function saveDraft(forAll) {
        if (!settingsEditable || musicExtractionPending)
            return false;
        if (!hasDraftChanges() && (!forAll || settingOverrides.length === 0))
            return false;
        if (AppController.applyBatchSettingsValues(openedProjectKey, currentDraft(), forAll)) {
            baselineSettings = JSON.stringify(currentDraft())
            settingOverrides = AppController.batchSettingOverrides()
            return true;
        }
        return false;
    }

    onAboutToShow: {
        loadDraft();
        activeSection = "voice";
        settingsScroll.contentY = 0;
        placeInCenter();
    }
    onActiveSectionChanged: {
        if (settingsScroll)
            settingsScroll.contentY = 0;
    }
    onClosed: {
        cancelMusicExtraction();
        AppController.cancelBatchVoiceRecording();
    }

    Connections {
        target: AppController
        ignoreUnknownSignals: true
        function onBatchBackgroundMusicFileReady(projectKey, path) {
            if (root.visible && root.musicExtractionPending
                    && projectKey === root.openedProjectKey && projectKey === AppController.projectKey)
                root.draftBackgroundMusicPath = path;
        }
        function onBackgroundMusicImportChanged() {
            if (!AppController.backgroundMusicImportBusy)
                root.musicExtractionPending = false;
        }
        function onBatchChanged() {
            if (root.visible) {
                root.settingOverrides = AppController.batchSettingOverrides();
                const owner = root.previewSource.videoId;
                root.previewSources = AppController.batchPreviewSources();
                root.previewIndex = Math.max(0, root.previewSources.findIndex(item => item.videoId === owner));
                root.refreshPreview();
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space20
        spacing: Theme.space12

        SegmentedControl {
            objectName: "batchSettingsSections"
            Layout.fillWidth: true
            currentValue: root.activeSection
            options: [
                {label: qsTr("Dịch & giọng"), value: "voice"},
                {label: qsTr("Hình ảnh & phụ đề"), value: "visual"},
                {label: qsTr("Âm thanh"), value: "audio"}
            ]
            onActivated: value => root.activeSection = value
        }

        RowLayout {
            Layout.fillWidth: true
            visible: root.activeSection === "visual" && root.previewSources.length > 0
            Text {
                text: qsTr("Video xem trước")
                color: Theme.textMuted
                font.pixelSize: TypeScale.label
            }
            StudioComboBox {
                Layout.fillWidth: true
                model: root.previewSources
                textRole: "fileName"
                currentIndex: root.previewIndex
                enabled: root.previewSources.length > 0
                onActivated: function(index) {
                    root.previewIndex = index;
                    root.refreshPreview();
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: root.settingOverrides.length > 0
            spacing: Theme.space8
            Text {
                Layout.fillWidth: true
                text: qsTr("%1 video có cài đặt riêng").arg(root.settingOverrides.length)
                color: Theme.textMuted
                font.pixelSize: TypeScale.label
                wrapMode: Text.WordWrap
            }
            StudioButton {
                text: qsTr("Chi tiết")
                variant: "ghost"
                onClicked: overrideDetailsLoader.invoke("open", [])
            }
        }

        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.divider }

        FocusScroll {
            id: settingsScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: width
            contentHeight: settingsForm.implicitHeight

            ProcessingSettingsForm {
                id: settingsForm
                width: Math.max(0, settingsScroll.width - Theme.space8)
                sectionFilter: root.activeSection
                editable: root.settingsEditable
                workspaceOwner: root.openedProjectKey
                musicEditable: editable && !AppController.backgroundMusicImportBusy
                extractingMusic: root.musicExtractionPending
                cpuOnly: AppController.cpuOnly
                hasSource: root.previewSources.length > 0
                showCloneAction: true
                showMusicPlaybackSettings: true
                showReviewOption: true
                reviewEnabled: root.draftReviewBeforeVoice
                onReviewEdited: enabled => root.draftReviewBeforeVoice = enabled
                speechRecognitionModel: root.draftSpeechRecognitionModel
                translationModel: root.draftTranslationModel
                translationReasoningEffort: root.draftTranslationReasoningEffort
                onTranslationReasoningEdited: function(value) { root.draftTranslationReasoningEffort = value; }
                geminiInstructions: root.draftGeminiInstructions
                geminiGlossary: root.draftGeminiGlossary
                geminiStyle: root.draftGeminiStyle
                onGeminiGuidanceEdited: function(instructions, glossary, style) {
                    root.draftGeminiInstructions = instructions;
                    root.draftGeminiGlossary = glossary;
                    root.draftGeminiStyle = style;
                }
                speechRecognitionOptions: AppController.speechRecognitionModelOptions
                speechRecognitionIndex: root.draftSpeechRecognitionIndex
                targetLanguage: root.draftTargetLanguage
                targetLanguageOptions: AppController.targetLanguageOptions
                ttsProvider: root.draftTtsProvider
                ttsProviderOptions: root.draftProviderOptions
                ttsProviderIndex: root.draftTtsProviderIndex
                ttsVoice: root.draftTtsVoice
                ttsVoiceOptions: root.draftVoiceOptions
                voicePreviewSource: root.draftPreviewVoice.endsWith(":clone")
                    ? draftController.localUrl(root.draftVoiceReferencePath) : AppController.audioPreviewSource
                voicePreviewState: root.draftPreviewVoice.endsWith(":clone") ? "ready" : AppController.audioPreviewState
                speakerMode: root.draftSpeakerMode
                removeOriginalSubtitles: root.draftRemoveOriginalSubtitles
                subtitleRemovalMode: root.draftOriginalSubtitleRemovalMode
                enableAudioSeparation: root.draftEnableAudioSeparation
                outputFormat: root.draftOutputFormat
                outputSpeed: root.draftOutputSpeed
                onOutputSpeedEdited: function(value) { root.draftOutputSpeed = value; }
                onOutputFormatEdited: function(value) { root.draftOutputFormat = value; }
                backgroundMusicPath: root.draftBackgroundMusicPath
                backgroundMusicLoop: root.draftBackgroundMusicLoop
                audioDuckingEnabled: root.draftAudioDuckingEnabled
                audioDuckingReductionDb: root.draftAudioDuckingReductionDb
                watermarkText: root.draftWatermarkText
                watermarkKind: root.draftWatermarkKind
                watermarkImagePath: root.draftWatermarkImagePath
                watermarkVideoPath: root.draftWatermarkVideoPath

                onSpeechRecognitionEdited: function(value) { root.draftSpeechRecognitionModel = value }
                onTranslationModelEdited: function(value) {
                    root.draftTranslationReasoningEffort = "";
                    root.draftTranslationModel = value;
                    // The generated QML type metadata does not include this runtime property yet.
                    // qmllint disable missing-property
                    if (value.indexOf("gemini-") === 0 && !AppController.geminiKeyConfigured) {
                        root.close();
                        AppController.requestGeminiSetup();
                    }
                    // qmllint enable missing-property
                }
                onTranslationSetupRequested: function(provider) { root.close(); }
                onTargetLanguageEdited: function(value) {
                    if (!AppController.validateTtsProviderForLanguage(value, root.draftTtsProvider))
                        return
                    root.draftTargetLanguage = value
                    root.draftTtsVoice = root.normalizedDraftVoice(value, root.draftTtsProvider, root.draftTtsVoice)
                }
                onTtsProviderEdited: function(value) {
                    if (!AppController.validateTtsProviderForLanguage(root.draftTargetLanguage, value))
                        return
                    root.draftTtsProvider = value
                    if (value.indexOf("omnivoice") !== 0 && value.indexOf("vieneu") !== 0)
                        root.draftSpeakerMode = "single"
                    root.draftTtsVoice = root.normalizedDraftVoice(root.draftTargetLanguage, value, root.draftTtsVoice)
                }
                onTtsVoiceEdited: function(value) { root.draftTtsVoice = value }
                onTtsVoicePreviewRequested: function(value) {
                    root.draftPreviewVoice = value;
                    if (!value.endsWith(":clone"))
                        AppController.previewVoiceSample(root.draftTtsProvider, value, root.draftTargetLanguage)
                }
                onCloneVoiceRequested: batchCloneDialogLoader.invoke("openForSelectedVideo", [])
                onSpeakerModeEdited: function(value) { root.draftSpeakerMode = value }
                onCoverModeEdited: mode => {
                    if (mode !== "keep")
                        root.draftOriginalSubtitleRemovalMode = mode;
                    root.draftRemoveOriginalSubtitles = mode !== "keep";
                }
                onSourceCoverRequested: batchSourceCoverDialogLoader.invoke("openForSource", [
                    AppController.sourceCoverPreviewMedia(String(root.previewSource.videoId || "")),
                    root.draftOriginalSubtitleRegion])
                onSubtitleLayoutRequested: batchSubtitlePreviewDialogLoader.invoke("openWithLayout", [
                    root.previewSubtitleFontSize, root.draftSubtitlePositionX, root.draftSubtitlePositionY,
                    root.draftSubtitleBoxWidth, root.draftSubtitleBoxHeight])
                onAudioSeparationEdited: function(value) { root.draftEnableAudioSeparation = value }
                onAudioMixRequested: batchAudioMixDialogLoader.invoke("open", [])
                onBackgroundMusicFileRequested: {
                    const path = AppController.chooseBatchBackgroundMusic()
                    root.prepareMusic(path);
                }
                onBackgroundMusicLibraryChosen: path => root.prepareMusic(path)
                onBackgroundMusicCancelRequested: root.cancelMusicExtraction()
                onBackgroundMusicLinkRequested: batchBackgroundMusicLinkDialogLoader.invoke("open", [])
                onBackgroundMusicClearRequested: root.draftBackgroundMusicPath = ""
                onBackgroundMusicLoopEdited: function(value) { root.draftBackgroundMusicLoop = value; }
                onAudioDuckingEdited: function(value) { root.draftAudioDuckingEnabled = value; }
                onAudioDuckingReductionEdited: function(value) { root.draftAudioDuckingReductionDb = value; }
                onWatermarkKindEdited: function(value) { root.draftWatermarkKind = value; }
                onWatermarkRequested: batchWatermarkDialogLoader.invoke("openForSelectedVideo", [])
            }

        }
        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.divider }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8
            Text {
                Layout.fillWidth: true
                visible: root.settingOverrides.length > 0
                text: qsTr("Áp dụng sẽ giữ cài đặt riêng.")
                color: Theme.textMuted
                font.pixelSize: TypeScale.label
                wrapMode: Text.WordWrap
            }
            Item { Layout.fillWidth: true; visible: root.settingOverrides.length === 0 }
            StudioButton { text: qsTr("Hủy"); variant: "ghost"; onClicked: root.close() }
            StudioButton {
                objectName: "applyAllBatchSettingsButton"
                text: qsTr("Áp dụng cho tất cả")
                variant: "secondary"
                enabled: root.settingsEditable && !root.musicExtractionPending
                    && (root.hasDraftChanges() || root.settingOverrides.length > 0)
                onClicked: if (root.saveDraft(true)) root.close()
            }
            StudioButton {
                objectName: "applyBatchSettingsButton"
                text: qsTr("Áp dụng")
                variant: "primary"
                enabled: root.settingsEditable && !root.musicExtractionPending && root.hasDraftChanges()
                onClicked: if (root.saveDraft(false)) root.close()
            }
        }
    }

    LazyDialogLoader {
        id: batchSourceCoverDialogLoader
        sourceComponent: Component {
            SourceCoverDialog {
                selectedOwner: false
                toolSubtitle: root.previewSource.fileName || ""
                saveHandler: function(region) {
                    if (!root.visible || root.openedProjectKey !== AppController.projectKey || AppController.isBatchRunning)
                        return false;
                    root.draftOriginalSubtitleRegion = Object.assign({}, region);
                    return true;
                }
                onClosed: batchSourceCoverDialogLoader.release()
                Connections {
                    target: root
                    function onClosed() { batchSourceCoverDialogLoader.release(); }
                }
            }
        }
    }

    LazyDialogLoader {
        id: batchCloneDialogLoader
        sourceComponent: Component {
            VoiceCloneDialog {
                controller: draftController
                preferredProvider: root.draftTtsProvider
                onClosed: batchCloneDialogLoader.release()
                onReferenceAccepted: function(path) {
                    root.draftVoiceReferencePath = path;
                    root.draftTtsVoice = root.draftTtsProvider.indexOf("vieneu") === 0 ? "vieneu:clone" : "omnivoice:clone";
                    root.draftSpeakerMode = "single";
                }
            }
        }
    }

    QtObject {
        id: draftController
        signal selectedVideoChanged()
        readonly property string selectedVideoId: root.openedProjectKey
        readonly property bool canEditSelectedVideo: !AppController.isBatchRunning
        readonly property string videoThumbnailSource: root.previewSource.thumbnailSource || ""
        property alias ttsProvider: root.draftTtsProvider
        property alias voiceCloneReferencePath: root.draftVoiceReferencePath
        property alias watermarkKind: root.draftWatermarkKind
        property alias watermarkText: root.draftWatermarkText
        property alias watermarkImagePath: root.draftWatermarkImagePath
        property alias watermarkVideoPath: root.draftWatermarkVideoPath
        property alias watermarkScalePercent: root.draftWatermarkScalePercent
        property alias watermarkOpacityPercent: root.draftWatermarkOpacityPercent
        property alias watermarkOutlinePercent: root.draftWatermarkOutlinePercent
        property alias watermarkFontFamily: root.draftWatermarkFontFamily
        property alias watermarkTextColor: root.draftWatermarkTextColor
        property alias watermarkBold: root.draftWatermarkBold
        property alias watermarkItalic: root.draftWatermarkItalic
        property alias watermarkMoving: root.draftWatermarkMoving
        property alias watermarkPosition: root.draftWatermarkPosition
        readonly property string watermarkImageSource: localUrl(watermarkImagePath)
        readonly property string watermarkVideoSource: localUrl(watermarkVideoPath)
        function localUrl(path) { return path ? "file:///" + path.replace(/\\/g, "/") : ""; }
        function chooseWatermarkImage() { return AppController.chooseWatermarkImage(); }
        function chooseWatermarkVideo() { return AppController.chooseWatermarkVideo(); }
        function setWatermarkImage(path) {
            const staged = AppController.stageBatchSettingsAsset(root.openedProjectKey, "watermarkImagePath", path);
            if (staged) root.draftWatermarkImagePath = staged;
            return staged.length > 0;
        }
        function setWatermarkVideo(path) {
            const staged = AppController.stageBatchSettingsAsset(root.openedProjectKey, "watermarkVideoPath", path);
            if (staged) root.draftWatermarkVideoPath = staged;
            return staged.length > 0;
        }
        function chooseVoiceCloneReference() { return AppController.chooseVoiceCloneReference(); }
        function setVoiceCloneReference(path, _transcript) {
            const staged = AppController.stageBatchSettingsAsset(root.openedProjectKey, "voiceReferencePath", path);
            if (staged) root.draftVoiceReferencePath = staged;
            return staged.length > 0;
        }
        function applyVoiceCloneReference(owner, _provider) {
            return owner === AppController.projectKey && root.draftVoiceReferencePath.length > 0;
        }
        function voiceCloneReferenceAnalysis(path, count) { return AppController.voiceCloneReferenceAnalysis(path, count); }
        function voiceCloneInputDevices() { return AppController.voiceCloneInputDevices(); }
        function selectVoiceCloneInputDevice(id) { return AppController.selectVoiceCloneInputDevice(id); }
        function startVoiceCloneRecording() { return AppController.startBatchVoiceRecording(root.openedProjectKey); }
        function voiceCloneRecordingState() { return AppController.batchVoiceRecordingState(); }
        function finishVoiceCloneRecording() {
            const staged = AppController.finishBatchVoiceRecording(root.openedProjectKey);
            if (staged) root.draftVoiceReferencePath = staged;
            return staged.length > 0;
        }
        function cancelVoiceCloneRecording() { AppController.cancelBatchVoiceRecording(); }
    }

    LazyDialogLoader {
        id: batchWatermarkDialogLoader
        sourceComponent: Component {
            AutoWatermarkPreviewDialog {
                toolSubtitle: root.previewSource.fileName || ""
                controller: draftController
                onClosed: batchWatermarkDialogLoader.release()
            }
        }
    }

    LazyDialogLoader {
        id: batchAudioMixDialogLoader
        sourceComponent: Component {
            BatchAudioMixDialog {
                voiceReferencePath: root.draftVoiceReferencePath
                audioSeparationEnabled: root.draftEnableAudioSeparation
                originalVolume: root.draftOriginalVolume
                ttsVolume: root.draftTtsVolume
                backgroundMusicVolume: root.draftBackgroundMusicVolume
                targetLanguage: root.draftTargetLanguage
                ttsProvider: root.draftTtsProvider
                ttsVoice: root.draftTtsVoice
                backgroundMusicPath: root.draftBackgroundMusicPath
                onClosed: batchAudioMixDialogLoader.release()
                onAudioLevelsEdited: function(originalVolume, ttsVolume, backgroundMusicVolume) {
                    root.draftOriginalVolume = originalVolume
                    root.draftTtsVolume = ttsVolume
                    root.draftBackgroundMusicVolume = backgroundMusicVolume
                }
            }
        }
    }

    LazyDialogLoader {
        id: batchBackgroundMusicLinkDialogLoader
        sourceComponent: Component {
            BackgroundMusicLinkDialog {
                batchMode: true
                onClosed: batchBackgroundMusicLinkDialogLoader.release()
                onBatchMusicReady: function(path) { root.draftBackgroundMusicPath = path }
            }
        }
    }

    LazyDialogLoader {
        id: batchSubtitlePreviewDialogLoader
        sourceComponent: Component {
            SubtitlePreviewDialog {
                fontLanguage: root.draftTargetLanguage
                toolSubtitle: root.previewSource.fileName || ""
                previewMedia: root.previewMedia
                previewSource: root.previewSource.thumbnailSource || ""
                previewVideoSource: root.previewSource.videoSource || ""
                appearance: Object.assign({}, root.draftSubtitleStyle, {
                    font_size: root.previewSubtitleFontSize, outline: Math.round(root.draftSubtitleOutline * root.subtitlePreviewScale)
                })
                coverEnabled: root.draftRemoveOriginalSubtitles
                autoAlignToCover: !root.draftSubtitleManual
                coverLayout: visible && coverEnabled && autoAlignToCover
                    ? AppController.batchSubtitleCoverLayout(String(root.previewSource.videoId || ""),
                        root.draftOutputFormat, fontLanguage, root.draftOriginalSubtitleRegion, appearance) : ({})
                onAutoAlignmentEdited: function(enabled) { root.draftSubtitleManual = !enabled; }
                onSubtitleAppearanceEdited: function(patch) {
                    root.draftSubtitleStyle = Object.assign({}, root.draftSubtitleStyle, patch);
                    if (patch.font_size !== undefined) root.draftSubtitleFontSize = Math.max(10, Math.round(Number(patch.font_size) / root.subtitlePreviewScale));
                    if (patch.outline !== undefined) root.draftSubtitleOutline = Math.max(0, Math.round(Number(patch.outline) / root.subtitlePreviewScale));
                }
                onClosed: batchSubtitlePreviewDialogLoader.release()
                onSubtitleLayoutEdited: function(fontSize, positionX, positionY, boxWidth, boxHeight) {
                    root.draftSubtitleFontSize = Math.max(10, Math.round(fontSize / root.subtitlePreviewScale))
                    root.draftSubtitlePositionX = positionX
                    root.draftSubtitlePositionY = positionY
                    root.draftSubtitleBoxWidth = boxWidth
                    root.draftSubtitleBoxHeight = boxHeight
                    root.draftSubtitleManual = true
                }
            }
        }
    }

    LazyDialogLoader {
        id: overrideDetailsLoader
        sourceComponent: Component {
            BatchDetailsDialog {
                overrides: true
                rows: root.settingOverrides
                onClosed: overrideDetailsLoader.release()
            }
        }
    }
}
