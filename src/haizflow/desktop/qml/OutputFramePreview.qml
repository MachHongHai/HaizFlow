pragma ComponentBehavior: Bound
import QtQuick
import QtMultimedia
import "."

Item {
    id: root
    property string outputFormat: "keep_ratio"
    property url thumbnailSource: ""
    property bool showThumbnail: false
    property string thumbnailOutputFormat: outputFormat
    property var liveBlurRegions: []
    property bool prepareLiveBlur: false
    property bool waitForLiveBlurBase: false
    property size sourcePixelSize: Qt.size(1920, 1080)
    property bool liveBlurOnVideo: true
    property rect videoSourceFramePercent: Qt.rect(0, 0, 100, 100)
    readonly property bool canCompositeBlur: GraphicsInfo.api !== GraphicsInfo.Software
    readonly property bool usingThumbnail: showThumbnail || (waitForLiveBlurBase && canCompositeBlur)
    readonly property bool thumbnailVisible: usingThumbnail && thumbnail.status === Image.Ready
    readonly property bool activeLiveBlur: canCompositeBlur && liveBlurRegions.length > 0
        && (liveBlurOnVideo || thumbnailVisible)
    readonly property bool waitingForBlurFrame: (waitForLiveBlurBase && (!canCompositeBlur || !thumbnailVisible))
        || (activeLiveBlur && maskBlurPrerequisite.status !== Loader.Ready
            && maskBlurPrerequisite.status !== Loader.Error)
    readonly property string displayFormat: thumbnailVisible ? thumbnailOutputFormat : outputFormat
    readonly property Item frameSource: thumbnailVisible ? thumbnail : video
    readonly property rect frameRect: thumbnailVisible
        ? Qt.rect((thumbnail.width - thumbnail.paintedWidth) / 2,
            (thumbnail.height - thumbnail.paintedHeight) / 2, thumbnail.paintedWidth, thumbnail.paintedHeight)
        : video.contentRect
    property alias videoOutput: video
    property alias videoSink: video.videoSink
    property alias endOfStreamPolicy: video.endOfStreamPolicy
    readonly property bool portrait: displayFormat === "blur_background_9_16"
        || displayFormat === "tiktok_9_16_crop"
    readonly property rect contentRect: portrait
        ? Qt.rect(canvas.x, canvas.y, canvas.width, canvas.height) : frameRect
    function clearOutput() { video.clearOutput(); }

    Item {
        id: canvas
        width: root.portrait ? Math.min(root.width, root.height * 9 / 16) : root.width
        height: root.portrait ? width * 16 / 9 : root.height
        anchors.centerIn: parent
        clip: root.portrait

        Loader {
            objectName: "outputBackgroundLoader"
            anchors.fill: parent
            // This shell only captures a tiny frame. Native blur construction
            // remains guarded/asynchronous inside OutputFrameBackground.
            asynchronous: false
            active: root.visible && root.displayFormat === "blur_background_9_16"
                && root.frameRect.width > 0 && root.frameRect.height > 0
            sourceComponent: Component {
                OutputFrameBackground {
                    sourceItem: maskBlurPrerequisite.status === Loader.Ready ? foreground : root.frameSource
                    sourceRect: root.frameRect
                    videoSink: video.videoSink
                    compositionRevision: root.liveBlurRegions
                }
            }
        }
        Item {
            id: foreground
            anchors.fill: parent
            VideoOutput {
                id: video
                objectName: "outputFrameVideo"
                anchors.fill: parent
                endOfStreamPolicy: VideoOutput.KeepLastFrame
                fillMode: root.outputFormat === "tiktok_9_16_crop"
                    ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
            }
            Rectangle {
                anchors.fill: parent
                visible: root.waitForLiveBlurBase && root.thumbnailVisible
                color: Theme.video
                Accessible.ignored: true
            }
            Image {
                id: thumbnail
                objectName: "outputFrameThumbnail"
                anchors.fill: parent
                source: root.usingThumbnail ? root.thumbnailSource : ""
                sourceSize.width: 960
                sourceSize.height: 540
                fillMode: root.thumbnailOutputFormat === "tiktok_9_16_crop"
                    ? Image.PreserveAspectCrop : Image.PreserveAspectFit
                asynchronous: true
                visible: root.thumbnailVisible
            }
            // Same Qt 6.11 initialization guard as OutputFrameBackground.
            Loader {
                id: maskBlurPrerequisite
                objectName: "outputMaskBlurPrerequisite"
                visible: false
                active: root.visible && root.canCompositeBlur
                    && (root.prepareLiveBlur || root.liveBlurRegions.length > 0)
                asynchronous: true
                source: "qrc:/data/BlurItem.qml"
                width: 0
                height: 0
            }
            Repeater {
                model: root.activeLiveBlur && maskBlurPrerequisite.status === Loader.Ready && root.frameRect.width > 0
                    && root.frameRect.height > 0 ? root.liveBlurRegions.length : 0
                delegate: LiveMaskBlur {
                    required property int index
                    objectName: "resultLiveBlur-" + index
                    sourceItem: root.frameSource
                    frameRect: root.frameRect
                    region: root.liveBlurRegions[index] || ({x_percent: 0, y_percent: 0, width_percent: 0, height_percent: 0})
                    sourceSize: root.sourcePixelSize
                    sourceFramePercent: root.thumbnailVisible ? Qt.rect(0, 0, 100, 100) : root.videoSourceFramePercent
                }
            }
        }
    }
    Rectangle {
        objectName: "outputMaskFrameCover"
        anchors.fill: parent
        visible: root.waitingForBlurFrame
        color: Theme.video
        Accessible.ignored: true
    }
}
