import QtQuick
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    objectName: "socialPublishConfirmDialog"

    property var controller: AppController
    property string itemToken: ""
    property bool publishAllItems: false
    property var selectionPlan: null
    property bool selectionChanged: false
    signal selectionPublished

    title: qsTr("Xác nhận đăng")
    subtitle: selectionPlan ? qsTr("Đăng %1 video đã chọn").arg(selectionPlan.itemIds.length)
        : publishAllItems ? qsTr("Đăng toàn bộ video đang chờ") : qsTr("Đăng video đã chọn")
    preferredWidth: 440
    maximumWidth: 480

    function openForPublish(row, publishAll) {
        selectionPlan = null;
        itemToken = publishAll ? "" : controller.socialPublishItemToken(row)
        publishAllItems = publishAll
        open()
    }

    function openForSelection(plan) {
        selectionPlan = plan;
        selectionChanged = false;
        open();
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space12

        PlatformLogo {
            Layout.preferredWidth: 28
            Layout.preferredHeight: 28
            platform: root.selectionPlan ? root.selectionPlan.target.platform : root.controller.zernioSelectedPlatform
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 1

            Text {
                Layout.fillWidth: true
                text: root.selectionPlan ? root.selectionPlan.accountName : root.controller.zernioSelectedAccountName
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.control
                font.weight: Font.DemiBold
                textFormat: Text.PlainText
                elide: Text.ElideRight
            }

            Text {
                Layout.fillWidth: true
                text: root.selectionPlan && !root.selectionPlan.target.publishNow
                    ? qsTr("Video sẽ được gửi tới Zernio dưới dạng bản nháp.")
                    : qsTr("Video sẽ được gửi qua Zernio tới nền tảng này.")
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.metadata
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
            }
        }
    }

    Text {
        Layout.fillWidth: true
        visible: root.selectionChanged || (root.selectionPlan !== null && root.selectionPlan.skipped > 0)
        text: root.selectionChanged ? qsTr("Không thể bắt đầu đăng. Kiểm tra video, tài khoản và cài đặt rồi xác nhận lại.")
            : qsTr("%1 mục không đủ điều kiện đăng và sẽ được giữ nguyên.").arg(root.selectionPlan ? root.selectionPlan.skipped : 0)
        color: root.selectionChanged ? Theme.danger : Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.metadata
        wrapMode: Text.WordWrap
    }

    footerActions: [
        StudioButton {
            text: qsTr("Hủy")
            variant: "ghost"
            onClicked: root.close()
        },
        StudioButton {
            objectName: "socialPublishConfirmButton"
            text: root.selectionPlan && !root.selectionPlan.target.publishNow ? qsTr("Tạo bản nháp") : qsTr("Đăng")
            variant: "primary"
            enabled: !root.selectionChanged
            onClicked: {
                if (root.selectionPlan) {
                    if (root.controller.publishSelectedSocialItems(root.selectionPlan)) {
                        root.selectionPublished();
                        root.close();
                    } else {
                        root.selectionChanged = true;
                    }
                    return;
                }
                root.controller.setZernioPublishConsent(true)
                if (root.publishAllItems)
                    root.controller.publishAllTikTokItems()
                else
                    root.controller.publishSocialItemToken(root.itemToken)
                root.close()
            }
        }
    ]
}
