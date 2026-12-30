pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    objectName: "tiktokShopDialog"

    required property var catalog
    property bool openDirectoryOnClose: false
    property bool linkFailed: false
    readonly property var products: root.catalog ? root.catalog.products : []
    readonly property var images: root.catalog ? root.catalog.images : ({})
    readonly property bool singleProduct: products.length === 1
    title: qsTr("Ủng hộ HaizFlow")
    subtitle: qsTr("Vài món mình chọn trên TikTok Shop.")
    preferredWidth: 600
    maximumHeight: 548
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
        ScrollBar.vertical: ShopScrollBar {}
        clip: true

        ColumnLayout {
            id: productColumn
            spacing: Theme.space8
            width: productScroll.availableWidth

            Repeater {
                model: root.products
                delegate: Rectangle {
                    id: product
                    objectName: "startupShopProductRow"
                    required property int index
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: productRow.implicitHeight + 2 * productRow.inset
                    radius: Theme.radius
                    color: Theme.surfaceElevated
                    border.color: Theme.divider
                    border.width: 1

                    function reveal() {
                        const view = productScroll.contentItem as Flickable;
                        if (!view)
                            return;
                        if (product.y < view.contentY)
                            view.contentY = product.y;
                        else if (product.y + product.height > view.contentY + view.height)
                            view.contentY = product.y + product.height - view.height;
                    }

                    RowLayout {
                        id: productRow
                        readonly property int inset: root.singleProduct ? Theme.space12 : Theme.space8
                        anchors.fill: parent
                        anchors.margins: inset
                        spacing: Theme.space12

                        ShopProductPhoto {
                            Layout.preferredWidth: root.singleProduct ? 108 : 56
                            Layout.preferredHeight: Layout.preferredWidth
                            inset: Theme.space4
                            decodeSize: root.singleProduct ? 256 : 128
                            source: root.images[product.modelData.image] || ""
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
                                font.pixelSize: root.singleProduct ? TypeScale.section : TypeScale.body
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
                                maximumLineCount: root.singleProduct ? 3 : 1
                                elide: Text.ElideRight
                            }

                            ShopProductLink {
                                Layout.fillWidth: true
                                Layout.topMargin: Theme.space4
                                productName: product.modelData.name
                                link: root.catalog.productLink(product.index)
                                onActionFocused: product.reveal()
                            }

                            ShopProductVideoActions {
                                Layout.fillWidth: true
                                catalog: root.catalog
                                productIndex: product.index
                                hasVideo: Boolean(product.modelData.hasVideo)
                                onOpenFinished: success => root.linkFailed = !success
                                onActionFocused: product.reveal()
                            }
                        }

                        StudioButton {
                            text: qsTr("Xem sản phẩm")
                            Accessible.name: qsTr("Xem %1 trên TikTok Shop").arg(product.modelData.name)
                            onClicked: root.linkFailed = !root.catalog.openProduct(product.index)
                            onActiveFocusChanged: if (activeFocus) product.reveal()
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
            : qsTr("HaizFlow có thể nhận hoa hồng khi bạn mua qua các link này.")
        textFormat: Text.PlainText
        color: root.linkFailed ? Theme.warning : Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
        wrapMode: Text.WordWrap
    }

    footerActions: [
        StudioButton {
            objectName: "startupShopViewAllButton"
            text: qsTr("Xem tất cả")
            variant: "ghost"
            onClicked: {
                root.openDirectoryOnClose = true;
                root.close();
            }
        },
        StudioButton {
            id: closeAction
            objectName: "tiktokShopCloseButton"
            text: qsTr("Đóng")
            variant: "primary"
            onClicked: root.close()
        }
    ]
}
