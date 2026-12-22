pragma ComponentBehavior: Bound

import QtQuick
import "."

Rectangle {
    id: root

    property bool compactStyle: false
    property bool selected: false
    property bool dropTarget: false
    property color legacyColor: Theme.input

    color: !compactStyle ? legacyColor
        : dropTarget ? Theme.interactiveMuted : selected ? Theme.surfaceElevated : Theme.input
    border.width: compactStyle ? 0 : 1
    border.color: Theme.divider

    Rectangle {
        visible: root.compactStyle
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: Theme.divider
    }
}
