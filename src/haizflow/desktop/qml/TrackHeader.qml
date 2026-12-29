pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Rectangle {
    id: root

    property string title: ""
    property string kind: ""
    property bool trackVisible: true
    property bool muted: false
    property bool selected: false
    property bool legacyReadOnly: false
    property bool secondaryAudioTrack: false
    property bool secondaryMuted: false
    property bool removableLayer: false
    property bool layerDeleteEnabled: true
    property bool layerReorderable: false
    property bool showLayerGrip: layerReorderable
    property bool layerDragging: false
    property bool layerDropTarget: false
    property bool layerDragInProgress: false
    property bool canRaiseLayer: false
    property bool canLowerLayer: false
    property bool studioStyle: false
    property bool compactStyle: false
    property bool showKindIcon: false
    property bool canManageTrack: false
    property bool canRenameTrack: canManageTrack
    property bool locked: false
    property bool quickActions: false
    property bool quickAudioAvailable: audioTrack || secondaryAudioTrack
    property bool quickVisibilityAvailable: secondaryAudioTrack
    property bool quickEditable: !locked
    property bool secondaryEditable: quickEditable
    property bool quickVolumeAvailable: false
    property int itemCount: 0
    property string kindIcon: kind === "music" || audioTrack ? "audio"
        : kind === "ocr" ? "hide" : kind === "subtitle" || kind === "text" ? "text"
        : kind === "overlay" ? "image" : "video"
    readonly property bool audioTrack: ["voice", "source_audio", "music"].indexOf(kind) >= 0
    readonly property bool menuAvailable: !legacyReadOnly || canManageTrack || audioTrack || secondaryAudioTrack
    readonly property bool stackedDialogue: (studioStyle || compactStyle) && secondaryAudioTrack
    readonly property bool rowStyle: studioStyle || compactStyle || showLayerGrip
    readonly property bool canDragLayer: layerReorderable && !locked && (canRaiseLayer || canLowerLayer)

    signal visibilityToggled()
    signal muteToggled()
    signal selectedRequested()
    signal secondaryMuteToggled()
    signal layerDeleteRequested()
    signal layerDragStarted(point scenePosition)
    signal layerDragMoved(point scenePosition)
    signal layerDragFinished(point scenePosition)
    signal layerDragCanceled()
    signal layerStepRequested(int direction)
    signal lockToggled()
    signal renameRequested()
    signal volumeRequested(Item anchor)
    signal volumeHovered(Item anchor)

    implicitWidth: 152
    implicitHeight: 40
    color: layerDragging ? Theme.surfaceStrong : layerDropTarget ? Theme.interactiveMuted
        : !rowStyle ? (selected ? Theme.sidebarSelected : Theme.surface)
        : selected ? Theme.surfaceMuted : titleHover.hovered ? Theme.sidebarHover : Theme.sidebar
    border.width: rowStyle ? 0 : 1
    border.color: selected ? Theme.interactiveOutline : Theme.divider

    Rectangle {
        visible: root.rowStyle
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: Theme.divider
    }
    Rectangle {
        visible: root.rowStyle && (root.selected || root.layerDragging)
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.topMargin: 4
        anchors.bottomMargin: 4
        width: 2
        radius: 1
        color: Theme.interactive
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: root.showLayerGrip || root.compactStyle ? Theme.space4
            : root.studioStyle ? Theme.space12 : Theme.space8
        anchors.rightMargin: Theme.space4
        spacing: 2

        Loader {
            active: root.showLayerGrip
            visible: active || root.compactStyle
            Layout.preferredWidth: 28
            Layout.fillHeight: true
            sourceComponent: TimelineLayerGrip {
                available: root.canDragLayer
                dragOwned: root.layerDragging
                suppressTooltip: root.layerDragInProgress
                onDragStarted: scene => root.layerDragStarted(scene)
                onDragMoved: scene => root.layerDragMoved(scene)
                onDragFinished: scene => root.layerDragFinished(scene)
                onDragCanceled: root.layerDragCanceled()
                onStepRequested: direction => root.layerStepRequested(direction)
            }
        }

        Control {
            id: titleTarget
            objectName: "timelineTrackTitle"
            Layout.fillWidth: true
            Layout.fillHeight: true
            activeFocusOnTab: root.rowStyle
            Accessible.role: Accessible.Button
            Accessible.name: root.locked ? qsTr("%1 · Đã khóa").arg(root.title)
                : root.itemCount > 0 ? qsTr("%1 · %2 đoạn").arg(root.title).arg(root.itemCount) : root.title
            Accessible.selected: root.selected
            Accessible.onPressAction: root.selectedRequested()
            Keys.onReturnPressed: root.selectedRequested()
            Keys.onSpacePressed: root.selectedRequested()
            Keys.onUpPressed: event => {
                event.accepted = root.canDragLayer;
                if (event.accepted)
                    root.layerStepRequested(1);
            }
            Keys.onDownPressed: event => {
                event.accepted = root.canDragLayer;
                if (event.accepted)
                    root.layerStepRequested(-1);
            }
            ToolTip.visible: titleHover.hovered && titleText.truncated && !root.layerDragInProgress
            ToolTip.text: root.title
            ToolTip.delay: 400

            Rectangle {
                anchors.fill: parent
                anchors.margins: 1
                radius: Theme.radiusTiny
                objectName: "timelineTrackTitleFocus"
                visible: titleTarget.visualFocus && !root.layerDragInProgress
                color: "transparent"
                border.color: Theme.controlFocus
            }
            GridLayout {
                anchors.fill: parent
                columns: 2
                columnSpacing: Theme.space4
                rowSpacing: 0
                AppIcon {
                    visible: root.showKindIcon
                    Layout.preferredWidth: 16
                    iconSize: Theme.iconSmall
                    iconColor: root.selected ? Theme.text : Theme.textMuted
                    glyph: IconCatalog.glyph(root.locked ? "lock" : root.kindIcon)
                }
                Text {
                    id: titleText
                    objectName: "timelineTrackPrimaryLabel"
                    Layout.fillWidth: true
                    Layout.fillHeight: root.stackedDialogue
                    text: root.stackedDialogue ? qsTr("Phụ đề") : root.title
                    verticalAlignment: Text.AlignVCenter
                    color: root.trackVisible && !root.muted ? Theme.text : Theme.textDisabled
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.metadata
                    font.weight: root.selected ? Font.DemiBold : Font.Normal
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    Accessible.ignored: true
                }
                AppIcon {
                    visible: root.stackedDialogue
                    Layout.preferredWidth: 16
                    iconSize: 12
                    iconColor: root.secondaryMuted ? Theme.textDisabled : Theme.textMuted
                    glyph: IconCatalog.glyph(root.secondaryMuted ? "muted" : "audio")
                }
                Text {
                    objectName: "timelineTrackSecondaryLabel"
                    visible: root.stackedDialogue
                    Layout.fillWidth: true
                    Layout.preferredHeight: 22
                    text: qsTr("Giọng đọc")
                    verticalAlignment: Text.AlignVCenter
                    color: root.secondaryMuted ? Theme.textDisabled : Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.label
                    elide: Text.ElideRight
                    Accessible.ignored: true
                }
            }
            HoverHandler { id: titleHover }
            TapHandler {
                enabled: !titleDragLoader.active
                acceptedButtons: Qt.LeftButton
                onTapped: {
                    titleTarget.forceActiveFocus(Qt.MouseFocusReason);
                    root.selectedRequested();
                }
            }
            Loader {
                id: titleDragLoader
                anchors.fill: parent
                active: root.canDragLayer
                sourceComponent: TimelineLayerGrip {
                    objectName: "timelineLayerTitleDrag"
                    showHandle: false
                    dragOwned: root.layerDragging
                    onTapped: {
                        titleTarget.forceActiveFocus(Qt.MouseFocusReason);
                        root.selectedRequested();
                    }
                    onDragStarted: scene => {
                        titleTarget.forceActiveFocus(Qt.MouseFocusReason);
                        root.layerDragStarted(scene);
                    }
                    onDragMoved: scene => root.layerDragMoved(scene)
                    onDragFinished: scene => root.layerDragFinished(scene)
                    onDragCanceled: root.layerDragCanceled()
                }
            }
        }

        Text {
            visible: root.itemCount > 0
            Layout.leftMargin: Theme.space4
            Layout.rightMargin: Theme.space4
            text: Number(root.itemCount).toLocaleString(Qt.locale(), "f", 0)
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            Accessible.ignored: true
        }

        StudioIconButton {
            visible: root.studioStyle && root.canManageTrack
            controlSize: 26
            iconSize: Theme.iconSmall
            iconName: root.locked ? "unlock" : "lock"
            opacity: root.locked || hovered || visualFocus ? 1 : 0.54
            toolTipText: root.locked ? qsTr("Mở khóa hàng") : qsTr("Khóa hàng")
            Accessible.name: qsTr("%1 · %2").arg(toolTipText).arg(root.title)
            Accessible.selected: root.locked
            showToolTip: true
            onClicked: root.lockToggled()
        }

        ColumnLayout {
            visible: root.quickActions && (root.quickAudioAvailable || root.quickVisibilityAvailable)
            Layout.alignment: Qt.AlignVCenter
            spacing: 0

            StudioIconButton {
                objectName: "trackQuickCaptionVisibility"
                visible: root.quickVisibilityAvailable
                enabled: root.quickEditable
                controlSize: 24
                iconSize: Theme.iconSmall
                iconName: root.trackVisible ? "show" : "hide"
                opacity: !root.trackVisible || root.selected || titleHover.hovered || hovered || visualFocus ? 1 : 0.64
                toolTipText: root.trackVisible ? qsTr("Ẩn hàng phụ đề") : qsTr("Hiện hàng phụ đề")
                showToolTip: !root.layerDragInProgress
                onClicked: root.visibilityToggled()
            }
            StudioIconButton {
                id: speaker
                objectName: "trackQuickMute"
                readonly property bool silent: root.secondaryAudioTrack ? root.secondaryMuted : root.muted
                visible: root.quickAudioAvailable
                enabled: root.secondaryAudioTrack ? root.secondaryEditable : root.quickEditable
                hoverEnabled: true
                controlSize: 24
                iconSize: Theme.iconSmall
                iconName: silent ? "muted" : "volume"
                opacity: silent || root.selected || titleHover.hovered || hovered || visualFocus ? 1 : 0.64
                toolTipText: silent ? qsTr("Bật tiếng hàng") : qsTr("Tắt tiếng hàng")
                Accessible.name: qsTr("%1 · %2").arg(toolTipText).arg(root.secondaryAudioTrack ? qsTr("Giọng đọc") : root.title)
                showToolTip: !root.quickVolumeAvailable && !root.layerDragInProgress
                onHoveredChanged: {
                    if (hovered && enabled && root.quickVolumeAvailable && !trackMenu.visible && !root.layerDragInProgress)
                        hoverVolumeTimer.restart();
                    else
                        hoverVolumeTimer.stop();
                }
                onClicked: {
                    if (root.secondaryAudioTrack)
                        root.secondaryMuteToggled();
                    else
                        root.muteToggled();
                }
                Timer {
                    id: hoverVolumeTimer
                    interval: 160
                    onTriggered: if (speaker.visible && speaker.hovered && speaker.enabled
                                     && root.quickVolumeAvailable && !root.layerDragInProgress)
                        root.volumeHovered(speaker)
                }
            }
        }

        StudioIconButton {
            id: menuButton
            objectName: "trackMenuButton"
            property bool menuWasOpenOnPress: false
            visible: root.menuAvailable
            controlSize: 28
            iconSize: Theme.iconSmall
            opacity: !(root.studioStyle || root.compactStyle) || root.selected || hovered || visualFocus || trackMenu.visible
                || !root.trackVisible || root.muted || root.secondaryMuted ? 1 : 0.76
            toolTipText: qsTr("Tùy chọn lớp")
            showToolTip: !trackMenu.visible && !root.layerDragInProgress
            Accessible.name: qsTr("Tùy chọn lớp · %1").arg(root.title)
            iconName: root.quickActions ? "more" : !root.trackVisible ? "hide"
                : root.muted || root.secondaryMuted ? "muted" : "more"
            onPressed: menuWasOpenOnPress = trackMenu.visible
            onClicked: {
                if (menuWasOpenOnPress || trackMenu.visible)
                    trackMenu.close();
                else
                    trackMenu.popup(menuButton, 0, menuButton.height);
            }
        }
    }

    TopBarPopupMenu {
        id: trackMenu
        objectName: "trackMenu"
        menuContentWidth: 188

        AppMenuItem {
            objectName: "trackQuickVolumeAction"
            collapsed: !root.quickVolumeAvailable
            enabled: root.secondaryAudioTrack ? root.secondaryEditable : root.quickEditable
            text: root.secondaryAudioTrack ? qsTr("Âm lượng giọng đọc…") : qsTr("Âm lượng…")
            iconGlyph: IconCatalog.glyph("volume")
            onTriggered: root.volumeRequested(menuButton)
        }
        AppMenuItem {
            objectName: "timelineRaiseLayerAction"
            text: qsTr("Đưa lớp lên")
            collapsed: !root.layerReorderable
            enabled: root.canRaiseLayer && !root.locked
            iconGlyph: IconCatalog.glyph("chevronUp")
            onTriggered: root.layerStepRequested(1)
        }
        AppMenuItem {
            objectName: "timelineLowerLayerAction"
            text: qsTr("Đưa lớp xuống")
            collapsed: !root.layerReorderable
            enabled: root.canLowerLayer && !root.locked
            iconGlyph: IconCatalog.glyph("chevronDown")
            onTriggered: root.layerStepRequested(-1)
        }
        AppMenuItem {
            text: root.trackVisible ? qsTr("Ẩn lớp") : qsTr("Hiện lớp")
            collapsed: root.legacyReadOnly
            enabled: !root.quickActions || root.quickEditable
            iconGlyph: root.trackVisible ? "\uED1A" : "\uE890"
            onTriggered: root.visibilityToggled()
        }
        AppMenuItem {
            text: qsTr("Đổi tên hàng…")
            collapsed: !root.canRenameTrack
            enabled: !root.locked
            onTriggered: root.renameRequested()
        }
        AppMenuItem {
            text: root.locked ? qsTr("Mở khóa hàng") : qsTr("Khóa hàng")
            iconGlyph: IconCatalog.glyph("lock")
            collapsed: !root.canManageTrack || root.studioStyle
            onTriggered: root.lockToggled()
        }
        AppMenuItem {
            collapsed: !root.audioTrack
            enabled: !root.quickActions || root.quickEditable
            text: root.muted ? qsTr("Bật tiếng") : qsTr("Tắt tiếng")
            iconGlyph: root.muted ? "\uE767" : "\uE74F"
            onTriggered: root.muteToggled()
        }
        AppMenuItem {
            collapsed: !root.secondaryAudioTrack
            enabled: !root.quickActions || (root.quickAudioAvailable && root.secondaryEditable)
            text: root.secondaryMuted ? qsTr("Bật giọng đọc") : qsTr("Tắt giọng đọc")
            iconGlyph: root.secondaryMuted ? "\uE767" : "\uE74F"
            onTriggered: root.secondaryMuteToggled()
        }
        AppMenuItem {
            objectName: "timelineDeleteLayerAction"
            collapsed: !root.removableLayer
            enabled: root.layerDeleteEnabled && !root.locked
            text: qsTr("Xóa lớp")
            iconGlyph: IconCatalog.glyph("delete")
            leadingIconWithText: true
            tone: "danger"
            onTriggered: root.layerDeleteRequested()
        }
    }

}
