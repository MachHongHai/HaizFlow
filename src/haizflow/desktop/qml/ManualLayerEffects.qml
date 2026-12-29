pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    property string entrance: "none"
    property string exit: "none"
    property int entranceMs: 600
    property int exitMs: 600
    property bool draftPreview: false
    property bool previewEnabled: false
    property bool expanded: false
    readonly property bool hasEffects: entrance !== "none" || exit !== "none"
    signal edited(var patch)
    signal previewRequested(bool ending)

    spacing: Theme.space4

    function choices(ending) {
        return [
            {text: qsTr("Không có"), value: "none"},
            {text: ending ? qsTr("Mờ dần") : qsTr("Hiện dần"), value: "fade"},
            {text: qsTr("Nâng nhẹ"), value: "rise"},
            {text: ending ? qsTr("Trượt sang phải") : qsTr("Trượt từ trái"), value: "drift"},
            {text: qsTr("Hạ nhẹ"), value: "fall"},
            {text: ending ? qsTr("Trượt sang trái") : qsTr("Trượt từ phải"), value: "drift_right"},
            {text: ending ? qsTr("Chéo lên phải") : qsTr("Chéo từ dưới trái"), value: "diagonal"},
            {text: ending ? qsTr("Chéo lên trái") : qsTr("Chéo từ dưới phải"), value: "diagonal_right"}
        ];
    }

    component EffectRow: RowLayout {
        id: row
        required property bool ending
        readonly property string label: ending ? qsTr("Kết thúc") : qsTr("Xuất hiện")
        readonly property string selected: ending ? root.exit : root.entrance
        Layout.fillWidth: true
        spacing: Theme.space8
        SettingLabel {
            Layout.preferredWidth: 72
            text: row.label
        }
        AppComboBox {
            objectName: (root.draftPreview ? "manualTitle" : "manualVisual") + (row.ending ? "Exit" : "Entrance")
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            model: root.choices(row.ending)
            textRole: "text"
            valueRole: "value"
            currentIndex: Math.max(0, model.findIndex(option => option.value === row.selected))
            Accessible.name: row.ending ? qsTr("Hiệu ứng kết thúc") : qsTr("Hiệu ứng xuất hiện")
            onActivated: index => root.edited(row.ending ? {exit: model[index].value} : {entrance: model[index].value})
        }
        StudioIconButton {
            objectName: row.ending ? "manualTitlePlayExit" : "manualTitlePlayEntrance"
            visible: root.draftPreview
            enabled: root.previewEnabled && row.selected !== "none"
            iconName: "play"
            controlSize: 28
            toolTipText: qsTr("Xem thử hiệu ứng") + " · " + row.label
            showToolTip: true
            onClicked: root.previewRequested(row.ending)
        }
    }

    EffectRow { ending: false }
    EffectRow { ending: true }

    StudioButton {
        visible: root.hasEffects
        variant: "ghost"
        text: root.expanded ? qsTr("Ẩn thời lượng") : qsTr("Thời lượng (ms)")
        onClicked: root.expanded = !root.expanded
    }
    RowLayout {
        Layout.fillWidth: true
        visible: root.hasEffects && root.expanded
        InspectorValueField {
            objectName: root.draftPreview ? "manualTitleEntranceDuration" : "manualVisualEntranceDuration"
            visible: root.entrance !== "none"
            Layout.fillWidth: true
            label: qsTr("Xuất hiện (ms)")
            from: 150; to: 1500; stepSize: 50
            value: root.entranceMs
            onValueModified: value => root.edited({entrance_ms: value})
        }
        InspectorValueField {
            objectName: root.draftPreview ? "manualTitleExitDuration" : "manualVisualExitDuration"
            visible: root.exit !== "none"
            Layout.fillWidth: true
            label: qsTr("Kết thúc (ms)")
            from: 150; to: 1500; stepSize: 50
            value: root.exitMs
            onValueModified: value => root.edited({exit_ms: value})
        }
    }
}
