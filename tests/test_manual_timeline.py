from pathlib import Path

from haizflow.schemas.editor import EditorAsset, EditorClip, EditorDocument, EditorSequence, EditorTrack
from haizflow.services import manual_timeline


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


def test_move_remains_on_the_current_track_and_does_not_touch_dialogue(tmp_path):
    doc = make_document(tmp_path)
    clip = doc.clips[0]
    captions_before = doc.clips[-1].model_dump()
    before = doc.model_dump()
    manual_timeline.move(doc, clip, "manual-video-b", 800)
    manual_timeline.move(doc, clip, "manual-audio-a", 1200)
    assert doc.model_dump() == before
    doc.tracks[0].locked = True
    manual_timeline.move(doc, clip, "manual-video-a", 800)
    assert clip.start_ms == 200
    doc.tracks[0].locked = False
    manual_timeline.move(doc, clip, "manual-video-a", 800)
    assert (clip.track_id, clip.start_ms, clip.source_in_ms) == ("manual-video-a", 800, 500)
    assert doc.clips[-1].model_dump() == captions_before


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


def test_saved_audio_link_stays_in_sync_without_moving_dialogue(tmp_path):
    doc = make_document(tmp_path)
    picture = doc.clips[0]
    picture.metadata[manual_timeline.AV_LINK] = "saved-link"
    sound = EditorClip(clip_id="linked-sound", track_id="manual-audio-a", kind="audio",
                       asset_id="video", start_ms=200, duration_ms=1000, source_in_ms=500,
                       source_out_ms=1500, metadata={manual_timeline.AV_LINK: "saved-link"})
    doc.clips.append(sound)
    doc.tracks[2].locked = True
    manual_timeline.move(doc, picture, picture.track_id, 900)
    assert picture.start_ms == sound.start_ms == 200
    doc.tracks[2].locked = False
    manual_timeline.move(doc, picture, picture.track_id, 900)
    assert picture.start_ms == sound.start_ms == 900
    assert doc.clips[2].start_ms == 300
