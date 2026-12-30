import QtQuick
import QtQuick.Layouts
import "."

RowLayout {
    id: root

    required property var catalog
    required property int productIndex
    required property bool hasVideo
    signal openFinished(bool success)
    signal actionFocused()

    spacing: Theme.space4
    visible: hasVideo
    onProductIndexChanged: copiedFeedback.stop()

    StudioButton {
        objectName: "shopVideoOpenButton"
        Layout.fillWidth: true
        compact: true
        iconName: "play"
        leadingIconWithText: true
        text: qsTr("Xem video")
        Accessible.name: qsTr("Mở video trên TikTok")
        onClicked: root.openFinished(root.catalog.openVideo(root.productIndex))
        onActiveFocusChanged: if (activeFocus) root.actionFocused()
    }

    IconButton {
        objectName: "shopVideoCopyButton"
        controlSize: UiMetrics.compactControlHeight
        glyph: IconCatalog.glyph(copiedFeedback.running ? "success" : "copy")
        showToolTip: true
        toolTipText: copiedFeedback.running ? qsTr("Đã sao chép liên kết video") : qsTr("Sao chép liên kết video")
        Accessible.name: toolTipText
        onClicked: if (root.catalog.copyVideo(root.productIndex)) copiedFeedback.restart()
        onActiveFocusChanged: if (activeFocus) root.actionFocused()
    }

    Timer {
        id: copiedFeedback
        interval: 1600
    }
}
