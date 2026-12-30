pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

AppSurface {
    id: root
    property BulkSelectionBar selection: null

    visible: !!selection && selection.active
    Layout.fillWidth: true
    padding: Theme.space8
    tone: "muted"
    border.width: 0

    SelectionControls {
        Layout.fillWidth: true
        countText: qsTr("Đã chọn: %1").arg(root.selection ? root.selection.selectedIds.length : 0)
        allSelected: !!root.selection && root.selection.allSelected
        selectEnabled: !!root.selection && root.selection.actionsEnabled && root.selection.eligible.size > 0
        selectObjectName: "bulkSelectionAll"
        onSelectRequested: root.selection.toggleAll()

        StudioButton {
            objectName: "bulkSelectionRemove"
            enabled: !!root.selection && root.selection.actionsEnabled && root.selection.selectedIds.length > 0
            text: root.selection ? root.selection.removeText : ""
            iconName: "delete"
            leadingIconWithText: true
            variant: "danger"
            flat: true
            showToolTip: true
            toolTipText: qsTr("Phím tắt: Delete")
            onClicked: root.selection.requestRemoval()
        }
        StudioButton {
            objectName: "bulkSelectionSecondary"
            visible: !!root.selection && root.selection.secondaryText.length > 0
            enabled: !!root.selection && root.selection.actionsEnabled && root.selection.secondaryEnabled
            text: root.selection ? root.selection.secondaryText : ""
            variant: "primary"
            onClicked: root.selection.secondaryRequested(root.selection.selectedIds)
        }
    }
}
