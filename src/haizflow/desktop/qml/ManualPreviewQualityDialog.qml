pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    title: qsTr("Chất lượng xem trước")
    preferredWidth: 396
    property int profile: 0
    signal profileRequested(int value)

    StudioComboBox {
        Layout.fillWidth: true
        Accessible.name: root.title
        textRole: "label"
        currentIndex: root.profile === 540 ? 1 : root.profile === 720 ? 2 : 0
        model: [qsTr("Tự động"), "540p", "720p"].map((label, index) => ({
            label, profile: [0, 540, 720][index]
        }))
        onActivated: {
            root.profileRequested(model[currentIndex].profile);
            root.close();
        }
    }
    Text {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        text: qsTr("Proxy nhẹ hơn cho khung Kết quả. Nhận dạng và xuất vẫn dùng nguồn gốc.")
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.control
    }
}
