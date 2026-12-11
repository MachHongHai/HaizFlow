pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    property string sourceName: ""
    property bool hasSource: false
    property bool libraryEnabled: false
    property var media: []
    property string selectedId: ""
    property string missingId: ""
    property bool relinkEnabled: false
    signal sourceRequested()
    signal clipRequested(string id)
    signal libraryRequested(string kind)
    signal relinkRequested(string id)

    objectName: "manualProjectMediaPanel"
    spacing: Theme.space8

    StudioButton {
        id: libraryButton
        Layout.fillWidth: true
        Layout.margins: Theme.space8
        iconName: "folder"
        text: qsTr("Mở Thư viện")
        leadingIconWithText: true
        enabled: root.libraryEnabled
        onClicked: libraryMenu.visible ? libraryMenu.close() : libraryMenu.popup(libraryButton, 0, height)
        TopBarPopupMenu {
            id: libraryMenu
            menuContentWidth: 172
            AppMenuItem {
                text: qsTr("Thêm ảnh")
                onTriggered: root.libraryRequested("image")
            }
            AppMenuItem {
                text: qsTr("Thêm video chèn")
                onTriggered: root.libraryRequested("video")
            }
            AppMenuItem {
                text: qsTr("Thêm âm thanh")
                onTriggered: root.libraryRequested("audio")
            }
        }
    }
    Text {
        Layout.leftMargin: Theme.space12
        Layout.fillWidth: true
        text: qsTr("Trong dự án")
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
    }
    StudioButton {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space8
        Layout.rightMargin: Theme.space8
        text: root.hasSource ? root.sourceName || qsTr("Video nguồn") : qsTr("Chọn video nguồn")
        toolTipText: text
        showToolTip: true
        iconName: "video"
        leadingIconWithText: true
        variant: "ghost"
        onClicked: root.sourceRequested()
    }
    ListView {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.leftMargin: Theme.space8
        Layout.rightMargin: Theme.space8
        clip: true
        model: root.media
        reuseItems: true
        delegate: StudioButton {
            required property var modelData
            width: ListView.view.width
            text: String(modelData.name || "")
            toolTipText: text
            showToolTip: true
            iconName: modelData.kind === "audio" ? "audio" : modelData.kind === "video" ? "video" : "image"
            leadingIconWithText: true
            variant: root.selectedId === modelData.clip_id ? "secondary" : "ghost"
            onClicked: root.clipRequested(String(modelData.clip_id))
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: Theme.space8
        visible: !!root.missingId
        spacing: Theme.space4
        Text {
            Layout.fillWidth: true
            text: qsTr("Không tìm thấy tệp của đoạn đã chọn.")
            wrapMode: Text.WordWrap
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            color: Theme.textMuted
        }
        StudioButton {
            Layout.fillWidth: true
            iconName: "folder"
            leadingIconWithText: true
            text: qsTr("Tìm lại tệp…")
            enabled: root.relinkEnabled
            onClicked: root.relinkRequested(root.missingId)
        }
    }
}
