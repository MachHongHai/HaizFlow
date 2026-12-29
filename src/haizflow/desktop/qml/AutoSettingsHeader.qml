import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Button {
    id: root

    property string summary: ""
    property string symbol: ""
    property bool expanded: false
    implicitHeight: Math.max(44, implicitContentHeight + topPadding + bottomPadding)
    focusPolicy: Qt.TabFocus
    leftPadding: Theme.space12
    rightPadding: Theme.space12
    topPadding: Theme.space8
    bottomPadding: Theme.space8
    Accessible.name: text
    Accessible.description: (expanded ? qsTr("Đang mở") : qsTr("Đang thu gọn")) + ". " + summary

    background: Rectangle {
        color: root.expanded || root.hovered ? Theme.surfaceMuted : "transparent"
        border.color: Theme.controlFocus
        border.width: root.visualFocus ? 2 : 0

        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: Theme.divider
            visible: !root.visualFocus
        }
    }

    contentItem: RowLayout {
        spacing: Theme.space8
        AppIcon {
            Layout.preferredWidth: Theme.iconSmall
            Layout.preferredHeight: Theme.iconSmall
            glyph: root.symbol
            iconColor: root.expanded ? Theme.interactive : Theme.textMuted
            iconSize: Theme.iconSmall
            Accessible.ignored: true
        }
        Text {
            Layout.maximumWidth: Math.max(0, root.availableWidth - Theme.space8 * 3 - Theme.iconSmall * 2)
            Layout.preferredWidth: implicitWidth
            text: root.text
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.body
            font.weight: Font.DemiBold
            textFormat: Text.PlainText
            elide: Text.ElideRight
        }
        Text {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: root.availableWidth >= 246 ? root.summary : ""
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.caption
            horizontalAlignment: Text.AlignRight
            elide: Text.ElideRight
            textFormat: Text.PlainText
        }
        AppIcon {
            Layout.preferredWidth: Theme.iconSmall
            Layout.preferredHeight: Theme.iconSmall
            glyph: IconCatalog.glyph(root.expanded ? "chevronUp" : "chevronDown")
            iconColor: Theme.textMuted
            iconSize: Theme.iconSmall
            Accessible.ignored: true
        }
    }
}
