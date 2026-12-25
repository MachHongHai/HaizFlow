pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."
import "EditorTimecode.js" as Timecode
import "OcrLayerLabels.js" as OcrLabels

ColumnLayout {
    property var inspector
    property var controller: AppController
    id: imagePane
    spacing: Theme.space12
    readonly property var selectedLayer: inspector.selectedOcrLayer || ({})
    readonly property string clipId: String(selectedLayer.clip_id || "ocr-source-region")
    readonly property bool primary: Boolean(selectedLayer.primary) || clipId === "ocr-source-region"
    readonly property string appliedTreatment: primary
        ? (!controller.removeOriginalSubtitles ? "keep" : controller.originalSubtitleRemovalMode)
        : String(selectedLayer.mode || "blur")
    readonly property string draftTreatment: String(inspector.ocrModeDrafts[clipId] || appliedTreatment)
    readonly property bool editable: inspector.editable && !inspector.taskQueued
    readonly property bool hasDraft: inspector.ocrRegionDraft !== null || draftTreatment !== appliedTreatment
    readonly property int blurStrength: Number(selectedLayer.blur_strength ?? 100)
    readonly property string owner: inspector.ocrOwner
    readonly property bool canAdjustBlur: editable && !selectedLayer.locked
        && selectedLayer.visible !== false && !selectedLayer.pending && !!selectedLayer.clip_id

    function applyTreatment() {
        if (selectedLayer.locked)
            return false;
        // Committing a region emits model notifications synchronously. Capture
        // the complete draft before those bindings can refresh.
        const region = inspector.ocrRegionDraft || selectedLayer.region;
        const treatment = draftTreatment;
        return primary ? imagePane.controller.setManualSubtitleTreatment(treatment, region || ({}))
            : inspector.ocrPointDraftTime >= 0
                ? imagePane.controller.updateOcrLayer(clipId, region || ({}), treatment, inspector.ocrPointDraftTime)
            : imagePane.controller.updateOcrLayer(clipId, region || ({}), treatment);
    }
    ColumnLayout {
        Layout.fillWidth: true
        spacing: Theme.space8

        SettingLabel { text: qsTr("Các vùng che") }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8
            OcrLayerList {
                Layout.fillWidth: true
                layers: imagePane.inspector.ocrLayers
                selectedId: imagePane.clipId
                selectedTreatment: imagePane.draftTreatment
                editable: imagePane.editable
                onLayerSelected: id => imagePane.inspector.ocrLayerSelected(id)
            }
            StudioIconButton {
                id: addLayer
                objectName: "addOcrLayerButton"
                iconName: "add"
                toolTipText: qsTr("Thêm vùng phụ đề")
                showToolTip: true
                enabled: imagePane.editable && imagePane.inspector.maskLayerEnabled
                property bool menuWasOpen: false
                onPressed: menuWasOpen = maskMenu.visible
                onClicked: {
                    if (menuWasOpen || maskMenu.visible)
                        maskMenu.close();
                    else
                        maskMenu.popup(addLayer, 0, height);
                }
                ManualMaskMenu {
                    id: maskMenu
                    onMaskRequested: mode => imagePane.inspector.maskLayerRequested(mode)
                }
            }
        }
        Text {
            Layout.fillWidth: true
            visible: Number(imagePane.selectedLayer.duration_ms || 0) > 0
            text: qsTr("%1 – %2").arg(Timecode.label(Number(imagePane.selectedLayer.start_ms || 0)))
                .arg(Timecode.label(Number(imagePane.selectedLayer.start_ms || 0) + Number(imagePane.selectedLayer.duration_ms || 0)))
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: Theme.space8
        SettingLabel { text: qsTr("Cách xử lý") }
        SegmentedControl {
            objectName: "ocrTreatmentSelector"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            enabled: imagePane.editable && !imagePane.selectedLayer.locked
            options: (imagePane.primary ? [{label: OcrLabels.treatment("keep"), value: "keep"}] : []).concat([
                {label: OcrLabels.treatment("blur"), value: "blur"},
                {label: OcrLabels.treatment("patch"), value: "patch"}
            ])
            currentValue: imagePane.draftTreatment
            onActivated: mode => imagePane.inspector.ocrModeDraftRequested(imagePane.clipId, mode)
        }
        RowLayout {
            visible: blurStrengthSlider.visible
            Layout.fillWidth: true
            SettingLabel { text: qsTr("Độ mờ"); Layout.fillWidth: true }
            Text {
                text: qsTr("%1%").arg(blurStrengthSlider.pressed ? blurStrengthSlider.adjustedStrength : imagePane.blurStrength)
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.metadata
            }
        }
        AppSlider {
            id: blurStrengthSlider
            objectName: "ocrBlurStrengthSlider"
            Layout.fillWidth: true
            visible: imagePane.draftTreatment === "blur" && imagePane.appliedTreatment === "blur"
                && !imagePane.selectedLayer.pending && Number((imagePane.selectedLayer.region || {}).width_percent || 0) > 0
            enabled: imagePane.canAdjustBlur
            from: 10
            to: 200
            stepSize: 1
            live: false
            value: imagePane.blurStrength
            Accessible.name: qsTr("Độ mờ")
            readonly property int adjustedStrength: Math.round(valueAt(position))
            property string gestureOwner: ""
            property string gestureClip: ""

            onMoved: {
                if (!visible || !enabled)
                    return;
                if (!pressed)
                    imagePane.inspector.ocrBlurCommitted(imagePane.clipId, adjustedStrength);
                else if (gestureOwner === imagePane.owner && gestureClip === imagePane.clipId)
                    imagePane.inspector.ocrBlurPreviewed(gestureClip, adjustedStrength);
            }
            onPressedChanged: {
                if (pressed) {
                    gestureOwner = imagePane.owner;
                    gestureClip = imagePane.clipId;
                } else if (gestureOwner === imagePane.owner && gestureClip === imagePane.clipId) {
                    if (visible && enabled && adjustedStrength !== imagePane.blurStrength)
                        imagePane.inspector.ocrBlurCommitted(gestureClip, adjustedStrength);
                    imagePane.inspector.ocrBlurPreviewed(gestureClip, 0);
                }
            }
        }
        Text {
            objectName: "ocrTreatmentHint"
            Layout.fillWidth: true
            visible: !blurStrengthSlider.visible
            text: imagePane.inspector.ocrPointDraftTime >= 0
                ? qsTr("Bấm Áp dụng để lưu điểm tại %1.").arg(Timecode.label(imagePane.inspector.ocrPointDraftTime))
                : (imagePane.selectedLayer.motion_points || []).length && imagePane.draftTreatment === imagePane.appliedTreatment
                ? qsTr("Tua tới mốc khác rồi kéo hoặc đổi cỡ khung để tạo chuyển động.")
                : imagePane.selectedLayer.live_blur && imagePane.draftTreatment === "blur"
                ? imagePane.selectedLayer.baked_in_preview
                    ? qsTr("Tự lưu khi thả. Xem trước sẽ cập nhật cùng lớp che phía trên.")
                    : qsTr("Kéo hoặc đổi cỡ khung. Tự lưu khi thả.")
                : imagePane.selectedLayer.pending
                ? qsTr("Kéo khung đến vùng cần che, rồi bấm Áp dụng.")
                : imagePane.draftTreatment === "patch" ? qsTr("Lấp vùng che bằng nền lân cận.")
                : imagePane.draftTreatment === "blur" ? qsTr("Làm mờ hình bên trong khung.")
                : qsTr("Giữ phụ đề gốc trong vùng nhận diện.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            wrapMode: Text.WordWrap
        }
    }

    Flow {
        Layout.fillWidth: true
        spacing: Theme.space8
        StudioButton {
            objectName: "ocrCompareButton"
            visible: imagePane.inspector.ocrComparisonEnabled
            text: imagePane.inspector.ocrComparing ? qsTr("Đóng so sánh") : qsTr("So sánh trước / sau")
            variant: "secondary"
            onClicked: imagePane.inspector.ocrCompareRequested()
        }
        StudioButton {
            visible: imagePane.primary && Number((imagePane.controller.reviewPreviewMedia.detectedOcrRegion || {}).width_percent || 0) > 0
            text: qsTr("Khôi phục vùng nhận diện")
            variant: "secondary"
            enabled: imagePane.editable
            onClicked: imagePane.inspector.restoreDetectedOcrRegion()
        }
        StudioButton {
            visible: imagePane.hasDraft
            text: qsTr("Bỏ thay đổi")
            variant: "ghost"
            enabled: imagePane.editable
            onClicked: imagePane.inspector.ocrRegionDiscardRequested()
        }
    }
}
