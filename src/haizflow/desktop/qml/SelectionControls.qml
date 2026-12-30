pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

RowLayout {
    id: root
    property string countText
    property bool selectEnabled: true
    property bool allSelected: false
    property string selectText: allSelected ? qsTr("Bỏ chọn tất cả") : qsTr("Chọn tất cả")
    property string selectObjectName: ""
    default property alias actions: actionGroup.data
    signal selectRequested

    spacing: Theme.space8

    Text {
        text: root.countText
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
        textFormat: Text.PlainText
    }
    StudioButton {
        id: selectButton
        objectName: root.selectObjectName
        text: root.selectText
        variant: "ghost"
        flat: true
        enabled: root.selectEnabled
        onClicked: {
            selectButton.forceActiveFocus();
            root.selectRequested();
        }
    }
    Item { Layout.fillWidth: true }
    RowLayout {
        id: actionGroup
        spacing: Theme.space8
    }
}
