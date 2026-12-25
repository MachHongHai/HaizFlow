import QtQuick
import QtQuick.Controls.Basic
import "."

ScrollBar {
    id: root
    policy: ScrollBar.AsNeeded
    hoverEnabled: true
    implicitWidth: 8
    padding: 2
    minimumSize: 0.06
    background: null
    contentItem: Rectangle {
        implicitWidth: 4
        radius: 2
        color: root.hovered || root.pressed ? Theme.textSubtle : Theme.outlineStrong
        visible: root.size < 1
    }
}
