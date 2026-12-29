pragma ComponentBehavior: Bound
import QtQuick
import QtQml.Models
import QtQuick.Layouts
import "."

Rectangle {
    id: root

    property real position: 0
    property real duration: 1
    property bool playing: false
    property bool fullscreen: false
    property bool showFullscreen: true
    property bool showStop: false
    property bool showAudio: false
    property bool muted: false
    property bool canSeek: true
    property bool canStop: true
    property bool showSeekSteps: false
    property bool showSpeed: false
    property real playbackSpeed: 1
    property bool showZoom: false
    property bool canZoom: true
    property real zoomPercent: 100
    property string playbackObjectName: "previewPlayButton"
    readonly property bool compact: width < (showOptions ? 580 : 440)
    readonly property bool showOptions: showSeekSteps || showZoom
    readonly property bool narrow: showOptions && width < 400
    readonly property bool inlineSeek: showSeekSteps && width >= 560
    readonly property bool inlineZoom: showZoom && width >= 760

    signal playbackToggled()
    signal stopRequested()
    signal muteRequested()
    signal scrubStarted(real position)
    signal scrubbed(real position)
    signal scrubFinished(real position)
    signal fullscreenRequested()
    signal seekByRequested(real offset)
    signal speedRequested(real speed)
    signal zoomRequested(real percent)

    implicitHeight: 48
    color: Theme.codeSurface

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: Theme.space12
        anchors.rightMargin: Theme.space12
        spacing: root.compact ? Theme.space4 : Theme.space8

        PreviewActionButton {
            objectName: root.playbackObjectName
            actionKind: "playback"
            active: root.playing
            onClicked: root.playbackToggled()
        }

        PreviewActionButton {
            visible: root.showStop && !root.narrow
            enabled: root.canStop
            actionKind: "stop"
            onClicked: root.stopRequested()
        }

        Repeater {
            model: root.showSeekSteps ? [-15, 15] : []
            delegate: StudioSeekButton {
                required property int modelData
                objectName: "previewSeek" + modelData
                offsetSeconds: modelData
                visible: root.inlineSeek
                enabled: root.canSeek
                controlSize: 34
                padding: 4
                showToolTip: true
                onClicked: root.seekByRequested(modelData)
            }
        }

        StudioIconButton {
            id: optionsButton
            objectName: "previewTransportOptions"
            visible: root.showOptions
            iconName: "more"
            toolTipText: qsTr("Tùy chọn xem trước")
            showToolTip: !optionsMenu.visible
            property bool wasOpen: false
            onPressed: wasOpen = optionsMenu.visible
            onClicked: {
                if (wasOpen || optionsMenu.visible)
                    optionsMenu.close()
                else
                    optionsMenu.popup(optionsButton, 0, height)
            }
            onVisibleChanged: if (!visible) optionsMenu.close()
            onEnabledChanged: if (!enabled) optionsMenu.close()

            TopBarPopupMenu {
                id: optionsMenu
                objectName: "previewTransportMenu"
                menuContentWidth: 218
                AppMenuItem {
                    text: qsTr("Dừng")
                    collapsed: !root.narrow || !root.showStop
                    enabled: root.canStop
                    onTriggered: root.stopRequested()
                }
                Instantiator {
                    model: root.showSeekSteps ? [-15, 15, -30, 30] : []
                    onObjectAdded: (index, item) => optionsMenu.insertItem(index + 1, item)
                    onObjectRemoved: (index, item) => optionsMenu.removeItem(item)
                    delegate: AppMenuItem {
                        required property int modelData
                        objectName: "previewSeekAction" + modelData
                        text: (modelData < 0 ? qsTr("Tua lùi %1 giây") : qsTr("Tua tới %1 giây")).arg(Math.abs(modelData))
                        collapsed: root.inlineSeek && Math.abs(modelData) === 15
                        enabled: root.canSeek
                        onTriggered: root.seekByRequested(modelData)
                    }
                }
                AppMenuItem {
                    text: qsTr("Thu nhỏ khung xem")
                    collapsed: !root.showZoom || root.inlineZoom
                    enabled: root.canZoom && root.zoomPercent > 50
                    onTriggered: root.zoomRequested(Math.max(50, root.zoomPercent - 25))
                }
                AppMenuItem {
                    objectName: "previewTransportZoomInAction"
                    text: qsTr("Phóng to khung xem")
                    collapsed: !root.showZoom || root.inlineZoom
                    enabled: root.canZoom && root.zoomPercent < 400
                    onTriggered: root.zoomRequested(Math.min(400, root.zoomPercent + 25))
                }
                AppMenuItem {
                    text: qsTr("Vừa khung")
                    collapsed: !root.showZoom || root.inlineZoom
                    enabled: root.canZoom && root.zoomPercent !== 100
                    onTriggered: root.zoomRequested(100)
                }
                AppMenuItem {
                    text: root.muted ? qsTr("Bật tiếng xem trước") : qsTr("Chỉ tắt tiếng xem trước")
                    collapsed: !root.narrow || !root.showAudio
                    onTriggered: root.muteRequested()
                }
                AppMenuItem {
                    text: root.fullscreen ? qsTr("Thoát toàn màn hình") : qsTr("Xem toàn màn hình")
                    collapsed: !root.narrow || !root.showFullscreen
                    onTriggered: root.fullscreenRequested()
                }
            }
        }

        TimecodeLabel {
            Layout.preferredWidth: root.compact ? 48 : 78
            seconds: root.position
            showMilliseconds: !root.compact
        }

        StudioSlider {
            id: seekSlider
            objectName: "previewTransportSeekSlider"
            Layout.fillWidth: true
            Layout.minimumWidth: 30
            from: 0
            to: Math.max(0.001, root.duration)
            Binding on value {
                when: !seekSlider.pressed
                value: root.position
                restoreMode: Binding.RestoreBindingOrValue
            }
            activeFocusOnTab: true
            enabled: root.canSeek
            Accessible.name: qsTr("Vị trí xem trước")
            onMoved: pressed ? root.scrubbed(value) : root.scrubFinished(value)
            onPressedChanged: {
                if (pressed)
                    root.scrubStarted(value)
                else
                    root.scrubFinished(value)
            }
        }

        TimecodeLabel {
            Layout.preferredWidth: root.compact ? 48 : 78
            visible: !root.narrow && (root.width >= 310 || !root.showFullscreen || !root.showAudio || !root.showStop)
            seconds: root.duration
            showMilliseconds: !root.compact
            horizontalAlignment: Text.AlignRight
            color: Theme.textMuted
        }

        PlaybackSpeedButton {
            objectName: "previewTransportSpeed"
            visible: root.showSpeed
            showSpeedLabel: root.width >= 850
            speed: root.playbackSpeed
            onEdited: value => root.speedRequested(value)
        }
        PreviewActionButton {
            objectName: "previewZoomOut"
            visible: root.inlineZoom
            enabled: root.canZoom && root.zoomPercent > 50
            actionKind: "zoomOut"
            onClicked: root.zoomRequested(Math.max(50, root.zoomPercent - 25))
        }
        StudioButton {
            objectName: "previewZoomReset"
            visible: root.inlineZoom
            enabled: root.canZoom && root.zoomPercent !== 100
            compact: true
            variant: "ghost"
            text: qsTr("%1%").arg(Math.round(root.zoomPercent))
            toolTipText: qsTr("Vừa khung")
            showToolTip: true
            onClicked: root.zoomRequested(100)
        }
        PreviewActionButton {
            objectName: "previewZoomIn"
            visible: root.inlineZoom
            enabled: root.canZoom && root.zoomPercent < 400
            actionKind: "zoomIn"
            onClicked: root.zoomRequested(Math.min(400, root.zoomPercent + 25))
        }
        PreviewActionButton {
            visible: root.showAudio && !root.narrow
            actionKind: "audio"
            active: root.muted
            onClicked: root.muteRequested()
        }

        PreviewActionButton {
            visible: root.showFullscreen && !root.narrow
            actionKind: "fullscreen"
            active: root.fullscreen
            onClicked: root.fullscreenRequested()
        }
    }
}
