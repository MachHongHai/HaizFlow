pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."
import "EditorTimecode.js" as Timecode

GridLayout {
    id: root
    required property var clipData
    property string fallbackName: ""
    property bool stacked: false

    columns: stacked ? 1 : 2
    columnSpacing: Theme.space8
    rowSpacing: Theme.space4

    Text {
        Layout.fillWidth: true
        text: String(root.clipData.name || root.fallbackName)
        textFormat: Text.PlainText
        elide: Text.ElideMiddle
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: root.stacked ? TypeScale.control : TypeScale.label
        font.weight: root.stacked ? Font.DemiBold : Font.Normal
    }
    Text {
        Layout.fillWidth: root.stacked
        text: qsTr("%1 – %2").arg(Timecode.label(Number(root.clipData.start_ms || 0)))
            .arg(Timecode.label(Number(root.clipData.start_ms || 0) + Number(root.clipData.duration_ms || 0)))
        elide: Text.ElideRight
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
    }
}
