pragma ComponentBehavior: Bound
import QtQuick
import "."

TopBarPopupMenu {
    id: root
    property string clipId: ""
    property int clipIndex: -1
    property int clipCount: 0
    property int playheadMs: 0
    property int clipStartMs: 0
    property int clipEndMs: 0
    property bool canSplit: false
    property bool editable: false
    signal commandRequested(string command, string id, int value)
    signal seekRequested(int ms)
    menuContentWidth: 220

    AppMenuItem {
        text: qsTr("Đi tới đầu đoạn")
        iconGlyph: IconCatalog.glyph("chevronLeft")
        enabled: root.clipIndex >= 0
        onTriggered: root.seekRequested(root.clipStartMs)
    }
    AppMenuItem {
        text: qsTr("Đi tới cuối đoạn")
        iconGlyph: IconCatalog.glyph("chevronRight")
        enabled: root.clipIndex >= 0
        onTriggered: root.seekRequested(root.clipEndMs)
    }

    AppMenuItem {
        objectName: "mainTrackDuplicateAction"
        text: qsTr("Nhân bản đoạn")
        iconGlyph: IconCatalog.glyph("copy")
        enabled: root.editable && root.clipCount < 32
        onTriggered: root.commandRequested("duplicate", root.clipId, 0)
    }
    AppMenuItem {
        text: qsTr("Tách tại vị trí phát")
        iconGlyph: IconCatalog.glyph("split")
        enabled: root.editable && root.canSplit
        onTriggered: root.commandRequested("split", root.clipId, root.playheadMs)
    }
    AppMenuItem {
        text: qsTr("Đưa về trước")
        iconGlyph: IconCatalog.glyph("chevronLeft")
        enabled: root.editable && root.clipIndex > 0
        onTriggered: root.commandRequested("move", root.clipId, root.clipIndex - 1)
    }
    AppMenuItem {
        text: qsTr("Đưa về sau")
        iconGlyph: IconCatalog.glyph("chevronRight")
        enabled: root.editable && root.clipIndex >= 0 && root.clipIndex + 1 < root.clipCount
        onTriggered: root.commandRequested("move", root.clipId, root.clipIndex + 1)
    }
    AppMenuItem {
        text: qsTr("Xóa đoạn")
        iconGlyph: IconCatalog.glyph("delete")
        enabled: root.editable && root.clipCount > 1
        onTriggered: root.commandRequested("delete", root.clipId, 0)
    }
}
