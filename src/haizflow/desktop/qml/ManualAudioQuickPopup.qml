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
    property int clipVolume: Number(targetClip.volume_percent ?? 100)
    property bool clipVolumeEditable: true
    property bool clipTrackSilent: false
    property bool hoverOpened: false
    signal levelEdited(string target, int volume)
    signal detailsRequested(string mode, string id)

    readonly property bool clipMode: mode === "clip"
    readonly property bool currentTarget: openedOwner === owner && targetValid
    readonly property bool compact: hoverOpened && mode !== "mix"
    readonly property int clipMaximum: targetClip.track_id === "music" ? 100 : 200
    readonly property Button hoverButton: opener as Button

    function openFor(kind, id, anchor, byHover) {
        if (!anchor || !anchor.visible || !root.parent)
            return;
        if (byHover) {
            const button = anchor as Button;
            if (!button || !button.hovered || (root.visible && !root.hoverOpened))
                return;
        }
        root.hoverOpened = Boolean(byHover);
        root.mode = kind;
        root.targetId = id;
        root.opener = anchor;
        root.openedOwner = root.owner;
        root.anchorPoint = anchor.mapToItem(root.parent, 0, anchor.height);
        if (root.currentTarget)
            root.open();
    }

    Timer {
        interval: 280
        running: root.visible && root.hoverOpened && root.opener
            && (!root.opener.visible || (!(root.hoverButton && root.hoverButton.hovered) && !panelHover.hovered))
            && !compactSlider.pressed && !sourceControl.adjusting && !voiceControl.adjusting && !clipControl.adjusting
        onTriggered: root.close()
    }

    onCurrentTargetChanged: if (!currentTarget) close()
    onClosed: {
        if (!hoverOpened && currentTarget && opener && opener.visible)
            opener.forceActiveFocus(Qt.PopupFocusReason);
        opener = null;
    }

    parent: Overlay.overlay
    focus: !hoverOpened
    margins: Theme.space8
    padding: compact ? Theme.space8 : Theme.space12
    topPadding: compact ? Theme.space4 : padding
    bottomPadding: topPadding
    readonly property int preferredWidth: compact ? 212 : 288
    width: Math.min(preferredWidth, parent ? parent.width - 2 * margins : preferredWidth)
    x: parent ? Math.max(margins, Math.min(anchorPoint.x, parent.width - width - margins)) : margins
    y: parent && anchorPoint.y + height <= parent.height - margins && !hoverOpened ? anchorPoint.y
        : anchorPoint.y - (opener ? opener.height : 0) >= height + margins
            ? anchorPoint.y - (opener ? opener.height : 0) - height
            : Math.max(margins, Math.min(anchorPoint.y, parent ? parent.height - height - margins : anchorPoint.y))
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    background: Rectangle {
        radius: Theme.radius
        color: Theme.surfaceElevated
        border.color: Theme.outline
    }

    contentItem: ColumnLayout {
        spacing: Theme.space8
        HoverHandler { id: panelHover; margin: Theme.space12 }

        Text {
            Layout.fillWidth: true
            visible: !root.compact
            text: root.clipMode ? String(root.targetClip.name || qsTr("Âm lượng đoạn"))
                : root.mode === "mix" ? qsTr("Âm thanh bản dựng") : qsTr("Âm lượng hàng")
            textFormat: Text.PlainText
            elide: Text.ElideMiddle
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            font.weight: Font.DemiBold
            color: Theme.text
        }

        RowLayout {
            visible: root.compact
            Layout.fillWidth: true
            spacing: Theme.space8

            AppSlider {
                id: compactSlider
                objectName: "compactVolumeSlider"
                readonly property int committedValue: root.clipMode ? root.clipVolume
                    : root.mode === "voice" ? root.voiceLevel : root.sourceLevel
                readonly property string target: root.clipMode ? "clip" : root.mode
                from: 0
                to: root.clipMode ? root.clipMaximum : 100
                stepSize: 1
                live: !root.clipMode
                value: committedValue
                enabled: root.editable && (root.clipMode ? root.clipVolumeEditable : (root.mode === "voice"
                    ? root.voiceEditable && root.hasVoice : root.sourceEditable && root.sourceReady))
                Layout.fillWidth: true
                Accessible.name: root.clipMode ? qsTr("Âm lượng đoạn")
                    : root.mode === "voice" ? qsTr("Âm lượng giọng đọc") : root.sourceLabel
                function publish() {
                    const next = Math.round(valueAt(position));
                    if (visible && enabled && next !== committedValue)
                        root.levelEdited(target, next);
                }
                onMoved: if (live || !pressed) publish()
                onPressedChanged: if (!live && !pressed) publish()
            }

            Text {
                Layout.preferredWidth: 40
                horizontalAlignment: Text.AlignRight
                text: qsTr("%1%").arg(Math.round(compactSlider.valueAt(compactSlider.position)))
                color: Theme.interactive
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.metadata
                font.weight: Font.DemiBold
            }
        }

        AudioLevelControl {
            id: sourceControl
            objectName: "quickSourceVolume"
            visible: !root.compact && (root.mode === "mix" || root.mode === "source-audio")
            label: root.sourceLabel
            volume: root.sourceLevel
            adjustable: root.editable && root.sourceEditable && root.sourceReady
            disabledHint: root.sourceReady ? "" : qsTr("Không có âm thanh nguồn")
            onVolumeEdited: volume => root.levelEdited("source-audio", volume)
        }

        AudioLevelControl {
            id: voiceControl
            objectName: "quickVoiceVolume"
            visible: !root.compact && (root.mode === "mix" || root.mode === "voice")
            label: qsTr("Giọng đọc")
            volume: root.voiceLevel
            adjustable: root.editable && root.voiceEditable && root.hasVoice
            disabledHint: root.hasVoice ? "" : qsTr("Chưa tạo giọng đọc")
            onVolumeEdited: volume => root.levelEdited("voice", volume)
        }

        AudioLevelControl {
            id: clipControl
            objectName: "quickClipVolume"
            visible: !root.compact && root.clipMode
            label: qsTr("Âm lượng đoạn")
            volume: root.clipVolume
            maximumVolume: root.clipMaximum
            adjustable: root.editable && root.clipVolumeEditable
            disabledHint: root.clipVolumeEditable ? "" : qsTr("Dừng và đưa đầu phát vào đoạn để chỉnh điểm âm lượng.")
            live: false
            onVolumeEdited: volume => root.levelEdited("clip", volume)
        }

        Text {
            Layout.fillWidth: true
            visible: !root.compact && root.clipMode && (root.clipTrackSilent || Boolean(root.targetClip.muted))
            text: root.clipTrackSilent ? qsTr("Hàng đang tắt tiếng") : qsTr("Đoạn đang tắt tiếng")
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            color: Theme.textMuted
            wrapMode: Text.WordWrap
        }

        StudioButton {
            objectName: "quickVolumeDetails"
            visible: !root.compact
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
