pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import QtMultimedia
import "."
import "EditorTimecode.js" as EditorTimecode

Rectangle {
    id: root
    objectName: "libraryPreview"

    property var media: ({})
    property string mediaDescription: ""
    property bool mediaEnabled: true
    property bool preload: false
    property bool playbackFailed: false
    property alias headerActions: actions.data
    readonly property bool playable: media.kind === "video" || media.kind === "audio"
    readonly property bool playing: player.playbackState === MediaPlayer.PlayingState
    readonly property int positionMs: Math.round(player.position)
    readonly property int durationMs: Math.round(player.duration || Number(media.durationMs || 0))
    color: Theme.surface
    border.color: Theme.divider
    radius: Theme.radius
    implicitHeight: content.implicitHeight + Theme.space24

    function stop() {
        player.stop();
        player.source = "";
        playbackFailed = false;
    }

    function refreshSource() {
        stop()
        if (preload && mediaEnabled && visible && playable)
            player.source = media.mediaUrl || "";
    }

    onMediaChanged: refreshSource()
    onMediaEnabledChanged: if (!mediaEnabled || preload)
        refreshSource()
    onVisibleChanged: if (!visible || preload)
        refreshSource()

    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: Theme.space12
        spacing: Theme.space8
        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 42
            spacing: Theme.space8
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2
                Text {
                    objectName: "libraryPreviewTitle"
                    Layout.fillWidth: true
                    text: root.media.id ? String(root.media.name || "") : qsTr("Xem trước")
                    textFormat: Text.PlainText
                    elide: Text.ElideMiddle
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.section
                    font.weight: Font.DemiBold
                }
                Text {
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: root.mediaDescription
                    elide: Text.ElideRight
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.label
                }
            }
            RowLayout { id: actions }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 126
            color: Theme.codeSurface
            radius: Theme.radius
            border.color: Theme.divider

            Image {
                id: poster
                anchors.fill: parent
                anchors.margins: Theme.space8
                fillMode: Image.PreserveAspectFit
                source: root.media.kind === "image" ? (root.media.mediaUrl || "") : (root.media.thumbnailUrl || "")
                sourceSize.width: 900
                sourceSize.height: 900
                asynchronous: true
                visible: status === Image.Ready && !output.visible
            }
            VideoOutput {
                id: output
                anchors.fill: parent
                anchors.margins: Theme.space8
                fillMode: VideoOutput.PreserveAspectFit
                visible: root.media.kind === "video" && player.hasVideo && !root.playbackFailed
            }
            ColumnLayout {
                anchors.centerIn: parent
                visible: !poster.visible && !output.visible
                spacing: Theme.space8
                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: 44
                    Layout.preferredHeight: 44
                    radius: Theme.radius
                    color: Theme.surfaceMuted
                    FluentIcon {
                        anchors.centerIn: parent
                        iconSize: Theme.iconLarge
                        name: !root.media.id ? "folder" : root.media.kind === "audio" ? "volume" : root.media.kind === "image" ? "image" : "video"
                        iconColor: Theme.textMuted
                    }
                }
                Text {
                    Layout.alignment: Qt.AlignHCenter
                    text: !root.media.id ? qsTr("Chọn một mục để xem trước") : root.media.kind === "audio" ? qsTr("Nghe thử âm thanh") : root.media.kind === "image" ? qsTr("Không mở được ảnh") : qsTr("Bấm Phát để xem video")
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.label
                }
            }
        }

        MediaPlayer {
            id: player
            objectName: "libraryMediaPlayer"
            videoOutput: output
            audioOutput: DefaultAudioOutput {
                id: previewAudio
                volume: .7
            }
            onErrorOccurred: function (error, detail) {
                root.playbackFailed = true;
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: root.playable
            StudioIconButton {
                objectName: "libraryPreviewPlay"
                iconName: root.playing ? "pause" : "play"
                tone: "primary"
                toolTipText: root.playing ? qsTr("Tạm dừng") : qsTr("Phát")
                showToolTip: true
                enabled: root.mediaEnabled
                onClicked: {
                    if (root.playing) {
                        player.pause();
                    } else {
                        if (String(player.source).length === 0 || root.playbackFailed) {
                            root.stop();
                            player.source = root.media.mediaUrl;
                        }
                        player.play();
                    }
                }
            }
            StudioIconButton {
                iconName: "stop"
                toolTipText: qsTr("Dừng")
                showToolTip: true
                enabled: String(player.source).length > 0
                onClicked: root.stop()
            }
            StudioSlider {
                Layout.fillWidth: true
                Accessible.name: qsTr("Vị trí phát")
                from: 0
                to: Math.max(1, player.duration || Number(root.media.durationMs || 0))
                value: player.position
                enabled: player.seekable
                onMoved: player.position = value
            }
            Text {
                text: EditorTimecode.label(Math.round(player.position)).split(".")[0] + " / " + EditorTimecode.label(Math.round(player.duration || Number(root.media.durationMs || 0))).split(".")[0]
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.label
            }
            StudioIconButton {
                iconName: previewAudio.muted ? "muted" : "volume"
                toolTipText: previewAudio.muted ? qsTr("Bật tiếng") : qsTr("Tắt tiếng")
                showToolTip: true
                onClicked: previewAudio.muted = !previewAudio.muted
            }
        }
        Text {
            visible: root.playbackFailed
            Layout.fillWidth: true
            text: qsTr("Không phát được bản xem trước của tệp này.")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.label
            wrapMode: Text.WordWrap
        }
    }
}
