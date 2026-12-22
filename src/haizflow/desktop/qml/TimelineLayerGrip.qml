pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import "."

Control {
    id: root

    property bool dragging: false
    property bool available: true
    property bool showHandle: true
    property bool dragOwned: false
    property bool suppressTooltip: false
    readonly property string label: qsTr("Kéo để đổi thứ tự lớp (↑/↓)")
    signal dragStarted(point scenePosition)
    signal dragMoved(point scenePosition)
    signal dragFinished(point scenePosition)
    signal dragCanceled()
    signal stepRequested(int direction)
    signal tapped()

    objectName: "timelineLayerGrip"
    implicitWidth: 28
    implicitHeight: 30
    activeFocusOnTab: available && showHandle
    Accessible.role: Accessible.Button
    Accessible.name: label
    Accessible.ignored: !activeFocusOnTab

    Keys.onUpPressed: root.stepRequested(1)
    Keys.onDownPressed: root.stepRequested(-1)

    Rectangle {
        visible: root.showHandle
        anchors.centerIn: parent
        width: 24
        height: 24
        radius: Theme.radiusTiny
        color: root.available && (root.dragging || hit.containsMouse) ? Theme.surfaceStrong : "transparent"
        border.width: root.visualFocus && !root.suppressTooltip ? 1 : 0
        border.color: Theme.controlFocus
    }

    Grid {
        visible: root.showHandle
        anchors.centerIn: parent
        columns: 2
        spacing: 2
        Repeater {
            model: 6
            delegate: Rectangle {
                width: 2
                height: 2
                radius: 1
                color: !root.available ? Theme.textDisabled
                    : root.dragging ? Theme.focus : hit.containsMouse ? Theme.text : Theme.textMuted
                Accessible.ignored: true
            }
        }
    }

    ToolTip.visible: root.available && root.showHandle && hit.containsMouse && !hit.pressed && !root.suppressTooltip
    ToolTip.text: label
    ToolTip.delay: 450

    onDragOwnedChanged: {
        if (!dragOwned && dragging && hit.pressed) {
            dragging = false;
            hit.canceledByTimeline = true;
        }
    }

    MouseArea {
        id: hit
        enabled: root.available
        anchors.fill: parent
        hoverEnabled: true
        preventStealing: true
        cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
        property real initialSceneY: 0
        property bool canceledByTimeline: false
        onPressed: mouse => {
            canceledByTimeline = false;
            initialSceneY = mapToItem(null, mouse.x, mouse.y).y;
            if (root.showHandle)
                root.forceActiveFocus(Qt.MouseFocusReason);
        }
        onPositionChanged: mouse => {
            if (!pressed || canceledByTimeline)
                return;
            const scene = mapToItem(null, mouse.x, mouse.y);
            if (root.dragging) {
                root.dragMoved(scene);
            } else if (Math.abs(scene.y - initialSceneY) >= 4) {
                root.dragging = true;
                root.dragStarted(scene);
            }
        }
        onReleased: mouse => {
            if (canceledByTimeline)
                return;
            if (!root.dragging)
                root.tapped();
            else {
                root.dragging = false;
                root.dragFinished(mapToItem(null, mouse.x, mouse.y));
            }
        }
        onCanceled: {
            if (root.dragging) {
                root.dragging = false;
                root.dragCanceled();
            }
        }
    }
}
