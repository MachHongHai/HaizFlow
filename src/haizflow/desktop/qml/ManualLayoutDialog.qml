pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    property var controller: AppController
    property var owner: ({})
    property var layouts: []
    property string statusMessage: ""
    signal applied()

    objectName: "manualLayoutDialog"
    title: qsTr("Bố cục video")
    preferredWidth: 470

    function openFor(sourceKey) {
        const data = controller.manualTitleSettings("");
        if (!data.videoId || data.sourceKey !== sourceKey)
            return;
        owner = data;
        reload("");
        layoutName.text = "";
        statusMessage = "";
        open();
    }

    function reload(selectedId) {
        layouts = controller.manualLayouts();
        picker.currentIndex = Math.max(0, layouts.findIndex(item => item.id === selectedId));
    }

    FormSection {
        title: qsTr("Bố cục đã lưu")
        Layout.fillWidth: true
        Text {
            visible: root.layouts.length === 0
            Layout.fillWidth: true
            text: qsTr("Chưa có bố cục đã lưu.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
        }
        RowLayout {
            visible: root.layouts.length > 0
            Layout.fillWidth: true
            spacing: Theme.space8
            StudioComboBox {
                id: picker
                objectName: "manualLayoutPicker"
                Layout.fillWidth: true
                Accessible.name: qsTr("Bố cục đã lưu")
                textRole: "name"
                valueRole: "id"
                model: root.layouts
            }
            StudioIconButton {
                iconName: "delete"
                toolTipText: qsTr("Xóa bố cục đã lưu")
                showToolTip: true
                enabled: !!picker.currentValue
                onClicked: {
                    confirmDelete.layoutId = String(picker.currentValue);
                    confirmDelete.open();
                }
            }
        }
    }
    FormSection {
        title: qsTr("Lưu bố cục hiện tại")
        Layout.fillWidth: true
        Text {
            Layout.fillWidth: true
            text: qsTr("Lưu khung hình, kiểu phụ đề và các lớp chữ để dùng cho video khác.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            wrapMode: Text.WordWrap
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8
            AppTextField {
                id: layoutName
                objectName: "manualLayoutName"
                Layout.fillWidth: true
                maximumLength: 48
                placeholderText: qsTr("Tên bố cục")
            }
            StudioButton {
                text: qsTr("Lưu")
                variant: "secondary"
                enabled: layoutName.text.trim().length > 0
                onClicked: {
                    const id = root.controller.saveManualLayout(root.owner.videoId, root.owner.sourceKey, layoutName.text);
                    if (id) {
                        root.reload(id);
                        layoutName.clear();
                        root.statusMessage = qsTr("Đã lưu bố cục.");
                    } else {
                        root.statusMessage = qsTr("Không lưu được. Thử một tên khác hoặc kiểm tra video.");
                    }
                }
            }
        }
        Text {
            Layout.fillWidth: true
            visible: text.length > 0
            text: root.statusMessage
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            wrapMode: Text.WordWrap
        }
    }
    AppDialog {
        id: confirmDelete
        property string layoutId: ""
        title: qsTr("Xóa bố cục đã lưu?")
        preferredWidth: 370
        Text {
            Layout.fillWidth: true
            text: qsTr("Các dự án đã áp dụng bố cục này sẽ không thay đổi.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            wrapMode: Text.WordWrap
        }
        footerActions: [
            StudioButton { text: qsTr("Hủy"); variant: "ghost"; onClicked: confirmDelete.close() },
            StudioButton {
                text: qsTr("Xóa")
                variant: "danger"
                onClicked: {
                    if (root.controller.deleteManualLayout(confirmDelete.layoutId))
                        root.reload("");
                    else
                        root.statusMessage = qsTr("Không xóa được bố cục.");
                    confirmDelete.close();
                }
            }
        ]
    }
    footerActions: [
        StudioButton { text: qsTr("Đóng"); variant: "ghost"; onClicked: root.close() },
        StudioButton {
            objectName: "applyManualLayoutButton"
            text: qsTr("Áp dụng")
            variant: "primary"
            enabled: !!picker.currentValue
            onClicked: {
                if (root.controller.applyManualLayout(root.owner.videoId, root.owner.sourceKey, picker.currentValue)) {
                    root.applied();
                    root.close();
                } else {
                    root.statusMessage = qsTr("Không áp dụng được bố cục cho video này.");
                }
            }
        }
    ]
}
