pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    required property var clipData
    property string heading: qsTr("Âm thanh")
    property int maximumVolume: 200
    property int volume: Number(clipData.volume_percent ?? 100)
    property bool volumeEditable: true
    readonly property bool muted: Boolean(clipData.muted)
    signal settingsEdited(var patch)
    spacing: Theme.space4

    RowLayout {
        Layout.fillWidth: true
        Text {
            Layout.fillWidth: true
            text: root.heading
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            font.weight: Font.DemiBold
        }
        Text {
            visible: root.muted
            text: qsTr("Đã tắt tiếng")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
        }
        StudioIconButton {
            objectName: "manualLayerMuteButton"
            controlSize: 28
            iconName: root.muted ? "muted" : "volume"
            toolTipText: root.muted ? qsTr("Bật tiếng") : qsTr("Tắt tiếng")
            showToolTip: true
            onClicked: root.settingsEdited({muted: !root.muted})
        }
    }
    GridLayout {
        id: soundGrid
        objectName: "manualLayerSoundFields"
        Layout.fillWidth: true
        visible: !root.muted
        columns: width >= 320 ? 3 : 2
        columnSpacing: Theme.space8
        rowSpacing: Theme.space8
        InspectorValueField {
            Layout.columnSpan: soundGrid.columns === 3 ? 1 : 2
            Layout.fillWidth: true
            label: qsTr("Âm lượng (%)")
            from: 0; to: root.maximumVolume
            stepSize: 5
            enabled: root.volumeEditable
            value: root.volume
            onValueModified: value => root.settingsEdited({volume_percent: value})
        }
        InspectorValueField {
            Layout.fillWidth: true
            label: qsTr("Tăng dần (ms)")
            from: 0; to: Number(root.clipData.duration_ms || 0)
            stepSize: 100
            value: Math.min(to, Number(root.clipData.fade_in_ms || 0))
            onValueModified: value => root.settingsEdited({fade_in_ms: value})
        }
        InspectorValueField {
            Layout.fillWidth: true
            label: qsTr("Giảm dần (ms)")
            from: 0; to: Number(root.clipData.duration_ms || 0)
            stepSize: 100
            value: Math.min(to, Number(root.clipData.fade_out_ms || 0))
            onValueModified: value => root.settingsEdited({fade_out_ms: value})
        }
    }
}
