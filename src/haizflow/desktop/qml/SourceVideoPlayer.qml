pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtMultimedia
import "."

Item {
    id: root

    property url source
    property url thumbnailSource
    property bool inlineFrameReady: false
    property bool fullscreenFrameReady: false
    property bool fullscreen: false
    property bool scrubbing: false
    property bool resumeAfterScrub: false
    property bool priming: false
    property bool sourceDetached: false
    property real primePosition: 0
    property bool showFullscreen: true
    property bool primeOnLoad: false
    property bool primeWithoutThumbnail: false
    property bool previewMuted: false
    readonly property rect frameRect: inlineFrameReady ? inlineOutput.contentRect
        : Qt.rect((inlineThumbnail.width - inlineThumbnail.paintedWidth) / 2,
                  (inlineThumbnail.height - inlineThumbnail.paintedHeight) / 2,
                  inlineThumbnail.paintedWidth, inlineThumbnail.paintedHeight)
    readonly property rect videoRect: Qt.rect(inlineOutput.x + frameRect.x,
        inlineOutput.y + frameRect.y, frameRect.width, frameRect.height)
    readonly property bool hasSource: String(source || "").length > 0
    readonly property bool playing: player.playbackState === MediaPlayer.PlayingState && !priming

    function togglePlayback() {
        const wasPlaying = root.playing;
        primeSafetyTimer.stop();
        priming = false;
        if (wasPlaying) {
            player.pause();
            return;
        }
        if (player.mediaStatus === MediaPlayer.EndOfMedia)
            player.position = 0;
        player.play();
    }

    function stopPlayback() {
        primeSafetyTimer.stop();
        priming = false;
        player.stop();
    }

    function beginScrub(positionSeconds) {
        scrubbing = true;
        resumeAfterScrub = player.playbackState === MediaPlayer.PlayingState && !priming;
        player.pause();
        player.position = Math.round(positionSeconds * 1000);
    }

    function updateScrub(positionSeconds) {
        player.position = Math.round(positionSeconds * 1000);
    }

    function finishScrub(positionSeconds) {
        player.position = Math.round(positionSeconds * 1000);
        scrubbing = false;
        if (resumeAfterScrub)
            player.play();
        resumeAfterScrub = false;
    }

    function refreshPausedFrame() {
        if (!hasSource || player.playbackState === MediaPlayer.PlayingState)
            return;
        primePosition = player.position;
        priming = true;
        player.play();
        primeSafetyTimer.restart();
    }

    function finishPrime() {
        if (!priming)
            return;
        primeSafetyTimer.stop();
        player.pause();
        player.position = primePosition;
        priming = false;
    }

    function openFullscreen() {
        fullscreen = true;
        fullscreenPopup.open();
        Qt.callLater(refreshPausedFrame);
    }

    function closeFullscreen() {
        fullscreenPopup.close();
    }

    onSourceChanged: {
        primeSafetyTimer.stop();
        sourceDetached = false;
        inlineFrameReady = false;
        fullscreenFrameReady = false;
        priming = false;
    }

    Connections {
        target: AppController
        function onSourceReplacementRequested(videoId) {
            if (videoId !== AppController.selectedVideoId)
                return;
            primeSafetyTimer.stop();
            root.priming = false;
            player.stop();
            root.sourceDetached = true;
        }
        function onMediaImportChanged() {
            if (!AppController.mediaImportBusy)
                root.sourceDetached = false;
        }
        function onSelectedVideoChanged() {
            if (!AppController.mediaImportBusy)
                root.sourceDetached = false;
        }
    }


    Component.onDestruction: {
        primeSafetyTimer.stop();
        player.stop();
        player.source = "";
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.video

        VideoOutput {
            id: inlineOutput
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: inlineTransport.top
            fillMode: VideoOutput.PreserveAspectFit
            endOfStreamPolicy: VideoOutput.KeepLastFrame
        }

        Image {
            id: inlineThumbnail
            anchors.fill: inlineOutput
            source: root.thumbnailSource
            sourceSize.width: 960
            sourceSize.height: 540
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            visible: !root.inlineFrameReady && status === Image.Ready
            onStatusChanged: {
                if (status === Image.Error && root.primeWithoutThumbnail && !root.inlineFrameReady
                        && player.mediaStatus === MediaPlayer.LoadedMedia)
                    Qt.callLater(root.refreshPausedFrame)
            }
        }

        PreviewTransport {
            id: inlineTransport
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            position: Number(player.position || 0) / 1000
            duration: Math.max(1, Number(player.duration || 0) / 1000)
            playing: root.playing
            showFullscreen: root.showFullscreen
            showStop: true
            showAudio: true
            canSeek: player.seekable
            canStop: root.hasSource
            muted: root.previewMuted
            onPlaybackToggled: root.togglePlayback()
            onStopRequested: root.stopPlayback()
            onMuteRequested: root.previewMuted = !root.previewMuted
            onScrubStarted: function(position) { root.beginScrub(position); }
            onScrubbed: function(position) { root.updateScrub(position); }
            onScrubFinished: function(position) { root.finishScrub(position); }
            onFullscreenRequested: root.openFullscreen()
        }
    }

    Popup {
        id: fullscreenPopup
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

        onClosed: {
            root.fullscreen = false;
            Qt.callLater(root.refreshPausedFrame);
        }

        contentItem: Item {
            VideoOutput {
                id: fullscreenOutput
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: fullscreenTransport.top
                fillMode: VideoOutput.PreserveAspectFit
                endOfStreamPolicy: VideoOutput.KeepLastFrame
            }

            Image {
                anchors.fill: fullscreenOutput
                source: root.thumbnailSource
                sourceSize.width: 1920
                sourceSize.height: 1080
                fillMode: Image.PreserveAspectFit
                asynchronous: true
                visible: !root.fullscreenFrameReady && status === Image.Ready
            }

            PreviewTransport {
                id: fullscreenTransport
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                position: Number(player.position || 0) / 1000
                duration: Math.max(1, Number(player.duration || 0) / 1000)
                playing: root.playing
                fullscreen: true
                showStop: true
                showAudio: true
                canSeek: player.seekable
                canStop: root.hasSource
                muted: root.previewMuted
                onPlaybackToggled: root.togglePlayback()
                onStopRequested: root.stopPlayback()
                onMuteRequested: root.previewMuted = !root.previewMuted
                onScrubStarted: function(position) { root.beginScrub(position); }
                onScrubbed: function(position) { root.updateScrub(position); }
                onScrubFinished: function(position) { root.finishScrub(position); }
                onFullscreenRequested: root.closeFullscreen()
            }
        }
    }

    Connections {
        target: inlineOutput.videoSink
        enabled: !root.fullscreen

        function onVideoFrameChanged() {
            if (inlineOutput.videoSink.videoSize.width <= 0 || inlineOutput.videoSink.videoSize.height <= 0)
                return;
            root.inlineFrameReady = true;
            root.finishPrime();
        }
    }

    Connections {
        target: fullscreenOutput.videoSink
        enabled: root.fullscreen

        function onVideoFrameChanged() {
            if (fullscreenOutput.videoSink.videoSize.width <= 0 || fullscreenOutput.videoSink.videoSize.height <= 0)
                return;
            root.fullscreenFrameReady = true;
            root.finishPrime();
        }
    }

    DefaultAudioOutput {
        id: previewAudio
        muted: root.previewMuted || root.priming
    }

    MediaPlayer {
        id: player
        source: root.sourceDetached ? "" : root.source
        videoOutput: root.fullscreen ? fullscreenOutput : inlineOutput
        audioOutput: previewAudio

        onMediaStatusChanged: {
            if (mediaStatus === MediaPlayer.LoadedMedia && (root.primeOnLoad || (root.primeWithoutThumbnail
                    && (inlineThumbnail.status === Image.Error || String(root.thumbnailSource || "").length === 0)))) {
                Qt.callLater(root.refreshPausedFrame);
            } else if (mediaStatus === MediaPlayer.EndOfMedia) {
                player.pause();
                player.position = 0;
            }
        }
        onErrorOccurred: root.finishPrime()
    }

    Timer {
        id: primeSafetyTimer
        interval: 750
        repeat: false
        onTriggered: root.finishPrime()
    }
}
