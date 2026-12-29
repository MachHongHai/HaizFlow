pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtMultimedia
import "."

Rectangle {
    id: root
    objectName: "libraryPreview"

    property var media: ({})
    property string mediaDescription: ""
    property bool mediaEnabled: true
    property bool preload: false
    property bool playbackFailed: false
    property bool resumeAfterScrub: false
    property real zoomPercent: 100
    property real playbackSpeed: 1
    property Window fullscreenWindow: null
    property int previousVisibility: Window.Windowed
    property alias headerActions: actions.data
    readonly property bool playable: media.kind === "video" || media.kind === "audio"
    readonly property bool visualMedia: !!media.id && (media.kind === "image" || media.kind === "video")
    readonly property string mediaIdentity: String(media.id || "") + "|" + String(media.mediaUrl || "")
    readonly property bool fullscreen: fullscreenPopup.visible
    readonly property bool playing: player.playbackState === MediaPlayer.PlayingState
    readonly property int positionMs: Math.round(player.position)
    readonly property int durationMs: Math.round(player.duration || Number(media.durationMs || 0))
    color: Theme.surface
    border.color: Theme.divider
    radius: Theme.radius
    implicitHeight: content.implicitHeight + Theme.space24

    function stop() {
        resumeAfterScrub = false;
        player.stop();
        player.source = "";
        output.clearOutput();
        playbackFailed = false;
    }

    function refreshSource() {
        stop();
        if (preload && mediaEnabled && visible && playable)
            player.source = media.mediaUrl || "";
    }

    function togglePlayback() {
        if (!visible || !mediaEnabled || !playable || !String(media.mediaUrl || "").length)
            return;
        resumeAfterScrub = false;
        if (playing) {
            player.pause();
            return;
        }
        if (!String(player.source).length || playbackFailed) {
            stop();
            player.source = media.mediaUrl;
        } else if (player.mediaStatus === MediaPlayer.EndOfMedia) {
            player.position = 0;
        }
        player.play();
    }

    function setZoom(percent) {
        viewport.zoomAt(viewport.width / 2, viewport.height / 2, percent);
    }

    function toggleFullscreen() {
        if (fullscreen) {
            fullscreenPopup.close();
        } else if (visualMedia && mediaEnabled && visible) {
            fullscreenWindow = root.Window.window;
            if (fullscreenWindow) {
                previousVisibility = fullscreenWindow.visibility;
                fullscreenWindow.showFullScreen();
            }
            fullscreenPopup.open();
        }
    }

    function restoreWindow() {
        const window = fullscreenWindow;
        fullscreenWindow = null;
        if (window && window.visibility === Window.FullScreen && previousVisibility !== Window.FullScreen)
            window.visibility = previousVisibility;
    }

    onMediaIdentityChanged: {
        fullscreenPopup.close();
        setZoom(100);
        refreshSource();
    }
    onMediaEnabledChanged: {
        if (!mediaEnabled)
            fullscreenPopup.close();
        if (!mediaEnabled || preload)
            refreshSource();
    }
    onVisibleChanged: {
        if (!visible)
            fullscreenPopup.close();
        if (!visible || preload)
            refreshSource();
    }
    Component.onDestruction: restoreWindow()

    Item { id: inlineHost; anchors.fill: parent }

    Popup {
        id: fullscreenPopup
        objectName: "libraryFullscreenPopup"
        parent: Overlay.overlay
        x: 0
        y: 0
        width: parent ? parent.width : 0
        height: parent ? parent.height : 0
        padding: 0
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape
        background: Rectangle { color: Theme.video }
        contentItem: Item { id: fullscreenHost }
        onOpened: viewport.forceActiveFocus()
        onClosed: {
            root.restoreWindow();
            if (root.visible && root.visualMedia && root.mediaEnabled)
                fullscreenButton.forceActiveFocus();
        }
    }

    MediaPlayer {
        id: player
        objectName: "libraryMediaPlayer"
        videoOutput: output
        playbackRate: root.media.kind === "video" ? root.playbackSpeed : 1
        audioOutput: DefaultAudioOutput {
            id: previewAudio
            volume: .7
        }
        onErrorOccurred: root.playbackFailed = true
    }

    ColumnLayout {
        id: content
        parent: root.fullscreen ? fullscreenHost : inlineHost
        anchors.fill: parent
        anchors.margins: Theme.space12
        spacing: Theme.space8
        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 42
            spacing: Theme.space8
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2
                Text {
                    objectName: "libraryPreviewTitle"
                    Layout.fillWidth: true
                    text: root.media.id ? String(root.media.name || "") : qsTr("Xem trước")
                    textFormat: Text.PlainText
                    elide: Text.ElideMiddle
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.section
                    font.weight: Font.DemiBold
                }
                Text {
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: root.mediaDescription
                    elide: Text.ElideRight
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.label
                }
            }
            RowLayout {
                visible: root.visualMedia
                spacing: Theme.space4
                PreviewActionButton {
                    objectName: "libraryZoomOut"
                    actionKind: "zoomOut"
                    enabled: root.mediaEnabled && root.zoomPercent > 50
                    onClicked: root.setZoom(root.zoomPercent - 25)
                }
                StudioButton {
                    objectName: "libraryZoomReset"
                    compact: true
                    variant: "ghost"
                    Layout.preferredWidth: 54
                    leftPadding: Theme.space4
                    rightPadding: Theme.space4
                    text: qsTr("%1%").arg(Math.round(root.zoomPercent))
                    toolTipText: qsTr("Vừa khung")
                    showToolTip: true
                    Accessible.name: qsTr("Vừa khung · %1%").arg(Math.round(root.zoomPercent))
                    enabled: root.mediaEnabled
                    onClicked: root.setZoom(100)
                }
                PreviewActionButton {
                    objectName: "libraryZoomIn"
                    actionKind: "zoomIn"
                    enabled: root.mediaEnabled && root.zoomPercent < 400
                    onClicked: root.setZoom(root.zoomPercent + 25)
                }
                PreviewActionButton {
                    id: fullscreenButton
                    objectName: "libraryFullscreenButton"
                    actionKind: "fullscreen"
                    active: root.fullscreen
                    enabled: root.mediaEnabled
                    onClicked: root.toggleFullscreen()
                }
            }
            RowLayout { id: actions; visible: !root.fullscreen }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 126
            color: Theme.codeSurface
            radius: Theme.radius
            border.color: Theme.divider

            PreviewViewport {
                id: viewport
                objectName: "libraryMediaViewport"
                anchors.fill: parent
                anchors.margins: Theme.space8
                navigationEnabled: root.visualMedia && root.mediaEnabled
                zoomPercent: root.zoomPercent
                activeFocusOnTab: navigationEnabled
                Keys.onSpacePressed: if (root.playable) root.togglePlayback()
                Keys.onPressed: event => {
                    if (event.key === Qt.Key_F && root.visualMedia) {
                        root.toggleFullscreen();
                        event.accepted = true;
                    }
                }
                onZoomRequested: percent => root.zoomPercent = percent
                onBackgroundTapped: viewport.forceActiveFocus()

                Image {
                    id: poster
                    objectName: "libraryPreviewPoster"
                    anchors.fill: parent
                    fillMode: Image.PreserveAspectFit
                    source: root.media.kind === "image" ? (root.media.mediaUrl || "") : (root.media.thumbnailUrl || "")
                    sourceSize.width: root.media.kind === "image" ? 3072 : 960
                    sourceSize.height: sourceSize.width
                    asynchronous: true
                    visible: status === Image.Ready && !output.visible
                }
                VideoOutput {
                    id: output
                    objectName: "libraryVideoOutput"
                    anchors.fill: parent
                    fillMode: VideoOutput.PreserveAspectFit
                    endOfStreamPolicy: VideoOutput.KeepLastFrame
                    visible: root.media.kind === "video" && player.hasVideo && !root.playbackFailed
                }
            }
            ColumnLayout {
                anchors.centerIn: parent
                width: Math.min(implicitWidth, parent.width - Theme.space24)
                visible: !poster.visible && !output.visible && poster.status !== Image.Loading
                spacing: Theme.space8
                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: 44
                    Layout.preferredHeight: 44
                    radius: Theme.radius
                    color: Theme.surfaceMuted
                    FluentIcon {
                        anchors.centerIn: parent
                        iconSize: Theme.iconLarge
                        name: !root.media.id ? "folder" : root.media.kind === "audio" ? "volume" : root.media.kind === "image" ? "image" : "video"
                        iconColor: Theme.textMuted
                    }
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: !root.media.id ? qsTr("Chọn một mục để xem trước") : root.media.kind === "audio" ? qsTr("Nghe thử âm thanh") : root.media.kind === "image" ? qsTr("Không mở được ảnh") : qsTr("Bấm Phát để xem video")
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.label
                }
            }
        }

        PreviewTransport {
            Layout.fillWidth: true
            visible: root.playable
            enabled: root.mediaEnabled && !!String(root.media.mediaUrl || "").length
            playbackObjectName: "libraryPreviewPlay"
            showFullscreen: false
            showStop: true
            showAudio: true
            showSeekSteps: root.media.kind === "video"
            showSpeed: root.media.kind === "video"
            playbackSpeed: root.playbackSpeed
            position: root.positionMs / 1000
            duration: root.durationMs / 1000
            playing: root.playing
            canSeek: player.seekable
            canStop: String(player.source).length > 0
            muted: previewAudio.muted
            onPlaybackToggled: root.togglePlayback()
            onStopRequested: root.stop()
            onMuteRequested: previewAudio.muted = !previewAudio.muted
            onSeekByRequested: offset => {
                if (player.seekable)
                    player.position = Math.round(Math.max(0, Math.min(root.durationMs, player.position + offset * 1000)));
            }
            onSpeedRequested: speed => root.playbackSpeed = speed
            onScrubStarted: position => {
                root.resumeAfterScrub = root.playing;
                if (root.resumeAfterScrub)
                    player.pause();
                player.position = Math.round(position * 1000);
            }
            onScrubbed: position => player.position = Math.round(position * 1000)
            onScrubFinished: position => {
                if (player.seekable)
                    player.position = Math.round(position * 1000);
                if (root.resumeAfterScrub)
                    player.play();
                root.resumeAfterScrub = false;
            }
        }
        Text {
            visible: root.playbackFailed
            Layout.fillWidth: true
            text: qsTr("Không phát được bản xem trước của tệp này.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            wrapMode: Text.WordWrap
        }
    }
}
