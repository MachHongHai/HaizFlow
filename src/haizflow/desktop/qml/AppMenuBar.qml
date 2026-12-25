pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Rectangle {
    id: root

    signal newSingleProjectRequested
    signal manualProjectRequested
    signal newBatchProjectRequested
    signal newDownloadProjectRequested
    signal newPublishProjectRequested
    signal settingsRequested
    signal productsRequested
    signal apiKeysRequested
    signal packagesRequested
    signal mcpRequested
    signal undoRequested
    signal redoRequested
    signal aboutRequested
    signal copyrightRequested
    signal backRequested
    signal forwardRequested
    signal homeRequested

    property bool canGoBack: false
    property bool canGoForward: false
    property bool editAvailable: false
    property bool canUndo: false
    property bool canRedo: false
    property bool productsActive: false
    function focusProductsButton() { productsButton.forceActiveFocus(Qt.OtherFocusReason); }
    property var updateController: AppController
    property bool helpWasOpenOnPress: false

    implicitHeight: 40
    color: Theme.topBar

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1
        color: Theme.divider
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: Theme.space12
        anchors.rightMargin: Theme.space12
        spacing: 2

        TopBarNavigationButton {
            objectName: "homeNavigationButton"
            glyph: "\uE80F"
            toolTipText: qsTr("Trang chủ")
            onClicked: root.homeRequested()
        }

        Rectangle {
            Layout.preferredWidth: 1
            Layout.preferredHeight: 18
            Layout.leftMargin: Theme.space4
            Layout.rightMargin: Theme.space4
            color: Theme.divider
        }

        TopBarNavigationButton {
            objectName: "backNavigationButton"
            glyph: "\uE72B"
            toolTipText: qsTr("Quay lại")
            enabled: root.canGoBack
            onClicked: root.backRequested()
        }

        TopBarNavigationButton {
            objectName: "forwardNavigationButton"
            glyph: "\uE72A"
            toolTipText: qsTr("Tiến")
            enabled: root.canGoForward
            onClicked: root.forwardRequested()
        }

        Item {
            Layout.preferredWidth: Theme.space4
        }

        TopBarMenuButton {
            id: projectButton

            objectName: "projectMenuButton"
            text: qsTr("Dự án")
            onPressed: menuWasOpenOnPress = projectMenu.visible
            onClicked: root.toggleMenu(projectMenu, projectButton, menuWasOpenOnPress)
        }

        TopBarMenuButton {
            id: editButton

            objectName: "editMenuButton"
            text: qsTr("Chỉnh sửa")
            enabled: root.editAvailable
            onPressed: menuWasOpenOnPress = editMenu.visible
            onClicked: root.toggleMenu(editMenu, editButton, menuWasOpenOnPress)
        }

        TopBarMenuButton {
            id: settingsButton

            objectName: "settingsMenuButton"
            text: qsTr("Cài đặt")
            onPressed: menuWasOpenOnPress = settingsMenu.visible
            onClicked: root.toggleMenu(settingsMenu, settingsButton, menuWasOpenOnPress)
        }

        TopBarMenuButton {
            id: productsButton
            objectName: "productsNavigationButton"
            text: qsTr("Sản phẩm")
            selected: root.productsActive
            onClicked: root.productsRequested()
        }

        Item {
            Layout.fillWidth: true
        }

        TopBarMenuButton {
            id: updatesButton
            objectName: "appUpdatesButton"
            text: qsTr("Phiên bản mới")
            Accessible.name: root.updateController.hasAppUpdate
                ? qsTr("Phiên bản mới, có 1 thông báo") : text
            onPressed: menuWasOpenOnPress = updatesPopup.visible
            onClicked: {
                if (menuWasOpenOnPress) updatesPopup.close();
                else root.showUpdates();
            }

            Rectangle {
                objectName: "appUpdateBadge"
                visible: root.updateController.hasAppUpdate
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.topMargin: -2
                anchors.rightMargin: -2
                width: 14
                height: 14
                radius: 7
                color: Theme.windowCloseHover
                Text {
                    anchors.centerIn: parent
                    text: "1"
                    color: Theme.textOnDark
                    font.family: Theme.fontFamily
                    font.pixelSize: 10
                    font.weight: Font.DemiBold
                }
            }
        }

        TopBarNavigationButton {
            id: helpButton

            objectName: "helpButton"
            glyph: "\uE897"
            toolTipText: qsTr("Thông tin HaizFlow")
            onPressed: root.helpWasOpenOnPress = helpMenu.visible
            onClicked: {
                projectMenu.close();
                editMenu.close();
                settingsMenu.close();
                updatesPopup.close();
                root.toggleMenu(helpMenu, helpButton, root.helpWasOpenOnPress);
            }
        }
    }

    function toggleMenu(menu, anchorButton, wasOpenOnPress) {
        updatesPopup.close();
        if (wasOpenOnPress || menu.visible) {
            menu.close();
            return;
        }

        projectMenu.close();
        editMenu.close();
        settingsMenu.close();
        helpMenu.close();
        const anchorPosition = anchorButton.mapToItem(Overlay.overlay, 0, 0);
        const barBottom = root.mapToItem(Overlay.overlay, 0, root.height);
        menu.x = Math.round(Math.max(Theme.space8, Math.min(anchorPosition.x,
            Overlay.overlay.width - menu.width - Theme.space8)));
        menu.y = Math.round(barBottom.y + Theme.space4);
        menu.open();
    }

    function showUpdates() {
        if (updatesPopup.visible) return;
        projectMenu.close();
        editMenu.close();
        settingsMenu.close();
        helpMenu.close();
        const position = updatesButton.mapToItem(Overlay.overlay, 0, updatesButton.height);
        updatesPopup.x = Math.max(Theme.space8, Math.min(position.x,
            Overlay.overlay.width - updatesPopup.width - Theme.space8));
        updatesPopup.y = position.y + Theme.space8;
        updatesPopup.open();
        root.updateController.checkAppUpdateIfNeeded();
    }

    AppUpdatePopup {
        id: updatesPopup
        controller: root.updateController
    }

    TopBarPopupMenu {
        id: helpMenu
        objectName: "helpMenuPopup"
        parent: Overlay.overlay
        menuContentWidth: Math.max(helpAboutItem.implicitWidth, helpCopyrightItem.implicitWidth)
        AppMenuItem {
            id: helpAboutItem
            text: qsTr("Giới thiệu")
            onTriggered: root.aboutRequested()
        }
        AppMenuItem {
            id: helpCopyrightItem
            text: qsTr("Bản quyền")
            onTriggered: root.copyrightRequested()
        }
    }

    TopBarPopupMenu {
        id: editMenu

        objectName: "editMenuPopup"
        parent: Overlay.overlay
        menuContentWidth: Math.max(undoItem.implicitWidth, redoItem.implicitWidth)

        AppMenuItem {
            id: undoItem

            text: qsTr("Hoàn tác")
            enabled: root.canUndo
            onTriggered: root.undoRequested()
        }

        AppMenuItem {
            id: redoItem

            text: qsTr("Làm lại")
            enabled: root.canRedo
            onTriggered: root.redoRequested()
        }
    }

    TopBarPopupMenu {
        id: projectMenu

        objectName: "projectMenuPopup"
        parent: Overlay.overlay
        menuContentWidth: Math.max(
            newSingleProjectItem.implicitWidth,
            newManualProjectItem.implicitWidth,
            newBatchProjectItem.implicitWidth,
            newDownloadProjectItem.implicitWidth,
            newPublishProjectItem.implicitWidth)

        AppMenuItem {
            id: newSingleProjectItem

            text: qsTr("Dự án Tự động mới")
            onTriggered: root.newSingleProjectRequested()
        }

        AppMenuItem {
            id: newManualProjectItem

            text: qsTr("Dự án Thủ công mới")
            onTriggered: root.manualProjectRequested()
        }

        AppMenuItem {
            id: newBatchProjectItem

            text: qsTr("Dự án Hàng loạt mới")
            onTriggered: root.newBatchProjectRequested()
        }

        MenuSeparator {}

        AppMenuItem {
            id: newDownloadProjectItem

            text: qsTr("Dự án Tải xuống mới")
            onTriggered: root.newDownloadProjectRequested()
        }

        AppMenuItem {
            id: newPublishProjectItem

            text: qsTr("Dự án Đăng mạng xã hội mới")
            onTriggered: root.newPublishProjectRequested()
        }
    }

    TopBarPopupMenu {
        id: settingsMenu

        objectName: "settingsMenuPopup"
        parent: Overlay.overlay
        menuContentWidth: Math.max(
            settingsItem.implicitWidth,
            apiKeysItem.implicitWidth,
            packagesItem.implicitWidth,
            mcpItem.implicitWidth,
            guideItem.implicitWidth,
            reportIssueItem.implicitWidth,
            aboutItem.implicitWidth, copyrightItem.implicitWidth)

        AppMenuItem {
            id: settingsItem

            text: qsTr("Cài đặt")
            onTriggered: root.settingsRequested()
        }

        AppMenuItem {
            id: apiKeysItem

            text: qsTr("API Key")
            onTriggered: root.apiKeysRequested()
        }

        AppMenuItem {
            id: packagesItem

            text: qsTr("Gói tài nguyên")
            onTriggered: root.packagesRequested()
        }

        AppMenuItem {
            id: mcpItem
            objectName: "mcpSettingsMenuItem"
            text: qsTr("MCP")
            onTriggered: root.mcpRequested()
        }

        MenuSeparator {}

        AppMenuItem {
            id: guideItem

            text: qsTr("Hướng dẫn sử dụng")
            onTriggered: AppController.openExternalUrl("https://github.com/MachHongHai/HaizFlow/blob/main/docs/user-guide.vi.md")
        }

        AppMenuItem {
            id: reportIssueItem

            text: qsTr("Báo lỗi")
            onTriggered: AppController.openExternalUrl("https://github.com/MachHongHai/HaizFlow/issues/new")
        }

        MenuSeparator {}

        AppMenuItem {
            id: aboutItem

            text: qsTr("Giới thiệu")
            onTriggered: root.aboutRequested()
        }
        AppMenuItem {
            id: copyrightItem
            text: qsTr("Bản quyền")
            onTriggered: root.copyrightRequested()
        }
    }

}
