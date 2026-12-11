pragma ComponentBehavior: Bound

import QtQuick
import "."

TopBarPopupMenu {
    id: root
    required property string kind
    readonly property string mediaIcon: kind.startsWith("main-") ? "video" : kind
    signal fileRequested(string kind)
    signal libraryRequested(string kind)

    menuContentWidth: 160

    AppMenuItem {
        objectName: "manualInsert" + root.kind + "File"
        text: qsTr("Từ tệp…")
        iconGlyph: IconCatalog.glyph("open")
        leadingIconWithText: true
        onTriggered: root.fileRequested(root.kind)
    }
    AppMenuItem {
        objectName: "manualInsert" + root.kind + "Library"
        text: qsTr("Từ Thư viện…")
        iconGlyph: IconCatalog.glyph("folder")
        leadingIconWithText: true
        onTriggered: root.libraryRequested(root.kind)
    }
}
