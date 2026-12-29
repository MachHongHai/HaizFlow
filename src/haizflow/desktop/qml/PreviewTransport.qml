import QtQuick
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
    property string playbackObjectName: "previewPlayButton"
    readonly property bool compact: width < 440

    signal playbackToggled()
    signal stopRequested()
    signal muteRequested()
    signal scrubStarted(real position)
    signal scrubbed(real position)
    signal scrubFinished(real position)
    signal fullscreenRequested()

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
            visible: root.showStop
            enabled: root.canStop
            actionKind: "stop"
            onClicked: root.stopRequested()
        }

        TimecodeLabel {
            Layout.preferredWidth: root.compact ? 48 : 78
            seconds: root.position
            showMilliseconds: !root.compact
        }

        StudioSlider {
            id: seekSlider
            Layout.fillWidth: true
            Layout.minimumWidth: 30
            from: 0
            to: Math.max(1, root.duration)
            Binding on value {
                when: !seekSlider.pressed
                value: root.position
                restoreMode: Binding.RestoreBindingOrValue
            }
            activeFocusOnTab: true
            enabled: root.canSeek
            Accessible.name: qsTr("Vị trí xem trước")
            onMoved: root.scrubbed(value)
            onPressedChanged: {
                if (pressed)
                    root.scrubStarted(value)
                else
                    root.scrubFinished(value)
            }
        }

        TimecodeLabel {
            Layout.preferredWidth: root.compact ? 48 : 78
            visible: root.width >= 310 || !root.showFullscreen || !root.showAudio || !root.showStop
            seconds: root.duration
            showMilliseconds: !root.compact
            horizontalAlignment: Text.AlignRight
            color: Theme.textMuted
        }

        PreviewActionButton {
            visible: root.showAudio
            actionKind: "audio"
            active: root.muted
            onClicked: root.muteRequested()
        }

        PreviewActionButton {
            visible: root.showFullscreen
            actionKind: "fullscreen"
            active: root.fullscreen
            onClicked: root.fullscreenRequested()
        }
    }
}
