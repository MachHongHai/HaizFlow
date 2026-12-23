pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    objectName: "tiktokShopDialog"

    required property var catalog
    property bool linkFailed: false
    title: qsTr("Ủng hộ HaizFlow")
    subtitle: qsTr("Mình có vài món hay trên TikTok Shop muốn chia sẻ với bạn.")
    preferredWidth: 650
    maximumHeight: 610
    bodySpacing: Theme.space12
    onOpened: closeAction.forceActiveFocus(Qt.OtherFocusReason)

    ScrollView {
        id: productScroll
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 0
        implicitHeight: productColumn.implicitHeight
        contentWidth: availableWidth
        contentHeight: productColumn.implicitHeight
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        clip: true

        ColumnLayout {
            id: productColumn
            spacing: Theme.space8
            width: productScroll.availableWidth

            Repeater {
                model: root.catalog ? root.catalog.products : []
                delegate: Rectangle {
                    id: product
                    required property int index
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: productRow.implicitHeight + Theme.space24
                    radius: Theme.radius
                    color: Theme.surfaceElevated
                    border.color: Theme.divider
                    border.width: 1

                    RowLayout {
                        id: productRow
                        anchors.fill: parent
                        anchors.margins: Theme.space12
                        spacing: Theme.space12

                        Rectangle {
                            Layout.preferredWidth: 64
                            Layout.preferredHeight: 64
                            radius: Theme.radiusSmall
                            color: Theme.surfaceMuted
                            Accessible.ignored: true

                            Text {
                                anchors.centerIn: parent
                                visible: photo.status !== Image.Ready
                                text: "\uE719"
                                font.family: Theme.iconFont
                                font.pixelSize: 24
                                color: Theme.textMuted
                            }

                            Image {
                                id: photo
                                anchors.fill: parent
                                source: root.catalog.images[product.modelData.image] || ""
                                sourceSize: Qt.size(128, 128)
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space4

                            Text {
                                Layout.fillWidth: true
                                text: product.modelData.name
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
                                Layout.fillWidth: true
                                visible: text.length > 0
                                text: product.modelData.description
                                textFormat: Text.PlainText
                                color: Theme.textMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.body
                                wrapMode: Text.Wrap
                                maximumLineCount: 3
                                elide: Text.ElideRight
                            }
                        }

                        StudioButton {
                            text: qsTr("Xem sản phẩm")
                            Accessible.name: qsTr("Xem %1 trên TikTok Shop").arg(product.modelData.name)
                            onClicked: root.linkFailed = !root.catalog.openProduct(product.index)
                            onActiveFocusChanged: {
                                if (!activeFocus)
                                    return;
                                const view = productScroll.contentItem as Flickable;
                                if (!view)
                                    return;
                                if (product.y < view.contentY)
                                    view.contentY = product.y;
                                else if (product.y + product.height > view.contentY + view.height)
                                    view.contentY = product.y + product.height - view.height;
                            }
                        }
                    }
                }
            }
        }
    }

    Text {
        Layout.fillWidth: true
        text: root.linkFailed
            ? qsTr("Không mở được trình duyệt. Hãy thử lại.")
            : qsTr("Nếu bạn mua qua các link này, HaizFlow có thể nhận hoa hồng. Cảm ơn bạn đã ủng hộ!")
        textFormat: Text.PlainText
        color: root.linkFailed ? Theme.warning : Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
        wrapMode: Text.WordWrap
    }

    footerActions: StudioButton {
        id: closeAction
        objectName: "tiktokShopCloseButton"
        text: qsTr("Đóng")
        variant: "primary"
        onClicked: root.close()
    }
}
