import QtQuick
import QtQuick.Controls.Basic
import "."

SpinBox {
    id: root
    property bool compact: false
    readonly property int stepButtonWidth: compact ? 25 : 36

    implicitHeight: compact ? UiMetrics.compactControlHeight : 42
    editable: true
    leftPadding: stepButtonWidth + 2
    rightPadding: stepButtonWidth + 2
    font.pixelSize: compact ? TypeScale.control : Theme.body
    font.family: Theme.fontFamily
    activeFocusOnTab: true

    contentItem: TextInput {
        text: root.textFromValue(root.value, root.locale)
        color: root.enabled ? Theme.text : Theme.textDisabled
        font: root.font
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        readOnly: !root.editable
        validator: root.validator
        inputMethodHints: Qt.ImhFormattedNumbersOnly
        selectByMouse: true
    }

    down.indicator: Rectangle {
        x: 1
        y: 1
        width: root.stepButtonWidth
        height: root.height - 2
        color: root.down.pressed ? Theme.interactiveMuted : "transparent"

        AppIcon {
            anchors.centerIn: parent
            width: 16
            height: 16
            glyph: "\uE738"
            iconColor: root.enabled ? Theme.textMuted : Theme.textDisabled
            iconSize: Theme.iconSmall
        }
    }

    up.indicator: Rectangle {
        x: root.width - width - 1
        y: 1
        width: root.stepButtonWidth
        height: root.height - 2
        color: root.up.pressed ? Theme.interactiveMuted : "transparent"

        AppIcon {
            anchors.centerIn: parent
            width: 16
            height: 16
            glyph: "\uE710"
            iconColor: root.enabled ? Theme.textMuted : Theme.textDisabled
            iconSize: Theme.iconSmall
        }
    }

    background: Rectangle {
        radius: Theme.radiusSmall
        color: Theme.input
        border.width: root.visualFocus ? 2 : 1
        border.color: root.visualFocus ? Theme.controlFocus : Theme.outline
    }
}
