import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: root

    required property string name
    required property string description
    required property string productLink
    required property var catalog
    required property int productIndex
    property bool hasVideo: false
    property url photoSource
    signal openRequested
    signal videoOpenFinished(bool success)
    signal actionFocused

    radius: Theme.radius
    color: Theme.surfaceElevated
    border.color: Theme.divider
    border.width: 1
    implicitHeight: body.implicitHeight + 2 * Theme.space12

    ColumnLayout {
        id: body
        anchors.fill: parent
        anchors.margins: Theme.space12
        spacing: Theme.space8

        ShopProductPhoto {
            Layout.fillWidth: true
            Layout.preferredHeight: 124
            source: root.photoSource
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.space4

            Text {
                Layout.fillWidth: true
                text: root.name
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.section
                font.weight: Font.DemiBold
                wrapMode: Text.Wrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }

            Text {
                objectName: "shopProductDescription"
                Layout.fillWidth: true
                visible: text.length > 0
                text: root.description
                textFormat: Text.PlainText
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.body
                wrapMode: Text.Wrap
                maximumLineCount: 3
                elide: Text.ElideRight
            }
        }

        Item { Layout.fillHeight: true }

        ShopProductLink {
            Layout.fillWidth: true
            productName: root.name
            link: root.productLink
            onActionFocused: root.actionFocused()
        }

        StudioButton {
            objectName: "shopProductOpenButton"
            Layout.fillWidth: true
            variant: "primary"
            text: qsTr("Xem trên TikTok Shop")
            Accessible.name: qsTr("Xem %1 trên TikTok Shop").arg(root.name)
            onClicked: root.openRequested()
            onActiveFocusChanged: if (activeFocus) root.actionFocused()
        }

        ShopProductVideoActions {
            Layout.fillWidth: true
            catalog: root.catalog
            productIndex: root.productIndex
            hasVideo: root.hasVideo
            onOpenFinished: success => root.videoOpenFinished(success)
            onActionFocused: root.actionFocused()
        }
    }
}
