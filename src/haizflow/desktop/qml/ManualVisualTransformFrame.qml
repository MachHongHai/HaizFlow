pragma ComponentBehavior: Bound

import QtQuick
import "."

Item {
    id: root

    required property Item coordinateSpace
    required property point centerInCanvas
    property point positionOffset: Qt.point(0, 0)
    required property real angle
    required property real sizePercent
    signal draftChanged(var patch)
    signal committed(var patch)

    property string operation: ""
    property point initialPointer
    property point initialCenter
    property point cornerVector
    property real initialSize: 100
    property real initialAngle: 0
    property real pointerAngle: 0
    property real draftAngle: 0
    property bool centered: false
    property var patch: null

    function begin(kind, point, corner, centerResize) {
        initialPointer = point;
        initialCenter = centerInCanvas;
        initialSize = sizePercent;
        initialAngle = angle;
        draftAngle = angle;
        pointerAngle = Math.atan2(point.y - initialCenter.y, point.x - initialCenter.x);
        centered = centerResize;
        if (kind === "scale") {
            const activeCorner = mapToItem(coordinateSpace, width * corner.x, height * corner.y);
            cornerVector = Qt.point(activeCorner.x - initialCenter.x, activeCorner.y - initialCenter.y);
        }
        patch = null;
        operation = kind;
    }

    function move(point) {
        if (operation === "rotation") {
            const dx = point.x - initialCenter.x;
            const dy = point.y - initialCenter.y;
            if (Math.hypot(dx, dy) < 3)
                return;
            const next = Math.atan2(dy, dx);
            const step = Math.atan2(Math.sin(next - pointerAngle), Math.cos(next - pointerAngle));
            draftAngle = Math.max(-3600, Math.min(3600, draftAngle + step * 180 / Math.PI));
            pointerAngle = next;
            patch = {rotation_degrees: Math.round(draftAngle)};
        } else if (operation === "scale") {
            const dx = point.x - initialPointer.x;
            const dy = point.y - initialPointer.y;
            const lengthSq = Math.max(1, cornerVector.x ** 2 + cornerVector.y ** 2);
            const projection = (dx * cornerVector.x + dy * cornerVector.y) / lengthSq;
            const size = Math.max(5, Math.min(500, Math.round(initialSize * (1 + projection / (centered ? 1 : 2)))));
            const next = {scale_x_percent: size};
            if (!centered && coordinateSpace.width > 0 && coordinateSpace.height > 0) {
                const delta = (size / Math.max(1, initialSize)) - 1;
                next.position_x_percent = Math.max(0, Math.min(100,
                    (initialCenter.x + cornerVector.x * delta) * 100 / coordinateSpace.width - positionOffset.x));
                next.position_y_percent = Math.max(0, Math.min(100,
                    (initialCenter.y + cornerVector.y * delta) * 100 / coordinateSpace.height - positionOffset.y));
            }
            patch = next;
        }
        if (patch)
            draftChanged(patch);
    }

    function finish(accept) {
        if (accept && patch && (operation === "rotation" ? patch.rotation_degrees !== initialAngle
                : patch.scale_x_percent !== initialSize))
            committed(patch);
        patch = null;
        operation = "";
        draftChanged(null);
    }

    Rectangle {
        anchors.fill: parent
        color: "transparent"
        border.color: Theme.selectionStroke
        border.width: 1
        Accessible.ignored: true
    }

    Rectangle {
        x: (parent.width - width) / 2
        y: -19
        width: 1
        height: 19
        color: Theme.focus
        Accessible.ignored: true
    }

    ManualVisualHandle {
        objectName: "manualVisualRotateHandle"
        x: (parent.width - width) / 2
        y: -23 - height / 2
        coordinateSpace: root.coordinateSpace
        handleKind: "rotation"
        onBegan: (point, modifiers) => root.begin("rotation", point, Qt.point(0, 0), false)
        onMoved: point => root.move(point)
        onFinished: root.finish(true)
        onCanceled: root.finish(false)
    }

    Repeater {
        model: [Qt.point(0, 0), Qt.point(1, 0), Qt.point(0, 1), Qt.point(1, 1)]
        delegate: ManualVisualHandle {
            required property int index
            required property point modelData
            objectName: "manualVisualScaleHandle" + index
            coordinateSpace: root.coordinateSpace
            handleKind: "scale"
            oppositeDiagonal: modelData.x !== modelData.y
            x: root.width * modelData.x - width / 2
            y: root.height * modelData.y - height / 2
            onBegan: (point, modifiers) => root.begin("scale", point, modelData,
                (modifiers & Qt.AltModifier) !== 0)
            onMoved: point => root.move(point)
            onFinished: root.finish(true)
            onCanceled: root.finish(false)
        }
    }
}
