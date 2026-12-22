pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

LazyDialogLoader {
    id: root
    property string usage: "all"
    property string actionText: qsTr("Sử dụng")
    property string pickerTitle: ""
    signal mediaChosen(string path)

    function contextKey() {
        return JSON.stringify([AppController.projectKey, AppController.selectedVideoId, AppController.selectedVideoSourceKey]);
    }

    function pick() { invoke("openFor", [root.usage, contextKey()]); }

    sourceComponent: Component {
        AppDialog {
            id: dialog
            objectName: "mediaLibraryPicker"
            property string ownerKey: ""
            property string pickerError: ""
            title: root.pickerTitle || (browser.usage === "image" ? qsTr("Chọn ảnh từ Thư viện")
                : browser.usage === "video" ? qsTr("Chọn video từ Thư viện")
                : browser.usage === "audio" ? qsTr("Chọn âm thanh từ Thư viện")
                : qsTr("Chọn từ thư viện"))
            preferredWidth: 850
            preferredHeight: 606
            maximumHeight: 700
            bodySpacing: Theme.space8

            function openFor(usage, key) {
                if (key !== root.contextKey())
                    return;
                ownerKey = key;
                pickerError = "";
                browser.usage = usage;
                browser.reset();
                open();
            }

            onClosed: root.release()

            MediaLibraryBrowser {
                id: browser
                Layout.fillWidth: true
                Layout.fillHeight: true
            }
            Text {
                Layout.fillWidth: true
                visible: dialog.pickerError.length > 0
                text: dialog.pickerError
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.label
                wrapMode: Text.WordWrap
            }
            footerActions: [
                StudioButton { text: qsTr("Hủy"); variant: "ghost"; onClicked: dialog.close() },
                StudioButton {
                    objectName: "useLibraryMedia"
                    text: root.actionText
                    variant: "primary"
                    enabled: !!browser.selected.id && !browser.library.state
                    onClicked: {
                        if (dialog.ownerKey !== root.contextKey()) {
                            dialog.close();
                            return;
                        }
                        const path = browser.library.pathFor(browser.selected.id, browser.usage);
                        if (!path) {
                            dialog.pickerError = qsTr("Tệp không còn khả dụng. Hãy chọn tệp khác.");
                            browser.library.refresh();
                            return;
                        }
                        browser.stopPreview();
                        root.mediaChosen(path);
                        dialog.close();
                    }
                }
            ]
        }
    }
}
