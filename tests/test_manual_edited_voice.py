from haizflow.schemas.editor import EditorClip, EditorDocument
from haizflow.services.editor_documents import invalidate_edited_voice
from haizflow.services.manual_voice_scope import edited_ids


def voice(key, *, enabled=False, state="stale"):
    return EditorClip(clip_id=f"voice-{key}", track_id="voice", kind="voice", segment_id=key,
                      enabled=enabled, metadata={"state": state})


def test_selects_only_changed_speech_in_timeline_order_and_works_after_partial_publish():
    marker = voice("changed", enabled=True, state="ready")
    invalidate_edited_voice(marker, "Old words", "New words", 2)
    source = [{"segment_id": "legacy", "text": "Before"}, {"segment_id": "time", "text": "Same words"}]
    current = [{"segment_id": "legacy", "text": "After"}, {"segment_id": "changed", "text": "New words"},
               {"segment_id": "time", "text": "Same  words", "start": 6},
               {"segment_id": "new", "text": "Never voiced"}, {"segment_id": "ready", "text": "Already fixed"}]
    doc = EditorDocument(video_id="voice", clips=[marker, voice("legacy"), voice("time"), voice("new"),
                                                   voice("ready", enabled=True, state="ready")])
    assert edited_ids(doc, current, source, {1, 2}) == ["legacy", "changed"]
    # A scoped manifest may already reference the new subtitles while this
    # particular changed sentence is still waiting for a voice.
    assert edited_ids(doc, current, current, {3, 5}) == ["changed"]
    assert edited_ids(doc, current[2:], source, {1, 2}) == []


def test_whitespace_and_a_never_voiced_sentence_do_not_create_edited_voice_markers():
    whitespace = voice("existing", enabled=True, state="ready")
    invalidate_edited_voice(whitespace, "Same words", " Same  words", 2)
    never_voiced = voice("new")
    invalidate_edited_voice(never_voiced, "A", "B", 2)
    assert not whitespace.metadata.get("voice_text_edited")
    assert not never_voiced.metadata.get("voice_text_edited")
