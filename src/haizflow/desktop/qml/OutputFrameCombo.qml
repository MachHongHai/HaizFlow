pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

StudioComboBox {
    id: root
    objectName: "outputFrameCombo"
    property string outputFormat: "keep_ratio"
    property bool showExamples: true
    signal edited(string value)
    readonly property var options: [
        { "label": qsTr("Tỷ lệ gốc"), "value": "keep_ratio", "detail": qsTr("Giữ nguyên khung hình") },
        { "label": qsTr("9:16 Nền mờ"), "value": "blur_background_9_16", "detail": qsTr("Giữ trọn hình, lấp nền bằng ảnh mờ") },
        { "label": qsTr("9:16 Đầy khung"), "value": "tiktok_9_16_crop", "detail": qsTr("Lấp đầy khung, có thể cắt mép") }
    ]
    model: root.options
    textRole: "label"
    valueRole: "value"
    currentIndex: Math.max(0, root.options.findIndex(option => option.value === root.outputFormat))
    implicitWidth: Math.max(originalLabelMetrics.advanceWidth, blurLabelMetrics.advanceWidth,
        fillLabelMetrics.advanceWidth) + leftPadding + rightPadding
    Accessible.name: qsTr("Khung hình đầu ra: %1").arg(displayText)
    onActivated: root.edited(currentValue)
    popup.objectName: "outputFramePopup"
    popup.width: Math.max(root.width, root.showExamples ? 308 : 220)
    popupHeader: root.showExamples ? exampleHeader : null

    Component {
        id: exampleHeader

        Text {
            width: Math.max(0, root.popup.availableWidth)
            text: qsTr("Minh họa từ video ngang")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            leftPadding: Theme.space8
            topPadding: Theme.space4
            bottomPadding: Theme.space8
            elide: Text.ElideRight
        }
    }

    delegate: ItemDelegate {
        id: option
        required property int index
        required property var modelData

        width: root.popup.availableWidth
        height: root.showExamples ? 80 : 40
        padding: Theme.space8
        highlighted: root.highlightedIndex === index
        Accessible.name: modelData.label
        Accessible.description: root.showExamples ? modelData.detail : ""

        background: Rectangle {
            radius: Theme.radiusSmall
            color: option.highlighted ? Theme.interactiveMuted : option.hovered ? Theme.surfaceMuted : "transparent"
        }
        contentItem: RowLayout {
            spacing: Theme.space12

            Rectangle {
                visible: root.showExamples
                Layout.preferredWidth: 94
                Layout.fillHeight: true
                radius: Theme.radiusSmall
                color: Theme.video

                Image {
                    objectName: "outputFrameStill_" + option.modelData.value
                    readonly property bool loaded: status === Image.Ready
                    anchors.fill: parent
                    anchors.margins: 3
                    source: root.showExamples && root.popup.visible
                        ? "illustrations/output-frame-" + option.modelData.value + ".jpg" : ""
                    sourceSize: Qt.size(216, 216)
                    fillMode: Image.PreserveAspectFit
                    opacity: loaded ? 1 : 0
                    Accessible.ignored: true
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.space4
                Text {
                    Layout.fillWidth: true
                    text: option.modelData.label
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.control
                    font.weight: option.index === root.currentIndex ? Font.DemiBold : Font.Normal
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                }
                Text {
                    Layout.fillWidth: true
                    visible: root.showExamples
                    text: option.modelData.detail
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.metadata
                    textFormat: Text.PlainText
                    wrapMode: Text.WordWrap
                }
            }
            AppIcon {
                Layout.preferredWidth: Theme.iconSmall
                Layout.preferredHeight: Theme.iconSmall
                glyph: option.index === root.currentIndex ? "\uE73E" : ""
                iconColor: Theme.interactive
                iconSize: Theme.iconSmall
                Accessible.ignored: true
            }
        }
    }

    TextMetrics {
        id: originalLabelMetrics
        font: root.font
        text: root.options[0].label
    }
    TextMetrics {
        id: blurLabelMetrics
        font: root.font
        text: root.options[1].label
    }
    TextMetrics {
        id: fillLabelMetrics
        font: root.font
        text: root.options[2].label
    }
}
