pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: root

    property string projectTitle: ""
    property bool hasVideo: false
    property bool hasOutput: false
    property bool exportEnabled: true
    property bool exportBusy: false
    property bool hasProject: false
    property bool canUndo: false
    property bool canRedo: false
    property bool hasSelection: false
    property bool sourceSelected: false
    property bool resultSelected: false
    property string outputFormat: "keep_ratio"
    property real outputSpeed: 1.0
    signal outputSpeedEdited(real value)
    property bool outputFormatEditable: true
    property bool titleEnabled: false
    property bool positionPointEnabled: false
    property bool volumePoint: false
    property bool positionPointRemoveEnabled: false
    property bool previousMainSubtitlesAvailable: false
    property bool atPositionPoint: false
    property alias insertTools: insertActions
    readonly property bool compactTools: width < 1120
    readonly property int toolControlSize: width < 960 ? 32 : 40

    signal undoRequested()
    signal redoRequested()
    signal positionPointRequested()
    signal positionPointRemoveRequested()
    signal titleRequested()
    signal maskRequested(string mode)
    signal outputFormatEdited(string value)
    signal exportRequested()
    signal exportProgressRequested()
    signal projectFolderRequested()
    signal inputVideoRequested()
    signal videoFolderRequested()
    signal technicalLogRequested()
    signal previousMainSubtitlesRequested()
    signal previewQualityRequested()
    signal projectDeleteRequested()
    signal resetWorkspaceRequested()

    implicitHeight: 42
    color: Theme.surface

    Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: Theme.divider
    }

    RowLayout {
        id: frameGroup
        anchors.left: parent.left
        anchors.leftMargin: Theme.space16
        anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0, historyGroup.x - Theme.space16 * 2)
        spacing: Theme.space8
        Text {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredWidth: 0
            text: root.projectTitle
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            font.weight: Font.DemiBold
            elide: Text.ElideMiddle
            textFormat: Text.PlainText
            Accessible.name: root.projectTitle
        }
    }

    RowLayout {
        id: historyGroup
        objectName: "manualHistoryGroup"
        anchors.verticalCenter: parent.verticalCenter
        x: Math.max(Theme.space16, Math.min((root.width - width) / 2,
            outputGroup.x - width - Theme.space16))
        spacing: root.compactTools ? Theme.space4 : Theme.space8

        StudioIconButton {
            objectName: "manualUndoButton"
            visible: root.hasVideo
            controlSize: root.toolControlSize
            iconName: "undo"
            enabled: root.canUndo
            toolTipText: qsTr("Hoàn tác")
            onClicked: root.undoRequested()
        }
        StudioIconButton {
            objectName: "manualRedoButton"
            visible: root.hasVideo
            controlSize: root.toolControlSize
            iconName: "redo"
            enabled: root.canRedo
            toolTipText: qsTr("Làm lại")
            onClicked: root.redoRequested()
        }

        Rectangle {
            visible: root.hasVideo
            Layout.preferredWidth: 1
            Layout.preferredHeight: 20
            color: Theme.divider
        }
        ManualInsertTools {
            id: insertActions
            controller: null
            visible: root.hasVideo
            controlSize: root.toolControlSize
            titleEnabled: root.titleEnabled
            enabled: false
            onTitleRequested: root.titleRequested()
            onMaskRequested: mode => root.maskRequested(mode)
        }
        IconButton {
            id: pointButton
            objectName: "manualAddPositionPoint"
            visible: root.hasVideo
            controlSize: root.toolControlSize
            enabled: root.atPositionPoint ? root.positionPointRemoveEnabled : root.positionPointEnabled
            toolTipText: root.volumePoint ? (root.atPositionPoint ? qsTr("Xóa điểm âm lượng") : qsTr("Đặt điểm âm lượng"))
                : root.atPositionPoint ? qsTr("Xóa điểm chuyển động") : qsTr("Đặt điểm chuyển động")
            showToolTip: true
            contentItem: Item {
                Rectangle {
                    anchors.centerIn: parent
                    width: 10
                    height: 10
                    rotation: 45
                    color: root.atPositionPoint && pointButton.enabled ? Theme.focus : "transparent"
                    border.color: !pointButton.enabled ? Theme.textDisabled
                        : root.atPositionPoint ? Theme.focus : Theme.textMuted
                }
                Rectangle {
                    anchors.centerIn: parent
                    visible: root.atPositionPoint && pointButton.enabled
                    width: 6
                    height: 1
                    color: Theme.textOnAccent
                }
            }
            onClicked: {
                if (root.atPositionPoint)
                    root.positionPointRemoveRequested();
                else
                    root.positionPointRequested();
            }
        }
    }

    RowLayout {
        id: outputGroup
        objectName: "manualOutputControlsGroup"
        anchors.right: parent.right
        anchors.rightMargin: Theme.space12
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.space8

        OutputFrameCombo {
            id: frameCombo
            objectName: "manualOutputFrameCombo"
            visible: root.hasVideo
            Layout.preferredWidth: implicitWidth
            Layout.maximumWidth: implicitWidth
            enabled: root.outputFormatEditable
            outputFormat: root.outputFormat
            popup.width: Math.max(frameCombo.width, 220)
            onEdited: function(value) { root.outputFormatEdited(value); }
        }
        OutputSpeedButton {
            objectName: "manualOutputSpeedButton"
            explicitOutputLabel: true
            visible: root.hasVideo
            enabled: root.outputFormatEditable
            speed: root.outputSpeed
            onEdited: function(value) { root.outputSpeedEdited(value); }
        }
        StudioButton {
            objectName: "manualExportButton"
            visible: root.hasVideo
            enabled: root.exportBusy || root.exportEnabled
            text: root.exportBusy ? qsTr("Đang xuất") : qsTr("Xuất")
            iconName: "open"
            variant: "primary"
            onClicked: {
                if (root.exportBusy)
                    root.exportProgressRequested();
                else
                    root.exportRequested();
            }
        }

        ProjectHeaderActions {
            projectFolderEnabled: root.hasProject
            showInputVideo: true
            inputVideoEnabled: root.hasVideo
            showVideoFolder: false
            videoFolderEnabled: root.hasVideo
            showTechnicalLog: true
            technicalLogEnabled: root.hasVideo
            showPreviousMainSubtitles: root.previousMainSubtitlesAvailable
            showPreviewQuality: root.hasVideo
            deleteEnabled: root.hasProject
            onProjectFolderRequested: root.projectFolderRequested()
            onInputVideoRequested: root.inputVideoRequested()
            onVideoFolderRequested: root.videoFolderRequested()
            onTechnicalLogRequested: root.technicalLogRequested()
            onPreviousMainSubtitlesRequested: root.previousMainSubtitlesRequested()
            onPreviewQualityRequested: root.previewQualityRequested()
            onDeleteRequested: root.projectDeleteRequested()
        }
    }
}
