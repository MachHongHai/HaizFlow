pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    objectName: "urlImportDialog"

    property string importMode: "single"
    property string inspectedText: ""
    property var library: null
    property bool audioOnly: false
    readonly property var importer: library ? library.urlImporter : AppController.urlImporter
    readonly property string errorTitle: library ? qsTr("Không thêm được tư liệu") : qsTr("Không nhập được video")
    readonly property bool inspectedLinkMatches: inspectedText.length > 0 && inspectedText === videoUrl.text.trim()
    readonly property bool hasMetadata: inspectedLinkMatches && importer.title.length > 0
    readonly property bool hasStatus: inspectedLinkMatches && importer.status.length > 0
        && importer.state !== "ready" && importer.state !== "success"
    readonly property bool canDownload: importer.state === "ready" || importer.state === "retry"
    readonly property bool failed: importer.state === "error" || importer.state === "retry"
    readonly property string statusText: importer.state === "inspecting" ? qsTr("Đang lấy thông tin video…")
        : importer.state === "downloading" ? (audioOnly ? qsTr("Đang tải âm thanh…") : qsTr("Đang tải video…"))
        : importer.state === "importing" ? (library ? qsTr("Đang thêm vào thư viện…") : qsTr("Đang nhập video…"))
        : importer.state === "cancelling" ? qsTr("Đang dừng tải…")
        : failed && importer.status.indexOf("Douyin did not provide playable video data.") >= 0
            ? I18n.runtimeStatus(importer.status)
        : failed && importer.status.length > 160 ? errorTitle
        : I18n.runtimeStatus(importer.status)

    title: qsTr("Nhập từ liên kết")
    subtitle: library ? qsTr("Thêm video hoặc chỉ lấy âm thanh từ liên kết") : qsTr("YouTube, TikTok hoặc Douyin")
    preferredWidth: 620
    maximumWidth: 660
    maximumHeight: 620
    closePolicy: importer.busy ? Popup.NoAutoClose : Popup.CloseOnEscape

    function openForMode(mode) {
        importMode = mode === "batch" ? "batch" : "single"
        importer.begin(importMode)
        open()
    }

    onOpened: {
        videoUrl.text = importer.busy ? importer.url : ""
        inspectedText = importer.busy ? importer.url : ""
        videoUrl.forceActiveFocus()
    }

    function inspectLink() {
        if (!douyinAction.permitsRequest)
            return
        inspectedText = videoUrl.text.trim()
        importer.inspect(inspectedText)
    }

    Connections {
        target: root.library ? root.importer : null

        function onImportFinished() {
            if (root.opened)
                root.close()
        }
    }

    Connections {
        target: root.library ? null : AppController

        function onUrlImportFinished() {
            if (root.opened)
                root.close()
        }
    }

    SettingLabel {
        Layout.fillWidth: true
        text: qsTr("Liên kết video")
    }

    StudioField {
        id: videoUrl
        objectName: "urlImportField"

        Layout.fillWidth: true
        enabled: !root.importer.busy
        placeholderText: qsTr("Dán liên kết video")
        accessibleName: qsTr("Liên kết video")
        selectByMouse: true

        onTextEdited: {
            if (text.trim() !== root.inspectedText)
                root.inspectedText = ""
        }

        Keys.onReturnPressed: {
            if (!root.importer.busy && text.trim().length > 0 && douyinAction.permitsRequest) {
                root.inspectLink()
            }
        }
    }

    SegmentedControl {
        objectName: "libraryLinkFormat"
        visible: !!root.library
        enabled: !root.importer.busy
        Layout.preferredWidth: 270
        currentValue: root.audioOnly ? "audio" : "video"
        options: [{value: "video", label: qsTr("Video")}, {value: "audio", label: qsTr("Chỉ âm thanh")}]
        onActivated: value => root.audioOnly = value === "audio"
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 108
        visible: root.hasMetadata
        radius: Theme.radiusSmall
        color: Theme.surfaceElevated
        border.width: 1
        border.color: Theme.outline

        RowLayout {
            anchors.fill: parent
            anchors.margins: Theme.space8
            spacing: Theme.space12

            MediaThumbnail {
                Layout.preferredWidth: 150
                Layout.fillHeight: true
                source: root.importer.thumbnailSource
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Theme.space4

                Text {
                    Layout.fillWidth: true
                    text: root.importer.title
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.control
                    font.weight: Font.DemiBold
                    maximumLineCount: 2
                    wrapMode: Text.Wrap
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                }

                Text {
                    Layout.fillWidth: true
                    visible: root.importer.uploader.length > 0
                    text: root.importer.uploader
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.metadata
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                }

                Item { Layout.fillHeight: true }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space8

                    Text {
                        text: root.importer.platform
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: TypeScale.metadata
                        textFormat: Text.PlainText
                    }

                    Text {
                        visible: root.importer.duration.length > 0
                        text: root.importer.duration
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: TypeScale.metadata
                        textFormat: Text.PlainText
                    }
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        visible: root.hasStatus && !root.failed
        spacing: Theme.space8
        Text {
            Layout.fillWidth: true
            text: root.statusText
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
        }
        StudioIconButton {
            visible: root.failed
            iconName: "info"
            toolTipText: qsTr("Chi tiết lỗi")
            onClicked: AppController.showAppAlert(root.errorTitle,
                I18n.runtimeStatus(root.importer.status), "warning")
        }
    }

    UserErrorNotice {
        Layout.fillWidth: true
        title: root.errorTitle
        details: root.failed ? root.importer.status : ""
    }
    DouyinSessionAction {
        id: douyinAction
        Layout.fillWidth: true
        url: videoUrl.text
        visible: requiresSession
        operationBusy: root.importer.busy
    }

    AppProgressBar {
        Layout.fillWidth: true
        visible: root.importer.state === "downloading" || root.importer.state === "importing"
        value: root.importer.progress
        indeterminate: root.importer.state === "importing" || root.importer.progress <= 0
        active: root.importer.busy
    }

    footerActions: [
        StudioButton {
            text: root.importer.busy ? qsTr("Dừng tải") : qsTr("Hủy")
            variant: root.importer.busy ? "danger" : "secondary"
            onClicked: {
                if (root.importer.busy)
                    root.importer.cancel()
                else
                    root.close()
            }
        },
        StudioButton {
            objectName: "urlImportPrimary"
            text: root.canDownload && root.inspectedLinkMatches
                ? (root.importer.state === "retry" ? qsTr("Thử tải lại") : root.library ? qsTr("Tải và thêm") : qsTr("Tải và nhập"))
                : qsTr("Kiểm tra")
            iconName: root.canDownload && root.inspectedLinkMatches ? "download" : "search"
            variant: "primary"
            enabled: !root.importer.busy && videoUrl.text.trim().length > 0 && douyinAction.permitsRequest
            onClicked: {
                if (root.canDownload && root.inspectedLinkMatches) {
                    if (root.library)
                        root.library.downloadLink(root.audioOnly);
                    else
                        AppController.downloadInspectedVideo();
                } else {
                    root.inspectLink()
                }
            }
        }
    ]
}
