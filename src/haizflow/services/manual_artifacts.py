"""Signature-addressed artifact storage for non-linear Manual projects."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from functools import wraps
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from haizflow.core.storage_policy import (
    MANUAL_GLOBAL_SOFT_LIMIT_BYTES,
    MANUAL_PROJECT_SOFT_LIMIT_BYTES,
    MINIMUM_OPERATIONAL_FREE_BYTES,
)
from haizflow.services import video_store
from haizflow.core.storage_ownership import is_reparse, managed_storage_guard, owned_path, safe_tree

MANIFEST_SCHEMA_VERSION = 1
PROJECT_SOFT_LIMIT_BYTES = MANUAL_PROJECT_SOFT_LIMIT_BYTES
GLOBAL_SOFT_LIMIT_BYTES = MANUAL_GLOBAL_SOFT_LIMIT_BYTES
MINIMUM_FREE_BYTES = MINIMUM_OPERATIONAL_FREE_BYTES
STALE_PARTIAL_AGE_SECONDS = 24 * 60 * 60

ARTIFACT_KINDS = {
    "source_audio",
    "separation",
    "recognition",
    "translation",
    "subtitle_document",
    "ocr_region",
    "visual_proxy",
    "tts_clip",
    "tts_manifest",
    "audio_mix",
    "export",
}

_CACHE_DIRECTORIES = {
    "source_audio": "source-audio",
    "separation": "separation",
    "recognition": "recognition",
    "translation": "translation",
    "subtitle_document": "subtitles",
    "ocr_region": "ocr",
    "visual_proxy": "visual",
    "tts_clip": "voice/clips",
    "tts_manifest": "voice/manifests",
    "audio_mix": "audio",
    "export": "export",
}

# Immutable artifact files are validated repeatedly while QML asks for tool
# state.  Cache a successful digest by file identity so a large preview/export
# is not re-read on every binding evaluation.  A size or mtime change creates a
# different key and therefore forces a fresh checksum.
# One-use producer verification receipts, not a permanent checksum cache.
# Windows can report identical write times for rapid same-size rewrites.
_VALIDATED_DIGESTS: dict[tuple, bool] = {}
_PRESENTATION_BATCH = threading.local()


def presentation_batch(function):
    """Reuse structural observations within one GUI state evaluation only.

    No persistent validity cache: a later call always sees filesystem changes.
    Worker checksum validation is deliberately excluded from this scope.
    """
    @wraps(function)
    def evaluate(*args, **kwargs):
        if getattr(_PRESENTATION_BATCH, "records", None) is not None:
            return function(*args, **kwargs)
        _PRESENTATION_BATCH.records = {}
        try:
            return function(*args, **kwargs)
        finally:
            del _PRESENTATION_BATCH.records
    return evaluate
_MANIFEST_LOCKS: dict[str, threading.RLock] = {}
_MANIFEST_LOCKS_GUARD = threading.Lock()
_STAGING_LEASES: set[str] = set()
_STAGING_LEASES_GUARD = threading.Lock()
_RUNTIME_PINS: dict[tuple[str, str], str] = {}
_RUNTIME_PIN_ROOTS: dict[tuple[str, str], str] = {}
_RUNTIME_PINS_GUARD = threading.Lock()
_MAINTENANCE_GUARD = threading.Lock()
_GLOBAL_PRUNE_TIMER: threading.Timer | None = None
_LAST_GLOBAL_PRUNE = -float("inf")
_GLOBAL_PRUNE_INTERVAL = 30.0
_LOG = logging.getLogger(__name__)


def _manifest_lock(video_id: str) -> threading.RLock:
    with _MANIFEST_LOCKS_GUARD:
        return _MANIFEST_LOCKS.setdefault(str(video_id), threading.RLock())


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def signature(*values: Any) -> str:
    payload = json.dumps(values, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def file_state(path: str | os.PathLike[str] | None) -> dict[str, Any] | None:
    if not path:
        return None
    candidate = Path(path).resolve()
    try:
        stat = candidate.stat()
    except OSError:
        return None
    if not candidate.is_file() or stat.st_size <= 0:
        return None
    return {"path": str(candidate), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def cache_root(video_id: str) -> Path:
    owner = Path(video_store.get_video_dir(video_id))
    return owned_path(owner / "cache" / "manual", owner)


def manifest_path(video_id: str) -> Path:
    return cache_root(video_id) / "manifest.json"


def _empty_manifest() -> dict[str, Any]:
    return {"schema_version": MANIFEST_SCHEMA_VERSION, "artifacts": {}}


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        # Antivirus/indexing on Windows can hold the destination for a few
        # milliseconds. Retrying the atomic replace avoids failing an entire
        # TTS job for a transient sharing violation while preserving the old
        # valid manifest until replacement succeeds.
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt >= 5:
                    raise
                time.sleep(0.025 * (attempt + 1))
    except Exception:
        try:
            os.remove(temporary)
        except FileNotFoundError:
            pass
        raise


def load_manifest(video_id: str) -> dict[str, Any]:
    path = manifest_path(video_id)
    if not path.is_file():
        return _empty_manifest()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _empty_manifest()
    if not isinstance(payload, dict) or not isinstance(payload.get("artifacts"), dict):
        return _empty_manifest()
    payload["schema_version"] = MANIFEST_SCHEMA_VERSION
    return payload


def _save_manifest(video_id: str, payload: dict[str, Any]) -> None:
    payload["schema_version"] = MANIFEST_SCHEMA_VERSION
    _write_json_atomic(manifest_path(video_id), payload)


def artifact_id(kind: str, artifact_signature: str) -> str:
    if kind not in ARTIFACT_KINDS:
        raise ValueError(f"Unsupported Manual artifact kind: {kind}")
    return f"{kind}:{artifact_signature}"


def artifact_directory(video_id: str, kind: str, artifact_signature: str) -> Path:
    if kind not in _CACHE_DIRECTORIES:
        raise ValueError(f"Unsupported Manual artifact kind: {kind}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", str(artifact_signature)):
        raise ValueError("Unsafe artifact signature.")
    root = cache_root(video_id)
    return owned_path(root / _CACHE_DIRECTORIES[kind] / artifact_signature, root)


def create_staging_directory(video_id: str, kind: str) -> Path:
    parent = cache_root(video_id) / _CACHE_DIRECTORIES[kind]
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".partial-", dir=parent)).resolve()
    with _STAGING_LEASES_GUARD:
        _STAGING_LEASES.add(str(staging))
    _write_json_atomic(
        staging / ".lease.json",
        {"pid": os.getpid(), "created_at": _now(), "video_id": str(video_id), "kind": str(kind)},
    )
    return staging


def release_staging_directory(path: str | os.PathLike[str]) -> None:
    """Release one in-process staging lease after publish or cleanup."""
    try:
        normalized = str(Path(path).resolve())
    except (OSError, RuntimeError, ValueError):
        normalized = str(path)
    with _STAGING_LEASES_GUARD:
        _STAGING_LEASES.discard(normalized)
    try:
        (Path(normalized) / ".lease.json").unlink(missing_ok=True)
    except OSError:
        pass


def discard_staging_directory(path: str | os.PathLike[str]) -> None:
    """End a producer's lease even if Windows defers partial-file cleanup."""
    try:
        shutil.rmtree(path, ignore_errors=True)
    finally:
        release_staging_directory(path)


def _is_live_staging(path: Path) -> bool:
    normalized = str(path.resolve())
    with _STAGING_LEASES_GUARD:
        missing = {candidate for candidate in _STAGING_LEASES if not Path(candidate).exists()}
        _STAGING_LEASES.difference_update(missing)
        if normalized in _STAGING_LEASES:
            return True
    lease_path = path / ".lease.json"
    try:
        lease = json.loads(lease_path.read_text(encoding="utf-8"))
        age = max(0.0, time.time() - lease_path.stat().st_mtime)
        pid = int(lease.get("pid") or 0)
        if pid <= 0 or age >= STALE_PARTIAL_AGE_SECONDS:
            return False
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return False


def _remove_abandoned_staging(root: Path, *, include_recent: bool = False) -> int:
    """Remove only staging directories that are not leased by a live operation."""
    removed = 0
    now = time.time()
    for partial in root.rglob(".partial-*"):
        try:
            owned_path(partial, root)
            safe_tree(partial)
        except (OSError, ValueError):
            continue
        if not partial.is_dir() or _is_live_staging(partial):
            continue
        try:
            age = max(0.0, now - partial.stat().st_mtime)
        except OSError:
            continue
        if not include_recent and age < STALE_PARTIAL_AGE_SECONDS:
            continue
        try:
            size = sum(item.stat().st_size for item in partial.rglob("*") if item.is_file())
        except OSError:
            size = 0
        shutil.rmtree(partial, ignore_errors=True)
        if not partial.exists():
            removed += size
    return removed


def _sha256(path: Path, check_cancelled: Callable[[], None] | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            if check_cancelled is not None:
                check_cancelled()
            digest.update(block)
    return digest.hexdigest()


def _file_identity(stat) -> tuple:
    # Reading a file can update atime; it is not evidence of changed content.
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _digest_key(path: Path, stat, digest: str) -> tuple:
    return (str(path), *_file_identity(stat), digest)


def _remember_digest(path: Path, stat, digest: str) -> None:
    if len(_VALIDATED_DIGESTS) >= 4096:
        _VALIDATED_DIGESTS.clear()
    _VALIDATED_DIGESTS[_digest_key(path, stat, digest)] = True


def _has_expected_digest(path: Path, expected_size: int, expected_digest: str) -> bool:
    try:
        stat = path.stat()
    except OSError:
        return False
    if stat.st_size != expected_size:
        return False
    key = _digest_key(path, stat, expected_digest)
    if _VALIDATED_DIGESTS.pop(key, False):
        return True
    if _sha256(path) != expected_digest or _file_identity(path.stat()) != _file_identity(stat):
        return False
    return True


def _output_records(
    directory: Path, relative_outputs: dict[str, str], check_cancelled: Callable[[], None] | None = None,
) -> tuple[dict[str, str], dict[str, Any], int]:
    outputs: dict[str, str] = {}
    checksums: dict[str, Any] = {}
    total_size = 0
    for name, relative in relative_outputs.items():
        candidate = (directory / relative).resolve()
        if not candidate.is_relative_to(directory.resolve()):
            raise ValueError(f"Artifact output escapes its cache directory: {relative}")
        if not candidate.is_file() or candidate.stat().st_size <= 0:
            raise FileNotFoundError(f"Manual artifact output is missing or empty: {candidate}")
        before = candidate.stat()
        size = before.st_size
        digest = _sha256(candidate, check_cancelled) if check_cancelled is not None else _sha256(candidate)
        if _file_identity(candidate.stat()) != _file_identity(before):
            raise RuntimeError("Artifact output changed while being verified.")
        _remember_digest(candidate, before, digest)
        outputs[name] = relative.replace("\\", "/")
        checksums[name] = {"size": size, "sha256": digest}
        total_size += size
    return outputs, checksums, total_size


def _replace_cache_directory(source: Path, destination: Path) -> None:
    """Retry only transient Windows filesystem contention, retaining atomicity."""
    for attempt in range(6):
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 145} and not isinstance(exc, PermissionError):
                raise
            if attempt == 5:
                raise RuntimeError("Không thể cập nhật cache vì tệp đang được sử dụng. Hãy dừng xem trước rồi thử lại.") from exc
            time.sleep(0.025 * (attempt + 1))


def publish(
    video_id: str,
    kind: str,
    artifact_signature: str,
    staging_directory: str | os.PathLike[str],
    relative_outputs: dict[str, str],
    *,
    inputs: Iterable[str] = (),
    config_fingerprint: str = "",
    activate_artifact: bool = True,
    check_cancelled: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Atomically publish a complete cache directory and optionally activate it."""
    staging = Path(staging_directory).resolve()
    final = artifact_directory(video_id, kind, artifact_signature).resolve()
    expected_parent = final.parent.resolve()
    if staging.parent != expected_parent or not staging.name.startswith(".partial-"):
        raise ValueError("Manual artifact staging directory is not owned by the target cache.")
    outputs, checksums, total_size = _output_records(staging, relative_outputs, check_cancelled)
    if check_cancelled is not None:
        check_cancelled()
    marker = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "kind": kind,
        "signature": artifact_signature,
        "outputs": checksums,
    }
    _write_json_atomic(staging / "complete.json", marker)
    try:
        (staging / ".lease.json").unlink(missing_ok=True)
    except OSError:
        pass
    timestamp = _now()
    record = {
        "artifact_id": artifact_id(kind, artifact_signature),
        "kind": kind,
        "signature": artifact_signature,
        "status": "complete",
        "inputs": list(inputs),
        "config_fingerprint": config_fingerprint,
        "outputs": outputs,
        "created_at": timestamp,
        "last_accessed_at": timestamp,
        "size_bytes": total_size,
        "error": "",
    }
    from haizflow.services.processing_runs import publication_owner, published

    run_id = publication_owner(video_id, record["artifact_id"])
    if run_id:
        record["processing_run_id"] = run_id
    retired = None
    try:
        # Same order as cache maintenance: readers/GC cannot observe a new
        # directory with an old manifest, or delete it before it is activated.
        with _manifest_lock(video_id), managed_storage_guard:
            if check_cancelled is not None:
                check_cancelled()
            existing_outputs = _validated_outputs(video_id, record) if final.exists() else None
            existing_valid = existing_outputs is not None and all(
                _has_expected_digest(final / outputs[name], int(checksums[name]["size"]),
                                     str(checksums[name]["sha256"])) for name in outputs
            )
            if existing_valid:
                shutil.rmtree(staging, ignore_errors=True)
            else:
                if final.exists():
                    with _RUNTIME_PINS_GUARD:
                        pinned = any(identifier == str(video_id) and key == record["artifact_id"]
                                     for (identifier, _), key in _RUNTIME_PINS.items())
                    if pinned:
                        raise RuntimeError("Cache đang được xem trước hoặc xuất. Hãy dừng tác vụ đó rồi thử lại.")
                    safe_tree(final)
                    retired = final.with_name(f".partial-replaced-{uuid.uuid4().hex}")
                    _replace_cache_directory(final, retired)
                try:
                    verified = {
                        name: (staging / relative).stat()
                        for name, relative in outputs.items()
                    }
                    _replace_cache_directory(staging, final)
                    for name, relative in outputs.items():
                        before = verified[name]
                        digest = str(checksums[name]["sha256"])
                        target = final / relative
                        # Reuse only the verification of this exact unchanged
                        # file moved on the same filesystem, never a copy or
                        # an existing destination with similar timestamps.
                        if _VALIDATED_DIGESTS.pop(_digest_key(staging / relative, before, digest), False):
                            try:
                                unchanged = _file_identity(target.stat()) == _file_identity(before)
                            except OSError:
                                # Digest reuse is optional. Let the full verifier
                                # report a sharing/permission failure with its real
                                # path and OS code instead of escaping this fast path.
                                unchanged = False
                            if unchanged:
                                _remember_digest(target, before, digest)
                except Exception:
                    if retired is not None and not final.exists():
                        _replace_cache_directory(retired, final)
                        retired = None
                    raise
            validation_errors: list[str] = []
            resolved_outputs = _validated_outputs(video_id, record, validation_errors=validation_errors)
            if resolved_outputs is None:
                detail = "; ".join(validation_errors) or "No verified outputs"
                message = f"Cache verification failed: kind={kind}, directory={final}, {detail}"
                _LOG.error(message)
                try:
                    video_store.log_to_video(video_id, message, level="ERROR", component="CACHE")
                except OSError:
                    _LOG.warning("Could not write cache verification diagnostics", exc_info=True)
                raise RuntimeError("Không thể xác minh cache vừa tạo. Hãy thử lại bước xử lý.")
            manifest = load_manifest(video_id)
            manifest["artifacts"][record["artifact_id"]] = record
            _save_manifest(video_id, manifest)
            video = video_store.get_video(video_id)
            if video and activate_artifact:
                references = dict(getattr(video, "active_artifacts", {}) or {})
                references[kind] = artifact_signature
                video_store.update_video(video_id, active_artifacts=references)
            published(video_id, record["artifact_id"])
            return {**record, "resolved_outputs": resolved_outputs}
    finally:
        release_staging_directory(staging)
        if retired is not None and not _remove_inactive_directory(retired):
            # An old Windows handle must not invalidate the new good result.
            # The normal abandoned-partial maintenance will retry cleanup.
            _LOG.info("Manual cache retirement deferred: kind=%s", kind)


def _validated_outputs(
    video_id: str, record: dict[str, Any], *, validation_errors: list[str] | None = None,
) -> dict[str, str] | None:
    # owned_path permits a mapped user-selected parent, but returns its lexical
    # spelling. Compare children against the same physical root, not an alias
    # against a resolved path. artifact_directory has already rejected redirects
    # inside the managed owner; resolving here does not weaken that policy.
    directory = artifact_directory(
        video_id, str(record.get("kind") or ""), str(record.get("signature") or ""),
    ).resolve()

    def reject(reason: str, path: Path, error: Exception | None = None) -> None:
        if validation_errors is not None:
            os_error = error if isinstance(error, OSError) else getattr(error, "__cause__", None)
            codes = (f", errno={os_error.errno}, winerror={getattr(os_error, 'winerror', None)}"
                     if isinstance(os_error, OSError) else "")
            validation_errors.append(f"{reason}{codes}; path_length={len(str(path))}, path={path}")

    marker_path = directory / "complete.json"
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        reject(f"Cannot read completion marker: {exc!r}", marker_path, exc)
        return None
    if not isinstance(marker, dict):
        reject("Invalid completion marker", marker_path)
        return None
    marker_outputs = marker.get("outputs")
    if (not isinstance(marker_outputs, dict) or marker.get("kind") != record.get("kind")
            or marker.get("signature") != record.get("signature")):
        reject("Completion marker does not match artifact", marker_path)
        return None
    resolved: dict[str, str] = {}
    for name, relative in (record.get("outputs") or {}).items():
        metadata = marker_outputs.get(name)
        try:
            candidate = owned_path(directory / str(relative), directory)
        except (OSError, ValueError) as exc:
            reject(f"Cannot access owned output: {exc!r}", directory / str(relative), exc)
            return None
        if not isinstance(metadata, dict) or not candidate.is_relative_to(directory):
            reject("Missing output metadata or invalid containment", candidate)
            return None
        try:
            if not _has_expected_digest(
                candidate,
                int(metadata.get("size") or -1),
                str(metadata.get("sha256") or ""),
            ):
                # Include a real filesystem error when available. Previously a
                # stat failure (long path, permissions, missing file) was hidden
                # behind the same generic message as a checksum mismatch.
                info = candidate.stat()
                reject(
                    f"Output size/checksum mismatch (actual_size={info.st_size}, expected_size={metadata.get('size')})",
                    candidate,
                )
                return None
        except (OSError, TypeError, ValueError) as exc:
            reject(f"Cannot verify output: {exc!r}", candidate, exc)
            return None
        resolved[str(name)] = str(candidate)
    return resolved or None


def resolve(video_id: str, kind: str, artifact_signature: str) -> dict[str, Any] | None:
    key = artifact_id(kind, artifact_signature)
    with _manifest_lock(video_id):
        manifest = load_manifest(video_id)
        record = manifest["artifacts"].get(key)
        if not isinstance(record, dict) or record.get("status") != "complete":
            return None
        outputs = _validated_outputs(video_id, record)
        if outputs is None:
            record["status"] = "invalid"
            record["error"] = "Cached files are missing or corrupted."
            manifest["artifacts"][key] = record
            _save_manifest(video_id, manifest)
            return None
        return {**record, "resolved_outputs": outputs}


def resolve_many(video_id: str, kind: str, signatures: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Verify sentence caches against one manifest snapshot, not N JSON reads."""
    resolved = {}
    changed = False
    with _manifest_lock(video_id):
        manifest = load_manifest(video_id)
        for artifact_signature in dict.fromkeys(signatures):
            if not artifact_signature:
                continue
            key = artifact_id(kind, artifact_signature)
            record = manifest["artifacts"].get(key)
            if not isinstance(record, dict) or record.get("status") != "complete":
                continue
            outputs = _validated_outputs(video_id, record)
            if outputs is None:
                record["status"] = "invalid"
                record["error"] = "Cached files are missing or corrupted."
                changed = True
            else:
                resolved[artifact_signature] = {**record, "resolved_outputs": outputs}
        if changed:
            _save_manifest(video_id, manifest)
    return resolved


def peek(video_id: str, kind: str, artifact_signature: str) -> dict[str, Any] | None:
    observations = getattr(_PRESENTATION_BATCH, "records", None)
    key = (video_id, kind, artifact_signature)
    if observations is not None and key in observations:
        return observations[key]
    result = _peek_structure(video_id, kind, artifact_signature)
    if observations is not None:
        observations[key] = result
    return result


def _peek_structure(video_id: str, kind: str, artifact_signature: str) -> dict[str, Any] | None:
    """Inspect a completed artifact without hashing media on the caller thread.

    QML asks for Manual tool state while a workspace is being constructed.
    Calling :func:`resolve` there can checksum a full export, Demucs stems and
    every TTS clip before Qt has painted its first frame.  ``peek`` performs
    the structural checks needed for presentation (manifest, completion
    marker, path containment, existence and byte size) but deliberately leaves
    cryptographic verification to the worker that consumes the artifact.

    This is never used to publish or execute cached data, so a same-size file
    corruption still gets rejected by the normal ``resolve`` path before use.
    """
    if not artifact_signature:
        return None
    key = artifact_id(kind, artifact_signature)
    with _manifest_lock(video_id):
        manifest = load_manifest(video_id)
        record = manifest["artifacts"].get(key)
        if not isinstance(record, dict) or record.get("status") != "complete":
            return None
        directory = artifact_directory(video_id, kind, artifact_signature).resolve()
        try:
            marker = json.loads((directory / "complete.json").read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        if (
            not isinstance(marker, dict)
            or marker.get("kind") != kind
            or marker.get("signature") != artifact_signature
            or not isinstance(marker.get("outputs"), dict)
        ):
            return None
        resolved: dict[str, str] = {}
        validated_parents: set[Path] = set()
        for name, relative in (record.get("outputs") or {}).items():
            metadata = marker["outputs"].get(name)
            try:
                candidate = Path(os.path.abspath(directory / str(relative)))
                # Validate each shared parent once, not once per voice clip.
                # A separate leaf check still rejects every symlink/junction.
                candidate.relative_to(directory)
                if candidate.parent not in validated_parents:
                    owned_path(candidate.parent, directory, allow_root=True)
                    validated_parents.add(candidate.parent)
                if is_reparse(candidate):
                    return None
                if not isinstance(metadata, dict):
                    return None
                info = candidate.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_size != int(metadata.get("size") or -1):
                    return None
            except (OSError, TypeError, ValueError):
                return None
            resolved[str(name)] = str(candidate)
        return {**record, "resolved_outputs": resolved} if resolved else None


def active(video_or_id: Any, kind: str) -> dict[str, Any] | None:
    video = video_store.get_video(video_or_id) if isinstance(video_or_id, str) else video_or_id
    if not video:
        return None
    signature_value = str((getattr(video, "active_artifacts", {}) or {}).get(kind) or "")
    return resolve(video.video_id, kind, signature_value) if signature_value else None


def peek_active(video_or_id: Any, kind: str) -> dict[str, Any] | None:
    """Return the active artifact using the non-blocking presentation check."""
    video = video_store.get_video(video_or_id) if isinstance(video_or_id, str) else video_or_id
    if not video:
        return None
    signature_value = str((getattr(video, "active_artifacts", {}) or {}).get(kind) or "")
    return peek(video.video_id, kind, signature_value) if signature_value else None


def activate(video_id: str, kind: str, artifact_signature: str) -> None:
    with _manifest_lock(video_id):
        video = video_store.get_video(video_id)
        if not video:
            return
        manifest = load_manifest(video_id)
        key = artifact_id(kind, artifact_signature)
        record = manifest["artifacts"].get(key)
        if isinstance(record, dict):
            record["last_accessed_at"] = _now()
            manifest["artifacts"][key] = record
            _save_manifest(video_id, manifest)
        references = dict(getattr(video, "active_artifacts", {}) or {})
        references[kind] = artifact_signature
        video_store.update_video(video_id, active_artifacts=references)


def deactivate(video_id: str, kinds: Iterable[str]) -> None:
    """Detach current variants without deleting reusable cache files."""
    normalized = {str(kind) for kind in kinds if str(kind) in ARTIFACT_KINDS}
    if not normalized:
        return
    with _manifest_lock(video_id):
        video = video_store.get_video(video_id)
        if not video:
            return
        references = dict(getattr(video, "active_artifacts", {}) or {})
        changed = False
        for kind in normalized:
            changed = references.pop(kind, None) is not None or changed
        if changed:
            video_store.update_video(video_id, active_artifacts=references)


def pin(video_id: str, kind: str, artifact_signature: str, owner: str) -> None:
    """Pin one immutable artifact while a runtime consumer has it open."""
    key = artifact_id(kind, artifact_signature)
    directory = artifact_directory(video_id, kind, artifact_signature)
    root = str(Path(video_store.get_video_dir(video_id)).absolute())
    with managed_storage_guard, _RUNTIME_PINS_GUARD:
        if not directory.is_dir():
            raise FileNotFoundError("Managed artifact is unavailable.")
        identifier = (str(video_id), str(owner))
        _RUNTIME_PINS[identifier] = key
        _RUNTIME_PIN_ROOTS[identifier] = root


def unpin(video_id: str, owner: str) -> None:
    with _RUNTIME_PINS_GUARD:
        _RUNTIME_PINS.pop((str(video_id), str(owner)), None)
        _RUNTIME_PIN_ROOTS.pop((str(video_id), str(owner)), None)


def pin_workspace(video_id: str, owner: str) -> None:
    """Protect source-only consumers before any output artifact exists."""
    root = Path(video_store.get_video_dir(video_id)).absolute()
    with managed_storage_guard, _RUNTIME_PINS_GUARD:
        if not root.is_dir():
            raise FileNotFoundError("Video workspace is unavailable.")
        key = (str(video_id), str(owner))
        _RUNTIME_PINS[key] = "workspace"
        _RUNTIME_PIN_ROOTS[key] = str(root)


def has_runtime_pins(video_id: str) -> bool:
    with _RUNTIME_PINS_GUARD:
        return any(identifier == str(video_id) for identifier, _owner in _RUNTIME_PINS)


def assert_root_idle(root) -> None:
    with _RUNTIME_PINS_GUARD:
        roots = [path for key, path in _RUNTIME_PIN_ROOTS.items() if key in _RUNTIME_PINS]
    for path in roots:
        try:
            owned_path(path, root)
        except ValueError:
            continue
        raise RuntimeError("Managed video is in use by export or social import. Wait or cancel that task before deleting.")
    with _STAGING_LEASES_GUARD:
        _STAGING_LEASES.difference_update(
            candidate for candidate in tuple(_STAGING_LEASES) if not Path(candidate).exists()
        )
        staging = list(_STAGING_LEASES)
    for path in staging:
        try:
            owned_path(path, root)
        except ValueError:
            continue
        raise RuntimeError("Project artifacts are being produced. Wait or cancel the worker before deleting.")


def register_existing(
    video_id: str,
    kind: str,
    artifact_signature: str,
    paths: dict[str, str],
    *,
    inputs: Iterable[str] = (),
    config_fingerprint: str = "legacy",
    activate_artifact: bool = True,
    check_cancelled: Callable[[], None] | None = None,
) -> dict[str, Any] | None:
    """Copy a verified legacy output into the new immutable cache."""
    if check_cancelled is not None:
        check_cancelled()
    if not paths or any(file_state(path) is None for path in paths.values()):
        return None
    existing = resolve(video_id, kind, artifact_signature)
    if existing:
        if activate_artifact:
            activate(video_id, kind, artifact_signature)
        return existing
    staging = create_staging_directory(video_id, kind)
    relatives: dict[str, str] = {}
    try:
        for name, source in paths.items():
            suffix = Path(source).suffix or ".bin"
            relative = f"{name}{suffix}"
            destination = staging / relative
            if kind == "export":
                if check_cancelled is not None:
                    # Long Auto renders must remain stoppable during their
                    # final cache copy, not just while FFmpeg is encoding.
                    with Path(source).open("rb") as incoming, destination.open("wb") as outgoing:
                        while True:
                            check_cancelled()
                            block = incoming.read(1024 * 1024)
                            if not block:
                                break
                            outgoing.write(block)
                    shutil.copystat(source, destination)
                else:
                    shutil.copy2(source, destination)  # Independent from editable legacy output.
            else:
                try:
                    os.link(source, destination)
                except OSError:
                    shutil.copy2(source, destination)
            relatives[name] = relative
        if check_cancelled is not None:
            check_cancelled()
        return publish(
            video_id,
            kind,
            artifact_signature,
            staging,
            relatives,
            inputs=inputs,
            config_fingerprint=config_fingerprint,
            activate_artifact=activate_artifact,
        )
    finally:
        release_staging_directory(staging)
        shutil.rmtree(staging, ignore_errors=True)


def record_error(
    video_id: str,
    kind: str,
    artifact_signature: str,
    error: str,
    *,
    inputs: Iterable[str] = (),
    config_fingerprint: str = "",
) -> None:
    """Persist a failed request without publishing partial output files."""
    if not artifact_signature:
        return
    key = artifact_id(kind, artifact_signature)
    with _manifest_lock(video_id):
        manifest = load_manifest(video_id)
        previous = manifest["artifacts"].get(key) or {}
        timestamp = _now()
        if previous.get("status") == "complete":
            # A later attempt/dependent stage failed, not the previously
            # verified result. Keep it usable for preview, undo and retry.
            # Normal resolve still validates its bytes; do not checksum/read
            # potentially locked media while handling an unrelated failure.
            previous["last_attempt_error"] = str(error or "Manual tool failed.")
            previous["last_attempt_at"] = timestamp
            _save_manifest(video_id, manifest)
            return
        manifest["artifacts"][key] = {
            "artifact_id": key,
            "kind": kind,
            "signature": artifact_signature,
            "status": "error",
            "inputs": list(inputs),
            "config_fingerprint": config_fingerprint,
            "outputs": {},
            "created_at": str(previous.get("created_at") or timestamp),
            "last_accessed_at": timestamp,
            "size_bytes": 0,
            "error": str(error or "Manual tool failed."),
        }
        _save_manifest(video_id, manifest)


def _active_ids(
    video_id: str, *, include_runtime_pins: bool = True, video=None, manifest=None,
) -> set[str]:
    if video is None:
        video = video_store.get_video(video_id)
    if not video:
        return set()
    active_ids = {
        artifact_id(kind, value)
        for kind, value in (getattr(video, "active_artifacts", {}) or {}).items()
        if kind in ARTIFACT_KINDS and value
    }
    from haizflow.services.processing_runs import retained_ids

    active_ids.update(retained_ids(video_id, video))
    if include_runtime_pins:
        with _RUNTIME_PINS_GUARD:
            active_ids.update(
                artifact_key
                for (pinned_video_id, _owner), artifact_key in _RUNTIME_PINS.items()
                if pinned_video_id == str(video_id)
            )
    # Active manifests depend on immutable child artifacts (for example a TTS
    # manifest references each cached sentence).  Cache maintenance must pin
    # that complete dependency closure, not only the top-level references kept
    # in video.json, otherwise "Dọn cache" silently breaks a valid active tool.
    if manifest is None:
        manifest = load_manifest(video_id)
    pending = list(active_ids)
    while pending:
        current = pending.pop()
        record = manifest["artifacts"].get(current)
        if not isinstance(record, dict):
            continue
        for dependency in record.get("inputs") or []:
            dependency_id = str(dependency or "")
            if dependency_id and dependency_id in manifest["artifacts"] and dependency_id not in active_ids:
                active_ids.add(dependency_id)
                pending.append(dependency_id)
    return active_ids


def _adaptive_cache_limit(
    root: Path,
    current_bytes: int,
    *,
    maximum_bytes: int,
    share: float,
    minimum_bytes: int,
) -> int:
    """Choose a cache budget from live disk headroom.

    Existing cache bytes are added back before calculating the budget so a
    large cache cannot repeatedly shrink its own allowance. The operational
    reserve always wins over retaining rebuildable artifacts.
    """
    try:
        free_bytes = max(0, int(shutil.disk_usage(root).free))
    except OSError:
        return maximum_bytes
    disposable_capacity = max(0, free_bytes + max(0, current_bytes) - MINIMUM_FREE_BYTES)
    if disposable_capacity <= 0:
        return 0
    proportional = int(disposable_capacity * share)
    return min(maximum_bytes, disposable_capacity, max(minimum_bytes, proportional))


def adaptive_project_limit(root: Path, current_bytes: int) -> int:
    return _adaptive_cache_limit(
        root,
        current_bytes,
        maximum_bytes=PROJECT_SOFT_LIMIT_BYTES,
        share=0.08,
        minimum_bytes=512 * 1024**2,
    )


def adaptive_global_limit(root: Path, current_bytes: int) -> int:
    return _adaptive_cache_limit(
        root,
        current_bytes,
        maximum_bytes=GLOBAL_SOFT_LIMIT_BYTES,
        share=0.20,
        minimum_bytes=2 * 1024**3,
    )


def _remove_inactive_directory(directory: Path) -> bool:
    def remove_readonly(function, path, error):
        # WinError 5 caused by a read-only attribute is persistent across app
        # restarts, unlike a reader lock. Only clear that attribute on the
        # already ownership-checked tree, never permissions/ACLs elsewhere.
        info = Path(path).lstat()
        if (not isinstance(error, PermissionError)
                or not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY
                or is_reparse(Path(path))):
            raise error
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        function(path)

    try:
        safe_tree(directory)
        shutil.rmtree(directory, onexc=remove_readonly)
        return not directory.exists()
    except FileNotFoundError:
        return not directory.exists()
    except (OSError, ValueError):
        return False


def _prune_unlocked(video_id: str, *, limit_bytes: int | None = None) -> int:
    """Remove least-recently-used inactive artifacts inside one project."""
    root = cache_root(video_id)
    root.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(video_id)
    active_ids = _active_ids(video_id, manifest=manifest)
    removed = 0
    changed = False

    removed += _remove_abandoned_staging(root)

    records = list(manifest["artifacts"].values())
    total = sum(max(0, int(record.get("size_bytes") or 0)) for record in records)
    try:
        free_bytes = shutil.disk_usage(root).free
    except OSError:
        free_bytes = MINIMUM_FREE_BYTES
    effective_limit = (
        adaptive_project_limit(root, total) if limit_bytes is None else int(limit_bytes)
    )
    required = max(0, total - max(0, effective_limit))
    if free_bytes < MINIMUM_FREE_BYTES:
        required = max(required, MINIMUM_FREE_BYTES - free_bytes)
    priority = {
        "visual_proxy": 0,
        "audio_mix": 1,
        "export": 1,
        "translation": 2,
        "recognition": 2,
        "tts_manifest": 2,
        "tts_clip": 3,
    }
    candidates = sorted(
        (record for record in records if record.get("artifact_id") not in active_ids),
        key=lambda record: (
            0 if record.get("status") != "complete" else 1,
            priority.get(str(record.get("kind") or ""), 2),
            str(record.get("last_accessed_at") or record.get("created_at") or ""),
        ),
    )
    for record in candidates:
        if required <= 0 and record.get("status") == "complete":
            continue
        size = max(0, int(record.get("size_bytes") or 0))
        directory = artifact_directory(video_id, str(record.get("kind") or ""), str(record.get("signature") or ""))
        if not _remove_inactive_directory(directory):
            continue
        manifest["artifacts"].pop(str(record.get("artifact_id") or ""), None)
        required -= size
        total -= size
        removed += size
        changed = True
    if changed:
        _save_manifest(video_id, manifest)
    return removed


def prune(video_id: str, *, limit_bytes: int | None = None) -> int:
    with _manifest_lock(video_id), managed_storage_guard:
        return _prune_unlocked(video_id, limit_bytes=limit_bytes)


def _clear_unlocked(video_id: str, *, include_active: bool = False) -> int:
    manifest = load_manifest(video_id)
    active_ids = _active_ids(video_id, manifest=manifest)
    if include_active:
        with _RUNTIME_PINS_GUARD:
            active_ids = {value for (identifier, _), value in _RUNTIME_PINS.items() if identifier == str(video_id)}
        pending = list(active_ids)
        while pending:
            record = manifest["artifacts"].get(pending.pop()) or {}
            for dependency in record.get("inputs") or []:
                if dependency in manifest["artifacts"] and dependency not in active_ids:
                    active_ids.add(dependency)
                    pending.append(dependency)
    removed = 0
    for key, record in list(manifest["artifacts"].items()):
        if key in active_ids:
            continue
        directory = artifact_directory(video_id, str(record.get("kind") or ""), str(record.get("signature") or ""))
        if not _remove_inactive_directory(directory):
            continue
        removed += max(0, int(record.get("size_bytes") or 0))
        manifest["artifacts"].pop(key, None)
    removed += _remove_abandoned_staging(cache_root(video_id), include_recent=True)
    _save_manifest(video_id, manifest)
    return removed


def clear(video_id: str, *, include_active: bool = False) -> int:
    with _manifest_lock(video_id), managed_storage_guard:
        return _clear_unlocked(video_id, include_active=include_active)


def prune_global(*, limit_bytes: int | None = None) -> int:
    """Apply one LRU budget across every Manual project cache."""
    try:
        videos = [video for video in video_store.list_videos() if video.project_type in {"manual", "single", "batch"}]
    except (AttributeError, OSError, RuntimeError, ValueError):
        # Cache publication must remain successful if an unrelated legacy
        # record cannot be enumerated. The next maintenance pass can retry.
        return 0
    entries: list[tuple[str, dict[str, Any]]] = []
    total = 0
    for video in videos:
        manifest = load_manifest(video.video_id)
        active_ids = _active_ids(video.video_id, video=video, manifest=manifest)
        for record in manifest["artifacts"].values():
            size = max(0, int(record.get("size_bytes") or 0))
            total += size
            if record.get("artifact_id") not in active_ids:
                entries.append((video.video_id, record))
    cache_parent = cache_root(videos[0].video_id).parent if videos else Path.cwd()
    effective_limit = (
        adaptive_global_limit(cache_parent, total) if limit_bytes is None else int(limit_bytes)
    )
    if total <= effective_limit:
        return 0
    required = total - effective_limit
    removed = 0
    priority = {
        "visual_proxy": 0,
        "audio_mix": 1,
        "export": 1,
        "translation": 2,
        "recognition": 2,
        "tts_manifest": 2,
        "tts_clip": 3,
    }
    for video_id, record in sorted(
        entries,
        key=lambda item: (
            0 if item[1].get("status") != "complete" else 1,
            priority.get(str(item[1].get("kind") or ""), 2),
            str(item[1].get("last_accessed_at") or item[1].get("created_at") or ""),
        ),
    ):
        if required <= 0:
            break
        with _manifest_lock(video_id), managed_storage_guard:
            current = load_manifest(video_id)
            removed_id = str(record.get("artifact_id") or "")
            latest = current["artifacts"].get(removed_id)
            if not isinstance(latest, dict) or removed_id in _active_ids(video_id, manifest=current):
                continue
            size = max(0, int(latest.get("size_bytes") or 0))
            directory = artifact_directory(
                video_id,
                str(latest.get("kind") or ""),
                str(latest.get("signature") or ""),
            )
            if not _remove_inactive_directory(directory):
                continue
            current["artifacts"].pop(removed_id, None)
            _save_manifest(video_id, current)
            required -= size
            removed += size
    return removed


def _run_scheduled_global_prune() -> None:
    global _GLOBAL_PRUNE_TIMER, _LAST_GLOBAL_PRUNE
    try:
        prune_global()
    except (OSError, RuntimeError, ValueError):
        pass
    finally:
        with _MAINTENANCE_GUARD:
            _LAST_GLOBAL_PRUNE = time.monotonic()
            _GLOBAL_PRUNE_TIMER = None


def _schedule_global_prune() -> None:
    global _GLOBAL_PRUNE_TIMER
    with _MAINTENANCE_GUARD:
        if _GLOBAL_PRUNE_TIMER is not None:
            return
        delay = max(1.0, _GLOBAL_PRUNE_INTERVAL - (time.monotonic() - _LAST_GLOBAL_PRUNE))
        timer = threading.Timer(delay, _run_scheduled_global_prune)
        timer.daemon = True
        _GLOBAL_PRUNE_TIMER = timer
        timer.start()


def maintain(video_id: str) -> int:
    """Enforce project limits now; coalesce the global scan off the task path."""
    try:
        removed = prune(video_id)
        if shutil.disk_usage(cache_root(video_id)).free < MINIMUM_FREE_BYTES:
            return removed + prune_global()
        _schedule_global_prune()
        return removed
    except (OSError, RuntimeError, ValueError):
        # Maintenance can retry later. A locked/corrupt inactive cache must not
        # turn an already published render or successful AI task into failure.
        return 0


def cache_size(video_id: str) -> int:
    return sum(max(0, int(record.get("size_bytes") or 0)) for record in load_manifest(video_id)["artifacts"].values())
