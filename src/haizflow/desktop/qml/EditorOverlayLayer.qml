pragma ComponentBehavior: Bound

import QtQuick
import QtMultimedia
import "."
import "TimelineViewport.js" as TimelineViewport

Item {
    id: root

    property rect videoRect: Qt.rect(0, 0, 0, 0)
    property var overlays: []
    property var visualTrackOrder: []
    readonly property alias stackCanvas: canvas
    property var selectedClipIds: []
    property real timeSeconds: 0
    property bool playing: false
    property real playbackRate: 1
    property bool interactive: true
    property bool imageEditingEnabled: false
    property bool centerGuidesEnabled: false
    property bool guideX: false
    property bool guideY: false
    // Only the currently visible result surface may own video decoders.  The
    // compare view and fullscreen view both instantiate this component, so
    // using visibility alone would leave duplicate MediaPlayer instances
    // alive underneath a popup.
    property bool mediaActive: true
    readonly property bool liveMediaActive: mediaActive && visible
    readonly property bool hasManualImages: overlays.some(clip => /^manual-(image|video)-/.test(String(clip.track_id || "")))

    signal clipSelected(string clipId)
    signal imagePositionEdited(string clipId, real xPercent, real yPercent)
    signal imageTransformEdited(string clipId, var patch)

    function trackDepth(trackId) {
        const index = visualTrackOrder.indexOf(trackId);
        return index >= 0 ? index * 2 : trackId === "subtitles" ? -2 : trackId === "overlays" ? -1 : visualTrackOrder.length * 2;
    }

    function syncOverlays() {
        const entries = [];
        for (let index = 0; index < overlays.length; ++index) {
            const clipId = String(overlays[index].clip_id || "");
            if (clipId !== "watermark-1")
                entries.push({entryKey: clipId, entryIndex: index});
        }
        TimelineViewport.sync(visibleOverlays, entries);
    }
    onOverlaysChanged: syncOverlays()
    Component.onCompleted: syncOverlays()
    ListModel { id: visibleOverlays }

    Item {
        id: canvas
        x: root.videoRect.x
        y: root.videoRect.y
        width: root.videoRect.width
        height: root.videoRect.height
        clip: root.hasManualImages

        Rectangle {
            visible: root.guideX
            x: Math.round(parent.width / 2)
            width: 1
            height: parent.height
            color: Theme.focus
            z: root.visualTrackOrder.length * 2 + 4
            Accessible.ignored: true
        }
        Rectangle {
            visible: root.guideY
            y: Math.round(parent.height / 2)
            width: parent.width
            height: 1
            color: Theme.focus
            z: root.visualTrackOrder.length * 2 + 4
            Accessible.ignored: true
        }
        Repeater {
            model: visibleOverlays

            delegate: Item {
                id: overlay
                required property int entryIndex
                readonly property var modelData: root.overlays[entryIndex] || ({})
                readonly property string clipId: String(modelData.clip_id || "")
                readonly property bool manualImage: /^manual-(image|video)-/.test(String(modelData.track_id || ""))
                readonly property bool transformable: manualImage || TimelineViewport.isTitleTrack(modelData.track_id)
                objectName: "editorOverlay-" + clipId
                readonly property var transformData: modelData.transform || ({})
                readonly property var entrancePose: modelData.entrancePose || ({})
                readonly property real effectScale: Number(entrancePose.scale ?? 1)
                readonly property point effectOffset: Qt.point(Number(entrancePose.dx ?? 0), Number(entrancePose.dy ?? 0))
                readonly property bool selected: root.selectedClipIds.indexOf(clipId) >= 0
                readonly property bool handlesVisible: root.selectedClipIds[0] === clipId && transformable && root.interactive
                    && root.imageEditingEnabled && !root.playing && width > 0 && height > 0
                property var handleDraft: null
                readonly property var pose: handleDraft || ({})
                readonly property real ratioX: Math.max(0.01, Number(
                    pose.scale_x_percent ?? transformData.scale_x_percent ?? 100) / 100) * effectScale
                readonly property real ratioY: Math.max(0.01, Number(
                    pose.scale_x_percent ?? transformData.scale_y_percent ?? 100) / 100) * effectScale
                onHandlesVisibleChanged: if (!handlesVisible) handleDraft = null
                readonly property Item loadedItem: contentLoader.item as Item
                readonly property real cropLeft: Math.max(0, Math.min(95,
                    Number(transformData.crop_left_percent || 0)))
                readonly property real cropRight: Math.max(0, Math.min(95 - cropLeft,
                    Number(transformData.crop_right_percent || 0)))
                readonly property real cropTop: Math.max(0, Math.min(95,
                    Number(transformData.crop_top_percent || 0)))
                readonly property real cropBottom: Math.max(0, Math.min(95 - cropTop,
                    Number(transformData.crop_bottom_percent || 0)))
                readonly property real cropWidthRatio: Math.max(0.05,
                    (100 - cropLeft - cropRight) / 100)
                readonly property real cropHeightRatio: Math.max(0.05,
                    (100 - cropTop - cropBottom) / 100)
                width: manualImage ? (loadedItem ? loadedItem.implicitWidth : 0)
                    : Math.max(28, loadedItem ? loadedItem.implicitWidth : 120)
                height: manualImage ? (loadedItem ? loadedItem.implicitHeight : 0)
                    : Math.max(24, loadedItem ? loadedItem.implicitHeight : 68)
                x: canvas.width * (hitArea.moved ? hitArea.draftX
                    : Number(pose.position_x_percent ?? transformData.position_x_percent ?? 50)) / 100 - width / 2
                    + canvas.width * effectOffset.x / 100
                y: canvas.height * (hitArea.moved ? hitArea.draftY
                    : Number(pose.position_y_percent ?? transformData.position_y_percent ?? 50)) / 100 - height / 2
                    + canvas.height * effectOffset.y / 100
                z: root.trackDepth(modelData.track_id)
                    + entryIndex / (root.overlays.length + 1)
                rotation: Number(pose.rotation_degrees ?? transformData.rotation_degrees ?? 0)
                    + Number(entrancePose.rotation ?? 0)
                transformOrigin: Item.Center
                transform: Scale {
                    origin.x: overlay.width / 2
                    origin.y: overlay.height / 2
                    xScale: overlay.ratioX
                    yScale: overlay.ratioY
                }

                Loader {
                    id: contentLoader
                    anchors.centerIn: parent
                    opacity: Math.max(0, Math.min(1, Number(overlay.pose.opacity_percent ?? overlay.transformData.opacity_percent ?? 100) / 100))
                        * Number(overlay.entrancePose.alpha ?? 1)
                    sourceComponent: String(overlay.modelData.kind || "") === "text"
                        ? textComponent : String(overlay.modelData.kind || "") === "image"
                            ? imageComponent : videoComponent
                }

                Component {
                    id: textComponent
                    Item {
                        id: textOverlay
                        readonly property var styleData: overlay.modelData.style || ({})
                        readonly property bool subtitle: String(styleData.target_type || "") === "subtitle"
                        readonly property var captionFont: subtitle
                            ? AppController.subtitleFontSpecForStyle(String(overlay.modelData.name || ""), AppController.manualVoiceLanguage, String(styleData.font_family || "Bangers"))
                            : ({})
                        readonly property var spriteData: overlay.modelData.sprite || ({})
                        readonly property bool hasSprite: String(spriteData.sourceUrl || "").length > 0
                        readonly property real referenceScale: canvas.height / Math.max(1,
                            Number(overlay.modelData.referenceHeight || 1080))
                        readonly property real displayFontSize: Math.max(6,
                            Number(styleData.font_size || 60)
                            * referenceScale)
                        readonly property real padding: Math.max(0,
                            Number(styleData.background_padding || 0)
                            * referenceScale)
                        implicitWidth: hasSprite
                            ? Math.max(1, Number(spriteData.width || 1) * referenceScale)
                            : Math.max(80, canvas.width
                                * Number(styleData.max_width_percent || 72) / 100)
                        implicitHeight: hasSprite
                            ? Math.max(1, Number(spriteData.height || 1) * referenceScale)
                            : overlayText.contentHeight + 2 * padding
                        width: implicitWidth
                        height: implicitHeight

                        Image {
                            anchors.fill: parent
                            visible: textOverlay.hasSprite
                            source: textOverlay.spriteData.sourceUrl || ""
                            sourceSize: Qt.size(
                                Number(textOverlay.spriteData.width || 1),
                                Number(textOverlay.spriteData.height || 1))
                            fillMode: Image.Stretch
                            asynchronous: true
                            mipmap: true
                        }

                        Rectangle {
                            anchors.fill: parent
                            visible: !textOverlay.hasSprite
                                && Number(textOverlay.styleData.background_opacity_percent || 0) > 0
                            color: String(textOverlay.styleData.background_color || "#000000")
                            opacity: Number(textOverlay.styleData.background_opacity_percent || 0) / 100
                            radius: Number(textOverlay.styleData.background_radius || 0)
                                * canvas.height / Math.max(1,
                                    Number(overlay.modelData.referenceHeight || 1080))
                        }

                        Text {
                            id: overlayText
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: textOverlay.padding
                            anchors.rightMargin: textOverlay.padding
                            text: String(overlay.modelData.name || "")
                            visible: !textOverlay.hasSprite
                            color: String(textOverlay.styleData.text_color || "#FFFFFF")
                            font.family: textOverlay.subtitle ? String(textOverlay.captionFont.family)
                                : String(textOverlay.styleData.font_family || "Bangers")
                            font.pixelSize: textOverlay.displayFontSize
                                * (textOverlay.subtitle ? Number(textOverlay.captionFont.scale || 1) : 1)
                            font.weight: textOverlay.subtitle
                                ? Math.max(Number(textOverlay.captionFont.weight || 400), Number(textOverlay.styleData.font_weight || 400))
                                : Number(textOverlay.styleData.font_weight || 400)
                            font.italic: Boolean(textOverlay.styleData.italic)
                            font.capitalization: Boolean(textOverlay.styleData.uppercase)
                                ? Font.AllUppercase : Font.MixedCase
                            font.letterSpacing: Number(textOverlay.styleData.letter_spacing || 0)
                                * canvas.height / Math.max(1,
                                    Number(overlay.modelData.referenceHeight || 1080))
                            lineHeightMode: Text.ProportionalHeight
                            lineHeight: Number(textOverlay.styleData.line_spacing || 1)
                            horizontalAlignment: String(textOverlay.styleData.alignment || "center") === "left"
                                ? Text.AlignLeft
                                : String(textOverlay.styleData.alignment || "center") === "right"
                                    ? Text.AlignRight : Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            wrapMode: Text.Wrap
                            maximumLineCount: Number(textOverlay.styleData.max_lines || 20)
                            elide: Text.ElideNone
                            style: Number(textOverlay.styleData.outline_width || 0) > 0
                                ? Text.Outline : Text.Normal
                            styleColor: String(textOverlay.styleData.outline_color || "#000000")
                            textFormat: Text.PlainText
                        }
                    }
                }

                Component {
                    id: imageComponent
                    Item {
                        id: imageOverlay
                        readonly property var asset: overlay.modelData.asset || ({})
                        implicitWidth: overlay.manualImage ? canvas.width * 0.20 : Math.max(80, canvas.width * 0.2)
                        implicitHeight: implicitWidth * (overlay.manualImage
                            ? Math.max(1, Number(asset.height || 1)) / Math.max(1, Number(asset.width || 1))
                            : overlayImage.sourceSize.height > 0
                            ? overlayImage.sourceSize.height
                                / Math.max(1, overlayImage.sourceSize.width)
                                * overlay.cropHeightRatio / overlay.cropWidthRatio
                            : overlay.cropHeightRatio / overlay.cropWidthRatio)
                        width: implicitWidth
                        height: implicitHeight

                        Image {
                            id: overlayImage
                            anchors.fill: parent
                            source: overlay.modelData.asset
                                ? overlay.modelData.asset.sourceUrl : ""
                            fillMode: Image.PreserveAspectFit
                            sourceClipRect: sourceSize.width > 0 && sourceSize.height > 0
                                ? Qt.rect(
                                    sourceSize.width * overlay.cropLeft / 100,
                                    sourceSize.height * overlay.cropTop / 100,
                                    sourceSize.width * overlay.cropWidthRatio,
                                    sourceSize.height * overlay.cropHeightRatio)
                                : Qt.rect(0, 0, 0, 0)
                            asynchronous: true
                            mipmap: true
                        }
                    }
                }

                Component {
                    id: videoComponent
                    Item {
                        id: videoOverlay
                        readonly property var assetData: overlay.modelData.asset || ({})
                        readonly property real sourceAspect: Number(assetData.width || 0) > 0
                            && Number(assetData.height || 0) > 0
                            ? Number(assetData.height) / Number(assetData.width) : 9 / 16
                        implicitWidth: overlay.manualImage ? canvas.width * 0.28 : Math.max(120, canvas.width * 0.28)
                        implicitHeight: implicitWidth * sourceAspect
                            * overlay.cropHeightRatio / overlay.cropWidthRatio
                        width: implicitWidth
                        height: implicitHeight
                        clip: true

                        readonly property int sourceInMs: Number(
                            overlay.modelData.source_in_ms || 0)
                        readonly property int timelineStartMs: Number(overlay.modelData.start_ms || 0)
                        readonly property int sourceOutMs: Number(
                            overlay.modelData.source_out_ms || 0)
                        readonly property int sourceDurationMs: Math.max(0,
                            sourceOutMs - sourceInMs)
                        property bool priming: false
                        onTimelineStartMsChanged: Qt.callLater(() => videoOverlay.synchronize(true))
                        onSourceInMsChanged: Qt.callLater(() => videoOverlay.synchronize(true))

                        function desiredPositionMs() {
                            let localMs = Math.max(0,
                                root.timeSeconds * 1000
                                - timelineStartMs);
                            if (Boolean(overlay.modelData.loop)
                                    && sourceDurationMs > 0)
                                localMs %= sourceDurationMs;
                            else if (sourceDurationMs > 0)
                                localMs = Math.min(localMs, sourceDurationMs);
                            return Math.round(sourceInMs + localMs);
                        }

                        function synchronize(force) {
                            if (!root.liveMediaActive || !overlayVideoPlayer.seekable)
                                return;
                            const desired = desiredPositionMs();
                            // The two Qt players report position at different times. Keep
                            // playback continuous through small clock differences.
                            if (Math.abs(overlayVideoPlayer.position - desired) > (force ? 0 : 450))
                                overlayVideoPlayer.position = desired;
                        }

                        VideoOutput {
                            id: overlayVideoOutput
                            objectName: "timelineOverlayVideoOutput"
                            x: -videoOverlay.width * overlay.cropLeft
                                / 100 / overlay.cropWidthRatio
                            y: -videoOverlay.height * overlay.cropTop
                                / 100 / overlay.cropHeightRatio
                            width: videoOverlay.width / overlay.cropWidthRatio
                            height: videoOverlay.height / overlay.cropHeightRatio
                            fillMode: VideoOutput.PreserveAspectFit
                        }
                        Connections {
                            target: overlayVideoOutput.videoSink
                            enabled: videoOverlay.priming
                            function onVideoFrameChanged() { videoOverlay.finishPriming(); }
                        }
                        Timer {
                            id: primeTimeout
                            interval: 600
                            onTriggered: videoOverlay.finishPriming()
                        }
                        function finishPriming() {
                            priming = false;
                            primeTimeout.stop();
                            if (!root.playing && root.liveMediaActive)
                                overlayVideoPlayer.pause();
                        }
                        MediaPlayer {
                            id: overlayVideoPlayer
                            source: root.liveMediaActive && overlay.modelData.asset
                                ? overlay.modelData.asset.sourceUrl : ""
                            videoOutput: overlayVideoOutput
                            audioOutput: null
                            playbackRate: root.playbackRate
                            loops: overlay.modelData.loop ? MediaPlayer.Infinite : 1
                            onMediaStatusChanged: {
                                // BufferedMedia can follow play() or a seek. Seeking again
                                // here restarts buffering before the next frame can arrive.
                                if (mediaStatus === MediaPlayer.LoadedMedia) {
                                    videoOverlay.synchronize(true);
                                    if (root.liveMediaActive && root.playing) {
                                        play();
                                    } else if (overlay.manualImage && root.liveMediaActive) {
                                        videoOverlay.priming = true;
                                        primeTimeout.restart();
                                        play();
                                    }
                                }
                            }
                        }
                        Connections {
                            target: root
                            function onPlayingChanged() {
                                if (!root.liveMediaActive) {
                                    overlayVideoPlayer.stop();
                                } else if (root.playing) {
                                    videoOverlay.synchronize(true);
                                    overlayVideoPlayer.play();
                                } else {
                                    overlayVideoPlayer.pause();
                                    videoOverlay.synchronize(true);
                                }
                            }
                            function onTimeSecondsChanged() {
                                videoOverlay.synchronize(!root.playing);
                            }
                            function onLiveMediaActiveChanged() {
                                if (!root.liveMediaActive)
                                    overlayVideoPlayer.stop();
                                else
                                    videoOverlay.synchronize(true);
                            }
                        }
                        Component.onDestruction: overlayVideoPlayer.stop()
                    }
                }

                Rectangle {
                    visible: overlay.selected && !overlay.handlesVisible && (!overlay.manualImage || !root.playing)
                    anchors.fill: parent
                    anchors.margins: -5
                    color: "transparent"
                    border.width: 1
                    border.color: Theme.selectionStroke
                    radius: Theme.radiusTiny
                }

                MouseArea {
                    id: hitArea
                    anchors.fill: parent
                    anchors.margins: -8
                    enabled: root.interactive
                    hoverEnabled: true
                    cursorShape: overlay.transformable && root.imageEditingEnabled ? Qt.SizeAllCursor : Qt.PointingHandCursor
                    preventStealing: true
                    property point pressPoint
                    property real initialX
                    property real initialY
                    property real draftX
                    property real draftY
                    property bool moved: false
                    onPressed: function(mouse) {
                        pressPoint = mapToItem(canvas, mouse.x, mouse.y);
                        initialX = Number(overlay.transformData.position_x_percent ?? 50);
                        initialY = Number(overlay.transformData.position_y_percent ?? 50);
                        root.clipSelected(overlay.clipId);
                    }
                    onPositionChanged: function(mouse) {
                        if (!pressed || !overlay.transformable || !root.imageEditingEnabled
                                || canvas.width <= 0 || canvas.height <= 0)
                            return;
                        const point = mapToItem(canvas, mouse.x, mouse.y);
                        const dx = point.x - pressPoint.x;
                        const dy = point.y - pressPoint.y;
                        if (!moved && Math.abs(dx) + Math.abs(dy) < 4)
                            return;
                        draftX = Math.max(0, Math.min(100, initialX + dx * 100 / canvas.width));
                        draftY = Math.max(0, Math.min(100, initialY + dy * 100 / canvas.height));
                        const snap = root.centerGuidesEnabled && (mouse.modifiers & Qt.AltModifier) === 0;
                        root.guideX = snap && Math.abs(draftX - 50) * canvas.width / 100 <= 6;
                        root.guideY = snap && Math.abs(draftY - 50) * canvas.height / 100 <= 6;
                        if (root.guideX)
                            draftX = 50;
                        if (root.guideY)
                            draftY = 50;
                        moved = true;
                    }
                    onReleased: {
                        if (moved && root.imageEditingEnabled)
                            root.imagePositionEdited(overlay.clipId, draftX, draftY);
                        moved = false;
                        root.guideX = false;
                        root.guideY = false;
                    }
                    onCanceled: {
                        moved = false;
                        root.guideX = false;
                        root.guideY = false;
                    }
                }

                Loader {
                    parent: root
                    objectName: "editorTransformFrame-" + overlay.clipId
                    active: overlay.handlesVisible
                    visible: active
                    width: overlay.width * overlay.ratioX
                    height: overlay.height * overlay.ratioY
                    x: canvas.x + overlay.x + (overlay.width - width) / 2
                    y: canvas.y + overlay.y + (overlay.height - height) / 2
                    rotation: overlay.rotation
                    z: 2
                    sourceComponent: ManualVisualTransformFrame {
                        coordinateSpace: canvas
                        centerInCanvas: Qt.point(overlay.x + overlay.width / 2, overlay.y + overlay.height / 2)
                        positionOffset: overlay.effectOffset
                        angle: Number(overlay.transformData.rotation_degrees ?? 0)
                        sizePercent: Number(overlay.transformData.scale_x_percent ?? 100)
                        onDraftChanged: patch => { overlay.handleDraft = patch; }
                        onCommitted: patch => {
                            if (overlay.handlesVisible)
                                root.imageTransformEdited(overlay.clipId, patch);
                        }
                    }
                }
            }
        }
    }
}
