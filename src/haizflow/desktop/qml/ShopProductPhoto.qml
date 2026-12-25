import QtQuick
import "."

Rectangle {
    id: root
    property url source
    property int inset: Theme.space8
    property int decodeSize: 256

    radius: Theme.radiusSmall
    color: Theme.surfaceMuted
    Accessible.ignored: true

    FluentIcon {
        anchors.centerIn: parent
        width: 22
        height: 22
        visible: artwork.status !== Image.Ready
        name: "image"
        iconSize: 22
    }

    Image {
        id: artwork
        objectName: "shopProductPhoto"
        anchors.fill: parent
        anchors.margins: root.inset
        source: root.source
        sourceSize: Qt.size(root.decodeSize, root.decodeSize)
        fillMode: Image.PreserveAspectFit
        asynchronous: true
    }
}
