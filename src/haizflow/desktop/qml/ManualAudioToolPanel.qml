pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."
import "EditorTimecode.js" as Timecode
import "PositionKeyframes.js" as Automation

ColumnLayout {
    id: root
    property var inspector
    readonly property var document: AppController.manualEditorDocumentModel.document || ({})
    readonly property var clips: inspector.audioClips || []
    readonly property string selectedId: String((inspector.selectedEditorClip || {}).clip_id || "")
    readonly property int clipIndex: {
        const index = clips.findIndex(item => item.clip_id === selectedId);
        return index >= 0 ? index : clips.length > 0 ? 0 : -1;
    }
    readonly property var audioClip: clips[clipIndex] || ({})
    readonly property bool legacyMusic: audioClip.track_id === "music"
    readonly property bool canEditClip: inspector.editable && clipIndex >= 0 && !audioClip.locked
    readonly property bool ducking: legacyMusic ? Boolean(document.audio_ducking_enabled)
        : Boolean((audioClip.metadata || {}).duck_with_voice)
    readonly property real reductionDb: Number(document.audio_ducking_reduction_db ?? -12)

    function editClip(patch) {
        if (!canEditClip)
            return;
        if (typeof inspector.audioClipSettingsEdited === "function")
            inspector.audioClipSettingsEdited(String(audioClip.clip_id), patch);
        else
            AppController.updateClipProperties(String(audioClip.clip_id), patch);
    }

    function setDucking(enabled, value) {
        AppController.setAudioDucking(enabled, value, Number(document.audio_ducking_attack_ms ?? 180),
            Number(document.audio_ducking_release_ms ?? 420));
    }

    spacing: Theme.space8

    AudioLevelControl {
        Layout.fillWidth: true
        label: AppController.enableAudioSeparation && root.inspector.hasCurrentCache("source")
            ? qsTr("Âm nền") : qsTr("Âm thanh gốc")
        volume: AppController.originalVolume
        adjustable: root.inspector.canSetAudioLevel("source-audio")
        onVolumeEdited: value => root.inspector.setAudioLevel("source-audio", value)
    }
    AudioLevelControl {
        objectName: "manualVoiceLevel"
        Layout.fillWidth: true
        label: qsTr("Giọng đọc")
        volume: AppController.ttsVolume
        adjustable: root.inspector.canSetAudioLevel("voice") && root.inspector.hasPublishedVoice
        disabledHint: root.inspector.hasPublishedVoice ? "" : qsTr("Chưa tạo giọng đọc")
        onVolumeEdited: value => root.inspector.setAudioLevel("voice", value)
    }
    FormSection {
        Layout.fillWidth: true
        title: qsTr("Âm thanh thêm")

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8

            StudioComboBox {
                objectName: "manualAudioClipPicker"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                visible: root.clips.length > 0
                model: root.clips
                textRole: "name"
                valueRole: "clip_id"
                currentIndex: root.clipIndex
                Accessible.name: qsTr("Chọn đoạn âm thanh")
                onActivated: root.inspector.audioClipRequested(String(currentValue))
            }
            Text {
                Layout.fillWidth: true
                visible: root.clips.length === 0
                text: qsTr("Chưa có âm thanh thêm")
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.metadata
                wrapMode: Text.WordWrap
            }
            StudioIconButton {
                id: addAudio
                objectName: "manualAudioAddButton"
                iconName: "add"
                controlSize: UiMetrics.controlHeight
                enabled: root.inspector.editable && root.inspector.audioImportEnabled
                toolTipText: qsTr("Thêm âm thanh")
                showToolTip: true
                onClicked: addMenu.popup(addAudio, 0, height)
                TopBarPopupMenu {
                    id: addMenu
                    menuContentWidth: 168
                    AppMenuItem {
                        objectName: "manualAudioAddFromFile"
                        text: qsTr("Từ tệp…")
                        onTriggered: root.inspector.audioSourceRequested("file")
                    }
                    AppMenuItem {
                        text: qsTr("Từ Thư viện…")
                        onTriggered: root.inspector.audioSourceRequested("library")
                    }
                    AppMenuItem {
                        text: qsTr("Từ liên kết…")
                        onTriggered: root.inspector.openBackgroundMusicLinkDialog()
                    }
                }
            }
        }

        ColumnLayout {
            visible: root.clipIndex >= 0
            Layout.fillWidth: true
            spacing: Theme.space8

            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: qsTr("%1 – %2").arg(Timecode.label(Number(root.audioClip.start_ms || 0)))
                        .arg(Timecode.label(Number(root.audioClip.start_ms || 0) + Number(root.audioClip.duration_ms || 0)))
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.metadata
                    elide: Text.ElideRight
                }
                StudioIconButton {
                    iconName: "delete"
                    controlSize: 28
                    enabled: root.canEditClip
                    toolTipText: qsTr("Bỏ đoạn âm thanh")
                    showToolTip: true
                    onClicked: root.inspector.audioClipRemoveRequested(String(root.audioClip.clip_id))
                }
            }

            ManualLayerAudioControls {
                Layout.fillWidth: true
                enabled: root.canEditClip
                clipData: root.audioClip
                heading: qsTr("Mức âm")
                maximumVolume: root.legacyMusic ? 100 : 200
                volume: Automation.volumeAt(root.audioClip, Number(root.inspector.playheadSeconds || 0) * 1000)
                volumeEditable: !root.inspector.clipVolumeEditable || root.inspector.clipVolumeEditable(root.audioClip)
                onSettingsEdited: patch => root.editClip(patch)
            }

            PropertyRow {
                label: qsTr("Lặp âm thanh")
                AppSwitch {
                    objectName: "manualAudioLoopSwitch"
                    enabled: root.canEditClip
                    checked: Boolean(root.audioClip.loop)
                    onToggled: root.editClip({loop: checked})
                }
            }
            PropertyRow {
                label: qsTr("Tự giảm tiếng khi có lời")
                AppSwitch {
                    objectName: "manualAudioDuckingSwitch"
                    enabled: root.canEditClip
                    checked: root.ducking
                    onToggled: {
                        if (root.legacyMusic)
                            root.setDucking(checked, root.reductionDb);
                        else
                            root.editClip({duck_with_voice: checked});
                    }
                }
            }
            PropertyRow {
                visible: root.ducking
                label: qsTr("Mức giảm chung")
                NumericField {
                    enabled: root.canEditClip
                    from: -60; to: 0
                    value: Math.round(root.reductionDb)
                    suffix: " dB"
                    onValueModified: root.setDucking(Boolean(root.document.audio_ducking_enabled), value)
                }
            }
        }
    }
}
