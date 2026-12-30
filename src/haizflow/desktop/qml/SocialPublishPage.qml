pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Item {
    id: root
    readonly property alias selectionState: selection
    onVisibleChanged: if (!visible) selection.finish()
    Keys.onDeletePressed: event => {
        if (publishConfirmationLoader.active)
            event.accepted = false;
        else
            selection.handleDelete(event);
    }

    function confirmPublish(row, publishAll) {
        publishConfirmationLoader.invoke("openForPublish", [row, publishAll])
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: UiMetrics.pageMargin
        spacing: Theme.space16

        PageHeader {
            id: pageHeader
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            Layout.maximumHeight: implicitHeight
            title: AppController.projectName

            StudioButton {
                visible: !selection.active || AppController.tiktokPublishBusy
                text: AppController.tiktokPublishBusy ? qsTr("Hủy") : qsTr("Đăng tất cả")
                iconGlyph: AppController.tiktokPublishBusy ? "\uE71A" : "\uE768"
                variant: AppController.tiktokPublishBusy ? "danger" : "primary"
                enabled: AppController.tiktokPublishBusy
                    || (AppController.tiktokWaitingCount > 0
                        && AppController.zernioApiKeyVerified
                        && AppController.zernioAccountReady
                        && !AppController.zernioCredentialBusy
                        && !AppController.zernioAccountSyncing)
                onClicked: {
                    if (AppController.tiktokPublishBusy)
                        AppController.cancelTikTokPublishing()
                    else
                        root.confirmPublish(-1, true)
                }
            }

            ProjectHeaderActions {
                deleteEnabled: !AppController.tiktokPublishBusy
                onProjectFolderRequested: AppController.openProjectFolder()
                onDeleteRequested: AppController.deleteCurrentProject()
            }
        }

        Rectangle {
            id: setupPanel
            Layout.fillWidth: true
            Layout.maximumWidth: 1680
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredHeight: setupContent.implicitHeight + Theme.space16 * 2
            Layout.maximumHeight: Layout.preferredHeight
            radius: Theme.radiusSmall
            color: Theme.surface
            border.width: 0

            ColumnLayout {
                id: setupContent
                anchors.fill: parent
                anchors.margins: Theme.space16
                spacing: Theme.space8

                SocialConnectionBar {
                    id: zernioSetupPanel
                    Layout.fillWidth: true
            onSetupGuideRequested: AppController.requestApiKeyGuide("zernio")
                    onApiKeyManagementRequested: AppController.requestApiKeySettings("zernio")
                    onConnectionPickerRequested: connectionDialogLoader.invoke("openForSelection", [])
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    color: Theme.divider
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space12

                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: Theme.space4

                        Text {
                            Layout.fillWidth: true
                            text: qsTr("Nội dung mặc định")
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.control
                            font.weight: Font.DemiBold
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                        }
                        Text {
                            Layout.fillWidth: true
                            text: AppController.tiktokDefaultCaption.length > 0 || AppController.tiktokDefaultHashtags.length > 0
                                ? (AppController.tiktokDefaultCaption + "  " + AppController.tiktokDefaultHashtags).trim()
                                : qsTr("Chưa có nội dung hoặc hashtag")
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.label
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                        }
                    }

                    StudioButton {
                        text: qsTr("Chỉnh nội dung")
                        onClicked: defaultsDialogLoader.invoke("openForDefaults", [])
                    }

                    StudioButton {
                        text: qsTr("Tùy chọn bài đăng")
                        variant: "ghost"
                        enabled: zernioSetupPanel.setupComplete && !AppController.tiktokPublishBusy
                        onClicked: zernioSetupPanel.openPostOptions()
                    }
                }
            }
        }

        RowLayout {
            id: queueHeader
            objectName: "socialQueueHeader"
            Layout.fillWidth: true
            Layout.maximumHeight: implicitHeight
            Layout.maximumWidth: 1680
            Layout.alignment: Qt.AlignHCenter
            spacing: Theme.space8

            Text {
                Layout.fillWidth: true
                text: qsTr("Hàng đợi đăng")
                color: Theme.text
                font.pixelSize: Theme.h2
                font.weight: Font.DemiBold
                textFormat: Text.PlainText
            }

            Text {
                visible: !selection.active && !AppController.tiktokPublishBusy
                text: AppController.tiktokWaitingCount > 0
                    ? qsTr("%1 video chưa đăng").arg(AppController.tiktokWaitingCount)
                    : qsTr("%1 video").arg(AppController.tiktokPublishCount)
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.label
                textFormat: Text.PlainText
            }

            Text {
                Layout.maximumWidth: 520
                text: AppController.tiktokPublishBusy ? qsTr("Đang xử lý bài đăng") : ""
                color: Theme.textMuted
                font.pixelSize: Theme.caption
                textFormat: Text.PlainText
                elide: Text.ElideRight
                visible: !selection.active && AppController.tiktokPublishBusy && text.length > 0
            }

            StudioButton {
                id: addVideosButton
                objectName: "socialAddVideosButton"
                property bool menuWasOpenOnPress: false

                text: qsTr("Thêm video")
                iconGlyph: "\uE710"
                variant: "secondary"
                enabled: !AppController.socialImportBusy
                onPressed: menuWasOpenOnPress = addSourceMenu.visible
                onClicked: {
                    if (menuWasOpenOnPress || addSourceMenu.visible)
                        addSourceMenu.close()
                    else
                        addSourceMenu.open()
                }

                Menu {
                    id: addSourceMenu
                    width: 210
                    x: parent.width - width
                    y: parent.height + Theme.space4
                    padding: Theme.space4
                    closePolicy: Popup.CloseOnEscape | Popup.CloseOnReleaseOutside

                    background: Rectangle {
                        radius: Theme.radiusSmall
                        color: Theme.surfaceElevated
                        border.width: 1
                        border.color: Theme.outlineStrong
                    }

                    AppMenuItem {
                        text: qsTr("Từ tệp")
                        iconGlyph: "\uE8B7"
                        onTriggered: AppController.browseSocialPublishVideos()
                    }
                    AppMenuItem {
                        text: qsTr("Từ thư mục")
                        iconGlyph: "\uE8B7"
                        onTriggered: AppController.browseSocialPublishFolder()
                    }
                    AppMenuItem {
                        text: qsTr("Từ dự án")
                        iconGlyph: "\uE7C3"
                        onTriggered: projectSourceDialogLoader.invoke("openForSelection", [])
                    }
                }
            }

            BulkSelectionBar {
                id: selection
                scopeKey: AppController.projectKey
                sourceModel: AppController.tiktokPublishModel
                refreshOnDataChanged: true
                idsProvider: () => AppController.removableSocialItemIds(selection.scopeKey)
                visible: queueList.count > 0 || active
                removeText: qsTr("Xóa khỏi danh sách")
                removeTitle: qsTr("Xóa %1 mục khỏi danh sách?")
                removeMessage: qsTr("Tệp video và bài đã đăng trên mạng xã hội được giữ nguyên.")
                secondaryText: qsTr("Đăng mục đã chọn…")
                readonly property bool canPublishSelection: !AppController.tiktokPublishBusy
                    && !AppController.zernioCredentialBusy && !AppController.zernioAccountSyncing
                    && AppController.zernioApiKeyVerified && AppController.zernioAccountReady
                secondaryEnabled: canPublishSelection && !publishConfirmationLoader.active
                    && availableIds.length > 0 && selectedIds.length > 0
                    && (AppController.socialPublishSelectionPlan(scopeKey, selectedIds).itemIds || []).length > 0
                onSecondaryRequested: ids => {
                    const plan = AppController.socialPublishSelectionPlan(selection.scopeKey, ids);
                    if (plan.itemIds && plan.itemIds.length > 0)
                        publishConfirmationLoader.invoke("openForSelection", [plan]);
                }
                onRemovalConfirmed: (ids, scope) => {
                    if (AppController.removeSocialPublishItems(scope, ids))
                        selection.finish();
                }
            }
        }

        BulkSelectionActions {
            id: selectionActions
            selection: root.selectionState
            Layout.maximumWidth: 1680
            Layout.alignment: Qt.AlignHCenter
        }

        AppSurface {
            objectName: "socialQueueSurface"
            Layout.fillWidth: true
            Layout.maximumWidth: 1680
            Layout.alignment: Qt.AlignHCenter | Qt.AlignTop
            Layout.preferredHeight: Math.min(Math.max(queueList.count * 64, 72),
                Math.max(0, root.height - UiMetrics.pageMargin * 2
                    - pageHeader.height - setupPanel.height - queueHeader.height
                    - Theme.space16 * 4 - (selectionActions.visible ? selectionActions.height + Theme.space16 : 0)))
            Layout.minimumHeight: 0
            Layout.maximumHeight: Layout.preferredHeight
            padding: 0
            clip: true

            ListView {
                id: queueList
                objectName: "socialQueueList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                model: AppController.tiktokPublishModel
                visible: count > 0
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                reuseItems: true

                delegate: SocialPublishRow {
                    required property string itemId
                    width: queueList.width
                    selectionMode: selection.active
                    selectionAvailable: selection.canSelect(itemId)
                    bulkSelected: selection.includes(itemId)
                    onSelectionRequested: selection.toggle(itemId)
                    onPublishRequested: root.confirmPublish(index, false)
                    onEditRequested: postEditorLoader.invoke("openForItem", [index, fileName, caption, hashtags])
                }

                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            }

            Text {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: queueList.count === 0
                text: qsTr("Chưa có video để đăng")
                color: Theme.textMuted
                font.pixelSize: TypeScale.control
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                textFormat: Text.PlainText
            }
        }

        Item { Layout.fillHeight: true }
    }

    LazyDialogLoader {
        id: projectSourceDialogLoader
        sourceComponent: Component {
            SocialProjectSourceDialog { onClosed: projectSourceDialogLoader.release() }
        }
    }

    LazyDialogLoader {
        id: postEditorLoader
        sourceComponent: Component {
            SocialPostEditorDialog {
                onClosed: postEditorLoader.release()
                onSaveRequested: function(itemToken, caption, hashtags) {
                    AppController.updateSocialPublishItemToken(itemToken, caption, hashtags)
                }
            }
        }
    }

    LazyDialogLoader {
        id: connectionDialogLoader
        sourceComponent: Component {
            ZernioConnectionDialog { onClosed: connectionDialogLoader.release() }
        }
    }
    LazyDialogLoader {
        id: publishConfirmationLoader
        sourceComponent: Component {
            SocialPublishConfirmDialog {
                onSelectionPublished: selection.finish()
                onClosed: publishConfirmationLoader.release()
            }
        }
    }

    LazyDialogLoader {
        id: defaultsDialogLoader
        sourceComponent: Component {
            SocialDefaultsDialog { onClosed: defaultsDialogLoader.release() }
        }
    }
}
