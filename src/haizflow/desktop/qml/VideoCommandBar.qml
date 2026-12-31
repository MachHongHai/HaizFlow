import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: root
    objectName: "autoCommandBar"

    signal requestReviewTranslation()
    signal requestViewResult()

    readonly property bool hasOutput: AppController.hasSelectedOutput && !!AppController.selectedOutputSource
    readonly property bool selectedProcessing: AppController.isSelectedVideoProcessing
    readonly property bool selectedQueued: AppController.isSelectedVideoQueued
    readonly property bool selectedActive: root.selectedProcessing || root.selectedQueued
    readonly property bool pausePending: AppController.selectedStatus === "paused" && root.selectedQueued
    readonly property bool selectedExportActive: AppController.selectedVideoExportActive
    readonly property bool canProcess: AppController.hasSelectedVideo && String(AppController.videoPath || "").length > 0 && !root.selectedActive
        && !root.selectedExportActive
    readonly property bool preparingMusic: AppController.hasSelectedVideo
        && String(AppController.backgroundMusicExtractionVideoId || "") === AppController.selectedVideoId
    readonly property bool canReview: !root.selectedActive && !root.selectedExportActive
        && AppController.selectedStatus === "awaiting_review"
    readonly property bool canResume: !root.selectedActive && !root.selectedExportActive
        && AppController.selectedStatus === "paused"
    readonly property bool canViewResult: !root.selectedActive && !root.selectedExportActive
        && AppController.selectedStatus === "done" && root.hasOutput
    readonly property bool showRerun: root.canReview || root.canResume || root.canViewResult
    readonly property bool canStart: root.canProcess && !root.showRerun
    readonly property bool needsBatchUpdate: AppController.selectedBatchRunKind === "update"
    readonly property string headline: root.preparingMusic
        ? qsTr("Đang lấy âm thanh từ video…")
        : AppController.selectedStatus === "failed"
        ? AppController.selectedFailureTitle
        : AppController.selectedStatus === "cancelled"
            ? qsTr("Đã dừng")
            : AppController.selectedStatus === "done" && root.hasOutput
                ? qsTr("Video đã xuất")
                : AppController.selectedStatus === "awaiting_review"
                    ? qsTr("Cần duyệt phụ đề")
                    : root.pausePending
                        ? qsTr("Đang tạm dừng…")
                    : AppController.selectedStatus === "paused"
                        ? qsTr("Đã tạm dừng")
                    : root.needsBatchUpdate && !root.selectedQueued ? qsTr("Cần cập nhật kết quả")
                    : AppController.selectedStatus === "pending" && !root.selectedQueued
                        ? qsTr("Chưa xử lý")
                    : root.selectedQueued && !root.selectedProcessing
                        ? qsTr("Đang chờ xử lý")
                    : AppController.hasSelectedVideo
                        ? AppController.selectedStageLabel
                        : qsTr("Chưa chọn video")

    implicitHeight: 44
    color: "transparent"
    border.width: 0

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: Theme.space4
        anchors.rightMargin: Theme.space4
        spacing: Theme.space12

        Text {
            Layout.fillWidth: true
            text: root.selectedActive ? "" : root.headline
            color: AppController.selectedStatus === "failed" ? Theme.danger : Theme.text
            font.pixelSize: Theme.body
            font.weight: Font.DemiBold
            textFormat: Text.PlainText
            elide: Text.ElideRight
        }

        Text {
            visible: !root.selectedActive && root.width >= 580 && AppController.selectedElapsed.length > 0
            text: qsTr("Thời gian: %1").arg(AppController.selectedElapsed)
            color: Theme.textMuted
            font.pixelSize: Theme.caption
            textFormat: Text.PlainText
        }

        RowLayout {
            spacing: Theme.space8

            StudioButton {
                objectName: "autoReviewButton"
                visible: root.canReview
                text: qsTr("Duyệt phụ đề")
                iconGlyph: "\uE70F"
                variant: "primary"
                onClicked: root.requestReviewTranslation()
            }

            DeferredActionButton {
                objectName: "autoResumeButton"
                visible: root.canResume
                readyText: qsTr("Tiếp tục")
                iconGlyph: "\uE768"
                variant: "primary"
                actionEnabled: root.canResume && !root.preparingMusic
                actionContext: ({videoId: AppController.selectedVideoId, projectKey: AppController.projectKey})
                onExecute: context => {
                    if (context && context.videoId === AppController.selectedVideoId
                            && context.projectKey === AppController.projectKey && root.canResume && !root.preparingMusic)
                        AppController.resumeSelectedVideo();
                }
            }

            DeferredActionButton {
                objectName: "autoProcessButton"
                visible: root.canStart
                readyText: root.needsBatchUpdate ? qsTr("Cập nhật kết quả…")
                    : ["done", "failed", "cancelled"].indexOf(AppController.selectedStatus) >= 0
                    ? qsTr("Xử lý lại") : qsTr("Xử lý")
                iconGlyph: "\uE768"
                variant: "primary"
                actionEnabled: root.canStart && !root.preparingMusic
                actionContext: ({videoId: AppController.selectedVideoId, projectKey: AppController.projectKey})
                onExecute: context => {
                    if (context && context.videoId === AppController.selectedVideoId
                            && context.projectKey === AppController.projectKey && root.canStart && !root.preparingMusic)
                        AppController.requestAutoProcessing();
                }
            }

            StudioButton {
                objectName: "autoViewResultButton"
                visible: root.canViewResult
                text: qsTr("Xem kết quả")
                iconGlyph: "\uE768"
                leadingIconWithText: true
                variant: "primary"
                onClicked: root.requestViewResult()
            }

            StudioButton {
                objectName: "autoPauseButton"
                visible: root.selectedActive
                text: root.pausePending ? qsTr("Đang tạm dừng…") : qsTr("Tạm dừng")
                iconGlyph: "\uE769"
                variant: "danger"
                enabled: !root.pausePending
                onClicked: AppController.stopVideo()
            }
        }
    }
}
