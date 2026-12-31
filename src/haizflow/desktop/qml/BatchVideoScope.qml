pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    objectName: "batchScope"
    property var videos: []
    property string scope: "unfinished"
    property var selectedIds: []
    property var lockedIds: null
    property alias searchText: searchField.text
    property bool preserveReview: false
    readonly property var lockedSet: lockedIds === null ? null : new Set(lockedIds)
    readonly property var scopedVideos: lockedSet === null ? videos : videos.filter(video => lockedSet.has(video.videoId))
    readonly property var eligibleVideos: preserveReview
        ? scopedVideos.filter(video => video.status !== "awaiting_review") : scopedVideos
    readonly property var eligibleIds: new Set(eligibleVideos.map(video => video.videoId))
    readonly property int reviewCount: scopedVideos.length - eligibleVideos.length
    readonly property var visibleVideos: searchField.text.trim().length === 0 ? eligibleVideos
        : eligibleVideos.filter(video => normalise(String(video.name || "")).includes(normalise(searchField.text.trim())))
    readonly property var targetIds: scope === "selection" ? (preserveReview || lockedSet !== null
        ? selectedIds.filter(id => eligibleIds.has(id)) : selectedIds)
        : eligibleVideos.filter(video => scope === "all" || video.status !== "done").map(video => video.videoId)
    spacing: Theme.space8

    function toggleVideo(videoId, checked) {
        if (!eligibleIds.has(videoId))
            return;
        root.selectedIds = checked ? [...new Set([...root.selectedIds, videoId])]
            : root.selectedIds.filter(id => id !== videoId);
    }

    function normalise(value) {
        return value.toLowerCase().replace(/đ/g, "d").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    }

    SettingLabel { text: qsTr("Phạm vi"); visible: root.lockedSet === null }
    StudioComboBox {
        objectName: "batchVideoScope"
        Layout.fillWidth: true
        visible: root.lockedSet === null
        model: [{value: "unfinished", label: qsTr("Video chưa hoàn tất")},
            {value: "all", label: qsTr("Toàn bộ")},
            {value: "selection", label: qsTr("Chọn video…")}]
        textRole: "label"
        valueRole: "value"
        currentIndex: root.scope === "all" ? 1 : root.scope === "selection" ? 2 : 0
        onActivated: root.scope = String(currentValue)
        Accessible.name: qsTr("Phạm vi xử lý video")
    }
    AppTextField {
        id: searchField
        objectName: "batchScopeSearch"
        Layout.fillWidth: true
        visible: root.scope === "selection" && (root.scopedVideos.length >= 8 || text.length > 0)
        placeholderText: qsTr("Tìm video")
        accessibleName: placeholderText
    }
    Text {
        Layout.fillWidth: true
        visible: root.scope !== "selection"
        text: qsTr("%1 / %2 video").arg(root.targetIds.length).arg(root.videos.length)
        color: Theme.textMuted
        font.pixelSize: TypeScale.metadata
    }
    SelectionControls {
        id: selectionControls
        Layout.fillWidth: true
        visible: root.scope === "selection"
        countText: root.lockedSet === null ? qsTr("%1 / %2 video").arg(root.targetIds.length).arg(root.videos.length)
            : qsTr("%1 video trong lượt này").arg(root.targetIds.length)
        readonly property var visibleIds: root.visibleVideos.map(video => video.videoId)
        allSelected: visibleIds.length > 0 && visibleIds.every(id => root.selectedIds.includes(id))
        selectEnabled: visibleIds.length > 0
        selectText: searchField.text.trim().length > 0
            ? (allSelected ? qsTr("Bỏ chọn kết quả") : qsTr("Chọn kết quả"))
            : (allSelected ? qsTr("Bỏ chọn tất cả") : qsTr("Chọn tất cả"))
        onSelectRequested: {
            const results = new Set(visibleIds);
            root.selectedIds = allSelected ? root.selectedIds.filter(id => !results.has(id))
                : [...new Set([...root.selectedIds, ...visibleIds])];
        }
        StudioButton {
            visible: root.selectedIds.length > 0 && (!selectionControls.allSelected
                || root.selectedIds.length !== selectionControls.visibleIds.length)
            text: qsTr("Bỏ chọn")
            variant: "ghost"
            onClicked: root.selectedIds = []
        }
    }
    Text {
        Layout.fillWidth: true
        visible: root.reviewCount > 0
        text: qsTr("%1 video cần duyệt phụ đề, không nằm trong lượt xử lý này.").arg(root.reviewCount)
        color: Theme.textMuted
        font.pixelSize: TypeScale.metadata
        wrapMode: Text.WordWrap
    }
    Text {
        Layout.fillWidth: true
        visible: searchField.visible && root.visibleVideos.length === 0
        text: qsTr("Không tìm thấy video")
        color: Theme.textMuted
        font.pixelSize: TypeScale.metadata
    }
    ListView {
        id: list
        objectName: "batchScopeVideoList"
        visible: root.scope === "selection"
        Layout.fillWidth: true
        Layout.preferredHeight: Math.min(276, contentHeight)
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        reuseItems: true
        model: root.scope === "selection" ? root.visibleVideos : []
        spacing: Theme.space4
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        delegate: VideoSelectionRow {
            id: card
            required property int index
            required property var modelData
            readonly property string videoId: String(modelData.videoId)
            badgeState: TaskPresentation.batchState(modelData.status || "pending", modelData.step, modelData.runKind,
                modelData.pausePoint)
            badgeLabel: TaskPresentation.batchLabel(badgeState, modelData.pausePoint)
            label: String(modelData.name || "")
            selected: root.selectedIds.includes(videoId)
            thumbnailSource: modelData.thumbnailSource || ""
            width: list.width - Theme.space16
            height: implicitHeight
            onSelectionFocused: list.positionViewAtIndex(card.index, ListView.Contain)
            onSelectionRequested: selected => root.toggleVideo(card.videoId, selected)
        }
    }
}
