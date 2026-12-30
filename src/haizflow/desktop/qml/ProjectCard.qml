import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Control {
    id: root

    required property int index
    required property string projectName
    required property string projectKey
    property string menuProjectKey: ""
    required property string projectType
    required property int videoCount
    required property string status
    required property int progress
    required property string thumbnailSource
    required property string videoSize
    property bool selectionMode: false
    property bool bulkSelected: false

    signal activated
    signal openRequested
    signal projectFolderRequested
    signal deleteRequested
    signal renameRequested(string key)

    readonly property string statusLabel: status === "empty" ? qsTr("Chưa chọn video nguồn") : TaskPresentation.label(status)
    readonly property string typeLabel: projectType === "manual" ? qsTr("Thủ công")
        : projectType === "batch" ? qsTr("Hàng loạt")
        : projectType === "download" ? qsTr("Tải xuống")
        : projectType === "publish" ? qsTr("Đăng mạng xã hội") : qsTr("Tự động")
    readonly property color statusColor: TaskPresentation.foreground(status)

    height: Math.round(width * 0.56 + 64)
    padding: 0
    background: Rectangle {
        objectName: "projectCardBackground"
        radius: Theme.radius
        color: root.bulkSelected ? Theme.surfaceStrong : hoverHandler.hovered ? Theme.surfaceMuted : Theme.surface
        border.width: root.visualFocus ? 2 : 1
        border.color: root.visualFocus ? Theme.controlFocus
            : root.bulkSelected ? Theme.selectionOutline : hoverHandler.hovered ? Theme.outlineStrong : Theme.outline
    }
    focusPolicy: Qt.TabFocus
    Accessible.role: selectionMode ? Accessible.CheckBox : Accessible.Button
    Accessible.name: projectName
    Accessible.checked: selectionMode && bulkSelected
    Accessible.onPressAction: root.activated()
    Accessible.onToggleAction: if (root.selectionMode) root.activated()
    scale: tapHandler.pressed ? 0.99 : 1

    function resetFocusState() {
        root.focus = false;
        projectContextMenu.close();
    }

    Keys.onReturnPressed: root.activated()
    Keys.onSpacePressed: root.activated()

    HoverHandler {
        id: hoverHandler
        cursorShape: Qt.PointingHandCursor
    }

    TapHandler {
        id: tapHandler

        acceptedButtons: Qt.LeftButton
        onTapped: {
            root.focus = false;
            root.forceActiveFocus(Qt.MouseFocusReason);
            root.activated();
        }
    }

    TapHandler {
        acceptedButtons: Qt.RightButton
        enabled: !root.selectionMode
        onTapped: function (eventPoint) {
            root.focus = false;
            root.forceActiveFocus(Qt.MouseFocusReason);
            const position = root.mapToItem(Overlay.overlay, eventPoint.position.x, eventPoint.position.y);
            projectContextMenu.x = Math.round(position.x);
            projectContextMenu.y = Math.round(position.y);
            projectContextMenu.open();
        }
    }

    Menu {
        id: projectContextMenu
        objectName: "projectContextMenu"

        parent: Overlay.overlay
        width: 224
        padding: Theme.space4
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onAboutToShow: root.menuProjectKey = root.projectKey

        background: Rectangle {
            radius: Theme.radiusSmall
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.outlineStrong
        }

        AppMenuItem {
            text: qsTr("Mở dự án")
            iconGlyph: "\uE8A7"
            onTriggered: root.openRequested()
        }

        AppMenuItem {
            text: qsTr("Mở thư mục dự án")
            iconGlyph: "\uE8B7"
            onTriggered: root.projectFolderRequested()
        }

        MenuSeparator {}

        AppMenuItem {
            text: qsTr("Đổi tên")
            iconGlyph: IconCatalog.glyph("edit")
            onTriggered: root.renameRequested(root.menuProjectKey)
        }

        AppMenuItem {
            text: qsTr("Xóa dự án")
            iconGlyph: "\uE74D"
            tone: "danger"
            onTriggered: root.deleteRequested()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.round(root.width * 0.56)
            radius: Theme.radius
            color: Theme.video
            clip: true

            MediaThumbnail {
                anchors.fill: parent
                source: root.thumbnailSource
                fallbackIcon: root.projectType === "download" ? "download"
                    : root.projectType === "publish" ? "share" : "video"
            }

            Rectangle {
                anchors.top: parent.top
                anchors.left: parent.left
                anchors.margins: Theme.space8
                visible: true
                implicitWidth: batchLabel.implicitWidth + 16
                implicitHeight: 24
                radius: Theme.radiusTiny
                color: Theme.surfaceStrong

                Text {
                    id: batchLabel
                    anchors.centerIn: parent
                    text: root.typeLabel
                    color: Theme.text
                    font.pixelSize: Theme.label
                    font.weight: Font.DemiBold
                    textFormat: Text.PlainText
                }
            }

            Rectangle {
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.margins: Theme.space8
                visible: !root.selectionMode && (root.projectType === "single" || root.projectType === "manual") && root.videoSize.length > 0
                implicitWidth: sizeLabel.implicitWidth + Theme.space12
                implicitHeight: 26
                radius: Theme.radiusSmall
                color: Theme.scrim

                Text {
                    id: sizeLabel
                    anchors.centerIn: parent
                    text: root.videoSize
                    color: Theme.textOnDark
                    font.pixelSize: Theme.label
                    font.weight: Font.DemiBold
                    textFormat: Text.PlainText
                }
            }

            BulkSelectionMark {
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.margins: Theme.space8
                visible: root.selectionMode
                selected: root.bulkSelected
            }

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 3
                visible: root.status === "processing" && root.projectType !== "download" && root.projectType !== "publish"
                color: Theme.surfaceStrong

                Rectangle {
                    width: parent.width * Math.max(0, Math.min(100, root.progress)) / 100
                    height: parent.height
                    color: root.progress >= 100 ? Theme.success : Theme.interactive
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: 14
            Layout.rightMargin: 14
            Layout.topMargin: 11
            Layout.bottomMargin: 11
            spacing: 7

            Text {
                Layout.fillWidth: true
                text: root.projectName
                color: Theme.text
                font.pixelSize: Theme.bodyLarge
                font.weight: Font.DemiBold
                textFormat: Text.PlainText
                elide: Text.ElideRight
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space8

                Text {
                    Layout.fillWidth: true
                    text: root.projectType === "batch"
                        ? qsTr("%1 video").arg(root.videoCount)
                        : root.projectType === "publish"
                            ? qsTr("%1 bài đăng").arg(root.videoCount)
                            : root.statusLabel
                    color: root.status === "failed" ? Theme.danger : Theme.textMuted
                    font.pixelSize: Theme.caption
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                }

                Text {
                    visible: root.status === "processing" && root.projectType !== "download" && root.projectType !== "publish"
                    text: qsTr("%1%").arg(root.progress)
                    color: root.statusColor
                    font.pixelSize: Theme.caption
                    font.weight: Font.DemiBold
                    textFormat: Text.PlainText
                }

                AppIcon {
                    Layout.preferredWidth: Theme.icon
                    Layout.preferredHeight: Theme.icon
                    glyph: "\uE76C"
                    iconColor: hoverHandler.hovered ? Theme.text : Theme.textSubtle
                    iconSize: Theme.iconSmall
                }
            }
        }
    }

    transform: Translate {
        y: hoverHandler.hovered ? -2 : 0
        Behavior on y {
            NumberAnimation {
                duration: Theme.motionFast
                easing.type: Easing.OutCubic
            }
        }
    }
    Behavior on scale {
        NumberAnimation {
            duration: Theme.motionFast
            easing.type: Easing.OutCubic
        }
    }
}
