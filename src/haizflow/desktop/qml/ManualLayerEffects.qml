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
    readonly property var entranceChoices: choices(false)
    readonly property var exitChoices: choices(true)
    signal edited(var patch)
    signal previewRequested(bool ending)

    spacing: Theme.space4

    function choices(ending) {
        const basic = qsTr("Nhẹ");
        const sweep = qsTr("Lướt");
        const zoom = qsTr("Thu phóng");
        const rotate = qsTr("Xoay & phối hợp");
        function option(value, text, category) { return {text, value, category}; }
        return [
            {text: qsTr("Không có"), value: "none"},
            option("fade", ending ? qsTr("Mờ dần") : qsTr("Hiện dần"), basic),
            option("rise", qsTr("Nâng nhẹ"), basic),
            option("drift", ending ? qsTr("Trượt sang phải") : qsTr("Trượt từ trái"), basic),
            option("fall", qsTr("Hạ nhẹ"), basic),
            option("drift_right", ending ? qsTr("Trượt sang trái") : qsTr("Trượt từ phải"), basic),
            option("diagonal", ending ? qsTr("Chéo lên phải") : qsTr("Chéo từ dưới trái"), basic),
            option("diagonal_right", ending ? qsTr("Chéo lên trái") : qsTr("Chéo từ dưới phải"), basic),
            option("sweep_left", ending ? qsTr("Lướt sang phải") : qsTr("Lướt từ trái"), sweep),
            option("sweep_right", ending ? qsTr("Lướt sang trái") : qsTr("Lướt từ phải"), sweep),
            option("sweep_up", qsTr("Lướt lên"), sweep),
            option("sweep_down", qsTr("Lướt xuống"), sweep),
            option("zoom_in", ending ? qsTr("Thu nhỏ dần") : qsTr("Phóng lớn dần"), zoom),
            option("zoom_out", ending ? qsTr("Phóng ra") : qsTr("Thu về"), zoom),
            option("pop", ending ? qsTr("Nhún rồi thu") : qsTr("Bật nhẹ"), zoom),
            option("tilt_left", ending ? qsTr("Nghiêng phải") : qsTr("Từ nghiêng trái"), rotate),
            option("tilt_right", ending ? qsTr("Nghiêng trái") : qsTr("Từ nghiêng phải"), rotate),
            option("cinematic", qsTr("Lướt điện ảnh"), rotate)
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
            model: row.ending ? root.exitChoices : root.entranceChoices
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
