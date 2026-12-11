pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."
import "EditorTimecode.js" as Timecode

ColumnLayout {
    id: root
    objectName: "mediaLibraryBrowser"

    property var library: AppController.mediaLibrary
    property string usage: "all"
    property string category: "all"
    property string selectedId: ""
    property bool manage: false
    property bool removalAllowed: true
    readonly property var shown: (library.items || []).filter(item => {
        const eligible = root.usage === "all" || item.kind === root.usage
            || (root.usage === "source" && item.kind !== "image")
            || (root.usage === "watermark-video" && item.kind === "video" && [".mp4", ".mov", ".mkv", ".webm"].includes(item.extension));
        return eligible && (root.category === "all" || item.kind === root.category)
            && (!search.text.trim() || String(item.name).toLocaleLowerCase().includes(search.text.trim().toLocaleLowerCase()));
    })
    readonly property var selected: shown.find(item => item.id === selectedId) || ({})
    spacing: Theme.space12

    function kindLabel(kind) {
        return kind === "image" ? qsTr("Ảnh") : kind === "video" ? qsTr("Video") : qsTr("Âm thanh");
    }

    function fileSize(bytes) {
        const size = Number(bytes || 0);
        return size >= 1073741824 ? qsTr("%1 GB").arg((size / 1073741824).toLocaleString(Qt.locale(), "f", 1))
            : size >= 1048576 ? qsTr("%1 MB").arg((size / 1048576).toLocaleString(Qt.locale(), "f", 1))
            : qsTr("%1 KB").arg(Math.max(1, Math.round(size / 1024)));
    }

    function reset() {
        category = "all";
        selectedId = "";
        search.clear();
        library.refresh();
    }

    function stopPreview() { preview.stop(); }

    RowLayout {
        Layout.fillWidth: true
        AppTextField {
            id: search
            objectName: "librarySearch"
            Layout.fillWidth: true
            placeholderText: qsTr("Tìm theo tên tệp")
        }
        StudioButton {
            text: qsTr("Thêm tệp")
            iconName: "add"
            leadingIconWithText: true
            variant: root.manage ? "primary" : "secondary"
            enabled: !root.library.state
            onClicked: root.library.addFiles(root.usage)
        }
    }

    RowLayout {
        Layout.fillWidth: true
        visible: root.usage === "all" || root.usage === "source"
        SegmentedControl {
            Layout.preferredWidth: 350
            Layout.maximumWidth: Math.max(0, root.width)
            currentValue: root.category
            options: [{value: "all", label: qsTr("Tất cả")}]
                .concat(root.usage === "all" ? [{value: "image", label: qsTr("Ảnh")}] : [])
                .concat([{value: "video", label: qsTr("Video")}, {value: "audio", label: qsTr("Âm thanh")}])
            onActivated: value => { root.category = value; }
        }
        Item { Layout.fillWidth: true }
    }

    RowLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: Theme.space16

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: 390
            radius: Theme.radius
            color: Theme.surface
            border.color: Theme.divider

            GridView {
                id: list
                anchors.fill: parent
                anchors.margins: Theme.space8
                model: root.shown
                cellWidth: Math.floor((width - Theme.space4) / Math.max(1, Math.floor(width / 145)))
                cellHeight: 128
                clip: true
                keyNavigationEnabled: true
                onCurrentIndexChanged: {
                    if (activeFocus && currentIndex >= 0 && currentIndex < root.shown.length)
                        root.selectedId = root.shown[currentIndex].id;
                }
                ScrollBar.vertical: ScrollBar {}

                delegate: ItemDelegate {
                    id: row
                    required property var modelData
                    required property int index
                    width: list.cellWidth - Theme.space4
                    height: list.cellHeight - Theme.space4
                    padding: Theme.space4
                    highlighted: root.selectedId === modelData.id
                    Accessible.name: modelData.name
                    Accessible.description: root.kindLabel(modelData.kind)
                    onClicked: {
                        list.currentIndex = index;
                        root.selectedId = modelData.id;
                    }
                    background: Rectangle {
                        radius: Theme.radiusSmall
                        color: row.highlighted ? Theme.sidebarSelected : row.hovered ? Theme.surfaceMuted : Theme.surfaceElevated
                        border.color: row.visualFocus ? Theme.controlFocus
                            : row.highlighted ? Theme.interactiveOutline : Theme.divider
                    }
                    contentItem: ColumnLayout {
                        spacing: Theme.space4
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            radius: Theme.radiusSmall
                            color: Theme.codeSurface
                            Image {
                                id: thumb
                                anchors.fill: parent
                                anchors.margins: Theme.space4
                                source: row.modelData.thumbnailUrl
                                sourceSize.width: 220
                                sourceSize.height: 140
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                            }
                            FluentIcon {
                                anchors.centerIn: parent
                                visible: thumb.status !== Image.Ready
                                name: row.modelData.kind === "audio" ? "volume" : row.modelData.kind === "image" ? "image" : "video"
                                iconColor: Theme.textMuted
                                iconSize: Theme.iconSmall
                            }
                            Rectangle {
                                visible: Number(row.modelData.durationMs || 0) > 0
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                anchors.margins: Theme.space4
                                width: durationLabel.implicitWidth + Theme.space8
                                height: 18
                                radius: Theme.radiusTiny
                                color: Theme.captionOverlay
                                Text {
                                    id: durationLabel
                                    anchors.centerIn: parent
                                    text: Timecode.label(Number(row.modelData.durationMs || 0)).split(".")[0]
                                    color: Theme.captionText
                                    font.family: Theme.fontFamily
                                    font.pixelSize: TypeScale.metadata
                                }
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                Layout.fillWidth: true
                                text: row.modelData.name
                                textFormat: Text.PlainText
                                elide: Text.ElideMiddle
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.control
                                font.weight: row.highlighted ? Font.DemiBold : Font.Normal
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTr("%1 · %2").arg(root.kindLabel(row.modelData.kind)).arg(root.fileSize(row.modelData.bytes))
                                elide: Text.ElideRight
                                color: Theme.textMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.metadata
                            }
                        }
                    }
                }
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - Theme.space32
                visible: root.shown.length === 0
                text: root.library.state === "loading" ? qsTr("Đang mở thư viện…") : search.text.length > 0
                    ? qsTr("Không tìm thấy tệp phù hợp") : qsTr("Chưa có tệp phù hợp. Bấm Thêm tệp để bắt đầu.")
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.control
            }
        }

        MediaLibraryPreview {
            id: preview
            Layout.fillHeight: true
            Layout.fillWidth: true
            Layout.preferredWidth: 465
            media: root.selected
            mediaDescription: root.selected.id
                ? qsTr("%1 · %2").arg(root.kindLabel(root.selected.kind)).arg(root.fileSize(root.selected.bytes)) : ""
            mediaEnabled: root.visible && root.library.state !== "removing"
        }
    }

    RowLayout {
        Layout.fillWidth: true
        Text {
            Layout.fillWidth: true
            readonly property var summary: root.library.summary || ({})
            text: root.library.state === "adding" ? qsTr("Đang thêm tệp…")
                : root.library.state === "removing" ? qsTr("Đang xóa khỏi thư viện…")
                : summary.error ? qsTr("Không thể hoàn tất thao tác với thư viện.")
                : summary.state === "adding" ? qsTr("Đã thêm %1 · Trùng %2 · Không đọc được %3")
                    .arg(summary.added).arg(summary.duplicates).arg(summary.failed)
                : qsTr("%1 tệp").arg(root.shown.length)
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            wrapMode: Text.WordWrap
        }
        AppProgressBar {
            Layout.preferredWidth: 76
            visible: root.library.state === "adding" || root.library.state === "removing"
            active: visible
            indeterminate: true
        }
        StudioIconButton {
            visible: root.manage && !!root.selected.id
            enabled: root.removalAllowed && !root.library.state
            iconName: "delete"
            toolTipText: qsTr("Xóa khỏi thư viện")
            showToolTip: true
            onClicked: {
                confirmRemove.mediaId = root.selected.id;
                confirmRemove.mediaName = root.selected.name;
                confirmRemove.open();
            }
        }
    }

    AppDialog {
        id: confirmRemove
        property string mediaId: ""
        property string mediaName: ""
        title: qsTr("Xóa khỏi thư viện?")
        preferredWidth: 412
        Text {
            Layout.fillWidth: true
            text: qsTr("Xóa “%1” khỏi thư viện. Tệp gốc và các bản đã nhập vào dự án được giữ lại.").arg(confirmRemove.mediaName)
            textFormat: Text.PlainText
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            wrapMode: Text.WordWrap
        }
        footerActions: [
            StudioButton { text: qsTr("Hủy"); variant: "ghost"; onClicked: confirmRemove.close() },
            StudioButton {
                text: qsTr("Xóa")
                variant: "danger"
                enabled: root.removalAllowed && !root.library.state
                onClicked: {
                    preview.stop();
                    if (root.library.remove(confirmRemove.mediaId)) {
                        root.selectedId = "";
                        confirmRemove.close();
                    }
                }
            }
        ]
    }
}
