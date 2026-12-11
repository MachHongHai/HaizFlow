pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: root

    property var panelIds: []
    property string activePanelId: ""
    property string collapseSide: ""
    property bool collapsed: false
    readonly property alias contentHost: panelHost

    signal panelActivated(string panelId)
    signal collapseToggled()

    color: Theme.surface
    border.width: 0

    function panelTitle(panelId) {
        const titles = {
            "tools": qsTr("Công cụ"),
            "media": qsTr("Tư liệu"),
            "properties": qsTr("Thuộc tính"),
            "tasks": qsTr("Tác vụ")
        };
        return titles[panelId] || panelId;
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 32
            visible: root.panelIds.length > 1 || !!root.collapseSide
            spacing: 0

            Repeater {
                model: root.collapsed ? [] : root.panelIds.length > 1 ? root.panelIds : []
                delegate: StudioButton {
                    required property var modelData
                    text: root.panelTitle(String(modelData))
                    variant: root.activePanelId === String(modelData) ? "secondary" : "ghost"
                    onClicked: root.panelActivated(String(modelData))
                }
            }
            Text {
                Layout.leftMargin: Theme.space12
                visible: !root.collapsed && root.panelIds.length === 1
                text: root.panelTitle(root.activePanelId)
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.label
            }
            Item { Layout.fillWidth: true }
            IconButton {
                visible: !!root.collapseSide
                controlSize: 30
                glyph: IconCatalog.glyph((root.collapseSide === "left") !== root.collapsed
                    ? "chevronLeft" : "chevronRight")
                toolTipText: root.collapsed ? qsTr("Mở bảng bên") : qsTr("Thu gọn bảng bên")
                showToolTip: true
                onClicked: root.collapseToggled()
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            visible: root.panelIds.length > 1
            color: Theme.divider
        }

        Item {
            id: panelHost
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !root.collapsed
        }
    }

}
