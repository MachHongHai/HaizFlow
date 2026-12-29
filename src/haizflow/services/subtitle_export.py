"""Export editor captions without rendering or modifying project artifacts."""

import os
import json
import math
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import srt

from haizflow.schemas.editor import EditorDocument
from haizflow.services import project_store, video_store
from haizflow.utils.atomic_file import replace_with_retry


def compose_source_srt(video, document: EditorDocument | None = None) -> str:
    """Original text follows source cuts, never translated caption edits."""
    from haizflow.services import manual_artifacts, subtitle_import
    from haizflow.pipeline.sequence_compiler import map_source_intervals

    if subtitle_import.has_import(video):
        segments = subtitle_import.load_segments(video)
    else:
        record = manual_artifacts.active(video, "recognition") if getattr(video, "active_artifacts", None) else None
        path = ((record or {}).get("resolved_outputs") or {}).get("segments")
        # A pending recognition-model choice may detach the active branch;
        # keep the last published original transcript available for export.
        if not path:
            path = (getattr(video, "files", {}) or {}).get("source_segments")
        if not path:
            return ""
        root = Path(video_store.get_video_dir(video.video_id))
        if not Path(path).resolve().is_relative_to(root.resolve()):
            raise ValueError("Source subtitles are outside the project workspace.")
        segments = json.loads(Path(path).read_text(encoding="utf-8"))
    cues = []
    for item in segments:
        content = str(item.get("text", "")).strip()
        if not content:
            continue
        for start, end in map_source_intervals(document, [(float(item["start"]), float(item["end"]))]):
            if start < 0 or end <= start:
                continue
            cues.append(srt.Subtitle(index=0, start=timedelta(seconds=start), end=timedelta(seconds=end), content=content))
    return srt.compose(sorted(cues, key=lambda cue: (cue.start, cue.end)), eol="\r\n")


def save_srt_pair(source: str, result: str, destination: str | Path, *, overwrite: bool = True) -> list[Path]:
    """Stage both files before publication; restore previous files on failure."""
    target = validate_srt_destination(destination)
    outputs = {target.with_name(target.stem + ".source.srt"): source,
               target.with_name(target.stem + ".result.srt"): result}
    if not all(content.strip() for content in outputs.values()):
        raise ValueError("No subtitles to export.")
    if not overwrite and any(path.exists() for path in outputs):
        raise FileExistsError("SRT destination exists; replacement must be explicitly requested.")
    from haizflow.services.video_export import destination_identity

    identities = {path: destination_identity(path) for path in outputs}
    temporary = []
    prepared = []
    published = []
    try:
        for path, content in outputs.items():
            validate_srt_destination(path)
            descriptor, name = tempfile.mkstemp(prefix=".haizflow-srt-", suffix=".tmp", dir=path.parent)
            temporary.append(Path(name))
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            backup = None
            if path.exists():
                descriptor, backup_name = tempfile.mkstemp(prefix=".haizflow-srt-", suffix=".bak", dir=path.parent)
                os.close(descriptor)
                backup = Path(backup_name)
                temporary.append(backup)
                shutil.copy2(path, backup)
            prepared.append((path, Path(name), backup))
        for path, name, backup in prepared:
            _publish_srt(name, path, overwrite=overwrite, expected_identity=identities[path])
            published.append((path, backup, destination_identity(path)))
    except Exception:
        for path, backup, published_identity in reversed(published):
            if destination_identity(path) != published_identity:
                # Another app edited the newly published file. Do not clobber
                # its data during rollback; retain any old-file recovery copy.
                if backup:
                    temporary.remove(backup)
                continue
            if backup:
                try:
                    replace_with_retry(backup, path)
                except OSError:
                    # Preserve the recovery copy if Windows keeps the target locked.
                    temporary.remove(backup)
                    raise
            else:
                path.unlink(missing_ok=True)
        raise
    finally:
        for name in temporary:
            try:
                name.unlink(missing_ok=True)
            except OSError:
                pass
    return list(outputs)


def compose_document_srt(document: EditorDocument | None, text_overrides: dict | None = None) -> str:
    if document is None:
        return ""
    visible_tracks = {track.track_id for track in document.tracks
                      if track.kind == "subtitle" and track.visible}
    overrides = text_overrides or {}
    subtitles = []
    for clip in sorted(document.clips, key=lambda item: (item.start_ms, item.clip_id)):
        if clip.kind != "subtitle" or clip.track_id not in visible_tracks or not clip.enabled:
            continue
        text = str(overrides.get(clip.segment_id, clip.name)).replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text or clip.duration_ms <= 0:
            continue
        subtitles.append(srt.Subtitle(
            index=len(subtitles) + 1,
            start=timedelta(milliseconds=clip.start_ms),
            end=timedelta(milliseconds=clip.start_ms + clip.duration_ms),
            content=text,
        ))
    return srt.compose(subtitles, eol="\r\n")


def auto_subtitles(video, *, include_source=True, include_result=True) -> tuple[str, str, bool]:
    """Read current Auto captions without opening an editor or changing any artifact."""
    from haizflow.pipeline.process_video import _translation_signature
    from haizflow.services.video_export import current_render
    from haizflow.utils.file_observation import source_observation

    files = video.files or {}
    checkpoints = video.checkpoints or {}
    if video.project_type not in {"single", "batch"} or not checkpoints.get("translation"):
        return "", "", False
    root = Path(video_store.get_video_dir(video.video_id)).resolve()

    def owned(raw):
        if not raw:
            return None
        path = Path(raw).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Subtitle input is outside the project workspace.")
        return path if path.is_file() else None

    source_video = owned(files.get("video_input"))
    if not source_video:
        return "", "", False
    observation = source_observation(source_video)
    if (not observation or observation != checkpoints.get("source_observation")
            or _translation_signature(video, str(files["video_input"])) != checkpoints["translation"]):
        return "", "", False

    def transcript(path):
        if path is None:
            return ""
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, list):
            raise ValueError("Invalid subtitle transcript.")
        cues = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Invalid subtitle cue.")
            start, end = float(row["start"]), float(row["end"])
            content = str(row.get("text") or "").strip()
            if content and math.isfinite(start) and math.isfinite(end) and 0 <= start < end:
                cues.append(srt.Subtitle(0, timedelta(seconds=start), timedelta(seconds=end), content))
        return srt.compose(cues, eol="\r\n")

    original = (transcript(owned(root / "temp" / "source_segments.json"))
                if include_source and checkpoints.get("recognition") else "")
    if not include_result:
        return original, "", False
    rendered_srt = owned(files.get("srt_output")) if video.status == "done" and current_render(video) else None
    if rendered_srt is not None:
        speed = float(video.output_speed)
        try:
            cues = list(srt.parse(rendered_srt.read_text(encoding="utf-8-sig")))
        except srt.SRTParseError as exc:
            raise ValueError("Invalid subtitles for the rendered video.") from exc
        for cue in cues:
            cue.start /= speed
            cue.end /= speed
        result = srt.compose(cues, eol="\r\n")
        if result:
            return original, result, True
    return original, transcript(owned(files.get("transcript_json"))), False


def validate_srt_destination(destination: str | Path) -> Path:
    target = Path(destination)
    if not target.suffix:
        target = target.with_suffix(".srt")
    if not target.is_absolute() or target.suffix.casefold() != ".srt":
        raise ValueError("Choose an absolute SRT destination.")
    project_store.validate_new_project_name(target.name)
    if not target.parent.is_dir():
        raise FileNotFoundError("Export folder or drive is unavailable.")
    roots = [Path(project_store.project_root_for_key(record["key"])) for record in project_store.list_projects()]
    roots.append(Path(video_store.LEGACY_VIDEO_WORKSPACES_DIR))
    for root in roots:
        if target.resolve().is_relative_to(root.resolve()):
            raise ValueError("Choose a location outside managed project storage.")
    if target.exists() and not target.is_file():
        raise ValueError("Export destination is not a regular file.")
    return target


def _publish_srt(temporary, target, *, overwrite, expected_identity):
    from haizflow.services.video_export import destination_identity

    validate_srt_destination(target)
    if overwrite:
        if destination_identity(target) != expected_identity:
            raise FileExistsError("SRT destination changed during export. Choose it again.")
        replace_with_retry(temporary, target)
    elif os.name == "nt":
        os.rename(temporary, target)
    else:
        os.link(temporary, target)  # Atomic no-clobber publication, including races after preflight.
        os.unlink(temporary)


def save_srt(content: str, destination: str | Path, *, overwrite: bool = True) -> Path:
    if not content.strip():
        raise ValueError("No subtitles to export.")
    target = validate_srt_destination(destination)
    if target.exists() and not overwrite:
        raise FileExistsError("SRT destination exists; replacement must be explicitly requested.")
    from haizflow.services.video_export import destination_identity

    identity = destination_identity(target)
    descriptor, temporary = tempfile.mkstemp(prefix=".haizflow-srt-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        _publish_srt(temporary, target, overwrite=overwrite, expected_identity=identity)
    finally:
        try:
            Path(temporary).unlink(missing_ok=True)
        except OSError:
            pass
    return target
