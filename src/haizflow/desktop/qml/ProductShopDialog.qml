import QtQuick
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    objectName: "productShopDialog"
    required property var catalog

    title: qsTr("Sản phẩm")
    headerLabel: "TikTok Shop"
    preferredWidth: 1184
    maximumWidth: 1184
    maximumHeight: 820
    onOpened: focusCloseButton()

    ProductDirectoryPage {
        id: directoryPage
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 0
        Layout.preferredHeight: directoryPage.contentHeight
        catalog: root.catalog
    }

    Text {
        Layout.fillWidth: true
        visible: directoryPage.linkFailed
        text: qsTr("Không mở được trình duyệt. Hãy thử lại.")
        color: Theme.warning
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
        wrapMode: Text.WordWrap
    }

    ColumnLayout {
        objectName: "productShopDisclosure"
        Layout.fillWidth: true
        visible: directoryPage.products.length > 0
        spacing: Theme.space12

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Theme.divider
        }

        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            visible: directoryPage.pageCount > 1
            spacing: Theme.space12

            StudioButton {
                id: previousPage
                objectName: "shopPreviousPageButton"
                text: qsTr("Trang trước")
                enabled: directoryPage.pageIndex > 0
                onClicked: {
                    directoryPage.goToPage(directoryPage.pageIndex - 1);
                    if (!enabled)
                        nextPage.forceActiveFocus();
                }
            }

            Text {
                objectName: "shopPageLabel"
                text: qsTr("Trang %1 / %2").arg(directoryPage.pageIndex + 1).arg(directoryPage.pageCount)
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.label
            }

            StudioButton {
                id: nextPage
                objectName: "shopNextPageButton"
                text: qsTr("Trang sau")
                enabled: directoryPage.pageIndex < directoryPage.pageCount - 1
                onClicked: {
                    directoryPage.goToPage(directoryPage.pageIndex + 1);
                    if (!enabled)
                        previousPage.forceActiveFocus();
                }
            }
        }

        Text {
            Layout.fillWidth: true
            text: qsTr("HaizFlow có thể nhận hoa hồng khi bạn mua qua các link này.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            wrapMode: Text.WordWrap
        }
    }
}
