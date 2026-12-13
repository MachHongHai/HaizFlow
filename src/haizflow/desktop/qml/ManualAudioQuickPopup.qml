pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Popup {
    id: root
    objectName: "manualAudioQuickPopup"

    property string owner: ""
    property string openedOwner: ""
    property string mode: ""
    property string targetId: ""
    property Item opener: null
    property point anchorPoint: Qt.point(0, 0)
    property string sourceLabel: ""
    property int sourceLevel: 100
    property int voiceLevel: 100
    property bool hasVoice: false
    property bool sourceReady: true
    property bool sourceEditable: true
    property bool voiceEditable: true
    property bool targetValid: true
    property bool editable: true
    property var targetClip: ({})
    property bool clipTrackSilent: false
    signal levelEdited(string target, int volume)
    signal detailsRequested(string mode, string id)

    readonly property bool clipMode: mode === "clip"
    readonly property bool currentTarget: openedOwner === owner && targetValid

    function openFor(kind, id, anchor) {
        if (!anchor || !anchor.visible || !root.parent)
            return;
        root.mode = kind;
        root.targetId = id;
        root.opener = anchor;
        root.openedOwner = root.owner;
        root.anchorPoint = anchor.mapToItem(root.parent, 0, anchor.height);
        if (root.currentTarget)
            root.open();
    }

    onCurrentTargetChanged: if (!currentTarget) close()
    onClosed: {
        if (currentTarget && opener && opener.visible)
            opener.forceActiveFocus(Qt.PopupFocusReason);
        opener = null;
    }

    parent: Overlay.overlay
    focus: true
    margins: Theme.space8
    padding: Theme.space12
    width: Math.min(288, parent ? parent.width - 2 * margins : 288)
    x: parent ? Math.max(margins, Math.min(anchorPoint.x, parent.width - width - margins)) : margins
    y: parent && anchorPoint.y + height <= parent.height - margins ? anchorPoint.y
        : Math.max(margins, anchorPoint.y - (opener ? opener.height : 0) - height)
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    background: Rectangle {
        radius: Theme.radius
        color: Theme.surfaceElevated
        border.color: Theme.outline
    }

    contentItem: ColumnLayout {
        spacing: Theme.space8

        Text {
            Layout.fillWidth: true
            text: root.clipMode ? String(root.targetClip.name || qsTr("Âm lượng đoạn"))
                : root.mode === "mix" ? qsTr("Âm thanh bản dựng") : qsTr("Âm lượng hàng")
            textFormat: Text.PlainText
            elide: Text.ElideMiddle
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            font.weight: Font.DemiBold
            color: Theme.text
        }

        AudioLevelControl {
            objectName: "quickSourceVolume"
            visible: root.mode === "mix" || root.mode === "source-audio"
            label: root.sourceLabel
            volume: root.sourceLevel
            adjustable: root.editable && root.sourceEditable && root.sourceReady
            disabledHint: root.sourceReady ? "" : qsTr("Không có âm thanh nguồn")
            onVolumeEdited: volume => root.levelEdited("source-audio", volume)
        }

        AudioLevelControl {
            objectName: "quickVoiceVolume"
            visible: root.mode === "mix" || root.mode === "voice"
            label: qsTr("Giọng đọc")
            volume: root.voiceLevel
            adjustable: root.editable && root.voiceEditable && root.hasVoice
            disabledHint: root.hasVoice ? "" : qsTr("Chưa tạo giọng đọc")
            onVolumeEdited: volume => root.levelEdited("voice", volume)
        }

        AudioLevelControl {
            objectName: "quickClipVolume"
            visible: root.clipMode
            label: qsTr("Âm lượng đoạn")
            volume: Number(root.targetClip.volume_percent ?? 100)
            maximumVolume: root.targetClip.track_id === "music" ? 100 : 200
            adjustable: root.editable
            live: false
            onVolumeEdited: volume => root.levelEdited("clip", volume)
        }

        Text {
            Layout.fillWidth: true
            visible: root.clipMode && (root.clipTrackSilent || Boolean(root.targetClip.muted))
            text: root.clipTrackSilent ? qsTr("Hàng đang tắt tiếng") : qsTr("Đoạn đang tắt tiếng")
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            color: Theme.textMuted
            wrapMode: Text.WordWrap
        }

        StudioButton {
            Layout.alignment: Qt.AlignLeft
            text: qsTr("Mở thuộc tính")
            variant: "ghost"
            onClicked: {
                if (root.currentTarget) {
                    root.close();
                    root.detailsRequested(root.mode, root.targetId);
                }
            }
        }
    }
}
