pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Shapes
import "."
import "EditorTimecode.js" as EditorTimecode

RowLayout {
    id: root
    property real positionSeconds: 0
    property real durationSeconds: 0
    property bool exportEnabled: false
    property bool splitEnabled: false
    property bool notesEnabled: false
    property bool snappingEnabled: true
    property bool previewMuted: false
    property int startMs: -1
    property int endMs: -1
    property bool looping: false
    readonly property bool hasMarks: startMs >= 0 || endMs >= 0
    readonly property bool hasRange: startMs >= 0 && endMs - startMs >= 80
        && endMs <= Math.round(durationSeconds * 1000)
    readonly property bool compactTools: (ApplicationWindow.window ? ApplicationWindow.window.width : width) < 920
    readonly property string rangeLabel: hasRange
        ? qsTr("%1 – %2").arg(clockLabel(startMs)).arg(clockLabel(endMs))
        : startMs >= 0 ? qsTr("Vào %1").arg(clockLabel(startMs))
        : endMs >= 0 ? qsTr("Ra %1").arg(clockLabel(endMs)) : qsTr("Chưa đánh dấu")
    signal loopRequested(real startSeconds)
    signal rangeExportRequested(int start, int end)
    signal rangeExcludeRequested(int start, int end)
    signal positionRequested(real seconds)
    signal titleRequested(int start, int end)
    signal splitRequested()
    signal snappingToggled()
    signal previewMuteRequested()
    signal addNoteRequested()

    IconButton {
        objectName: "manualAddTimelineNote"
        controlSize: 28
        glyph: "\uE7C1"
        toolTipText: qsTr("Thêm mốc ghi chú (M)")
        showToolTip: true
        enabled: root.notesEnabled
        onClicked: root.addNoteRequested()
    }

    objectName: "manualRangeTools"
    spacing: Theme.space4
    enabled: root.durationSeconds >= .08

    function markStart() {
        root.looping = false;
        root.startMs = Math.round(Math.max(0, Math.min(root.positionSeconds, root.durationSeconds)) * 1000);
        if (root.endMs >= 0 && root.endMs - root.startMs < 80)
            root.endMs = -1;
    }

    function markEnd() {
        root.looping = false;
        root.endMs = Math.round(Math.max(0, Math.min(root.positionSeconds, root.durationSeconds)) * 1000);
        if (root.startMs >= 0 && root.endMs - root.startMs < 80)
            root.startMs = -1;
    }

    function clearRange() {
        root.looping = false;
        root.startMs = -1;
        root.endMs = -1;
        jumpDialog.close();
    }

    function clockLabel(ms) {
        return EditorTimecode.label(ms);
    }

    function parseTimecode(value: string): int {
        return EditorTimecode.parse(value, Math.round(root.durationSeconds * 1000));
    }

    function requestTitle() {
        const duration = Math.round(root.durationSeconds * 1000);
        if (duration < 80)
            return;
        const start = Math.max(0, Math.min(Math.round(root.positionSeconds * 1000), duration - 80));
        root.titleRequested(root.hasRange ? root.startMs : start,
            root.hasRange ? root.endMs : Math.min(duration, start + 3000));
    }

    StudioButton {
        objectName: "manualSplitResultButton"
        text: root.compactTools ? "" : qsTr("Chia đoạn")
        iconName: "split"
        leadingIconWithText: true
        variant: "ghost"
        flat: true
        implicitWidth: root.compactTools ? 34 : Math.max(76, implicitContentWidth + leftPadding + rightPadding)
        toolTipText: qsTr("Chia đoạn tại vị trí phát (S)")
        showToolTip: true
        enabled: root.splitEnabled
        onClicked: root.splitRequested()
    }
    StudioButton {
        id: snapButton
        objectName: "timelineSnapButton"
        variant: root.snappingEnabled ? "secondary" : "ghost"
        flat: true
        implicitWidth: root.compactTools ? 34 : implicitContentWidth + leftPadding + rightPadding
        text: root.compactTools ? "" : qsTr("Bắt dính")
        toolTipText: root.snappingEnabled ? qsTr("Tắt bắt dính") : qsTr("Bật bắt dính")
        showToolTip: true
        Accessible.name: toolTipText
        Accessible.selected: root.snappingEnabled
        onClicked: root.snappingToggled()
        contentItem: Item {
            implicitWidth: snapContents.implicitWidth
            implicitHeight: snapContents.implicitHeight
            RowLayout {
                id: snapContents
                anchors.centerIn: parent
                spacing: Theme.space4
                Shape {
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                    Accessible.ignored: true
                    ShapePath {
                        strokeWidth: 1.4
                        strokeColor: !snapButton.enabled ? Theme.textDisabled
                            : root.snappingEnabled ? Theme.focus : Theme.textMuted
                        fillColor: "transparent"
                        capStyle: ShapePath.RoundCap
                        joinStyle: ShapePath.RoundJoin
                        PathSvg { path: "M 2 3 L 2 10 A 6 5 0 0 0 14 10 L 14 3 L 11 3 L 11 10 A 3 2 0 0 1 5 10 L 5 3 Z M 2 6 L 5 6 M 11 6 L 14 6" }
                    }
                }
                Text {
                    text: snapButton.text
                    visible: text.length > 0
                    font: snapButton.font
                    color: snapButton.foregroundColor
                    Accessible.ignored: true
                }
            }
        }
    }
    Rectangle {
        Layout.preferredWidth: 1
        Layout.preferredHeight: 16
        Layout.leftMargin: Theme.space4
        Layout.rightMargin: Theme.space4
        color: Theme.divider
    }
    StudioButton {
        objectName: "timelineMarkInButton"
        text: qsTr("Vào")
        iconName: "markIn"
        leadingIconWithText: !root.compactTools
        variant: root.startMs >= 0 ? "secondary" : "ghost"
        flat: true
        implicitWidth: implicitContentWidth + leftPadding + rightPadding
        toolTipText: qsTr("Đặt điểm vào (I)")
        showToolTip: true
        Accessible.name: toolTipText
        Accessible.selected: root.startMs >= 0
        onClicked: root.markStart()
    }
    StudioButton {
        objectName: "timelineMarkOutButton"
        text: qsTr("Ra")
        iconName: "markOut"
        leadingIconWithText: !root.compactTools
        variant: root.endMs >= 0 ? "secondary" : "ghost"
        flat: true
        implicitWidth: implicitContentWidth + leftPadding + rightPadding
        toolTipText: qsTr("Đặt điểm ra (O)")
        showToolTip: true
        Accessible.name: toolTipText
        Accessible.selected: root.endMs >= 0
        onClicked: root.markEnd()
    }
    StudioIconButton {
        objectName: "timelineLoopRangeButton"
        enabled: root.hasRange
        iconName: "loop"
        controlSize: 34
        tone: root.looping ? "primary" : "ghost"
        toolTipText: root.looping ? qsTr("Tắt phát lặp") : qsTr("Phát lặp vùng")
        showToolTip: true
        onClicked: {
            root.looping = !root.looping;
            if (root.looping)
                root.loopRequested(root.startMs / 1000);
        }
    }
    StudioIconButton {
        id: rangeActions
        objectName: "timelineRangeActionsButton"
        property bool menuWasOpen: false
        enabled: root.hasMarks
        controlSize: 34
        iconName: "more"
        toolTipText: qsTr("Tùy chọn vùng")
        showToolTip: !rangeMenu.visible
        onPressed: menuWasOpen = rangeMenu.visible
        onClicked: {
            if (menuWasOpen || rangeMenu.visible)
                rangeMenu.close();
            else
                rangeMenu.popup(rangeActions, 0, -rangeMenu.implicitHeight);
        }
        onEnabledChanged: if (!enabled) rangeMenu.close()
        TopBarPopupMenu {
            id: rangeMenu
            menuContentWidth: 200
            AppMenuItem {
                objectName: "timelineExportRangeButton"
                text: qsTr("Xuất vùng…")
                iconGlyph: IconCatalog.glyph("download")
                leadingIconWithText: true
                enabled: root.hasRange && root.exportEnabled
                onTriggered: root.rangeExportRequested(root.startMs, root.endMs)
            }
            AppMenuItem {
                objectName: "timelineExcludeRangeButton"
                text: qsTr("Bỏ vùng khi xuất")
                iconGlyph: IconCatalog.glyph("excludeRange")
                leadingIconWithText: true
                enabled: root.hasRange && root.exportEnabled
                onTriggered: root.rangeExcludeRequested(root.startMs, root.endMs)
            }
            AppMenuItem {
                objectName: "timelineClearRangeButton"
                text: qsTr("Xóa dấu vùng")
                iconGlyph: IconCatalog.glyph("close")
                leadingIconWithText: true
                enabled: root.hasMarks
                onTriggered: root.clearRange()
            }
        }
    }
    Text {
        // Keep the flexible slot in the row even with no marks.
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.preferredWidth: 0
        Layout.leftMargin: Theme.space8
        objectName: "timelineRangeReadout"
        id: rangeReadout
        text: root.rangeLabel
        elide: Text.ElideRight
        color: root.hasRange ? Theme.text : Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
        ToolTip.visible: rangeHover.hovered && rangeReadout.truncated
        ToolTip.text: root.rangeLabel
        ToolTip.delay: 400
        HoverHandler { id: rangeHover }
    }
    IconButton {
        objectName: "timelinePreviewMuteButton"
        controlSize: 28
        glyph: IconCatalog.glyph(root.previewMuted ? "muted" : "volume")
        toolTipText: root.previewMuted ? qsTr("Bật tiếng xem trước") : qsTr("Chỉ tắt tiếng xem trước")
        showToolTip: true
        Accessible.name: toolTipText
        onClicked: root.previewMuteRequested()
    }
    StudioButton {
        id: jumpButton
        objectName: "timelineJumpButton"
        text: root.clockLabel(Math.round(root.positionSeconds * 1000))
        iconName: "clock"
        leadingIconWithText: true
        variant: "ghost"
        flat: true
        toolTipText: qsTr("Đi tới thời điểm…")
        showToolTip: true
        Accessible.name: qsTr("Đi tới thời điểm · %1").arg(text)
        implicitWidth: jumpMetrics.width + Theme.icon + leftPadding + rightPadding + Theme.space4
        onClicked: jumpDialog.open()
        TextMetrics {
            id: jumpMetrics
            font: jumpButton.font
            text: root.durationSeconds >= 3600 ? "88:88:88.888" : "88:88.888"
        }
    }

    AppDialog {
        id: jumpDialog
        objectName: "manualJumpDialog"
        readonly property int targetMs: root.parseTimecode(timecode.text)
        title: qsTr("Đi tới thời điểm")
        preferredWidth: 360
        bodySpacing: Theme.space8
        onAboutToShow: timecode.text = root.clockLabel(Math.round(root.positionSeconds * 1000))
        onOpened: {
            timecode.forceActiveFocus();
            timecode.selectAll();
        }

        function jump() {
            if (jumpDialog.targetMs < 0)
                return;
            root.looping = false;
            root.positionRequested(jumpDialog.targetMs / 1000);
            jumpDialog.close();
        }

        AppTextField {
            id: timecode
            objectName: "manualJumpTimecode"
            Layout.fillWidth: true
            selectByMouse: true
            maximumLength: 15
            placeholderText: "00:00.000"
            accessibleName: qsTr("Mốc thời gian")
            onAccepted: jumpDialog.jump()
        }
        Text {
            Layout.fillWidth: true
            text: qsTr("Từ 00:00 đến %1").arg(root.clockLabel(Math.round(root.durationSeconds * 1000)))
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            wrapMode: Text.Wrap
        }
        footerActions: [
            StudioButton { text: qsTr("Hủy"); onClicked: jumpDialog.close() },
            StudioButton {
                text: qsTr("Đi tới")
                variant: "primary"
                enabled: jumpDialog.targetMs >= 0
                onClicked: jumpDialog.jump()
            }
        ]
    }
}
