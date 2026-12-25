pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "."
import "EditorTimecode.js" as Timecode

AppDialog {
    id: root
    objectName: "timelineTextEditDialog"
    property var draft: null
    property int durationMs: 0
    signal submitted(var draft, string value, int timeMs)

    title: !draft ? "" : draft.kind === "track" ? qsTr("Đổi tên hàng")
        : draft.kind === "point" ? qsTr("Đổi thời điểm chuyển động")
        : draft.id ? qsTr("Sửa mốc ghi chú") : qsTr("Thêm mốc ghi chú")
    preferredWidth: 380

    function edit(request) {
        draft = request;
        nameInput.text = request.name || "";
        timeInput.text = Timecode.label(request.timeMs || 0);
        open();
    }
    function submit() {
        if (!draft)
            return;
        const ms = draft.kind === "track" ? 0 : Timecode.parse(timeInput.text, durationMs);
        if (ms < 0 || (draft.kind !== "point" && !nameInput.text.trim()))
            return;
        const request = draft;
        const value = nameInput.text.trim();
        close();
        submitted(request, value, ms);
    }
    onOpened: {
        const field = draft.kind === "point" ? timeInput : nameInput;
        field.forceActiveFocus(Qt.OtherFocusReason);
        field.selectAll();
    }
    onClosed: draft = null

    AppTextField {
        id: nameInput
        objectName: "timelineTextName"
        Layout.fillWidth: true
        visible: !!root.draft && root.draft.kind !== "point"
        placeholderText: qsTr("Tên")
        Accessible.name: placeholderText
        maximumLength: 120
        onAccepted: root.submit()
    }
    AppTextField {
        id: timeInput
        objectName: "timelineTextTime"
        Layout.fillWidth: true
        visible: !!root.draft && root.draft.kind !== "track"
        placeholderText: qsTr("Thời điểm")
        Accessible.name: placeholderText
        onAccepted: root.submit()
    }
    footerActions: [
        StudioButton {
            text: qsTr("Hủy")
            variant: "ghost"
            onClicked: root.close()
        },
        StudioButton {
            objectName: "timelineTextSave"
            text: qsTr("Lưu")
            variant: "primary"
            enabled: !!root.draft && (root.draft.kind === "point" || !!nameInput.text.trim())
                && (root.draft.kind === "track" || Timecode.parse(timeInput.text, root.durationMs) >= 0)
            onClicked: root.submit()
        }
    ]
}
