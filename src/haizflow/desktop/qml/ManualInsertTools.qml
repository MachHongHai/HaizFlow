pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."
import "EditorTimecode.js" as Timecode

StudioIconButton {
    id: root
    property var controller: AppController
    property string videoId: ""
    property string sourceKey: ""
    property int timeMs: 0
    property bool mediaImportBusy: false
    property bool titleEnabled: false
    property bool maskEnabled: false
    property var imageContext: null
    property string libraryKind: "image"
    signal subtitleAdded(string id)
    signal imageAdded(string id)
    signal titleRequested()
    signal maskRequested(string mode)

    objectName: "manualInsertButton"
    iconName: mediaImportBusy ? "" : "add"
    toolTipText: mediaImportBusy ? qsTr("Đang nhập tệp…") : qsTr("Thêm vào timeline")
    showToolTip: !menu.visible && !mediaImportBusy
    BusyIndicator {
        anchors.centerIn: parent
        width: 22
        height: 22
        visible: root.mediaImportBusy
        running: visible
        Accessible.name: qsTr("Đang nhập tệp…")
    }
    onPressed: menu.wasOpen = menu.visible
    onClicked: {
        if (menu.wasOpen || menu.visible)
            menu.close();
        else
            menu.popup(root, 0, root.height + Theme.space4);
    }

    function context() { return {videoId, sourceKey, timeMs}; }

    function insertImage(path, owner) {
        if (!path || !owner || owner.videoId !== videoId || owner.sourceKey !== sourceKey)
            return;
        const id = controller.addManualImage(owner.videoId, owner.sourceKey, path, owner.timeMs);
        if (id)
            imageAdded(id);
        else
            controller.appAlertRequested(qsTr("Không thêm được ảnh"),
                qsTr("Kiểm tra tệp ảnh và số lớp hình trong dự án."), "warning");
    }

    function fromLibrary(kind) {
        imageContext = context();
        libraryKind = kind;
        imagePicker.pick();
    }

    function addMedia(kind, path, owner) {
        if (path && owner && owner.videoId === videoId && owner.sourceKey === sourceKey
                && !controller.addManualLayerMedia(owner.videoId, owner.sourceKey, kind, path, owner.timeMs))
            importFailed();
    }

    function fromFile(kind) {
        const owner = context();
        if (kind === "image")
            insertImage(controller.chooseManualImage(), owner);
        else
            addMedia(kind, controller.chooseManualLayerMedia(kind), owner);
    }

    function importFailed(reason) {
        controller.appAlertRequested(qsTr("Không thêm được tệp"),
            reason === "no_audio" ? qsTr("Video này không có âm thanh. Hãy chọn tệp khác.")
            : qsTr("Kiểm tra định dạng tệp và số lớp trong dự án, rồi thử lại."), "warning");
    }

    Connections {
        target: root.controller
        ignoreUnknownSignals: true
        function onManualMediaImportFinished(videoId, sourceKey, id) {
            if (videoId !== root.videoId || sourceKey !== root.sourceKey)
                return;
            if (id)
                root.imageAdded(id);
            else
                root.importFailed(root.controller.manualMediaImportError);
        }
    }

    TopBarPopupMenu {
        id: menu
        property bool wasOpen: false
        menuContentWidth: 182
        cascade: true
        delegate: AppMenuItem {
            id: category
            readonly property ManualMediaSourceMenu sourceMenu: subMenu as ManualMediaSourceMenu
            readonly property ManualMaskMenu maskMenu: subMenu as ManualMaskMenu
            objectName: sourceMenu ? "manualInsertCategory-" + sourceMenu.kind : maskMenu ? "manualInsertCategory-mask" : ""
            iconGlyph: sourceMenu ? IconCatalog.glyph(sourceMenu.mediaIcon) : maskMenu ? IconCatalog.glyph("hide") : ""
            leadingIconWithText: true
            hoverEnabled: true
            rightPadding: Theme.space24
            arrow: AppIcon {
                x: category.width - width - Theme.space8
                y: (category.height - height) / 2
                glyph: IconCatalog.glyph("chevronRight")
                iconSize: Theme.iconSmall
            }
        }

        AppMenuItem {
            objectName: "manualAddTitleAction"
            text: qsTr("Thêm chữ…")
            iconGlyph: IconCatalog.glyph("text")
            leadingIconWithText: true
            enabled: root.titleEnabled
            onTriggered: root.titleRequested()
        }
        AppMenuItem {
            objectName: "manualInsertSubtitleAction"
            text: qsTr("Thêm phụ đề…")
            iconGlyph: IconCatalog.glyph("text")
            leadingIconWithText: true
            onTriggered: subtitleLoader.invoke("openFor", [root.context()])
        }
        ManualMediaSourceMenu {
            kind: "image"
            title: qsTr("Thêm ảnh")
            onFileRequested: kind => root.fromFile(kind)
            onLibraryRequested: kind => root.fromLibrary(kind)
        }
        ManualMediaSourceMenu {
            kind: "video"
            title: qsTr("Thêm video chèn")
            onFileRequested: kind => root.fromFile(kind)
            onLibraryRequested: kind => root.fromLibrary(kind)
        }
        ManualMediaSourceMenu {
            kind: "audio"
            title: qsTr("Thêm âm thanh")
            onFileRequested: kind => root.fromFile(kind)
            onLibraryRequested: kind => root.fromLibrary(kind)
        }
        ManualMaskMenu {
            enabled: root.maskEnabled
            onMaskRequested: mode => root.maskRequested(mode)
        }
    }

    MediaLibraryPickerLoader {
        id: imagePicker
        usage: root.libraryKind === "audio" ? "source" : root.libraryKind
        pickerTitle: root.libraryKind === "audio" ? qsTr("Chọn âm thanh hoặc video từ Thư viện") : ""
        actionText: root.libraryKind === "audio" ? qsTr("Chèn âm thanh") : qsTr("Chèn vào timeline")
        onMediaChosen: path => {
            if (root.libraryKind === "image")
                root.insertImage(path, root.imageContext);
            else
                root.addMedia(root.libraryKind, path, root.imageContext);
        }
    }

    LazyDialogLoader {
        id: subtitleLoader
        sourceComponent: Component {
            AppDialog {
                id: dialog
                objectName: "manualInsertSubtitleDialog"
                title: qsTr("Thêm phụ đề")
                preferredWidth: 430
                property var owner: ({})
                property string errorMessage: ""

                function openFor(ownerContext) {
                    owner = ownerContext;
                    caption.text = "";
                    errorMessage = "";
                    open();
                }

                onClosed: subtitleLoader.release()
                onOpened: caption.forceActiveFocus()

                Text {
                    text: qsTr("Bắt đầu tại %1").arg(Timecode.label(dialog.owner.timeMs || 0))
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.label
                }
                AppTextArea {
                    id: caption
                    objectName: "manualInsertSubtitleText"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 86
                    placeholderText: qsTr("Nhập lời thoại…")
                    accessibleName: qsTr("Nội dung phụ đề")
                }
                Text {
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: caption.length > 1000 ? qsTr("Tối đa 1.000 ký tự.") : dialog.errorMessage
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.label
                    wrapMode: Text.WordWrap
                }
                footerActions: [
                    StudioButton { text: qsTr("Hủy"); variant: "ghost"; onClicked: dialog.close() },
                    StudioButton {
                        objectName: "manualInsertSubtitleSave"
                        text: qsTr("Thêm phụ đề")
                        variant: "primary"
                        enabled: caption.text.trim().length > 0 && caption.length <= 1000
                        onClicked: {
                            const id = root.controller.addManualSubtitle(dialog.owner.videoId, dialog.owner.sourceKey,
                                dialog.owner.timeMs, caption.text);
                            if (id) {
                                root.subtitleAdded(id);
                                dialog.close();
                            } else {
                                dialog.errorMessage = qsTr("Không thêm được phụ đề. Hãy chọn một khoảng trống trên timeline.");
                            }
                        }
                    }
                ]
            }
        }
    }
}
