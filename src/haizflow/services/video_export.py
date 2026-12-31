"""Stable export names and explicit, source-bounded MP4 quality presets."""

import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path

from haizflow.core.storage_ownership import owned_path
from haizflow.services import manual_artifacts, project_store, video_store


EXPORT_PRESETS = {
    "source": {"label": "Theo nguồn · Chất lượng cao", "en": "Source · High quality", "crf": 18, "height": 0},
    "1080p": {"label": "Full HD 1080p · Tiêu chuẩn", "en": "Full HD 1080p · Standard", "crf": 21, "height": 1080},
    "1080p-high": {"label": "Full HD 1080p · Chất lượng cao", "en": "Full HD 1080p · High quality", "crf": 18, "height": 1080},
    "720p": {"label": "HD 720p · Dung lượng nhỏ", "en": "HD 720p · Smaller file", "crf": 24, "height": 720},
    "2160p": {"label": "4K 2160p · Chất lượng cao", "en": "4K 2160p · High quality", "crf": 18, "height": 2160},
}


def preset_settings(value: str) -> dict:
    if value not in EXPORT_PRESETS:
        raise ValueError("Unsupported export preset.")
    return dict(EXPORT_PRESETS[value])


def project_display_name(video) -> str:
    key = str(getattr(video, "project_key", "") or "")
    project = project_store.get_project(key) if key else None
    return str((project or {}).get("project_name") or getattr(video, "project_name", "")
               or Path(video.original_filename).stem)


def export_filename(name: str) -> str:
    try:
        stem = project_store.validate_new_project_name(str(name))
    except ValueError:
        stem = project_store.safe_project_name(str(name))[:120].rstrip(" .")
        if stem.split(".", 1)[0].upper() in project_store._WINDOWS_RESERVED_NAMES:
            stem = "project-" + stem
    return (stem or "project") + ".mp4"


def export_destination(video) -> Path:
    """Render workspace only. External export destinations are never stored here."""
    root = Path(video_store.get_video_dir(video.video_id))
    return owned_path(root / "temp" / "render.mp4", root)


def render_revision(video, *, workflow_mode: str | None = None) -> str:
    if video.project_type == "manual":
        from haizflow.pipeline.manual_tools import export_signature

        return export_signature(video, validate=False)
    from haizflow.schemas.video import VideoConfig

    ignored = {"project_name", "project_directory", "project_id", "project_key", "background_music_path", "review_approved",
               "gemini_translation_instructions", "gemini_translation_glossary", "gemini_translation_style"}
    config = {key: getattr(video, key, None) for key in VideoConfig.model_fields if key not in ignored}
    if workflow_mode is not None:
        config["mode"] = workflow_mode
    if not config.get("watermark_position"):
        config.pop("watermark_position", None)
    if config.get("watermark_moving", True):
        config.pop("watermark_moving", None)  # Preserve existing moving-watermark renders.
    from haizflow.services.gemini_context import signature_parts

    guidance = signature_parts(video)
    if guidance and any(guidance[1:3]):
        config["gemini_translation_guidance"] = guidance[1:3]
    if guidance and guidance[3] != "balanced":
        config["gemini_translation_style"] = guidance[3]
    if config.get("output_speed", 1.0) == 1.0:
        config.pop("output_speed", None)
    media = {key: manual_artifacts.file_state((video.files or {}).get(key)) for key in (
        "video_input", "srt_output", "voice_output", "background_music", "watermark_image", "watermark_video",
    )}
    return manual_artifacts.signature("managed-render-v4-bundled-regional-fonts", config, media,
        getattr(video, "original_subtitle_region_override", {}), getattr(video, "export_preset", "source"), video.checkpoints.get("render"))


def completed_render(video, *, verify: bool = True) -> dict | None:
    """Last completed render snapshot, independent of later editor/config changes.

    Social imports consume this immutable result, not a pipeline cache hit.
    Only the explicit active artifact is eligible; never infer a file from
    external export history or scan obsolete render directories.
    """
    if not video:
        return None
    signature = str((getattr(video, "active_artifacts", {}) or {}).get("export") or "")
    if not signature:
        return None
    try:
        record = (manual_artifacts.resolve if verify else manual_artifacts.peek)(video.video_id, "export", signature)
        if not record:
            return None
        path = record["resolved_outputs"].get("video")
        owned_path(path, video_store.get_video_dir(video.video_id))
        return record
    except (KeyError, OSError, RuntimeError, TypeError, ValueError):
        return None


def current_render(video, *, verify: bool = True) -> dict | None:
    """Current, intact pipeline result; never reuse outdated render settings."""
    try:
        if verify and video and video.project_type in {"single", "batch"}:
            observation = str(video.checkpoints.get("source_observation") or "")
            if observation:
                from haizflow.utils.file_observation import source_observation

                if source_observation((video.files or {}).get("video_input") or "") != observation:
                    return None
        record = completed_render(video, verify=verify)
        if not record:
            return None
        fingerprint = record.get("config_fingerprint")
        if fingerprint == render_revision(video):
            return record
        if video.project_type == "batch" and getattr(video, "status", "") == "done":
            # The review gate doesn't change an already completed render. Keep
            # both stored fingerprint variants valid without migrating old data.
            other_mode = "A" if getattr(video, "mode", "A") == "review" else "review"
            if fingerprint == render_revision(video, workflow_mode=other_mode):
                return record
        return None
    except (KeyError, OSError, RuntimeError, TypeError, ValueError):
        return None


def render_path(video, *, verify: bool = False) -> str:
    record = current_render(video, verify=verify)
    return str(record["resolved_outputs"]["video"]) if record else ""


def adopt_legacy_render(video) -> dict | None:
    """Copy, never move, a project-owned legacy result with a completion checkpoint.

    An external absolute path is deliberately not adopted. Missing files do not
    change the project status or write placeholder projects.
    """
    if not video or (getattr(video, "active_artifacts", {}) or {}).get("export"):
        return current_render(video)
    if video.project_type == "manual" or video.status != "done" or not video.checkpoints.get("render"):
        return None
    path = str((video.files or {}).get("final_video") or "")
    if not path:
        return None
    try:
        if not legacy_render_owned(video, path):
            return None
        if not manual_artifacts.file_state(path):
            return None
        from haizflow.utils.ffmpeg import validate_video_integrity

        validate_video_integrity(path)
        revision = render_revision(video)
        record = manual_artifacts.register_existing(video.video_id, "export", revision, {"video": path}, config_fingerprint=revision)
        if record:
            files = dict(video.files or {})
            files["final_video"] = record["resolved_outputs"]["video"]
            video_store.update_video(video.video_id, files=files)
        return record
    except (OSError, RuntimeError, ValueError):
        return None


def legacy_render_owned(video, path) -> bool:
    if video_store._is_inside(str(path), video_store.get_video_dir(video.video_id)):
        return True
    key = getattr(video, "project_key", "") or project_store.resolve_project_key(
        video.project_name, video.project_directory, video.project_type,
    )
    if not key:
        return False
    root = Path(project_store.project_root_for_key(key))
    try:
        candidate = owned_path(path, root)
        return (candidate.name in {"dubbed_video.mp4", "final.mp4", export_filename(video.project_name)}
                and (candidate.parent == root or video_store._is_inside(str(candidate), str(root / "exports"))))
    except (OSError, ValueError):
        return False


def validate_export_destination(destination, *, audio_only=False) -> Path:
    return _validate_export_destination(destination, ".wav" if audio_only else ".mp4")


def validate_batch_export_destinations(destinations) -> list[Path]:
    roots = _managed_export_roots()
    return [_validate_export_destination(target, ".mp4", roots) for target in destinations]


def _managed_export_roots() -> list[Path]:
    roots = [Path(project_store.project_root_for_record(record)) for record in project_store.list_projects()]
    roots.append(Path(video_store.LEGACY_VIDEO_WORKSPACES_DIR))
    return [root.resolve() for root in roots]


def _validate_export_destination(destination, extension: str, roots: list[Path] | None = None) -> Path:
    target = Path(str(destination))
    if not target.is_absolute() or target.suffix.casefold() != extension:
        raise ValueError(f"Choose an absolute {extension[1:].upper()} destination.")
    project_store.validate_new_project_name(target.name)
    if not target.parent.is_dir():
        raise FileNotFoundError("Export folder or drive is unavailable.")
    # Explicitly reject app-owned destinations, including another project's
    # root, junction aliases and legacy standalone video storage.
    resolved = target.resolve()
    for root in _managed_export_roots() if roots is None else roots:
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        raise ValueError("Choose an export location outside managed project storage. This keeps exports safe when deleting a project.")
    if target.exists() and not target.is_file():
        raise ValueError("Export destination is not a regular file.")
    return target


class ExportCancelled(Exception):
    pass


def destination_identity(destination) -> tuple | None:
    try:
        info = Path(destination).stat()
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    except FileNotFoundError:
        return None


@contextmanager
def render_lease(video, *, verify: bool = True):
    owner = "export-" + uuid.uuid4().hex
    signature = str((getattr(video, "active_artifacts", {}) or {}).get("export") or "")
    if not signature:
        raise FileNotFoundError("Render artifact needs to be rebuilt.")
    manual_artifacts.pin(video.video_id, "export", signature, owner)
    try:
        record = current_render(video, verify=verify)
        if not record:
            raise FileNotFoundError("Render artifact is missing, outdated or corrupted. Rebuild the result before exporting.")
        yield record
    finally:
        manual_artifacts.unpin(video.video_id, owner)


def _export_digest(path: Path, cancel: threading.Event, progress=None) -> str:
    """Verify the written copy without an uninterruptible large-file read."""
    digest = hashlib.sha256()
    size = path.stat().st_size
    done, last = 0, 94
    with path.open("rb") as stream:
        while True:
            if cancel.is_set():
                raise ExportCancelled("Export cancelled.")
            block = stream.read(4 * 1024 * 1024)
            if not block:
                break
            digest.update(block)
            done += len(block)
            value = min(99, 95 + round(done * 4 / max(1, size)))
            if progress and value > last:
                progress(value)
                last = value
    return digest.hexdigest()


def export_video(video, destination, *, overwrite: bool = False, cancel: threading.Event | None = None,
                 progress=None, expected_target=None, range_ms=None, ranges_ms=None, audio_only=False) -> str:
    """Verified, durable copy and same-filesystem atomic publication.

    Failure never changes pipeline status, checkpoints, or the internal render.
    A no-overwrite Windows rename also protects against a file created after
    the confirmation dialog. Existing output survives every pre-publication error.
    """
    if ranges_ms is not None and (range_ms is not None or getattr(video, "project_type", "") != "manual"):
        raise ValueError("Multiple result ranges require a Manual project.")
    if audio_only:
        if getattr(video, "project_type", "") != "manual":
            raise ValueError("Audio export requires a Manual project.")
        windows = ranges_ms if ranges_ms is not None else (range_ms,) if range_ms is not None else None
        return _export_editor_ranges(video, destination, windows, overwrite=overwrite, cancel=cancel,
                                    progress=progress, expected_target=expected_target, audio_only=True)
    if (range_ms is not None or ranges_ms is not None) and getattr(video, "project_type", "") == "manual":
        return _export_editor_ranges(video, destination, ranges_ms if ranges_ms is not None else (range_ms,), overwrite=overwrite,
                                    cancel=cancel, progress=progress, expected_target=expected_target)
    target = validate_export_destination(destination)
    if target.exists() and not overwrite:
        raise FileExistsError("Destination already exists; overwrite confirmation is required.")
    confirmed_target = expected_target if expected_target is not None else destination_identity(target)
    token = cancel or threading.Event()
    if token.is_set():
        raise ExportCancelled("Export cancelled.")
    temporary = None
    # A full copy verifies the source against its marker while streaming it.
    # Range rendering cannot do that, so retains the verified read lease.
    with render_lease(video, verify=range_ms is not None) as record:
        source = Path(record["resolved_outputs"]["video"])
        marker_path = manual_artifacts.artifact_directory(video.video_id, "export", record["signature"]) / "complete.json"
        expected_digest = json.loads(marker_path.read_text(encoding="utf-8"))["outputs"]["video"]["sha256"]
        source_identity = destination_identity(source)
        size = source.stat().st_size
        if source.resolve() == target.resolve() or (target.exists() and os.path.samefile(source, target)):
            raise ValueError("Cannot export onto the internal render artifact.")
        if shutil.disk_usage(target.parent).free < size + 8 * 1024**2:
            raise OSError(28, "Not enough free space for export.")
        try:
            handle, temporary = tempfile.mkstemp(prefix=".haizflow-export-", suffix=".partial.mp4", dir=target.parent)
            if range_ms is not None:
                os.close(handle)
                _render_range(source, Path(temporary), range_ms, video.export_preset, token, progress,
                              timeline_speed=getattr(video, "output_speed", 1.0))
                size = Path(temporary).stat().st_size
                digest_value = _export_digest(Path(temporary), token)
                copied = size
                expected_digest = digest_value
                with open(temporary, "rb+") as outgoing:
                    os.fsync(outgoing.fileno())
            else:
                digest, copied = hashlib.sha256(), 0
                last = -1
                with os.fdopen(handle, "wb") as outgoing, source.open("rb") as incoming:
                    while True:
                        if token.is_set():
                            raise ExportCancelled("Export cancelled.")
                        chunk = incoming.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        outgoing.write(chunk)
                        digest.update(chunk)
                        copied += len(chunk)
                        value = min(95, round(copied * 95 / size))
                        if progress and value > last:
                            progress(value)
                            last = value
                    outgoing.flush()
                    os.fsync(outgoing.fileno())
                digest_value = digest.hexdigest()
            if copied != size or digest_value != expected_digest:
                # Only damaged sources need a second read to invalidate the
                # manifest through the normal cache-verification path.
                current_render(video)
                raise OSError("Export verification failed.")
            if (_export_digest(Path(temporary), token, progress) != digest_value
                    or destination_identity(source) != source_identity
                    or not current_render(video, verify=False)):
                raise OSError("Export verification failed.")
            if token.is_set():
                raise ExportCancelled("Export cancelled.")
            validate_export_destination(target)  # Recheck ownership after a long copy.
            if overwrite:
                if destination_identity(target) != confirmed_target:
                    raise FileExistsError("Destination changed since replacement was confirmed. Choose it again.")
                os.replace(temporary, target)
            elif os.name == "nt":
                os.rename(temporary, target)  # Windows: fails if another file appeared.
            else:
                os.link(temporary, target)  # Atomic no-clobber publication on POSIX.
                os.unlink(temporary)
            temporary = None
        finally:
            if temporary is not None:
                from haizflow.services.temporary_cleanup import discard_file

                discard_file(temporary)
    if progress:
        progress(100)
    # History is informational only. A history write failure cannot undo a
    # verified export or turn a successful copy into a processing failure.
    history = {"path": str(target), "size": size, "sha256": digest_value, "exported_at": datetime.now(UTC).isoformat()}
    if range_ms is not None:
        history["range_ms"] = list(range_ms)
    try:
        video_store.update_video(video.video_id, export_history=[*(getattr(video, "export_history", []) or [])[-19:], history])
    except (OSError, RuntimeError, ValueError):
        pass
    return str(target)


def _export_editor_ranges(video, destination, windows, *, overwrite, cancel, progress, expected_target, audio_only=False):
    """Bounded composition with the same atomic user-output contract as full export."""
    from haizflow.services import editor_documents, result_segments

    target = validate_export_destination(destination, audio_only=True) if audio_only else validate_export_destination(destination)
    if target.exists() and not overwrite:
        raise FileExistsError(str(target))
    confirmed = expected_target if expected_target is not None else destination_identity(target)
    token = cancel or threading.Event()
    document = editor_documents.load(video.video_id)
    if document is None:
        raise ValueError("Editor document is unavailable.")
    if windows is None and audio_only:
        windows = ((0, document.sequence.duration_ms),)
    windows = result_segments.validate_export_ranges(windows, document.sequence.duration_ms)
    if token.is_set():
        raise ExportCancelled("Export cancelled.")
    owner = "segment-export-" + uuid.uuid4().hex
    owners = [owner]
    directory = None
    # Pin source and all active dependencies before using the snapshot; this
    # also prevents project deletion while a bounded render reads its media.
    try:
        manual_artifacts.pin_workspace(video.video_id, owner)
        for kind, signature in (video.active_artifacts or {}).items():
            if signature:
                dependency_owner = owner + ":" + kind
                manual_artifacts.pin(video.video_id, kind, signature, dependency_owner)
                owners.append(dependency_owner)
        revision_for = render_revision
        if audio_only:
            from haizflow.pipeline.manual_tools import audio_signature

            def revision_for(snapshot):
                return audio_signature(snapshot, validate=False), snapshot.output_speed

        revision = revision_for(video)
        directory = tempfile.mkdtemp(prefix=".haizflow-segment-", dir=target.parent)
        try:
            output = Path(directory) / ("mix.wav" if audio_only else "segment.mp4")
            if audio_only:
                from haizflow.pipeline.segment_export import render_audio_windows

                render_audio_windows(video, document, windows, output, token, progress)
            else:
                _render_video_windows(video, document, windows, output, token, progress)
            if token.is_set():
                raise ExportCancelled("Export cancelled.")
            if revision_for(video_store.get_video(video.video_id) or video) != revision:
                raise RuntimeError("Editor changed during export. Export the updated segment again.")
            size = output.stat().st_size
            digest = _export_digest(output, token)
            with output.open("rb+") as stream:
                os.fsync(stream.fileno())
            if token.is_set():
                raise ExportCancelled("Export cancelled.")
            if audio_only:
                validate_export_destination(target, audio_only=True)
            else:
                validate_export_destination(target)
            if overwrite:
                if destination_identity(target) != confirmed:
                    raise FileExistsError("Destination changed since replacement was confirmed.")
                os.replace(output, target)
            elif os.name == "nt":
                os.rename(output, target)
            else:
                os.link(output, target)
                output.unlink()
        finally:
            from haizflow.services.temporary_cleanup import discard_tree

            discard_tree(directory)
    finally:
        for pinned_owner in owners:
            manual_artifacts.unpin(video.video_id, pinned_owner)
    if progress:
        progress(100)
    try:
        history = {"path": str(target), "size": size, "sha256": digest,
                   "exported_at": datetime.now(UTC).isoformat()}
        history.update({"range_ms": list(windows[0])} if len(windows) == 1 else
                       {"ranges_ms": [list(window) for window in windows]})
        if audio_only:
            history["format"] = "wav"
        video_store.update_video(video.video_id, export_history=[*video.export_history[-19:], history])
    except (OSError, RuntimeError, ValueError):
        pass
    return str(target)


def _render_video_windows(video, document, windows, output, token, progress):
    from haizflow.pipeline.segment_export import render_segment

    lease = render_lease(video) if current_render(video, verify=False) else nullcontext(None)
    total = sum(end - start for start, end in windows)
    completed = 0
    parts = []
    join = len(windows) > 1
    with lease as verified:
        for index, window in enumerate(windows):
            part = output.parent / f"part-{index:02}.mp4" if join else output
            length = window[1] - window[0]
            callback = progress
            if progress and join:
                callback = lambda value, offset=completed, span=length: progress(
                    round(92 * (offset + span * min(100, value) / 100) / total)
                )
            if verified:
                _render_range(Path(verified["resolved_outputs"]["video"]), part, window,
                              video.export_preset, token, callback, timeline_speed=getattr(video, "output_speed", 1.0))
            else:
                # The compiler writes fixed-name audio, subtitle and source
                # intermediates. Shared staging would risk reusing stale files.
                destination = part
                if join:
                    work = output.parent / f"window-{index:02}"
                    work.mkdir()
                    destination = work / "segment.mp4"
                render_segment(video, document.model_copy(deep=True), window, destination, token, callback)
                if join:
                    os.replace(destination, part)
            parts.append(part)
            completed += length
    if join:
        if progress:
            progress(93)
        _join_result_parts(parts, output, token, video.export_preset)


def _join_result_parts(parts, output, token, preset):
    """Copy picture packets; encode one continuous audio track across the cuts."""
    from haizflow.utils.ffmpeg import _binary, validate_video_integrity

    manifest = output.with_suffix(".ffconcat")
    entries, durations, audio_present, video_formats = [], [], [], set()
    for part in parts:
        if token.is_set():
            raise ExportCancelled("Export cancelled.")
        metadata = subprocess.run([
            _binary("ffprobe"), "-v", "error", "-show_entries",
            "stream=codec_type,codec_name,duration,time_base,width,height,pix_fmt", "-of", "json", str(part),
        ], capture_output=True, check=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        streams = json.loads(metadata.stdout)["streams"]
        picture = next(stream for stream in streams if stream["codec_type"] == "video")
        duration = float(picture["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise RuntimeError("Result segment has no valid picture duration.")
        entries.append(f"file '{part.name}'\nduration {duration:.6f}\n")
        durations.append(duration)
        video_formats.add(tuple(picture.get(key) for key in ("codec_name", "time_base", "width", "height", "pix_fmt")))
        audio_present.append(any(stream["codec_type"] == "audio" for stream in streams))

    def command(copy_picture):
        inputs = ["-f", "concat", "-safe", "1", "-i", str(manifest)] if copy_picture else []
        filters, picture_labels, audio_labels = [], [], []
        input_index = int(copy_picture)
        for idx, (part, duration, has_audio) in enumerate(zip(parts, durations, audio_present)):
            if has_audio or not copy_picture:
                inputs.extend(["-i", str(part)])
                item_index = input_index
                input_index += 1
            if not copy_picture:
                picture_labels.append(f"[v{idx}]")
                filters.append(f"[{item_index}:v:0]format=yuv420p,setsar=1,settb=AVTB,setpts=PTS-STARTPTS[v{idx}]")
            if any(audio_present):
                audio_labels.append(f"[a{idx}]")
                if has_audio:
                    # Separate inputs respect AAC priming. Align to the picture
                    # duration rather than the padded MP4 container duration.
                    filters.append(f"[{item_index}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                                   f"apad,atrim=duration={duration:.6f},asetpts=PTS-STARTPTS[a{idx}]")
                else:
                    filters.append(f"anullsrc=r=48000:cl=stereo:d={duration:.6f}[a{idx}]")
        picture = ["-map", "0:v:0", "-c:v", "copy"]
        if not copy_picture:
            filters.append("".join(picture_labels) + f"concat=n={len(parts)}:v=1:a=0[picture]")
            picture = ["-map", "[picture]", "-c:v", "libx264", "-preset", "fast", "-crf",
                       str(preset_settings(preset)["crf"]), "-fps_mode", "vfr"]
        mix = []
        if audio_labels:
            filters.append("".join(audio_labels) + f"concat=n={len(parts)}:v=0:a=1[mix]")
            mix = ["-map", "[mix]", "-c:a", "aac", "-b:a", "192k"]
        return [_binary("ffmpeg"), "-nostdin", "-y", "-hide_banner", "-loglevel", "error", "-xerror",
                *inputs, *(["-filter_complex", ";".join(filters)] if filters else []), *picture, *mix,
                "-movflags", "+faststart", str(output)]

    error = ""
    if len(video_formats) == 1:
        manifest.write_text("ffconcat version 1.0\n" + "".join(entries), encoding="ascii")
        error = _run_join(command(True), token)
    if len(video_formats) != 1 or "non-monotonic dts" in error.lower():
        # Different encoders may reorder frames differently. Re-encode only the
        # already selected fragments, never the omitted footage or AI stages.
        error = _run_join(command(False), token)
    if error:
        raise RuntimeError(f"Could not join the kept segments: {error[-700:]}")
    if token.is_set():
        raise ExportCancelled("Export cancelled.")
    validate_video_integrity(str(output))


def _run_join(command, token):
    if token.is_set():
        raise ExportCancelled("Export cancelled.")
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        try:
            while not token.is_set():
                try:
                    _, error = process.communicate(timeout=.15)
                    return (error or f"FFmpeg exited with status {process.returncode}") if process.returncode else ""
                except subprocess.TimeoutExpired:
                    continue
            else:
                raise ExportCancelled("Export cancelled.")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def _render_range(source, output, range_ms, preset, token, progress, *, timeline_speed: float = 1.0):
    """Frame-accurate cut of the immutable composed render; never run AI."""
    from haizflow.pipeline.render import _ffmpeg_progress_fraction
    from haizflow.utils.ffmpeg import (
        _binary, get_video_dimensions, get_video_duration, mark_video_encoder_failed,
        preferred_export_encoder, validate_video_integrity,
    )

    start, end = range_ms
    speed = float(timeline_speed)
    if not math.isfinite(speed) or not .25 <= speed <= 3:
        raise ValueError("Output speed must be between 0.25x and 3x.")
    if (not isinstance(start, int) or not isinstance(end, int) or start < 0
            or end - start < 80 or end / (1000 * speed) > get_video_duration(str(source)) + .1):
        raise ValueError("Invalid result segment boundaries.")
    if token.is_set():
        raise ExportCancelled("Export cancelled.")
    # Editor coordinates stay on the original sequence clock. The cached
    # composed render is already sped up/slowed down, including its audio.
    rendered_start = start / (1000 * speed)
    duration = (end - start) / (1000 * speed)
    meter = output.with_name("segment.progress")
    process = None
    encoder, encoder_args = preferred_export_encoder(preset_settings(preset)["crf"],
        dimensions=get_video_dimensions(str(source)), duration=duration)
    attempts = [(encoder, encoder_args)]
    if encoder != "libx264":
        attempts.append(("libx264", ["-preset", "fast", "-crf", str(preset_settings(preset)["crf"])]))
    previous = -1
    try:
        for encoder, encoder_args in attempts:
            if token.is_set():
                raise ExportCancelled("Export cancelled.")
            # A failed hardware pass must not leave stale progress for fallback.
            meter.unlink(missing_ok=True)
            process = subprocess.Popen([
                _binary("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
                "-progress", str(meter), "-stats_period", "0.2", "-nostats",
                "-ss", str(rendered_start), "-i", str(source), "-t", str(duration),
                "-map", "0:v:0", "-map", "0:a:0?", "-c:v", encoder, *encoder_args, "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(output),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            while True:
                if token.is_set():
                    raise ExportCancelled("Export cancelled.")
                try:
                    _stdout, error = process.communicate(timeout=0.15)
                    break
                except subprocess.TimeoutExpired:
                    try:
                        fraction = _ffmpeg_progress_fraction(meter.read_text(encoding="utf-8"), duration)
                    except (OSError, UnicodeError):
                        fraction = None
                    value = min(95, round(max(0, fraction or 0) * 95))
                    if progress and value > previous:
                        previous = value
                        progress(value)
            if process.returncode == 0:
                break
            if not token.is_set():
                mark_video_encoder_failed(encoder)
        if process.returncode:
            raise RuntimeError(f"Could not export result segment: {error[-900:]}")
        validate_video_integrity(str(output))
        if abs(get_video_duration(str(output)) - duration) > 0.25:
            raise RuntimeError("Exported result segment duration does not match its timeline.")
    finally:
        if process and process.poll() is None:
            process.terminate()
            try:
                process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
        from haizflow.services.temporary_cleanup import discard_file

        discard_file(meter)


def batch_filename(video) -> str:
    if name := str(getattr(video, "export_name", "") or "").strip():
        return export_filename(name)
    return export_filename(f"{project_store.safe_project_name(Path(video.original_filename).stem)[:70]}--{video.video_id[:12]}")


def suggested_export_filename(video) -> str:
    return batch_filename(video) if video.project_type == "batch" else export_filename(project_display_name(video))


def output_dimensions(width: int, height: int, preset: str) -> tuple[int, int]:
    limit = int(preset_settings(preset)["height"])
    if width <= 0 or height <= 0:
        raise ValueError("Cannot determine export dimensions.")
    scale = min(1.0, limit / min(width, height), limit * 16 / 9 / max(width, height)) if limit else 1.0
    return max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2)


def export_transform(width: int, height: int, preset: str, speed: float) -> dict:
    """Final transform applied AFTER timed captions, watermark and OCR layers."""
    speed = float(speed)
    if not math.isfinite(speed) or not 0.25 <= speed <= 3.0:
        raise ValueError("Output speed must be between 0.25x and 3x.")
    target = output_dimensions(width, height, preset)
    filters = []
    if target != (width, height):
        filters.append(f"scale={target[0]}:{target[1]}:flags=lanczos")
    audio = []
    if speed != 1.0:
        from haizflow.pipeline.audio_timeline import _atempo_filters

        filters.append(f"setpts=(PTS-STARTPTS)/{speed:.6f}")
        audio = [f"asetpts=PTS-STARTPTS,{_atempo_filters(speed)}"]
    return {"video": filters, "audio": audio, "dimensions": target, "speed": speed}
