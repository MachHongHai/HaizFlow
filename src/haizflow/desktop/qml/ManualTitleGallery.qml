pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root

    required property var opening
    required property var basic
    required property string currentPreset
    property string category: "chapter"
    readonly property var shown: !opening.length || category === "basic" ? basic
        : opening.filter(option => (option.group || "chapter") === category)
    signal chosen(var preset)

    spacing: Theme.space8

    function focusPresetGroup() {
        const match = opening.find(option => option.key === currentPreset);
        category = match ? (match.group || "chapter") : opening.length ? "basic" : "chapter";
    }

    function openingLabel(key) {
        switch (key) {
        case "chapter_gold": return qsTr("Thẻ chương");
        case "chapter_book": return qsTr("Trang sách");
        case "chapter_filmstrip": return qsTr("Dải phim");
        case "chapter_poster": return qsTr("Áp phích");
        case "chapter_minimal": return qsTr("Khung tối giản");
        case "film_open": return qsTr("Điện ảnh");
        case "retro_ticket": return qsTr("Vé phim");
        case "chapter_bold": return qsTr("Tương phản");
        case "neon_frame": return qsTr("Viền neon");
        case "editorial": return qsTr("Tạp chí");
        case "portrait_marquee": return qsTr("Poster dọc");
        case "portrait_seal": return qsTr("Ấn chương");
        case "portrait_beam": return qsTr("Cột sáng");
        case "portrait_index": return qsTr("Thẻ lưu trữ");
        default: return "";
        }
    }

    SegmentedControl {
        objectName: "manualTitleTemplateCategory"
        visible: root.opening.length > 0
        Layout.fillWidth: true
        currentValue: root.category
        options: [{ value: "chapter", label: qsTr("Phần…") },
                  { value: "tall", label: qsTr("Dáng cao") },
                  { value: "opening", label: qsTr("Mở đầu") },
                  { value: "basic", label: qsTr("Cơ bản") }]
        onActivated: value => { root.category = value; }
    }

    GridLayout {
        Layout.fillWidth: true
        columns: 2
        rowSpacing: Theme.space8
        columnSpacing: Theme.space8
        Repeater {
            model: root.shown
            delegate: ManualTitleSwatch {
                required property var modelData
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                preset: modelData.label ? modelData : Object.assign({label: root.openingLabel(modelData.key)}, modelData)
                selected: root.currentPreset === preset.key
                onClicked: root.chosen(preset)
            }
        }
    }
}
