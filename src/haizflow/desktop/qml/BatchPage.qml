pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Item {
    id: root
    readonly property alias selectionState: selection
    Keys.onDeletePressed: event => selection.handleDelete(event)

    signal openVideoDetail
    signal requestBatchSettings
    signal requestUrlImport
    signal requestDownloadProjectImport

    property bool dropActive: false
    readonly property bool compactHeight: height < 740
    readonly property bool narrow: width < 680
    property var settingOverrides: []
    property var results: ({})
    property string removalVideoId: ""
    property string removalProjectKey: ""
    property string removalVideoName: ""
    property bool removingVideo: false
    onVisibleChanged: if (!visible) selection.finish()
    readonly property var removalBlockedIds: AppController.batchVideoRemovalBlockedIds
    readonly property bool preparingBatch: (AppController.videoExportJobs || []).some(job =>
        job.status === "preparing" && (AppController.videoExportScope || []).includes(job.videoId))
    readonly property var runGroups: results.actions || ({})
    readonly property var pausedIds: runGroups.resume || []
    readonly property var newIds: runGroups.new || []
    readonly property var updateIds: runGroups.update || []
    readonly property var retryIds: runGroups.retry || []
    readonly property var pausedSet: new Set(pausedIds)
    readonly property var reviewIds: new Set((results.rows || [])
        .filter(row => row.videoStatus === "awaiting_review").map(row => row.videoId))
    readonly property var selectedPausedIds: selection.selectedIds.filter(id => root.pausedSet.has(id))
    readonly property int selectedReviewCount: selection.selectedIds.filter(id => root.reviewIds.has(id)).length
    readonly property int selectedRunCount: selection.selectedIds.length - selectedReviewCount
    readonly property string nextAction: newIds.length ? "new" : updateIds.length ? "update" : retryIds.length ? "retry" : ""
    readonly property bool canStart: !AppController.isBatchRunning && !AppController.videoExportBusy
        && !AppController.mediaImportBusy
    readonly property string queueState: AppController.isBatchPausing ? qsTr("Đang tạm dừng")
        : preparingBatch ? qsTr("Đang chuẩn bị %1 video").arg(results.activeCount || 0)
        : AppController.isBatchRunning ? qsTr("Đang xử lý %1 video").arg(results.activeCount || 0)
        : pausedIds.length > 0 ? qsTr("Đã tạm dừng")
        : (results.awaitingReview || 0) > 0 ? qsTr("%1 video cần duyệt phụ đề").arg(results.awaitingReview)
        : retryIds.length > 0 && !newIds.length && !updateIds.length ? qsTr("Có video cần thử lại")
        : AppController.batchCount > 0 && (results.succeeded || 0) === AppController.batchCount
            ? qsTr("Đã hoàn tất") : qsTr("Sẵn sàng xử lý")
    readonly property string queueSummary: {
        const parts = [qsTr("%1/%2 hoàn tất").arg(results.succeeded || 0).arg(AppController.batchCount)];
        if (pausedIds.length)
            parts.push(qsTr("%1 tạm dừng").arg(pausedIds.length));
        if (results.awaitingReview)
            parts.push(qsTr("%1 cần duyệt").arg(results.awaitingReview));
        if (results.failed)
            parts.push(qsTr("%1 lỗi").arg(results.failed));
        return parts.join(" · ");
    }

    function actionLabel(kind) {
        switch (kind) {
        case "new": return qsTr("Xử lý %1 video mới…").arg(newIds.length);
        case "update": return qsTr("Cập nhật %1 kết quả…").arg(updateIds.length);
        case "retry": return qsTr("Thử lại %1 video lỗi…").arg(retryIds.length);
        default: return "";
        }
    }

    function showOtherAction(kind, count) {
        return count > 0 && (pausedIds.length > 0 || nextAction !== kind);
    }

    function refreshOverrides() {
        settingOverrides = AppController.batchSettingOverrides();
        results = AppController.batchResults();
    }
    Component.onCompleted: refreshOverrides()
    Connections {
        target: AppController
        function onBatchChanged() {
            root.refreshOverrides();
            if (root.removingVideo && !AppController.batchVideoRemovalPending(root.removalVideoId)) {
                root.removingVideo = false;
                removeVideoDialog.close();
            }
        }
        function onBatchResultsChanged() { root.results = AppController.batchResults(); }
        function onBatchVideoRemovalChanged() { selection.refresh(); }
        function onBatchProcessingAccepted(projectKey) {
            if (projectKey === selection.scopeKey && selection.active)
                selection.finish();
        }
    }

    function importDrop(drop) {
        root.dropActive = false;
        if (!drop.urls || drop.urls.length === 0)
            return;
        const paths = [];
        for (let index = 0; index < drop.urls.length; ++index)
            paths.push(String(drop.urls[index]));
        AppController.importBatchVideos(paths);
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: UiMetrics.pageMargin
        spacing: root.compactHeight ? Theme.space12 : Theme.space20

        PageHeader {
            Layout.fillWidth: true
            title: AppController.projectName || qsTr("Dự án hàng loạt")
            subtitle: qsTr("Dự án hàng loạt · %1").arg(AppController.batchTargetLanguageLabel)
            ProjectHeaderActions {
                projectFolderEnabled: AppController.hasOpenProject
                deleteEnabled: AppController.hasOpenProject
                onProjectFolderRequested: AppController.openProjectFolder()
                onDeleteRequested: AppController.deleteCurrentBatch()
            }
        }

        GridLayout {
            id: queueToolbar
            objectName: "batchQueueToolbar"
            Layout.fillWidth: true
            columns: root.narrow ? 1 : 2
            columnSpacing: Theme.space16
            rowSpacing: Theme.space12
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space8
                Text {
                    text: qsTr("Hàng đợi xử lý")
                    color: Theme.text
                    font.pixelSize: TypeScale.section
                    font.weight: Font.DemiBold
                    textFormat: Text.PlainText
                }
                Rectangle {
                    implicitWidth: countLabel.implicitWidth + Theme.space16
                    implicitHeight: 24
                    radius: Theme.radiusSmall
                    color: Theme.surfaceMuted
                    Text {
                        id: countLabel
                        anchors.centerIn: parent
                        text: String(AppController.batchCount)
                        color: Theme.textMuted
                        font.pixelSize: TypeScale.metadata
                        font.weight: Font.DemiBold
                        textFormat: Text.PlainText
                    }
                }
                Text {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    visible: AppController.mediaImportBusy
                    text: qsTr("Đang thêm %1 / %2…").arg(AppController.mediaImportCompleted).arg(AppController.mediaImportTotal)
                    color: Theme.textMuted
                    font.pixelSize: TypeScale.label
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                }
                Item {
                    Layout.fillWidth: true
                    visible: !AppController.mediaImportBusy
                }
            }
            RowLayout {
                Layout.alignment: root.narrow ? Qt.AlignLeft : Qt.AlignRight
                spacing: Theme.space8
                BulkSelectionBar {
                    id: selection
                    visible: queueList.count > 0 || active
                    sourceModel: AppController.batchVideoModel
                    refreshOnDataChanged: true
                    scopeKey: AppController.projectKey
                    actionsEnabled: !root.removingVideo
                    idsProvider: () => AppController.removableBatchVideoIds()
                    removeTitle: qsTr("Xóa %1 video khỏi dự án?")
                    removeMessage: qsTr("Bản sao trong dự án và kết quả xử lý sẽ bị xóa. Tệp nguồn bên ngoài dự án được giữ nguyên.")
                    secondaryText: root.selectedRunCount > 0 ? qsTr("Xử lý và xuất %1 video…").arg(root.selectedRunCount)
                        : qsTr("Xử lý và xuất…")
                    secondaryEnabled: root.selectedRunCount > 0 && root.canStart
                    onSecondaryRequested: ids => AppController.requestSelectedBatchProcessing(selection.scopeKey, ids)
                    onRemovalConfirmed: (ids, scope) => {
                        if (AppController.removeBatchVideos(scope, ids))
                            selection.finish();
                    }
                }
                MediaSourceImportButton {
                    objectName: "batchImportButton"
                    text: qsTr("Thêm video")
                    variant: AppController.batchCount === 0 ? "primary" : "secondary"
                    enabled: !AppController.mediaImportBusy
                    onFileRequested: AppController.browseBatchVideos()
                    onLibraryMediaChosen: path => AppController.importBatchVideos([path])
                    onLinkRequested: root.requestUrlImport()
                    onDownloadProjectRequested: root.requestDownloadProjectImport()
                }
                StudioButton {
                    objectName: "batchSettingsButton"
                    text: qsTr("Cài đặt hàng loạt")
                    iconGlyph: "\uE713"
                    variant: "secondary"
                    enabled: !AppController.isBatchRunning && !root.preparingBatch
                    onClicked: root.requestBatchSettings()
                }
            }
        }

        Text {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignRight
            visible: AppController.isBatchRunning || root.preparingBatch
            text: qsTr("Có thể đổi cài đặt khi lượt xử lý kết thúc.")
            horizontalAlignment: root.narrow ? Text.AlignLeft : Text.AlignRight
            wrapMode: Text.WordWrap
            color: Theme.textMuted
            font.pixelSize: TypeScale.metadata
        }

        RowLayout {
            Layout.fillWidth: true
            visible: root.settingOverrides.length > 0
            spacing: Theme.space8
            AppIcon {
                Layout.preferredWidth: Theme.icon
                Layout.preferredHeight: Theme.icon
                glyph: IconCatalog.glyph("info")
                iconColor: Theme.warning
                Accessible.ignored: true
            }
            Text {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: qsTr("%1 video dùng cài đặt riêng").arg(root.settingOverrides.length)
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                font.pixelSize: TypeScale.label
                color: Theme.textMuted
            }
            StudioButton {
                text: qsTr("Xem chi tiết")
                variant: "ghost"
                onClicked: overrideDetailsLoader.invoke("open", [])
            }
        }

        BulkSelectionActions { selection: root.selectionState }
        Text {
            Layout.fillWidth: true
            visible: selection.active && root.selectedReviewCount > 0
            text: qsTr("%1 video đã chọn cần duyệt phụ đề trước khi chạy.").arg(root.selectedReviewCount)
            color: Theme.textMuted
            font.pixelSize: TypeScale.metadata
            wrapMode: Text.WordWrap
        }

        Rectangle {
            id: queuePanel
            objectName: "batchQueuePanel"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 160
            radius: Theme.radius
            color: Theme.surface
            border.width: 1
            border.color: Theme.divider
            DropArea {
                anchors.fill: parent
                keys: ["text/uri-list"]
                onEntered: function (drag) {
                    if (drag.hasUrls) {
                        root.dropActive = true;
                        drag.accept();
                    }
                }
                onExited: root.dropActive = false
                onDropped: function (drop) { root.importDrop(drop); }
            }
            GridView {
                id: queueList
                objectName: "batchQueueList"
                // Virtualized gallery: fill each row without oversized cards or dead columns.
                readonly property int columnCount: Math.max(1, Math.floor(width / (232 + Theme.space16)))
                readonly property real cellContentWidth: Math.floor(width / columnCount)
                readonly property real cardWidth: Math.max(1, cellContentWidth - Theme.space16)
                readonly property real cardHeight: Math.round(cardWidth * 0.56 + 120)
                anchors.fill: parent
                anchors.margins: Theme.space16
                anchors.rightMargin: 0
                clip: true
                model: AppController.batchVideoModel
                reuseItems: true
                cellWidth: cellContentWidth
                cellHeight: cardHeight + Theme.space16
                delegate: BatchVideoCard {
                    id: card
                    required property string videoId
                    required property var model
                    step: String(card.model.step || "")
                    runKind: String(card.model.batchRunKind || "")
                    pausePoint: String(card.model.batchPausePoint || "")
                    customSettings: root.settingOverrides.some(item => item.videoId === videoId)
                    selectionMode: selection.active
                    selectionAvailable: selection.canSelect(videoId)
                    bulkSelected: selection.includes(videoId)
                    removalEnabled: !root.removingVideo && card.status !== "processing"
                        && !root.removalBlockedIds.includes(card.videoId)
                    onRemovalRequested: {
                        root.removalVideoId = card.videoId;
                        root.removalProjectKey = AppController.projectKey;
                        root.removalVideoName = card.fileName;
                        removeVideoDialog.open();
                    }
                    width: queueList.cardWidth
                    height: queueList.cardHeight
                    onActivated: {
                        if (AppController.batchVideoRemovalPending(videoId))
                            return;
                        if (selection.active)
                            selection.toggle(videoId);
                        else {
                            AppController.selectBatchVideo(index);
                            root.openVideoDetail();
                        }
                    }
                }
                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                }
            }
            ColumnLayout {
                anchors.centerIn: parent
                width: Math.min(420, parent.width - Theme.space32)
                spacing: Theme.space12
                visible: AppController.batchCount === 0
                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    implicitWidth: 56
                    implicitHeight: 56
                    radius: Theme.radius
                    color: Theme.surfaceMuted
                    AppIcon {
                        anchors.centerIn: parent
                        width: 24
                        height: 24
                        iconSize: 24
                        glyph: IconCatalog.glyph("batch")
                        iconColor: Theme.textMuted
                        Accessible.ignored: true
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Thêm video để bắt đầu")
                    color: Theme.text
                    font.pixelSize: TypeScale.section
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignHCenter
                    textFormat: Text.PlainText
                }
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Kéo thả video vào đây hoặc chọn Thêm video ở phía trên.")
                    color: Theme.textMuted
                    font.pixelSize: TypeScale.label
                    horizontalAlignment: Text.AlignHCenter
                    textFormat: Text.PlainText
                    wrapMode: Text.WordWrap
                }
            }
            Rectangle {
                anchors.fill: parent
                visible: root.dropActive
                radius: Theme.radius
                color: Theme.surfaceElevated
                border.width: 2
                border.color: Theme.controlFocus
                Text {
                    anchors.centerIn: parent
                    text: qsTr("Thả để thêm video")
                    color: Theme.text
                    font.pixelSize: TypeScale.section
                    font.weight: Font.DemiBold
                    textFormat: Text.PlainText
                }
            }
        }

        RowLayout {
            id: batchCommandBar
            objectName: "batchCommandBar"
            visible: AppController.batchCount > 0
            Layout.fillWidth: true
            Layout.minimumHeight: 44
            spacing: Theme.space12

            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: Theme.space4
                Text {
                    Layout.fillWidth: true
                    text: root.queueState
                    color: Theme.text
                    font.pixelSize: Theme.body
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    Layout.fillWidth: true
                    text: root.queueSummary
                    color: Theme.textMuted
                    font.pixelSize: Theme.caption
                    wrapMode: Text.WordWrap
                }
            }
            StudioButton {
                objectName: "batchResultDetailsButton"
                text: qsTr("Chi tiết")
                variant: "ghost"
                onClicked: resultDetailsLoader.invoke("open", [])
            }
            RowLayout {
                objectName: "batchRunActions"
                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                spacing: Theme.space8
                DeferredActionButton {
                    objectName: "batchResumeButton"
                    visible: (selection.active ? root.selectedPausedIds.length : root.pausedIds.length) > 0
                        && (!AppController.isBatchRunning || AppController.isBatchPausing)
                    readyText: selection.active ? qsTr("Tiếp tục %1 video đã chọn").arg(root.selectedPausedIds.length)
                        : qsTr("Tiếp tục %1 video").arg(root.pausedIds.length)
                    variant: "primary"
                    actionEnabled: root.canStart
                    actionContext: ({projectKey: AppController.projectKey, selected: selection.active,
                        ids: root.selectedPausedIds.slice()})
                    onExecute: context => {
                        if (!context || context.projectKey !== AppController.projectKey
                                || !root.canStart || context.selected !== selection.active)
                            return;
                        if (!context.selected)
                            AppController.resumeBatch();
                        else if (AppController.resumeSelectedBatch(context.projectKey, context.ids))
                            selection.finish();
                    }
                }
                DeferredActionButton {
                    objectName: "batchProcessButton"
                    visible: !selection.active && !AppController.isBatchRunning && !root.pausedIds.length
                        && root.nextAction.length > 0
                    readyText: root.actionLabel(root.nextAction)
                    iconGlyph: "\uE768"
                    variant: "primary"
                    Layout.minimumWidth: 112
                    actionEnabled: root.canStart && root.nextAction.length > 0
                    actionContext: ({projectKey: AppController.projectKey, kind: root.nextAction})
                    onExecute: context => {
                        if (context && context.projectKey === AppController.projectKey && root.canStart)
                            AppController.requestScopedBatchProcessing(context.projectKey, context.kind);
                    }
                }
                StudioButton {
                    id: otherActions
                    objectName: "batchOtherActionsButton"
                    visible: !selection.active && !AppController.isBatchRunning
                        && (root.showOtherAction("new", root.newIds.length)
                            || root.showOtherAction("update", root.updateIds.length)
                            || root.showOtherAction("retry", root.retryIds.length))
                    enabled: root.canStart
                    text: qsTr("Thao tác khác")
                    variant: "secondary"
                    onClicked: otherActionsMenu.open()

                    Menu {
                        id: otherActionsMenu
                        width: 238
                        x: otherActions.width - width
                        y: -height - Theme.space4
                        padding: Theme.space4
                        onAboutToShow: projectKey = AppController.projectKey
                        property string projectKey: ""
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.surfaceElevated
                            border.color: Theme.outline
                            border.width: 1
                        }
                        AppMenuItem {
                            text: root.actionLabel("new")
                            collapsed: !root.showOtherAction("new", root.newIds.length)
                            onTriggered: AppController.requestScopedBatchProcessing(otherActionsMenu.projectKey, "new")
                        }
                        AppMenuItem {
                            text: root.actionLabel("update")
                            collapsed: !root.showOtherAction("update", root.updateIds.length)
                            onTriggered: AppController.requestScopedBatchProcessing(otherActionsMenu.projectKey, "update")
                        }
                        AppMenuItem {
                            text: root.actionLabel("retry")
                            collapsed: !root.showOtherAction("retry", root.retryIds.length)
                            onTriggered: AppController.requestScopedBatchProcessing(otherActionsMenu.projectKey, "retry")
                        }
                    }
                }
                StudioButton {
                    objectName: "batchPauseButton"
                    visible: AppController.isBatchRunning
                    text: AppController.isBatchPausing ? qsTr("Đang tạm dừng") : qsTr("Tạm dừng xử lý")
                    iconGlyph: "\uE71A"
                    variant: "secondary"
                    enabled: !AppController.isBatchPausing
                    onClicked: AppController.stopBatch()
                }
            }
        }
    }

    LazyDialogLoader {
        id: overrideDetailsLoader
        sourceComponent: Component {
            BatchDetailsDialog {
                overrides: true
                rows: root.settingOverrides
                onClosed: overrideDetailsLoader.release()
            }
        }
    }
    AppDialog {
        id: removeVideoDialog
        readonly property bool removalBlocked: root.removalBlockedIds.includes(root.removalVideoId)
        title: qsTr("Xóa video khỏi dự án?")
        subtitle: root.removalVideoName
        dismissible: !root.removingVideo
        Text {
            Layout.fillWidth: true
            text: qsTr("Video và kết quả trong dự án sẽ bị xóa. Tệp nguồn bên ngoài và video đã xuất được giữ lại.")
            wrapMode: Text.Wrap
            font.pixelSize: TypeScale.control
            color: Theme.text
        }
        Text {
            Layout.fillWidth: true
            visible: removeVideoDialog.removalBlocked && !root.removingVideo
            text: qsTr("Video đang có tác vụ. Hãy chờ tác vụ kết thúc rồi thử lại.")
            wrapMode: Text.Wrap
            font.pixelSize: TypeScale.control
            color: Theme.textMuted
        }
        footerActions: [
            StudioButton { text: qsTr("Hủy"); enabled: !root.removingVideo; onClicked: removeVideoDialog.close() },
            DeferredActionButton {
                objectName: "confirmBatchVideoRemoval"
                readyText: root.removingVideo ? qsTr("Đang xóa…") : qsTr("Xóa video")
                variant: "danger"
                actionEnabled: !root.removingVideo && !removeVideoDialog.removalBlocked
                    && root.removalProjectKey === AppController.projectKey
                actionContext: ({projectKey: root.removalProjectKey, videoId: root.removalVideoId})
                onExecute: context => {
                    if (AppController.removeBatchVideo(context.projectKey, context.videoId))
                        root.removingVideo = true;
                }
            }
        ]
    }
    LazyDialogLoader {
        id: resultDetailsLoader
        sourceComponent: Component {
            BatchDetailsDialog {
                rows: root.results.rows || []
                onClosed: resultDetailsLoader.release()
            }
        }
    }
}
