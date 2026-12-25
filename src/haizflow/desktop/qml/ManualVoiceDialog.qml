pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

AppDialog {
    id: root

    property bool replacingVoice: false
    property string draftProvider: "omnivoice"
    property string draftVoice: ""
    property string draftSpeakerMode: "single"
    property string globalProvider: "omnivoice"
    property string globalVoice: ""
    property string openedVideoId: ""
    property string openedSourceKey: ""
    property int openedSubtitleRevision: 0
    readonly property bool subtitleChanged: Number(AppController.manualSubtitleModel.revision || 0) !== openedSubtitleRevision
    property var voiceModel: []

    signal confirmed(string provider, string voice, string scope, string segmentId, string speakerMode, var segmentIds)
    signal cloneRequested

    title: replacingVoice ? qsTr("Đổi hoặc tạo lại giọng") : qsTr("Tạo giọng đọc")
    preferredWidth: 640
    maximumHeight: 760

    function firstAvailableVoice(options) {
        for (let index = 0; index < options.length; ++index) {
            if (options[index].available === undefined || options[index].available !== false)
                return String(options[index].voice || "");
        }
        return "";
    }

    function refreshVoices(preferredVoice) {
        const updatedOptions = AppController.manualVoiceOptionsForProvider(draftProvider);
        if (JSON.stringify(voiceModel) !== JSON.stringify(updatedOptions))
            voiceModel = updatedOptions;
        const requested = String(preferredVoice || "");
        for (let index = 0; index < voiceModel.length; ++index) {
            if (String(voiceModel[index].voice || "") === requested && (voiceModel[index].available === undefined || voiceModel[index].available !== false)) {
                draftVoice = requested;
                return;
            }
        }
        draftVoice = firstAvailableVoice(voiceModel);
    }

    function openForVoice(hasVoice, configuration) {
        openedVideoId = String(AppController.selectedVideoId || "");
        openedSourceKey = String(AppController.selectedVideoSourceKey || "");
        openedSubtitleRevision = Number(AppController.manualSubtitleModel.revision || 0);
        replacingVoice = Boolean(hasVoice);
        globalProvider = String(configuration.globalProvider || configuration.provider || "omnivoice");
        globalVoice = String(configuration.globalVoice || configuration.voice || "");
        draftSpeakerMode = String(configuration.speakerMode || "single");
        draftProvider = globalProvider;
        refreshVoices(globalVoice);
        scopePicker.reset(AppController.manualSubtitleModel.segments, String(configuration.segmentId || ""),
            configuration.singleSentence, configuration.editedSegmentIds);
        open();
    }

    function selectCloneReference() {
        draftSpeakerMode = "single";
        const configuration = AppController.manualVoiceConfiguration("");
        draftProvider = String(configuration.globalProvider || AppController.ttsProvider);
        globalProvider = draftProvider;
        globalVoice = String(configuration.globalVoice || AppController.ttsVoice);
        refreshVoices(globalVoice);
    }

    onClosed: voicePicker.stopPreview()

    Connections {
        target: AppController

        function onSelectedVideoChanged() {
            if (!root.opened)
                return;
            if (String(AppController.selectedVideoId || "") !== root.openedVideoId
                    || String(AppController.selectedVideoSourceKey || "") !== root.openedSourceKey) {
                root.close();
                return;
            }
            // Refresh availability while preserving the user's draft. Only
            // an explicit Apply action in the recorder chooses Clone.
            root.refreshVoices(root.draftVoice);
        }
    }

    ScrollView {
        id: formScroll
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 0
        implicitHeight: voiceForm.implicitHeight
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            id: voiceForm
            width: formScroll.availableWidth
            spacing: Theme.space16

            ManualVoiceScope {
                id: scopePicker
                objectName: "manualVoiceScopePicker"
                Layout.fillWidth: true
                cueListHeight: Math.max(180, Math.min(280, (root.parent ? root.parent.height : 900) - 520))
            }
            Text {
                Layout.fillWidth: true
                visible: root.subtitleChanged
                text: qsTr("Phụ đề đã thay đổi. Hãy mở lại cửa sổ tạo giọng.")
                color: Theme.warning
                font.pixelSize: TypeScale.metadata
                wrapMode: Text.Wrap
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 1
                columnSpacing: Theme.space12
                rowSpacing: Theme.space8

                SettingLabel {
                    text: qsTr("Công cụ")
                }
                StudioComboBox {
                    Layout.fillWidth: true
                    model: AppController.ttsProviderOptions
                    textRole: "label"
                    valueRole: "provider"
                    currentIndex: {
                        for (let i = 0; i < model.length; ++i) {
                            if (model[i].provider === root.draftProvider)
                                return i;
                        }
                        return 0;
                    }
                    onActivated: {
                        if (!AppController.validateTtsProviderForLanguage(AppController.manualVoiceLanguage, currentValue, scopePicker.scope === "all" ? AppController.manualSubtitleModel.segments.map(item => String(item.segment_id || "")) : scopePicker.targetIds())) {
                            currentIndex = Qt.binding(function () {
                                for (let i = 0; i < model.length; ++i) {
                                    if (model[i].provider === root.draftProvider)
                                        return i;
                                }
                                return 0;
                            });
                            return;
                        }
                        root.draftProvider = currentValue;
                        root.draftSpeakerMode = "single";
                        root.refreshVoices(root.draftVoice);
                    }
                }

                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Giọng đọc")
                    helpText: qsTr("Nhận diện nhiều người nói chọn giọng thư viện ổn định cho từng người; kết quả có thể cần chỉnh lại. Giọng nhân bản dùng mẫu do bạn cung cấp.")
                }

                Text {
                    Layout.fillWidth: true
                    visible: root.draftProvider === "edge"
                    text: qsTr("Cần Internet. Nội dung phụ đề được gửi tới Microsoft để tạo giọng.")
                    color: Theme.textMuted
                    font.pixelSize: TypeScale.metadata
                    wrapMode: Text.Wrap
                }

                VoicePicker {
                    id: voicePicker
                    Layout.fillWidth: true
                    model: root.voiceModel
                    currentValue: root.draftSpeakerMode === "multiple" ? "omnivoice:multiple" : root.draftVoice
                    allowMultipleSpeakers: root.draftProvider.indexOf("omnivoice") === 0 || root.draftProvider.indexOf("vieneu") === 0
                    allowVoiceClone: root.draftProvider.indexOf("omnivoice") === 0 || root.draftProvider.indexOf("vieneu") === 0
                    onCloneRequested: root.cloneRequested()
                    previewEnabled: true
                    previewSource: AppController.audioPreviewSource
                    previewState: AppController.audioPreviewState
                    onSelected: function (voice) {
                        root.draftSpeakerMode = voice === "omnivoice:multiple" ? "multiple" : "single";
                        root.draftVoice = voice === "omnivoice:multiple" ? "omnivoice:female" : voice;
                    }
                    onPreviewRequested: function (voice) {
                        AppController.previewVoiceSample(root.draftProvider, voice, AppController.manualVoiceLanguage);
                    }
                }
            }
        }
    }
    footerActions: [
        StudioButton {
            text: qsTr("Hủy")
            variant: "secondary"
            onClicked: root.close()
        },
        DeferredActionButton {
            readyText: qsTr("Tạo giọng")
            iconName: "play"
            variant: "primary"
            objectName: "manualVoiceGenerateButton"
            actionEnabled: root.draftVoice.length > 0 && scopePicker.valid && !root.subtitleChanged
            actionContext: ({
                    videoId: root.openedVideoId,
                    provider: root.draftProvider,
                    voice: root.draftVoice,
                    speakerMode: root.draftSpeakerMode,
                    scope: scopePicker.scope,
                    segmentId: scopePicker.currentSegmentId,
                    segmentIds: scopePicker.targetIds()
                })
            onExecute: context => {
                if (!context || root.subtitleChanged || context.videoId !== root.openedVideoId
                        || context.videoId !== String(AppController.selectedVideoId || "")
                        || root.openedSourceKey !== String(AppController.selectedVideoSourceKey || ""))
                    return;
                root.confirmed(context.provider, context.voice, context.scope, context.segmentId, context.speakerMode, context.segmentIds);
                root.close();
            }
        }
    ]
}
