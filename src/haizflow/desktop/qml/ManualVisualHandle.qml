pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import "."

Rectangle {
    id: root

    required property Item coordinateSpace
    required property string handleKind
    property bool oppositeDiagonal: false
    signal began(point position, int modifiers)
    signal moved(point position)
    signal finished()
    signal canceled()

    width: handleKind === "rotation" ? 22 : 10
    height: width
    radius: handleKind === "rotation" ? width / 2 : 2
    color: hit.pressed || hit.containsMouse ? Theme.focus
        : handleKind === "rotation" ? Theme.surfaceElevated : Theme.text
    border.color: handleKind === "rotation" ? Theme.selectionStroke : Theme.surface
    border.width: 1
    Accessible.ignored: true // Both values are keyboard-editable in the inspector.

    AppIcon {
        anchors.fill: parent
        visible: root.handleKind === "rotation"
        glyph: IconCatalog.glyph("refresh")
        iconColor: hit.pressed || hit.containsMouse ? Theme.textOnAccent : Theme.text
        iconSize: 13
    }

    ToolTip.visible: hit.containsMouse && !hit.pressed
    ToolTip.text: handleKind === "rotation" ? qsTr("Kéo để xoay") : qsTr("Kéo để đổi kích thước · Alt: giữ tâm")
    ToolTip.delay: 400

    MouseArea {
        id: hit
        anchors.fill: parent
        anchors.margins: root.handleKind === "rotation" ? -3 : -6
        hoverEnabled: true
        preventStealing: true
        cursorShape: root.handleKind === "rotation" ? Qt.CrossCursor
            : root.oppositeDiagonal ? Qt.SizeBDiagCursor : Qt.SizeFDiagCursor
        onPressed: mouse => root.began(mapToItem(root.coordinateSpace, mouse.x, mouse.y), mouse.modifiers)
        onPositionChanged: mouse => {
            if (pressed)
                root.moved(mapToItem(root.coordinateSpace, mouse.x, mouse.y));
        }
        onReleased: root.finished()
        onCanceled: root.canceled()
    }
}
