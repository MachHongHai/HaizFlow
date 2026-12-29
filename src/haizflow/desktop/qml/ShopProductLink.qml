import QtQuick
import QtQuick.Layouts
import "."

RowLayout {
    id: root

    required property string productName
    required property string link
    signal actionFocused

    visible: link.length > 0
    spacing: Theme.space4
    onLinkChanged: copiedFeedback.stop()

    AppTextField {
        id: linkField
        objectName: "shopProductLinkField"
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.preferredWidth: 0
        implicitHeight: UiMetrics.compactControlHeight
        leftPadding: Theme.space8
        rightPadding: Theme.space8
        text: root.link
        readOnly: true
        accessibleName: qsTr("Link sản phẩm %1").arg(root.productName)
        onActiveFocusChanged: if (activeFocus) root.actionFocused()
    }

    IconButton {
        objectName: "shopProductCopyButton"
        controlSize: UiMetrics.compactControlHeight
        glyph: IconCatalog.glyph(copiedFeedback.running ? "success" : "copy")
        tone: copiedFeedback.running ? "selected" : "ghost"
        showToolTip: true
        toolTipText: copiedFeedback.running ? qsTr("Đã chép") : qsTr("Sao chép")
        Accessible.name: copiedFeedback.running ? qsTr("Đã sao chép link %1").arg(root.productName)
            : qsTr("Sao chép link %1").arg(root.productName)
        onClicked: {
            linkField.selectAll();
            linkField.copy();
            linkField.deselect();
            linkField.cursorPosition = 0;
            copiedFeedback.restart();
        }
        onActiveFocusChanged: if (activeFocus) root.actionFocused()
    }

    Timer {
        id: copiedFeedback
        interval: 1600
    }
}
