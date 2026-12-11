pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Item {
    id: root

    property var tools: []
    property int currentIndex: 0
    property bool srtEnabled: false
    property bool canRemoveSrt: false
    signal toolSelected(int index)

    ListView {
        id: toolList
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: fileActions.top
        anchors.margins: Theme.space8
        clip: true
        spacing: 2
        model: root.tools

        delegate: Rectangle {
            id: row
            required property int index
            required property var modelData
            width: toolList.width
            height: 40
            readonly property int stageIndex: modelData.stageIndex !== undefined ? Number(modelData.stageIndex) : index
            enabled: modelData.enabled !== false
            color: root.currentIndex === stageIndex ? Theme.sidebarSelected
                : pointer.hovered ? Theme.surfaceMuted : "transparent"
            radius: Theme.radiusTiny
            activeFocusOnTab: true
            border.width: activeFocus ? 1 : 0
            border.color: Theme.controlFocus
            Accessible.role: Accessible.Button
            Accessible.name: String(row.modelData.label || "")
            Accessible.onPressAction: root.toolSelected(row.stageIndex)
            Keys.onReturnPressed: root.toolSelected(row.stageIndex)
            Keys.onEnterPressed: root.toolSelected(row.stageIndex)
            Keys.onSpacePressed: root.toolSelected(row.stageIndex)

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: Theme.space8
                anchors.rightMargin: Theme.space8
                spacing: Theme.space8

                Text {
                    Layout.fillWidth: true
                    text: String(row.modelData.label || "")
                    color: row.enabled ? Theme.text : Theme.textDisabled
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.control
                    elide: Text.ElideRight
                }
                Text {
                    visible: String(row.modelData.state || "") === "processing"
                        || String(row.modelData.state || "") === "error"
                    text: String(row.modelData.state || "") === "error"
                        ? qsTr("Lỗi") : qsTr("Đang chạy")
                    color: String(row.modelData.state || "") === "error"
                        ? Theme.danger : Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.metadata
                }
            }

            HoverHandler { id: pointer }
            TapHandler { onTapped: root.toolSelected(row.stageIndex) }
        }
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
    }

    StudioButton {
        id: fileActions
        objectName: "manualSrtMenuButton"
        property bool menuWasOpen: false
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: Theme.space8
        text: qsTr("Tệp phụ đề")
        iconName: "folder"
        leadingIconWithText: true
        variant: "ghost"
        flat: true
        enabled: root.srtEnabled
        onPressed: menuWasOpen = files.visible
        onClicked: {
            if (menuWasOpen || files.visible)
                files.close();
            else
                files.popup(fileActions, 0, -files.implicitHeight);
        }
        onEnabledChanged: if (!enabled) files.close()

        Rectangle {
            anchors.top: parent.top
            width: parent.width
            height: 1
            color: Theme.divider
        }
        TopBarPopupMenu {
            id: files
            menuContentWidth: 170
            AppMenuItem {
                objectName: "manualSrtImportAction"
                text: qsTr("Nhập SRT…")
                iconGlyph: IconCatalog.glyph("folder")
                leadingIconWithText: true
                onTriggered: root.toolSelected(9)
            }
            AppMenuItem {
                objectName: "manualSrtExportAction"
                text: qsTr("Xuất SRT…")
                iconGlyph: IconCatalog.glyph("download")
                leadingIconWithText: true
                onTriggered: root.toolSelected(8)
            }
            AppMenuItem {
                objectName: "manualSrtRemoveAction"
                text: qsTr("Xóa SRT")
                enabled: root.canRemoveSrt
                iconGlyph: IconCatalog.glyph("delete")
                leadingIconWithText: true
                onTriggered: root.toolSelected(10)
            }
        }
    }
}
