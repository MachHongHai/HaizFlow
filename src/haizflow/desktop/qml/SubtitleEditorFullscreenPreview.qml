import QtQuick
import QtMultimedia
import "."

Rectangle {
    id: root

    property real position: 0
    property real duration: 0
    property bool playing: false
    property bool canSeek: true
    property bool muted: false
    property real playbackSpeed: 1
    property real zoomPercent: 100
    property url thumbnailSource: ""
    property bool previewReady: false
    property alias videoOutput: fullscreenVideoOutput

    signal playbackToggled()
    signal scrubStarted(real position)
    signal scrubbed(real position)
    signal scrubFinished(real position)
    signal closeRequested()
    signal seekByRequested(real offset)
    signal speedRequested(real speed)
    signal zoomRequested(real percent)
    signal muteRequested()
    signal stopRequested()

    color: Theme.video

    PreviewViewport {
        id: viewport
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: transport.top
        anchors.margins: Theme.space12
        zoomPercent: root.zoomPercent
        onZoomRequested: percent => root.zoomRequested(percent)

        VideoOutput {
            id: fullscreenVideoOutput
            anchors.fill: parent
            fillMode: VideoOutput.PreserveAspectFit
        }

        Image {
            anchors.fill: parent
            source: root.thumbnailSource
            sourceSize.width: 1280
            sourceSize.height: 720
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            visible: !root.previewReady && status === Image.Ready
            z: 1
        }
    }

    PreviewTransport {
        id: transport
        objectName: "subtitleReviewFullscreenTransport"
        z: 2
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        position: root.position
        duration: root.duration
        playing: root.playing
        canSeek: root.canSeek
        canStop: root.canSeek
        showStop: true
        showAudio: true
        muted: root.muted
        showSeekSteps: true
        showSpeed: true
        playbackSpeed: root.playbackSpeed
        showZoom: true
        zoomPercent: root.zoomPercent
        fullscreen: true
        onPlaybackToggled: root.playbackToggled()
        onScrubStarted: function(value) { root.scrubStarted(value) }
        onScrubbed: function(value) { root.scrubbed(value) }
        onScrubFinished: function(value) { root.scrubFinished(value) }
        onFullscreenRequested: root.closeRequested()
        onSeekByRequested: offset => root.seekByRequested(offset)
        onSpeedRequested: speed => root.speedRequested(speed)
        onZoomRequested: percent => viewport.setZoom(percent)
        onMuteRequested: root.muteRequested()
        onStopRequested: root.stopRequested()
    }
}
