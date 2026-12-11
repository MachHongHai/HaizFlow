pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."
import "EditorTimecode.js" as Timecode

RowLayout {
    id: root
    required property var clipData
    property string fallbackName: ""

    spacing: Theme.space8

    Text {
        Layout.fillWidth: true
        text: String(root.clipData.name || root.fallbackName)
        textFormat: Text.PlainText
        elide: Text.ElideMiddle
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
    }
    Text {
        text: qsTr("%1 – %2").arg(Timecode.label(Number(root.clipData.start_ms || 0)))
            .arg(Timecode.label(Number(root.clipData.start_ms || 0) + Number(root.clipData.duration_ms || 0)))
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
    }
}
