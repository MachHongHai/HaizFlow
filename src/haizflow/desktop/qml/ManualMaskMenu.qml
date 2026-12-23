pragma ComponentBehavior: Bound

import QtQuick
import "."

TopBarPopupMenu {
    id: root
    title: qsTr("Thêm vùng phụ đề")
    menuContentWidth: 170
    signal maskRequested(string mode)

    AppMenuItem {
        objectName: "addBlurMaskAction"
        text: qsTr("Làm mờ")
        iconGlyph: IconCatalog.glyph("hide")
        onTriggered: root.maskRequested("blur")
    }
    AppMenuItem {
        objectName: "addPatchMaskAction"
        text: qsTr("Vá nền")
        iconGlyph: IconCatalog.glyph("image")
        onTriggered: root.maskRequested("patch")
    }
}
