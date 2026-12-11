pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Button {
    id: root
    required property var preset
    required property bool selected

    objectName: "manualTitlePreset-" + preset.key
    focusPolicy: Qt.TabFocus
    hoverEnabled: true
    implicitWidth: 104
    implicitHeight: 56
    padding: Theme.space4
    Accessible.name: preset.label
    Accessible.checkable: true
    Accessible.checked: selected

    background: Rectangle {
        color: root.hovered || root.selected ? Theme.surfaceMuted : Theme.surface
        radius: Theme.radiusSmall
        border.width: 1
        border.color: root.visualFocus ? Theme.controlFocus
            : root.selected ? Theme.interactiveOutline : Theme.divider
    }
    contentItem: ColumnLayout {
        spacing: 2
        Rectangle {
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 34
            Layout.preferredHeight: 22
            color: root.preset.background
            radius: root.preset.radius
            Text {
                anchors.centerIn: parent
                text: "Aa"
                color: root.preset.foreground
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
