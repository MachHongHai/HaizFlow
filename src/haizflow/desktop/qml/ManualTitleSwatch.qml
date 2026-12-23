pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Button {
    id: root
    required property var preset
    required property bool selected
    readonly property bool hasArtwork: !!preset.art

    objectName: "manualTitlePreset-" + preset.key
    focusPolicy: Qt.TabFocus
    hoverEnabled: true
    implicitWidth: 104
    implicitHeight: hasArtwork ? 76 : 54
    padding: Theme.space4
    Accessible.name: preset.label
    Accessible.checkable: true
    Accessible.checked: selected

    background: Rectangle {
        color: root.hovered || root.selected ? Theme.surfaceMuted : Theme.surface
        radius: Theme.radiusSmall
        border.width: 1
        border.color: root.visualFocus ? Theme.controlFocus
            : root.selected ? Theme.interactive : Theme.divider
    }
    contentItem: ColumnLayout {
        spacing: Theme.space4
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: Theme.radiusTiny
            gradient: Gradient {
                GradientStop { position: 0; color: Theme.titlePreviewTop }
                GradientStop { position: 1; color: Theme.titlePreviewBottom }
            }
            Image {
                anchors.fill: parent
                anchors.margins: Theme.space4
                source: root.preset.art || ""
                sourceSize: Qt.size(360, 160)
                fillMode: Image.PreserveAspectFit
                smooth: true
                visible: root.hasArtwork
                Accessible.ignored: true
            }
            Text {
                anchors.centerIn: parent
                visible: !root.hasArtwork
                text: qsTr("Phần 1")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.control
                font.bold: true
            }
        }
        Text {
            Layout.fillWidth: true
            text: root.preset.label
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            color: root.selected ? Theme.text : Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
        }
    }
}
