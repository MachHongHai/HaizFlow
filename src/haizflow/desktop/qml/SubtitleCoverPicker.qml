pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root

    required property string currentMode
    property bool showKeep: true
    property bool compact: false
    property bool neutralSelection: false
    property bool showSampleCaption: true
    property string itemPrefix: "autoCover"
    signal modeSelected(string mode)
    spacing: Theme.space8

    Text {
        Layout.fillWidth: true
        visible: root.showSampleCaption
        text: qsTr("Cùng một khung hình mẫu")
        font.pixelSize: Theme.caption
        color: Theme.textMuted
        wrapMode: Text.Wrap
    }

    GridLayout {
        Layout.fillWidth: true
        columns: root.width >= (root.showKeep ? (root.compact ? 240 : 310) : 168) ? (root.showKeep ? 3 : 2) : 1
        columnSpacing: Theme.space8
        rowSpacing: Theme.space8

        Repeater {
            model: (root.showKeep ? [
                { mode: "keep", label: qsTr("Giữ nguyên"), detail: qsTr("Giữ chữ gốc") }
            ] : []).concat([
                { mode: "blur", label: qsTr("Làm mờ"), detail: qsTr("Làm nhòe chữ") },
                { mode: "patch", label: qsTr("Vá nền"), detail: qsTr("Lấy nền gần đó") }
            ])

            Button {
                id: choice

                required property var modelData
                objectName: root.itemPrefix + "Mode_" + modelData.mode
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.compact ? 76 : 100
                padding: root.compact ? Theme.space4 : Theme.space8
                focusPolicy: Qt.TabFocus
                checked: root.currentMode === modelData.mode
                Accessible.role: Accessible.RadioButton
                Accessible.name: modelData.label
                Accessible.description: modelData.detail
                Accessible.checkable: true
                Accessible.checked: checked
                onClicked: root.modeSelected(modelData.mode)

                background: Rectangle {
                    color: choice.checked ? (root.neutralSelection ? Theme.surfaceStrong : Theme.interactiveMuted)
                        : choice.hovered ? Theme.surfaceMuted : Theme.surfaceElevated
                    border.color: choice.visualFocus || (choice.checked && !root.neutralSelection) ? Theme.controlFocus : Theme.outline
                    border.width: choice.visualFocus ? 2 : 1
                    radius: Theme.radiusSmall
                }

                contentItem: ColumnLayout {
                    spacing: Theme.space4
                    Image {
                        objectName: root.itemPrefix + "Still_" + choice.modelData.mode
                        readonly property bool loaded: status === Image.Ready
                        Layout.fillWidth: true
                        Layout.preferredHeight: root.compact ? 45 : 66
                        source: "illustrations/auto-cover-" + choice.modelData.mode + ".jpg"
                        sourceSize: Qt.size(432, 250)
                        fillMode: Image.PreserveAspectFit
                        opacity: loaded ? 1 : 0
                        Accessible.ignored: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space4
                        Text {
                            Layout.fillWidth: true
                            text: choice.modelData.label
                            font.pixelSize: Theme.label
                            font.weight: Font.DemiBold
                            color: Theme.text
                            wrapMode: Text.Wrap
                        }
                        AppIcon {
                            visible: choice.checked
                            Layout.preferredWidth: 12
                            Layout.preferredHeight: 12
                            glyph: "\uE73E"
                            iconSize: 12
                            iconColor: root.neutralSelection ? Theme.text : Theme.interactive
                            Accessible.ignored: true
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: !root.compact
                        text: choice.modelData.detail
                        font.pixelSize: Theme.caption
                        color: Theme.textMuted
                        wrapMode: Text.Wrap
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }
    }

    Text {
        Layout.fillWidth: true
        visible: !root.compact && root.currentMode === "patch"
        text: qsTr("Vá nền có thể để lại vệt nếu nền nhiều chi tiết hoặc chuyển động.")
        font.pixelSize: Theme.caption
        color: Theme.textMuted
        wrapMode: Text.Wrap
    }
}
