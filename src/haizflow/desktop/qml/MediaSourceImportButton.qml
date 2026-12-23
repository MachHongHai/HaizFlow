import QtQuick
import QtQuick.Controls.Basic
import "."

StudioButton {
    id: root

    signal fileRequested()
    signal linkRequested()
    signal downloadProjectRequested()
    signal libraryMediaChosen(string path)

    property bool menuWasOpenOnPress: false

    text: qsTr("Nhập nguồn")
    iconGlyph: "\uE710"
    variant: "secondary"
    toolTipText: qsTr("Nhập từ tệp, thư viện, liên kết hoặc dự án tải xuống")
    showToolTip: !sourceMenu.visible
    onVisibleChanged: if (!visible) sourceMenu.close()
    onEnabledChanged: if (!enabled) sourceMenu.close()

    function openMenu() {
        if (!enabled)
            return
        sourceMenu.open()
    }

    onPressed: menuWasOpenOnPress = sourceMenu.visible
    onClicked: {
        if (menuWasOpenOnPress || sourceMenu.visible)
            sourceMenu.close()
        else
            sourceMenu.open()
    }

    MediaLibraryPickerLoader {
        id: libraryPicker
        usage: "source"
        onMediaChosen: path => root.libraryMediaChosen(path)
    }

    Menu {
        id: sourceMenu

        width: 224
        y: root.height + Theme.space4
        padding: 6
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnReleaseOutside

        background: Rectangle {
            color: Theme.surfaceElevated
            radius: Theme.radius
            border.width: 1
            border.color: Theme.outlineStrong
        }

        AppMenuItem {
            text: qsTr("Tệp")
            iconGlyph: "\uE8B7"
            onTriggered: root.fileRequested()
        }

        AppMenuItem {
            text: qsTr("Liên kết")
            iconGlyph: "\uE71B"
            onTriggered: root.linkRequested()
        }

        AppMenuItem {
            text: qsTr("Thư viện")
            iconGlyph: "\uE8B7"
            onTriggered: libraryPicker.pick()
        }

        AppMenuItem {
            text: qsTr("Từ dự án tải xuống")
            iconGlyph: "\uE896"
            onTriggered: root.downloadProjectRequested()
        }
    }
}
