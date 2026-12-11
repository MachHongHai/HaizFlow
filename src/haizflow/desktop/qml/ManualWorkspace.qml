pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."
import "TimelineViewport.js" as TimelineViewport
import "PositionKeyframes.js" as PositionKeyframes

Item {
    id: root

    focus: true
    clip: true

    signal requestUrlImport()
    signal requestDownloadProjectImport()

    property int selectedStageIndex: 0
    property int selectedSubtitleIndex: -1
    property bool comparing: Boolean(AppController.manualEditorLayout.compare)
    property real previewZoomPercent: 100
    readonly property var dockPlacements: ({ "tools": "left", "media": "left", "properties": "right", "tasks": "right" })
    property string rightActivePanel: String(AppController.manualEditorWorkspace.rightActive || "tasks")
    property string leftActivePanel: String(AppController.manualEditorWorkspace.leftActive || "tools")
    property bool leftCollapsed: Boolean(AppController.manualEditorWorkspace.leftCollapsed)
    property bool rightCollapsed: Boolean(AppController.manualEditorWorkspace.rightCollapsed)
    property int leftDockWidth: Number(AppController.manualEditorWorkspace.leftWidth || 240)
    property int timelineDesiredHeight: Number(AppController.manualEditorLayout.timelineHeight || 280)
    property string activeMonitor: String(AppController.manualEditorWorkspace.monitor || "result")
    readonly property var dockOrder: ["tools", "properties", "tasks"]
    property bool layoutReady: false
    property bool restoringView: false
    property bool sourceReplacementPending: false
    function saveEditorView() {
        if (!restoringView && previewVideoId.length > 0)
            AppController.saveEditorViewState(previewVideoId, {
                stage: selectedStageIndex, rightActive: rightActivePanel, monitor: activeMonitor
            });
    }
    function restoreEditorView() {
        restoringView = true;
        const view = AppController.editorViewState(previewVideoId);
        // Older workspaces persisted the redundant export inspector.
        selectedStageIndex = Number(view.stage || 0) === 6 ? 0 : Number(view.stage || 0);
        rightActivePanel = String(view.rightActive || "tasks");
        activeMonitor = String(view.monitor || "result");
        restoringView = false;
    }
    onRightActivePanelChanged: if (layoutReady) saveEditorView()
    onActiveMonitorChanged: if (layoutReady) saveEditorView()
    onComparingChanged: {
        if (layoutReady)
            layoutSaveTimer.restart();
    }
    function panelsFor(side) {
        // The right side is one contextual inspector, not two competing tabs.
        return side === "left" ? ["media", "tools"] : [activePanelFor("right")];
    }
    function activePanelFor(side) {
        return side === "left" ? leftActivePanel
            : rightActivePanel === "properties" ? "properties" : "tasks";
    }
    function isPanelActive(panelId) {
        const side = String(dockPlacements[panelId] || "");
        return side.length > 0 && activePanelFor(side) === panelId;
    }
    function panelHost(panelId) {
        const side = String(dockPlacements[panelId] || "");
        if (side === "left") return leftDock.contentHost;
        return rightDock.contentHost;
    }
    function activatePanel(panelId, side) {
        if (side === "right" && (panelId === "properties" || panelId === "tasks")) {
            rightActivePanel = panelId;
            rightCollapsed = false;
        }
        if (side === "left" && (panelId === "media" || panelId === "tools"))
            leftActivePanel = panelId;
        layoutSaveTimer.restart();
    }
    function saveWorkspaceLayout() {
        AppController.saveManualEditorWorkspace({
            "placements": dockPlacements,
            "leftActive": leftActivePanel,
            "rightActive": activePanelFor("right"),
            "leftWidth": leftCollapsed ? leftDockWidth : Math.round(leftDock.width),
            "leftCollapsed": leftCollapsed,
            "rightCollapsed": rightCollapsed,
            "monitor": activeMonitor
        });
    }
    function resetWorkspaceLayout() {
        rightActivePanel = "tasks";
        leftActivePanel = "tools";
        leftCollapsed = false;
        rightCollapsed = false;
        leftDockWidth = 240;
        activeMonitor = "result";
        comparing = false;
        layoutSaveTimer.restart();
    }
    readonly property bool subtitleOwnerMatches: AppController.manualSubtitleModel.videoId === AppController.selectedVideoId
    readonly property var segments: subtitleOwnerMatches ? AppController.manualSubtitleModel.displaySegments : []
    readonly property var subtitleSearchIndex: TimelineViewport.buildIndex(segments, false)
    readonly property var editorModel: AppController.manualEditorDocumentModel
    readonly property var captionSegments: {
        if (editorModel.videoId !== AppController.selectedVideoId)
            return segments;
        const captions = editorModel.subtitleSegments;
        return captions.length > 0 ? captions : segments;
    }
    readonly property var narrationTimings: AppController.manualPreviewAudio.voiceTimings || ({})
    readonly property var rendererSegments: captionSegments.filter(function(segment) {
        return !root.subtitleTransformDraft || (Number(segment.start || 0) <= comparePreview.positionSeconds
            && Number(segment.end || 0) > comparePreview.positionSeconds);
    }).map(function(segment) {
        const voice = root.narrationTimings[String(segment.segment_id || "")];
        // Use the audible, fitted duration, not the original ASR slot. Never
        // borrow an old clip's clock after its text has changed.
        if (voice && String(voice.text || "").trim() === String(segment.text || "").trim()
                && Math.abs(Number(voice.start) - Number(segment.start)) < 0.05
                && Number(voice.end) > Number(segment.start))
            segment = Object.assign({}, segment, {_speech_end: Math.min(Number(segment.end), Number(voice.end))});
        if (root.subtitleTransformDraft)
            segment = Object.assign({}, segment, {
                _style: Object.assign({}, segment._style || root.editorSubtitleStyle, root.subtitleTransformDraft)
            });
        return segment;
    })
    readonly property var editorSubtitleStyle: editorModel.defaultSubtitleStyle || ({})
    readonly property var selectedEditorClip: editorModel.selectedClip || ({})
    property var titleRequest: null
    onSelectedEditorClipChanged: {
        if (String(selectedEditorClip.track_id || "") !== "subtitles")
            return;
        const segmentId = String(selectedEditorClip.segment_id || "");
        const index = segments.findIndex(function(segment) {
            return String(segment.segment_id || "") === segmentId;
        });
        if (index >= 0)
            selectedSubtitleIndex = index;
    }
    readonly property var selectedEditorClipIds: editorModel.selectedClipIds || []
    onSelectedEditorClipIdsChanged: {
        if (root.titleRequest && root.titleRequest.clipId
                && !root.selectedEditorClipIds.includes(root.titleRequest.clipId))
            root.titleRequest = null;
    }
    readonly property bool editorHasSelection: selectedEditorClipIds.length > 0
    readonly property bool editorSourceSelected: String(selectedEditorClip.track_id || "") === "source-video"
    property bool timelineSnappingEnabled: true
    property string previewVideoId: ""
    property bool applyingSubtitleEdit: false
    property bool subtitleTransformActive: false
    property var subtitleTransformDraft: null
    property bool watermarkTransformActive: false
    property bool ocrTransformActive: false
    property var ocrRegionDrafts: ({})
    property var ocrModeDrafts: ({})
    readonly property var ocrLayers: editorModel.ocrLayers || []
    readonly property var unresolvedOcrTrackIds: ocrLayers.filter(function(layer) {
        return layer.primary && Object.keys(layer.region || {}).length === 0;
    }).map(function(layer) { return String(layer.track_id); })
    readonly property var timelineEditorTracks: (editorModel.tracks || []).filter(function(track) {
        return root.unresolvedOcrTrackIds.indexOf(String(track.track_id)) < 0;
    })
    readonly property var mainTrackClips: editorModel.mainSourceClips && editorModel.videoId === AppController.selectedVideoId
        ? editorModel.mainSourceClips || [] : []
    property string selectedMainClipId: ""
    property string mainSelectionVideoId: ""
    readonly property var timelineEditorClips: (editorModel.clips || []).filter(function(clip) {
        return root.unresolvedOcrTrackIds.indexOf(String(clip.track_id)) < 0
            && (!root.mainTrackClips.length || clip.track_id !== "source-video");
    }).concat(mainTrackClips)
    readonly property var imageTracks: timelineEditorTracks.filter(track => /^manual-(image|video)-/.test(String(track.track_id)))
    readonly property int selectedImageLayer: imageTracks.findIndex(track => track.track_id === selectedEditorClip.track_id)
    readonly property bool selectedTrackLocked: timelineEditorTracks.some(track =>
        track.track_id === selectedEditorClip.track_id && track.locked)
    readonly property var selectedPositionPoints: selectedImageLayer >= 0
        ? PositionKeyframes.times(selectedEditorClip) : []
    readonly property int localPositionMs: Math.round(comparePreview.positionSeconds * 1000)
        - Number(selectedEditorClip.start_ms || 0)
    readonly property bool insideVisualClip: localPositionMs >= 0
        && localPositionMs < Number(selectedEditorClip.duration_ms || 0)
    readonly property bool previewPlaying: comparePreview.resultPlaybackRequested || comparePreview.inputPlaybackRequested
    readonly property int localPositionPoint: PositionKeyframes.near(selectedPositionPoints, localPositionMs)
    readonly property bool atPositionPoint: localPositionPoint >= 0
    readonly property var selectedImagePreviewPosition: selectedImageLayer >= 0
        ? ((comparePreview.editorOverlays.find(clip => clip.clip_id === selectedEditorClip.clip_id) || {}).transform || ({}))
        : ({})
    readonly property bool canEditTimelineLayers: manualEditorToolbar.outputFormatEditable
        && manualEditorToolbar.exportEnabled && !AppController.mediaImportBusy && !root.sourceReplacementPending
    readonly property string selectedOcrLayerId: String(selectedEditorClip.kind || "") === "ocr"
        ? String(selectedEditorClip.clip_id) : "ocr-source-region"
    readonly property var selectedOcrLayer: ocrLayers.find(function(layer) {
        return String(layer.clip_id) === root.selectedOcrLayerId;
    }) || ({})
    readonly property var ocrRegionDraft: ocrRegionDrafts[selectedOcrLayerId] || null
    property bool subtitleAudioRefreshPending: false
    property bool subtitleVisualRefreshPending: false
    property bool initialMediaLoad: true
    readonly property int subtitleToolIndex: 2
    readonly property int imageToolIndex: 3
    readonly property int watermarkToolIndex: 7
    readonly property var stageIds: [
        "source", "translation", "subtitle", "image", "voice", "audio", "export"
    ]
    // qmllint disable missing-property
    readonly property var availableToolModel: AppController.manualToolModel
    readonly property var toolModel: availableToolModel.length > 0
        ? availableToolModel : [
            { "label": qsTr("Nguồn"), "state": "blocked", "canRun": false },
            { "label": qsTr("Nhận dạng & dịch"), "state": "blocked", "canRun": false },
            { "label": qsTr("Phụ đề"), "state": "blocked", "canRun": false },
            { "label": qsTr("Hình ảnh"), "state": "blocked", "canRun": false },
            { "label": qsTr("Giọng đọc"), "state": "blocked", "canRun": false },
            { "label": qsTr("Âm thanh"), "state": "blocked", "canRun": false },
            { "label": qsTr("Xuất"), "state": "blocked", "canRun": false }
        ]
    readonly property var emptyEditorTracks: [
        { "track_id": "source-video", "kind": "source_video", "name": qsTr("Video nguồn"), "visible": true },
        { "track_id": "subtitles", "kind": "subtitle", "name": qsTr("Phụ đề"), "visible": true },
        { "track_id": "voice", "kind": "voice", "name": qsTr("Giọng đọc"), "visible": true },
        { "track_id": "source-audio", "kind": "source_audio", "name": qsTr("Âm thanh nguồn"), "visible": true },
        { "track_id": "music", "kind": "music", "name": qsTr("Nhạc nền"), "visible": true }
    ]
    readonly property var previewMedia: AppController.reviewPreviewMedia || ({})
    readonly property var previewRenderLayout: previewMedia.subtitleRenderLayout || ({})
    readonly property bool subtitleLayoutOverride: Boolean(AppController.subtitleLayoutOverride)
    readonly property int activeSubtitleFontSize: Number(
        subtitleTransformDraft ? subtitleTransformDraft.font_size
        : editorSubtitleStyle.font_size !== undefined ? editorSubtitleStyle.font_size
        : (previewRenderLayout.fontSize || AppController.subtitleFontSize))
    readonly property int activeSubtitlePositionX: Number(
        subtitleTransformDraft ? subtitleTransformDraft.position_x_percent
        : editorSubtitleStyle.position_x_percent !== undefined ? editorSubtitleStyle.position_x_percent
        : (previewRenderLayout.positionXPercent || AppController.subtitlePositionXPercent))
    readonly property int activeSubtitlePositionY: Number(
        subtitleTransformDraft ? subtitleTransformDraft.position_y_percent
        : editorSubtitleStyle.position_y_percent !== undefined ? editorSubtitleStyle.position_y_percent
        : (previewRenderLayout.positionYPercent || AppController.subtitlePositionYPercent))
    readonly property int activeSubtitleBoxWidth: Number(
        subtitleTransformDraft ? subtitleTransformDraft.max_width_percent
        : editorSubtitleStyle.max_width_percent !== undefined ? editorSubtitleStyle.max_width_percent
        : (previewRenderLayout.boxWidthPercent || AppController.subtitleBoxWidthPercent))
    readonly property int activeSubtitleBoxHeight: Number(subtitleTransformDraft
        ? subtitleTransformDraft.box_height_percent : editorSubtitleStyle.box_height_percent !== undefined
        ? editorSubtitleStyle.box_height_percent : AppController.subtitleBoxHeightPercent)
    readonly property int activeSubtitleOutline: Number(
        editorSubtitleStyle.outline_width !== undefined ? editorSubtitleStyle.outline_width
        : (previewRenderLayout.outline || Math.max(2, Math.round(activeSubtitleFontSize * 0.09))))
    readonly property int subtitleOutputHeight: Math.max(
        1,
        Number(previewRenderLayout.outputHeight || previewMedia.videoHeight || 1080)
    )
    readonly property bool hasTimelineOutput: AppController.hasSelectedOutput
        && Number(root.previewMedia.outputSpeed || 1) === 1
    readonly property url currentResultSource: String(AppController.editorPreviewSource || "").length > 0
        ? AppController.editorPreviewSource
        : root.hasTimelineOutput
            ? AppController.selectedOutputSource
            : AppController.selectedInputSource
    readonly property int previewSubtitleIndex: subtitleIndexAt(comparePreview.positionSeconds)
    readonly property var previewSubtitle: previewSubtitleIndex >= 0
        && previewSubtitleIndex < segments.length
        ? segments[previewSubtitleIndex] : ({})
    readonly property int subtitleOutputWidth: Math.max(
        1,
        Number(previewRenderLayout.outputWidth || previewMedia.videoWidth || 1920)
    )
    readonly property int subtitleLayoutWidth: Math.max(
        24, Math.round(subtitleOutputWidth * activeSubtitleBoxWidth / 100))
    readonly property int subtitleLayoutHeight: Math.max(20, Math.round(
        subtitleOutputHeight * activeSubtitleBoxHeight / 100))
    readonly property var previewSubtitleFrame: AppController.subtitleOverlayRenderer.frame
    readonly property ActivityLogDialog technicalLogDialog: technicalLogLoader.item as ActivityLogDialog
    readonly property string previewSubtitleFragment: String(previewSubtitleFrame.text || "")
    readonly property real previewSubtitleKaraokeProgress: Number(previewSubtitleFrame.progress || 0)
    // qmllint enable missing-property

    onSelectedStageIndexChanged: {
        if (layoutReady)
            saveEditorView();
        if (layoutReady && selectedStageIndex === 3)
            manualSubtitleTimeline.revealMaskTracks();
        if (selectedStageIndex !== subtitleToolIndex)
            subtitleTransformActive = false;
        if (selectedStageIndex !== watermarkToolIndex)
            watermarkTransformActive = false;
        if (selectedStageIndex !== imageToolIndex)
            ocrTransformActive = false;
        else
            ocrTransformActive = true;
    }

    function warmTool(index) {
        const capability = index === 1 && AppController.manualHasImportedSrt ? "translation" : ({
            0: "separation",
            1: "recognition",
            3: "ocr",
            4: "voice"
        })[index] || "";
        if (capability.length === 0)
            return;
        AppController.warmCapabilities(capability, {
            device: AppController.processingDevice,
            model: AppController.speechRecognitionModel,
            language: AppController.targetLanguage,
            provider: AppController.ttsProvider
        });
        if (index === 1 && capability !== "translation")
            AppController.warmCapabilities("translation", {
                device: AppController.processingDevice,
                language: AppController.targetLanguage
            });
    }

    function subtitleIndexAt(seconds) {
        return TimelineViewport.subtitleAt(root.subtitleSearchIndex, seconds);
    }

    function reloadSegments() {
        if (applyingSubtitleEdit)
            return;
        AppController.loadManualSubtitles();
        if (segments.length === 0) {
            selectedSubtitleIndex = -1;
            subtitleTransformActive = false;
        } else {
            selectedSubtitleIndex = Math.max(0, Math.min(selectedSubtitleIndex, segments.length - 1));
        }
    }

    function schedulePreview() {
        if (AppController.projectType !== "manual" || sourceReplacementPending)
            return;
        previewTimer.restart();
    }

    function refreshCompletedPreview(videoId) {
        if (!root.visible || AppController.projectType !== "manual"
                || root.sourceReplacementPending || !root.subtitleOwnerMatches
                || videoId !== root.previewVideoId || videoId !== AppController.selectedVideoId
                || root.editorModel.videoId !== videoId)
            return;
        previewTimer.stop();
        AppController.requestEditorPreview(JSON.stringify(root.segments), comparePreview.positionSeconds);
    }

    function commitSubtitleTiming(index, start, end) {
        if (index < 0 || index >= segments.length)
            return false;
        return AppController.saveManualSubtitleTiming(String(segments[index].segment_id), start, end);
    }

    function dismissSubtitleEditor() {
        subtitleTransformDraft = null;
        stageInspector.dismissTextEditor();
        subtitleTransformActive = false;
        AppController.endManualSubtitleEdit();
        root.forceActiveFocus();
    }

    function dismissWatermarkEditor() {
        watermarkTransformActive = false;
        root.forceActiveFocus();
    }

    function selectWatermark() {
        selectedMainClipId = "";
        dismissSubtitleEditor();
        selectedStageIndex = watermarkToolIndex;
        watermarkTransformActive = true;
        AppController.manualEditorDocumentModel.selectClip("watermark-1", false);
        activatePanel("tasks", "right");
    }

    function selectOcrRegion(clipId) {
        selectedMainClipId = "";
        manualSubtitleTimeline.revealMaskTracks();
        dismissSubtitleEditor();
        dismissWatermarkEditor();
        if (clipId && editorModel.selectedClipIds.indexOf(clipId) < 0)
            AppController.manualEditorDocumentModel.selectClip(clipId, false);
        selectedStageIndex = imageToolIndex;
        ocrTransformActive = true;
        activatePanel("tasks", "right");
    }

    function setOcrRegionDraft(clipId, region) {
        ocrRegionDrafts = Object.assign({}, ocrRegionDrafts, {[clipId]: region});
    }

    function discardOcrRegionDraft(clipId) {
        const key = clipId || selectedOcrLayerId;
        const regions = Object.assign({}, ocrRegionDrafts);
        const modes = Object.assign({}, ocrModeDrafts);
        delete regions[key];
        delete modes[key];
        ocrRegionDrafts = regions;
        ocrModeDrafts = modes;
        ocrTransformActive = false;
    }

    function selectEditorClip(clipId) {
        selectedMainClipId = "";
        if (AppController.manualEditorDocumentModel.selectedClipIds.indexOf(clipId) < 0)
            AppController.manualEditorDocumentModel.selectClip(clipId, false);
        const selected = AppController.manualEditorDocumentModel.selectedClip;
        if (String(selected.track_id || "") === "titles") {
            root.openTitleEditor(clipId, 0, 0);
            return;
        }
        root.titleRequest = null;
        if (String(selected.kind || "") === "ocr") {
            root.selectOcrRegion(clipId);
            return;
        }
        const trackId = String(selected.track_id || "");
        if (/^manual-(image|video|audio)-/.test(trackId)) {
            root.dismissSubtitleEditor();
            const start = Number(selected.start_ms || 0) / 1000;
            const end = start + Number(selected.duration_ms || 0) / 1000;
            if (comparePreview.positionSeconds < start || comparePreview.positionSeconds >= end)
                comparePreview.seekTo(start);
        }
        if (trackId === "subtitles") {
            const segmentId = String(selected.segment_id || "");
            const index = segments.findIndex(function(segment) {
                return String(segment.segment_id || "") === segmentId;
            });
            if (index >= 0) {
                selectSubtitle(index, false);
                return;
            }
        }
        const stageByTrack = {
            "source-video": 0, "subtitles": 2, "overlays": 7,
            "voice": 4, "source-audio": 5, "music": 5
        };
        if (stageByTrack[trackId] !== undefined)
            selectedStageIndex = stageByTrack[trackId];
        activatePanel(["subtitles", "source-video", "source-audio", "music"].indexOf(trackId) >= 0
            || clipId === "watermark-1"
            ? "tasks" : "properties", "right");
        root.forceActiveFocus();
    }

    function editImageTransform(clipId, patch, forcePoint) {
        if (root.previewPlaying || !root.canEditTimelineLayers)
            return;
        AppController.editManualPosition(AppController.selectedVideoId, AppController.selectedVideoSourceKey,
            clipId, Math.round(comparePreview.positionSeconds * 1000), patch, forcePoint);
    }

    function removeImagePositionPoint(clipId, timeMs) {
        if (root.previewPlaying || !root.canEditTimelineLayers)
            return;
        AppController.removeManualPositionPoint(AppController.selectedVideoId,
            AppController.selectedVideoSourceKey, clipId, timeMs);
    }

    readonly property string timelineOwner: AppController.selectedVideoId + ":" + AppController.selectedVideoSourceKey
    property string copiedTimelineOwner: ""
    readonly property int editTimeMs: Math.round(comparePreview.positionSeconds * 1000)
    readonly property bool timelineCommandsEnabled: AppController.hasSelectedVideo
        && root.canEditTimelineLayers && !root.previewPlaying

    function timelineCommand(command, options) {
        if (!timelineCommandsEnabled)
            return false;
        const changed = AppController.editManualTimeline(AppController.selectedVideoId, AppController.selectedVideoSourceKey,
            command, options || {});
        if (changed && command === "copy")
            copiedTimelineOwner = timelineOwner;
        return changed;
    }

    function movePositionPoint(id, fromMs, toMs) {
        if (!timelineCommandsEnabled)
            return;
        const moved = AppController.moveManualPositionPoint(AppController.selectedVideoId,
            AppController.selectedVideoSourceKey, id, fromMs, toMs);
        if (moved >= 0) {
            comparePreview.seekTo(moved / 1000);
            root.selectEditorClip(id);
            manualSubtitleTimeline.forceActiveFocus(Qt.OtherFocusReason);
        }
    }

    function splitAtPlayhead(ids) {
        if (!timelineCommandsEnabled)
            return;
        if (selectedMainClipId) {
            mainTrackEdit("split", selectedMainClipId, editTimeMs, "");
        } else if (ids.some(id => root.timelineEditorClips.some(clip => clip.clip_id === id
                && /^manual-(image|video|audio)-/.test(clip.track_id)))) {
            timelineCommand("split", {ids, timeMs: editTimeMs});
        } else {
            AppController.splitResultClip("", editTimeMs);
        }
    }

    function openNote(note) {
        if (timelineCommandsEnabled)
            timelineTextDialog.edit({kind: "note", owner: timelineOwner,
                id: note ? note.marker_id : "", name: note ? note.name : "",
                timeMs: note ? note.time_ms : editTimeMs});
    }

    function mainTrackEdit(command, clipId, value, path) {
        if (timelineCommandsEnabled)
            return AppController.editMainTrack(AppController.selectedVideoId, AppController.selectedVideoSourceKey,
                command, clipId, value, path);
        return false;
    }

    function jumpMainEdit(direction) {
        const cuts = root.mainTrackClips.map(clip => clip.start_ms);
        const last = root.mainTrackClips[root.mainTrackClips.length - 1];
        cuts.push(last.start_ms + last.duration_ms);
        const target = direction > 0 ? cuts.find(ms => ms > root.editTimeMs + 1)
            : cuts.reverse().find(ms => ms < root.editTimeMs - 1);
        if (target !== undefined)
            comparePreview.seekTo(target / 1000);
    }

    onTimelineOwnerChanged: {
        timelineTextDialog.close();
        if (mainSelectionVideoId !== AppController.selectedVideoId)
            selectedMainClipId = "";
        if (previewVideoId) {
            titleRequest = null;
            rangeTools.clearRange();
            selectedSubtitleIndex = -1;
            subtitleTransformDraft = null;
            ocrRegionDrafts = ({});
            ocrModeDrafts = ({});
        }
    }

    onMainTrackClipsChanged: {
        if (selectedMainClipId && editorModel.videoId === AppController.selectedVideoId
                && !mainTrackClips.some(clip => clip.clip_id === selectedMainClipId))
            selectedMainClipId = "";
    }

    function openTitleEditor(clipId, startMs, endMs) {
        selectedMainClipId = "";
        if (!manualEditorToolbar.outputFormatEditable || manualEditorToolbar.exportBusy)
            return;
        root.activatePanel("properties", "right");
        const sourceKey = AppController.selectedVideoSourceKey;
        if (!root.titleRequest || root.titleRequest.sourceKey !== sourceKey || root.titleRequest.clipId !== clipId)
            root.titleRequest = {sourceKey, clipId, startMs, endMs};
    }

    function selectSubtitle(index, seek) {
        selectedMainClipId = "";
        if (index >= 0)
            manualSubtitleTimeline.revealTrack("subtitles");
        stageInspector.dismissTextEditor();
        if (index < 0 || index >= segments.length)
            return;
        selectedSubtitleIndex = index;
        watermarkTransformActive = false;
        selectedStageIndex = subtitleToolIndex;
        subtitleTransformActive = true;
        AppController.beginManualSubtitleEdit(String(segments[index].segment_id));
        AppController.manualEditorDocumentModel.selectClip(
            "subtitle-" + String(segments[index].segment_id), false);
        activatePanel("tasks", "right");
        if (seek)
            comparePreview.seekTo(Number(segments[index].start || 0));
    }

    function selectSubtitleInDialog(index) {
        if (index < 0 || index >= segments.length)
            return;
        selectedSubtitleIndex = index;
        selectedStageIndex = subtitleToolIndex;
        subtitleTransformActive = true;
        AppController.beginManualSubtitleEdit(String(segments[index].segment_id));
        AppController.manualEditorDocumentModel.selectClip(
            "subtitle-" + String(segments[index].segment_id), false);
        comparePreview.seekTo(Number(segments[index].start || 0));
    }

    function finishSubtitleDialogEditing() {
        subtitleTransformActive = false;
        AppController.endManualSubtitleEdit();
        root.forceActiveFocus();
    }

    readonly property string overlayLayoutJson: JSON.stringify({
        outputWidth: subtitleOutputWidth, outputHeight: subtitleOutputHeight,
        layoutWidth: subtitleLayoutWidth, layoutHeight: subtitleLayoutHeight,
        fontSize: activeSubtitleFontSize, outline: activeSubtitleOutline,
        positionXPercent: activeSubtitlePositionX, positionYPercent: activeSubtitlePositionY,
        fontFamily: editorSubtitleStyle.font_family || AppController.subtitleFontFamily,
        fontLanguage: AppController.manualVoiceLanguage,
        textColor: editorSubtitleStyle.text_color || AppController.subtitleTextColor,
        karaokeColor: editorSubtitleStyle.karaoke_color || AppController.subtitleKaraokeColor,
        outlineColor: editorSubtitleStyle.outline_color || AppController.subtitleOutlineColor,
        bold: editorSubtitleStyle.font_weight === undefined
            ? AppController.subtitleBold : Number(editorSubtitleStyle.font_weight) >= 600,
        italic: editorSubtitleStyle.italic === undefined
            ? AppController.subtitleItalic : Boolean(editorSubtitleStyle.italic),
        uppercase: editorSubtitleStyle.uppercase === undefined
            ? AppController.subtitleUppercase : Boolean(editorSubtitleStyle.uppercase),
        shadow: Math.max(
            Math.abs(Number(editorSubtitleStyle.shadow_offset_x || 0)),
            Math.abs(Number(editorSubtitleStyle.shadow_offset_y || AppController.subtitleShadow))
        )
    })
    function requestSubtitleOverlay() {
        if (!visible || previewVideoId !== AppController.selectedVideoId)
            return;
        if (!subtitleTransformDraft) overlayTimer.restart();
        else if (!overlayTimer.running) overlayTimer.start();
    }
    onOverlayLayoutJsonChanged: requestSubtitleOverlay()
    onRendererSegmentsChanged: requestSubtitleOverlay()
    Timer {
        id: overlayTimer
        interval: root.subtitleTransformDraft ? 90 : root.initialMediaLoad ? 300 : 160
        onTriggered: {
            if (!root.visible || root.previewVideoId !== AppController.selectedVideoId || !root.subtitleOwnerMatches)
                return;
            AppController.subtitleOverlayRenderer.configureForVideo(
                root.previewVideoId, JSON.stringify(root.rendererSegments), root.overlayLayoutJson, true,
                Boolean(root.subtitleTransformDraft));
            AppController.subtitleOverlayRenderer.seek(comparePreview.positionSeconds);
        }
    }

    function syncVolumes() {
        AppController.manualPreviewAudio.setVolumes(AppController.originalVolume,
            AppController.ttsVolume, AppController.backgroundMusicVolume);
    }

    Component.onCompleted: {
        previewVideoId = AppController.selectedVideoId;
        restoreEditorView();
        reloadSegments();
        syncVolumes();
        schedulePreview();
        initialLoadTimer.start();
        root.forceActiveFocus();
    }
    Component.onDestruction: {
        saveEditorView();
        layoutSaveTimer.stop();
        if (layoutReady)
            AppController.saveManualEditorLayout(
                Math.round(rightCollapsed ? AppController.manualEditorLayout.inspectorWidth || 340 : rightDock.width),
                Math.round(manualSubtitleTimeline.height), comparing);
        if (layoutReady)
            saveWorkspaceLayout();
        // Close the explicit-save editor before detaching native preview
        // resources. Unsaved text remains a draft and is never committed by
        // route teardown.
        stageInspector.dismissTextEditor();
        AppController.endManualSubtitleEdit();
        AppController.releaseEditorPreview();
    }

    Timer {
        id: layoutSaveTimer
        interval: 400
        repeat: false
        onTriggered: {
            if (root.layoutReady && AppController.hasSelectedVideo)
                AppController.saveManualEditorLayout(
                    Math.round(root.rightCollapsed ? AppController.manualEditorLayout.inspectorWidth || 340 : rightDock.width),
                    Math.round(manualSubtitleTimeline.height), root.comparing);
            if (root.layoutReady && AppController.hasSelectedVideo)
                root.saveWorkspaceLayout();
        }
    }

    Timer {
        id: previewTimer
        interval: root.initialMediaLoad ? 200 : 100
        repeat: false
        onTriggered: AppController.requestEditorPreview(JSON.stringify(root.segments), comparePreview.positionSeconds)
    }

    Timer {
        id: initialLoadTimer
        interval: 900
        repeat: false
        onTriggered: {
            root.initialMediaLoad = false;
            root.layoutReady = true;
        }
    }

    Connections {
        target: AppController

        function onSourceReplacementRequested(videoId) {
            if (videoId === root.previewVideoId) {
                root.titleRequest = null;
                layoutDialogLoader.release();
                rangeTools.clearRange();
                manualSubtitleTimeline.resetTrackGroups();
                root.sourceReplacementPending = true;
                previewTimer.stop();
                overlayTimer.stop();
                root.selectedSubtitleIndex = -1;
                root.subtitleTransformActive = false;
                root.subtitleTransformDraft = null;
                root.watermarkTransformActive = false;
                root.subtitleAudioRefreshPending = false;
                root.subtitleVisualRefreshPending = false;
                root.ocrRegionDrafts = ({});
                root.ocrModeDrafts = ({});
                root.ocrTransformActive = false;
                comparePreview.releaseMedia();
            }
        }

        function onMediaImportChanged() {
            if (!AppController.mediaImportBusy) {
                if (root.sourceReplacementPending)
                    root.restoreEditorView();
                root.sourceReplacementPending = false;
            }
            if (!AppController.mediaImportBusy && String(comparePreview.attachedInputSource).length === 0) {
                root.reloadSegments();
                comparePreview.reloadInputMedia();
                root.schedulePreview();
            }
        }

        function onSelectedVideoChanged() {
            // qmllint disable missing-property
            if (root.previewVideoId !== AppController.selectedVideoId) {
                root.titleRequest = null;
                layoutDialogLoader.release();
                rangeTools.clearRange();
                manualSubtitleTimeline.resetTrackGroups();
                previewTimer.stop();
                overlayTimer.stop();
                root.sourceReplacementPending = false;
                root.saveEditorView();
                comparePreview.resetPlayback();
                AppController.releaseEditorPreview();
                root.previewVideoId = AppController.selectedVideoId;
                root.restoreEditorView();
                root.selectedSubtitleIndex = -1;
                root.subtitleTransformActive = false;
                root.subtitleTransformDraft = null;
                root.watermarkTransformActive = false;
                root.ocrRegionDrafts = ({});
                root.ocrModeDrafts = ({});
                root.ocrTransformActive = false;
                root.subtitleAudioRefreshPending = false;
                root.subtitleVisualRefreshPending = false;
                root.reloadSegments();
            }
            // qmllint enable missing-property
            if (!AppController.mediaImportBusy && String(comparePreview.attachedInputSource).length === 0)
                comparePreview.reloadInputMedia();
            root.schedulePreview();
        }

        function onManualSubtitleSaved() { root.schedulePreview(); }
        function onManualToolPreviewReady(videoId) { Qt.callLater(root.refreshCompletedPreview, videoId); }
        function onPreviewMediaChanged() { root.schedulePreview(); }
        function onOriginalVolumeChanged() { root.syncVolumes(); }
        function onTtsVolumeChanged() { root.syncVolumes(); }
        function onBackgroundMusicVolumeChanged() { root.syncVolumes(); }

    }

    Connections {
        target: root.editorModel
        function onChanged() { root.schedulePreview(); }
    }

    Connections {
        target: AppController.manualPreviewAudio

        function onPositionChanged() {
            // Karaoke follows samples actually presented by QAudioSink, not
            // the decoder clock that may lead it by one Windows audio buffer.
            AppController.subtitleOverlayRenderer.seek(AppController.manualPreviewAudio.positionSeconds);
        }
    }

    Connections {
        target: manualEditorToolbar.insertTools
        function onSubtitleAdded(id) { root.selectEditorClip("subtitle-" + id); }
        function onImageAdded(id) { root.selectEditorClip(id); }
        function onMainVideoRequested(command, path, timeMs) { root.mainTrackEdit(command, "", timeMs, path); }
    }

    Connections {
        target: AppController
        function onManualAssemblyFailed(reason) {
            const detail = reason === "invalid_edit" ? qsTr("Kiểm tra vị trí cắt hoặc số đoạn trên hàng Video chính.")
                : reason === "stale" ? qsTr("Dự án đã thay đổi. Hãy thử lại.")
                : qsTr("Kiểm tra tệp nguồn và dung lượng ổ đĩa. Bản dựng trước vẫn được giữ.");
            AppController.appAlertRequested(qsTr("Chưa thể cập nhật bản ghép"), detail, "warning");
        }
    }

    Connections {
        target: rangeTools
        function onLoopRequested(startSeconds) { comparePreview.startRangePreview(startSeconds); }
        function onTitleRequested(start, end) { root.openTitleEditor("", start, end); }
        function onPositionRequested(seconds) { comparePreview.seekTo(seconds); }
        function onRangeExportRequested(start, end) {
            stageInspector.saveNow();
            AppController.requestManualRangeExport(start, end);
        }
        function onRangeExcludeRequested(start, end) {
            if (AppController.excludeManualExportRange(start, end))
                rangeTools.clearRange();
        }
    }

    Keys.onPressed: function(event) {
        const focusItem = root.Window.window ? root.Window.window.activeFocusItem : null;
        if (focusItem instanceof TextInput || focusItem instanceof TextEdit)
            return;
        if (AppController.manualAssemblyBusy)
            return;
        if (event.isAutoRepeat && event.key !== Qt.Key_J && event.key !== Qt.Key_L)
            return;
        if (event.key === Qt.Key_Escape && manualSubtitleTimeline.mainTrackDrag) {
            manualSubtitleTimeline.mainTrackDrag.cancelMove();
            event.accepted = true;
        } else if (event.modifiers === Qt.NoModifier && root.mainTrackClips.length > 0
                && (event.key === Qt.Key_Up || event.key === Qt.Key_Down)) {
            root.jumpMainEdit(event.key === Qt.Key_Up ? -1 : 1);
            event.accepted = true;
        } else if (event.modifiers === Qt.AltModifier && root.selectedMainClipId
                && (event.key === Qt.Key_Left || event.key === Qt.Key_Right)) {
            const index = root.mainTrackClips.findIndex(clip => clip.clip_id === root.selectedMainClipId);
            const target = index + (event.key === Qt.Key_Left ? -1 : 1);
            event.accepted = index >= 0 && target >= 0 && target < root.mainTrackClips.length
                && root.mainTrackEdit("move", root.selectedMainClipId, target, "");
        } else if ((event.modifiers & Qt.ControlModifier) !== 0 && event.key === Qt.Key_Z) {
            AppController.undoEdit();
            event.accepted = true;
        } else if ((event.modifiers & Qt.ControlModifier) !== 0 && event.key === Qt.Key_Y) {
            AppController.redoEdit();
            event.accepted = true;
        } else if ((event.modifiers & Qt.ControlModifier) !== 0
                && (event.key === Qt.Key_C || event.key === Qt.Key_V || event.key === Qt.Key_D)) {
            const command = event.key === Qt.Key_C ? "copy" : event.key === Qt.Key_V ? "paste" : "duplicate";
            event.accepted = command === "duplicate" && root.selectedMainClipId
                ? root.mainTrackEdit(command, root.selectedMainClipId, 0, "")
                : timelineCommand(command, {ids: root.selectedEditorClipIds, timeMs: root.editTimeMs});
        } else if (event.key === Qt.Key_S && event.modifiers === Qt.NoModifier && root.timelineCommandsEnabled) {
            root.splitAtPlayhead(root.selectedEditorClipIds);
            event.accepted = true;
        } else if (event.key === Qt.Key_M && event.modifiers === Qt.NoModifier && root.timelineCommandsEnabled) {
            root.openNote(null);
            event.accepted = true;
        } else if (event.modifiers === Qt.NoModifier && rangeTools.enabled
                && (event.key === Qt.Key_I || event.key === Qt.Key_O)) {
            if (event.key === Qt.Key_I)
                rangeTools.markStart();
            else
                rangeTools.markEnd();
            event.accepted = true;
        } else if (event.key === Qt.Key_Delete) {
            if (root.selectedMainClipId)
                root.mainTrackEdit("delete", root.selectedMainClipId, 0, "");
            else if (root.editorHasSelection && !root.editorSourceSelected)
                AppController.removeClips(root.selectedEditorClipIds, false);
            event.accepted = true;
        } else if (event.key === Qt.Key_Space) {
            comparePreview.togglePlayback();
            event.accepted = true;
        } else if (event.modifiers === Qt.NoModifier && comparePreview.frameRate > 0
                && (event.key === Qt.Key_Left || event.key === Qt.Key_Right)) {
            comparePreview.stepFrame(event.key === Qt.Key_Left ? -1 : 1);
            event.accepted = true;
        } else if (event.key === Qt.Key_J) {
            comparePreview.shuttleBackward();
            event.accepted = true;
        } else if (event.key === Qt.Key_K) {
            comparePreview.pausePlayback();
            event.accepted = true;
        } else if (event.key === Qt.Key_L) {
            comparePreview.shuttleForward();
            event.accepted = true;
        } else if (event.key === Qt.Key_Plus || event.key === Qt.Key_Equal) {
            manualSubtitleTimeline.zoomAt(
                manualSubtitleTimeline.width / 2,
                manualSubtitleTimeline.zoomFactor * 1.2);
            event.accepted = true;
        } else if (event.key === Qt.Key_Minus) {
            manualSubtitleTimeline.zoomAt(
                manualSubtitleTimeline.width / 2,
                manualSubtitleTimeline.zoomFactor / 1.2);
            event.accepted = true;
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme.space8

        ManualEditorToolbar {
            id: manualEditorToolbar
            Layout.fillWidth: true
            resultSelected: String(root.selectedEditorClip.kind || "") === "result"
            Layout.preferredHeight: 42
            projectTitle: AppController.projectName
            hasVideo: AppController.hasSelectedVideo
            insertTools.controller: AppController
            insertTools.enabled: root.canEditTimelineLayers && rangeTools.enabled && !AppController.manualMediaImportBusy
            insertTools.mediaImportBusy: AppController.manualMediaImportBusy
            insertTools.videoId: AppController.selectedVideoId
            insertTools.sourceKey: AppController.selectedVideoSourceKey
            insertTools.mainTrackEnabled: root.timelineCommandsEnabled
            insertTools.timeMs: Math.round(comparePreview.positionSeconds * 1000)
            titleEnabled: rangeTools.enabled
            previousMainSubtitlesAvailable: AppController.previousMainSubtitlesAvailable
            onPreviousMainSubtitlesRequested: AppController.openPreviousMainSubtitles()
            onTitleRequested: rangeTools.requestTitle()
            atPositionPoint: root.atPositionPoint
            positionPointEnabled: root.canEditTimelineLayers && !root.selectedTrackLocked && root.selectedImageLayer >= 0
                && !root.previewPlaying && root.insideVisualClip
                && root.selectedPositionPoints.length < 32 && !root.atPositionPoint
            positionPointRemoveEnabled: root.canEditTimelineLayers && !root.selectedTrackLocked && root.selectedImageLayer >= 0
                && !root.previewPlaying && root.insideVisualClip && root.atPositionPoint
            onPositionPointRequested: root.editImageTransform(String(root.selectedEditorClip.clip_id), ({}), true)
            onPositionPointRemoveRequested: root.removeImagePositionPoint(String(root.selectedEditorClip.clip_id),
                Number(root.selectedEditorClip.start_ms || 0) + root.localPositionPoint)
            hasOutput: AppController.hasSelectedOutput
            exportEnabled: !AppController.isSelectedVideoProcessing
                && !AppController.isSelectedVideoQueued && !AppController.videoExportBusy
                && !AppController.manualAssemblyBusy
            exportBusy: AppController.selectedVideoExportActive
            hasProject: AppController.hasOpenProject
            canUndo: AppController.canUndoEdit && !AppController.manualAssemblyBusy
            canRedo: AppController.canRedoEdit && !AppController.manualAssemblyBusy
            hasSelection: root.editorHasSelection
            sourceSelected: root.editorSourceSelected
            outputFormat: AppController.outputFormat
            outputSpeed: AppController.outputSpeed
            onOutputSpeedEdited: function(value) {
                if (!manualEditorToolbar.outputFormatEditable) return;
                AppController.setManualOutputSpeed(value);
            }
            outputFormatEditable: stageInspector.editable && !stageInspector.taskQueued && !AppController.manualAssemblyBusy
            onManualLayoutRequested: {
                stageInspector.saveNow();
                layoutDialogLoader.invoke("openFor", [AppController.selectedVideoSourceKey]);
            }
            onOutputFormatEdited: function(value) {
                if (!manualEditorToolbar.outputFormatEditable) return;
                AppController.outputFormat = value;
                stageInspector.saveNow();
            }
            onUndoRequested: AppController.undoEdit()
            onRedoRequested: AppController.redoEdit()
            onExportRequested: {
                if (!manualEditorToolbar.exportEnabled)
                    return;
                stageInspector.saveNow();
                AppController.requestVideoExport();
            }
            onExportProgressRequested: AppController.requestVideoExportProgress()
            onProjectFolderRequested: AppController.openProjectFolder()
            onInputVideoRequested: AppController.openInputFile()
            onVideoFolderRequested: AppController.openVideoFolder()
            onTechnicalLogRequested: {
                if (technicalLogLoader.status === Loader.Ready && root.technicalLogDialog)
                    root.technicalLogDialog.open();
                else
                    technicalLogLoader.active = true;
            }
            onProjectDeleteRequested: AppController.deleteCurrentProject()
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.space12
            Layout.rightMargin: Theme.space12
            visible: AppController.manualAssemblyBusy || AppController.manualHasRetainedPrefix
            spacing: Theme.space8
            BusyIndicator {
                visible: AppController.manualAssemblyBusy
                Layout.preferredWidth: 20
                Layout.preferredHeight: 20
                running: visible
            }
            Text {
                Layout.fillWidth: true
                text: AppController.manualAssemblyBusy ? qsTr("Đang ghép video…")
                    : qsTr("Đã giữ kết quả của đoạn đầu. Đoạn nối thêm chưa được xử lý.")
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.control
                elide: Text.ElideRight
            }
            StudioButton {
                visible: AppController.manualAssemblyBusy
                text: qsTr("Hủy")
                variant: "ghost"
                onClicked: AppController.cancelMainTrackEdit()
            }
        }

        SplitView {
            id: manualEditorSplit
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: Qt.Vertical

            handle: Rectangle {
                implicitHeight: 4
                color: Theme.divider
            }

            SplitView {
                SplitView.fillWidth: true
                SplitView.fillHeight: true
                SplitView.minimumHeight: 220
                orientation: Qt.Horizontal

                handle: Rectangle {
                    implicitWidth: 16
                    color: SplitHandle.hovered || SplitHandle.pressed ? Theme.interactiveMuted : "transparent"

                    Rectangle {
                        anchors.centerIn: parent
                        width: 3
                        height: 52
                        radius: 2
                        color: parent.SplitHandle.hovered || parent.SplitHandle.pressed
                            ? Theme.focus : Theme.outlineStrong
                    }
                }

                EditorDockGroup {
                    id: leftDock
                    SplitView.fillHeight: true
                    SplitView.preferredWidth: collapsed ? 36 : root.leftDockWidth
                    SplitView.minimumWidth: collapsed ? 36 : 180
                    SplitView.maximumWidth: collapsed ? 36 : 480
                    panelIds: root.panelsFor("left")
                    activePanelId: root.activePanelFor("left")
                    collapseSide: "left"
                    collapsed: root.leftCollapsed
                    onCollapseToggled: {
                        if (!collapsed)
                            root.leftDockWidth = Math.round(width);
                        root.leftCollapsed = !collapsed;
                        layoutSaveTimer.restart();
                    }
                    onPanelActivated: function(panelId) { root.activatePanel(panelId, "left"); }
                    onWidthChanged: if (root.layoutReady) layoutSaveTimer.restart()
                }

                ManualComparePreview {
                    id: comparePreview
                    SplitView.fillWidth: true
                    SplitView.fillHeight: true
                    SplitView.minimumWidth: 400
                    emptySource: !AppController.hasSelectedVideo
                    ocrRegion: root.ocrRegionDraft === null
                        ? root.previewMedia.ocrRegion || ({})
                        : Number(root.ocrRegionDraft.width_percent || 0) > 0
                            ? root.ocrRegionDraft : root.previewMedia.detectedOcrRegion || ({})
                    ocrLayers: root.ocrLayers
                    ocrRegionDrafts: root.ocrRegionDrafts
                    selectedOcrLayerId: root.selectedOcrLayerId
                    ocrSourceFrameInOutput: AppController.reviewPreviewMedia.ocrSourceFrameInOutput || ({})
                    ocrInteractive: AppController.canEditSelectedVideo && !AppController.isSelectedVideoQueued
                        && !AppController.mediaImportBusy
                    ocrEditing: root.ocrTransformActive
                    previewZoomPercent: root.previewZoomPercent
                    onPreviewZoomRequested: function(percent) { root.previewZoomPercent = percent; }
                    onOcrEditingRequested: root.selectOcrRegion()
                    onOcrRegionEdited: function(region) { root.setOcrRegionDraft(root.selectedOcrLayerId, region); }
                    onOcrLayerSelected: function(clipId) { root.selectOcrRegion(clipId); }
                    onOcrLayerRegionEdited: function(clipId, region) { root.setOcrRegionDraft(clipId, region); }
                    onOcrApplyRequested: stageInspector.applyImageTreatment()
                    onOcrDiscardRequested: root.discardOcrRegionDraft()
                    onRequestUrlImport: root.requestUrlImport()
                    onRequestDownloadProjectImport: root.requestDownloadProjectImport()
                    comparing: root.comparing
                    onCompareToggled: root.comparing = !root.comparing
                    activeMonitor: root.activeMonitor
                    onMonitorSelected: function(monitorId) {
                        root.activeMonitor = monitorId;
                        layoutSaveTimer.restart();
                    }
                    inputSource: root.sourceReplacementPending ? "" : AppController.selectedInputSource
                    resultSource: root.sourceReplacementPending ? "" : root.currentResultSource
                    resultBaseSource: root.sourceReplacementPending ? "" : AppController.editorPreviewBaseSource
                    resultOutputFormat: String(AppController.editorPreviewBaseSource).length > 0
                        || (String(AppController.editorPreviewSource || "").length === 0 && !root.hasTimelineOutput)
                        ? String(root.previewMedia.liveOutputFormat || "keep_ratio") : "keep_ratio"
                    resultThumbnailOutputFormat: String(root.previewMedia.liveOutputFormat || "keep_ratio")
                    thumbnailSource: AppController.videoThumbnailSource
                    audioPreparationBusy: AppController.manualPreviewAudio.busy
                    previewBusy: AppController.editorPreviewBusy || audioPreparationBusy
                    previewProgress: audioPreparationBusy
                        ? AppController.manualPreviewAudio.progress : AppController.editorPreviewProgress
                    subtitleInteractive: root.previewSubtitleIndex >= 0
                    subtitleEditEnabled: root.subtitleTransformActive
                        && root.selectedSubtitleIndex === root.previewSubtitleIndex
                    subtitleText: root.previewSubtitleFragment
                    subtitleKaraokeProgress: root.previewSubtitleKaraokeProgress
                    subtitleFontSize: root.activeSubtitleFontSize
                    subtitlePositionXPercent: root.activeSubtitlePositionX
                    subtitlePositionYPercent: root.activeSubtitlePositionY
                    subtitleBoxWidthPercent: root.activeSubtitleBoxWidth
                    subtitleBoxHeightPercent: root.activeSubtitleBoxHeight
                    subtitleOutline: root.activeSubtitleOutline
                    subtitleLayoutWidth: root.subtitleLayoutWidth
                    subtitleLayoutHeight: root.subtitleLayoutHeight
                    subtitleReferenceWidth: root.subtitleOutputWidth
                    subtitleReferenceHeight: root.subtitleOutputHeight
                    suppressResultAudio: root.subtitleAudioRefreshPending
                    subtitleLivePreviewEnabled: true
                    subtitleSprite: root.subtitleOwnerMatches && root.captionSegments.length > 0
                        && AppController.subtitleOverlayRenderer.videoId === AppController.selectedVideoId
                        ? AppController.subtitleOverlayRenderer.frame : ({})
                    watermarkText: AppController.watermarkText
                    watermarkKind: AppController.watermarkKind
                    watermarkImageSource: AppController.watermarkImageSource
                    watermarkVideoSource: AppController.watermarkVideoSource
                    watermarkFontFamily: AppController.watermarkFontFamily
                    watermarkTextColor: AppController.watermarkTextColor
                    watermarkBold: AppController.watermarkBold
                    watermarkItalic: AppController.watermarkItalic
                    watermarkMoving: AppController.watermarkMoving
                    watermarkPosition: AppController.watermarkPosition
                    watermarkOpacityPercent: AppController.watermarkOpacityPercent
                    watermarkOutlinePercent: AppController.watermarkOutlinePercent
                    watermarkScalePercent: AppController.watermarkScalePercent
                    watermarkInteractive: AppController.watermarkKind === "image"
                        ? AppController.watermarkImagePath.length > 0
                        : AppController.watermarkKind === "video"
                            ? AppController.watermarkVideoPath.length > 0
                            : AppController.watermarkText.length > 0
                    watermarkEditEnabled: root.watermarkTransformActive
                    editorOverlays: root.editorModel.videoId === AppController.selectedVideoId
                        ? AppController.manualPreviewComposition.overlays : []
                    selectedEditorClipIds: root.selectedEditorClipIds
                    centerGuidesEnabled: root.timelineSnappingEnabled
                    imageEditingEnabled: root.canEditTimelineLayers && !root.previewPlaying && !root.selectedTrackLocked
                    onImagePositionEdited: (id, x, y) => root.editImageTransform(
                        id, {position_x_percent: x, position_y_percent: y}, false)
                    onImageTransformEdited: (id, patch) => root.editImageTransform(id, patch, false)
                    sourceEditDecisions: root.editorModel.sourceEditDecisions
                    sequenceDurationSeconds: root.editorModel.durationMs / 1000
                    loopRangeStart: rangeTools.looping ? rangeTools.startMs / 1000 : -1
                    loopRangeEnd: rangeTools.looping ? rangeTools.endMs / 1000 : -1
                    resultUsesSequenceTimeline: String(AppController.editorPreviewBaseSource || "").length > 0
                    onPositionSecondsChanged: {
                        AppController.manualPreviewComposition.setTime(positionSeconds);
                    }
                    onEditorClipSelected: function(clipId) {
                        root.selectEditorClip(clipId);
                    }
                    onSubtitleActivated: root.selectSubtitle(root.previewSubtitleIndex, false)
                    onSubtitleEditingDismissed: root.dismissSubtitleEditor()
                    onWatermarkActivated: root.selectWatermark()
                    onWatermarkEditingDismissed: root.dismissWatermarkEditor()
                    onWatermarkScalePreviewChanged: function(value) {
                        AppController.watermarkScalePercent = value;
                    }
                    onWatermarkPositionCommitted: function(value) {
                        AppController.commitManualWatermarkPosition(value);
                    }
                    onWatermarkScaleCommitted: function(beforeValue, afterValue) {
                        AppController.watermarkScalePercent = afterValue;
                        AppController.saveSelectedVideoSettings();
                        AppController.recordManualWatermarkScaleChange(beforeValue, afterValue);
                    }
                    onSubtitleLayoutPreviewChanged: function(fontSize, positionX, positionY, boxWidth, boxHeight) {
                        root.subtitleTransformDraft = {font_size: fontSize, position_x_percent: positionX,
                            position_y_percent: positionY, max_width_percent: boxWidth, box_height_percent: boxHeight};
                    }
                    onSubtitleLayoutCommitted: function(fontSize, positionX, positionY, boxWidth, boxHeight) {
                        const patch = {font_size: fontSize, position_x_percent: positionX,
                            position_y_percent: positionY, max_width_percent: boxWidth, box_height_percent: boxHeight};
                        if (!AppController.applyTextStyle([], patch, "project")) {
                            root.subtitleTransformDraft = null;
                            return;
                        }
                        root.subtitleVisualRefreshPending = true;
                        AppController.subtitleFontSize = fontSize;
                        AppController.subtitlePositionXPercent = positionX;
                        AppController.subtitlePositionYPercent = positionY;
                        AppController.subtitleBoxWidthPercent = boxWidth;
                        AppController.subtitleBoxHeightPercent = boxHeight;
                        AppController.saveSelectedVideoSettings();
                        root.subtitleTransformDraft = null;
                        root.schedulePreview();
                    }
                }

                EditorDockGroup {
                    id: rightDock
                    SplitView.fillHeight: true
                    SplitView.preferredWidth: collapsed ? 36 : root.width < 1500 ? (root.selectedStageIndex === 2 ? 340 : 296)
                        : Math.max(root.selectedStageIndex === 2 ? 380 : 300, Math.min(480,
                            Number(AppController.manualEditorLayout.inspectorWidth || 340)))
                    SplitView.minimumWidth: collapsed ? 36 : 260
                    SplitView.maximumWidth: collapsed ? 36 : 480
                    panelIds: root.panelsFor("right")
                    activePanelId: root.activePanelFor("right")
                    collapseSide: "right"
                    collapsed: root.rightCollapsed
                    onCollapseToggled: {
                        root.rightCollapsed = !collapsed;
                        layoutSaveTimer.restart();
                    }
                    onPanelActivated: function(panelId) { root.activatePanel(panelId, "right"); }
                    onWidthChanged: if (root.layoutReady) layoutSaveTimer.restart()
                }
            }

            SubtitleTimeline {
                id: manualSubtitleTimeline
                SplitView.fillWidth: true
                SplitView.preferredHeight: root.height < 780
                    ? Math.max(248, Math.min(290, root.timelineDesiredHeight))
                    : Math.max(220, Math.min(520, root.timelineDesiredHeight))
                SplitView.minimumHeight: 200
                SplitView.maximumHeight: 520
                onHeightChanged: {
                    if (root.layoutReady)
                        layoutSaveTimer.restart();
                }
                segments: root.segments
                editorTracks: AppController.hasSelectedVideo
                    ? root.timelineEditorTracks : root.emptyEditorTracks
                editorClips: AppController.hasSelectedVideo
                    ? root.timelineEditorClips : []
                waveformModel: root.editorModel
                selectedClipIds: root.editorModel.selectedClipIds
                layerReorderEnabled: root.canEditTimelineLayers
                positionPointsEditable: root.canEditTimelineLayers && !root.previewPlaying
                positionPointOwner: root.timelineOwner
                notes: AppController.hasSelectedVideo && root.editorModel.videoId === AppController.selectedVideoId
                    ? root.editorModel.markers || [] : []
                mediaCommandsEnabled: root.timelineCommandsEnabled
                mainTrackEditable: root.timelineCommandsEnabled
                selectedMainClip: root.selectedMainClipId
                onMainClipSelected: id => {
                    if (root.selectedMainClipId !== id) {
                        root.editorModel.clearSelection();
                        root.selectedMainClipId = id;
                        root.mainSelectionVideoId = AppController.selectedVideoId;
                    }
                    root.forceActiveFocus();
                }
                onMainClipCommand: (command, id, value) => root.mainTrackEdit(command, id, value, "")
                canPasteMedia: root.timelineCommandsEnabled && root.copiedTimelineOwner === root.timelineOwner
                onPositionPointRemoveRequested: (id, timeMs) => root.removeImagePositionPoint(id, timeMs)
                onPositionPointMoveRequested: (id, fromMs, toMs) => root.movePositionPoint(id, fromMs, toMs)
                onPositionPointEditRequested: (id, timeMs) =>
                    timelineTextDialog.edit({kind: "point", id, timeMs, owner: root.timelineOwner})
                onNoteRequested: note => root.openNote(note)
                onNoteRemoveRequested: id => root.timelineCommand("remove_note", {id})
                onTrackRenameRequested: (id, name) =>
                    timelineTextDialog.edit({kind: "track", id, name, owner: root.timelineOwner})
                onAudioFadeRequested: (id, fadeIn, timeMs) => {
                    if (root.timelineCommandsEnabled)
                        AppController.updateClipProperties(id, fadeIn ? {fade_in_ms: timeMs} : {fade_out_ms: timeMs});
                }
                onClipCommandRequested: (command, id) => {
                    if (root.timelineCommandsEnabled) {
                        if (command === "delete")
                            AppController.removeClips([id], false);
                        else
                            root.timelineCommand(command, {ids: [id], timeMs: root.editTimeMs});
                    }
                }
                groupedTracks: AppController.hasSelectedVideo
                selectedIndex: root.selectedSubtitleIndex
                duration: Math.max(0.1, comparePreview.durationSeconds)
                position: comparePreview.positionSeconds
                showTimelineToolbar: AppController.hasSelectedVideo
                toolbarContent: ManualRangeTools {
                    id: rangeTools
                    Layout.fillWidth: true
                    positionSeconds: comparePreview.positionSeconds
                    durationSeconds: manualSubtitleTimeline.showTimelineToolbar ? comparePreview.durationSeconds : 0
                    exportEnabled: manualEditorToolbar.exportEnabled
                    splitEnabled: root.timelineCommandsEnabled && comparePreview.durationSeconds > 0
                    notesEnabled: root.timelineCommandsEnabled
                    snappingEnabled: root.timelineSnappingEnabled
                    onSnappingToggled: root.timelineSnappingEnabled = !root.timelineSnappingEnabled
                    onSplitRequested: root.splitAtPlayhead(root.selectedEditorClipIds)
                    onAddNoteRequested: root.openNote(null)
                }
                workRangeStart: rangeTools.startMs / 1000
                workRangeEnd: rangeTools.endMs / 1000
                thumbnailSource: AppController.videoThumbnailSource
                managedScrubbing: true
                snappingEnabled: root.timelineSnappingEnabled
                onScrubStarted: function(seconds) { comparePreview.beginScrub(seconds); }
                onScrubMoved: function(seconds) { comparePreview.updateScrub(seconds); }
                onScrubFinished: function(seconds) { comparePreview.endScrub(seconds); }
                onSegmentSelected: function(index) { root.selectSubtitle(index, true); }
                onSegmentFocused: function(index) { root.selectSubtitle(index, true); }
                onClipSelected: function(clipId, additive) {
                    root.selectedMainClipId = "";
                    AppController.manualEditorDocumentModel.selectClip(clipId, additive);
                    if (!additive)
                        root.selectEditorClip(clipId);
                    root.forceActiveFocus();
                }
                onTrackSelected: function(trackId) {
                    root.selectedMainClipId = "";
                    const ocr = root.ocrLayers.find(function(layer) { return String(layer.track_id) === trackId; });
                    if (ocr) {
                        root.selectOcrRegion(String(ocr.clip_id));
                        return;
                    }
                    AppController.manualEditorDocumentModel.selectTrack(trackId);
                    const stageByTrack = {
                        "source-video": 0, "subtitles": 2, "overlays": 7,
                        "voice": 4, "source-audio": 5, "music": 5
                    };
                    if (stageByTrack[trackId] !== undefined)
                        root.selectedStageIndex = stageByTrack[trackId];
                    if (["source-video", "source-audio", "music"].indexOf(trackId) >= 0)
                        root.activatePanel("tasks", "right");
                    root.forceActiveFocus();
                }
                onTrackStateRequested: function(trackId, propertyName, value) {
                    if (propertyName === "locked")
                        root.timelineCommand("lock", {id: trackId, locked: value});
                    else
                        AppController.setTrackState(trackId, propertyName, value);
                }
                onLayerDeleteRequested: function(trackId) {
                    const ids = root.editorModel.clips.filter(function(clip) {
                        return String(clip.track_id) === trackId && String(clip.kind) === "ocr";
                    }).map(function(clip) { return String(clip.clip_id); });
                    AppController.removeClips(ids, false);
                    root.forceActiveFocus();
                }
                onLayerOrderRequested: (trackId, anchorId, inFront) => AppController.moveManualVisualTrack(
                    AppController.selectedVideoId, AppController.selectedVideoSourceKey, trackId, anchorId, inFront)
                onResultSplitRequested: function(clipId, timeMs) {
                    AppController.splitResultClip(clipId, timeMs);
                }
                onResultDeleteRequested: function(clipId) {
                    AppController.removeClips([clipId], false);
                }
                onClipMoveCommitted: function(clipId, startMs, trackId) {
                    AppController.moveClip(clipId, startMs, trackId);
                }
                onClipTrimCommitted: function(clipId, edge, timeMs) {
                    // Edge dragging is a non-ripple trim. The explicit cut
                    // command remains separate and may shift other layers.
                    AppController.trimClip(clipId, edge, timeMs);
                }
                onSeekRequested: function(seconds) {
                    comparePreview.seekTo(seconds);
                }
                onInteractionDismissed: root.dismissSubtitleEditor()
                onTimingCommitted: function(index, start, end) {
                    const accepted = root.commitSubtitleTiming(index, start, end);
                    manualSubtitleTimeline.resolveTimingCommit(index, accepted);
                }
            }
        }

        Item {
            id: timelineResizeGrip
            Layout.fillWidth: true
            Layout.preferredHeight: 12
            property real dragStartY: 0
            property real dragStartHeight: 0

            Rectangle {
                anchors.centerIn: parent
                width: 36
                height: 3
                radius: 2
                color: resizeArea.containsMouse || resizeArea.pressed
                    ? Theme.focus : Theme.outlineStrong
            }
            MouseArea {
                id: resizeArea
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.SizeVerCursor
                onPressed: function(mouse) {
                    timelineResizeGrip.dragStartY = timelineResizeGrip.mapToItem(root, mouse.x, mouse.y).y;
                    timelineResizeGrip.dragStartHeight = manualSubtitleTimeline.height;
                }
                onPositionChanged: function(mouse) {
                    if (!pressed)
                        return;
                    const currentY = timelineResizeGrip.mapToItem(root, mouse.x, mouse.y).y;
                    root.timelineDesiredHeight = Math.max(root.height < 780 ? 248 : 220, Math.min(520,
                        Math.round(timelineResizeGrip.dragStartHeight
                            + timelineResizeGrip.dragStartY - currentY)));
                }
                onReleased: layoutSaveTimer.restart()
            }
        }
    }

    TimelineTextEditDialog {
        id: timelineTextDialog
        durationMs: Math.round(comparePreview.durationSeconds * 1000)
        onSubmitted: (draft, name, timeMs) => {
            if (draft.owner !== root.timelineOwner)
                return;
            if (draft.kind === "point")
                root.movePositionPoint(draft.id, draft.timeMs, timeMs);
            else
                root.timelineCommand(draft.kind === "track" ? "rename" : "note", {id: draft.id, name, timeMs});
        }
    }

    Loader {
        parent: root.panelHost("media")
        anchors.fill: parent
        active: root.isPanelActive("media") && !root.leftCollapsed
        sourceComponent: ManualProjectMediaPanel {
            id: projectMedia
            readonly property var sourceClip: root.timelineEditorClips.find(clip => clip.track_id === "source-video")
            sourceName: root.mainTrackClips.length ? qsTr("Bản ghép · %1 đoạn").arg(root.mainTrackClips.length)
                : sourceClip ? String(sourceClip.name || "") : ""
            hasSource: AppController.hasSelectedVideo && !!sourceClip
            libraryEnabled: manualEditorToolbar.insertTools.enabled
            relinkEnabled: root.timelineCommandsEnabled && !root.selectedTrackLocked
                && !AppController.manualMediaImportBusy
            media: root.timelineEditorClips.filter(clip => /^manual-(image|video|audio)-/.test(clip.track_id))
            selectedId: String(root.selectedEditorClip.clip_id || "")
            onLibraryRequested: kind => manualEditorToolbar.insertTools.fromLibrary(kind)
            onRelinkRequested: id => AppController.relinkManualLayer(AppController.selectedVideoId,
                AppController.selectedVideoSourceKey, id)
            onSourceRequested: {
                if (hasSource) {
                    root.activeMonitor = "source";
                    root.comparing = false;
                } else {
                    root.leftActivePanel = "tools";
                    root.selectedStageIndex = 0;
                    root.activatePanel("tasks", "right");
                }
            }
            onClipRequested: id => {
                const clip = root.timelineEditorClips.find(item => item.clip_id === id);
                if (!clip)
                    return;
                const state = AppController.manualTimelineMediaState(AppController.selectedVideoId,
                    AppController.selectedVideoSourceKey, id);
                projectMedia.missingId = state === "missing" ? id : "";
                if (projectMedia.missingId) {
                    root.selectEditorClip(id);
                    return;
                }
                root.activeMonitor = "result";
                root.comparing = false;
                comparePreview.seekTo(Number(clip.start_ms) / 1000);
                root.selectEditorClip(id);
                manualSubtitleTimeline.revealTrack(String(clip.track_id));
            }
            Connections {
                target: AppController
                function onSelectedVideoChanged() { projectMedia.missingId = ""; }
                function onManualMediaImportFinished(videoId, sourceKey, id) {
                    if (id && videoId === AppController.selectedVideoId && sourceKey === AppController.selectedVideoSourceKey
                            && AppController.manualTimelineMediaState(videoId, sourceKey, projectMedia.missingId) === "ready")
                        projectMedia.missingId = "";
                }
            }
        }
    }

    ManualToolNavigator {
        parent: root.panelHost("tools")
        anchors.fill: parent
        visible: root.isPanelActive("tools")
        tools: [root.toolModel[0], root.toolModel[1], root.toolModel[2],
            Object.assign({}, root.toolModel[3], {label: qsTr("Che phụ đề")}),
            {label: qsTr("Watermark"), stageIndex: 7},
            Object.assign({}, root.toolModel[4], {stageIndex: 4}),
            Object.assign({}, root.toolModel[5], {stageIndex: 5})]
        srtEnabled: AppController.hasSelectedVideo && !AppController.isProcessing && !AppController.isSelectedVideoQueued
            && !AppController.videoExportBusy && !AppController.mediaImportBusy
        canRemoveSrt: AppController.manualHasImportedSrt
        currentIndex: root.selectedStageIndex
        onToolSelected: function(index) {
            if (index === 8 || index === 9 || index === 10) {
                if (AppController.isProcessing || AppController.isSelectedVideoQueued
                        || AppController.videoExportBusy || AppController.mediaImportBusy)
                    return;
                root.dismissSubtitleEditor();
                if (index === 9)
                    srtImportLoader.invoke("openForSelection");
                else if (index === 10)
                    AppController.removeSelectedSrt(AppController.selectedVideoId);
                else
                    srtExportLoader.invoke("openForSelection");
                return;
            }
            if (root.selectedStageIndex === root.subtitleToolIndex && index !== root.subtitleToolIndex)
                root.dismissSubtitleEditor();
            if (index === 3 && root.selectedStageIndex === 3)
                manualSubtitleTimeline.revealMaskTracks();
            root.selectedStageIndex = index;
            root.warmTool(index);
            root.activatePanel("tasks", "right");
        }
    }

    ManualSelectionPanel {
        parent: root.panelHost("properties")
        anchors.fill: parent
        visible: root.isPanelActive("properties")
        clipData: root.selectedEditorClip
        titleRequest: root.titleRequest
        canEditTitle: root.canEditTimelineLayers && !root.selectedTrackLocked
        canMoveImageBack: root.selectedImageLayer > 0
        canMoveImageFront: root.selectedImageLayer >= 0 && root.selectedImageLayer < root.imageTracks.length - 1
        playheadMs: Math.round(comparePreview.positionSeconds * 1000)
        positionEditable: !root.previewPlaying && (root.insideVisualClip || root.selectedPositionPoints.length === 0)
        previewPosition: root.selectedImagePreviewPosition
        onImageTransformEdited: (id, patch) => root.editImageTransform(id, patch, false)
        onRemovePositionPoint: (id, timeMs) => root.removeImagePositionPoint(id, timeMs)
        onSeekPositionPoint: timeMs => comparePreview.seekTo(timeMs / 1000)
        onImageOrderEdited: (id, direction) => AppController.reorderManualImage(
            AppController.selectedVideoId, AppController.selectedVideoSourceKey, id, direction)
        onDeleteImageRequested: id => AppController.removeClips([id], false)
        onAddedMediaAudioEdited: (id, patch) => AppController.updateClipProperties(id, patch)
        onEditTitleRequested: function(id) { root.openTitleEditor(id, 0, 0); }
        onTitleDismissed: {
            root.titleRequest = null;
            root.activatePanel("tasks", "right");
        }
        onTitleSaved: function(id, startMs) {
            root.selectEditorClip(id);
            comparePreview.seekTo(startMs / 1000);
        }
        onDeleteTitleRequested: function(id) {
            AppController.removeClips([id], false);
            if (!AppController.manualEditorDocumentModel.selectedClipIds.includes(id))
                root.titleRequest = null;
        }
        onOpenImageToolRequested: {
            root.selectedStageIndex = root.watermarkToolIndex;
            root.activatePanel("tasks", "right");
        }
        onWatermarkSettingsEdited: stageInspector.scheduleSave()
    }

    LazyDialogLoader {
        id: layoutDialogLoader
        sourceComponent: Component {
            ManualLayoutDialog {
                onApplied: {
                    root.reloadSegments();
                    root.schedulePreview();
                }
                onClosed: layoutDialogLoader.release()
            }
        }
    }

    ManualStageInspector {
        id: stageInspector
        parent: root.panelHost("tasks")
        anchors.fill: parent
        visible: root.isPanelActive("tasks")
        currentStage: root.selectedStageIndex
        ocrRegionDraft: root.ocrRegionDraft
        ocrLayers: root.ocrLayers
        selectedOcrLayer: root.selectedOcrLayer
        ocrModeDrafts: root.ocrModeDrafts
        onOcrModeDraftRequested: function(clipId, mode) { root.ocrModeDrafts = Object.assign({}, root.ocrModeDrafts, {[clipId]: mode}); }
        onOcrLayerSelected: function(clipId) { root.selectOcrRegion(clipId); }
        onOcrRegionApplied: function(clipId) { root.discardOcrRegionDraft(clipId); }
        onOcrRegionDraftRequested: function(region) { root.setOcrRegionDraft(root.selectedOcrLayerId, region); root.ocrTransformActive = true; }
        onOcrRegionDiscardRequested: root.discardOcrRegionDraft()
        toolModel: root.toolModel
        subtitleSegments: root.segments
        selectedSubtitleIndex: root.selectedSubtitleIndex
        currentSubtitleIndex: root.previewSubtitleIndex
        playheadSeconds: comparePreview.positionSeconds
        selectedEditorClip: root.selectedEditorClip
        onSubtitleSelected: function(index) { root.selectSubtitle(index, true); }
        onSubtitleDialogSelectionRequested: function(index) {
            root.selectSubtitleInDialog(index);
        }
        onSubtitleEditorClosed: root.finishSubtitleDialogEditing()
        onSourceLinkRequested: root.requestUrlImport()
        onSettingsCommitted: root.schedulePreview()
        onEditorSeekRequested: function(seconds) { comparePreview.seekTo(seconds); }
        onToolSelected: function(index) {
            root.dismissSubtitleEditor();
            root.dismissWatermarkEditor();
            root.selectedStageIndex = index;
            root.warmTool(index);
        }
    }

    LazyDialogLoader {
        id: srtImportLoader
        sourceComponent: Component {
            SrtImportDialog { onClosed: srtImportLoader.release() }
        }
    }

    LazyDialogLoader {
        id: srtExportLoader
        sourceComponent: Component {
            SrtExportDialog { onClosed: srtExportLoader.release() }
        }
    }

    Loader {
        id: technicalLogLoader
        active: false
        asynchronous: false
        onLoaded: if (status === Loader.Ready && root.technicalLogDialog) root.technicalLogDialog.open()
        sourceComponent: Component {
            ActivityLogDialog {
                logText: AppController.logs
                detailText: qsTr("Log kỹ thuật")
                onClosed: technicalLogLoader.active = false
            }
        }
    }

}
