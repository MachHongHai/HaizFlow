pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."
import "TimelineViewport.js" as TimelineViewport

Flickable {
    id: root

    property var clipData: ({})
    readonly property string clipId: String(clipData.clip_id || "")
    readonly property string trackId: String(clipData.track_id || "")
    readonly property bool audioClip: trackId === "voice"
    readonly property bool watermarkClip: String(clipData.clip_id || "") === "watermark-1"
    readonly property bool titleClip: TimelineViewport.isTitleTrack(trackId)
    readonly property bool imageClip: /^manual-(image|video)-/.test(trackId)
    property bool canMoveImageBack: false
    property bool canMoveImageFront: false
    property bool canEditTitle: false
    property bool voiceTimingEditable: false
    property bool titlePortrait: false
    property int playheadMs: 0
    property bool positionEditable: true
    property var previewPosition: ({})
    property var titleRequest: null
    readonly property ManualTitleInspector activeTitleEditor: titleEditor.status === Loader.Ready
        ? titleEditor.item as ManualTitleInspector : null
    signal openImageToolRequested()
    signal editTitleRequested(string id)
    signal titleSaved(string id, int startMs)
    signal titleDismissed()
    signal deleteTitleRequested(string id)
    signal watermarkSettingsEdited()
    signal imageTransformEdited(string id, var patch)
    signal imageEffectsEdited(string id, var patch)
    signal imageOrderEdited(string id, int direction)
    signal deleteImageRequested(string id)
    signal addedMediaAudioEdited(string id, var patch)
    signal removePositionPoint(string id, int timeMs)
    signal seekPositionPoint(int timeMs)

    contentWidth: width
    contentHeight: Math.max(height, content.implicitHeight + Theme.space24
        + (titleFooter.visible ? titleFooter.height : 0))
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    onTitleRequestChanged: contentY = 0
    onClipIdChanged: contentY = 0

    function applyTitleEdits() {
        if (activeTitleEditor)
            activeTitleEditor.applyEdits();
    }

    Rectangle {
        id: titleFooter
        parent: root
        visible: !!root.activeTitleEditor && !!root.titleRequest && !root.activeTitleEditor.clipId
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 50
        z: 2
        color: Theme.surface
        Rectangle { width: parent.width; height: 1; color: Theme.divider }

        StudioButton {
            objectName: "saveManualTitleFooterButton"
            anchors.right: parent.right
            anchors.rightMargin: Theme.space12
            anchors.verticalCenter: parent.verticalCenter
            iconName: "add"
            leadingIconWithText: true
            text: qsTr("Thêm vào timeline")
            enabled: !!root.activeTitleEditor && root.activeTitleEditor.canSave
            variant: "primary"
            onClicked: if (root.activeTitleEditor) root.activeTitleEditor.save()
        }
    }

    ColumnLayout {
        id: content
        x: Theme.space12
        y: Theme.space12
        width: root.width - Theme.space24
        spacing: Theme.space8

        Text {
            Layout.fillWidth: true
            visible: !root.titleRequest && !root.trackId
            text: qsTr("Chọn một đoạn trên timeline để chỉnh.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            wrapMode: Text.WordWrap
        }

        AudioClipInspector {
            visible: !root.titleRequest && root.audioClip
            Layout.fillWidth: true
            Layout.preferredHeight: root.audioClip ? Math.max(100, root.height - Theme.space24) : 0
            clipData: root.clipData
            timingEditable: root.voiceTimingEditable
        }

        FormSection {
            visible: !root.titleRequest && root.titleClip
            Layout.fillWidth: true
            title: qsTr("Chữ trên video")
            InspectorClipSummary {
                Layout.fillWidth: true
                clipData: root.clipData
            }
            RowLayout {
                Layout.fillWidth: true
                StudioButton {
                    Layout.fillWidth: true
                    text: qsTr("Chỉnh chữ…")
                    variant: "secondary"
                    enabled: root.canEditTitle
                    onClicked: root.editTitleRequested(String(root.clipData.clip_id || ""))
                }
                StudioIconButton {
                    iconName: "delete"
                    toolTipText: qsTr("Xóa chữ")
                    showToolTip: true
                    enabled: root.canEditTitle
                    onClicked: root.deleteTitleRequested(String(root.clipData.clip_id || ""))
                }
            }
        }

        Loader {
            id: titleEditor
            active: !!root.titleRequest
            visible: active
            Layout.fillWidth: true
            sourceComponent: Component {
                ManualTitleInspector {
                    request: root.titleRequest
                    editable: root.canEditTitle
                    portrait: root.titlePortrait
                    externalSave: true
                    onSaved: (id, startMs) => root.titleSaved(id, startMs)
                    onDismissed: root.titleDismissed()
                    onDeleteRequested: id => root.deleteTitleRequested(id)
                }
            }
        }

        Loader {
            active: !root.titleRequest && root.imageClip
            visible: active
            Layout.fillWidth: true
            sourceComponent: Component {
                ManualImageInspector {
                    clipData: root.clipData
                    playheadMs: root.playheadMs
                    positionEditable: root.positionEditable
                    previewPosition: root.previewPosition
                    editable: root.canEditTitle
                    canMoveBack: root.canMoveImageBack
                    canMoveFront: root.canMoveImageFront
                    onTransformEdited: patch => root.imageTransformEdited(String(root.clipData.clip_id), patch)
                    onEffectsEdited: patch => root.imageEffectsEdited(String(root.clipData.clip_id), patch)
                    onOrderEdited: direction => root.imageOrderEdited(String(root.clipData.clip_id), direction)
                    onDeleteRequested: root.deleteImageRequested(String(root.clipData.clip_id))
                    onAudioEdited: patch => root.addedMediaAudioEdited(String(root.clipData.clip_id), patch)
                    onRemovePositionPoint: timeMs => root.removePositionPoint(String(root.clipData.clip_id), timeMs)
                    onSeekPositionPoint: timeMs => root.seekPositionPoint(timeMs)
                }
            }
        }

        ColumnLayout {
            visible: !root.titleRequest && root.watermarkClip
            Layout.fillWidth: true
            Text {
                text: qsTr("Watermark")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.section
            }
            InspectorClipSummary {
                Layout.fillWidth: true
                clipData: root.clipData
                fallbackName: qsTr("Watermark")
            }
            Loader {
                id: watermarkStyleLoader
                Layout.fillWidth: true
                active: !root.titleRequest && root.watermarkClip && AppController.watermarkKind === "text"
                sourceComponent: Component {
                    ManualWatermarkStyleControls {
                        width: watermarkStyleLoader.width
                        enabled: AppController.canEditSelectedVideo
                        onWatermarkStyleEdited: root.watermarkSettingsEdited()
                    }
                }
            }
            StudioButton {
                visible: root.watermarkClip
                text: qsTr("Tùy chọn khác")
                variant: "secondary"
                onClicked: root.openImageToolRequested()
            }
        }

    }

    ScrollBar.vertical: ScrollBar {
        policy: root.contentHeight > root.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
    }
}
