pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

AppDialog {
    id: root
    property var controller: AppController
    property var configuration: ({})
    property string destination: ""
    property bool destinationExists: false
    property bool processBeforeExport: false
    property bool batchMode: false
    property var timelineRange: null
    property var batchConflictRequest: null
    property string batchConflictError: ""
    readonly property bool reuseUnchanged: processBeforeExport && processingMode.currentValue === "reuse"
    readonly property bool lockedBatchScope: batchMode && batchScope.lockedSet !== null
    readonly property bool canExportAudio: !root.batchMode && !root.processBeforeExport && !!root.configuration.audioAvailable
    readonly property bool audioOnly: root.canExportAudio && exportFormat.currentValue === "wav"
    readonly property bool targetExportActive: (root.controller.videoExportJobs || []).some(job =>
        job.videoId === (root.configuration.videoId || "") &&
        (["pending", "rendering", "exporting"].indexOf(job.status) >= 0
         || root.controller.videoExportBusy && ["paused", "awaiting_review"].indexOf(job.status) >= 0))
    title: batchMode ? (!processBeforeExport ? qsTr("Xuất hàng loạt")
        : lockedBatchScope ? qsTr("Xử lý và xuất video đã chọn") : qsTr("Xử lý và xuất hàng loạt"))
        : processBeforeExport ? qsTr("Xử lý và xuất video")
        : audioOnly ? qsTr("Xuất âm thanh") : qsTr("Xuất video")
    subtitle: ""
    preferredWidth: batchMode ? 680 : 600
    bodySpacing: Theme.space12
    onClosed: resetBatchConflictCheck()

    function resetBatchConflictCheck() {
        batchConflictRequest = null;
        batchConflictError = "";
    }

    function openConfigured(processFirst, requestedRange) {
        resetBatchConflictCheck();
        const settings = controller.manualExportSettings();
        if (requestedRange && (settings.videoId !== requestedRange.videoId
                || Number(settings.sourceGeneration || 0) !== requestedRange.generation))
            return;
        batchMode = false;
        processBeforeExport = processFirst;
        processingMode.currentIndex = processFirst && settings.batchVideo ? 1 : 0;
        configuration = settings;
        exportFormat.currentIndex = 0;
        timelineRange = requestedRange || null;
        exportRange.currentIndex = !processFirst && (timelineRange || configuration.keptRangeCount > 0) ? 1 : 0;
        destination = "";
        destinationExists = false;
        quality.currentIndex = Math.max(0, (configuration.presets || []).findIndex(item => item.value === configuration.preset));
        open();
    }
    function openForSelection(processFirst = false) { openConfigured(processFirst, null); }
    function openForManualRange(videoId, startMs, endMs, generation) {
        openConfigured(false, {videoId: videoId, startMs: startMs, endMs: endMs, generation: generation});
    }
    function openForProcessing() { openForSelection(true); }
    function openForBatch(processFirst = true, selectedIds = []) {
        resetBatchConflictCheck();
        batchMode = true;
        processBeforeExport = processFirst;
        processingMode.currentIndex = processFirst ? 1 : 0;
        configuration = controller.batchExportSettings();
        exportFormat.currentIndex = 0;
        timelineRange = null;
        destination = "";
        destinationExists = false;
        exportRange.currentIndex = 0;
        batchScope.scope = selectedIds.length > 0 ? "selection" : processFirst ? "unfinished" : "all";
        batchScope.lockedIds = selectedIds.length > 0 ? selectedIds.slice() : null;
        batchScope.selectedIds = selectedIds;
        batchScope.searchText = "";
        quality.currentIndex = Math.max(0, (configuration.presets || []).findIndex(item => item.value === configuration.preset));
        open();
    }
    function rangeTime(ms) {
        const seconds = Math.floor(ms / 1000);
        return String(Math.floor(seconds / 60)).padStart(2, "0") + ":" + String(seconds % 60).padStart(2, "0")
            + "." + String(ms % 1000).padStart(3, "0");
    }
    function matchesBatchRequest(request) {
        return request && root.batchMode && root.visible
            && request.projectKey === root.configuration.projectKey
            && request.destination === root.destination && request.preset === quality.currentValue
            && request.process === root.processBeforeExport
            && request.reuseUnchanged === root.reuseUnchanged
            && request.videoIds.length === batchScope.targetIds.length
            && request.videoIds.every((id, index) => id === batchScope.targetIds[index]);
    }
    function startBatchRequest(request, conflicts) {
        if (!root.matchesBatchRequest(request))
            return;
        const overwrite = Object.keys(conflicts).length > 0;
        const started = request.reuseUnchanged
            ? root.controller.processBatchTo(request.projectKey, request.videoIds, request.preset,
                request.destination, overwrite, request.process, conflicts, true)
            : root.controller.processBatchTo(request.projectKey, request.videoIds, request.preset,
                request.destination, overwrite, request.process, conflicts);
        if (started) {
            root.close();
        }
    }
    function checkBatchDestination(context) {
        if (!root.matchesBatchRequest(context))
            return;
        root.batchConflictError = "";
        const token = root.controller.requestBatchExportConflicts(context.projectKey,
            context.videoIds, context.destination);
        if (token > 0)
            root.batchConflictRequest = {token: token, context: context};
        else
            root.batchConflictError = qsTr("Chưa thể kiểm tra tệp đích. Hãy thử lại.");
    }
    Connections {
        target: root.controller
        function onBatchExportConflictsReady(token, conflicts, error) {
            const request = root.batchConflictRequest;
            if (!request || request.token !== token)
                return;
            root.batchConflictRequest = null;
            if (!root.matchesBatchRequest(request.context))
                return;
            if (error.length > 0) {
                root.batchConflictError = error;
            } else if (Object.keys(conflicts).length > 0) {
                replaceBatchFiles.request = request.context;
                replaceBatchFiles.conflicts = conflicts;
                replaceBatchFiles.open();
            } else {
                root.startBatchRequest(request.context, conflicts);
            }
        }
    }
    DialogScrollBody {
        maximumBodyHeight: root.availableBodyHeight
        spacing: Theme.space12

        BatchVideoScope {
            id: batchScope
            visible: root.batchMode
            Layout.fillWidth: true
            videos: root.configuration.videos || []
            preserveReview: root.processBeforeExport
        }
        FormSection {
            Layout.fillWidth: true
            visible: root.processBeforeExport
            title: qsTr("Cách xử lý")
            StudioComboBox {
                id: processingMode
                objectName: "exportProcessingMode"
                Layout.fillWidth: true
                textRole: "label"
                valueRole: "value"
                model: [{value: "fresh", label: qsTr("Chạy lại từ đầu")},
                        {value: "reuse", label: root.batchMode || root.configuration.batchVideo
                            ? qsTr("Dùng lại tiến độ đã lưu") : qsTr("Chỉ xử lý phần thay đổi")}]
            }
            Text {
                Layout.fillWidth: true
                visible: root.batchMode
                text: root.reuseUnchanged
                    ? qsTr("Tiếp tục từ phần còn dùng được; video chưa chạy sẽ bắt đầu từ đầu.")
                    : qsTr("Bỏ tiến độ xử lý đã lưu của các video trong phạm vi trên.")
                wrapMode: Text.WordWrap
                color: Theme.textMuted
                font.pixelSize: TypeScale.metadata
            }
        }
        AppDialog {
            id: restartBatch
            objectName: "confirmBatchRestartDialog"
            property var request: null
            title: qsTr("Chạy lại %1 video từ đầu?").arg(request ? request.videoIds.length : 0)
            onClosed: request = null
            Text {
                Layout.fillWidth: true
                text: qsTr("Tiến độ xử lý đã lưu của các video này sẽ bị bỏ. Video nguồn và video ngoài phạm vi đã chọn không thay đổi.")
                color: Theme.text
                font.pixelSize: TypeScale.control
                wrapMode: Text.WordWrap
            }
            footerActions: [
                StudioButton { text: qsTr("Hủy"); onClicked: restartBatch.close() },
                StudioButton {
                    text: qsTr("Chạy lại từ đầu")
                    objectName: "confirmBatchRestart"
                    variant: "danger"
                    onClicked: {
                        const request = restartBatch.request;
                        restartBatch.close();
                        root.checkBatchDestination(request);
                    }
                }
            ]
        }
        AppDialog {
            id: replaceBatchFiles
            objectName: "replaceBatchExportFiles"
            property var request: null
            property var conflicts: ({})
            onClosed: { request = null; conflicts = ({}); }
            title: qsTr("Thay thế tệp đã có?")
            Text {
                Layout.fillWidth: true
                text: qsTr("Có %1 tệp trùng tên trong số video đã chọn. Bạn muốn thay thế khi xuất?")
                    .arg(Object.keys(replaceBatchFiles.conflicts).length)
                color: Theme.text
                font.pixelSize: TypeScale.control
                wrapMode: Text.Wrap
            }
            footerActions: [
                StudioButton { text: qsTr("Hủy"); onClicked: replaceBatchFiles.close() },
                StudioButton {
                    objectName: "confirmBatchOverwrite"
                    text: qsTr("Thay thế")
                    variant: "primary"
                    onClicked: {
                        const request = replaceBatchFiles.request;
                        const conflicts = replaceBatchFiles.conflicts;
                        replaceBatchFiles.close();
                        root.startBatchRequest(request, conflicts);
                    }
                }
            ]
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !root.batchMode
            spacing: Theme.space12
            Text {
                text: qsTr("Tên tệp")
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.metadata
            }
            Text {
                objectName: "exportFilename"
                Layout.fillWidth: true
                text: root.destination.length > 0
                    ? root.destination.replace(/\\/g, "/").split("/").pop()
                    : root.audioOnly ? String(root.configuration.filename || "").replace(/\.mp4$/i, ".wav")
                    : root.configuration.filename || ""
                textFormat: Text.PlainText
                elide: Text.ElideMiddle
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.control
                font.weight: Font.Medium
            }
        }
        FormSection {
            Layout.fillWidth: true
            visible: !root.batchMode && !root.processBeforeExport
                && (root.timelineRange || (root.configuration.segments || []).length > 0)
            title: qsTr("Phạm vi xuất")
            StudioComboBox {
                id: exportRange
                objectName: "exportRange"
                Layout.fillWidth: true
                textRole: "label"
                valueRole: "value"
                model: {
                    const scopes = [{value: "", label: qsTr("Toàn bộ video")}];
                    if (root.timelineRange)
                        scopes.push({value: "@range", label: qsTr("Vùng chọn · %1 – %2")
                            .arg(root.rangeTime(root.timelineRange.startMs)).arg(root.rangeTime(root.timelineRange.endMs))});
                    if (root.configuration.keptRangeCount > 0)
                        scopes.push({value: "@kept", label: root.configuration.keptRangeCount === 1
                            ? qsTr("Chỉ phần giữ lại") : qsTr("Nối phần giữ lại · %1 đoạn")
                                .arg(root.configuration.keptRangeCount)});
                    return scopes.concat((root.configuration.segments || []).map(function(segment, index) {
                        return {value: segment.id, label: qsTr("Đoạn %1 · %2 – %3").arg(index + 1)
                            .arg(root.rangeTime(segment.startMs)).arg(root.rangeTime(segment.endMs))};
                    }));
                }
            }
            Text {
                Layout.fillWidth: true
                visible: exportRange.currentValue === "@kept"
                text: qsTr("Bỏ qua khoảng trống trên track Kết quả · %1 trên timeline.")
                    .arg(root.rangeTime(root.configuration.keptDurationMs || 0))
                color: Theme.textMuted
                font.pixelSize: TypeScale.metadata
                wrapMode: Text.WordWrap
            }
        }
        FormSection {
            visible: root.canExportAudio
            Layout.fillWidth: true
            title: qsTr("Định dạng")
            StudioComboBox {
                id: exportFormat
                objectName: "exportFormat"
                Layout.fillWidth: true
                textRole: "label"
                valueRole: "value"
                model: [{value: "mp4", label: qsTr("Video · MP4")},
                        {value: "wav", label: qsTr("Bản phối âm thanh · WAV")}]
                onActivated: {
                    root.destination = "";
                    root.destinationExists = false;
                }
            }
        }
        FormSection {
            Layout.fillWidth: true
            title: qsTr("Chất lượng video")
            visible: !root.audioOnly
            StudioComboBox {
                id: quality
                objectName: "exportQuality"
                Layout.fillWidth: true
                model: root.configuration.presets || []
                textRole: "label"
                valueRole: "value"
            }
            Text {
                Layout.fillWidth: true
                visible: !root.processBeforeExport && !root.configuration.ready
                text: qsTr("Video sẽ được dựng khi xuất.")
                textFormat: Text.PlainText
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.metadata
                wrapMode: Text.WordWrap
            }
        }
        FormSection {
            Layout.fillWidth: true
            title: qsTr("Vị trí lưu")
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space8
                AppTextField {
                    Layout.fillWidth: true
                    readOnly: true
                    text: root.destination
                    placeholderText: qsTr("Chưa chọn vị trí lưu")
                    accessibleName: root.audioOnly ? qsTr("Đường dẫn xuất âm thanh") : qsTr("Đường dẫn xuất video")
                }
                StudioButton {
                    objectName: "chooseExportDestination"
                    text: qsTr("Chọn…")
                    iconName: "folder"
                    onClicked: {
                        if (root.batchMode) {
                            const projectKey = root.configuration.projectKey;
                            const folder = root.controller.chooseBatchExportFolder();
                            if (folder.length === 0 || projectKey !== root.configuration.projectKey)
                                return;
                            root.destination = folder;
                            return;
                        }
                        const path = root.audioOnly ? root.controller.chooseAudioExportDestination(root.configuration.videoId)
                            : root.controller.chooseVideoExportDestination(root.configuration.videoId);
                        if (path.length > 0) {
                            root.destination = path;
                            root.destinationExists = root.controller.exportDestinationExists(path);
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                visible: root.batchMode && root.batchConflictError.length > 0
                text: root.batchConflictError
                textFormat: Text.PlainText
                color: Theme.textMuted
                wrapMode: Text.WordWrap
                font.pixelSize: TypeScale.metadata
            }
        }
    }
    footerActions: [
        StudioButton { text: qsTr("Hủy"); variant: "ghost"; onClicked: root.close() },
        DeferredActionButton {
            objectName: "confirmVideoExport"
            readyText: root.batchConflictRequest ? qsTr("Đang kiểm tra tệp…")
                : root.processBeforeExport ? (root.batchMode && batchScope.targetIds.length > 0
                    ? qsTr("Xử lý và xuất %1 video").arg(batchScope.targetIds.length)
                    : qsTr("Xử lý và xuất")) : qsTr("Xuất")
            variant: "primary"
            actionEnabled: root.destination.length > 0
                && !root.batchConflictRequest
                && (!root.batchMode || batchScope.targetIds.length > 0)
                && (root.processBeforeExport && !root.batchMode
                    ? !root.targetExportActive : !root.controller.videoExportBusy)
                && (root.batchMode || (!root.controller.isSelectedVideoProcessing
                    && !root.controller.isSelectedVideoQueued))
            actionContext: ({ batch: root.batchMode, process: root.processBeforeExport,
                reuseUnchanged: root.reuseUnchanged,
                audio: root.audioOnly,
                projectKey: root.configuration.projectKey || "", videoIds: batchScope.targetIds.slice(),
                videoId: root.configuration.videoId || "", preset: quality.currentValue,
                destination: root.destination, overwrite: root.destinationExists, segmentId: exportRange.currentValue || "",
                timelineRange: root.timelineRange, sourceGeneration: Number(root.configuration.sourceGeneration || 0) })
            onExecute: context => {
                if (!context || context.videoId !== (root.configuration.videoId || "")
                        || context.audio !== root.audioOnly || context.destination !== root.destination
                        || context.reuseUnchanged !== root.reuseUnchanged
                        || context.projectKey !== (root.configuration.projectKey || ""))
                    return;
                if (context.batch) {
                    if (!root.matchesBatchRequest(context))
                        return;
                    if (context.process && !context.reuseUnchanged) {
                        restartBatch.request = context;
                        restartBatch.open();
                    } else {
                        root.checkBatchDestination(context);
                    }
                    return;
                }
                const started = context.audio
                    ? root.controller.exportManualAudioTo(context.videoId, context.destination, context.overwrite,
                        context.segmentId, context.timelineRange ? context.timelineRange.startMs : -1,
                        context.timelineRange ? context.timelineRange.endMs : -1, context.sourceGeneration)
                    : context.process
                    ? (context.reuseUnchanged
                        ? root.controller.processVideoTo(context.videoId, context.preset, context.destination, context.overwrite, true)
                        : root.controller.processVideoTo(context.videoId, context.preset, context.destination, context.overwrite))
                    : context.segmentId === "@range" && context.timelineRange
                    ? root.controller.exportManualRangeTo(context.videoId, context.preset, context.destination,
                        context.overwrite, context.timelineRange.startMs, context.timelineRange.endMs, context.sourceGeneration)
                    : context.segmentId
                    ? root.controller.exportVideoSegmentTo(context.videoId, context.preset, context.destination, context.overwrite, context.segmentId)
                    : root.controller.exportVideoTo(context.videoId, context.preset, context.destination, context.overwrite);
                if (started)
                    root.close();
            }
        }
    ]
}
