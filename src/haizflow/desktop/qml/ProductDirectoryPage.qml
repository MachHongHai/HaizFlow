pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ScrollView {
    id: root
    objectName: "productDirectoryPage"
    required property var catalog
    property bool linkFailed: false
    property int pageIndex: 0
    readonly property int pageSize: 12
    readonly property var products: catalog ? catalog.products : []
    readonly property int pageCount: Math.max(1, Math.ceil(products.length / pageSize))
    readonly property var pageProducts: products.slice(pageIndex * pageSize, (pageIndex + 1) * pageSize)
    readonly property var images: catalog ? catalog.images : ({})
    readonly property string directoryStatus: catalog ? catalog.status : "ready"

    Component.onCompleted: if (root.catalog) root.catalog.start()
    onPageCountChanged: if (root.pageIndex >= root.pageCount) root.goToPage(root.pageCount - 1)
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    ScrollBar.vertical: ShopScrollBar {}
    contentWidth: availableWidth
    contentHeight: body.implicitHeight + Theme.space4 * 2
    clip: true

    function goToPage(index) {
        if (index < 0 || index >= root.pageCount || index === root.pageIndex)
            return;
        root.pageIndex = index;
        const view = root.contentItem as Flickable;
        if (view) {
            view.cancelFlick();
            view.contentY = view.originY;
        }
    }

    ColumnLayout {
        id: body
        width: Math.min(1120, Math.max(0, root.availableWidth - 2 * Theme.space4))
        x: Math.round((root.availableWidth - width) / 2)
        y: Theme.space4
        spacing: Theme.space12

        Text {
            Layout.fillWidth: true
            visible: root.products.length === 0
            text: root.directoryStatus === "loading" || root.directoryStatus === "idle" ? qsTr("Đang tải sản phẩm…")
                : root.directoryStatus === "unavailable" ? qsTr("Chưa tải được danh sách sản phẩm.")
                : qsTr("Chưa có sản phẩm nào.")
            wrapMode: Text.WordWrap
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.body
        }

        StudioButton {
            visible: root.directoryStatus === "unavailable"
            text: qsTr("Thử lại")
            onClicked: if (root.catalog) root.catalog.retry()
        }

        ColumnLayout {
            id: cards
            Layout.fillWidth: true
            visible: root.products.length > 0
            spacing: Theme.space12
            readonly property real cardWidth: Math.min(208, body.width)
            readonly property int columns: Math.max(1, Math.min(4, Math.floor((body.width + spacing) / (208 + spacing))))

            Repeater {
                model: Math.ceil(root.pageProducts.length / cards.columns)
                delegate: Item {
                    id: productRow
                    required property int index
                    readonly property int firstIndex: index * cards.columns
                    Layout.fillWidth: true
                    Layout.preferredHeight: rowLayout.implicitHeight

                    RowLayout {
                        id: rowLayout
                        anchors.horizontalCenter: productRow.horizontalCenter
                        width: implicitWidth
                        height: productRow.height
                        spacing: cards.spacing

                        Repeater {
                            model: root.pageProducts.slice(productRow.firstIndex, productRow.firstIndex + cards.columns)
                            delegate: ShopProductCard {
                                id: card
                                required property int index
                                required property var modelData
                                productIndex: root.pageIndex * root.pageSize + productRow.firstIndex + index
                                catalog: root.catalog
                                hasVideo: Boolean(modelData.hasVideo)
                                objectName: "directoryProductCard"
                                Layout.preferredWidth: cards.cardWidth
                                Layout.maximumWidth: cards.cardWidth
                                Layout.fillHeight: true
                                name: modelData.name
                                description: modelData.description
                                productLink: root.catalog.productLink(productIndex)
                                photoSource: root.images[modelData.image] || ""
                                onOpenRequested: root.linkFailed = !root.catalog.openProduct(card.productIndex)
                                onVideoOpenFinished: success => root.linkFailed = !success
                                onActionFocused: {
                                    const view = root.contentItem as Flickable;
                                    if (!view)
                                        return;
                                    const top = card.mapToItem(body, 0, 0).y + body.y;
                                    if (top < view.contentY)
                                        view.contentY = top;
                                    else if (top + card.height > view.contentY + view.height)
                                        view.contentY = top + card.height - view.height;
                                }
                            }
                        }
                    }
                }
            }
        }

    }
}
