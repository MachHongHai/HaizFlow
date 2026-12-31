pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    property var controller: AppController
    property string projectKey: ""
    property string videoId: ""
    property string originalName: ""
    title: videoId.length ? qsTr("Đổi tên video xuất") : qsTr("Đổi tên dự án")
    preferredWidth: 480

    function openForProject(key, name) {
        projectKey = key;
        videoId = "";
        openWithName(name);
    }
    function openForBatchVideo(id, name) {
        projectKey = "";
        videoId = id;
        openWithName(name);
    }
    function openWithName(name) {
        originalName = name;
        nameField.text = name;
        open();
    }
    function submit() {
        const name = nameField.text.trim();
        if (name.length > 0 && (videoId.length ? controller.renameBatchVideo(videoId, name)
                                               : controller.renameProject(projectKey, name)))
            close();
    }
    onOpened: {
        nameField.forceActiveFocus();
        nameField.selectAll();
    }
    StudioField {
        id: nameField
        objectName: "renameProjectName"
        Layout.fillWidth: true
        accessibleName: root.videoId.length ? qsTr("Tên video xuất") : qsTr("Tên dự án")
        maximumLength: 120
        Keys.onReturnPressed: root.submit()
    }
    Text {
        Layout.fillWidth: true
        text: root.videoId.length ? qsTr("Tên mới dùng cho lần xuất sau. Không đổi tên dự án, tệp gốc hay tệp đã xuất.")
            : qsTr("Chỉ đổi tên hiển thị. Thư mục, dữ liệu và liên kết của dự án được giữ nguyên.")
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.metadata
    }
    footerActions: [
        StudioButton { text: qsTr("Hủy"); variant: "ghost"; onClicked: root.close() },
        StudioButton {
            text: qsTr("Lưu tên")
            variant: "primary"
            enabled: nameField.text.trim().length > 0 && nameField.text.trim() !== root.originalName
            onClicked: root.submit()
        }
    ]
}
