pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Item {
    id: root
    readonly property alias selectionState: selection
    Keys.onDeletePressed: event => selection.handleDelete(event)

    property string projectType: "single"
    property var projectModel: null
    signal requestNewProject
    signal openProject(string projectType)
    onVisibleChanged: if (!visible) selection.finish()

    function newProjectLabel() {
        return qsTr("Dự án mới")
    }

    function pageTitle() {
        if (projectType === "batch")
            return qsTr("Hàng loạt")
        if (projectType === "manual")
            return qsTr("Thủ công")
        if (projectType === "download")
            return qsTr("Tải xuống")
        if (projectType === "publish")
            return qsTr("Đăng mạng xã hội")
        return qsTr("Tự động")
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: UiMetrics.pageMargin
        spacing: Theme.space20

        PageHeader {
            Layout.fillWidth: true
            title: root.pageTitle()

            BulkSelectionBar {
                id: selection
                scopeKey: root.projectType
                sourceModel: root.projectModel
                idsProvider: () => root.projectModel ? root.projectModel.projectKeys() : []
                removeTitle: qsTr("Xóa %1 dự án?")
                removeMessage: qsTr("Toàn bộ tệp trong thư mục của các dự án đã chọn sẽ bị xóa.")
                onRemovalConfirmed: (ids, scope) => {
                    if (AppController.deleteProjectsByKey(ids))
                        selection.finish();
                }
            }

            StudioButton {
                objectName: "newProjectButton"
                text: root.newProjectLabel()
                iconName: "add"
                variant: "primary"
                onClicked: root.requestNewProject()
            }
        }

        BulkSelectionActions { selection: root.selectionState }

        GridView {
            id: projectGrid

            // GridView advances by cellWidth.  Keeping the gap inside each cell prevents
            // the last card from overflowing and silently losing an otherwise valid column.
            readonly property int columnCount: Math.max(1, Math.floor((width + Theme.space20) / (224 + Theme.space20)))
            readonly property real cellContentWidth: Math.floor(width / columnCount)
            readonly property real cardWidth: Math.max(1, cellContentWidth - Theme.space20)
            readonly property real cardHeight: Math.round(cardWidth * 0.56 + 64)

            Layout.fillWidth: true
            Layout.fillHeight: true
            model: root.projectModel
            cellWidth: cellContentWidth
            cellHeight: cardHeight + Theme.space20
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            reuseItems: true

            delegate: ProjectCard {
                id: projectCard
                onRenameRequested: key => AppController.requestProjectRename(key)
                width: projectGrid.cardWidth
                height: projectGrid.cardHeight
                selectionMode: selection.active
                bulkSelected: selection.includes(projectKey)
                onActivated: {
                    if (selection.active)
                        selection.toggle(projectKey);
                    else if (AppController.selectProjectInMode(index, root.projectType))
                        root.openProject(root.projectType)
                }
                onOpenRequested: {
                    if (AppController.selectProjectInMode(index, root.projectType))
                        root.openProject(root.projectType)
                }
                onProjectFolderRequested: {
                    if (AppController.selectProjectInMode(index, root.projectType))
                        AppController.openProjectFolder()
                }
                onDeleteRequested: {
                    // Resolve the persisted project before showing a
                    // confirmation. Opening it first changes activity
                    // order and can make this row point at another card.
                    AppController.deleteProjectInMode(index, root.projectType)
                }
            }

            ScrollBar.vertical: ScrollBar {
                policy: ScrollBar.AsNeeded
            }

            EmptyState {
                anchors.centerIn: parent
                visible: projectGrid.count === 0
                title: AppController.projectCatalogState === "loading" ? qsTr("Đang tải dự án…")
                    : AppController.projectCatalogState === "error" ? qsTr("Không tải được dự án")
                    : qsTr("Chưa có dự án")
                message: AppController.projectCatalogState === "ready" ? qsTr("Tạo dự án để bắt đầu.") : ""

            }
        }
    }
}
