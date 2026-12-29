import QtQuick
import QtQuick.Layouts
import "."

AppSurface {
    id: root

    signal requestUrlImport
    signal requestDownloadProjectImport
    signal requestSrtExport()

    property bool dropActive: false
    property bool fillPreview: false
    property bool showOutputTools: false
    property string previewTab: "source"
    readonly property string previewVideoId: AppController.selectedVideoId
    readonly property bool resultAvailable: showOutputTools && AppController.hasSelectedOutput
        && String(AppController.selectedOutputSource || "").length > 0
    readonly property bool showingResult: resultAvailable && previewTab === "result"
    readonly property string activePath: showingResult ? AppController.selectedOutputPath : AppController.videoPath
    readonly property bool subtitleExportAvailable: showOutputTools && !AppController.isSelectedVideoProcessing
        && !AppController.isSelectedVideoQueued && (resultAvailable || AppController.selectedAutoSrtAvailable)

    onPreviewVideoIdChanged: previewTab = "source"
    onResultAvailableChanged: if (!resultAvailable) previewTab = "source"
    onVisibleChanged: if (!visible && sourcePlayer) sourcePlayer.stopPlayback()

    function showResult() {
        if (resultAvailable && !showingResult) {
            sourcePlayer.stopPlayback()
            previewTab = "result"
        }
    }

    padding: Theme.space12
    spacing: Theme.space12

    RowLayout {
        Layout.fillWidth: true
        SectionHeader {
            Layout.fillWidth: true
            visible: !root.resultAvailable
            title: qsTr("Video nguồn")
        }
        SegmentedControl {
            objectName: "autoPreviewViewPicker"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            visible: root.resultAvailable
            currentValue: root.previewTab
            options: [{label: qsTr("Nguồn"), value: "source"},
                      {label: qsTr("Kết quả"), value: "result"}]
            onActivated: value => {
                sourcePlayer.stopPlayback();
                root.previewTab = value;
            }
        }
    }

    Rectangle {
        id: videoFrame

        Layout.fillWidth: true
        Layout.fillHeight: root.fillPreview
        Layout.minimumHeight: 160
        Layout.preferredHeight: root.fillPreview ? 330 : Math.max(248, Math.min(362, root.width * 0.46))
        radius: Theme.radius
        color: root.dropActive ? Theme.interactiveMuted : Theme.video
        border.width: root.dropActive || AppController.videoPath.length > 0 ? 2 : 1
        border.color: root.dropActive ? Theme.controlFocus : AppController.videoPath.length > 0 ? Theme.outlineStrong : Theme.outline
        clip: true

        SourceVideoPlayer {
            id: sourcePlayer
            anchors.fill: parent
            anchors.margins: 2
            objectName: "autoVideoPreviewPlayer"
            source: root.showingResult ? AppController.selectedOutputSource : AppController.selectedInputSource
            thumbnailSource: root.showingResult ? "" : AppController.videoThumbnailSource
            primeOnLoad: root.showingResult
            primeWithoutThumbnail: root.visible && !root.showingResult
            visible: root.showingResult || AppController.videoPath.length > 0
        }

        Column {
            anchors.centerIn: parent
            width: Math.max(0, Math.min(330, parent.width - 40))
            spacing: Theme.space8
            visible: AppController.videoPath.length === 0

            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 42
                height: width
                radius: width / 2
                color: root.dropActive ? Theme.interactive : Theme.surfaceElevated
                border.width: root.dropActive ? 0 : 1
                border.color: Theme.outlineStrong

                AppIcon {
                    anchors.centerIn: parent
                    width: 20
                    height: width
                    glyph: root.dropActive ? "\uE898" : "\uE710"
                    iconColor: root.dropActive ? Theme.textOnAccent : Theme.interactive
                    iconSize: Theme.iconLarge
                }
            }

            Text {
                width: parent.width
                text: root.dropActive ? qsTr("Thả tệp để nhập") : qsTr("Chưa có video nguồn")
                color: Theme.text
                font.pixelSize: Theme.bodyLarge
                font.weight: Font.DemiBold
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.PlainText
            }

            Text {
                width: parent.width
                text: root.dropActive ? qsTr("Thêm vào dự án") : qsTr("MP4, WebM, M4A, MP3…")
                color: Theme.textMuted
                font.pixelSize: Theme.caption
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.PlainText
            }

            MediaSourceImportButton {
                id: sourceImportButton
                objectName: "autoImportSourceButton"
                anchors.horizontalCenter: parent.horizontalCenter
                visible: !root.dropActive
                text: qsTr("Nhập video")
                variant: "primary"
                leadingIconWithText: true
                enabled: AppController.canEditSelectedVideo
                onFileRequested: AppController.browseVideo()
                onLibraryMediaChosen: path => AppController.importLibrarySource(path)
                onLinkRequested: root.requestUrlImport()
                onDownloadProjectRequested: root.requestDownloadProjectImport()
            }
        }

        DropArea {
            id: sourceDropArea
            anchors.fill: parent
            keys: ["text/uri-list"]
            enabled: AppController.canEditSelectedVideo && !root.showingResult

            onEntered: function (drag) {
                if (drag.hasUrls) {
                    root.dropActive = true;
                    drag.accept();
                }
            }
            onExited: root.dropActive = false
            onDropped: function (drop) {
                root.dropActive = false;
                if (!drop.urls || drop.urls.length === 0)
                    return;
                if (AppController.hasSelectedVideo)
                    AppController.replaceSelectedVideoVideo(String(drop.urls[0]));
                else
                    AppController.importVideo(String(drop.urls[0]));
            }
        }

    }

    RowLayout {
        Layout.fillWidth: true
        visible: AppController.videoPath.length > 0 || root.subtitleExportAvailable
        spacing: Theme.space12

        Text {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: root.activePath.split(/[\\/]/).pop()
            color: Theme.textMuted
            font.pixelSize: Theme.caption
            textFormat: Text.PlainText
            elide: Text.ElideMiddle
        }

        MediaSourceImportButton {
            visible: AppController.videoPath.length > 0 && !root.showingResult
            text: qsTr("Thay thế")
            iconGlyph: "\uE8B7"
            enabled: AppController.canEditSelectedVideo
            onFileRequested: AppController.browseVideo()
            onLibraryMediaChosen: path => AppController.importLibrarySource(path)
            onLinkRequested: root.requestUrlImport()
            onDownloadProjectRequested: root.requestDownloadProjectImport()
        }
        StudioButton {
            objectName: "autoSrtExportButton"
            visible: root.subtitleExportAvailable
            enabled: !AppController.mediaImportBusy && (AppController.isSelectedBatchVideo
                ? !AppController.selectedVideoExportActive : !AppController.videoExportBusy)
            text: qsTr("Xuất SRT")
            variant: "secondary"
            onClicked: root.requestSrtExport()
        }
    }
}
