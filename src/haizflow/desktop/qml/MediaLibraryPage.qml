pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    spacing: Theme.space16
    Component.onCompleted: Qt.callLater(browser.reset)

    ColumnLayout {
        Layout.fillWidth: true
        spacing: Theme.space4
        Text {
            text: qsTr("Thư viện")
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.pageTitle
            font.weight: Font.DemiBold
        }
        Text {
            Layout.fillWidth: true
            text: qsTr("Ảnh, video và âm thanh dùng lại trong các dự án.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            wrapMode: Text.WordWrap
        }
    }
    MediaLibraryBrowser {
        id: browser
        Layout.fillWidth: true
        Layout.fillHeight: true
        manage: true
        removalAllowed: !AppController.mediaImportBusy
    }
}
