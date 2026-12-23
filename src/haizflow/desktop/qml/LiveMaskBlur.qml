pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Effects

Item {
    id: root
    required property Item sourceItem
    required property rect frameRect
    required property var region
    required property size sourceSize
    required property rect sourceFramePercent

    readonly property real sourceWidth: Math.max(2, sourceSize.width)
    readonly property real sourceHeight: Math.max(2, sourceSize.height)
    readonly property real sourceX: frameRect.x + frameRect.width * sourceFramePercent.x / 100
    readonly property real sourceY: frameRect.y + frameRect.height * sourceFramePercent.y / 100
    readonly property real sx: frameRect.width * sourceFramePercent.width / (100 * sourceWidth)
    readonly property real sy: frameRect.height * sourceFramePercent.height / (100 * sourceHeight)
    readonly property int pixelLeft: Math.max(0, Math.floor(sourceWidth * region.x_percent / 200) * 2)
    readonly property int pixelTop: Math.max(0, Math.floor(sourceHeight * region.y_percent / 200) * 2)
    readonly property int pixelRight: Math.min(sourceWidth, Math.ceil(sourceWidth * (region.x_percent + region.width_percent) / 200) * 2)
    readonly property int pixelBottom: Math.min(sourceHeight, Math.ceil(sourceHeight * (region.y_percent + region.height_percent) / 200) * 2)
    readonly property int shortEdge: Math.min(pixelRight - pixelLeft, pixelBottom - pixelTop)
    readonly property real strength: Math.max(10, Math.min(200, Number(region.blur_strength ?? 100))) / 100
    readonly property int paddingPixels: 2 * Math.ceil(
        Math.max(4, Math.min(96, Math.round(shortEdge * 0.55))) * Math.max(1, strength) / 2)
    readonly property rect sampleRect: {
        const x1 = Math.max(frameRect.x, sourceX + (pixelLeft - paddingPixels) * sx);
        const y1 = Math.max(frameRect.y, sourceY + (pixelTop - paddingPixels) * sy);
        const x2 = Math.min(frameRect.x + frameRect.width, sourceX + (pixelRight + paddingPixels) * sx);
        const y2 = Math.min(frameRect.y + frameRect.height, sourceY + (pixelBottom + paddingPixels) * sy);
        return Qt.rect(x1, y1, Math.max(0, x2 - x1), Math.max(0, y2 - y1));
    }
    readonly property real textureScale: Math.min(1, 720 / Math.max(1, sampleRect.width, sampleRect.height))
    readonly property real radius: Math.max(1, Math.max(3, Math.min(64, Math.round(shortEdge * 0.18)))
        * Math.min(sx, sy) * textureScale * 2) * strength

    x: Math.max(frameRect.x, sourceX + pixelLeft * sx)
    y: Math.max(frameRect.y, sourceY + pixelTop * sy)
    width: Math.max(0, Math.min(frameRect.x + frameRect.width, sourceX + pixelRight * sx) - x)
    height: Math.max(0, Math.min(frameRect.y + frameRect.height, sourceY + pixelBottom * sy) - y)
    clip: true
    visible: width > 0 && height > 0

    ShaderEffectSource {
        id: sample
        sourceItem: root.sourceItem
        sourceRect: root.sampleRect
        textureSize: Qt.size(Math.max(1, Math.ceil(sourceRect.width * root.textureScale)),
            Math.max(1, Math.ceil(sourceRect.height * root.textureScale)))
        width: root.sampleRect.width
        height: root.sampleRect.height
        visible: false
        live: true
        smooth: true
    }
    MultiEffect {
        x: root.sampleRect.x - root.x
        y: root.sampleRect.y - root.y
        width: root.sampleRect.width
        height: root.sampleRect.height
        source: sample
        autoPaddingEnabled: false
        blurEnabled: true
        blur: Math.min(1, root.radius / 48)
        blurMax: 48
        blurMultiplier: Math.max(0, root.radius / 48 - 1)
    }
}
