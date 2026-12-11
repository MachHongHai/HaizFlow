pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

StudioButton {
    id: root
    required property bool folded
    variant: "ghost"
    iconName: folded ? "chevronRight" : "chevronDown"
    leftPadding: Theme.space8
    rightPadding: Theme.space4
    flat: true
    font.pixelSize: TypeScale.label
    font.weight: Font.DemiBold
    toolTipText: folded ? qsTr("Mở nhóm %1").arg(text) : qsTr("Thu gọn nhóm %1").arg(text)
    showToolTip: true
    Accessible.name: toolTipText
    contentItem: RowLayout {
        spacing: Theme.space4
        AppIcon {
            Layout.preferredWidth: 14
            glyph: root.iconGlyph
            iconSize: Theme.iconSmall
            iconColor: Theme.textMuted
        }
        Text {
            Layout.fillWidth: true
            text: root.text
            font: root.font
            color: Theme.textMuted
            elide: Text.ElideRight
            textFormat: Text.PlainText
        }
    }
}
