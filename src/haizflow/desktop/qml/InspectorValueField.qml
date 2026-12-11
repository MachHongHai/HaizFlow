pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    required property string label
    property alias value: input.value
    property alias from: input.from
    property alias to: input.to
    property alias stepSize: input.stepSize
    signal valueModified(int value)

    spacing: Theme.space4
    Text {
        Layout.fillWidth: true
        text: root.label
        elide: Text.ElideRight
        color: root.enabled ? Theme.textMuted : Theme.textDisabled
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
        Accessible.ignored: true
    }
    AppSpinBox {
        id: input
        Layout.fillWidth: true
        Layout.minimumWidth: 58
        compact: true
        Accessible.name: root.label
        onValueModified: root.valueModified(value)
    }
}
