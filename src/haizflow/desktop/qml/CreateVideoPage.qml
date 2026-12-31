pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Item {
    id: root

    signal requestReviewTranslation()
    signal requestUrlImport()
    signal requestDownloadProjectImport()

    readonly property bool editingBatchVideo: AppController.isSelectedBatchVideo
    readonly property bool wideLayout: workspaceBody.width >= 900
    readonly property ActivityLogDialog technicalLogDialog: technicalLogLoader.item as ActivityLogDialog

    opacity: visible ? 1 : 0
    transform: Translate {
        y: root.visible ? 0 : 8
        Behavior on y {
            NumberAnimation { duration: Theme.motionStandard; easing.type: Easing.OutCubic }
        }
    }
    Behavior on opacity {
        NumberAnimation { duration: Theme.motionStandard }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: UiMetrics.pageMargin
        spacing: Theme.space12

        PageHeader {
            Layout.fillWidth: true
            title: (root.editingBatchVideo ? AppController.selectedBatchVideoName : AppController.projectName)
                || qsTr("Xử lý video")

            Text {
                visible: root.editingBatchVideo
                text: qsTr("Chỉnh riêng video này")
                color: Theme.textMuted
                font.pixelSize: Theme.caption
                textFormat: Text.PlainText
            }

            ProjectHeaderActions {
                projectFolderEnabled: AppController.hasOpenProject
                showInputVideo: AppController.hasSelectedVideo
                inputVideoEnabled: AppController.hasSelectedVideo
                showTechnicalLog: true
                technicalLogEnabled: AppController.hasSelectedVideo
                showRerun: commands.showRerun
                rerunEnabled: commands.canProcess && !commands.preparingMusic
                videoKey: AppController.selectedVideoId
                renameBatchVideo: root.editingBatchVideo
                renameVideoEnabled: !AppController.isSelectedVideoProcessing && !AppController.isSelectedVideoQueued
                deleteEnabled: AppController.hasOpenProject
                deleteText: root.editingBatchVideo ? qsTr("Xóa video") : qsTr("Xóa dự án")
                onProjectFolderRequested: AppController.openProjectFolder()
                onInputVideoRequested: AppController.openInputFile()
                onRerunRequested: AppController.requestAutoProcessing()
                onTechnicalLogRequested: {
                    if (technicalLogLoader.status === Loader.Ready && root.technicalLogDialog)
                        root.technicalLogDialog.open();
                    else
                        technicalLogLoader.active = true;
                }
                onDeleteRequested: {
                    if (root.editingBatchVideo)
                        AppController.deleteSelectedVideo()
                    else
                        AppController.deleteCurrentProject()
                }
            }
        }

        FocusScroll {
            id: workspaceBody
            objectName: "autoWorkspaceScroll"
            readonly property real availableWidth: width
            readonly property real availableHeight: height

            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 0
            contentWidth: availableWidth
            contentHeight: root.wideLayout ? availableHeight : workspaceGrid.implicitHeight
            interactive: !root.wideLayout
            ScrollBar.vertical: ScrollBar { policy: root.wideLayout ? ScrollBar.AlwaysOff : ScrollBar.AsNeeded }
            onInteractiveChanged: if (!interactive) contentY = 0

            GridLayout {
                id: workspaceGrid

                width: workspaceBody.availableWidth
                height: root.wideLayout ? workspaceBody.availableHeight : implicitHeight
                columns: 2
                columnSpacing: Theme.space12
                rowSpacing: Theme.space12

                SourceMediaPanel {
                    id: sourcePanel
                    objectName: "autoSourceMediaPanel"
                    Layout.row: 0
                    Layout.column: 0
                    Layout.columnSpan: root.wideLayout ? 1 : 2
                    Layout.fillWidth: true
                    Layout.fillHeight: root.wideLayout
                    Layout.minimumWidth: root.wideLayout ? 432 : 0
                    Layout.preferredWidth: 720
                    Layout.minimumHeight: root.wideLayout ? 0 : implicitHeight
                    Layout.preferredHeight: implicitHeight
                    Layout.alignment: Qt.AlignTop
                    fillPreview: root.wideLayout
                    showOutputTools: true
                    onRequestUrlImport: root.requestUrlImport()
                    onRequestDownloadProjectImport: root.requestDownloadProjectImport()
                    onRequestSrtExport: srtExportLoader.invoke("openForSelection", [])
                }

                FocusScroll {
                    id: settingsScroll
                    objectName: "autoWorkspaceSettingsScroll"
                    Layout.row: root.wideLayout ? 0 : 1
                    Layout.column: root.wideLayout ? 1 : 0
                    Layout.columnSpan: root.wideLayout ? 1 : 2
                    Layout.rowSpan: 1
                    Layout.fillWidth: true
                    Layout.fillHeight: root.wideLayout
                    Layout.alignment: Qt.AlignTop
                    Layout.minimumWidth: root.wideLayout ? 390 : 0
                    Layout.preferredWidth: 410
                    Layout.maximumWidth: root.wideLayout ? 440 : 16777215
                    Layout.minimumHeight: 0
                    Layout.preferredHeight: root.wideLayout ? 0 : settingsPanel.implicitHeight
                    contentWidth: width
                    contentHeight: settingsPanel.implicitHeight
                    interactive: root.wideLayout
                    ScrollBar.vertical: ScrollBar { policy: root.wideLayout ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
                    onInteractiveChanged: if (!interactive) contentY = 0

                    DubbingSetupPanel {
                        id: settingsPanel
                        objectName: "autoDubbingSetupPanel"
                        width: Math.max(0, settingsScroll.width - (root.wideLayout ? Theme.space8 : 0))
                        settingsViewportHeight: workspaceBody.availableHeight
                    }
                }

            }

        }

        VideoCommandBar {
            id: commands
            Layout.fillWidth: true
            onRequestReviewTranslation: root.requestReviewTranslation()
            onRequestViewResult: sourcePanel.showResult()
        }
    }

    LazyDialogLoader {
        id: srtExportLoader
        sourceComponent: Component {
            SrtExportDialog {
                objectName: "autoSrtExportDialog"
                onClosed: srtExportLoader.release()
            }
        }
    }

    Loader {
        id: technicalLogLoader
        active: false
        asynchronous: false
        onLoaded: if (status === Loader.Ready && root.technicalLogDialog) root.technicalLogDialog.open()
        sourceComponent: Component {
            ActivityLogDialog {
                logText: AppController.logs
                detailText: AppController.selectedFileName
                onClosed: technicalLogLoader.active = false
            }
        }
    }
}
