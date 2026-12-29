import QtQuick
import QtQuick.Controls.Basic
import "."

StudioButton {
    id: root

    property bool hasMusic: false
    property string ownerKey: ""
    property bool menuWasOpen: false
    signal fileRequested()
    signal libraryChosen(string path)
    signal linkRequested()

    text: hasMusic ? qsTr("Thay nhạc") : qsTr("Thêm nhạc")
    iconName: "chevronDown"
    leadingIconWithText: true
    onOwnerKeyChanged: choices.close()
    onVisibleChanged: if (!visible) choices.close()
    onEnabledChanged: if (!enabled) choices.close()
    onPressed: menuWasOpen = choices.visible
    onClicked: {
        if (menuWasOpen || choices.visible)
            choices.close()
        else
            choices.open()
    }

    MediaLibraryPickerLoader {
        id: library
        usage: "source"
        pickerTitle: qsTr("Chọn âm thanh hoặc video từ Thư viện")
        actionText: qsTr("Dùng làm nhạc nền")
        onMediaChosen: path => root.libraryChosen(path)
    }

    Menu {
        id: choices
        y: root.height + Theme.space4
        width: Math.max(root.width, 144)
        padding: Theme.space4
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnReleaseOutside
        background: Rectangle {
            radius: Theme.radiusSmall
            color: Theme.surfaceElevated
            border.color: Theme.outlineStrong
            border.width: 1
        }
        AppMenuItem { text: qsTr("Tệp"); onTriggered: root.fileRequested() }
        AppMenuItem {
            objectName: "autoMusicLibraryChoice"
            text: qsTr("Thư viện")
            onTriggered: library.pick()
        }
        AppMenuItem { text: qsTr("Liên kết"); onTriggered: root.linkRequested() }
    }
}
