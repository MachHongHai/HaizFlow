pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    required property var clipData
    property bool editable: false
    property bool canMoveBack: false
    property bool canMoveFront: false
    property int playheadMs: 0
    property bool positionEditable: true
    property var previewPosition: ({})
    readonly property var transformData: clipData.transform || ({})
    readonly property var mediaMetadata: clipData.metadata || ({})
    readonly property bool video: clipData.kind === "video"
    readonly property bool audio: clipData.kind === "audio"
    readonly property bool canTransform: editable && positionEditable
    readonly property bool hasAudioControls: audio || (video && Boolean(mediaMetadata.has_audio) && !mediaMetadata.audio_detached)
    signal transformEdited(var patch)
    signal effectsEdited(var patch)
    signal orderEdited(int direction)
    signal deleteRequested()
    signal audioEdited(var patch)
    signal removePositionPoint(int timeMs)
    signal seekPositionPoint(int timeMs)

    function resetTransform() {
        root.transformEdited({position_x_percent: root.video ? 82 : 50,
            position_y_percent: root.video ? 22 : 50, scale_x_percent: 100,
            rotation_degrees: 0, opacity_percent: 100});
    }

    spacing: Theme.space8
    RowLayout {
        Layout.fillWidth: true
        AppIcon { glyph: IconCatalog.glyph(root.audio ? "audio" : root.video ? "video" : "image") }
        Text {
            Layout.fillWidth: true
            text: root.audio ? qsTr("Đoạn âm thanh") : root.video ? qsTr("Video chèn") : qsTr("Lớp ảnh")
            elide: Text.ElideRight
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            font.weight: Font.DemiBold
            color: Theme.text
        }
        StudioIconButton {
            iconName: "back"
            controlSize: 28
            visible: !root.audio
            toolTipText: root.video ? qsTr("Đưa lớp ra sau") : qsTr("Đưa ảnh ra sau")
            showToolTip: true
            enabled: root.editable && root.canMoveBack
            onClicked: root.orderEdited(-1)
        }
        StudioIconButton {
            iconName: "forward"
            controlSize: 28
            visible: !root.audio
            toolTipText: root.video ? qsTr("Đưa lớp ra trước") : qsTr("Đưa ảnh ra trước")
            showToolTip: true
            enabled: root.editable && root.canMoveFront
            onClicked: root.orderEdited(1)
        }
        StudioIconButton {
            iconName: "delete"
            controlSize: 28
            tone: "danger"
            toolTipText: root.audio ? qsTr("Xóa đoạn âm thanh") : root.video ? qsTr("Xóa video chèn") : qsTr("Xóa lớp ảnh")
            showToolTip: true
            enabled: root.editable
            onClicked: root.deleteRequested()
        }
    }
    Pane {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        padding: root.video ? Theme.space8 : 0
        background: Rectangle {
            visible: root.video
            radius: Theme.radius
            color: Theme.surface
            border.color: Theme.divider
        }
        contentItem: InspectorClipSummary {
            stacked: root.video
            clipData: root.clipData
        }
    }
    RowLayout {
        Layout.fillWidth: true
        Layout.topMargin: Theme.space4
        visible: !root.audio
        Text {
            Layout.fillWidth: true
            text: qsTr("Biến đổi")
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            font.weight: Font.DemiBold
        }
        StudioIconButton {
            objectName: "manualVideoResetTransform"
            visible: root.video
            enabled: root.canTransform
            iconName: "reset"
            controlSize: 28
            toolTipText: qsTr("Đặt lại biến đổi")
            showToolTip: true
            onClicked: root.resetTransform()
        }
    }
    GridLayout {
        visible: !root.audio
        Layout.fillWidth: true
        columns: 2
        uniformCellWidths: root.video
        columnSpacing: root.video ? Theme.space12 : Theme.space8
        rowSpacing: Theme.space8
        enabled: root.canTransform

        InspectorValueField {
            Layout.fillWidth: true
            label: qsTr("Ngang (%)")
            from: 0; to: 100
            value: Math.round(root.previewPosition.position_x_percent ?? root.transformData.position_x_percent ?? 50)
            onValueModified: value => root.transformEdited({position_x_percent: value})
        }
        InspectorValueField {
            Layout.fillWidth: true
            label: qsTr("Dọc (%)")
            from: 0; to: 100
            value: Math.round(root.previewPosition.position_y_percent ?? root.transformData.position_y_percent ?? 50)
            onValueModified: value => root.transformEdited({position_y_percent: value})
        }
        InspectorValueField {
            objectName: "manualVisualScaleField"
            Layout.fillWidth: true
            label: qsTr("Kích thước (%)")
            from: 5; to: 500
            stepSize: 5
            value: Math.round(root.previewPosition.scale_x_percent ?? root.transformData.scale_x_percent ?? 100)
            onValueModified: value => root.transformEdited({scale_x_percent: value})
        }
        InspectorValueField {
            objectName: "manualVisualRotationField"
            Layout.fillWidth: true
            label: qsTr("Góc xoay (°)")
            from: -3600; to: 3600
            stepSize: 5
            value: Math.round(root.previewPosition.rotation_degrees ?? root.transformData.rotation_degrees ?? 0)
            onValueModified: value => root.transformEdited({rotation_degrees: value})
        }
        InspectorValueField {
            objectName: "manualVisualTransparencyField"
            Layout.fillWidth: true
            label: qsTr("Độ trong suốt (%)")
            from: 0; to: 100
            value: 100 - Math.round(root.previewPosition.opacity_percent ?? root.transformData.opacity_percent ?? 100)
            onValueModified: value => root.transformEdited({opacity_percent: 100 - value})
        }
        StudioButton {
            visible: !root.video
            Layout.columnSpan: 2
            Layout.alignment: Qt.AlignLeft
            text: qsTr("Đặt lại biến đổi")
            iconName: "reset"
            leadingIconWithText: true
            variant: "ghost"
            onClicked: root.resetTransform()
        }
    }
    Rectangle {
        visible: root.video
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        Layout.topMargin: Theme.space4
        color: Theme.divider
    }
    Loader {
        Layout.fillWidth: true
        active: !root.audio
        visible: active
        sourceComponent: Component {
            ManualPositionControls {
                clipData: root.clipData
                playheadMs: root.playheadMs
                editable: root.canTransform
                compact: root.video
                onRemoveRequested: timeMs => root.removePositionPoint(timeMs)
                onSeekRequested: timeMs => root.seekPositionPoint(timeMs)
            }
        }
    }
    Loader {
        active: !root.audio
        visible: active
        Layout.fillWidth: true
        Layout.topMargin: Theme.space4
        sourceComponent: Component {
            ColumnLayout {
                spacing: Theme.space4
                Text {
                    text: qsTr("Hiệu ứng")
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.control
                    font.weight: Font.DemiBold
                    color: Theme.text
                }
                ManualLayerEffects {
                    Layout.fillWidth: true
                    enabled: root.editable
                    entrance: root.mediaMetadata.layer_entrance || "none"
                    exit: root.mediaMetadata.layer_exit || "none"
                    entranceMs: root.mediaMetadata.layer_entrance_ms ?? 600
                    exitMs: root.mediaMetadata.layer_exit_ms ?? 600
                    onEdited: patch => root.effectsEdited(patch)
                }
            }
        }
    }
    Rectangle {
        visible: root.video && root.hasAudioControls
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        Layout.topMargin: Theme.space4
        color: Theme.divider
    }
    Loader {
        active: root.hasAudioControls
        visible: active
        Layout.fillWidth: true
        sourceComponent: Component {
            ManualLayerAudioControls {
                clipData: root.clipData
                enabled: root.editable
                onSettingsEdited: patch => root.audioEdited(patch)
            }
        }
    }
}
