import QtQuick
import "."

Rectangle {
    id: root
    property bool selected: false

    width: 22
    height: 22
    radius: Theme.radiusTiny
    color: selected ? Theme.interactive : Theme.surfaceElevated
    border.color: selected ? Theme.interactive : Theme.outlineStrong
    border.width: 1
    Accessible.ignored: true

    AppIcon {
        anchors.centerIn: parent
        visible: root.selected
        glyph: "\uE73E"
        iconColor: Theme.textOnAccent
        iconSize: Theme.iconSmall
    }
}
