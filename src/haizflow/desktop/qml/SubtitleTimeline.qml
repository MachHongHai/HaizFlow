pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQml.Models
import "."
import "TimelineViewport.js" as TimelineViewport
import "TimelineTrackLayout.js" as TrackLayout
import "PositionKeyframes.js" as PositionKeyframes
import "OcrLayerLabels.js" as OcrLabels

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
    property bool voiceControlsEnabled: mediaCommandsEnabled
    property bool quickActions: false
    property bool quickVoiceAvailable: false
    property bool quickVoiceAllowed: false
    property bool quickVoicePublished: false
    property var mediaStateForClip: null
    property bool sourceAudioEditable: false
    property Item draggedPositionMark: null
    readonly property bool timelineGestureActive: editingClip || draggedPositionMark !== null || draggedLayerId !== ""
    property bool groupedTracks: false
    property var foldedGroups: ({mask: true})
    property string draggedLayerId: ""
    property point layerPointer: Qt.point(0, 0)
    readonly property point layerViewportPoint: timelineFlick.mapFromItem(null, layerPointer.x, layerPointer.y)
    readonly property var visualLayerRows: layerRows(track => stackedVisualLayer(track.track_id))
    readonly property var maskLayerRows: layerRows(track => track.kind === "ocr")
    readonly property var audioLayerRows: layerRows(track => stackedAudioLayer(track.track_id))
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
    property var selectedClipIds: []
    readonly property bool dialogueLocked: Boolean(trackById("subtitles").locked || trackById("voice").locked)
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
    signal clipDeleteRequested(string clipId)
    signal clipRelinkRequested(string clipId)
    signal trackRenameRequested(string id, string name)
    signal audioFadeRequested(string clipId, bool fadeIn, int timeMs)
    signal sourceAudioDetachRequested(string id)
    signal resultSplitRequested(string clipId, int timeMs)
    signal resultDeleteRequested(string clipId)
    signal trackVolumeRequested(string trackId, Item anchor)
    signal trackVolumeHovered(string trackId, Item anchor)
    signal clipVolumeRequested(string clipId, Item anchor)
    signal clipMuteRequested(string clipId, bool muted)
    signal clipPropertiesRequested(string clipId)
    signal clipPointRequested(string clipId, bool remove)
    signal subtitleActionRequested(string action, string segmentId)

    readonly property real trackLeft: groupedTracks || quickActions ? clamp(Math.round(width * 0.22), 156, 212) : 140
    readonly property int rulerHeight: 28
    readonly property int layerRowHeight: quickActions ? 36 : 32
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
            if (trackId === "source-video")
                return false;
            if (trackId === "overlays")
                return editorClips.some(function(clip) {
                    return String(clip.clip_id || "") === "watermark-1";
                });
            if (TimelineViewport.isTitleTrack(trackId))
                return Boolean(clipsByTrack[trackId] && clipsByTrack[trackId].length);
            return true;
        });
        // Topmost independent layer is drawn in front; keep other rows in place.
        const visualRows = rows.filter(track => stackedVisualLayer(track.track_id));
        return rows.map(track => stackedVisualLayer(track.track_id) ? visualRows.pop() : track);
    }
    readonly property var trackLayout: TrackLayout.project(extraTracks, groupedTracks, foldedGroups, quickActions)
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
    Keys.onEscapePressed: event => {
        event.accepted = !!root.draggedLayerId;
        if (event.accepted)
            root.finishLayerDrag(null, false);
    }
    onPositionPointOwnerChanged: {
        draggedLayerId = "";
        positionPointMenu.targetPoint = null;
        positionPointMenu.close();
        noteMenu.close();
        mediaClipMenu.close();
        cueMenu.close();
        legacySourceMenu.close();
    }

    TopBarPopupMenu {
        id: legacySourceMenu
        property string clipId: ""
        menuContentWidth: 178
        AppMenuItem {
            objectName: "detachSourceAudio"
            text: qsTr("Tách âm thanh")
            iconGlyph: IconCatalog.glyph("audio")
            enabled: root.sourceAudioEditable
            onTriggered: root.sourceAudioDetachRequested(legacySourceMenu.clipId)
        }
    }
    onPositionPointsEditableChanged: if (!positionPointsEditable) positionPointMenu.close()

    function hasPositionPoint(clipId, timeMs) {
        const clip = editorClips[clipIndicesById[clipId]];
        return !!clip && (stackedVisualLayer(clip.track_id) || PositionKeyframes.automationKind(clip))
            && !extraTracks.some(track => track.track_id === clip.track_id && track.locked)
            && PositionKeyframes.times(clip).includes(timeMs - Number(clip.start_ms || 0));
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
        property Item opener: null
        property bool missing: false
        readonly property var targetClip: root.editorClips[root.clipIndicesById[clipId]] || ({})
        readonly property var track: root.trackById(String(targetClip.track_id || ""))
        readonly property bool editable: root.mediaCommandsEnabled && !track.locked && !!targetClip.clip_id
        readonly property bool hasSound: root.hasClipSound(targetClip)
        readonly property bool visual: root.stackedVisualLayer(String(targetClip.track_id || ""))
        readonly property string automationKind: PositionKeyframes.automationKind(targetClip)
        readonly property int localMs: Math.round(root.position * 1000) - Number(targetClip.start_ms || 0)
        readonly property var points: visible && (visual || automationKind) ? PositionKeyframes.times(targetClip) : []
        readonly property int point: PositionKeyframes.near(points, localMs)
        menuContentWidth: 202

        function openFor(id, anchor) {
            clipId = id;
            opener = anchor;
            missing = root.mediaStateForClip && root.mediaStateForClip(id) === "missing";
            anchor.forceActiveFocus(Qt.MouseFocusReason);
            popup(anchor, 0, anchor.height);
        }

        onClosed: {
            clipId = "";
            opener = null;
            missing = false;
        }
        onTargetClipChanged: if (visible && !targetClip.clip_id) close()

        AppMenuItem {
            objectName: "timelineClipPropertiesAction"
            text: qsTr("Thuộc tính lớp")
            iconGlyph: IconCatalog.glyph("edit")
            collapsed: !root.quickActions || !(mediaClipMenu.visual || mediaClipMenu.automationKind === "mask"
                || mediaClipMenu.hasSound)
            onTriggered: root.clipPropertiesRequested(mediaClipMenu.clipId)
        }
        AppMenuItem {
            objectName: "timelineClipVolumeAction"
            text: qsTr("Âm lượng đoạn…")
            iconGlyph: IconCatalog.glyph("volume")
            collapsed: !root.quickActions || !mediaClipMenu.hasSound
            enabled: mediaClipMenu.editable && !mediaClipMenu.missing
            onTriggered: root.clipVolumeRequested(mediaClipMenu.clipId, mediaClipMenu.opener)
        }
        AppMenuItem {
            objectName: "timelineClipMuteAction"
            text: mediaClipMenu.targetClip.muted ? qsTr("Bật tiếng đoạn") : qsTr("Tắt tiếng đoạn")
            iconGlyph: IconCatalog.glyph(mediaClipMenu.targetClip.muted ? "volume" : "muted")
            collapsed: !root.quickActions || !mediaClipMenu.hasSound
            enabled: mediaClipMenu.editable && !mediaClipMenu.missing
            onTriggered: root.clipMuteRequested(mediaClipMenu.clipId, !mediaClipMenu.targetClip.muted)
        }
        AppMenuItem {
            objectName: "timelineClipPointAction"
            text: mediaClipMenu.point >= 0 ? qsTr("Xóa điểm tại đầu phát") : qsTr("Đặt điểm tại đầu phát")
            collapsed: !root.quickActions || !(mediaClipMenu.visual || mediaClipMenu.automationKind)
            enabled: mediaClipMenu.editable && root.positionPointsEditable && !mediaClipMenu.missing
                && mediaClipMenu.localMs >= 0 && mediaClipMenu.localMs < Number(mediaClipMenu.targetClip.duration_ms || 0)
                && (mediaClipMenu.point >= 0 || mediaClipMenu.points.length < 32)
            onTriggered: root.clipPointRequested(mediaClipMenu.clipId, mediaClipMenu.point >= 0)
        }

        AppMenuItem {
            text: qsTr("Tìm lại tệp…")
            iconGlyph: IconCatalog.glyph("folder")
            collapsed: !mediaClipMenu.missing
            enabled: mediaClipMenu.editable && mediaClipMenu.missing
            onTriggered: root.clipRelinkRequested(mediaClipMenu.clipId)
        }
        AppMenuItem {
            text: qsTr("Xóa đoạn")
            iconGlyph: IconCatalog.glyph("delete")
            enabled: mediaClipMenu.editable
            onTriggered: root.clipDeleteRequested(mediaClipMenu.clipId)
        }
    }

    TopBarPopupMenu {
        id: cueMenu
        objectName: "timelineCueMenu"
        property string segmentId: ""
        readonly property bool targetPresent: !visible || root.segments.some(cue => String(cue.segment_id || "") === segmentId)
        menuContentWidth: 242
        maximumMenuWidth: 250
        onClosed: segmentId = ""
        onTargetPresentChanged: if (!targetPresent) close()

        function openFor(cue, anchor) {
            segmentId = String(cue.segment_id || "");
            if (!segmentId)
                return;
            anchor.forceActiveFocus(Qt.MouseFocusReason);
            popup(anchor, 0, anchor.height);
        }

        AppMenuItem {
            objectName: "timelineCueTextAction"
            text: qsTr("Sửa nội dung")
            iconGlyph: IconCatalog.glyph("edit")
            enabled: root.mediaCommandsEnabled && !root.trackById("subtitles").locked
            onTriggered: root.subtitleActionRequested("text", cueMenu.segmentId)
        }
        AppMenuItem {
            text: qsTr("Kiểu phụ đề")
            iconGlyph: IconCatalog.glyph("text")
            enabled: root.mediaCommandsEnabled && !root.trackById("subtitles").locked
            onTriggered: root.subtitleActionRequested("style", cueMenu.segmentId)
        }
        AppMenuItem {
            objectName: "timelineCueVoiceAction"
            text: root.quickVoicePublished ? qsTr("Tạo lại giọng cho câu này…") : qsTr("Tạo giọng cho câu này…")
            iconGlyph: IconCatalog.glyph("volume")
            enabled: root.mediaCommandsEnabled && root.quickVoiceAllowed && !root.dialogueLocked
            onTriggered: root.subtitleActionRequested("voice", cueMenu.segmentId)
        }
    }

    function clamp(value, lower, upper) {
        return Math.max(lower, Math.min(upper, value));
    }

    function visualLayer(trackId) {
        return /^manual-(image|video)-/.test(String(trackId || ""));
    }

    function stackedVisualLayer(trackId) {
        return trackId === "subtitles" || trackId === "overlays" || TimelineViewport.isTitleTrack(trackId) || visualLayer(trackId);
    }

    function stackedAudioLayer(trackId) {
        return trackId === "source-audio" || trackId === "music" || trackId.startsWith("manual-audio-");
    }

    function addedMaskLayer(track) {
        return track.kind === "ocr" && track.track_id !== "ocr-source";
    }

    function deletableLayerClips(track) {
        const id = String(track.track_id || "");
        if (!(/^manual-(image|video|audio)-/.test(id) || addedMaskLayer(track) || TimelineViewport.isTitleTrack(id) || id === "music"))
            return [];
        return clipsByTrack[id] || [];
    }

    function layerRows(predicate) {
        return extraTracks.filter(track => predicate(track) && trackLayout.positions[track.track_id] !== undefined)
            .map(track => ({id: String(track.track_id), y: trackLayout.positions[track.track_id],
                height: track.track_id === "subtitles" ? 36 : root.layerRowHeight,
                locked: track.track_id === "subtitles" ? root.dialogueLocked : Boolean(track.locked)}))
            .sort((a, b) => a.y - b.y);
    }

    function layerStackRows(trackId) {
        if (trackId === "voice")
            return [];
        return stackedVisualLayer(trackId) ? visualLayerRows
            : stackedAudioLayer(trackId) ? audioLayerRows : maskLayerRows;
    }

    function hasClipSound(clip) {
        const metadata = clip.metadata || {};
        return /^manual-audio-/.test(String(clip.track_id || "")) || clip.track_id === "music"
            || (clip.kind === "video" && Boolean(metadata.has_audio) && !metadata.audio_detached);
    }

    function maskMode(track) {
        const clip = (root.clipsByTrack[track.track_id] || [])[0];
        return track.ocrMode || (clip && (clip.metadata || {}).removal_mode)
            || (track.track_id === "ocr-source" ? "keep" : "blur");
    }

    function layerTitle(track) {
        if (track.track_id === "voice")
            return qsTr("Giọng đọc");
        if (track.track_id === "overlays")
            return qsTr("Watermark");
        if (TimelineViewport.isTitleTrack(track.track_id)) {
            const clip = (root.clipsByTrack[track.track_id] || [])[0];
            return track.name && track.name !== "Chữ" ? String(track.name)
                : String(clip?.name || "").split("\n").find(line => line.trim()) || qsTr("Chữ");
        }
        const name = I18n.progressDetail(String(track.name || ""));
        if (!root.quickActions || track.kind !== "ocr")
            return name;
        return OcrLabels.title(maskMode(track), name, track.track_id === "ocr-source");
    }

    function groupLabel(id) {
        switch (id) {
        case "picture": return qsTr("Video chính");
        case "visual": return qsTr("Hình & chữ");
        case "audio": return qsTr("Âm thanh");
        case "mask": return qsTr("Che phụ đề");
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
        Qt.callLater(() => {
            const track = root.extraTracks.find(row => root.addedMaskLayer(row))
                || root.extraTracks.find(row => row.kind === "ocr");
            if (track)
                root.revealTrack(track.track_id);
        });
    }

    function revealTrack(trackId) {
        if (groupedTracks)
            setGroupFolded(TrackLayout.groupFor(trackById(trackId)), false);
        const y = trackLayout.positions[trackId];
        if (y === undefined)
            return;
        const height = trackId === "subtitles" ? 36 : trackId === "source-video" ? 40 : root.layerRowHeight;
        if (y < timelineFlick.contentY + root.rulerHeight || y + height > timelineFlick.contentY + timelineFlick.height)
            timelineFlick.contentY = root.clamp(y - root.rulerHeight - 4, 0,
                Math.max(0, timelineFlick.contentHeight - timelineFlick.height));
    }

    function dropTarget(pointInViewport) {
        if (pointInViewport.x < 0 || pointInViewport.x >= timelineFlick.width
                || pointInViewport.y < root.rulerHeight || pointInViewport.y >= timelineFlick.height)
            return null;
        const y = pointInViewport.y + timelineFlick.contentY;
        const rows = layerStackRows(draggedLayerId);
        let target = -1;
        let source = -1;
        for (let i = 0; i < rows.length; ++i) {
            const row = rows[i];
            if (row.id === draggedLayerId)
                source = i;
            if (y >= row.y && y < row.y + row.height)
                target = i;
        }
        if (target < 0 || source < 0 || target === source)
            return null;
        const row = rows[target];
        // Either half of the target row accepts the move. Insertion follows
        // the drag direction, so a short drag into the adjacent row works.
        const inFront = target < source;
        return canDropLayer(rows, source, target)
            ? {id: row.id, y: row.y, height: row.height, inFront: inFront} : null;
    }

    function beginLayerDrag(trackId, scene) {
        layerPointer = scene;
        draggedLayerId = trackId;
    }

    function canDropLayer(rows, source, destination) {
        return source >= 0 && destination >= 0 && destination < rows.length && source !== destination
            && !rows.slice(Math.min(source, destination), Math.max(source, destination) + 1)
                .some(row => row.locked);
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
        const rows = layerStackRows(trackId);
        const index = rows.findIndex(row => row.id === trackId);
        const target = rows[index - direction];
        if (layerReorderEnabled && target && canDropLayer(rows, index, index - direction))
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
    function revealSelectedClip() {
        const clip = editorClips[clipIndicesById[selectedClipIds[0]]];
        if (clip && (groupedTracks || clip.track_id === "music" || /^manual-(image|video|audio)-/.test(String(clip.track_id))))
            revealTrack(String(clip.track_id));
    }

    onSelectedClipIdsChanged: Qt.callLater(revealSelectedClip)
    onLayerReorderEnabledChanged: if (!layerReorderEnabled) draggedLayerId = ""
    function syncTrackModel() {
        if (!layerTrackModel)
            return;
        TimelineViewport.sync(layerTrackModel, extraTracks.map(function(track, index) {
            return {entryKey: String(track.track_id || ""), entryIndex: index};
        }).filter(entry => entry.entryKey !== "subtitles" && trackLayout.positions[entry.entryKey] !== undefined));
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
                running: !!root.draggedLayerId && root.layerViewportPoint.x >= 0
                    && root.layerViewportPoint.x < timelineFlick.width && root.layerViewportPoint.y >= 0
                    && root.layerViewportPoint.y < timelineFlick.height
                    && ((root.layerViewportPoint.y < 46 && timelineFlick.contentY > 0)
                        || (root.layerViewportPoint.y > timelineFlick.height - 32
                            && timelineFlick.contentY < timelineFlick.contentHeight - timelineFlick.height))
                onTriggered: {
                    const delta = root.layerViewportPoint.y < 46 ? -8 : 8;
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
                    if (event.x < root.trackLeft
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
                    height: root.rulerHeight
                    z: 10
                    color: root.quickActions ? Theme.surfaceElevated : Theme.surface
                    Rectangle {
                        visible: root.quickActions
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: 1
                        color: Theme.divider
                    }
                    MouseArea {
                        enabled: root.quickActions
                        anchors.fill: parent
                        onClicked: mouse => {
                            const x = mouse.x + timelineFlick.contentX - root.trackLeft;
                            if (mouse.x >= root.trackLeft) {
                                root.interactionDismissed();
                                root.seekRequested(root.clamp(x / root.pixelsPerSecond, 0, root.duration));
                            }
                        }
                    }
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
                    height: root.rulerHeight
                    color: root.quickActions ? Theme.surfaceElevated : Theme.surface
                    z: 12
                    Text {
                        visible: root.quickActions && root.showTimelineToolbar
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.space12
                        anchors.verticalCenter: parent.verticalCenter
                        text: qsTr("Lớp")
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: TypeScale.label
                        font.weight: Font.DemiBold
                    }
                    MouseArea {
                        enabled: root.quickActions
                        anchors.fill: parent
                    }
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
                    width: root.trackLeft - (root.quickActions ? 1 : 4)
                    height: 40
                    z: 8
                    readonly property var track: root.trackById("source-video")
                    title: String(track.name || qsTr("Video nguồn"))
                    kind: "source_video"
                    showKindIcon: root.groupedTracks || root.quickActions
                    studioStyle: root.groupedTracks
                    compactStyle: root.quickActions
                    layerDragInProgress: !!root.draggedLayerId
                    legacyReadOnly: true
                    trackVisible: Boolean(track.visible)
                    selected: String(AppController.manualEditorDocumentModel.selectedTrackId || "") === "source-video"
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

                TimelineLayerDropGuide {
                    objectName: "timelineLayerDropGuide"
                    visible: root.layerDrop !== null
                    x: timelineFlick.contentX + Theme.space4
                    y: root.layerDrop ? root.layerDrop.y + (root.layerDrop.inFront ? -2 : root.layerDrop.height) : 0
                    width: Math.max(0, timelineFlick.width - Theme.space12)
                    z: 9
                }

                Rectangle {
                    visible: root.quickActions
                    x: timelineFlick.contentX + root.trackLeft - 1
                    width: 1
                    height: timelineCanvas.height
                    z: 8
                    color: Theme.divider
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
                        readonly property var stackRows: root.layerStackRows(trackId)
                        readonly property int stackOrder: stackRows.findIndex(row => row.id === trackId)
                        readonly property bool voiceTrack: trackId === "voice"
                        readonly property bool addedMediaLayer: /^manual-(image|video|audio)-/.test(trackId)
                        readonly property bool rowSelected:
                            String(AppController.manualEditorDocumentModel.selectedTrackId || "") === trackId
                        readonly property bool dropTarget: !!root.layerDrop && root.layerDrop.id === trackId
                        readonly property string clipRole: ["music", "source_audio", "voice"].includes(modelData.kind) ? "audio"
                            : modelData.kind === "ocr" ? "mask" : trackId === "result" ? "picture" : "visual"
                        readonly property color clipStroke: clipRole === "audio" ? Theme.timelineAudio
                            : clipRole === "mask" ? Theme.timelineMask
                            : clipRole === "picture" ? Theme.timelinePicture : Theme.timelineVisual
                        readonly property color clipFill: clipRole === "audio" ? Theme.timelineAudioFill
                            : clipRole === "mask" ? Theme.timelineMaskFill
                            : clipRole === "picture" ? Theme.timelinePictureFill : Theme.timelineVisualFill
                        readonly property bool hasMediaMenu: addedMediaLayer || root.addedMaskLayer(modelData) || trackId === "music"
                            || (root.quickActions && TimelineViewport.isTitleTrack(trackId))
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
                        height: root.layerRowHeight

                        TrackHeader {
                            objectName: "timelineLayerHeader"
                            x: timelineFlick.contentX
                            width: root.trackLeft - (root.quickActions ? 1 : 4)
                            height: parent.height
                            z: 8
                            title: root.layerTitle(layerTrack.modelData)
                            legacyReadOnly: layerTrack.trackId === "overlays" || layerTrack.trackId === "result"
                            kind: String(layerTrack.modelData.kind || "")
                            showKindIcon: root.groupedTracks || root.quickActions
                            studioStyle: root.groupedTracks
                            compactStyle: root.quickActions
                            kindIcon: layerTrack.trackId.startsWith("manual-video-") ? "video"
                                : TimelineViewport.isTitleTrack(layerTrack.trackId) ? "text"
                                : layerTrack.trackId === "overlays" ? "image"
                                : layerTrack.trackId === "result" ? "play"
                                : audioTrack ? "audio"
                                : kind === "ocr" ? "hide" : "image"
                            removableLayer: root.quickActions && root.deletableLayerClips(layerTrack.modelData).length > 0
                            layerDeleteEnabled: root.mediaCommandsEnabled
                            showLayerGrip: layerTrack.stackOrder >= 0 && layerTrack.stackRows.length > 1
                            layerDragging: root.draggedLayerId === layerTrack.trackId
                            layerDropTarget: layerTrack.dropTarget
                            layerDragInProgress: !!root.draggedLayerId
                            layerReorderable: root.layerReorderEnabled
                                && layerTrack.stackRows.length > 1 && layerTrack.stackOrder >= 0
                            canRaiseLayer: root.canDropLayer(layerTrack.stackRows, layerTrack.stackOrder, layerTrack.stackOrder - 1)
                            canLowerLayer: root.canDropLayer(layerTrack.stackRows, layerTrack.stackOrder, layerTrack.stackOrder + 1)
                            onLayerDragStarted: scene => root.beginLayerDrag(layerTrack.trackId, scene)
                            onLayerDragMoved: scene => { root.layerPointer = scene; }
                            onLayerDragFinished: scene => root.finishLayerDrag(scene, true)
                            onLayerDragCanceled: root.finishLayerDrag(null, false)
                            onLayerStepRequested: direction => root.stepLayer(layerTrack.trackId, direction)
                            onLayerDeleteRequested: root.layerDeleteRequested(layerTrack.trackId)
                            trackVisible: Boolean(layerTrack.modelData.visible)
                            canManageTrack: root.mediaCommandsEnabled && (layerTrack.addedMediaLayer
                                || layerTrack.modelData.kind === "ocr" || root.stackedAudioLayer(layerTrack.trackId)
                                || root.stackedVisualLayer(layerTrack.trackId))
                            canRenameTrack: layerTrack.addedMediaLayer && canManageTrack
                            locked: Boolean(layerTrack.modelData.locked)
                            onLockToggled: root.trackStateRequested(layerTrack.trackId, "locked", !locked)
                            onRenameRequested: root.trackRenameRequested(layerTrack.trackId, title)
                            muted: Boolean(layerTrack.modelData.muted)
                            quickActions: root.quickActions && audioTrack
                            quickAudioAvailable: layerTrack.voiceTrack
                                ? root.quickVoiceAvailable || root.quickVoicePublished : audioTrack
                            quickEditable: (layerTrack.voiceTrack ? root.voiceControlsEnabled : root.mediaCommandsEnabled) && !locked
                            quickVolumeAvailable: quickActions && ((layerTrack.voiceTrack && quickAudioAvailable)
                                || (layerTrack.trackId === "source-audio"
                                && (root.clipsByTrack[layerTrack.trackId] || []).some(clip => clip.enabled))
                                || ((layerTrack.trackId === "music" || layerTrack.trackId.startsWith("manual-audio-"))
                                    && (root.clipsByTrack[layerTrack.trackId] || []).length === 1))
                            onVolumeRequested: anchor => root.trackVolumeRequested(layerTrack.trackId, anchor)
                            onVolumeHovered: anchor => root.trackVolumeHovered(layerTrack.trackId, anchor)
                            selected: layerTrack.rowSelected
                            onSelectedRequested: root.trackSelected(layerTrack.trackId)
                            onVisibilityToggled: root.trackStateRequested(
                                layerTrack.trackId, "visible", !trackVisible)
                            onMuteToggled: root.trackStateRequested(
                                layerTrack.trackId, "muted", !muted)
                        }

                        TimelineLane {
                            x: root.trackLeft
                            width: root.trackWidth
                            height: parent.height
                            compactStyle: root.groupedTracks || root.quickActions
                            selected: root.quickActions && layerTrack.rowSelected
                            dropTarget: layerTrack.dropTarget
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
                                readonly property bool linked: Boolean(modelData.metadata && modelData.metadata.av_link)
                                objectName: "timelineClip-" + clipId
                                property int previewStartMs: Number(modelData.start_ms || 0)
                                property int previewDurationMs: Number(modelData.duration_ms || 0)
                                property int gestureStartMs: previewStartMs
                                property int gestureDurationMs: previewDurationMs
                                property real gesturePointerX: 0
                                property bool manipulating: false
                                x: root.trackLeft + previewStartMs / 1000 * root.pixelsPerSecond
                                y: 3
                                width: Math.max(8, previewDurationMs / 1000 * root.pixelsPerSecond)
                                height: layerTrack.height - 6
                                radius: Theme.radiusTiny
                                color: root.quickActions ? layerTrack.clipFill : String(modelData.kind || "") === "voice"
                                    ? Theme.successMuted
                                    : String(modelData.kind || "") === "audio"
                                        ? Theme.interactiveMuted : Theme.warningMuted
                                border.width: selected ? 2 : 1
                                border.color: selected ? Theme.selectionStroke : root.quickActions
                                    ? Qt.alpha(layerTrack.clipStroke, 0.64)
                                    : String(modelData.kind || "") === "voice"
                                        ? Theme.success : Theme.selectionOutline
                                opacity: Boolean(modelData.enabled) && Boolean(layerTrack.modelData.visible) ? 1 : 0.45
                                activeFocusOnTab: layerTrack.hasMediaMenu
                                Accessible.role: Accessible.Button
                                Accessible.ignored: !layerTrack.hasMediaMenu
                                Accessible.selected: selected
                                Accessible.name: linked ? qsTr("%1 · Đã liên kết").arg(String(modelData.name || ""))
                                    : String(modelData.name || "")
                                Accessible.onPressAction: root.clipSelected(clipId, false)
                                Keys.onReturnPressed: root.clipSelected(clipId, false)
                                Keys.onPressed: event => {
                                    if (layerTrack.hasMediaMenu && (root.quickActions
                                            || (layerTrack.canEditClips && root.mediaCommandsEnabled))
                                            && (event.key === Qt.Key_Menu || (event.key === Qt.Key_F10
                                                && (event.modifiers & Qt.ShiftModifier)))) {
                                        mediaClipMenu.openFor(editorClip.clipId, editorClip);
                                        event.accepted = true;
                                    }
                                }
                                TapHandler {
                                    enabled: root.quickActions && layerTrack.hasMediaMenu
                                    acceptedButtons: Qt.RightButton
                                    onTapped: mediaClipMenu.openFor(editorClip.clipId, editorClip)
                                }

                                onModelDataChanged: {
                                    if (!manipulating) {
                                        previewStartMs = Number(modelData.start_ms || 0)
                                        previewDurationMs = Number(modelData.duration_ms || 0)
                                    }
                                }

                                Text {
                                    z: 1
                                    anchors.fill: parent
                                    anchors.leftMargin: editorClip.linked && editorClip.width >= 42 ? 25 : Theme.space8
                                    anchors.rightMargin: Theme.space8
                                    text: layerTrack.trackId === "result"
                                        ? qsTr("Đoạn %1").arg(root.editorClips.filter(clip => String(clip.kind) === "result").findIndex(clip => String(clip.clip_id) === editorClip.clipId) + 1)
                                        : root.quickActions && layerTrack.clipRole === "mask"
                                        ? OcrLabels.treatment(root.maskMode(layerTrack.modelData))
                                        : I18n.progressDetail(String(editorClip.modelData.name || ""))
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: TypeScale.metadata
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                }
                                AppIcon {
                                    visible: editorClip.linked && editorClip.width >= 42
                                    anchors.left: parent.left
                                    anchors.leftMargin: Theme.space8
                                    anchors.verticalCenter: parent.verticalCenter
                                    glyph: IconCatalog.glyph("link")
                                    iconSize: Theme.iconSmall
                                    z: 1
                                    Accessible.ignored: true
                                }

                                Repeater {
                                    id: motionMarks
                                    readonly property string automationKind: PositionKeyframes.automationKind(editorClip.modelData)
                                    readonly property var points: root.stackedVisualLayer(layerTrack.trackId) || automationKind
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
                                        volumePoint: motionMarks.automationKind === "volume"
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
                                        && layerTrack.hasMediaMenu && editorClip.width >= 58
                                        && !editorClip.modelData.muted && (editorClip.modelData.kind === "audio"
                                            || (!!(editorClip.modelData.metadata || {}).has_audio
                                                && !(editorClip.modelData.metadata || {}).audio_detached))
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
                                    opacity: layerTrack.voiceTrack ? 0.8 : 0.42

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
                                            color: layerTrack.voiceTrack ? Theme.success : Theme.text
                                        }
                                    }
                                }

                                MouseArea {
                                    id: editorMoveArea
                                    anchors.fill: parent
                                    anchors.leftMargin: 8
                                    anchors.rightMargin: 8
                                    acceptedButtons: root.quickActions && layerTrack.hasMediaMenu
                                        ? Qt.LeftButton : Qt.LeftButton | Qt.RightButton
                                    cursorShape: !layerTrack.canEditClips
                                        ? Qt.ForbiddenCursor : layerTrack.canMoveClips ? Qt.SizeAllCursor : Qt.PointingHandCursor
                                    preventStealing: true
                                    onPressed: function(mouse) {
                                        if (mouse.button !== Qt.RightButton || !editorClip.selected)
                                            root.clipSelected(editorClip.clipId, false);
                                        if (mouse.button === Qt.RightButton) {
                                            if (layerTrack.hasMediaMenu && layerTrack.canEditClips
                                                    && root.mediaCommandsEnabled) {
                                                mediaClipMenu.openFor(editorClip.clipId, editorClip);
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
                                        const snappedMs = (layerTrack.addedMediaLayer || layerTrack.voiceTrack) && root.mediaCommandsEnabled
                                            ? Math.round(root.snapAnyTime(proposedMs / 1000) * 1000) : proposedMs;
                                        editorClip.previewStartMs = Math.max(0, Math.min(
                                            Math.round((layerTrack.addedMediaLayer ? root.duration : root.timelineDuration) * 1000)
                                                - editorClip.gestureDurationMs,
                                            snappedMs));
                                    }
                                    onReleased: {
                                        if (layerTrack.canMoveClips && editorClip.manipulating) {
                                            const ms = editorClip.previewStartMs;
                                            editorClip.manipulating = false;
                                            root.editingClip = false;
                                            if (ms !== editorClip.gestureStartMs)
                                                root.clipMoveCommitted(editorClip.clipId, ms, layerTrack.trackId);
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
                                            enabled: root.mediaCommandsEnabled && !layerTrack.modelData.locked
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
                                            const proposed = editorClip.gestureStartMs + deltaMs;
                                            const start = layerTrack.voiceTrack
                                                ? Math.round(root.snapAnyTime(proposed / 1000) * 1000) : proposed;
                                            const nextStart = Math.max(lower, Math.min(
                                                editorClip.gestureStartMs + editorClip.gestureDurationMs - (layerTrack.voiceTrack ? 120 : 80),
                                                start));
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
                                            const end = editorClip.gestureStartMs + proposed;
                                            const duration = layerTrack.voiceTrack
                                                ? Math.round(root.snapAnyTime(end / 1000) * 1000) - editorClip.gestureStartMs
                                                : proposed;
                                            const assetLimit = Number((editorClip.modelData.metadata || {}).asset_duration_ms || 0);
                                            const mediaLimit = assetLimit > 0
                                                ? assetLimit - Number(editorClip.modelData.source_in_ms || 0) : proposed;
                                            editorClip.previewDurationMs = Math.max(layerTrack.voiceTrack ? 120 : 80, layerTrack.addedMediaLayer
                                                ? Math.min(proposed, mediaLimit, Math.round(root.duration * 1000) - editorClip.gestureStartMs)
                                                : duration);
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

                TimelineLane {
                    visible: root.quickActions && root.sourceRowVisible
                    compactStyle: true
                    x: root.trackLeft
                    y: root.sourceRowY
                    width: root.trackWidth
                    height: 40
                    selected: sourceTrackHeader.selected
                }

                Rectangle {
                    id: videoTrack
                    x: root.trackLeft
                    y: root.sourceRowY + (root.quickActions ? 3 : 0)
                    visible: root.sourceRowVisible
                    width: (root.sourcePictureEnd || root.duration) * root.pixelsPerSecond
                    height: root.quickActions ? 34 : 40
                    color: Theme.video
                    border.width: 1
                    border.color: root.quickActions ? Theme.timelinePictureFill : Theme.divider
                    clip: true

                    Row {
                        anchors.fill: parent

                        Repeater {
                            model: Math.max(1, Math.min(80, Math.ceil(videoTrack.width / 150)))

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
                        delegate: Item {
                            id: sourceClip
                            required property int entryIndex
                            readonly property var modelData: root.editorClips[entryIndex] || ({})
                            readonly property string clipId: String(modelData.clip_id || "")
                            readonly property bool detachedSound: Boolean((modelData.metadata || {}).audio_detached)
                            readonly property bool canDetach: root.sourceAudioEditable && !detachedSound
                                && Number(modelData.duration_ms || 0) >= 80
                            readonly property string clipLabel: detachedSound ? qsTr("%1 · Đã tách âm thanh").arg(name) : name
                            readonly property string name: String(modelData.name || qsTr("Video nguồn"))
                            objectName: "timelineSourceClip-" + clipId
                            x: Number(modelData.start_ms || 0) / 1000 * root.pixelsPerSecond
                            width: Math.max(8, Number(modelData.duration_ms || 0) / 1000 * root.pixelsPerSecond)
                            height: videoTrack.height
                            activeFocusOnTab: canDetach
                            Accessible.role: Accessible.Button
                            Accessible.name: clipLabel
                            Accessible.onPressAction: choose()

                            function choose() {
                                root.clipSelected(clipId, false);
                                root.seekRequested(Number(modelData.start_ms || 0) / 1000);
                            }

                            function openMenu() {
                                legacySourceMenu.clipId = clipId;
                                legacySourceMenu.popup(sourceClip, 0, height);
                            }

                            Keys.onReturnPressed: choose()
                            Keys.onPressed: event => {
                                if (sourceClip.canDetach && (event.key === Qt.Key_Menu
                                        || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)))) {
                                    sourceClip.openMenu();
                                    event.accepted = true;
                                }
                            }

                            Rectangle {
                                anchors.fill: parent
                                visible: sourceClip.activeFocus || root.selectedClipIds.includes(sourceClip.clipId)
                                color: "transparent"
                                border.color: Theme.selectionStroke
                                border.width: 1
                            }

                            AppIcon {
                                visible: sourceClip.detachedSound && sourceClip.width >= 32
                                anchors.left: parent.left
                                anchors.leftMargin: Theme.space8
                                anchors.verticalCenter: parent.verticalCenter
                                glyph: IconCatalog.glyph("audio")
                                iconSize: Theme.iconSmall
                                Accessible.ignored: true
                            }

                            MouseArea {
                                anchors.fill: parent
                                acceptedButtons: sourceClip.canDetach ? Qt.LeftButton | Qt.RightButton : Qt.LeftButton
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                ToolTip.visible: containsMouse && !legacySourceMenu.visible
                                ToolTip.text: sourceClip.clipLabel
                                ToolTip.delay: 500
                                onClicked: mouse => {
                                    if (mouse.button === Qt.RightButton)
                                        sourceClip.openMenu();
                                    else
                                        sourceClip.choose();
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
                    width: root.trackLeft - (root.quickActions ? 1 : 4)
                    height: 36
                    z: 8
                    readonly property var track: root.trackById("subtitles")
                    readonly property int stackIndex: root.visualLayerRows.findIndex(row => row.id === "subtitles")
                    title: qsTr("Phụ đề")
                    kind: "subtitle"
                    showKindIcon: root.groupedTracks || root.quickActions
                    studioStyle: root.groupedTracks
                    compactStyle: root.quickActions
                    layerDragInProgress: !!root.draggedLayerId
                    layerDragging: root.draggedLayerId === "subtitles"
                    layerDropTarget: root.layerDrop?.id === "subtitles"
                    layerReorderable: root.layerReorderEnabled && stackIndex >= 0 && root.visualLayerRows.length > 1
                    canRaiseLayer: root.canDropLayer(root.visualLayerRows, stackIndex, stackIndex - 1)
                    canLowerLayer: root.canDropLayer(root.visualLayerRows, stackIndex, stackIndex + 1)
                    onLayerDragStarted: scene => root.beginLayerDrag("subtitles", scene)
                    onLayerDragMoved: scene => root.layerPointer = scene
                    onLayerDragFinished: scene => root.finishLayerDrag(scene, true)
                    onLayerDragCanceled: root.finishLayerDrag(null, false)
                    onLayerStepRequested: direction => root.stepLayer("subtitles", direction)
                    quickActions: root.quickActions
                    quickVisibilityAvailable: true
                    quickEditable: root.mediaCommandsEnabled && !locked
                    canManageTrack: root.mediaCommandsEnabled
                    canRenameTrack: false
                    locked: root.dialogueLocked
                    onLockToggled: root.trackStateRequested("subtitles", "locked", !locked)
                    trackVisible: Boolean(track.visible)
                    selected: AppController.manualEditorDocumentModel.selectedTrackId === "subtitles"
                    onSelectedRequested: root.trackSelected("subtitles")
                    onVisibilityToggled: root.trackStateRequested("subtitles", "visible", !trackVisible)
                }

                TimelineLane {
                    x: root.trackLeft
                    y: root.dialogueRowY
                    visible: root.dialogueRowVisible
                    width: root.trackWidth
                    height: 36
                    compactStyle: root.quickActions
                    legacyColor: Theme.surface
                    selected: root.quickActions && subtitleTrackHeader.selected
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
                        opacity: !root.quickActions || root.trackById("subtitles").visible ? 1 : 0.45
                        border.width: sourceIndex === root.selectedIndex ? 2 : 1
                        border.color: sourceIndex === root.selectedIndex ? Theme.selectionStroke : Theme.selectionOutline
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
                        Keys.onPressed: event => {
                            if (root.quickActions && (event.key === Qt.Key_Menu || (event.key === Qt.Key_F10
                                    && (event.modifiers & Qt.ShiftModifier)))) {
                                cueMenu.openFor(clip.modelData, clip);
                                event.accepted = true;
                            }
                        }
                        TapHandler {
                            enabled: root.quickActions
                            acceptedButtons: Qt.RightButton
                            onTapped: cueMenu.openFor(clip.modelData, clip)
                        }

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
                                    font.family: Theme.fontFamily
                                    font.pixelSize: root.quickActions ? TypeScale.metadata : Theme.caption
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
                            cursorShape: root.dialogueLocked ? Qt.PointingHandCursor : Qt.SizeAllCursor
                            preventStealing: true

                            onPressed: function (mouse) {
                                if (root.dialogueLocked) root.segmentFocused(clip.sourceIndex);
                                else clip.beginTiming(moveArea, mouse);
                            }
                            onPositionChanged: function (mouse) {
                                if (!pressed || !clip.editingTiming)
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
                            onReleased: if (clip.editingTiming) clip.commitTiming()
                            onCanceled: clip.cancelTiming()
                            onDoubleClicked: root.seekRequested(clip.previewStart)
                        }

                        Rectangle {
                            id: leftHandle
                            visible: !root.dialogueLocked
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: 9
                            radius: Theme.radiusTiny
                            color: clip.sourceIndex === root.selectedIndex || leftResize.containsMouse ? Theme.interactive
                                : root.quickActions ? Qt.alpha(Theme.interactive, 0.2) : Theme.selectionOutline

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
                            visible: !root.dialogueLocked
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: 9
                            radius: Theme.radiusTiny
                            color: clip.sourceIndex === root.selectedIndex || rightResize.containsMouse ? Theme.interactive
                                : root.quickActions ? Qt.alpha(Theme.interactive, 0.2) : Theme.selectionOutline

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
                    objectName: "timelinePlayhead"
                    x: root.trackLeft + root.position * root.pixelsPerSecond
                    y: (root.quickActions ? timelineFlick.contentY : 0) + 20
                    width: 2
                    height: Math.max(0, timelineCanvas.height - y)
                    visible: !root.quickActions || x >= timelineFlick.contentX + root.trackLeft
                    color: Theme.danger
                    z: root.quickActions ? 11 : 7

                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 0
                        width: 10
                        height: 10
                        radius: 5
                        color: Theme.danger
                    }

                    MouseArea {
                        y: -4
                        x: root.quickActions ? Math.max(-11, timelineFlick.contentX + root.trackLeft - playhead.x) : -11
                        width: 13 - x
                        // In Manual the ruler handle scrubs, while the line
                        // below stays click-through for clips and keyframes.
                        height: root.quickActions ? 16 : parent.height + 8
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
                objectName: "timelineVerticalScrollBar"
                policy: timelineFlick.contentHeight > timelineFlick.height
                    ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
                active: size < 1 || timelineFlick.movingVertically || pressed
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
