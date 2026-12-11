pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQml.Models
import "."
import "TimelineViewport.js" as TimelineViewport
import "TimelineTrackLayout.js" as TrackLayout
import "PositionKeyframes.js" as PositionKeyframes
import "EditorTimecode.js" as EditorTimecode

Rectangle {
    id: root

    property var segments: []
    property int selectedIndex: -1
    property real duration: 1
    property real position: 0
    property url thumbnailSource: ""
    property real zoomFactor: 1
    property bool editingClip: false
    property bool layerReorderEnabled: false
    property bool positionPointsEditable: false
    property string positionPointOwner: ""
    property var notes: []
    property bool mediaCommandsEnabled: false
    property bool mainTrackEditable: false
    property string selectedMainClip: ""
    readonly property var mainTrackRows: editorClips.filter(clip => clip.main_source === true)
    property var mainTrackDrop: null
    property Item mainTrackDrag: null
    property bool canPasteMedia: false
    property Item draggedPositionMark: null
    readonly property bool timelineGestureActive: editingClip || draggedPositionMark !== null
    property bool groupedTracks: false
    property var foldedGroups: ({mask: true})
    property string draggedLayerId: ""
    property point layerPointer: Qt.point(0, 0)
    readonly property point layerViewportPoint: timelineFlick.mapFromItem(null, layerPointer.x, layerPointer.y)
    readonly property var visualLayerRows: extraTracks.filter(track => visualLayer(track.track_id)
        && trackLayout.positions[track.track_id] !== undefined)
        .map(track => ({id: String(track.track_id), y: trackLayout.positions[track.track_id]}))
    readonly property var layerDrop: draggedLayerId ? dropTarget(layerViewportPoint) : null
    property bool managedScrubbing: false
    property bool snappingEnabled: true
    property real workRangeStart: -1
    property real workRangeEnd: -1
    property bool showTimelineToolbar: false
    property alias toolbarContent: toolbarExtras.data
    property var editorTracks: []
    property var editorClips: []
    property var waveformModel: null
    readonly property int waveformRevision: waveformModel ? waveformModel.waveformRevision : 0
    readonly property bool sourceTrimEnabled: false
    property var selectedClipIds: []
    property var visibleSegments: []
    property var visibleTicks: []
    property real visibleStartSeconds: 0
    property real visibleEndSeconds: 1
    property real pendingZoomAnchorTime: 0
    property real pendingZoomAnchorX: 0
    property real wheelZoomFactor: 1
    property real wheelZoomAnchorX: 0

    signal segmentSelected(int index)
    signal segmentFocused(int index)
    signal seekRequested(real seconds)
    signal scrubStarted(real seconds)
    signal scrubMoved(real seconds)
    signal scrubFinished(real seconds)
    signal interactionDismissed()
    signal timingCommitted(int index, real start, real end)
    signal timingCommitResolution(int index, bool accepted)
    signal clipSelected(string clipId, bool additive)
    signal trackSelected(string trackId)
    signal trackStateRequested(string trackId, string propertyName, bool value)
    signal clipMoveCommitted(string clipId, int startMs, string trackId)
    signal clipTrimCommitted(string clipId, string edge, int timeMs)
    signal layerDeleteRequested(string trackId)
    signal layerOrderRequested(string trackId, string anchorId, bool inFront)
    signal positionPointRemoveRequested(string clipId, int timeMs)
    signal positionPointMoveRequested(string clipId, int originalMs, int targetMs)
    signal positionPointEditRequested(string clipId, int timeMs)
    signal noteRequested(var note)
    signal noteRemoveRequested(string id)
    signal clipCommandRequested(string command, string clipId)
    signal trackRenameRequested(string id, string name)
    signal audioFadeRequested(string clipId, bool fadeIn, int timeMs)
    signal mainClipSelected(string id)
    signal mainClipCommand(string command, string id, int value)
    signal resultSplitRequested(string clipId, int timeMs)
    signal resultDeleteRequested(string clipId)

    readonly property real trackLeft: groupedTracks ? 176 : 140
    readonly property real usableWidth: Math.max(1, timelineFlick.width - trackLeft - 8)
    readonly property real latestClipEnd: editorClips.reduce(function(latest, clip) {
        return Math.max(latest, (Number(clip.start_ms || 0)
            + Number(clip.duration_ms || 0)) / 1000);
    }, 0)
    readonly property real sourcePictureEnd: editorClips.reduce(function(latest, clip) {
        if (String(clip.track_id || "") !== "source-video")
            return latest;
        return Math.max(latest, (Number(clip.start_ms || 0)
            + Number(clip.duration_ms || 0)) / 1000);
    }, 0)
    // Leave a work area after the source so the last subtitle/audio layer can
    // be moved later without first shortening it. Extend again as edits grow.
    readonly property real timelineDuration: Math.max(duration, latestClipEnd)
        + Math.max(10, duration * 0.2)
    readonly property real fitPixelsPerSecond: usableWidth / Math.max(0.1, timelineDuration)
    readonly property real pixelsPerSecond: fitPixelsPerSecond * zoomFactor
    readonly property real trackWidth: Math.max(usableWidth, timelineDuration * pixelsPerSecond)
    readonly property real snapDistanceSeconds: Math.min(0.16, 8 / Math.max(1, pixelsPerSecond))
    readonly property var snapIndex: TimelineViewport.buildSnapIndex(segments, editorClips)
    readonly property real tickStep: TimelineViewport.tickInterval(pixelsPerSecond)
    readonly property var clipIndicesById: {
        const indices = {};
        for (let index = 0; index < editorClips.length; ++index)
            indices[String(editorClips[index].clip_id || "")] = index;
        return indices;
    }
    readonly property var indexedSegments: segments.map(function(segment, index) {
        return Object.assign({ "sourceIndex": index }, segment);
    })
    readonly property var subtitleIntervalIndex: TimelineViewport.buildIndex(indexedSegments, false)
    readonly property var clipIntervalIndices: {
        const indices = {};
        for (const trackId in clipsByTrack)
            indices[trackId] = TimelineViewport.buildIndex(clipsByTrack[trackId], true);
        return indices;
    }
    readonly property var clipsByTrack: {
        const groups = {};
        for (let index = 0; index < editorClips.length; ++index) {
            const clip = editorClips[index];
            const trackId = String(clip.track_id || "");
            if (trackId === "overlays" && String(clip.clip_id || "") !== "watermark-1")
                continue;
            if (!groups[trackId])
                groups[trackId] = [];
            groups[trackId].push(clip);
        }
        return groups;
    }
    readonly property real minimumSegmentDuration: 0.12
    readonly property var extraTracks: {
        const rows = editorTracks.filter(function(track) {
            const trackId = String(track.track_id || "");
            if (trackId === "source-video" || trackId === "subtitles")
                return false;
            if (trackId === "overlays")
                return editorClips.some(function(clip) {
                    return String(clip.clip_id || "") === "watermark-1";
                });
            if (trackId === "titles")
                return Boolean(clipsByTrack[trackId] && clipsByTrack[trackId].length);
            return true;
        });
        // Topmost independent layer is drawn in front; keep other rows in place.
        const visualRows = rows.filter(track => visualLayer(track.track_id));
        return rows.map(track => visualLayer(track.track_id) ? visualRows.pop() : track);
    }
    readonly property var trackLayout: TrackLayout.project(extraTracks, groupedTracks, foldedGroups)
    readonly property real trackCanvasHeight: trackLayout.height
    readonly property bool sourceRowVisible: trackLayout.positions["source-video"] !== undefined
    readonly property bool dialogueRowVisible: trackLayout.positions.subtitles !== undefined
    readonly property real sourceRowY: trackLayout.positions["source-video"] ?? 0
    readonly property real dialogueRowY: trackLayout.positions.subtitles ?? 0

    color: Theme.codeSurface
    radius: 0
    border.width: 0
    clip: true
    Keys.onDeletePressed: event => { event.accepted = root.activeFocus; }
    onPositionPointOwnerChanged: {
        if (mainTrackDrag)
            mainTrackDrag.cancelMove();
        positionPointMenu.targetPoint = null;
        positionPointMenu.close();
        noteMenu.close();
        mediaClipMenu.close();
        mainClipMenu.close();
    }

    MainTrackClipMenu {
        id: mainClipMenu
        readonly property var target: root.mainTrackRows[clipIndex]
        clipIndex: root.mainTrackRows.findIndex(clip => clip.clip_id === clipId)
        clipCount: root.mainTrackRows.length
        playheadMs: Math.round(root.position * 1000)
        clipStartMs: target ? target.start_ms : 0
        clipEndMs: target ? target.start_ms + target.duration_ms : 0
        canSplit: !!target && playheadMs >= target.start_ms + 100
            && playheadMs <= target.start_ms + target.duration_ms - 100
        editable: root.mainTrackEditable && clipIndex >= 0
        onCommandRequested: (command, id, value) => root.mainClipCommand(command, id, value)
        onSeekRequested: ms => root.seekRequested(ms / 1000)
    }
    onPositionPointsEditableChanged: if (!positionPointsEditable) positionPointMenu.close()

    function mainInsertion(clipId, cursorMs) {
        const other = mainTrackRows.filter(clip => clip.clip_id !== clipId);
        let index = other.findIndex(clip => cursorMs < clip.start_ms + clip.duration_ms / 2);
        if (index < 0)
            index = other.length;
        if (!other.length || mainTrackRows[index].clip_id === clipId)
            return null;
        const last = other[other.length - 1];
        return {index: index, timeMs: index < other.length
            ? other[index].start_ms : last.start_ms + last.duration_ms};
    }

    function hasPositionPoint(clipId, timeMs) {
        const clip = editorClips[clipIndicesById[clipId]];
        return !!clip && visualLayer(clip.track_id)
            && !extraTracks.some(track => track.track_id === clip.track_id && track.locked)
            && PositionKeyframes.times(clip).includes(timeMs - Number(clip.start_ms || 0));
    }

    function mediaRowForDrop(clip, y, startMs, lengthMs) {
        const prefix = "manual-" + clip.kind + "-";
        const row = extraTracks.find(track => {
            const top = trackLayout.positions[track.track_id];
            return top !== undefined && y >= top && y < top + 36;
        });
        if (!row || row.locked || !String(row.track_id).startsWith(prefix))
            return "";
        const clips = clipsByTrack[row.track_id] || [];
        return clips.some(other => other.clip_id !== clip.clip_id && startMs < other.start_ms + other.duration_ms
            && other.start_ms < startMs + lengthMs) ? "" : String(row.track_id);
    }

    function removePositionPoint(clipId, timeMs) {
        if (!positionPointsEditable || !hasPositionPoint(clipId, timeMs))
            return;
        // Keep Delete scoped to the timeline after its focused diamond vanishes.
        forceActiveFocus(Qt.OtherFocusReason);
        positionPointRemoveRequested(clipId, timeMs);
    }

    TopBarPopupMenu {
        id: positionPointMenu
        objectName: "timelinePositionPointMenu"
        property var targetPoint: null
        menuContentWidth: 208
        onClosed: targetPoint = null

        AppMenuItem {
            text: qsTr("Đổi thời điểm…")
            enabled: root.positionPointsEditable && !!positionPointMenu.targetPoint
                && root.hasPositionPoint(positionPointMenu.targetPoint.id, positionPointMenu.targetPoint.ms)
            onTriggered: {
                const point = positionPointMenu.targetPoint;
                if (point)
                    root.positionPointEditRequested(point.id, point.ms);
            }
        }

        AppMenuItem {
            objectName: "timelineRemovePointAction"
            text: qsTr("Xóa điểm chuyển động")
            iconGlyph: IconCatalog.glyph("delete")
            leadingIconWithText: true
            enabled: root.positionPointsEditable && !!positionPointMenu.targetPoint
                && root.hasPositionPoint(positionPointMenu.targetPoint.id, positionPointMenu.targetPoint.ms)
            onTriggered: {
                const point = positionPointMenu.targetPoint;
                if (point)
                    root.removePositionPoint(point.id, point.ms);
            }
        }
    }

    TopBarPopupMenu {
        id: noteMenu
        property var note: null
        menuContentWidth: 180
        onClosed: note = null
        AppMenuItem {
            text: qsTr("Sửa mốc ghi chú…")
            enabled: root.mediaCommandsEnabled && !!noteMenu.note
            onTriggered: root.noteRequested(noteMenu.note)
        }
        AppMenuItem {
            text: qsTr("Xóa mốc ghi chú")
            iconGlyph: IconCatalog.glyph("delete")
            enabled: root.mediaCommandsEnabled && !!noteMenu.note
            onTriggered: root.noteRemoveRequested(String(noteMenu.note.marker_id))
        }
    }

    TopBarPopupMenu {
        id: mediaClipMenu
        property string clipId: ""
        menuContentWidth: 218
        onClosed: clipId = ""
        AppMenuItem {
            text: qsTr("Tách tại vị trí phát")
            iconGlyph: IconCatalog.glyph("split")
            enabled: root.mediaCommandsEnabled
            onTriggered: root.clipCommandRequested("split", mediaClipMenu.clipId)
        }
        AppMenuItem {
            text: qsTr("Sao chép")
            iconGlyph: IconCatalog.glyph("copy")
            enabled: root.mediaCommandsEnabled
            onTriggered: root.clipCommandRequested("copy", mediaClipMenu.clipId)
        }
        AppMenuItem {
            text: qsTr("Dán tại vị trí phát")
            iconGlyph: IconCatalog.glyph("paste")
            enabled: root.canPasteMedia
            onTriggered: root.clipCommandRequested("paste", mediaClipMenu.clipId)
        }
        AppMenuItem {
            text: qsTr("Nhân bản")
            enabled: root.mediaCommandsEnabled
            onTriggered: root.clipCommandRequested("duplicate", mediaClipMenu.clipId)
        }
        AppMenuItem {
            text: qsTr("Xóa đoạn")
            iconGlyph: IconCatalog.glyph("delete")
            enabled: root.mediaCommandsEnabled
            onTriggered: root.clipCommandRequested("delete", mediaClipMenu.clipId)
        }
        AppMenuItem {
            text: qsTr("Xóa và khép khoảng trống")
            enabled: root.mediaCommandsEnabled
            onTriggered: root.clipCommandRequested("ripple", mediaClipMenu.clipId)
        }
    }

    function clamp(value, lower, upper) {
        return Math.max(lower, Math.min(upper, value));
    }

    function visualLayer(trackId) {
        return /^manual-(image|video)-/.test(String(trackId || ""));
    }

    function groupLabel(id) {
        switch (id) {
        case "picture": return qsTr("Video chính");
        case "visual": return qsTr("Hình & chữ");
        case "dialogue": return qsTr("Lời thoại");
        case "audio": return qsTr("Âm thanh");
        case "mask": return qsTr("Vùng che phụ đề");
        default: return "";
        }
    }

    function setGroupFolded(id, folded) {
        if (!!foldedGroups[id] === folded)
            return;
        const next = Object.assign({}, foldedGroups);
        next[id] = folded;
        foldedGroups = next;
    }

    function resetTrackGroups() {
        foldedGroups = ({mask: true});
        timelineFlick.contentY = 0;
    }

    function revealMaskTracks() {
        setGroupFolded("mask", false);
        Qt.callLater(function() {
            if (!root.groupedTracks)
                return;
            const group = root.trackLayout.groups.find(group => group.id === "mask");
            if (group && group.y + 60 > timelineFlick.contentY + timelineFlick.height)
                timelineFlick.contentY = root.clamp(group.y - 28, 0,
                    timelineFlick.contentHeight - timelineFlick.height);
        });
    }

    function revealTrack(trackId) {
        if (!groupedTracks)
            return;
        setGroupFolded(TrackLayout.groupFor(trackById(trackId)), false);
        const y = trackLayout.positions[trackId];
        if (y === undefined)
            return;
        const height = trackId === "subtitles" ? 50 : 40;
        if (y < timelineFlick.contentY + 28 || y + height > timelineFlick.contentY + timelineFlick.height)
            timelineFlick.contentY = root.clamp(y - 32, 0,
                timelineFlick.contentHeight - timelineFlick.height);
    }

    function dropTarget(pointInViewport) {
        if (pointInViewport.x < 0 || pointInViewport.x >= timelineFlick.width)
            return null;
        const y = pointInViewport.y + timelineFlick.contentY;
        let target = -1;
        let source = -1;
        let gap = Infinity;
        for (let i = 0; i < visualLayerRows.length; ++i) {
            const row = visualLayerRows[i];
            if (row.id === draggedLayerId)
                source = i;
            const distance = Math.abs(y - (row.y + 16));
            if (distance < gap) {
                gap = distance;
                target = i;
            }
        }
        if (target < 0 || source < 0 || target === source)
            return null;
        const row = visualLayerRows[target];
        if (groupedTracks && Math.abs(y - (row.y + 16)) > 23)
            return null;
        const inFront = y < row.y + 16;
        const destination = target + (inFront ? 0 : 1) - (source < target ? 1 : 0);
        return destination !== source ? { id: row.id, y: row.y, inFront: inFront } : null;
    }

    function finishLayerDrag(scene, commit) {
        if (!draggedLayerId)
            return;
        const trackId = draggedLayerId;
        const drop = commit && layerReorderEnabled
            ? dropTarget(timelineFlick.mapFromItem(null, scene.x, scene.y)) : null;
        draggedLayerId = "";
        if (drop)
            layerOrderRequested(trackId, drop.id, drop.inFront);
    }

    function stepLayer(trackId, direction) {
        const index = visualLayerRows.findIndex(row => row.id === trackId);
        const target = visualLayerRows[index - direction];
        if (index >= 0 && target)
            layerOrderRequested(trackId, target.id, direction > 0);
    }

    function trackById(trackId) {
        for (let index = 0; index < editorTracks.length; ++index) {
            if (String(editorTracks[index].track_id || "") === trackId)
                return editorTracks[index];
        }
        return ({ "track_id": trackId, "name": trackId,
            "kind": "overlay", "visible": true, "locked": false,
            "muted": false, "solo": false });
    }

    function formatShortTime(secondsValue) {
        const totalMs = Math.max(0, Math.round(Number(secondsValue || 0) * 1000));
        const minutes = Math.floor(totalMs / 60000);
        const seconds = Math.floor((totalMs % 60000) / 1000);
        const tenths = Math.floor((totalMs % 1000) / 100);
        return minutes > 0 ? String(minutes) + ":" + String(seconds).padStart(2, "0") + "." + String(tenths) : String(seconds) + "." + String(tenths) + "s";
    }

    function previousEnd(index) {
        return index > 0 ? Number(segments[index - 1].end || 0) : 0;
    }

    function nextStart(index) {
        return index + 1 < segments.length ? Number(segments[index + 1].start || timelineDuration) : timelineDuration;
    }

    function snapTime(value, index, includePrevious, includeNext) {
        if (!snappingEnabled)
            return value;
        // A short magnetic threshold is always active. It is intentionally
        // not exposed as a toolbar mode: editors should feel precise without
        // asking users to understand or manage another persistent setting.
        const trailing = [];
        if (includePrevious && index > 0)
            trailing.push(previousEnd(index));
        if (includeNext && index + 1 < segments.length)
            trailing.push(nextStart(index));
        return TimelineViewport.snap(snapIndex, value, snapDistanceSeconds,
            [0, duration, timelineDuration, position], trailing);
    }

    function snapTargets() {
        const targets = [0, duration, timelineDuration, position];
        for (let index = 0; index < segments.length; ++index) {
            targets.push(Number(segments[index].start || 0));
            targets.push(Number(segments[index].end || 0));
        }
        for (let index = 0; index < editorClips.length; ++index) {
            const clip = editorClips[index];
            const start = Number(clip.start_ms || 0) / 1000;
            targets.push(start);
            targets.push(start + Number(clip.duration_ms || 0) / 1000);
        }
        return targets;
    }

    function snapAnyTime(value) {
        if (!snappingEnabled)
            return value;
        return TimelineViewport.snap(snapIndex, value, snapDistanceSeconds,
            [0, duration, timelineDuration, position], []);
    }

    function zoomAt(viewX, requestedFactor) {
        if (timelineGestureActive)
            return;
        const oldScale = Math.max(0.001, pixelsPerSecond);
        const anchorX = clamp(viewX, trackLeft, timelineFlick.width);
        const anchorTime = clamp((timelineFlick.contentX + anchorX - trackLeft) / oldScale, 0, timelineDuration);
        pendingZoomAnchorX = anchorX;
        pendingZoomAnchorTime = anchorTime;
        zoomFactor = clamp(requestedFactor, 1, 24);
        zoomPositionTimer.restart();
    }

    function zoomTimeline(multiplier) {
        // Use the same anchored zoom as the wheel, without editing clip time.
        wheelZoomTimer.stop();
        zoomAt(trackLeft + usableWidth / 2, zoomFactor * multiplier);
    }

    function queueWheelZoom(viewX, multiplier) {
        wheelZoomAnchorX = viewX;
        wheelZoomFactor = clamp((wheelZoomTimer.running ? wheelZoomFactor : zoomFactor) * multiplier, 1, 24);
        if (!wheelZoomTimer.running)
            wheelZoomTimer.start();
    }

    function panByPixels(delta) {
        timelineFlick.contentX = clamp(timelineFlick.contentX + delta, 0, Math.max(0, timelineFlick.contentWidth - timelineFlick.width));
    }

    function ensurePositionVisible() {
        if (timelineGestureActive || zoomFactor <= 1 || timelineFlick.moving || timelineFlick.dragging)
            return;
        const playheadX = trackLeft + position * pixelsPerSecond;
        const leftBoundary = timelineFlick.contentX + trackLeft + 24;
        const rightBoundary = timelineFlick.contentX + timelineFlick.width - 32;
        if (playheadX < leftBoundary)
            timelineFlick.contentX = clamp(playheadX - trackLeft - 24, 0, Math.max(0, timelineFlick.contentWidth - timelineFlick.width));
        else if (playheadX > rightBoundary)
            timelineFlick.contentX = clamp(playheadX - timelineFlick.width + 32, 0, Math.max(0, timelineFlick.contentWidth - timelineFlick.width));
    }

    function resolveTimingCommit(sourceIndex, accepted) {
        timingCommitResolution(sourceIndex, accepted);
        editingClip = false;
    }

    function refreshVisibleSegments() {
        if (editingClip)
            return;
        // Fit zoom for long videos is often below one pixel per second.
        // Keep that scale when converting the viewport back to media time.
        const buffer = Math.max(2, 160 / Math.max(0.001, pixelsPerSecond));
        const left = Math.max(0, (timelineFlick.contentX - trackLeft)
            / Math.max(0.001, pixelsPerSecond) - buffer);
        const right = (timelineFlick.contentX + timelineFlick.width - trackLeft)
            / Math.max(0.001, pixelsPerSecond) + buffer;
        visibleStartSeconds = left;
        visibleEndSeconds = right;
        const next = TimelineViewport.intersect(subtitleIntervalIndex, left, right);
        visibleSegments = next;
        TimelineViewport.sync(visibleSegmentModel, next.map(function(segment) {
            return { "entryKey": String(segment.sourceIndex), "entryIndex": segment.sourceIndex };
        }));
        TimelineViewport.sync(visibleSourceClipModel,
            TimelineViewport.intersect(clipIntervalIndices["source-video"], left, right).map(function(clip) {
                return {"entryKey": String(clip.clip_id), "entryIndex": root.clipIndicesById[String(clip.clip_id)]};
            }));
        const firstTick = Math.max(0, Math.floor(left / tickStep));
        const lastTick = Math.min(Math.ceil(timelineDuration / tickStep),
            Math.ceil(right / tickStep));
        const ticks = [];
        for (let index = firstTick; index <= lastTick; ++index)
            ticks.push(index);
        visibleTicks = ticks;
        TimelineViewport.sync(visibleTickModel, ticks.map(function(index) {
            return { "entryKey": String(index), "entryIndex": index };
        }));
    }

    function scheduleVisibleRefresh() {
        // Throttle, not debounce: continuous input must not postpone updates.
        if (!visibleRefreshTimer.running)
            visibleRefreshTimer.start();
    }

    onPositionChanged: ensurePositionVisible()
    onEditorClipsChanged: scheduleVisibleRefresh()
    onSegmentsChanged: {
        editingClip = false;
        scheduleVisibleRefresh();
    }
    onZoomFactorChanged: scheduleVisibleRefresh()
    onWidthChanged: scheduleVisibleRefresh()
    onDurationChanged: scheduleVisibleRefresh()
    onTimelineDurationChanged: scheduleVisibleRefresh()
    onEditingClipChanged: if (!editingClip) scheduleVisibleRefresh()
    Component.onCompleted: {
        syncTrackModel();
        scheduleVisibleRefresh();
    }
    onTrackLayoutChanged: {
        draggedLayerId = "";
        syncTrackModel();
    }
    onSelectedClipIdsChanged: {
        if (groupedTracks && selectedClipIds.length) {
            const clip = editorClips[clipIndicesById[selectedClipIds[0]]];
            if (clip)
                revealTrack(String(clip.track_id));
        }
    }
    onLayerReorderEnabledChanged: if (!layerReorderEnabled) draggedLayerId = ""
    function syncTrackModel() {
        if (!layerTrackModel)
            return;
        TimelineViewport.sync(layerTrackModel, extraTracks.map(function(track, index) {
            return {entryKey: String(track.track_id || ""), entryIndex: index};
        }).filter(entry => trackLayout.positions[entry.entryKey] !== undefined));
    }
    ListModel { id: layerTrackModel }

    ListModel { id: visibleSegmentModel }
    ListModel { id: visibleSourceClipModel }
    ListModel { id: visibleTickModel }

    Timer {
        id: visibleRefreshTimer
        interval: 16
        onTriggered: root.refreshVisibleSegments()
    }

    Timer {
        id: wheelZoomTimer
        interval: 16
        onTriggered: root.zoomAt(root.wheelZoomAnchorX, root.wheelZoomFactor)
    }

    Timer {
        id: zoomPositionTimer
        interval: 0
        repeat: false
        onTriggered: {
            const nextContentX = root.trackLeft
                + root.pendingZoomAnchorTime * root.pixelsPerSecond
                - root.pendingZoomAnchorX;
            timelineFlick.contentX = root.clamp(
                nextContentX,
                0,
                Math.max(0, timelineFlick.contentWidth - timelineFlick.width)
            );
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 0
        spacing: root.showTimelineToolbar ? 1 : Theme.space4

        Rectangle {
            objectName: "timelineToolbar"
            visible: root.showTimelineToolbar
            Layout.fillWidth: true
            Layout.preferredHeight: 42
            color: Theme.surfaceElevated
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: Theme.space8
                anchors.rightMargin: Theme.space8
                spacing: Theme.space8

                RowLayout {
                    id: toolbarExtras
                    Layout.fillWidth: true
                }
                Rectangle {
                    Layout.preferredWidth: 1
                    Layout.preferredHeight: 16
                    color: Theme.divider
                }
                Item {
                    id: toolbarZoomHost
                    Layout.preferredWidth: zoomButtons.implicitWidth
                    Layout.fillHeight: true
                }
            }
        }

        Flickable {
            id: timelineFlick
            objectName: "timelineViewport"
            onContentXChanged: root.scheduleVisibleRefresh()
            onWidthChanged: root.scheduleVisibleRefresh()
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: root.trackLeft + root.trackWidth + 8
            contentHeight: Math.max(height, root.trackCanvasHeight)
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.AutoFlickDirection
            interactive: !root.timelineGestureActive && !root.draggedLayerId

            Timer {
                interval: 24
                repeat: true
                running: !!root.draggedLayerId && (root.layerViewportPoint.y < 44
                    || root.layerViewportPoint.y > timelineFlick.height - 20)
                onTriggered: {
                    const delta = root.layerViewportPoint.y < 44 ? -9 : 9;
                    timelineFlick.contentY = root.clamp(timelineFlick.contentY + delta, 0,
                        timelineFlick.contentHeight - timelineFlick.height);
                }
            }

            // Pointer handlers participate in Qt Quick's grab negotiation, so
            // wheel zoom remains available above delegates without placing a
            // high-z MouseArea over the draggable clips.  That overlay was the
            // reason clips stopped moving/resizing after toolbar zoom.
            WheelHandler {
                id: timelineWheelHandler
                target: null
                blocking: true
                enabled: !root.timelineGestureActive && !root.draggedLayerId
                onWheel: function (event) {
                    const angle = event.angleDelta.y !== 0 ? event.angleDelta.y : event.angleDelta.x;
                    const pixel = event.pixelDelta.y !== 0 ? event.pixelDelta.y : event.pixelDelta.x;
                    const delta = angle !== 0 ? angle : pixel;
                    if (delta === 0)
                        return;
                    if (root.groupedTracks && event.x < root.trackLeft
                            && (event.modifiers & (Qt.ControlModifier | Qt.ShiftModifier)) === 0
                            && timelineFlick.contentHeight > timelineFlick.height) {
                        timelineFlick.contentY = root.clamp(timelineFlick.contentY - delta / 2,
                            0, timelineFlick.contentHeight - timelineFlick.height);
                    } else if ((event.modifiers & Qt.ShiftModifier) === 0) {
                        const steps = angle !== 0 ? delta / 120 : delta / 80;
                        root.queueWheelZoom(event.x, Math.pow(1.2, steps));
                    } else if (root.zoomFactor > 1.001) {
                        root.panByPixels(-delta);
                    }
                    event.accepted = true;
                }
            }

            Item {
                id: timelineCanvas
                width: timelineFlick.contentWidth
                height: Math.max(timelineFlick.height, root.trackCanvasHeight)

                Rectangle {
                    x: timelineFlick.contentX
                    y: timelineFlick.contentY
                    width: timelineFlick.width
                    height: 28
                    z: 10
                    color: Theme.surface
                }

                Rectangle {
                    objectName: "timelineWorkRange"
                    visible: root.workRangeStart >= 0 && root.workRangeEnd > root.workRangeStart
                    x: root.trackLeft + root.workRangeStart * root.pixelsPerSecond
                    y: timelineFlick.contentY + 22
                    width: Math.max(0, (root.workRangeEnd - root.workRangeStart) * root.pixelsPerSecond)
                    height: 6
                    z: 11
                    color: Theme.interactiveMuted
                }
                Repeater {
                    model: [root.workRangeStart, root.workRangeEnd]
                    delegate: Rectangle {
                        required property real modelData
                        visible: modelData >= 0
                        x: root.trackLeft + modelData * root.pixelsPerSecond
                        y: timelineFlick.contentY + 15
                        width: 2
                        height: 13
                        z: 11
                        color: Theme.interactive
                    }
                }

                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    onClicked: function (mouse) {
                        if (mouse.x < root.trackLeft)
                            return;
                        root.interactionDismissed();
                        root.seekRequested(root.clamp((mouse.x - root.trackLeft) / root.pixelsPerSecond, 0, root.duration));
                    }
                }

                Rectangle {
                    id: rulerZoomHost
                    objectName: "timelineZoomControls"
                    x: timelineFlick.contentX
                    y: timelineFlick.contentY
                    width: root.trackLeft
                    height: 28
                    color: Theme.surface
                    z: 12
                }

                Repeater {
                    model: root.notes
                    delegate: IconButton {
                        id: noteButton
                        required property var modelData
                        readonly property real seconds: Number(modelData.time_ms || 0) / 1000
                        objectName: "timelineNote-" + String(modelData.marker_id)
                        x: root.trackLeft + seconds * root.pixelsPerSecond - 5
                        y: timelineFlick.contentY
                        z: 11
                        controlSize: 19
                        glyph: "\uE7C1"
                        toolTipText: String(modelData.name || "")
                        showToolTip: true
                        onClicked: root.seekRequested(seconds)
                        function options() {
                            if (!root.mediaCommandsEnabled)
                                return;
                            noteMenu.note = modelData;
                            noteMenu.popup(noteButton, 0, height);
                        }
                        Keys.onPressed: event => {
                            if (event.key === Qt.Key_Menu || (event.key === Qt.Key_F10
                                    && event.modifiers === Qt.ShiftModifier)) {
                                event.accepted = true;
                                options();
                            }
                        }
                        TapHandler {
                            acceptedButtons: Qt.RightButton
                            onTapped: noteButton.options()
                        }
                    }
                }

                Repeater {
                    model: visibleTickModel
                    delegate: Item {
                        id: tick
                        required property int entryIndex
                        readonly property int modelData: entryIndex
                        x: root.trackLeft + modelData * root.tickStep * root.pixelsPerSecond
                        y: timelineFlick.contentY
                        width: 1
                        height: 26
                        z: 11

                        Rectangle {
                            x: 0
                            y: 17
                            width: 1
                            height: tick.modelData % 2 === 0 ? 11 : 7
                            color: Theme.textSubtle
                        }

                        Text {
                            x: 5
                            y: 0
                            text: root.formatShortTime(tick.modelData * root.tickStep)
                            color: Theme.textSubtle
                            font.pixelSize: Theme.label
                        }
                    }
                }

                TrackHeader {
                    id: sourceTrackHeader
                    objectName: "timelineSourceHeader"
                    x: timelineFlick.contentX
                    y: root.sourceRowY
                    visible: root.sourceRowVisible
                    width: root.trackLeft - 4
                    height: 40
                    z: 8
                    readonly property var track: root.trackById("source-video")
                    title: root.mainTrackRows.length ? qsTr("Video chính") : String(track.name || qsTr("Video nguồn"))
                    kind: "source_video"
                    showKindIcon: root.groupedTracks
                    studioStyle: root.groupedTracks
                    legacyReadOnly: true
                    itemCount: root.mainTrackRows.length
                    trackVisible: Boolean(track.visible)
                    selected: !!root.selectedMainClip
                        || String(AppController.manualEditorDocumentModel.selectedTrackId || "") === "source-video"
                    onSelectedRequested: root.trackSelected("source-video")
                    onVisibilityToggled: root.trackStateRequested("source-video", "visible", !trackVisible)
                }

                Repeater {
                    model: root.trackLayout.groups
                    delegate: Rectangle {
                        id: groupRow
                        required property var modelData
                        readonly property string groupId: String(modelData.id)
                        x: timelineFlick.contentX
                        y: modelData.y
                        width: timelineFlick.width
                        height: 25
                        color: Theme.codeSurface
                        z: 6

                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            x: root.trackLeft
                            width: parent.width - x
                            height: 1
                            color: Theme.divider
                        }
                        TimelineGroupHeader {
                            objectName: "timelineGroup-" + groupRow.groupId
                            width: root.trackLeft
                            height: groupRow.height
                            text: root.groupLabel(groupRow.groupId)
                            folded: groupRow.modelData.folded
                            enabled: !root.editingClip && !root.draggedLayerId
                            onClicked: root.setGroupFolded(groupRow.groupId, !folded)
                        }
                    }
                }

                Rectangle {
                    objectName: "timelineLayerDropGuide"
                    visible: root.layerDrop !== null
                    x: timelineFlick.contentX
                    y: root.layerDrop ? root.layerDrop.y + (root.layerDrop.inFront ? -2 : 33) : 0
                    width: timelineFlick.width - 4
                    height: 2
                    z: 9
                    color: Theme.interactive
                }

                Repeater {
                    model: layerTrackModel

                    delegate: Item {
                        id: layerTrack
                        objectName: "timelineTrack-" + trackId
                        required property int index
                        required property int entryIndex
                        readonly property var modelData: root.extraTracks[entryIndex] || ({})
                        readonly property string trackId: String(modelData.track_id || "")
                        readonly property int visualOrder: root.visualLayerRows.findIndex(row => row.id === trackId)
                        readonly property bool combinedVoice: trackId === "voice"
                        readonly property bool addedMediaLayer: /^manual-(image|video|audio)-/.test(trackId)
                        readonly property bool canEditClips: trackId !== "overlays" && !modelData.locked
                        readonly property bool canMoveClips: canEditClips && trackId !== "result"
                        readonly property var clips: TimelineViewport.intersect(root.clipIntervalIndices[trackId],
                            root.visibleStartSeconds, root.visibleEndSeconds)
                        readonly property var clipEntries: clips.map(function(clip) {
                                const key = String(clip.clip_id || "");
                                return { "entryKey": key, "entryIndex": root.clipIndicesById[key] };
                            }).filter(entry => entry.entryIndex !== undefined)
                        function syncClips() {
                            if (layerClipModel)
                                TimelineViewport.sync(layerClipModel, clipEntries);
                        }
                        onClipEntriesChanged: syncClips()
                        Component.onCompleted: syncClips()
                        ListModel { id: layerClipModel }
                        x: 0
                        y: root.trackLayout.positions[trackId] ?? 0
                        width: root.trackLeft + root.trackWidth
                        height: combinedVoice ? 16 : 32
                        z: combinedVoice ? 6 : 0

                        TrackHeader {
                            visible: !layerTrack.combinedVoice
                            x: timelineFlick.contentX
                            width: root.trackLeft - 4
                            height: parent.height
                            z: 8
                            title: layerTrack.trackId === "overlays"
                                ? qsTr("Watermark")
                                : layerTrack.trackId === "titles" ? qsTr("Chữ")
                                : I18n.progressDetail(String(layerTrack.modelData.name || ""))
                            legacyReadOnly: layerTrack.trackId === "overlays" || layerTrack.trackId === "result"
                            kind: String(layerTrack.modelData.kind || "")
                            showKindIcon: root.groupedTracks
                            studioStyle: root.groupedTracks
                            kindIcon: layerTrack.trackId.startsWith("manual-video-") ? "video"
                                : layerTrack.trackId === "titles" ? "text"
                                : layerTrack.trackId === "overlays" ? "lock"
                                : layerTrack.trackId === "result" ? "video"
                                : kind === "music" || kind === "source_audio" ? "audio"
                                : kind === "ocr" ? "hide" : "image"
                            removableLayer: kind === "ocr" && layerTrack.trackId !== "ocr-source"
                            layerReorderable: root.layerReorderEnabled
                                && root.visualLayerRows.length > 1 && layerTrack.visualOrder >= 0
                            canRaiseLayer: layerTrack.visualOrder > 0
                            canLowerLayer: layerTrack.visualOrder >= 0
                                && layerTrack.visualOrder < root.visualLayerRows.length - 1
                            onLayerDragStarted: scene => {
                                root.layerPointer = scene;
                                root.draggedLayerId = layerTrack.trackId;
                            }
                            onLayerDragMoved: scene => { root.layerPointer = scene; }
                            onLayerDragFinished: scene => root.finishLayerDrag(scene, true)
                            onLayerDragCanceled: root.finishLayerDrag(null, false)
                            onLayerStepRequested: direction => root.stepLayer(layerTrack.trackId, direction)
                            onLayerDeleteRequested: root.layerDeleteRequested(layerTrack.trackId)
                            trackVisible: Boolean(layerTrack.modelData.visible)
                            canManageTrack: root.mediaCommandsEnabled && layerTrack.addedMediaLayer
                            locked: Boolean(layerTrack.modelData.locked)
                            onLockToggled: root.trackStateRequested(layerTrack.trackId, "locked", !locked)
                            onRenameRequested: root.trackRenameRequested(layerTrack.trackId, title)
                            muted: Boolean(layerTrack.modelData.muted)
                            selected: String(AppController.manualEditorDocumentModel.selectedTrackId || "")
                                === layerTrack.trackId
                            onSelectedRequested: root.trackSelected(layerTrack.trackId)
                            onVisibilityToggled: root.trackStateRequested(
                                layerTrack.trackId, "visible", !trackVisible)
                            onMuteToggled: root.trackStateRequested(
                                layerTrack.trackId, "muted", !muted)
                        }

                        Rectangle {
                            x: root.trackLeft
                            width: root.trackWidth
                            height: parent.height
                            color: layerTrack.combinedVoice ? "transparent" : Theme.input
                            border.width: layerTrack.combinedVoice || root.groupedTracks ? 0 : 1
                            border.color: Theme.divider
                            Rectangle {
                                visible: root.groupedTracks && !layerTrack.combinedVoice
                                anchors.bottom: parent.bottom
                                width: parent.width
                                height: 1
                                color: Theme.divider
                            }
                        }

                        Repeater {
                            visible: true
                            model: layerClipModel
                            delegate: Rectangle {
                                id: editorClip
                                required property int index
                                required property int entryIndex
                                readonly property var modelData: root.editorClips[entryIndex] || ({})
                                readonly property string clipId: String(modelData.clip_id || "")
                                readonly property bool selected: root.selectedClipIds.indexOf(clipId) >= 0
                                property int previewStartMs: Number(modelData.start_ms || 0)
                                property int previewDurationMs: Number(modelData.duration_ms || 0)
                                property int gestureStartMs: previewStartMs
                                property int gestureDurationMs: previewDurationMs
                                property real gesturePointerX: 0
                                property string dropTrack: layerTrack.trackId
                                property bool manipulating: false
                                x: root.trackLeft + previewStartMs / 1000 * root.pixelsPerSecond
                                y: layerTrack.combinedVoice ? 0 : 3
                                    + (manipulating && dropTrack && dropTrack !== layerTrack.trackId
                                        ? root.trackLayout.positions[dropTrack] - layerTrack.y : 0)
                                width: Math.max(8, previewDurationMs / 1000 * root.pixelsPerSecond)
                                height: layerTrack.combinedVoice ? 16 : layerTrack.height - 6
                                radius: Theme.radiusTiny
                                color: String(modelData.kind || "") === "voice"
                                    ? Theme.successMuted
                                    : String(modelData.kind || "") === "audio"
                                        ? Theme.interactiveMuted : Theme.warningMuted
                                border.width: selected ? 2 : 1
                                border.color: manipulating && !dropTrack ? Theme.danger : selected ? Theme.focus
                                    : String(modelData.kind || "") === "voice"
                                        ? Theme.success : Theme.interactiveOutline
                                opacity: Boolean(modelData.enabled) && Boolean(layerTrack.modelData.visible) ? 1 : 0.45

                                onModelDataChanged: {
                                    if (!manipulating) {
                                        previewStartMs = Number(modelData.start_ms || 0)
                                        previewDurationMs = Number(modelData.duration_ms || 0)
                                    }
                                }

                                Text {
                                    z: 1
                                    visible: !layerTrack.combinedVoice
                                    anchors.fill: parent
                                    anchors.leftMargin: Theme.space8
                                    anchors.rightMargin: Theme.space8
                                    text: layerTrack.trackId === "result"
                                        ? qsTr("Đoạn %1").arg(root.editorClips.filter(clip => String(clip.kind) === "result").findIndex(clip => String(clip.clip_id) === editorClip.clipId) + 1)
                                        : I18n.progressDetail(String(editorClip.modelData.name || ""))
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: TypeScale.metadata
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                }

                                Repeater {
                                    id: motionMarks
                                    readonly property var points: layerTrack.addedMediaLayer && editorClip.modelData.kind !== "audio"
                                        ? PositionKeyframes.times(editorClip.modelData) : []
                                    readonly property int activeTime: editorClip.selected
                                        ? PositionKeyframes.near(points, Math.round(root.position * 1000)
                                            - Number(editorClip.modelData.start_ms || 0)) : -1
                                    model: points
                                    delegate: TimelinePositionMark {
                                        id: motionMark
                                        required property int modelData
                                        readonly property int clipStartMs: Number(editorClip.modelData.start_ms || 0)
                                        property int draftLocalMs: modelData
                                        visible: editorClip.width >= 24
                                        timeMs: clipStartMs + modelData
                                        displayTimeMs: dragging ? clipStartMs + draftLocalMs : timeMs
                                        current: motionMarks.activeTime === modelData
                                        removable: root.positionPointsEditable && layerTrack.canEditClips
                                        owner: root.positionPointOwner
                                        moveEnabled: removable && !root.editingClip && !root.draggedLayerId
                                            && (!root.draggedPositionMark || root.draggedPositionMark === motionMark)
                                        x: Math.max(2, Math.min(editorClip.width - width - 2,
                                            (displayTimeMs - clipStartMs) / 1000 * root.pixelsPerSecond - width / 2))
                                        y: editorClip.height - height
                                        z: dragging ? 7 : current ? 6 : 5
                                        onDragOffsetChanged: pixels => {
                                            root.draggedPositionMark = motionMark;
                                            const proposed = modelData + Math.round(pixels * 1000
                                                / Math.max(0.001, root.pixelsPerSecond));
                                            draftLocalMs = PositionKeyframes.moveTarget(motionMarks.points,
                                                Number(editorClip.modelData.duration_ms || 0), modelData, proposed);
                                        }
                                        onDragFinished: commit => {
                                            const target = clipStartMs + draftLocalMs;
                                            root.draggedPositionMark = null;
                                            draftLocalMs = modelData;
                                            if (commit && target !== timeMs && root.positionPointsEditable
                                                    && root.hasPositionPoint(editorClip.clipId, timeMs)) {
                                                root.forceActiveFocus(Qt.OtherFocusReason);
                                                root.positionPointMoveRequested(editorClip.clipId, timeMs, target);
                                            }
                                        }
                                        onSeekRequested: {
                                            root.clipSelected(editorClip.clipId, false);
                                            const end = Number(editorClip.modelData.start_ms || 0)
                                                + Number(editorClip.modelData.duration_ms || 0);
                                            root.seekRequested(Math.min(timeMs, end - 1) / 1000);
                                        }
                                        onRemoveRequested: root.removePositionPoint(editorClip.clipId, timeMs)
                                        onOptionsRequested: {
                                            const at = motionMark.mapToItem(root, 0, 0);
                                            positionPointMenu.targetPoint = {id: editorClip.clipId, ms: timeMs};
                                            positionPointMenu.popup(root, at.x, at.y - positionPointMenu.implicitHeight);
                                        }
                                    }
                                }

                                Loader {
                                    active: root.mediaCommandsEnabled && editorClip.selected && layerTrack.canEditClips
                                        && layerTrack.addedMediaLayer && editorClip.width >= 58
                                        && !editorClip.modelData.muted && (editorClip.modelData.kind === "audio"
                                            || !!(editorClip.modelData.metadata || {}).has_audio)
                                    anchors.fill: parent
                                    z: 8
                                    sourceComponent: Item {
                                        Repeater {
                                            model: [true, false]
                                            delegate: TimelineAudioFadeHandle {
                                                required property bool modelData
                                                fadeIn: modelData
                                                lengthMs: Number(editorClip.modelData.duration_ms)
                                                pixelsPerSecond: root.pixelsPerSecond
                                                fadeMs: Number(editorClip.modelData[fadeIn ? "fade_in_ms" : "fade_out_ms"] || 0)
                                                onEditing: active => { root.editingClip = active; }
                                                onCommitted: timeMs => root.audioFadeRequested(editorClip.clipId, fadeIn, timeMs)
                                            }
                                        }
                                    }
                                }

                                Row {
                                    id: waveformRow
                                    readonly property var peaks: root.waveformModel && root.waveformRevision >= 0
                                        ? root.waveformModel.waveformPeaks(String(editorClip.modelData.asset_id || ""))
                                        : editorClip.modelData.waveform || []
                                    readonly property int barCount: Math.min(peaks.length,
                                        Math.max(1, Math.floor(width / 3)))
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    anchors.leftMargin: 3
                                    anchors.rightMargin: 3
                                    height: parent.height - 8
                                    spacing: 1
                                    visible: peaks.length > 0
                                    opacity: layerTrack.combinedVoice ? 0.8 : 0.42

                                    Repeater {
                                        model: waveformRow.barCount
                                        delegate: Rectangle {
                                            required property int index
                                            width: Math.max(1, (waveformRow.width
                                                - Math.max(0, waveformRow.barCount - 1)
                                                * waveformRow.spacing)
                                                / Math.max(1, waveformRow.barCount))
                                            height: Math.max(2, waveformRow.height * Number(
                                                waveformRow.peaks[Math.floor(index * waveformRow.peaks.length
                                                    / waveformRow.barCount)] || 0.08))
                                            y: (waveformRow.height - height) / 2
                                            radius: width > 2 ? 1 : 0
                                            color: layerTrack.combinedVoice ? Theme.success : Theme.text
                                        }
                                    }
                                }

                                MouseArea {
                                    id: editorMoveArea
                                    anchors.fill: parent
                                    anchors.leftMargin: 8
                                    anchors.rightMargin: 8
                                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                                    cursorShape: !layerTrack.canEditClips
                                        ? Qt.ForbiddenCursor : layerTrack.canMoveClips ? Qt.SizeAllCursor : Qt.PointingHandCursor
                                    preventStealing: true
                                    onPressed: function(mouse) {
                                        root.clipSelected(editorClip.clipId,
                                            (mouse.modifiers & Qt.ControlModifier) !== 0);
                                        if (mouse.button === Qt.RightButton) {
                                            if (layerTrack.addedMediaLayer && layerTrack.canEditClips
                                                    && root.mediaCommandsEnabled) {
                                                mediaClipMenu.clipId = editorClip.clipId;
                                                mediaClipMenu.popup();
                                                return;
                                            }
                                            if (layerTrack.trackId === "result") {
                                                if (resultClipMenuLoader.status === Loader.Ready)
                                                    resultClipMenuLoader.item.popup();
                                                return;
                                            }
                                            if (String(layerTrack.modelData.kind || "") === "ocr")
                                                if (ocrClipMenuLoader.status === Loader.Ready)
                                                    ocrClipMenuLoader.item.popup();
                                            return;
                                        }
                                        if (!layerTrack.canMoveClips)
                                            return;
                                        if ((mouse.modifiers & Qt.ControlModifier) !== 0)
                                            return;
                                        editorClip.dropTrack = layerTrack.trackId;
                                        editorClip.gestureStartMs = Number(editorClip.modelData.start_ms || 0);
                                        editorClip.gestureDurationMs = Number(editorClip.modelData.duration_ms || 0);
                                        editorClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                        editorClip.manipulating = true;
                                        root.editingClip = true;
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed || !editorClip.manipulating || !layerTrack.canMoveClips)
                                            return;
                                        const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                        const deltaMs = Math.round((point.x - editorClip.gesturePointerX)
                                            / root.pixelsPerSecond * 1000);
                                        const proposedMs = editorClip.gestureStartMs + deltaMs;
                                        const snappedMs = layerTrack.addedMediaLayer && root.mediaCommandsEnabled
                                            ? Math.round(root.snapAnyTime(proposedMs / 1000) * 1000) : proposedMs;
                                        editorClip.previewStartMs = Math.max(0, Math.min(
                                            Math.round((layerTrack.addedMediaLayer ? root.duration : root.timelineDuration) * 1000)
                                                - editorClip.gestureDurationMs,
                                            snappedMs));
                                        if (layerTrack.addedMediaLayer && root.mediaCommandsEnabled)
                                            editorClip.dropTrack = root.mediaRowForDrop(editorClip.modelData, point.y,
                                                editorClip.previewStartMs, editorClip.gestureDurationMs);
                                    }
                                    onReleased: {
                                        if (layerTrack.canMoveClips && editorClip.manipulating) {
                                            const ms = editorClip.previewStartMs;
                                            const row = editorClip.dropTrack;
                                            editorClip.manipulating = false;
                                            root.editingClip = false;
                                            if (row && (ms !== editorClip.gestureStartMs || row !== layerTrack.trackId))
                                                root.clipMoveCommitted(editorClip.clipId, ms, row);
                                            editorClip.previewStartMs = Number(editorClip.modelData.start_ms || 0);
                                        }
                                    }
                                    onCanceled: {
                                        editorClip.previewStartMs = Number(editorClip.modelData.start_ms || 0);
                                        editorClip.previewDurationMs = Number(editorClip.modelData.duration_ms || 0);
                                        editorClip.manipulating = false;
                                        root.editingClip = false;
                                    }
                                }

                                Loader {
                                    id: resultClipMenuLoader
                                    active: layerTrack.trackId === "result"
                                    sourceComponent: TopBarPopupMenu {
                                        menuContentWidth: 188
                                        AppMenuItem {
                                            text: qsTr("Chia tại vị trí phát")
                                            iconGlyph: IconCatalog.glyph("split")
                                            enabled: root.position * 1000 >= editorClip.previewStartMs + 80
                                                && root.position * 1000 <= editorClip.previewStartMs + editorClip.previewDurationMs - 80
                                            onTriggered: root.resultSplitRequested(editorClip.clipId, Math.round(root.position * 1000))
                                        }
                                        AppMenuItem {
                                            text: qsTr("Xóa đoạn")
                                            iconGlyph: IconCatalog.glyph("delete")
                                            onTriggered: root.resultDeleteRequested(editorClip.clipId)
                                        }
                                    }
                                }

                                Loader {
                                    id: ocrClipMenuLoader
                                    active: String(layerTrack.modelData.kind || "") === "ocr"
                                        && layerTrack.trackId !== "ocr-source"
                                    sourceComponent: TopBarPopupMenu {
                                        menuContentWidth: 188
                                        AppMenuItem {
                                            text: qsTr("Xóa lớp")
                                            iconGlyph: IconCatalog.glyph("delete")
                                            onTriggered: root.layerDeleteRequested(layerTrack.trackId)
                                        }
                                    }
                                }

                                Rectangle {
                                    anchors.left: parent.left
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 8
                                    height: parent.height
                                    color: layerTrack.canEditClips
                                        && (editorClip.selected || leftClipHandle.containsMouse)
                                        ? Theme.interactive : "transparent"
                                    MouseArea {
                                        id: leftClipHandle
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: !layerTrack.canEditClips
                                            ? Qt.ForbiddenCursor : Qt.SizeHorCursor
                                        preventStealing: true
                                        onPressed: function(mouse) {
                                            if (!layerTrack.canEditClips) return;
                                            editorClip.gestureStartMs = Number(editorClip.modelData.start_ms || 0);
                                            editorClip.gestureDurationMs = Number(editorClip.modelData.duration_ms || 0);
                                            editorClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                            editorClip.manipulating = true;
                                            root.editingClip = true;
                                        }
                                        onPositionChanged: function(mouse) {
                                            if (!pressed || !layerTrack.canEditClips) return;
                                            const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                            const deltaMs = Math.round((point.x - editorClip.gesturePointerX)
                                                / root.pixelsPerSecond * 1000);
                                            const lower = layerTrack.addedMediaLayer && editorClip.modelData.kind !== "image"
                                                ? Math.max(0, editorClip.gestureStartMs - Number(editorClip.modelData.source_in_ms || 0)) : 0;
                                            const nextStart = Math.max(lower, Math.min(
                                                editorClip.gestureStartMs + editorClip.gestureDurationMs - 80,
                                                editorClip.gestureStartMs + deltaMs));
                                            editorClip.previewStartMs = nextStart;
                                            editorClip.previewDurationMs = editorClip.gestureDurationMs
                                                - (nextStart - editorClip.gestureStartMs);
                                        }
                                        onReleased: {
                                            if (layerTrack.canEditClips)
                                                root.clipTrimCommitted(editorClip.clipId, "left", editorClip.previewStartMs);
                                            editorClip.manipulating = false;
                                            root.editingClip = false;
                                        }
                                    }
                                }

                                Rectangle {
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 8
                                    height: parent.height
                                    color: layerTrack.canEditClips
                                        && (editorClip.selected || rightClipHandle.containsMouse)
                                        ? Theme.interactive : "transparent"
                                    MouseArea {
                                        id: rightClipHandle
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: !layerTrack.canEditClips
                                            ? Qt.ForbiddenCursor : Qt.SizeHorCursor
                                        preventStealing: true
                                        onPressed: function(mouse) {
                                            if (!layerTrack.canEditClips) return;
                                            editorClip.gestureStartMs = Number(editorClip.modelData.start_ms || 0);
                                            editorClip.gestureDurationMs = Number(editorClip.modelData.duration_ms || 0);
                                            editorClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                            editorClip.manipulating = true;
                                            root.editingClip = true;
                                        }
                                        onPositionChanged: function(mouse) {
                                            if (!pressed || !layerTrack.canEditClips) return;
                                            const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                            const deltaMs = Math.round((point.x - editorClip.gesturePointerX)
                                                / root.pixelsPerSecond * 1000);
                                            const proposed = editorClip.gestureDurationMs + deltaMs;
                                            const assetLimit = Number((editorClip.modelData.metadata || {}).asset_duration_ms || 0);
                                            const mediaLimit = assetLimit > 0
                                                ? assetLimit - Number(editorClip.modelData.source_in_ms || 0) : proposed;
                                            editorClip.previewDurationMs = Math.max(80, layerTrack.addedMediaLayer
                                                ? Math.min(proposed, mediaLimit, Math.round(root.duration * 1000) - editorClip.gestureStartMs)
                                                : proposed);
                                        }
                                        onReleased: {
                                            if (layerTrack.canEditClips)
                                                root.clipTrimCommitted(editorClip.clipId, "right",
                                                    editorClip.previewStartMs + editorClip.previewDurationMs);
                                            editorClip.manipulating = false;
                                            root.editingClip = false;
                                        }
                                    }
                                }

                            }
                        }
                    }
                }

                Rectangle {
                    id: videoTrack
                    x: root.trackLeft
                    y: root.sourceRowY
                    visible: root.sourceRowVisible
                    width: (root.sourcePictureEnd || root.duration) * root.pixelsPerSecond
                    height: 40
                    color: Theme.video
                    border.width: 1
                    border.color: Theme.divider
                    clip: true

                    Rectangle {
                        objectName: "mainTrackInsertionGuide"
                        visible: root.mainTrackDrop !== null
                        x: Math.min(videoTrack.width - width, (root.mainTrackDrop?.timeMs ?? 0) / 1000 * root.pixelsPerSecond)
                        width: 3
                        height: videoTrack.height
                        color: Theme.focus
                        z: 8
                    }

                    Row {
                        anchors.fill: parent

                        Repeater {
                            model: root.mainTrackRows.length ? 0 : Math.max(1, Math.min(80, Math.ceil(videoTrack.width / 150)))

                            delegate: Image {
                                id: thumbnailTile
                                required property int index
                                readonly property int tileCount: Math.max(1, Math.min(80, Math.ceil(videoTrack.width / 150)))
                                width: videoTrack.width / tileCount
                                height: videoTrack.height
                                source: root.thumbnailSource
                                sourceSize.width: 240
                                sourceSize.height: 96
                                fillMode: Image.PreserveAspectCrop
                                asynchronous: true
                                opacity: status === Image.Ready ? 0.72 : 0
                            }
                        }
                    }

                    Repeater {
                        model: visibleSourceClipModel
                        delegate: Rectangle {
                            id: sourceClip
                            required property int entryIndex
                            readonly property var modelData: root.editorClips[entryIndex] || ({})
                            readonly property string clipId: String(modelData.clip_id || "")
                            objectName: "timelineSourceClip-" + clipId
                            readonly property bool mainSource: Boolean(modelData.main_source)
                            readonly property string clipLabel: qsTr("%1 · %2").arg(String(modelData.name || ""))
                                .arg(EditorTimecode.label(previewDurationMs))
                            readonly property bool active: mainSource ? root.selectedMainClip === clipId
                                : root.selectedClipIds.indexOf(clipId) >= 0
                            readonly property bool canTrim: mainSource ? root.mainTrackEditable : root.sourceTrimEnabled
                            property int previewStartMs: Number(modelData.start_ms || 0)
                            property int previewDurationMs: Number(modelData.duration_ms || 0)
                            property int gestureStartMs: previewStartMs
                            property int gestureDurationMs: previewDurationMs
                            property real gesturePointerX: 0
                            property real gestureScale: 1
                            property bool moving: false
                            property bool trimming: false
                            x: previewStartMs / 1000 * root.pixelsPerSecond
                            width: Math.max(8, previewDurationMs / 1000 * root.pixelsPerSecond)
                            height: videoTrack.height
                            color: mainSource ? Theme.interactiveMuted : "transparent"
                            radius: mainSource ? Theme.radiusTiny : 0
                            border.width: active || activeFocus ? 2 : 1
                            border.color: active || activeFocus
                                ? Theme.focus : Theme.divider
                            z: moving || trimming ? 5 : 0
                            Accessible.role: Accessible.Button
                            Accessible.name: mainSource ? clipLabel : ""
                            Accessible.ignored: !mainSource
                            Accessible.selected: active
                            Accessible.onPressAction: if (mainSource) root.mainClipSelected(clipId)
                            activeFocusOnTab: mainSource
                            Keys.onReturnPressed: if (mainSource) root.mainClipSelected(clipId)
                            Keys.onPressed: event => {
                                if (sourceClip.mainSource && (event.key === Qt.Key_Menu
                                        || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)))) {
                                    mainClipMenu.clipId = sourceClip.clipId;
                                    mainClipMenu.popup(sourceClip, 0, sourceClip.height);
                                    event.accepted = true;
                                }
                            }

                            function cancelMove() {
                                moving = false;
                                root.editingClip = false;
                                root.mainTrackDrop = null;
                                root.mainTrackDrag = null;
                                previewStartMs = Number(modelData.start_ms || 0);
                                previewDurationMs = Number(modelData.duration_ms || 0);
                            }

                            Text {
                                anchors.fill: parent
                                anchors.margins: 9
                                visible: sourceClip.mainSource && width > 20
                                text: width >= 170 ? sourceClip.clipLabel
                                    : String(sourceClip.modelData.name || "")
                                textFormat: Text.PlainText
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.metadata
                                elide: Text.ElideRight
                                verticalAlignment: Text.AlignVCenter
                            }

                            onModelDataChanged: {
                                if (!trimming && !moving) {
                                    previewStartMs = Number(modelData.start_ms || 0)
                                    previewDurationMs = Number(modelData.duration_ms || 0)
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                anchors.rightMargin: 8
                                id: sourceMoveArea
                                acceptedButtons: sourceClip.mainSource ? Qt.LeftButton | Qt.RightButton : Qt.LeftButton
                                cursorShape: pressed && sourceClip.canTrim ? Qt.ClosedHandCursor
                                    : sourceClip.canTrim ? Qt.OpenHandCursor : Qt.PointingHandCursor
                                preventStealing: true
                                hoverEnabled: sourceClip.mainSource
                                ToolTip.visible: containsMouse && !pressed && sourceClip.mainSource && !mainClipMenu.visible
                                ToolTip.text: sourceClip.clipLabel
                                ToolTip.delay: 500
                                onPressed: function(mouse) {
                                    if (sourceClip.mainSource) {
                                        root.mainClipSelected(sourceClip.clipId);
                                        if (mouse.button === Qt.RightButton) {
                                            mainClipMenu.clipId = sourceClip.clipId;
                                            mainClipMenu.popup();
                                            return;
                                        }
                                    } else {
                                        root.clipSelected(sourceClip.clipId,
                                            (mouse.modifiers & Qt.ControlModifier) !== 0);
                                    }
                                    if (!sourceClip.canTrim)
                                        return;
                                    sourceClip.gestureStartMs = Number(sourceClip.modelData.start_ms || 0);
                                    sourceClip.gestureDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    sourceClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                    sourceClip.gestureScale = root.pixelsPerSecond;
                                    sourceClip.moving = true;
                                    root.editingClip = true;
                                    if (sourceClip.mainSource)
                                        root.mainTrackDrag = sourceClip;
                                }
                                onDoubleClicked: mouse => {
                                    if (mouse.button === Qt.LeftButton && sourceClip.mainSource)
                                        root.seekRequested(Number(sourceClip.modelData.start_ms || 0) / 1000);
                                }
                                onPositionChanged: function(mouse) {
                                    if (!pressed || !sourceClip.moving || !sourceClip.canTrim) return;
                                    const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                    const delta = (point.x - sourceClip.gesturePointerX) / sourceClip.gestureScale;
                                    if (sourceClip.mainSource) {
                                        root.mainTrackDrop = Math.abs(point.x - sourceClip.gesturePointerX) > 5
                                            ? root.mainInsertion(sourceClip.clipId, (point.x - root.trackLeft)
                                                / root.pixelsPerSecond * 1000) : null;
                                        return;
                                    }
                                    sourceClip.previewStartMs = Math.round(Math.max(0,
                                        root.snapAnyTime(sourceClip.gestureStartMs / 1000 + delta)) * 1000);
                                }
                                onReleased: {
                                    if (sourceClip.mainSource) {
                                        if (!sourceClip.moving)
                                            return;
                                        const target = root.mainTrackDrop;
                                        sourceClip.cancelMove();
                                        if (target)
                                            root.mainClipCommand("move", sourceClip.clipId, target.index);
                                        return;
                                    }
                                    if (!root.sourceTrimEnabled) {
                                        root.seekRequested(Number(sourceClip.modelData.start_ms || 0) / 1000);
                                        return;
                                    }
                                    if (sourceClip.previewStartMs !== sourceClip.gestureStartMs)
                                        root.clipMoveCommitted(sourceClip.clipId, sourceClip.previewStartMs, "source-video");
                                    else
                                        root.seekRequested(sourceClip.gestureStartMs / 1000);
                                    sourceClip.moving = false;
                                    root.editingClip = false;
                                    sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                    sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                }
                                onCanceled: sourceClip.cancelMove()
                            }

                            Rectangle {
                                anchors.left: parent.left
                                visible: sourceClip.mainSource ? sourceClip.canTrim && sourceClip.width >= 24 : root.sourceTrimEnabled
                                width: 8
                                height: parent.height
                                color: sourceClip.active
                                    || sourceLeftHandle.containsMouse ? Theme.interactive : "transparent"
                                MouseArea {
                                    id: sourceLeftHandle
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.SizeHorCursor
                                    preventStealing: true
                                    onPressed: function(mouse) {
                                        sourceClip.gestureStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.gestureDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                        sourceClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                        sourceClip.gestureScale = root.pixelsPerSecond;
                                        sourceClip.trimming = true;
                                        root.editingClip = true;
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed) return;
                                        const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                        const deltaMs = Math.round((point.x - sourceClip.gesturePointerX)
                                            / sourceClip.gestureScale * 1000);
                                        const earliest = Math.max(0, sourceClip.gestureStartMs
                                            - Number(sourceClip.modelData.source_in_ms || 0));
                                        const snapped = Math.round(root.snapAnyTime(
                                            (sourceClip.gestureStartMs + deltaMs) / 1000) * 1000);
                                        const nextStart = Math.max(earliest,
                                            Math.min(sourceClip.gestureStartMs
                                                + sourceClip.gestureDurationMs - 80,
                                                snapped));
                                        sourceClip.previewStartMs = nextStart;
                                        sourceClip.previewDurationMs = sourceClip.gestureDurationMs
                                            - (nextStart - sourceClip.gestureStartMs);
                                    }
                                    onReleased: {
                                        if (sourceClip.mainSource) {
                                            if (sourceClip.previewStartMs !== sourceClip.gestureStartMs)
                                                root.mainClipCommand("trim_left", sourceClip.clipId, sourceClip.previewStartMs);
                                        } else {
                                            root.clipTrimCommitted(sourceClip.clipId, "left", sourceClip.previewStartMs);
                                        }
                                        sourceClip.trimming = false;
                                        root.editingClip = false;
                                        sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    }
                                    onCanceled: {
                                        sourceClip.trimming = false;
                                        root.editingClip = false;
                                        sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    }
                                }
                            }

                            Rectangle {
                                anchors.right: parent.right
                                visible: sourceClip.mainSource ? sourceClip.canTrim && sourceClip.width >= 24 : root.sourceTrimEnabled
                                width: 8
                                height: parent.height
                                color: sourceClip.active
                                    || sourceRightHandle.containsMouse ? Theme.interactive : "transparent"
                                MouseArea {
                                    id: sourceRightHandle
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.SizeHorCursor
                                    preventStealing: true
                                    onPressed: function(mouse) {
                                        sourceClip.gestureStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.gestureDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                        sourceClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                        sourceClip.gestureScale = root.pixelsPerSecond;
                                        sourceClip.trimming = true;
                                        root.editingClip = true;
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed) return;
                                        const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                        const deltaMs = Math.round((point.x - sourceClip.gesturePointerX)
                                            / sourceClip.gestureScale * 1000);
                                        const assetDuration = Number(sourceClip.modelData.asset_duration_ms || 0);
                                        const maximum = assetDuration > 0 ? Math.max(80,
                                            assetDuration - Number(sourceClip.modelData.source_in_ms || 0)) : sourceClip.gestureDurationMs;
                                        const end = Math.round(root.snapAnyTime((sourceClip.gestureStartMs
                                            + sourceClip.gestureDurationMs + deltaMs) / 1000) * 1000);
                                        sourceClip.previewDurationMs = Math.min(maximum,
                                            Math.max(80, end - sourceClip.gestureStartMs));
                                    }
                                    onReleased: {
                                        if (sourceClip.mainSource) {
                                            if (sourceClip.previewDurationMs !== sourceClip.gestureDurationMs)
                                                root.mainClipCommand("trim_right", sourceClip.clipId,
                                                    sourceClip.previewStartMs + sourceClip.previewDurationMs);
                                        } else {
                                            root.clipTrimCommitted(sourceClip.clipId, "right",
                                                sourceClip.previewStartMs + sourceClip.previewDurationMs);
                                        }
                                        sourceClip.trimming = false;
                                        root.editingClip = false;
                                        sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    }
                                    onCanceled: {
                                        sourceClip.trimming = false;
                                        root.editingClip = false;
                                        sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    }
                                }
                            }
                        }
                    }
                }

                TrackHeader {
                    id: subtitleTrackHeader
                    objectName: "timelineDialogueHeader"
                    x: timelineFlick.contentX
                    y: root.dialogueRowY
                    visible: root.dialogueRowVisible
                    width: root.trackLeft - 4
                    height: 50
                    z: 8
                    readonly property var track: root.trackById("subtitles")
                    title: qsTr("Phụ đề · Giọng đọc")
                    kind: "subtitle"
                    showKindIcon: root.groupedTracks
                    studioStyle: root.groupedTracks
                    secondaryAudioTrack: true
                    secondaryMuted: Boolean(root.trackById("voice").muted)
                    trackVisible: Boolean(track.visible)
                    selected: ["subtitles", "voice"].indexOf(
                        String(AppController.manualEditorDocumentModel.selectedTrackId || "")) >= 0
                    onSelectedRequested: root.trackSelected("subtitles")
                    onVisibilityToggled: root.trackStateRequested("subtitles", "visible", !trackVisible)
                    onSecondaryMuteToggled: root.trackStateRequested("voice", "muted", !secondaryMuted)
                }

                Rectangle {
                    x: root.trackLeft
                    y: root.dialogueRowY
                    visible: root.dialogueRowVisible
                    width: root.trackWidth
                    height: 50
                    color: Theme.surface
                    border.width: 1
                    border.color: Theme.divider
                }

                Repeater {
                    id: clipRepeater
                    model: root.dialogueRowVisible ? visibleSegmentModel : null

                    delegate: Rectangle {
                        id: clip
                        objectName: "subtitleTimelineClip-" + sourceIndex
                        required property int entryIndex
                        readonly property var modelData: root.segments[entryIndex] || ({})
                        readonly property int sourceIndex: entryIndex

                        property real previewStart: Number(modelData.start || 0)
                        property real previewEnd: Number(modelData.end || 0)
                        property real gestureStart: previewStart
                        property real gestureEnd: previewEnd
                        property real pointerStartX: 0
                        property bool editingTiming: false

                        x: root.trackLeft + previewStart * root.pixelsPerSecond
                        y: root.dialogueRowY + 4
                        width: Math.max(8, (previewEnd - previewStart) * root.pixelsPerSecond)
                        height: 24
                        visible: previewEnd >= Math.max(
                            0,
                            (timelineFlick.contentX - root.trackLeft)
                                / Math.max(0.001, root.pixelsPerSecond) - 2
                        ) && previewStart <= Math.min(
                            root.timelineDuration,
                            (timelineFlick.contentX + timelineFlick.width - root.trackLeft)
                                / Math.max(0.001, root.pixelsPerSecond) + 2
                        )
                        radius: Theme.radiusTiny
                        color: Theme.interactiveMuted
                        border.width: sourceIndex === root.selectedIndex ? 2 : 1
                        border.color: sourceIndex === root.selectedIndex ? Theme.focus : Theme.interactiveOutline
                        z: editingTiming || sourceIndex === root.selectedIndex ? 3 : 2
                        activeFocusOnTab: true
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("Đoạn phụ đề") + " " + String(sourceIndex + 1)

                        onModelDataChanged: {
                            if (!editingTiming) {
                                previewStart = Number(modelData.start || 0);
                                previewEnd = Number(modelData.end || 0);
                            }
                        }

                        Keys.onReturnPressed: root.segmentSelected(sourceIndex)

                        function pointerInCanvas(area, mouse) {
                            return area.mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                        }

                        function beginTiming(area, mouse) {
                            // Press selects the clip. Editing timing and editing
                            // text are separate actions; neither opens a dialog.
                            root.segmentFocused(sourceIndex);
                            gestureStart = Number(modelData.start || 0);
                            gestureEnd = Number(modelData.end || 0);
                            previewStart = gestureStart;
                            previewEnd = gestureEnd;
                            pointerStartX = pointerInCanvas(area, mouse);
                            editingTiming = true;
                            root.editingClip = true;
                        }

                        function cancelTiming() {
                            previewStart = Number(modelData.start || 0);
                            previewEnd = Number(modelData.end || 0);
                            editingTiming = false;
                            root.editingClip = false;
                        }

                        function resolveCommit(accepted) {
                            if (!accepted) {
                                previewStart = Number(modelData.start || 0);
                                previewEnd = Number(modelData.end || 0);
                            }
                            editingTiming = false;
                            root.editingClip = false;
                        }

                        function commitTiming() {
                            editingTiming = false;
                            root.editingClip = false;
                            const oldStart = Number(modelData.start || 0);
                            const oldEnd = Number(modelData.end || 0);
                            const timingChanged = Math.abs(previewStart - oldStart) > 0.0005
                                || Math.abs(previewEnd - oldEnd) > 0.0005;
                            if (timingChanged)
                                root.timingCommitted(sourceIndex, previewStart, previewEnd);
                            else
                                root.segmentSelected(sourceIndex);
                        }

                        Connections {
                            target: root

                            function onTimingCommitResolution(resolvedIndex, accepted) {
                                if (resolvedIndex === clip.sourceIndex)
                                    clip.resolveCommit(accepted);
                            }
                        }

                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: 3
                            radius: Theme.radiusTiny
                            color: "transparent"

                            Text {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                anchors.topMargin: 3
                                anchors.bottomMargin: 3
                                text: String(clip.modelData.text || "")
                                color: Theme.text
                                font.pixelSize: Theme.caption
                                wrapMode: Text.NoWrap
                                elide: Text.ElideRight
                                maximumLineCount: 1
                                visible: clip.width >= 34
                            }
                        }

                        MouseArea {
                            id: moveArea
                            anchors.fill: parent
                            anchors.leftMargin: 9
                            anchors.rightMargin: 9
                            acceptedButtons: Qt.LeftButton
                            cursorShape: Qt.SizeAllCursor
                            preventStealing: true

                            onPressed: function (mouse) {
                                clip.beginTiming(moveArea, mouse);
                            }
                            onPositionChanged: function (mouse) {
                                if (!pressed)
                                    return;
                                const delta = (clip.pointerInCanvas(moveArea, mouse) - clip.pointerStartX) / root.pixelsPerSecond;
                                const duration = clip.gestureEnd - clip.gestureStart;
                                const lower = 0;
                                const upper = Math.max(0, root.timelineDuration - duration);
                                let nextStart = root.clamp(clip.gestureStart + delta, lower, upper);
                                const startSnapped = root.snapTime(nextStart, clip.sourceIndex, true, false);
                                const endSnapped = root.snapTime(nextStart + duration, clip.sourceIndex, false, true);
                                if (Math.abs(startSnapped - nextStart) <= root.snapDistanceSeconds)
                                    nextStart = startSnapped;
                                else if (Math.abs(endSnapped - (nextStart + duration)) <= root.snapDistanceSeconds)
                                    nextStart = endSnapped - duration;
                                clip.previewStart = root.clamp(nextStart, lower, upper);
                                clip.previewEnd = clip.previewStart + duration;
                            }
                            onReleased: clip.commitTiming()
                            onCanceled: clip.cancelTiming()
                            onDoubleClicked: root.seekRequested(clip.previewStart)
                        }

                        Rectangle {
                            id: leftHandle
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: 9
                            radius: Theme.radiusTiny
                            color: clip.sourceIndex === root.selectedIndex || leftResize.containsMouse ? Theme.interactive : Theme.interactiveOutline

                            MouseArea {
                                id: leftResize
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.SizeHorCursor
                                preventStealing: true
                                onPressed: function (mouse) {
                                    clip.beginTiming(leftResize, mouse);
                                }
                                onPositionChanged: function (mouse) {
                                    if (!pressed)
                                        return;
                                    const delta = (clip.pointerInCanvas(leftResize, mouse) - clip.pointerStartX) / root.pixelsPerSecond;
                                    const lower = root.previousEnd(clip.sourceIndex);
                                    const upper = clip.gestureEnd - root.minimumSegmentDuration;
                                    const proposed = root.clamp(clip.gestureStart + delta, lower, upper);
                                    clip.previewStart = root.clamp(root.snapTime(proposed, clip.sourceIndex, true, false), lower, upper);
                                }
                                onReleased: clip.commitTiming()
                                onCanceled: clip.cancelTiming()
                            }
                        }

                        Rectangle {
                            id: rightHandle
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: 9
                            radius: Theme.radiusTiny
                            color: clip.sourceIndex === root.selectedIndex || rightResize.containsMouse ? Theme.interactive : Theme.interactiveOutline

                            MouseArea {
                                id: rightResize
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.SizeHorCursor
                                preventStealing: true
                                onPressed: function (mouse) {
                                    clip.beginTiming(rightResize, mouse);
                                }
                                onPositionChanged: function (mouse) {
                                    if (!pressed)
                                        return;
                                    const delta = (clip.pointerInCanvas(rightResize, mouse) - clip.pointerStartX) / root.pixelsPerSecond;
                                    const lower = clip.gestureStart + root.minimumSegmentDuration;
                                    const upper = root.nextStart(clip.sourceIndex);
                                    const proposed = root.clamp(clip.gestureEnd + delta, lower, upper);
                                    clip.previewEnd = root.clamp(root.snapTime(proposed, clip.sourceIndex, false, true), lower, upper);
                                }
                                onReleased: clip.commitTiming()
                                onCanceled: clip.cancelTiming()
                            }
                        }
                    }
                }

                Rectangle {
                    id: playhead
                    x: root.trackLeft + root.position * root.pixelsPerSecond
                    y: 20
                    width: 2
                    height: root.trackCanvasHeight - 20
                    color: Theme.danger
                    z: 7

                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 0
                        width: 10
                        height: 10
                        radius: 5
                        color: Theme.danger
                    }

                    MouseArea {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: -4
                        width: 24
                        height: parent.height + 8
                        cursorShape: Qt.SizeHorCursor
                        preventStealing: true
                        property real lastTarget: 0
                        onPressed: function(mouse) {
                            root.editingClip = true;
                            const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                            lastTarget = root.clamp((point.x - root.trackLeft) / root.pixelsPerSecond, 0, root.duration);
                            root.scrubStarted(lastTarget);
                            if (!root.managedScrubbing) root.seekRequested(lastTarget);
                        }
                        onPositionChanged: function (mouse) {
                            if (!pressed)
                                return;
                            const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                            lastTarget = root.clamp((point.x - root.trackLeft) / root.pixelsPerSecond, 0, root.duration);
                            root.scrubMoved(lastTarget);
                            if (!root.managedScrubbing) root.seekRequested(lastTarget);
                        }
                        onReleased: { root.editingClip = false; root.scrubFinished(lastTarget); }
                        onCanceled: { root.editingClip = false; root.scrubFinished(lastTarget); }
                    }
                }
            }

            ScrollBar.horizontal: ScrollBar {
                policy: root.zoomFactor > 1.001 ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
            }
            ScrollBar.vertical: ScrollBar {
                policy: timelineFlick.contentHeight > timelineFlick.height
                    ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
                active: (root.groupedTracks && size < 1) || timelineFlick.movingVertically || pressed
            }
        }
    }

    RowLayout {
        id: zoomButtons
        parent: root.showTimelineToolbar ? toolbarZoomHost : rulerZoomHost
        anchors.left: parent.left
        anchors.leftMargin: root.showTimelineToolbar ? 0 : Theme.space8
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.space4
        StudioIconButton {
            objectName: "timelineZoomOutButton"
            controlSize: 28
            iconName: "zoomOut"
            toolTipText: qsTr("Thu nhỏ timeline")
            showToolTip: true
            enabled: !root.timelineGestureActive && root.zoomFactor > 1
            onClicked: root.zoomTimeline(1 / 1.5)
        }
        StudioButton {
            id: zoomFitButton
            objectName: "timelineZoomFitButton"
            visible: root.showTimelineToolbar
            text: qsTr("%1%").arg(Math.round(root.zoomFactor * 100))
            implicitWidth: Math.max(57, zoomMetrics.width + leftPadding + rightPadding)
            leftPadding: 4
            rightPadding: 4
            variant: "ghost"
            flat: true
            enabled: !root.timelineGestureActive && root.zoomFactor > 1.001
            toolTipText: qsTr("Thu về vừa timeline")
            Accessible.name: qsTr("Mức zoom %1 · Thu về vừa timeline").arg(text)
            showToolTip: true
            onClicked: root.zoomAt(timelineFlick.width / 2, 1)
            TextMetrics {
                id: zoomMetrics
                font: zoomFitButton.font
                text: "8888%"
            }
        }
        StudioIconButton {
            objectName: "timelineZoomInButton"
            controlSize: 28
            iconName: "zoomIn"
            toolTipText: qsTr("Phóng to timeline")
            showToolTip: true
            enabled: !root.timelineGestureActive && root.zoomFactor < 24
            onClicked: root.zoomTimeline(1.5)
        }
    }
}
