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
    property string rightActivePanel: "tasks"
    property int leftDockWidth: Number(AppController.manualEditorWorkspace.leftWidth || 240)
    property int timelineDesiredHeight: Number(AppController.manualEditorLayout.timelineHeight || 280)
    property string activeMonitor: String(AppController.manualEditorWorkspace.monitor || "result")
    property bool layoutReady: false
    property bool restoringView: false
    property bool sourceReplacementPending: false
    property int previewProxy: 0
    readonly property bool hasSource: AppController.hasSelectedVideo
    function saveEditorView() {
        if (!restoringView && previewVideoId.length > 0)
            AppController.saveEditorViewState(previewVideoId, {
                stage: selectedStageIndex, rightActive: rightActivePanel, monitor: activeMonitor, previewProxy
            });
    }
    function restoreEditorView() {
        restoringView = true;
        const view = AppController.editorViewState(previewVideoId);
        // Older workspaces persisted the redundant export inspector.
        selectedStageIndex = Number(view.stage || 0) === 6 ? 0 : Number(view.stage || 0);
        rightActivePanel = "tasks";
        activeMonitor = String(view.monitor || "result");
        previewProxy = Number(view.previewProxy || 0);
        restoringView = false;
    }
    onRightActivePanelChanged: if (layoutReady) saveEditorView()
    onActiveMonitorChanged: if (layoutReady) saveEditorView()
    onComparingChanged: {
        if (layoutReady)
            layoutSaveTimer.restart();
    }
    function showInspector(panel) {
        rightActivePanel = panel;
    }
    function saveWorkspaceLayout() {
        AppController.saveManualEditorWorkspace({
            "rightActive": rightActivePanel,
            "leftWidth": Math.round(leftDock.width),
            "monitor": activeMonitor
        });
    }
    readonly property bool subtitleOwnerMatches: AppController.manualSubtitleModel.videoId === AppController.selectedVideoId
    readonly property var segments: subtitleOwnerMatches ? AppController.manualSubtitleModel.displaySegments : []
    readonly property var subtitleSearchIndex: TimelineViewport.buildIndex(segments, false)
    readonly property var editorModel: AppController.manualEditorDocumentModel
    readonly property bool subtitleTrackVisible: editorModel.videoId !== AppController.selectedVideoId
        || !(editorModel.tracks || []).some(track => track.track_id === "subtitles" && track.visible === false)
    readonly property var captionSegments: {
        if (!root.subtitleTrackVisible)
            return [];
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
                && !root.selectedEditorClipIds.includes(root.titleRequest.clipId)) {
            selectionInspector.applyTitleEdits();
            root.titleRequest = null;
        }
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
    property var ocrPointDraftTimes: ({})
    property var ocrModeDrafts: ({})
    readonly property var ocrLayers: editorModel.videoId === AppController.selectedVideoId ? (editorModel.ocrLayers || []) : []
    readonly property var unresolvedOcrTrackIds: ocrLayers.filter(function(layer) {
        return layer.primary && Object.keys(layer.region || {}).length === 0;
    }).map(function(layer) { return String(layer.track_id); })
    readonly property string legacyAudioName: String(AppController.backgroundMusicPath || "").split(/[\\/]/).pop()
        || qsTr("Âm thanh")
    readonly property var timelineEditorClips: (editorModel.clips || []).filter(clip =>
        root.unresolvedOcrTrackIds.indexOf(String(clip.track_id)) < 0).map(clip => clip.track_id === "music"
            ? Object.assign({}, clip, {name: root.legacyAudioName}) : clip)
    readonly property var timelineEditorTracks: {
        const tracks = (editorModel.tracks || []).filter(track =>
            root.unresolvedOcrTrackIds.indexOf(String(track.track_id)) < 0
            && (track.track_id !== "music" || root.timelineEditorClips.some(clip => clip.track_id === "music")));
        const masks = new Map(tracks.filter(track => track.kind === "ocr").map(track => [track.track_id, track]));
        const orderedMasks = root.ocrLayers.filter(layer => masks.has(layer.track_id))
            .map(layer => Object.assign({}, masks.get(layer.track_id), {ocrMode: layer.primary
                ? (AppController.removeOriginalSubtitles ? AppController.originalSubtitleRemovalMode : "keep") : layer.mode}));
        let maskIndex = 0;
        return tracks.map(track => track.kind === "ocr" && orderedMasks.length === masks.size ? orderedMasks[maskIndex++]
            : track.track_id === "music" ? Object.assign({}, track, {name: root.legacyAudioName}) : track);
    }
    readonly property var addedAudioClips: timelineEditorClips.filter(clip =>
        clip.track_id === "music" || String(clip.track_id).startsWith("manual-audio-")).map(clip =>
            Object.assign({}, clip, {locked: timelineEditorTracks.some(track => track.track_id === clip.track_id && track.locked)}))
    readonly property var imageTracks: timelineEditorTracks.filter(track => /^manual-(image|video)-/.test(String(track.track_id)))
    readonly property int selectedImageLayer: imageTracks.findIndex(track => track.track_id === selectedEditorClip.track_id)
    readonly property string selectedAutomationKind: PositionKeyframes.automationKind(selectedEditorClip)
    readonly property bool selectedMotionLayer: selectedImageLayer >= 0 || TimelineViewport.isTitleTrack(selectedEditorClip.track_id)
        || selectedAutomationKind !== ""
    readonly property var visualStack: timelineEditorTracks.filter(track =>
        track.track_id === "subtitles" || /^manual-(image|video)-/.test(String(track.track_id)) || ((TimelineViewport.isTitleTrack(track.track_id)
            || track.track_id === "overlays") && timelineEditorClips.some(clip => clip.track_id === track.track_id
                && (track.track_id !== "overlays" || clip.clip_id === "watermark-1"))))
    readonly property var visualTrackOrder: visualStack.map(track => track.track_id)
    readonly property int selectedStackIndex: selectedImageLayer < 0 ? -1
        : visualStack.findIndex(track => track.track_id === selectedEditorClip.track_id)
    readonly property bool selectedTrackLocked: timelineEditorTracks.some(track =>
        track.track_id === selectedEditorClip.track_id && track.locked)
    readonly property var selectedPositionPoints: selectedMotionLayer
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
    readonly property var visibleOcrRegionDrafts: {
        const pendingIds = Object.keys(ocrPointDraftTimes);
        if (!pendingIds.length)
            return ocrRegionDrafts;
        const result = Object.assign({}, ocrRegionDrafts);
        for (const id of pendingIds) {
            if (editTimeMs !== ocrPointDraftTimes[id])
                delete result[id];
        }
        return result;
    }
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

    function requestCurrentPreview() {
        const payload = JSON.stringify(root.segments);
        if (previewProxy)
            AppController.requestManualProxyPreview(payload, comparePreview.positionSeconds, previewProxy);
        else
            AppController.requestEditorPreview(payload, comparePreview.positionSeconds);
    }

    function prepareOpenedPreview() {
        root.schedulePreview();
        const owner = root.timelineOwner;
        if (!root.ocrLayers.some(layer => layer.enabled && layer.mode === "blur"))
            return;
        // A saved blur should be ready before the old export takes over the
        // Result pane. Leave normal edit-driven previews debounced.
        Qt.callLater(() => {
            if (root.timelineOwner === owner && root.visible && !root.sourceReplacementPending)
                root.refreshCompletedPreview(root.previewVideoId);
        });
    }

    function refreshCompletedPreview(videoId) {
        if (!root.visible || AppController.projectType !== "manual"
                || root.sourceReplacementPending || !root.subtitleOwnerMatches
                || videoId !== root.previewVideoId || videoId !== AppController.selectedVideoId
                || root.editorModel.videoId !== videoId)
            return;
        previewTimer.stop();
        requestCurrentPreview();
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
        dismissSubtitleEditor();
        selectedStageIndex = watermarkToolIndex;
        watermarkTransformActive = true;
        AppController.manualEditorDocumentModel.selectClip("watermark-1", false);
        showInspector("tasks");
    }

    function selectOcrRegion(clipId) {
        const layer = root.ocrLayers.find(item => String(item.clip_id) === clipId);
        if (layer)
            manualSubtitleTimeline.revealTrack(String(layer.track_id));
        else
            manualSubtitleTimeline.revealMaskTracks();
        dismissSubtitleEditor();
        dismissWatermarkEditor();
        if (clipId && editorModel.selectedClipIds.indexOf(clipId) < 0)
            AppController.manualEditorDocumentModel.selectClip(clipId, false);
        selectedStageIndex = imageToolIndex;
        ocrTransformActive = true;
        showInspector("tasks");
    }

    function setOcrRegionDraft(clipId, region, pointTime) {
        ocrRegionDrafts = Object.assign({}, ocrRegionDrafts, {[clipId]: region});
        const times = Object.assign({}, ocrPointDraftTimes);
        if (pointTime === undefined)
            delete times[clipId];
        else
            times[clipId] = pointTime;
        ocrPointDraftTimes = times;
    }

    function commitMaskRegion(clipId, region) {
        const layer = root.ocrLayers.find(item => item.clip_id === clipId);
        if (!layer)
            return;
        const mode = root.ocrModeDrafts[clipId] || layer.mode;
        if (layer.motion_points && layer.motion_points.length) {
            if (mode === "patch" || mode !== layer.mode)
                root.setOcrRegionDraft(clipId, region, root.editTimeMs);
            else
                root.editImageTransform(clipId, region, false);
            return;
        }
        if (layer.live_blur && (root.ocrModeDrafts[clipId] || layer.mode) === "blur") {
            if (root.canEditQuickTrack(layer.track_id))
                AppController.updateOcrLayer(clipId, region, "blur");
            comparePreview.previewBlur(clipId, null);
        } else {
            root.setOcrRegionDraft(clipId, region);
        }
    }

    function discardOcrRegionDraft(clipId) {
        const key = clipId || selectedOcrLayerId;
        const regions = Object.assign({}, ocrRegionDrafts);
        const modes = Object.assign({}, ocrModeDrafts);
        const times = Object.assign({}, ocrPointDraftTimes);
        delete regions[key];
        delete modes[key];
        delete times[key];
        ocrRegionDrafts = regions;
        ocrModeDrafts = modes;
        ocrPointDraftTimes = times;
        ocrTransformActive = false;
    }

    function selectEditorClip(clipId) {
        const selection = AppController.manualEditorDocumentModel.selectedClipIds;
        if (selection.length !== 1 || selection[0] !== clipId)
            AppController.manualEditorDocumentModel.selectClip(clipId, false);
        const selected = AppController.manualEditorDocumentModel.selectedClip;
        if (TimelineViewport.isTitleTrack(selected.track_id)) {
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
        const addedAudio = trackId.startsWith("manual-audio-");
        if (addedAudio)
            selectedStageIndex = 5;
        else if (stageByTrack[trackId] !== undefined)
            selectedStageIndex = stageByTrack[trackId];
        showInspector(addedAudio || ["subtitles", "source-video", "source-audio", "music"].includes(trackId)
            || clipId === "watermark-1" ? "tasks" : "properties");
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
    readonly property int editTimeMs: Math.round(comparePreview.positionSeconds * 1000)
    readonly property bool timelineCommandsEnabled: AppController.hasSelectedVideo
        && root.canEditTimelineLayers && !root.previewPlaying

    function canEditQuickTrack(trackId) {
        return AppController.hasSelectedVideo && root.canEditTimelineLayers
            && root.editorModel.videoId === AppController.selectedVideoId
            && root.timelineEditorTracks.some(track => track.track_id === trackId && !track.locked);
    }

    function timelineLayerClipIds(trackId) {
        if (!root.timelineCommandsEnabled || !root.canEditQuickTrack(trackId))
            return [];
        const track = root.timelineEditorTracks.find(item => item.track_id === trackId);
        return track ? manualSubtitleTimeline.deletableLayerClips(track).map(clip => String(clip.clip_id)) : [];
    }

    function deleteTimelineLayerClips(ids) {
        if (AppController.removeClips(ids, false, false))
            root.forceActiveFocus();
    }

    function canSetClipLevel(clip) {
        if (!root.canEditQuickTrack(String(clip.track_id || "")))
            return false;
        if (!((clip.metadata || {}).automation_points || []).length)
            return true;
        const local = root.editTimeMs - Number(clip.start_ms || 0);
        const points = PositionKeyframes.times(clip);
        return !root.previewPlaying && local >= 0 && local < Number(clip.duration_ms || 0)
            && (points.length < 32 || PositionKeyframes.near(points, local) >= 0);
    }

    function editAudioClip(clipId, values) {
        const clip = root.timelineEditorClips.find(item => item.clip_id === clipId);
        if (!clip || !root.canEditQuickTrack(String(clip.track_id || "")))
            return;
        if (values.volume_percent !== undefined && ((clip.metadata || {}).automation_points || []).length) {
            if (root.canSetClipLevel(clip))
                root.editImageTransform(clipId, {volume_percent: values.volume_percent}, false);
            return;
        }
        AppController.updateClipProperties(clipId, values);
    }

    function openQuickAudio(mode, id, anchor) {
        const owner = root.timelineOwner;
        // Wait for the source menu to finish handling the click and release focus.
        Qt.callLater(() => {
            if (root.visible && root.timelineOwner === owner && AppController.hasSelectedVideo)
                quickAudio.openFor(mode, id, anchor);
        });
    }

    function openQuickTrackAudio(trackId, anchor, byHover) {
        const open = (mode, id) => {
            if (byHover) {
                if (root.visible && root.canEditQuickTrack(trackId))
                    quickAudio.openFor(mode, id, anchor, true);
            } else {
                root.openQuickAudio(mode, id, anchor);
            }
        };
        if (trackId === "source-audio" || trackId === "voice") {
            open(trackId, trackId);
        } else {
            const clips = root.addedAudioClips.filter(item => item.track_id === trackId);
            if (clips.length === 1)
                open("clip", String(clips[0].clip_id));
        }
    }

    function editQuickClipPoint(id, remove) {
        const clip = root.timelineEditorClips.find(item => item.clip_id === id);
        if (!clip || (!manualSubtitleTimeline.stackedVisualLayer(clip.track_id)
                && !PositionKeyframes.automationKind(clip)) || !root.canEditQuickTrack(clip.track_id))
            return;
        if (!remove && clip.kind === "ocr" && (root.ocrRegionDrafts[id] || root.ocrModeDrafts[id]))
            return;
        const start = Number(clip.start_ms || 0);
        const local = root.editTimeMs - start;
        if (local < 0 || local >= Number(clip.duration_ms || 0))
            return;
        const points = PositionKeyframes.times(clip);
        const at = PositionKeyframes.near(points, local);
        if (remove && at >= 0)
            root.removeImagePositionPoint(id, start + at);
        else if (!remove && at < 0 && points.length < 32)
            root.editImageTransform(id, ({}), true);
    }

    function addMaskLayer(mode) {
        if (!root.timelineCommandsEnabled)
            return;
        const id = AppController.addManualMaskLayer(AppController.selectedVideoId,
            AppController.selectedVideoSourceKey, mode, root.editTimeMs);
        if (id)
            root.selectOcrRegion(id);
    }

    function runCueAction(action, segmentId) {
        if (!root.timelineCommandsEnabled || !root.canEditQuickTrack("subtitles"))
            return;
        const index = root.segments.findIndex(cue => String(cue.segment_id || "") === segmentId);
        if (index < 0)
            return;
        if (action === "voice") {
            if (root.canEditQuickTrack("voice") && Boolean(stageInspector.stateForTool("voice").canRun))
                stageInspector.openVoiceDialog(segmentId);
            return;
        }
        root.selectSubtitle(index, false);
        if (action === "style")
            stageInspector.showSubtitleStyle();
        else
            stageInspector.focusTextEditor();
    }

    function timelineCommand(command, options) {
        return timelineCommandsEnabled && AppController.editManualTimeline(AppController.selectedVideoId,
            AppController.selectedVideoSourceKey, command, options || {});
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

    function splitAtPlayhead() {
        if (timelineCommandsEnabled)
            AppController.splitResultClip("", editTimeMs);
    }

    function openNote(note) {
        if (timelineCommandsEnabled)
            timelineTextDialog.edit({kind: "note", owner: timelineOwner,
                id: note ? note.marker_id : "", name: note ? note.name : "",
                timeMs: note ? note.time_ms : editTimeMs});
    }

    onTimelineOwnerChanged: {
        timelineTextDialog.close();
        if (deleteLayerDialog)
            deleteLayerDialog.close();
        if (comparePreview) {
            comparePreview.liveBlurGesture = null;
            comparePreview.blurStrengthGesture = null;
        }
        if (previewVideoId) {
            titleRequest = null;
            rangeTools.clearRange();
            selectedSubtitleIndex = -1;
            subtitleTransformDraft = null;
            ocrRegionDrafts = ({});
            ocrPointDraftTimes = ({});
            ocrModeDrafts = ({});
        }
    }

    function openTitleEditor(clipId, startMs, endMs) {
        if (!manualEditorToolbar.outputFormatEditable || manualEditorToolbar.exportBusy)
            return;
        root.showInspector("properties");
        const sourceKey = AppController.selectedVideoSourceKey;
        if (!root.titleRequest || root.titleRequest.sourceKey !== sourceKey || root.titleRequest.clipId !== clipId)
            root.titleRequest = {sourceKey, clipId, startMs, endMs};
    }

    function selectSubtitle(index, seek) {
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
        showInspector("tasks");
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
        prepareOpenedPreview();
        initialLoadTimer.start();
        root.forceActiveFocus();
    }
    Component.onDestruction: {
        saveEditorView();
        layoutSaveTimer.stop();
        if (layoutReady && hasSource)
            AppController.saveManualEditorLayout(
                Math.round(rightDock.width),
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
                    Math.round(rightDock.width),
                    Math.round(manualSubtitleTimeline.height), root.comparing);
            if (root.layoutReady && AppController.hasSelectedVideo)
                root.saveWorkspaceLayout();
        }
    }

    Timer {
        id: previewTimer
        interval: root.initialMediaLoad ? 200 : 100
        repeat: false
        onTriggered: root.requestCurrentPreview()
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
                root.ocrPointDraftTimes = ({});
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
            const opened = root.previewVideoId !== AppController.selectedVideoId;
            if (opened) {
                root.titleRequest = null;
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
                root.ocrPointDraftTimes = ({});
                root.ocrModeDrafts = ({});
                root.ocrTransformActive = false;
                root.subtitleAudioRefreshPending = false;
                root.subtitleVisualRefreshPending = false;
                root.reloadSegments();
            }
            // qmllint enable missing-property
            if (!AppController.mediaImportBusy && String(comparePreview.attachedInputSource).length === 0)
                comparePreview.reloadInputMedia();
            if (opened)
                root.prepareOpenedPreview();
            else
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
    }

    Connections {
        target: AppController
        function onManualAssemblyFailed(reason) {
            const detail = reason === "primary_audio_unavailable"
                ? qsTr("Đoạn cần có tiếng và hàng Âm thanh nguồn không khóa, không cắt hoặc làm mờ tiếng.")
                : reason === "stale" ? qsTr("Dự án đã thay đổi. Hãy thử lại.")
                : qsTr("Kiểm tra tệp nguồn và dung lượng ổ đĩa.");
            AppController.appAlertRequested(qsTr("Chưa thể tách âm thanh"), detail, "warning");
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
        if (!root.hasSource || AppController.manualAssemblyBusy)
            return;
        if (event.isAutoRepeat && event.key !== Qt.Key_J && event.key !== Qt.Key_L)
            return;
        if ((event.modifiers & Qt.ControlModifier) !== 0 && event.key === Qt.Key_Z) {
            AppController.undoEdit();
            event.accepted = true;
        } else if ((event.modifiers & Qt.ControlModifier) !== 0 && event.key === Qt.Key_Y) {
            AppController.redoEdit();
            event.accepted = true;
        } else if (event.key === Qt.Key_S && event.modifiers === Qt.NoModifier && root.timelineCommandsEnabled) {
            root.splitAtPlayhead();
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
            if (root.editorHasSelection && !root.editorSourceSelected)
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
            insertTools.enabled: root.canEditTimelineLayers && rangeTools.enabled && !insertTools.mediaImportBusy
            insertTools.mediaImportBusy: AppController.manualMediaImportBusy || AppController.backgroundMusicImportBusy
            insertTools.videoId: AppController.selectedVideoId
            insertTools.sourceKey: AppController.selectedVideoSourceKey
            insertTools.timeMs: Math.round(comparePreview.positionSeconds * 1000)
            insertTools.maskEnabled: root.timelineCommandsEnabled
            onMaskRequested: mode => root.addMaskLayer(mode)
            titleEnabled: rangeTools.enabled
            previousMainSubtitlesAvailable: AppController.previousMainSubtitlesAvailable
            onPreviousMainSubtitlesRequested: AppController.openPreviousMainSubtitles()
            onPreviewQualityRequested: previewQualityLoader.invoke("open", [])
            onTitleRequested: rangeTools.requestTitle()
            atPositionPoint: root.atPositionPoint
            volumePoint: root.selectedAutomationKind === "volume"
            positionPointEnabled: root.canEditTimelineLayers && !root.selectedTrackLocked && root.selectedMotionLayer
                && !root.previewPlaying && root.insideVisualClip
                && (root.selectedAutomationKind !== "mask" || (!root.ocrRegionDraft
                    && !root.ocrModeDrafts[root.selectedOcrLayerId]))
                && root.selectedPositionPoints.length < 32 && !root.atPositionPoint
            positionPointRemoveEnabled: root.canEditTimelineLayers && !root.selectedTrackLocked && root.selectedMotionLayer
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
                text: AppController.manualAssemblyBusy ? qsTr("Đang tách âm thanh…")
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
                onClicked: AppController.cancelManualSourceAudio()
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
                enabled: root.hasSource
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

                Item {
                    id: leftDock
                    objectName: "manualToolColumn"
                    SplitView.fillHeight: true
                    SplitView.preferredWidth: root.leftDockWidth
                    SplitView.minimumWidth: 180
                    SplitView.maximumWidth: 480
                    onWidthChanged: if (root.layoutReady) layoutSaveTimer.restart()
                }

                ManualComparePreview {
                    id: comparePreview
                    SplitView.fillWidth: true
                    SplitView.fillHeight: true
                    SplitView.minimumWidth: 400
                    emptySource: !root.hasSource
                    ocrRegion: root.ocrRegionDraft === null
                        ? root.previewMedia.ocrRegion || ({})
                        : Number(root.ocrRegionDraft.width_percent || 0) > 0
                            ? root.ocrRegionDraft : root.previewMedia.detectedOcrRegion || ({})
                    ocrLayers: root.ocrLayers
                    ocrRegionDrafts: root.visibleOcrRegionDrafts
                    selectedOcrLayerId: root.selectedOcrLayerId
                    ocrSourceFrameInOutput: AppController.reviewPreviewMedia.ocrSourceFrameInOutput || ({})
                    ocrSourcePixelSize: Qt.size(root.previewMedia.videoWidth || 1920, root.previewMedia.videoHeight || 1080)
                    ocrBaseSourceFrame: {
                        const frame = root.previewMedia.ocrSourceFrameInBasePreview || ({});
                        return Qt.rect(frame.x_percent || 0, frame.y_percent || 0,
                            frame.width_percent || 100, frame.height_percent || 100);
                    }
                    resultFallbackBaked: root.hasTimelineOutput
                        && String(AppController.editorPreviewSource || "").length === 0
                    allowBakedResultFallback: AppController.editorPreviewStage === "error"
                        || AppController.isSelectedVideoQueued
                    liveBlurEditing: (root.ocrModeDrafts[root.selectedOcrLayerId] || "blur") === "blur"
                    ocrInteractive: AppController.canEditSelectedVideo && !AppController.isSelectedVideoQueued
                        && !AppController.mediaImportBusy && !root.previewPlaying
                    ocrEditing: root.ocrTransformActive
                    previewZoomPercent: root.previewZoomPercent
                    onPreviewZoomRequested: function(percent) { root.previewZoomPercent = percent; }
                    onOcrEditingRequested: root.selectOcrRegion()
                    onOcrRegionEdited: function(region) { root.setOcrRegionDraft(root.selectedOcrLayerId, region); }
                    onOcrLayerSelected: function(clipId) { root.selectOcrRegion(clipId); }
                    onOcrLayerRegionEdited: (clipId, region) => root.commitMaskRegion(clipId, region)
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
                    subtitleInteractive: root.subtitleTrackVisible && root.previewSubtitleIndex >= 0
                    subtitleEditEnabled: root.subtitleTrackVisible && root.subtitleTransformActive
                        && root.selectedSubtitleIndex === root.previewSubtitleIndex
                    subtitleText: root.subtitleTrackVisible ? root.previewSubtitleFragment : ""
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
                    visualTrackOrder: root.visualTrackOrder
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
                    onMixLevelRequested: anchor => root.openQuickAudio("mix", "", anchor)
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

                Item {
                    id: rightDock
                    objectName: "manualInspectorColumn"
                    SplitView.fillHeight: true
                    SplitView.preferredWidth: root.width < 1500 ? (root.selectedStageIndex === 2 ? 340 : 296)
                        : Math.max(root.selectedStageIndex === 2 ? 380 : 300, Math.min(480,
                            Number(AppController.manualEditorLayout.inspectorWidth || 340)))
                    SplitView.minimumWidth: 260
                    SplitView.maximumWidth: 480
                    onWidthChanged: if (root.layoutReady) layoutSaveTimer.restart()
                }
            }

            Item {
                SplitView.fillWidth: true
                SplitView.preferredHeight: root.height < 780
                    ? Math.max(200, Math.min(220, root.timelineDesiredHeight))
                    : Math.max(220, Math.min(520, root.timelineDesiredHeight))
                SplitView.minimumHeight: 200
                SplitView.maximumHeight: 520

                SubtitleTimeline {
                    id: manualSubtitleTimeline
                    objectName: "manualTimeline"
                    visible: root.hasSource
                    anchors.fill: parent
                    onHeightChanged: {
                        if (root.layoutReady && root.hasSource)
                            layoutSaveTimer.restart();
                    }
                    segments: root.segments
                    editorTracks: root.hasSource ? root.timelineEditorTracks : []
                    editorClips: root.hasSource ? root.timelineEditorClips : []
                    waveformModel: root.editorModel
                    selectedClipIds: root.editorModel.selectedClipIds
                    layerReorderEnabled: root.canEditTimelineLayers
                    positionPointsEditable: root.canEditTimelineLayers && !root.previewPlaying
                    positionPointOwner: root.timelineOwner
                    notes: AppController.hasSelectedVideo && root.editorModel.videoId === AppController.selectedVideoId
                        ? root.editorModel.markers || [] : []
                    mediaCommandsEnabled: root.timelineCommandsEnabled
                    voiceControlsEnabled: root.canEditQuickTrack("voice")
                    quickActions: true
                    onDraggedLayerIdChanged: if (draggedLayerId && quickAudio.hoverOpened) quickAudio.close()
                    quickVoiceAvailable: root.timelineEditorClips.some(clip => clip.track_id === "voice" && clip.enabled)
                    quickVoicePublished: stageInspector.hasPublishedVoice
                    quickVoiceAllowed: Boolean(stageInspector.stateForTool("voice").canRun)
                    onTrackVolumeRequested: (id, anchor) => root.openQuickTrackAudio(id, anchor)
                    onTrackVolumeHovered: (id, anchor) => root.openQuickTrackAudio(id, anchor, true)
                    onClipVolumeRequested: (id, anchor) => root.openQuickAudio("clip", id, anchor)
                    onClipMuteRequested: (id, muted) => {
                        const clip = root.timelineEditorClips.find(item => item.clip_id === id);
                        if (clip && manualSubtitleTimeline.hasClipSound(clip) && root.canEditQuickTrack(clip.track_id))
                            AppController.updateClipProperties(id, {muted});
                    }
                    onClipPropertiesRequested: id => root.selectEditorClip(id)
                    onClipPointRequested: (id, remove) => root.editQuickClipPoint(id, remove)
                    onSubtitleActionRequested: (action, id) => root.runCueAction(action, id)
                    mediaStateForClip: id => AppController.manualTimelineMediaState(AppController.selectedVideoId,
                        AppController.selectedVideoSourceKey, id)
                    onClipRelinkRequested: id => AppController.relinkManualLayer(AppController.selectedVideoId,
                        AppController.selectedVideoSourceKey, id)
                    sourceAudioEditable: root.timelineCommandsEnabled && !root.editorModel.hasLegacyAssembly
                    onSourceAudioDetachRequested: id => AppController.detachManualSourceAudio(
                        AppController.selectedVideoId, AppController.selectedVideoSourceKey, id)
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
                    onClipDeleteRequested: id => {
                        if (root.timelineCommandsEnabled)
                            AppController.removeClips([id], false);
                    }
                    selectedIndex: root.selectedSubtitleIndex
                    duration: Math.max(0.1, comparePreview.durationSeconds)
                    position: comparePreview.positionSeconds
                    showTimelineToolbar: root.hasSource
                    toolbarContent: ManualRangeTools {
                        id: rangeTools
                        Layout.fillWidth: true
                        positionSeconds: comparePreview.positionSeconds
                        durationSeconds: manualSubtitleTimeline.showTimelineToolbar ? comparePreview.durationSeconds : 0
                        exportEnabled: manualEditorToolbar.exportEnabled
                        splitEnabled: root.timelineCommandsEnabled && comparePreview.durationSeconds > 0
                        notesEnabled: root.timelineCommandsEnabled
                        snappingEnabled: root.timelineSnappingEnabled
                        previewMuted: comparePreview.monitorAudioMuted
                        onPreviewMuteRequested: comparePreview.toggleMonitorAudio()
                        onSnappingToggled: root.timelineSnappingEnabled = !root.timelineSnappingEnabled
                        onSplitRequested: root.splitAtPlayhead()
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
                        root.selectEditorClip(clipId);
                        root.forceActiveFocus();
                    }
                    onTrackSelected: function(trackId) {
                        const ocr = root.ocrLayers.find(function(layer) { return String(layer.track_id) === trackId; });
                        if (ocr) {
                            root.selectOcrRegion(String(ocr.clip_id));
                            return;
                        }
                        if (trackId === "music" || trackId.startsWith("manual-audio-")) {
                            const start = Math.round(comparePreview.positionSeconds * 1000);
                            const clips = root.timelineEditorClips.filter(clip => clip.track_id === trackId);
                            const selected = clips.find(clip => clip.start_ms <= start && clip.start_ms + clip.duration_ms > start)
                                || clips[0];
                            if (selected) {
                                root.selectEditorClip(String(selected.clip_id));
                                return;
                            }
                        }
                        AppController.manualEditorDocumentModel.selectTrack(trackId);
                        const stageByTrack = {
                            "source-video": 0, "subtitles": 2, "overlays": 7,
                            "voice": 4, "source-audio": 5, "music": 5
                        };
                        if (stageByTrack[trackId] !== undefined)
                            root.selectedStageIndex = stageByTrack[trackId];
                        if (["source-video", "voice", "source-audio", "music"].indexOf(trackId) >= 0)
                            root.showInspector("tasks");
                        root.forceActiveFocus();
                    }
                    onTrackStateRequested: function(trackId, propertyName, value) {
                        if (propertyName === "locked")
                            root.timelineCommand("lock", {id: trackId, locked: value});
                        else if (root.canEditQuickTrack(trackId))
                            AppController.setTrackState(trackId, propertyName, value);
                    }
                    onLayerDeleteRequested: function(trackId) {
                        const ids = root.timelineLayerClipIds(trackId);
                        if (ids.length === 1) {
                            root.deleteTimelineLayerClips(ids);
                        } else if (ids.length > 1) {
                            deleteLayerDialog.trackId = trackId;
                            deleteLayerDialog.clipIds = ids;
                            deleteLayerDialog.open();
                        }
                    }
                    onLayerOrderRequested: (trackId, anchorId, inFront) => {
                        const track = root.timelineEditorTracks.find(item => item.track_id === trackId);
                        if (track && track.kind === "ocr")
                            AppController.moveManualMaskLayer(AppController.selectedVideoId,
                                AppController.selectedVideoSourceKey, trackId, anchorId, inFront);
                        else if (trackId.startsWith("manual-audio-") || trackId === "music" || trackId === "source-audio")
                            AppController.moveManualAudioTrack(AppController.selectedVideoId,
                                AppController.selectedVideoSourceKey, trackId, anchorId, inFront);
                        else
                            AppController.moveManualVisualTrack(AppController.selectedVideoId,
                                AppController.selectedVideoSourceKey, trackId, anchorId, inFront);
                    }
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

                Rectangle {
                    objectName: "manualEmptyTimeline"
                    visible: !root.hasSource
                    anchors.fill: parent
                    color: Theme.surface

                    Text {
                        id: emptyTimelineLabel
                        anchors.fill: parent
                        anchors.leftMargin: Theme.space12
                        anchors.rightMargin: Theme.space12
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: qsTr("Nhập video để bắt đầu chỉnh sửa")
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font.family: Theme.fontFamily
                        font.pixelSize: TypeScale.control
                        color: Theme.textMuted
                    }
                }
            }
        }

        Item {
            id: timelineResizeGrip
            objectName: "manualTimelineResizeGrip"
            enabled: root.hasSource
            Layout.fillWidth: true
            Layout.preferredHeight: 12
            property real dragStartY: 0
            property real dragStartHeight: 0

            Rectangle {
                visible: root.hasSource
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

    LazyDialogLoader {
        id: previewQualityLoader
        sourceComponent: ManualPreviewQualityDialog {
            profile: root.previewProxy
            onProfileRequested: value => {
                if (root.previewProxy !== value) {
                    root.previewProxy = value;
                    root.saveEditorView();
                    root.schedulePreview();
                }
            }
            onClosed: Qt.callLater(previewQualityLoader.release)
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

    AppDialog {
        id: deleteLayerDialog
        objectName: "timelineDeleteLayerDialog"
        property string trackId: ""
        property var clipIds: []
        title: qsTr("Xóa lớp?")
        preferredWidth: 412
        onOpened: cancelDeleteLayer.forceActiveFocus()

        Text {
            Layout.fillWidth: true
            text: qsTr("Xóa tất cả %1 đoạn trên lớp này?").arg(deleteLayerDialog.clipIds.length)
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.control
            wrapMode: Text.WordWrap
        }
        footerActions: [
            StudioButton { id: cancelDeleteLayer; text: qsTr("Hủy"); variant: "ghost"; onClicked: deleteLayerDialog.close() },
            StudioButton {
                text: qsTr("Xóa")
                variant: "danger"
                onClicked: {
                    const current = root.timelineLayerClipIds(deleteLayerDialog.trackId);
                    const expected = deleteLayerDialog.clipIds;
                    deleteLayerDialog.close();
                    if (current.length === expected.length && expected.every(id => current.includes(id)))
                        root.deleteTimelineLayerClips(expected);
                }
            }
        ]
    }

    ManualToolNavigator {
        parent: leftDock
        anchors.fill: parent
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
            root.showInspector("tasks");
        }
    }

    ManualSelectionPanel {
        id: selectionInspector
        parent: rightDock
        anchors.fill: parent
        visible: root.rightActivePanel === "properties"
        clipData: root.selectedEditorClip
        titleRequest: root.titleRequest
        canEditTitle: root.canEditTimelineLayers && !root.selectedTrackLocked
        titlePortrait: root.subtitleOutputHeight > root.subtitleOutputWidth
        canMoveImageBack: root.selectedStackIndex > 0 && !root.visualStack[root.selectedStackIndex - 1].locked
        canMoveImageFront: root.selectedStackIndex >= 0 && root.selectedStackIndex + 1 < root.visualStack.length
            && !root.visualStack[root.selectedStackIndex + 1].locked
        playheadMs: Math.round(comparePreview.positionSeconds * 1000)
        positionEditable: !root.previewPlaying && (root.insideVisualClip || root.selectedPositionPoints.length === 0)
        previewPosition: root.selectedImagePreviewPosition
        onImageTransformEdited: (id, patch) => root.editImageTransform(id, patch, false)
        onImageEffectsEdited: (id, patch) => AppController.updateManualLayerEffects(
            AppController.selectedVideoId, AppController.selectedVideoSourceKey, id, patch)
        onRemovePositionPoint: (id, timeMs) => root.removeImagePositionPoint(id, timeMs)
        onSeekPositionPoint: timeMs => comparePreview.seekTo(timeMs / 1000)
        onImageOrderEdited: (id, direction) => AppController.reorderManualImage(
            AppController.selectedVideoId, AppController.selectedVideoSourceKey, id, direction)
        onDeleteImageRequested: id => AppController.removeClips([id], false)
        onAddedMediaAudioEdited: (id, patch) => AppController.updateClipProperties(id, patch)
        onEditTitleRequested: function(id) { root.openTitleEditor(id, 0, 0); }
        onTitleDismissed: {
            root.titleRequest = null;
            root.showInspector("tasks");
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
            root.showInspector("tasks");
        }
        onWatermarkSettingsEdited: stageInspector.scheduleSave()
    }

    ManualStageInspector {
        id: stageInspector
        parent: rightDock
        anchors.fill: parent
        visible: root.rightActivePanel === "tasks"
        currentStage: root.selectedStageIndex
        ocrRegionDraft: root.ocrRegionDraft
        ocrPointDraftTime: root.ocrPointDraftTimes[root.selectedOcrLayerId] ?? -1
        ocrComparisonEnabled: root.hasSource && !root.sourceReplacementPending
        ocrComparing: root.comparing
        onOcrCompareRequested: {
            const position = comparePreview.positionSeconds;
            comparePreview.pausePlayback();
            root.comparing = !root.comparing;
            comparePreview.seekTo(position);
        }
        ocrLayers: root.ocrLayers
        ocrOwner: root.timelineOwner
        onOcrBlurPreviewed: (id, strength) => {
            if (!strength || id !== root.selectedOcrLayerId) {
                comparePreview.blurStrengthGesture = null;
                return;
            }
            if (!comparePreview.blurStrengthGesture)
                comparePreview.revealBlurAt(Number(root.selectedOcrLayer.start_ms || 0),
                    Number(root.selectedOcrLayer.duration_ms || 0));
            comparePreview.blurStrengthGesture = {id, strength};
        }
        onOcrBlurCommitted: (id, strength) => {
            if (id !== root.selectedOcrLayerId || !root.canEditQuickTrack(root.selectedOcrLayer.track_id))
                return;
            if (!comparePreview.blurStrengthGesture)
                comparePreview.revealBlurAt(Number(root.selectedOcrLayer.start_ms || 0),
                    Number(root.selectedOcrLayer.duration_ms || 0));
            AppController.setOcrBlurStrength(AppController.selectedVideoId, AppController.selectedVideoSourceKey, id, strength);
        }
        selectedOcrLayer: root.selectedOcrLayer
        maskLayerEnabled: root.timelineCommandsEnabled
        onMaskLayerRequested: mode => root.addMaskLayer(mode)
        ocrModeDrafts: root.ocrModeDrafts
        onOcrModeDraftRequested: function(clipId, mode) {
            if (root.ocrPointDraftTimes[clipId] !== undefined) {
                root.discardOcrRegionDraft(clipId);
                root.ocrTransformActive = true;
            }
            const modes = Object.assign({}, root.ocrModeDrafts, {[clipId]: mode});
            if (mode === "blur" && root.selectedOcrLayer.live_blur) {
                const regions = Object.assign({}, root.ocrRegionDrafts);
                delete regions[clipId];
                delete modes[clipId];
                root.ocrRegionDrafts = regions;
            }
            root.ocrModeDrafts = modes;
        }
        onOcrLayerSelected: function(clipId) { root.selectOcrRegion(clipId); }
        onOcrRegionApplied: function(clipId) {
            const editedPoint = root.ocrPointDraftTimes[clipId] !== undefined;
            root.discardOcrRegionDraft(clipId);
            if (editedPoint && clipId === root.selectedOcrLayerId)
                root.ocrTransformActive = true;
        }
        onOcrRegionDraftRequested: function(region) { root.setOcrRegionDraft(root.selectedOcrLayerId, region); root.ocrTransformActive = true; }
        onOcrRegionDiscardRequested: root.discardOcrRegionDraft()
        toolModel: root.toolModel
        subtitleSegments: root.segments
        selectedSubtitleIndex: root.selectedSubtitleIndex
        currentSubtitleIndex: root.previewSubtitleIndex
        playheadSeconds: comparePreview.positionSeconds
        selectedEditorClip: root.selectedEditorClip
        audioClips: root.addedAudioClips
        audioTracks: root.timelineEditorTracks
        audioImportEnabled: manualEditorToolbar.insertTools.enabled && !AppController.backgroundMusicImportBusy
        onAudioSourceRequested: kind => {
            if (kind === "library")
                manualEditorToolbar.insertTools.fromLibrary("audio");
            else
                manualEditorToolbar.insertTools.fromFile("audio");
        }
        onAudioClipRequested: id => root.selectEditorClip(id)
        onAudioClipRemoveRequested: id => AppController.removeClips([id], false)
        onAudioClipSettingsEdited: (id, values) => root.editAudioClip(id, values)
        clipVolumeEditable: clip => root.canSetClipLevel(clip)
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

    ManualAudioQuickPopup {
        id: quickAudio
        owner: root.timelineOwner
        targetClip: clipMode ? (root.timelineEditorClips.find(item => item.clip_id === targetId) || ({})) : ({})
        readonly property var clipTrack: clipMode
            ? (root.timelineEditorTracks.find(track => track.track_id === targetClip.track_id) || ({})) : ({})
        targetValid: root.visible && AppController.hasSelectedVideo && root.editorModel.videoId === AppController.selectedVideoId
            && (!clipMode || (!!clipTrack.track_id && manualSubtitleTimeline.hasClipSound(targetClip)))
            && (mode !== "source-audio" || root.timelineEditorTracks.some(track => track.track_id === targetId))
            && (mode !== "voice" || root.timelineEditorTracks.some(track => track.track_id === targetId))
        editable: root.canEditTimelineLayers && (!clipMode || root.canEditQuickTrack(String(targetClip.track_id || "")))
        sourceEditable: root.canEditQuickTrack("source-audio")
        voiceEditable: root.canEditQuickTrack("voice")
        clipTrackSilent: Boolean(clipTrack.muted) || clipTrack.visible === false
        clipVolume: clipMode ? PositionKeyframes.volumeAt(targetClip, root.editTimeMs) : 100
        clipVolumeEditable: !clipMode || root.canSetClipLevel(targetClip)
        sourceReady: root.timelineEditorClips.some(item => item.track_id === "source-audio" && item.enabled)
        sourceLabel: AppController.enableAudioSeparation && stageInspector.hasCurrentCache("source")
            ? qsTr("Âm nền") : qsTr("Âm thanh gốc")
        sourceLevel: AppController.originalVolume
        voiceLevel: AppController.ttsVolume
        hasVoice: stageInspector.hasPublishedVoice
        onLevelEdited: (target, volume) => {
            if (!quickAudio.currentTarget || !quickAudio.editable)
                return;
            if (target === "clip") {
                const current = quickAudio.targetClip;
                if (root.canEditQuickTrack(String(current.track_id || "")))
                    root.editAudioClip(String(current.clip_id), {volume_percent: volume});
            } else if (root.canEditQuickTrack(target)) {
                stageInspector.setAudioLevel(target, volume);
            }
        }
        onDetailsRequested: (mode, id) => {
            if (mode === "clip") {
                root.selectEditorClip(id);
            } else {
                root.dismissSubtitleEditor();
                root.dismissWatermarkEditor();
                root.selectedStageIndex = 5;
                root.showInspector("tasks");
            }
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
