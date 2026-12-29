pragma ComponentBehavior: Bound
import QtQuick
import "."

AppCheckBox {
    id: root
    property string description: ""

    padding: Theme.space12
    implicitHeight: Math.max(UiMetrics.controlHeight, contentItem.implicitHeight + topPadding + bottomPadding)
    Accessible.description: description

    background: Rectangle {
        radius: Theme.radius
        color: root.down || root.checked ? Theme.surfaceMuted
            : root.hovered ? Theme.surfaceStrong : Theme.surfaceElevated
        border.width: root.visualFocus ? 2 : 1
        border.color: root.visualFocus ? Theme.controlFocus
            : root.checked ? Theme.selectionOutline : Theme.outline
    }

    contentItem: Column {
        leftPadding: root.indicator.width + root.spacing
        spacing: Theme.space4

        Text {
            width: Math.max(0, parent.width - parent.leftPadding)
            text: root.text
            font.family: root.font.family
            font.pixelSize: root.font.pixelSize
            font.weight: Font.DemiBold
            color: root.enabled ? Theme.text : Theme.textDisabled
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            Accessible.ignored: true
        }
        Text {
            width: Math.max(0, parent.width - parent.leftPadding)
            visible: text.length > 0
            text: root.description
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            color: Theme.textMuted
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            Accessible.ignored: true
        }
    }
}
