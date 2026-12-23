pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root

    required property var opening
    required property var basic
    required property string currentPreset
    property bool showBasic: false
    signal chosen(var preset)

    spacing: Theme.space8

    function openingLabel(key) {
        switch (key) {
        case "chapter_gold": return qsTr("Thẻ chương");
        case "film_open": return qsTr("Điện ảnh");
        case "retro_ticket": return qsTr("Vé phim");
        case "chapter_bold": return qsTr("Tương phản");
        case "neon_frame": return qsTr("Viền neon");
        case "editorial": return qsTr("Tạp chí");
        default: return "";
        }
    }

    SettingLabel { text: qsTr("Mẫu mở đầu"); visible: root.opening.length > 0 }

    GridLayout {
        visible: root.opening.length > 0
        Layout.fillWidth: true
        columns: 2
        rowSpacing: Theme.space8
        columnSpacing: Theme.space8
        Repeater {
            model: root.opening
            delegate: ManualTitleSwatch {
                required property var modelData
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                preset: Object.assign({label: root.openingLabel(modelData.key)}, modelData)
                selected: root.currentPreset === preset.key
                onClicked: root.chosen(preset)
            }
        }
    }

    StudioButton {
        visible: root.opening.length > 0
        Layout.fillWidth: true
        variant: "ghost"
        flat: true
        text: qsTr("Mẫu cơ bản")
        iconName: root.showBasic ? "chevronUp" : "chevronDown"
        leadingIconWithText: true
        onClicked: root.showBasic = !root.showBasic
    }

    GridLayout {
        id: basicGrid
        Layout.fillWidth: true
        visible: root.showBasic || !root.opening.length
        columns: 2
        rowSpacing: Theme.space4
        columnSpacing: Theme.space4
        Repeater {
            model: basicGrid.visible ? root.basic : []
            delegate: ManualTitleSwatch {
                required property var modelData
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                preset: modelData
                selected: root.currentPreset === preset.key
                onClicked: root.chosen(preset)
            }
        }
    }
}
