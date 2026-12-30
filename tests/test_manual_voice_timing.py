from types import SimpleNamespace

from haizflow.schemas.editor import EditorClip, EditorDocument, EditorSequence
from haizflow.services import editor_documents, manual_voice_timing as timing


def _document():
    subtitle = EditorClip(clip_id="subtitle-a", track_id="subtitles", kind="subtitle",
                          segment_id="a", name="Sentence", start_ms=80, duration_ms=4640)
    voice = EditorClip(clip_id="voice-a", track_id="voice", kind="voice", enabled=True,
                       segment_id="a", name="Sentence", start_ms=80, duration_ms=4640)
    following = EditorClip(clip_id="voice-b", track_id="voice", kind="voice", enabled=True,
                           segment_id="b", start_ms=7832, duration_ms=5000)
    document = EditorDocument(video_id="test", sequence=EditorSequence(duration_ms=15000),
                              clips=[subtitle, voice, following])
    return document, subtitle, voice, following


def test_voice_edge_preserves_subtitle_and_next_utterance():
    document, subtitle, voice, following = _document()
    timing.edit(document, voice, "right", 9000)
    assert voice.start_ms + voice.duration_ms == following.start_ms
    assert (subtitle.start_ms, subtitle.duration_ms) == (80, 4640)
    assert timing.stretches(voice, {})
    assert voice.source_in_ms == 0
    assert voice.metadata[timing.DETACHED]


def test_voice_move_preserves_duration_without_crossing_adjacent_clip():
    document, subtitle, voice, following = _document()
    timing.edit(document, voice, "move", 6000)
    assert (voice.start_ms, voice.duration_ms) == (following.start_ms - 4640, 4640)
    assert (subtitle.start_ms, subtitle.duration_ms) == (80, 4640)
    assert not timing.stretches(voice, {"fit_voice_to_timing": True})


def test_detached_voice_survives_subtitle_save_and_can_follow_again(monkeypatch):
    document, _, voice, _ = _document()
    timing.edit(document, voice, "right", 7300)
    monkeypatch.setattr(editor_documents, "ensure", lambda _: document)
    monkeypatch.setattr(editor_documents, "save", lambda _, updated: EditorDocument.model_validate(updated.model_dump()))
    saved = editor_documents.sync_subtitle_clips(SimpleNamespace(), [
        {"segment_id": "a", "start": 0.5, "end": 4.5, "text": "Sentence", "fit_voice_to_timing": True},
    ])
    caption = editor_documents.clip_by_id(saved, "subtitle-a")
    detached = editor_documents.clip_by_id(saved, "voice-a")
    assert (caption.start_ms, caption.duration_ms) == (500, 4000)
    assert (detached.start_ms, detached.duration_ms) == (80, 7220)
    assert timing.stretches(detached, {})
    timing.follow_subtitle(detached, caption)
    assert (detached.start_ms, detached.duration_ms) == (500, 4000)
    assert not detached.metadata.get(timing.DETACHED)
