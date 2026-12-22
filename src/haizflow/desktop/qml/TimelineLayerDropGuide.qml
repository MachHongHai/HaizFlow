pragma ComponentBehavior: Bound

import QtQuick
import "."

Rectangle {
    id: root
    height: 2
    radius: 1
    color: Theme.interactive
    Accessible.ignored: true

    Rectangle {
        anchors.verticalCenter: parent.verticalCenter
        width: root.height
        height: Theme.space8
        radius: 1
        color: root.color
    }
}
