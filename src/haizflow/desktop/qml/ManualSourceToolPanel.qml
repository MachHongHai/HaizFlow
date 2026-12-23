pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    property var inspector
    readonly property bool appliedAudioSeparation: AppController.enableAudioSeparation
    property bool draftAudioSeparation: appliedAudioSeparation
    onAppliedAudioSeparationChanged: draftAudioSeparation = appliedAudioSeparation
    spacing: Theme.space8

    SettingLabel {
        Layout.fillWidth: true
        text: qsTr("Video nguồn")
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space4
        enabled: AppController.hasOpenProject && AppController.canEditSelectedVideo
            && !root.inspector.taskQueued && !AppController.mediaImportBusy
        StudioButton {
            objectName: "manualImportSourceFile"
            Layout.fillWidth: true
            text: qsTr("Từ tệp")
            iconName: "folder"
            variant: "secondary"
            onClicked: AppController.browseVideo()
        }
        StudioButton {
            objectName: "manualImportSourceLink"
            Layout.fillWidth: true
            text: qsTr("Từ liên kết")
            iconName: "link"
            variant: "secondary"
            onClicked: root.inspector.sourceLinkRequested()
        }
        MediaLibraryButton {
            objectName: "manualImportSourceLibrary"
            Layout.fillWidth: true
            usage: "source"
            onMediaChosen: path => AppController.importLibrarySource(path)
        }
    }
    SettingLabel {
        Layout.fillWidth: true
        text: qsTr("Âm thanh")
    }
    SegmentedControl {
        Layout.fillWidth: true
        enabled: root.inspector.editable && !root.inspector.taskQueued
        currentValue: root.draftAudioSeparation ? "separated" : "original"
        options: [
            { "label": qsTr("Giữ âm thanh gốc"), "value": "original" },
            { "label": qsTr("Tách giọng"), "value": "separated" }
        ]
        onActivated: function(value) {
            root.draftAudioSeparation = value === "separated";
        }
    }
    StudioButton {
        Layout.fillWidth: true
        visible: root.draftAudioSeparation !== root.appliedAudioSeparation
        text: qsTr("Áp dụng nguồn âm thanh")
        variant: "primary"
        enabled: root.inspector.editable && !root.inspector.taskQueued
        onClicked: {
            AppController.enableAudioSeparation = root.draftAudioSeparation;
            root.inspector.scheduleSave();
        }
    }
    DeferredActionButton {
        Layout.fillWidth: true
        visible: root.appliedAudioSeparation && root.draftAudioSeparation
        objectName: "manualSeparateVoiceButton"
        readyText: root.inspector.toolState.cacheHit
            ? qsTr("Tách lại giọng") : qsTr("Chạy tách giọng")
        iconName: "volume"
        variant: "primary"
        actionEnabled: root.inspector.editable && !root.inspector.taskQueued && root.inspector.toolState.canRun
        actionContext: ({videoId: AppController.selectedVideoId})
        onExecute: context => {
            if (!context || context.videoId !== AppController.selectedVideoId)
                return;
            root.inspector.saveNow();
            AppController.runManualTool("separation");
        }
    }
}
