pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

Item {
    id: root

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: UiMetrics.pageMargin
        spacing: Theme.space16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Thư viện")
            StudioButton {
                objectName: "libraryPageAdd"
                text: qsTr("Thêm tệp")
                iconName: "add"
                leadingIconWithText: true
                variant: "primary"
                enabled: !browser.library.state
                onClicked: browser.addFiles()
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

    Component.onCompleted: Qt.callLater(browser.reset)
}
