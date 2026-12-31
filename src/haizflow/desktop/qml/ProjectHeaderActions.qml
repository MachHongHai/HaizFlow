import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

RowLayout {
    id: root

    property string projectFolderText: qsTr("Mở thư mục dự án")
    property bool projectFolderEnabled: true
    property bool showInputVideo: false
    property bool inputVideoEnabled: true
    property bool showVideoFolder: false
    property bool videoFolderEnabled: true
    property bool showTechnicalLog: false
    property bool technicalLogEnabled: true
    property bool showRerun: false
    property bool rerunEnabled: false
    property string videoKey: ""
    property string menuVideoKey: ""
    property bool setupVisible: false
    property bool setupEnabled: true
    property bool showPreviousMainSubtitles: false
    property bool showPreviewQuality: false
    property string deleteText: qsTr("Xóa dự án")
    property bool deleteEnabled: true
    property string menuProjectKey: ""
    property string projectKey: AppController.projectKey
    property bool renameBatchVideo: false
    property bool renameVideoEnabled: true

    signal projectFolderRequested()
    signal inputVideoRequested()
    signal videoFolderRequested()
    signal technicalLogRequested()
    signal rerunRequested()
    signal setupRequested()
    signal previousMainSubtitlesRequested()
    signal previewQualityRequested()
    signal deleteRequested()

    spacing: Theme.space8

    IconButton {
        id: moreButton
        objectName: "projectMoreButton"

        property bool menuWasOpenOnPress: false

        controlSize: 34
        glyph: "\uE712"
        // The ellipsis already communicates a menu.  Suppress the hover tooltip
        // so it cannot remain above the popup after the menu is opened.
        Accessible.name: qsTr("Thao tác khác")
        onPressed: menuWasOpenOnPress = actionMenu.visible
        onClicked: {
            if (menuWasOpenOnPress || actionMenu.visible)
                actionMenu.close()
            else
                actionMenu.open()
        }

        Menu {
            id: actionMenu

            width: 224
            y: parent.height + Theme.space4
            padding: Theme.space4
            closePolicy: Popup.CloseOnEscape | Popup.CloseOnReleaseOutside
            onAboutToShow: {
                root.menuProjectKey = root.projectKey
                root.menuVideoKey = root.videoKey
            }

            background: Rectangle {
                radius: Theme.radiusSmall
                color: Theme.surfaceElevated
                border.width: 1
                border.color: Theme.outlineStrong
            }

            AppMenuItem {
                text: qsTr("Mở video nguồn")
                iconGlyph: "\uE714"
                collapsed: !root.showInputVideo
                enabled: root.inputVideoEnabled
                onTriggered: root.inputVideoRequested()
            }

            AppMenuItem {
                text: qsTr("Mở thư mục video")
                iconGlyph: "\uE8B7"
                collapsed: !root.showVideoFolder
                enabled: root.videoFolderEnabled
                onTriggered: root.videoFolderRequested()
            }

            AppMenuItem {
                text: root.projectFolderText
                iconGlyph: "\uE8B7"
                enabled: root.projectFolderEnabled
                onTriggered: root.projectFolderRequested()
            }

            AppMenuItem {
                objectName: "autoRerunAction"
                text: qsTr("Xử lý lại")
                collapsed: !root.showRerun
                enabled: root.rerunEnabled
                onTriggered: {
                    if (root.menuProjectKey === root.projectKey && root.menuVideoKey === root.videoKey)
                        root.rerunRequested()
                }
            }

            AppMenuItem {
                text: qsTr("Log kỹ thuật")
                objectName: "projectTechnicalLogAction"
                iconGlyph: "\uE9D9"
                collapsed: !root.showTechnicalLog
                enabled: root.technicalLogEnabled
                onTriggered: root.technicalLogRequested()
            }

            AppMenuItem {
                text: qsTr("Cài đặt hàng loạt")
                iconGlyph: "\uE713"
                collapsed: !root.setupVisible
                enabled: root.setupEnabled
                onTriggered: root.setupRequested()
            }

            AppMenuItem {
                objectName: "projectPreviewQuality"
                text: qsTr("Chất lượng xem trước…")
                collapsed: !root.showPreviewQuality
                onTriggered: root.previewQualityRequested()
            }

            AppMenuItem {
                text: qsTr("Mở phụ đề bản trước")
                collapsed: !root.showPreviousMainSubtitles
                onTriggered: root.previousMainSubtitlesRequested()
            }

            AppMenuItem {
                text: root.renameBatchVideo ? qsTr("Đổi tên video xuất…") : qsTr("Đổi tên")
                iconGlyph: IconCatalog.glyph("edit")
                enabled: root.menuProjectKey.length > 0 && (!root.renameBatchVideo
                    || (root.renameVideoEnabled && root.menuVideoKey.length > 0))
                onTriggered: {
                    if (root.menuProjectKey !== root.projectKey)
                        return;
                    if (!root.renameBatchVideo)
                        AppController.requestProjectRename(root.menuProjectKey);
                    else if (root.menuVideoKey === root.videoKey)
                        AppController.requestBatchVideoRename(root.menuProjectKey, root.menuVideoKey);
                }
            }

            AppMenuItem {
                text: root.deleteText
                iconGlyph: "\uE74D"
                tone: "danger"
                enabled: root.deleteEnabled
                onTriggered: root.deleteRequested()
            }
        }
    }
}
