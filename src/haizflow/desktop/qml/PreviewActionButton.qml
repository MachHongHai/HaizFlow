import QtQuick
import "."

StudioIconButton {
    id: root
    required property string actionKind
    property bool active: false
    iconName: {
        switch (root.actionKind) {
        case "playback": return root.active ? "pause" : "play";
        case "audio": return root.active ? "muted" : "volume";
        case "fullscreen": return root.active ? "exitFullscreen" : "fullscreen";
        default: return root.actionKind;
        }
    }
    toolTipText: {
        switch (root.actionKind) {
        case "playback": return root.active ? qsTr("Tạm dừng") : qsTr("Phát");
        case "audio": return root.active ? qsTr("Bật tiếng xem trước") : qsTr("Chỉ tắt tiếng xem trước");
        case "fullscreen": return root.active ? qsTr("Thoát toàn màn hình") : qsTr("Xem toàn màn hình");
        case "stop": return qsTr("Dừng");
        case "zoomIn": return qsTr("Phóng to khung xem");
        case "zoomOut": return qsTr("Thu nhỏ khung xem");
        default: return "";
        }
    }
    tone: root.actionKind === "playback" ? "selected" : "ghost"
    showToolTip: true
}
