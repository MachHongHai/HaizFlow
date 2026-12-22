import QtQuick
import QtTest
import "../../src/haizflow/desktop/qml/TimelineTrackLayout.js" as TrackLayout

TestCase {
    name: "TimelineTrackLayout"

    function test_compactPreservesOrderWithinVisualStack() {
        const tracks = Array.from({length: 16}, (_, index) => ({
            track_id: "manual-image-" + index, kind: "overlay"
        }));
        tracks.splice(3, 0, {track_id: "ocr-source", kind: "ocr"});
        tracks.splice(7, 0, {track_id: "source-audio", kind: "source_audio"});
        const layout = TrackLayout.project(tracks, false, {}, true);
        const rows = layout.positions;
        for (let index = 1; index < 16; ++index)
            compare(rows["manual-image-" + index] - rows["manual-image-" + (index - 1)], 36);
        verify(rows["source-video"] < rows["manual-image-0"]);
        verify(rows["manual-image-15"] < rows.subtitles);
        verify(rows.voice < rows["ocr-source"]);
        verify(rows["ocr-source"] < rows["source-audio"]);
    }

    function test_maskAndAudioStayWithTheirOwnKind() {
        const tracks = [
            {track_id: "manual-audio-a", kind: "music"},
            {track_id: "ocr-source", kind: "ocr"},
            {track_id: "ocr-blur", kind: "ocr"},
            {track_id: "source-audio", kind: "source_audio"},
            {track_id: "manual-audio-b", kind: "music"},
            {track_id: "ocr-patch", kind: "ocr"}
        ];
        const rows = TrackLayout.project(tracks, false, {}, true).positions;
        compare(rows.voice - rows.subtitles, 30);
        compare(rows["ocr-patch"] - rows["ocr-blur"], 36);
        compare(rows["ocr-source"] - rows["ocr-patch"], 36);
        compare(rows["manual-audio-a"] - rows["source-audio"], 36);
        compare(rows["manual-audio-b"] - rows["manual-audio-a"], 36);
    }
}
