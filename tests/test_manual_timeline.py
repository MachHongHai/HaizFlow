from pathlib import Path
from types import SimpleNamespace

from haizflow.desktop.qml_controller import HaizFlowController
from haizflow.schemas.editor import EditorAsset, EditorClip, EditorDocument, EditorSequence, EditorTrack
from haizflow.services import manual_position, manual_timeline


def make_document(tmp_path: Path):
    path = tmp_path / "video.mp4"
    path.touch()
    asset = EditorAsset(asset_id="video", kind="video", path=str(path), duration_ms=4000)
    rows = [
        EditorTrack(track_id="manual-video-a", kind="overlay", name="Video A"),
        EditorTrack(track_id="manual-video-b", kind="overlay", name="Video B"),
        EditorTrack(track_id="manual-audio-a", kind="music", name="Audio A"),
        EditorTrack(track_id="subtitles", kind="subtitle", name="Captions"),
    ]
    clips = [
        EditorClip(clip_id="a", track_id=rows[0].track_id, kind="video", asset_id="video",
                   start_ms=200, duration_ms=1000, source_in_ms=500, source_out_ms=1500),
        EditorClip(clip_id="b", track_id=rows[1].track_id, kind="video", asset_id="video",
                   start_ms=200, duration_ms=600, source_out_ms=600),
        EditorClip(clip_id="caption", track_id="subtitles", kind="subtitle", start_ms=300, duration_ms=1000),
    ]
    return EditorDocument(video_id="manual", sequence=EditorSequence(duration_ms=5000),
                          clips=clips, tracks=rows, assets=[asset])


def test_move_requires_compatible_unlocked_non_overlapping_destination(tmp_path):
    doc = make_document(tmp_path)
    clip = doc.clips[0]
    before = doc.model_dump()
    manual_timeline.move(doc, clip, "manual-video-b", 799)
    manual_timeline.move(doc, clip, "manual-audio-a", 1200)
    assert doc.model_dump() == before
    doc.tracks[1].locked = True
    manual_timeline.move(doc, clip, "manual-video-b", 800)
    assert clip.track_id == "manual-video-a"
    doc.tracks[1].locked = False
    manual_timeline.move(doc, clip, "manual-video-b", 800)
    assert (clip.track_id, clip.start_ms, clip.source_in_ms) == ("manual-video-b", 800, 500)
    assert "manual-video-a" not in {track.track_id for track in doc.tracks}


def test_split_preserves_source_offsets_and_motion_and_local_ripple_does_not_touch_caption(tmp_path):
    doc = make_document(tmp_path)
    clip = doc.clips[0]
    manual_position.set_point(clip, 300, {"position_x_percent": 10})
    manual_position.set_point(clip, 1100, {"position_x_percent": 90})
    manual_timeline.split(doc, ["a"], 800)
    first, second = clip, doc.clips[-1]
    assert (first.duration_ms, first.source_out_ms, second.source_in_ms, second.source_out_ms) == (600, 1100, 1100, 1500)
    assert first.keyframes[-1].time_ms == 600
    assert second.keyframes[0].time_ms == 0
    assert not {frame.keyframe_id for frame in first.keyframes}.intersection(frame.keyframe_id for frame in second.keyframes)
    caption = doc.clips[2].model_dump()
    manual_timeline.ripple_delete(doc, [first.clip_id])
    assert second.start_ms == 200
    assert next(clip for clip in doc.clips if clip.clip_id == "caption").model_dump() == caption


def test_clipboard_isolated_from_other_project_source_and_commits_an_independent_copy(tmp_path):
    doc = make_document(tmp_path)
    labels = []

    def mutate(label, callback):
        previous = doc.model_dump()
        callback(doc)
        if previous == doc.model_dump():
            return False
        labels.append(label)
        return True

    controller = SimpleNamespace(_manual_visual_owner=lambda *_: True,
        _manual_editor_document=SimpleNamespace(document_object=doc), _apply_editor_mutation=mutate)
    command = HaizFlowController.editManualTimeline
    assert command(controller, "manual", "source-1", "copy", {"ids": ["a"]})
    assert not command(controller, "manual", "source-2", "paste", {"timeMs": 2000})
    assert command(controller, "manual", "source-1", "paste", {"timeMs": 200})
    copy = doc.clips[-1]
    assert copy.asset_id == "video" and copy.start_ms == 200
    assert copy.track_id != "manual-video-a" and copy.clip_id != "a"
    assert labels == ["manual_timeline_paste"]


def test_timeline_notes_do_not_change_clips_and_keep_stable_identity(tmp_path):
    doc = make_document(tmp_path)
    clips = [clip.model_dump() for clip in doc.clips]
    manual_timeline.edit_note(doc, "", 400, " Cảnh mở đầu ")
    note = doc.markers[0]
    assert note.name == "Cảnh mở đầu"
    manual_timeline.edit_note(doc, note.marker_id, 6000, "Kết thúc")
    assert note.time_ms == 5000
    assert [clip.model_dump() for clip in doc.clips] == clips
    manual_timeline.edit_note(doc, note.marker_id, 0, "", remove=True)
    assert not doc.markers


def test_relink_preserves_asset_and_clip_ids_and_rejects_unusable_duration(tmp_path):
    doc = make_document(tmp_path)
    clip = doc.clips[0]
    source_path = tmp_path / "replacement.mp4"
    source_path.touch()
    replacement = EditorAsset(asset_id="replacement", kind="video", path=str(source_path), duration_ms=1000)
    assert not manual_timeline.relink(doc, "video", replacement, False)
    assert doc.assets[0].path != str(source_path)
    replacement.duration_ms = 2000
    assert manual_timeline.relink(doc, "video", replacement, True) == "a"
    assert doc.assets[0].asset_id == clip.asset_id == "video"
    assert doc.assets[0].path == str(source_path)
    assert [item.clip_id for item in doc.clips] == ["a", "b", "caption"]
    assert doc.clips[1].metadata["has_audio"]
