import QtQuick
import QtQuick.Layouts
import "."

Item {
    id: root

    // qmllint disable stale-property-read
    readonly property var downloader: AppController.mediaDownloader
    // qmllint enable stale-property-read
    required property string projectName
    required property string projectRoot
    property int currentPage: Math.max(0, Math.min(2, Number(downloader.workspaceState.page || 0)))
    readonly property bool canGoBack: false
    readonly property bool canGoForward: false

    function resetNavigation() { currentPage = 0 }
    function navigateBack() {}
    function navigateForward() {}
    Connections {
        target: root.downloader
        function onWorkspaceChanged() {
            root.currentPage = Math.max(0, Math.min(2, Number(root.downloader.workspaceState.page || 0)));
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: UiMetrics.pageMargin
        spacing: Theme.space16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Tải xuống")

            ProjectHeaderActions {
                projectFolderText: qsTr("Mở thư mục đầu ra")
                deleteEnabled: !root.downloader.currentProjectHasWork
                onProjectFolderRequested: AppController.openDownloadOutputFolder()
                onDeleteRequested: AppController.deleteCurrentProject()
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.maximumWidth: 1120
            Layout.alignment: Qt.AlignHCenter
            implicitHeight: tabs.implicitHeight

            NavigationTabs {
                id: tabs
                anchors.left: parent.left
                showUnderline: false
                currentValue: tabs.options[root.currentPage]?.value ?? "video"
                options: [
                    { label: qsTr("Video"), value: "video" },
                    { label: qsTr("Kênh"), value: "channel" },
                    { label: qsTr("Âm thanh"), value: "audio" }
                ]
                onActivated: value => {
                    const index = tabs.options.findIndex(option => option.value === value);
                    if (index >= 0) {
                        root.currentPage = index;
                        root.downloader.saveWorkspaceState({page: index});
                    }
                }
            }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.maximumWidth: 1120
            Layout.alignment: Qt.AlignHCenter
            currentIndex: root.currentPage

            VideoDownloadPage { downloader: root.downloader }
            ChannelDownloadPage { downloader: root.downloader }
            AudioDownloadPage { downloader: root.downloader }
        }

        DownloadQueueStatus {
            Layout.fillWidth: true
            Layout.maximumWidth: 1120
            Layout.alignment: Qt.AlignHCenter
            downloader: root.downloader
            channelPageVisible: root.currentPage === 1
        }
    }
}
