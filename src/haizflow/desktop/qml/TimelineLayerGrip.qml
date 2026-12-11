pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import "."

Item {
    id: root

    property bool dragging: false
    readonly property string label: qsTr("Đổi thứ tự lớp (↑/↓)")
    signal dragStarted(point scenePosition)
    signal dragMoved(point scenePosition)
    signal dragFinished(point scenePosition)
    signal dragCanceled()
    signal stepRequested(int direction)

    objectName: "timelineLayerGrip"
    implicitWidth: 26
    implicitHeight: 30
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: label

    Keys.onUpPressed: root.stepRequested(1)
    Keys.onDownPressed: root.stepRequested(-1)

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusTiny
        color: root.dragging || hit.containsMouse ? Theme.surfaceStrong : "transparent"
        border.width: root.activeFocus ? 1 : 0
        border.color: Theme.controlFocus
    }

    Grid {
        anchors.centerIn: parent
        columns: 2
        spacing: 2
        Repeater {
            model: 6
            delegate: Rectangle {
                width: 2
                height: 2
                radius: 1
                color: root.dragging || hit.containsMouse ? Theme.text : Theme.textMuted
                Accessible.ignored: true
            }
        }
    }

    ToolTip.visible: hit.containsMouse && !hit.pressed
    ToolTip.text: label
    ToolTip.delay: 450

    MouseArea {
        id: hit
        anchors.fill: parent
        hoverEnabled: true
        preventStealing: true
        cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
        property real initialSceneY: 0
        onPressed: mouse => {
            initialSceneY = mapToItem(null, mouse.x, mouse.y).y;
            root.forceActiveFocus();
        }
        onPositionChanged: mouse => {
            if (!pressed)
                return;
            const scene = mapToItem(null, mouse.x, mouse.y);
            if (root.dragging) {
                root.dragMoved(scene);
            } else if (Math.abs(scene.y - initialSceneY) >= 6) {
                root.dragging = true;
                root.dragStarted(scene);
            }
        }
        onReleased: mouse => {
            if (!root.dragging)
                return;
            root.dragging = false;
            root.dragFinished(mapToItem(null, mouse.x, mouse.y));
        }
        onCanceled: {
            if (root.dragging) {
                root.dragging = false;
                root.dragCanceled();
            }
        }
    }
}
