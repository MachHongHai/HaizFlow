pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."
import "PositionKeyframes.js" as PositionKeyframes

ColumnLayout {
    id: root
    required property var clipData
    required property int playheadMs
    property bool editable: true
    property bool compact: false

    readonly property int startMs: Number(clipData.start_ms || 0)
    readonly property int lengthMs: Number(clipData.duration_ms || 0)
    readonly property int localMs: playheadMs - startMs
    readonly property var points: PositionKeyframes.times(clipData)
    readonly property int current: PositionKeyframes.near(points, localMs)
    readonly property int previous: points.reduce((last, point) => point < (current >= 0 ? current : localMs) ? point : last, -1)
    readonly property int next: points.find(point => point > (current >= 0 ? current : localMs)) ?? -1
    signal removeRequested(int timeMs)
    signal seekRequested(int timeMs)

    objectName: "manualPositionControls"
    spacing: Theme.space4

    function seek(localPoint) {
        root.seekRequested(root.startMs + Math.min(localPoint, Math.max(0, root.lengthMs - 1)));
    }

    RowLayout {
        Layout.fillWidth: true
        Text {
            Layout.fillWidth: true
            text: qsTr("Chuyển động")
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            font.weight: Font.DemiBold
        }
        Text {
            visible: root.points.length > 0
            text: root.current >= 0 ? qsTr("Điểm %1/%2").arg(root.points.indexOf(root.current) + 1).arg(root.points.length)
                : qsTr("%1 điểm").arg(root.points.length)
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
        }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !root.compact || root.points.length > 0
        spacing: Theme.space4

        StudioIconButton {
            objectName: "manualPreviousPositionPoint"
            controlSize: 28
            iconName: "previous"
            toolTipText: qsTr("Đến điểm chuyển động trước")
            showToolTip: true
            enabled: root.previous >= 0
            onClicked: root.seek(root.previous)
        }
        StudioIconButton {
            objectName: "manualNextPositionPoint"
            controlSize: 28
            iconName: "next"
            toolTipText: qsTr("Đến điểm chuyển động sau")
            showToolTip: true
            enabled: root.next >= 0
            onClicked: root.seek(root.next)
        }
        Item { Layout.fillWidth: true }
        StudioButton {
            objectName: "manualRemovePositionPoint"
            visible: !root.compact
            text: qsTr("Xóa điểm")
            iconName: "delete"
            leadingIconWithText: true
            variant: "danger"
            flat: true
            toolTipText: qsTr("Xóa điểm chuyển động")
            showToolTip: true
            enabled: root.editable && root.current >= 0
            onClicked: root.removeRequested(root.startMs + root.current)
        }
        StudioIconButton {
            objectName: "manualRemoveCompactPositionPoint"
            visible: root.compact
            enabled: root.editable && root.current >= 0
            iconName: "delete"
            tone: "danger"
            controlSize: 28
            toolTipText: qsTr("Xóa điểm chuyển động")
            showToolTip: true
            onClicked: root.removeRequested(root.startMs + root.current)
        }
    }
    Text {
        Layout.fillWidth: true
        visible: root.points.length === 0
        text: qsTr("Đặt điểm đầu trên thanh công cụ, rồi chỉnh lớp ở mốc khác.")
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
        wrapMode: Text.WordWrap
    }
}
