pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

Item {
    id: root
    readonly property alias selectionState: selection
    readonly property bool libraryBusy: !!browser.library.state || browser.library.urlImporter.busy
    onVisibleChanged: if (!visible) selection.finish()
    Keys.onDeletePressed: event => selection.handleDelete(event)

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: UiMetrics.pageMargin
        spacing: Theme.space16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Thư viện")
            BulkSelectionBar {
                id: selection
                actionsEnabled: !root.libraryBusy && browser.removalAllowed
                availableIds: browser.shown.map(item => item.id)
                removeTitle: qsTr("Xóa %1 tệp khỏi thư viện?")
                removeMessage: qsTr("Tệp gốc và các bản đã nhập vào dự án được giữ lại.")
                onActiveChanged: if (active) browser.stopPreview()
                onRemovalConfirmed: (ids, scope) => {
                    browser.stopPreview();
                    if (browser.library.removeMany(ids)) {
                        if (ids.includes(browser.selectedId))
                            browser.selectedId = "";
                        selection.finish();
                    }
                }
            }
            MediaSourceImportButton {
                objectName: "libraryPageAdd"
                text: qsTr("Thêm")
                iconName: "add"
                leadingIconWithText: true
                variant: "primary"
                includeLibrary: false
                enabled: !root.libraryBusy
                onFileRequested: browser.addFiles()
                onLinkRequested: linkLoader.invoke("openForMode", ["library"])
                onDownloadProjectRequested: downloadsLoader.invoke("openForMode", ["library"])
            }
        }

        MediaLibraryBrowser {
            id: browser
            Layout.fillWidth: true
            Layout.fillHeight: true
            manage: true
            removalAllowed: !AppController.mediaImportBusy
            bulkMode: root.selectionState
        }
    }

    LazyDialogLoader {
        id: linkLoader
        sourceComponent: Component {
            UrlImportDialog {
                library: browser.library
                onClosed: linkLoader.release()
            }
        }
    }
    LazyDialogLoader {
        id: downloadsLoader
        sourceComponent: Component {
            DownloadProjectSourceDialog {
                objectName: "downloadProjectSourceDialog"
                onClosed: downloadsLoader.release()
            }
        }
    }

    Component.onCompleted: Qt.callLater(browser.reset)
}
