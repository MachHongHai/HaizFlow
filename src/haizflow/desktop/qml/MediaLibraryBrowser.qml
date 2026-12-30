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
    property BulkSelectionBar bulkMode: null
    readonly property bool selectionActive: !!bulkMode && bulkMode.active
    readonly property var shown: (library.items || []).filter(item => {
        const eligible = root.usage === "all" || item.kind === root.usage
            || (root.usage === "source" && item.kind !== "image")
            || (root.usage === "watermark-video" && item.kind === "video" && [".mp4", ".mov", ".mkv", ".webm"].includes(item.extension));
        return eligible && (root.category === "all" || item.kind === root.category)
            && (!root.query || String(item.name).toLocaleLowerCase().includes(root.query));
    })
    readonly property var selected: shown.find(item => item.id === selectedId) || ({})
    readonly property string query: search.text.trim().toLocaleLowerCase()
    readonly property var summary: library.summary || ({})
    readonly property bool changing: library.state === "adding" || library.state === "removing"
    readonly property bool showStatus: changing || Boolean(summary.error) || summary.state === "adding"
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
        if (root.bulkMode)
            root.bulkMode.finish();
        category = "all";
        selectedId = "";
        search.clear();
        library.refresh();
    }

    function stopPreview() { preview.stop(); }
    function addFiles() { library.addFiles(usage); }

    RowLayout {
        objectName: "libraryToolbar"
        Layout.fillWidth: true
        spacing: Theme.space12

        SegmentedControl {
            id: typeFilter
            objectName: "libraryTypeFilter"
            visible: root.usage === "all" || root.usage === "source"
            Layout.preferredWidth: root.usage === "all" ? 326 : 244
            Layout.minimumWidth: root.usage === "all" ? 252 : 192
            currentValue: root.category
            options: [{value: "all", label: qsTr("Tất cả")}]
                .concat(root.usage === "all" ? [{value: "image", label: qsTr("Ảnh")}] : [])
                .concat([{value: "video", label: qsTr("Video")}, {value: "audio", label: qsTr("Âm thanh")}])
            onActivated: value => { root.category = value; }
        }
        Text {
            visible: root.manage && !root.selectionActive && root.width >= 610
            text: qsTr("%1 tệp").arg(root.shown.length)
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
        }
        Item {
            visible: root.manage || typeFilter.visible
            Layout.fillWidth: true
        }
        SearchField {
            id: search
            objectName: "librarySearch"
            Layout.fillWidth: true
            Layout.minimumWidth: 130
            Layout.maximumWidth: root.manage ? 300 : typeFilter.visible ? 340 : Infinity
            Layout.preferredWidth: 244
            placeholderText: qsTr("Tìm theo tên tệp")
        }
        StudioButton {
            visible: !root.manage
            text: qsTr("Thêm tệp")
            iconName: "add"
            leadingIconWithText: true
            enabled: !root.library.state
            onClicked: root.addFiles()
        }
    }

    BulkSelectionActions { selection: root.bulkMode }

    RowLayout {
        id: workspace
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: Theme.space16

        Rectangle {
            objectName: "libraryGallery"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumWidth: 240
            radius: Theme.radius
            color: Theme.surface
            border.color: Theme.divider

            GridView {
                id: list
                objectName: "libraryGrid"
                anchors.fill: parent
                anchors.margins: Theme.space12
                anchors.rightMargin: Theme.space4
                model: root.shown
                cellWidth: Math.floor(width / Math.max(1, Math.floor(width / (root.manage ? 168 : 145))))
                cellHeight: Math.round(Math.min(120, Math.max(70, (cellWidth - Theme.space24) * 0.58))) + 56
                clip: true
                keyNavigationEnabled: true
                onCurrentIndexChanged: {
                    if (!root.selectionActive && activeFocus && currentIndex >= 0 && currentIndex < root.shown.length)
                        root.selectedId = root.shown[currentIndex].id;
                }
                ScrollBar.vertical: ScrollBar {}

                delegate: ItemDelegate {
                    id: row
                    required property var modelData
                    required property int index
                    width: list.cellWidth - Theme.space8
                    height: list.cellHeight - Theme.space8
                    padding: Theme.space4
                    highlighted: root.selectionActive ? root.bulkMode.includes(modelData.id) : root.selectedId === modelData.id
                    Accessible.role: root.selectionActive ? Accessible.CheckBox : Accessible.ListItem
                    Accessible.selected: highlighted
                    Accessible.checked: root.selectionActive && highlighted
                    Accessible.name: modelData.name
                    Accessible.description: root.kindLabel(modelData.kind)
                    onClicked: {
                        list.currentIndex = index;
                        if (root.selectionActive) {
                            row.forceActiveFocus(Qt.MouseFocusReason);
                            root.bulkMode.toggle(modelData.id);
                        } else
                            root.selectedId = modelData.id;
                    }
                    background: Rectangle {
                        radius: Theme.radiusSmall
                        color: row.highlighted ? Theme.surfaceStrong : row.hovered ? Theme.surfaceMuted : Theme.surfaceElevated
                        border.color: row.visualFocus ? Theme.controlFocus
                            : row.highlighted ? Theme.selectionOutline : Theme.divider
                        border.width: row.visualFocus ? 2 : 1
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
                                visible: !root.selectionActive && row.highlighted
                                anchors.top: parent.top
                                anchors.right: parent.right
                                anchors.margins: Theme.space4
                                width: 22
                                height: width
                                radius: Theme.radiusSmall
                                color: Theme.captionOverlay
                                AppIcon {
                                    anchors.centerIn: parent
                                    glyph: "\uE73E"
                                    iconColor: Theme.text
                                    iconSize: Theme.iconSmall
                                    Accessible.ignored: true
                                }
                            }
                            BulkSelectionMark {
                                anchors.top: parent.top
                                anchors.right: parent.right
                                anchors.margins: Theme.space4
                                visible: root.selectionActive
                                selected: row.highlighted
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
                            Layout.leftMargin: Theme.space4
                            Layout.rightMargin: Theme.space4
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
                width: Math.min(340, parent.width - Theme.space32)
                visible: root.shown.length === 0
                text: root.library.state === "loading" ? qsTr("Đang mở thư viện…") : root.query || root.category !== "all"
                    ? qsTr("Không tìm thấy tệp phù hợp") : root.manage
                        ? qsTr("Chưa có tư liệu. Bấm Thêm để bắt đầu.") : qsTr("Chưa có tệp phù hợp. Bấm Thêm tệp để bắt đầu.")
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
            Layout.preferredWidth: Math.min(464, Math.max(268, workspace.width * 0.36))
            media: root.selected
            mediaDescription: root.selected.id
                ? qsTr("%1 · %2").arg(root.kindLabel(root.selected.kind)).arg(root.fileSize(root.selected.bytes)) : ""
            mediaEnabled: root.visible && root.library.state !== "removing"
            headerActions: [
                StudioIconButton {
                    objectName: "libraryRemoveFile"
                    visible: root.manage && !root.selectionActive && !!root.selected.id
                    enabled: root.removalAllowed && !root.library.state
                    iconName: "delete"
                    tone: "danger"
                    toolTipText: qsTr("Xóa khỏi thư viện")
                    showToolTip: true
                    onClicked: {
                        confirmRemove.mediaId = root.selected.id;
                        confirmRemove.mediaName = root.selected.name;
                        confirmRemove.open();
                    }
                }
            ]
        }
    }

    RowLayout {
        Layout.fillWidth: true
        visible: root.showStatus
        Text {
            Layout.fillWidth: true
            text: root.library.state === "adding" ? qsTr("Đang thêm tệp…")
                : root.library.state === "removing" ? qsTr("Đang xóa khỏi thư viện…")
                : root.summary.error ? qsTr("Không thể hoàn tất thao tác với thư viện.")
                : qsTr("Đã thêm %1 · Trùng %2 · Không đọc được %3")
                    .arg(root.summary.added).arg(root.summary.duplicates).arg(root.summary.failed)
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            wrapMode: Text.WordWrap
        }
        AppProgressBar {
            Layout.preferredWidth: 76
            visible: root.changing
            active: visible
            indeterminate: true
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
