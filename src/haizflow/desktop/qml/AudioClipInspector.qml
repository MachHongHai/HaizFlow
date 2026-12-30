pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Flickable {
    id: root

    property var clipData: ({})
    property bool timingEditable: true
    readonly property string clipId: String(clipData.clip_id || "")

    contentWidth: width
    contentHeight: content.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    ColumnLayout {
        id: content
        width: root.width
        spacing: Theme.space8

        Text {
            Layout.fillWidth: true
            text: qsTr("Giọng đọc")
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.section
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        InspectorClipSummary {
            Layout.fillWidth: true
            clipData: root.clipData
        }

        InspectorSection {
            title: qsTr("Thời gian")
            PropertyRow {
                label: qsTr("Theo phụ đề")
                AppSwitch {
                    enabled: root.timingEditable
                    checked: !Boolean((root.clipData.metadata || {}).voice_timing_detached)
                    onToggled: AppController.updateClipProperties(root.clipId, {"follow_subtitle_timing": checked})
                }
            }
            PropertyRow {
                label: qsTr("Thời lượng")
                NumericField {
                    enabled: root.timingEditable
                    from: 120
                    to: Math.max(120, AppController.manualEditorDocumentModel.durationMs - Number(root.clipData.start_ms || 0))
                    value: Math.round(Number(root.clipData.duration_ms || 0))
                    suffix: " ms"
                    onValueModified: AppController.trimClip(root.clipId, "right", Number(root.clipData.start_ms || 0) + value)
                }
            }
            Text {
                Layout.fillWidth: true
                text: qsTr("Kéo mép đoạn giọng để đổi tốc độ mà không đổi phụ đề.")
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.label
                wrapMode: Text.WordWrap
            }
        }

        InspectorSection {
            title: qsTr("Âm lượng")
            PropertyRow {
                label: qsTr("Fade in")
                NumericField {
                    from: 0; to: Math.max(0, Number(root.clipData.duration_ms || 0))
                    value: Math.round(Number(root.clipData.fade_in_ms || 0)); suffix: " ms"
                    onValueModified: AppController.updateClipProperties(root.clipId, {"fade_in_ms": value})
                }
            }
            PropertyRow {
                label: qsTr("Fade out")
                NumericField {
                    from: 0; to: Math.max(0, Number(root.clipData.duration_ms || 0))
                    value: Math.round(Number(root.clipData.fade_out_ms || 0)); suffix: " ms"
                    onValueModified: AppController.updateClipProperties(root.clipId, {"fade_out_ms": value})
                }
            }
            PropertyRow {
                label: qsTr("Tắt tiếng")
                AppSwitch {
                    checked: Boolean(root.clipData.muted)
                    onToggled: AppController.updateClipProperties(root.clipId, {"muted": checked})
                }
            }
        }
    }

    ScrollBar.vertical: ScrollBar {}
}
