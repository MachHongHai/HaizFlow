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
    readonly property bool fullscreen: fullscreenPopup.visible
    property bool scrubbing: false
    property bool resumeAfterScrub: false
    property bool priming: false
    property bool finishingPrime: false
    property bool initialFrameRequested: false
    property bool sourceDetached: false
    property real primePosition: 0
    property bool showFullscreen: true
    property bool primeOnLoad: false
    property bool primeWithoutThumbnail: false
    property bool previewMuted: false
    property real playbackSpeed: 1
    property real zoomPercent: 100
    readonly property rect frameRect: inlineFrameReady ? inlineOutput.contentRect
        : Qt.rect((inlineThumbnail.width - inlineThumbnail.paintedWidth) / 2,
                  (inlineThumbnail.height - inlineThumbnail.paintedHeight) / 2,
                  inlineThumbnail.paintedWidth, inlineThumbnail.paintedHeight)
    readonly property rect videoRect: inlineViewport.transformedRect(frameRect)
    readonly property alias pictureOverlay: overlay
    readonly property bool hasSource: String(source || "").length > 0
    readonly property bool playing: player.playbackState === MediaPlayer.PlayingState && !priming

    function seekBy(offset) {
        if (!player.seekable)
            return;
        const wanted = Math.round(Math.max(0, Math.min(player.duration, player.position + offset * 1000)));
        if (priming)
            stopPriming();
        player.position = wanted;
        if (!playing && wanted < player.duration)
            Qt.callLater(root.refreshPausedFrame);
    }

    function stopPriming() {
        primeSafetyTimer.stop();
        if (priming) {
            player.pause();
            priming = false;
        }
    }

    function togglePlayback() {
        const wasPlaying = root.playing;
        primeSafetyTimer.stop();
        priming = false;
        if (wasPlaying) {
            player.pause();
            return;
        }
        if (player.mediaStatus === MediaPlayer.EndOfMedia || (player.duration > 0 && player.position >= player.duration))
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
        stopPriming();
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
        else if (player.position < player.duration)
            Qt.callLater(root.refreshPausedFrame);
        resumeAfterScrub = false;
    }

    function refreshPausedFrame() {
        if (!visible || !hasSource || sourceDetached || scrubbing || priming || playing
                || (player.mediaStatus !== MediaPlayer.LoadedMedia && player.mediaStatus !== MediaPlayer.BufferedMedia))
            return false;
        primePosition = player.position;
        priming = true;
        primeSafetyTimer.restart();
        player.play();
        return true;
    }

    function loadInitialFrame() {
        if (inlineFrameReady || initialFrameRequested)
            return;
        if (primeOnLoad || (primeWithoutThumbnail && (inlineThumbnail.status === Image.Error
                || String(thumbnailSource || "").length === 0))) {
            if (refreshPausedFrame())
                initialFrameRequested = true;
        }
    }

    function finishPrime() {
        if (!priming || finishingPrime)
            return;
        finishingPrime = true;
        primeSafetyTimer.stop();
        player.pause();
        if (player.seekable && player.position !== primePosition)
            player.position = primePosition;
        priming = false;
        finishingPrime = false;
    }

    function openFullscreen() {
        fullscreenPopup.open();
    }

    function closeFullscreen() {
        fullscreenPopup.close();
    }

    onSourceChanged: {
        primeSafetyTimer.stop();
        sourceDetached = false;
        inlineFrameReady = false;
        initialFrameRequested = false;
        inlineOutput.clearOutput();
        priming = false;
        zoomPercent = 100;
        if (fullscreenPopup.visible)
            fullscreenPopup.close();
    }
    onVisibleChanged: {
        if (visible)
            Qt.callLater(root.loadInitialFrame);
        else if (fullscreenPopup.visible)
            fullscreenPopup.close();
    }

    Connections {
        target: AppController
        ignoreUnknownSignals: true
        function onSourceReplacementRequested(videoId) {
            if (videoId !== AppController.selectedVideoId)
                return;
            primeSafetyTimer.stop();
            root.priming = false;
            player.stop();
            root.initialFrameRequested = false;
            root.inlineFrameReady = false;
            inlineOutput.clearOutput();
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
        parent: root.fullscreen ? fullscreenHost : root
        anchors.fill: parent
        color: Theme.video

        PreviewViewport {
            id: inlineViewport
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: inlineTransport.top
            zoomPercent: root.zoomPercent
            navigationEnabled: root.hasSource
            onZoomRequested: percent => root.zoomPercent = percent

            VideoOutput {
                id: inlineOutput
                objectName: "sourcePreviewVideoOutput"
                anchors.fill: parent
                fillMode: VideoOutput.PreserveAspectFit
                endOfStreamPolicy: VideoOutput.KeepLastFrame
            }

            Image {
                id: inlineThumbnail
                anchors.fill: parent
                source: root.thumbnailSource
                sourceSize.width: 960
                sourceSize.height: 540
                fillMode: Image.PreserveAspectFit
                asynchronous: true
                visible: !root.inlineFrameReady && status === Image.Ready
                onStatusChanged: {
                    if (status === Image.Error)
                        Qt.callLater(root.loadInitialFrame)
                }
            }
            Item {
                id: overlay
                parent: inlineViewport
                anchors.fill: parent
                z: 1
            }
        }

        PreviewTransport {
            id: inlineTransport
            objectName: "sourcePreviewTransport"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            position: Number(root.priming ? root.primePosition : player.position || 0) / 1000
            duration: Number(player.duration || 0) / 1000
            playing: root.playing
            fullscreen: root.fullscreen
            enabled: root.hasSource && !root.sourceDetached
            showFullscreen: root.showFullscreen
            showStop: true
            showAudio: true
            showSeekSteps: true
            showSpeed: true
            playbackSpeed: root.playbackSpeed
            showZoom: true
            zoomPercent: root.zoomPercent
            canSeek: player.seekable
            canStop: root.hasSource
            muted: root.previewMuted
            onPlaybackToggled: root.togglePlayback()
            onStopRequested: root.stopPlayback()
            onMuteRequested: root.previewMuted = !root.previewMuted
            onScrubStarted: function(position) { root.beginScrub(position); }
            onScrubbed: function(position) { root.updateScrub(position); }
            onScrubFinished: function(position) { root.finishScrub(position); }
            onFullscreenRequested: root.fullscreen ? root.closeFullscreen() : root.openFullscreen()
            onSeekByRequested: offset => root.seekBy(offset)
            onSpeedRequested: speed => root.playbackSpeed = speed
            onZoomRequested: percent => inlineViewport.setZoom(percent)
        }
    }

    Popup {
        id: fullscreenPopup
        objectName: "sourcePreviewFullscreen"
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
    }

    Connections {
        target: inlineOutput.videoSink

        function onVideoFrameChanged() {
            if (!root.hasSource || root.sourceDetached || inlineOutput.videoSink.videoSize.width <= 0
                    || inlineOutput.videoSink.videoSize.height <= 0)
                return;
            root.inlineFrameReady = true;
            root.finishPrime();
        }
    }

    DefaultAudioOutput {
        id: previewAudio
        muted: root.previewMuted || root.priming
    }

    MediaPlayer {
        id: player
        objectName: "sourcePreviewMediaPlayer"
        source: root.sourceDetached ? "" : root.source
        videoOutput: inlineOutput
        audioOutput: previewAudio
        playbackRate: root.playbackSpeed

        onMediaStatusChanged: {
            if (mediaStatus === MediaPlayer.LoadedMedia) {
                Qt.callLater(root.loadInitialFrame);
            } else if (mediaStatus === MediaPlayer.EndOfMedia) {
                if (root.priming)
                    root.finishPrime();
                else
                    player.pause();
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
