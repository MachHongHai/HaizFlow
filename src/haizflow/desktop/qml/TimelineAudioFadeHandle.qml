pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import "."

Item {
    id: root
    required property bool fadeIn
    required property int lengthMs
    required property int fadeMs
    required property real pixelsPerSecond
    property int draftMs: fadeMs
    signal committed(int value)
    signal editing(bool active)

    objectName: fadeIn ? "timelineFadeInHandle" : "timelineFadeOutHandle"
    width: 14
    height: 14
    y: 1
    function offset(ms) {
        return Math.max(0, Math.min(parent.width / 2 - width - 8, ms * pixelsPerSecond / 1000));
    }
    x: fadeIn ? 8 + offset(pointer.pressed ? draftMs : fadeMs)
        : parent.width - width - 8 - offset(pointer.pressed ? draftMs : fadeMs)

    ToolTip.visible: pointer.containsMouse || pointer.pressed
    ToolTip.text: (fadeIn ? qsTr("Tăng dần · %1 ms") : qsTr("Giảm dần · %1 ms"))
        .arg(pointer.pressed ? draftMs : fadeMs)
    ToolTip.delay: pointer.pressed ? 0 : 350
    Accessible.ignored: true // Inspector fields expose the same edit by keyboard.

    Rectangle {
        anchors.centerIn: parent
        width: 8
        height: 8
        radius: 4
        color: pointer.pressed ? Theme.focus : Theme.surface
        border.color: Theme.selectionStroke
    }
    MouseArea {
        id: pointer
        anchors.fill: parent
        cursorShape: Qt.SizeHorCursor
        preventStealing: true
        hoverEnabled: true
        property real startX: 0
        property int startFade: 0

        onPressed: mouse => {
            startX = mapToItem(null, mouse.x, mouse.y).x;
            startFade = root.fadeMs;
            root.draftMs = startFade;
            root.editing(true);
        }
        onPositionChanged: mouse => {
            if (!pressed)
                return;
            const dx = mapToItem(null, mouse.x, mouse.y).x - startX;
            const deltaMs = Math.round(dx * 1000 / Math.max(0.001, root.pixelsPerSecond));
            root.draftMs = Math.max(0, Math.min(root.lengthMs, startFade + (root.fadeIn ? deltaMs : -deltaMs)));
        }
        onCanceled: root.editing(false)
        onReleased: {
            root.editing(false);
            if (root.draftMs !== startFade)
                root.committed(root.draftMs);
        }
    }
}
