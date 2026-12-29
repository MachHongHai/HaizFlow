pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import "."
import "EditorTimecode.js" as Timecode

IconButton {
    id: root
    required property int timeMs
    property int displayTimeMs: timeMs
    property bool current: false
    property bool removable: false
    property bool moveEnabled: removable
    property string owner: ""
    property bool dragging: false
    property bool volumePoint: false
    signal seekRequested()
    signal removeRequested()
    signal optionsRequested()
    signal dragOffsetChanged(real pixels)
    signal dragFinished(bool commit)

    objectName: "timelinePositionMark-" + timeMs
    controlSize: 20
    tone: current || dragging ? "selected" : "ghost"
    readonly property string pointLabel: (volumePoint ? qsTr("Điểm âm lượng · %1") : qsTr("Điểm chuyển động · %1"))
        .arg(Timecode.label(displayTimeMs))
    toolTipText: moveEnabled ? qsTr("%1 · Kéo để đổi mốc, nhấp phải để xóa").arg(pointLabel) : pointLabel
    Accessible.name: pointLabel
    Accessible.selected: current
    showToolTip: !pointer.pressed
    ToolTip.visible: dragging || (showToolTip && hovered)
    ToolTip.text: dragging ? Timecode.label(displayTimeMs) : toolTipText
    ToolTip.delay: dragging ? 0 : 450

    function activatePoint() {
        seekRequested();
        forceActiveFocus(Qt.MouseFocusReason);
    }
    function cancelGesture() {
        pointer.armed = false;
        if (dragging) {
            dragging = false;
            dragFinished(false);
        }
    }
    onClicked: activatePoint()
    onOwnerChanged: cancelGesture()
    onTimeMsChanged: cancelGesture()
    onVisibleChanged: if (!visible) cancelGesture()
    onMoveEnabledChanged: if (!moveEnabled) cancelGesture()

    Keys.onPressed: event => {
        if (event.key === Qt.Key_Escape && pointer.armed) {
            event.accepted = true;
            cancelGesture();
        } else if (event.key === Qt.Key_Delete) {
            event.accepted = true;
            if (event.modifiers === Qt.NoModifier && removable && !pointer.armed && !event.isAutoRepeat)
                removeRequested();
        } else if (removable && (event.key === Qt.Key_Menu
                || (event.key === Qt.Key_F10 && event.modifiers === Qt.ShiftModifier))) {
            event.accepted = true;
            optionsRequested();
        }
    }
    TapHandler {
        acceptedButtons: Qt.RightButton
        enabled: root.removable && !pointer.armed
        onTapped: root.optionsRequested()
    }
    MouseArea {
        id: pointer
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton
        enabled: root.moveEnabled
        preventStealing: true
        cursorShape: Qt.SizeHorCursor
        property real pressSceneX: 0
        property bool armed: false

        onPressed: mouse => {
            armed = true;
            pressSceneX = mapToItem(null, mouse.x, mouse.y).x;
            root.forceActiveFocus(Qt.MouseFocusReason);
        }
        onPositionChanged: mouse => {
            if (!armed)
                return;
            // Scene coordinates stay stable as the diamond itself moves.
            const dx = mapToItem(null, mouse.x, mouse.y).x - pressSceneX;
            if (!root.dragging && Math.abs(dx) < 5)
                return;
            root.dragging = true;
            root.dragOffsetChanged(dx);
        }
        onReleased: mouse => {
            if (!armed)
                return;
            armed = false;
            if (root.dragging) {
                root.dragOffsetChanged(mapToItem(null, mouse.x, mouse.y).x - pressSceneX);
                root.dragging = false;
                root.dragFinished(true);
            } else if (containsMouse) {
                root.activatePoint();
            }
        }
        onCanceled: root.cancelGesture()
    }
    contentItem: Item {
        Rectangle {
            anchors.centerIn: parent
            width: 8
            height: 8
            rotation: 45
            color: root.current || root.dragging ? Theme.focus : Theme.surface
            border.color: root.current || root.dragging || root.hovered ? Theme.selectionStroke : Theme.textMuted
        }
    }
}
