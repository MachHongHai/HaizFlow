pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

RowLayout {
    id: root
    objectName: "bulkSelectionBar"

    property bool active: false
    property bool actionsEnabled: true
    property var sourceModel: null
    property var idsProvider: null
    property bool refreshOnDataChanged: false
    property var availableIds: []
    property string scopeKey: ""
    property string removeText: qsTr("Xóa")
    property string removeTitle: ""
    property string removeMessage: ""
    property string secondaryText: ""
    property bool secondaryEnabled: false
    property var marks: new Set()
    readonly property var eligible: new Set(availableIds)
    readonly property var selectedIds: Array.from(marks)
    readonly property bool allSelected: eligible.size > 0 && marks.size === eligible.size

    signal removalConfirmed(var ids, string scope)
    signal secondaryRequested(var ids)

    spacing: Theme.space8

    function refresh() {
        if (root.idsProvider)
            root.availableIds = root.idsProvider();
    }
    function finish() {
        confirmation.close();
        root.active = false;
    }
    function includes(id) { return root.marks.has(id); }
    function canSelect(id) { return root.eligible.has(id); }
    function requestRemoval() {
        if (!root.visible || !root.active || !root.actionsEnabled || root.marks.size === 0 || confirmation.visible)
            return false;
        confirmation.ids = root.selectedIds;
        confirmation.scope = root.scopeKey;
        confirmation.open();
        return true;
    }
    function handleDelete(event) {
        event.accepted = false;
        if (event.isAutoRepeat || event.modifiers !== Qt.NoModifier)
            return;
        const focused = root.Window.window ? root.Window.window.activeFocusItem : null;
        if (focused && typeof focused.cursorPosition === "number" && typeof focused.selectedText === "string")
            return;
        event.accepted = root.requestRemoval();
    }
    function toggle(id) {
        if (!root.eligible.has(id))
            return;
        const next = new Set(root.marks);
        if (!next.delete(id))
            next.add(id);
        root.marks = next;
    }
    function toggleAll() {
        root.marks = root.allSelected ? new Set() : new Set(root.eligible);
    }

    Component.onCompleted: refresh()
    onSourceModelChanged: refresh()
    onScopeKeyChanged: {
        finish();
        refresh();
    }
    onActiveChanged: { if (!active) marks = new Set(); }
    onEligibleChanged: {
        const current = Array.from(marks).filter(id => eligible.has(id));
        if (current.length !== marks.size)
            marks = new Set(current);
    }

    Connections {
        target: root.idsProvider ? root.sourceModel : null
        function onModelReset() { root.refresh(); }
        function onRowsInserted() { root.refresh(); }
        function onRowsRemoved() { root.refresh(); }
        function onLayoutChanged() { root.refresh(); }
        function onDataChanged() { if (root.refreshOnDataChanged) Qt.callLater(root.refresh); }
    }

    StudioButton {
        id: modeButton
        objectName: root.active ? "bulkSelectionDone" : "bulkSelectionStart"
        readonly property string browseLabel: qsTr("Chọn")
        readonly property string selectionLabel: qsTr("Xong")
        Layout.minimumWidth: Math.ceil(Math.max(metrics.advanceWidth(browseLabel),
            metrics.advanceWidth(selectionLabel)) + leftPadding + rightPadding)
        enabled: root.active || (root.actionsEnabled && root.eligible.size > 0)
        text: root.active ? selectionLabel : browseLabel
        variant: "secondary"
        onClicked: {
            modeButton.forceActiveFocus();
            if (root.active) {
                root.finish();
                return;
            }
            root.refresh();
            root.active = root.eligible.size > 0;
        }

        FontMetrics { id: metrics; font: modeButton.font }
    }

    AppDialog {
        id: confirmation
        objectName: "bulkRemovalDialog"
        property var ids: []
        property string scope: ""
        readonly property bool scopeValid: scope === root.scopeKey && ids.length > 0
            && ids.every(id => root.canSelect(id))
        title: root.removeTitle.arg(ids.length)
        preferredWidth: 440

        Text {
            Layout.fillWidth: true
            text: confirmation.scopeValid ? root.removeMessage : qsTr("Danh sách đã thay đổi. Hãy đóng và chọn lại.")
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
        }
        footerActions: [
            StudioButton { text: qsTr("Hủy"); variant: "ghost"; onClicked: confirmation.close() },
            StudioButton {
                objectName: "bulkRemovalConfirm"
                text: root.removeText
                variant: "danger"
                enabled: root.actionsEnabled && confirmation.scopeValid
                onClicked: root.removalConfirmed(confirmation.ids, confirmation.scope)
            }
        ]
    }
}
