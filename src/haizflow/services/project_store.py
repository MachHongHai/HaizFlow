"""Persistent metadata for desktop projects, including projects without videos."""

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
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from haizflow.config import RUNTIME_DATA_DIR
from haizflow.core.file_lock import interprocess_file_lock
from haizflow.core.storage_ownership import managed_storage_guard, owned_path, safe_tree


PROJECT_INDEX_PATH = os.path.join(RUNTIME_DATA_DIR, "projects.json")
PROJECT_MANIFEST_NAME = ".haizflow-project.json"
PROJECT_SCHEMA_VERSION = 4
PROJECT_METADATA_TYPE = "haizflow.project"

_INDEX_LOCK = threading.RLock()
_DELETION_LOCK = threading.RLock()
_WINDOWS_INVALID_NAME_CHARACTERS = frozenset('<>:"/\\|?*')
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
PROJECT_TYPES = frozenset({"single", "manual", "batch", "download", "publish"})
DOWNLOAD_VIDEO_CATEGORIES = ("channel", "video")
DOWNLOAD_VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv"})


def normalize_project_type(project_type: Any) -> str:
    kind = str(project_type or "").strip().lower()
    return kind if kind in PROJECT_TYPES else "single"


def _force_remove_readonly(func, path, _exc_info) -> None:
    """Retry a project-owned file after clearing Windows' read-only flag."""
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        raise


def _remove_project_root(root: str, attempts: int = 8, delay_seconds: float = 0.35) -> None:
    """Remove only the validated project root, tolerating brief Windows locks."""
    safe_tree(root)
    last_error = None
    for attempt in range(attempts):
        try:
            shutil.rmtree(root, onerror=_force_remove_readonly)
            if not os.path.lexists(root):
                return
            raise OSError("Project folder is still in use.")
        except OSError as exc:
            last_error = exc
            time.sleep(delay_seconds * (attempt + 1))

    if os.path.exists(root):
        raise RuntimeError(f"Could not delete project folder after {attempts} attempts: {last_error}")


def safe_project_name(project_name: str) -> str:
    """Return the legacy directory label used before UUID-backed storage."""
    cleaned = "".join(
        character if character.isalnum() or character in {"-", "_", " "} else "_"
        for character in project_name.strip()
    ).strip()
    return cleaned or "project"


def _storage_label(project_name: str) -> str:
    """Keep UUID-backed folder names readable without risking long Windows paths."""
    return safe_project_name(project_name)[:48].rstrip(" .") or "project"


def _compact_storage_name(project_name: str, project_id: str) -> str:
    """Return a readable folder name while keeping the UUID in metadata only."""
    compact_id = project_id.replace("-", "")[:10].lower()
    return f"{_storage_label(project_name)}--{compact_id}"


def validate_new_project_name(project_name: str) -> str:
    """Validate a new display name without using it as the storage identity."""
    name = project_name.strip()
    if not name:
        raise ValueError("Enter a project name.")
    if len(name) > 120:
        raise ValueError("Project names cannot exceed 120 characters.")
    if any(ord(character) < 32 or character in _WINDOWS_INVALID_NAME_CHARACTERS for character in name):
        raise ValueError('Project names cannot contain < > : " / \\ | ? * or control characters.')
    if name.endswith((" ", ".")):
        raise ValueError("Project names cannot end with a space or period.")
    reserved_stem = name.split(".", 1)[0].upper()
    if reserved_stem in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"'{name}' is reserved by Windows. Choose another project name.")
    return name


def validate_project_directory(value: str) -> str:
    """Validate only a new location; never create an unavailable old project."""
    directory = Path(str(value).strip())
    if not directory.is_absolute():
        raise ValueError("Choose an absolute project storage location.")
    if not directory.exists():
        if not directory.parent.is_dir():
            raise FileNotFoundError("Project storage drive or parent folder is unavailable.")
        directory.mkdir()
    if not directory.is_dir():
        raise ValueError("Project storage location is not a directory.")
    for record in list_projects():
        try:
            directory.resolve().relative_to(Path(_record_root(record)).resolve())
        except ValueError:
            continue
        raise ValueError("A project cannot be created inside another project's managed storage.")
    if shutil.disk_usage(directory).free < 8 * 1024**2:
        raise OSError("Not enough free space to create project metadata.")
    handle, probe = tempfile.mkstemp(prefix=".haizflow-write-check-", dir=directory)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(b"HaizFlow")
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        os.unlink(probe)
    return str(directory.absolute())


def project_key(project_name: str, project_directory: str, project_type: str) -> str:
    """Return the legacy name-derived key used by metadata before schema v4.

    New project records must use :func:`project_identity_key`.  This helper is
    intentionally retained for migration and legacy discovery only.
    """
    directory = os.path.abspath(project_directory).lower()
    kind = normalize_project_type(project_type)
    return f"{kind}:{directory}:{project_name.strip().lower()}"


def project_identity_key(project_id: str) -> str:
    """Return the stable identity key for one persisted project."""
    try:
        normalized_id = str(uuid.UUID(str(project_id)))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Project metadata contains an invalid project ID.") from exc
    return f"project:{normalized_id}"


def _validate_project_root(root: str, project_directory: str) -> str:
    directory = os.path.abspath(project_directory)
    candidate = os.path.abspath(root)
    try:
        lexical_child = os.path.commonpath([directory, candidate]) == directory and candidate != directory
        resolved_directory = os.path.realpath(directory)
        resolved_candidate = os.path.realpath(candidate)
        resolved_child = (
            os.path.commonpath([resolved_directory, resolved_candidate]) == resolved_directory
            and resolved_candidate != resolved_directory
        )
    except ValueError as exc:
        raise ValueError("Project folder is outside the selected project directory.") from exc
    if not lexical_child or not resolved_child:
        raise ValueError("Project folder is outside the selected project directory.")
    return candidate


def _legacy_project_root(project_name: str, project_directory: str) -> str:
    directory = os.path.abspath(project_directory)
    return _validate_project_root(os.path.join(directory, safe_project_name(project_name)), directory)


def _record_root(record: dict[str, Any]) -> str:
    directory_value = str(record.get("project_directory") or "").strip()
    if not directory_value:
        raise ValueError("Project metadata does not contain a storage directory.")
    directory = os.path.abspath(directory_value)
    root = str(record.get("project_root") or "").strip()
    if not root:
        root = _legacy_project_root(str(record.get("project_name") or "project"), directory)
    return _validate_project_root(root, directory)


def _matching_records(
    records: list[dict[str, Any]],
    project_name: str,
    project_directory: str,
    project_type: str | None,
) -> list[dict[str, Any]]:
    directory = os.path.abspath(project_directory).lower()
    name = project_name.strip().lower()
    kind = normalize_project_type(project_type) if project_type is not None else None
    return [
        record
        for record in records
        if os.path.abspath(str(record.get("project_directory") or "")).lower() == directory
        and str(record.get("project_name") or "").strip().lower() == name
        and (kind is None or normalize_project_type(record.get("project_type")) == kind)
    ]


def project_root(project_name: str, project_directory: str, project_type: str | None = None) -> str:
    """Resolve the persisted project root; never derive a new project's identity from its name."""
    directory_input = project_directory.strip()
    if not directory_input:
        raise ValueError("Choose a project folder.")
    directory = os.path.abspath(directory_input)
    with _index_guard():
        matches = _matching_records(_load_index(), project_name, directory, project_type)
    if len(matches) > 1:
        raise RuntimeError(
            "Project storage is ambiguous. Back up the project and repair its metadata before continuing."
        )
    if matches:
        return _record_root(matches[0])
    # Older installations may have a project folder but no index entry yet.
    return _legacy_project_root(project_name, directory)


def get_project(project_key_value: str) -> dict[str, Any] | None:
    """Find a project by its UUID-backed key without consulting its display name."""
    key = str(project_key_value or "").strip()
    if not key:
        return None
    with _index_guard():
        return next((record for record in _load_index() if record.get("key") == key), None)


def project_root_for_key(project_key_value: str) -> str:
    """Resolve a project root using only the immutable project key."""
    record = get_project(project_key_value)
    if not record:
        raise ValueError("The selected project no longer exists.")
    return _record_root(record)


def project_root_for_record(record: dict[str, Any]) -> str:
    """Resolve a validated list_projects snapshot without rereading the index."""
    return _record_root(record)


def project_exports_dir_for_key(project_key_value: str) -> str:
    return os.path.join(project_root_for_key(project_key_value), "exports")


def project_videos_dir_for_key(project_key_value: str) -> str:
    return os.path.join(project_root_for_key(project_key_value), "videos")


def project_downloads_dir_for_key(project_key_value: str) -> str:
    record = get_project(project_key_value)
    if not record or normalize_project_type(record.get("project_type")) != "download":
        raise ValueError("The selected project is not a download project.")
    return os.path.join(_record_root(record), "downloads")


def project_publishing_dir_for_key(project_key_value: str) -> str:
    record = get_project(project_key_value)
    if not record or normalize_project_type(record.get("project_type")) != "publish":
        raise ValueError("The selected project is not a publishing project.")
    return os.path.join(_record_root(record), "publishing")


def resolve_project_key(project_name: str, project_directory: str, project_type: str | None = None) -> str:
    """Resolve legacy name metadata only when it identifies exactly one project."""
    directory_input = str(project_directory or "").strip()
    if not directory_input:
        return ""
    with _index_guard():
        matches = _matching_records(_load_index(), project_name, os.path.abspath(directory_input), project_type)
    return str(matches[0].get("key") or "") if len(matches) == 1 else ""


def project_exports_dir(project_name: str, project_directory: str, project_type: str | None = None) -> str:
    """Return the dedicated export directory inside a project."""
    return os.path.join(project_root(project_name, project_directory, project_type), "exports")


def project_videos_dir(project_name: str, project_directory: str, project_type: str | None = None) -> str:
    """Return the directory that owns per-video inputs, logs, and workspace data."""
    return os.path.join(project_root(project_name, project_directory, project_type), "videos")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class ProjectMetadataError(RuntimeError):
    pass


class UnsupportedProjectSchemaError(ProjectMetadataError):
    pass


def _index_backup_path() -> str:
    return f"{PROJECT_INDEX_PATH}.bak"


def _index_lock_path() -> str:
    return f"{PROJECT_INDEX_PATH}.lock"


def _project_roots_path() -> str:
    return os.path.join(os.path.dirname(PROJECT_INDEX_PATH), "project-roots.json")


@contextmanager
def _index_guard():
    with _INDEX_LOCK:
        with interprocess_file_lock(_index_lock_path()):
            yield


def _write_json_atomic(path: str, data: Any) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    handle, temporary_path = tempfile.mkstemp(prefix=".projects-", suffix=".json.tmp", dir=directory)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_path, path)
    except Exception:
        try:
            os.remove(temporary_path)
        except FileNotFoundError:
            pass
        raise


@contextmanager
def project_state_write_guard(project_key_value: str, project_root: str, checkpoint_path):
    """Serialize small checkpoints with root detach, never recreate an owner.

    Legacy/scratch coordinators may use existing unregistered directories.
    UUID-backed projects must still have their matching ownership manifest.
    Do not include the caller's write in the validation exception handler.
    """
    key = str(project_key_value or "")
    with managed_storage_guard:
        valid = False
        try:
            root = Path(project_root)
            if key and project_root and root.is_dir():
                owned_path(root, root, allow_root=True)
                owned_path(checkpoint_path, root)
                marker = owned_path(root / PROJECT_MANIFEST_NAME, root)
                if key.startswith("project:") or marker.exists():
                    valid = _read_json(str(marker)).get("key") == key
                else:
                    valid = True
        except (OSError, ValueError, TypeError, AttributeError):
            valid = False
        yield valid


def _schema_version(data: dict[str, Any], *, label: str) -> int:
    raw_version = data.get("schema_version", 1)
    try:
        version = int(raw_version)
    except (TypeError, ValueError) as exc:
        raise ProjectMetadataError(f"{label} has an invalid schema version: {raw_version!r}") from exc
    if version < 1:
        raise ProjectMetadataError(f"{label} has an invalid schema version: {version}")
    if version > PROJECT_SCHEMA_VERSION:
        raise UnsupportedProjectSchemaError(
            f"{label} uses schema v{version}, newer than supported v{PROJECT_SCHEMA_VERSION}."
        )
    return version


def _migrate_project_record(raw_record: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    if not isinstance(raw_record, dict):
        raise ProjectMetadataError("Project index contains a non-object record.")
    original = dict(raw_record)
    record = dict(raw_record)
    version = _schema_version(record, label="Project metadata")

    while version < PROJECT_SCHEMA_VERSION:
        if version == 1:
            name = str(record.get("project_name") or "").strip()
            directory_value = str(record.get("project_directory") or "").strip()
            if not name or not directory_value:
                raise ProjectMetadataError("Legacy project metadata is missing its name or directory.")
            directory = os.path.abspath(directory_value)
            kind = normalize_project_type(record.get("project_type"))
            key = project_key(name, directory, kind)
            root = str(record.get("project_root") or _legacy_project_root(name, directory))
            record.update(
                {
                    "schema_version": 2,
                    "project_id": str(record.get("project_id") or uuid.uuid5(uuid.NAMESPACE_URL, f"haizflow:{key}")),
                    "key": key,
                    "project_name": name,
                    "project_directory": directory,
                    "project_root": _validate_project_root(root, directory),
                    "storage_name": str(record.get("storage_name") or os.path.basename(root)),
                    "storage_layout": str(record.get("storage_layout") or "legacy"),
                    "project_type": kind,
                    "created_at": str(record.get("created_at") or record.get("updated_at") or _now()),
                    "updated_at": str(record.get("updated_at") or record.get("created_at") or _now()),
                }
            )
            version = 2
            continue
        if version == 2:
            record["schema_version"] = 3
            record["metadata_type"] = PROJECT_METADATA_TYPE
            version = 3
            continue
        if version == 3:
            name = str(record.get("project_name") or "").strip()
            directory_value = str(record.get("project_directory") or "").strip()
            kind = normalize_project_type(record.get("project_type"))
            legacy_key = project_key(name, os.path.abspath(directory_value), kind)
            project_id = str(record.get("project_id") or uuid.uuid5(uuid.NAMESPACE_URL, f"haizflow:{legacy_key}"))
            record["schema_version"] = 4
            record["project_id"] = project_id
            record["key"] = project_identity_key(project_id)
            version = 4
            continue
        raise ProjectMetadataError(f"No project migration is available from schema v{version}.")

    name = str(record.get("project_name") or "").strip()
    directory_value = str(record.get("project_directory") or "").strip()
    if not name or not directory_value:
        raise ProjectMetadataError("Project metadata is missing its name or directory.")
    directory = os.path.abspath(directory_value)
    kind = normalize_project_type(record.get("project_type"))
    legacy_key = project_key(name, directory, kind)
    project_id = str(record.get("project_id") or uuid.uuid5(uuid.NAMESPACE_URL, f"haizflow:{legacy_key}"))
    key = project_identity_key(project_id)
    root = _record_root({**record, "project_directory": directory, "project_name": name})
    record.update(
        {
            "schema_version": PROJECT_SCHEMA_VERSION,
            "metadata_type": PROJECT_METADATA_TYPE,
            "project_id": project_id,
            "key": key,
            "project_name": name,
            "project_directory": directory,
            "project_root": root,
            "storage_name": str(record.get("storage_name") or os.path.basename(root)),
            "storage_layout": str(record.get("storage_layout") or "legacy"),
            "project_type": kind,
            "created_at": str(record.get("created_at") or record.get("updated_at") or _now()),
            "updated_at": str(record.get("updated_at") or record.get("created_at") or _now()),
            "activity_at": str(
                record.get("activity_at")
                or record.get("updated_at")
                or record.get("created_at")
                or _now()
            ),
        }
    )
    return record, record != original


def _read_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def _read_index_file(path: str) -> tuple[list[dict[str, Any]], bool, list[Any]]:
    raw_records = _read_json(path)
    if not isinstance(raw_records, list):
        raise ProjectMetadataError(f"Project index must contain a JSON array: {path}")
    records: list[dict[str, Any]] = []
    changed = False
    for raw_record in raw_records:
        raw_kind = str(raw_record.get("project_type") or "").strip().lower() if isinstance(raw_record, dict) else ""
        if raw_kind and raw_kind not in PROJECT_TYPES:
            continue
        record, migrated = _migrate_project_record(raw_record)
        records.append(record)
        changed = changed or migrated
    return records, changed, raw_records


def _write_migration_backup(path: str, data: Any) -> None:
    backup_path = f"{path}.schema-migration.bak"
    if not os.path.exists(backup_path):
        _write_json_atomic(backup_path, data)


def _remember_project_directories(records: list[dict[str, Any]]) -> None:
    registry_path = _project_roots_path()
    directories: set[str] = set()
    saved = None
    try:
        saved = _read_json(registry_path)
        if isinstance(saved, list):
            directories.update(os.path.abspath(str(item)) for item in saved if str(item).strip())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    directories.update(
        os.path.abspath(str(record["project_directory"]))
        for record in records
        if str(record.get("project_directory") or "").strip()
    )
    normalized = sorted(directories, key=str.lower)
    if saved == normalized:
        return
    try:
        _write_json_atomic(registry_path, normalized)
    except OSError:
        pass


def _save_index(records: list[dict[str, Any]], *, backup_existing: bool = True) -> None:
    normalized = [_migrate_project_record(record)[0] for record in records]
    if backup_existing and os.path.isfile(PROJECT_INDEX_PATH):
        try:
            current_records, _changed, _raw = _read_index_file(PROJECT_INDEX_PATH)
            _write_json_atomic(_index_backup_path(), current_records)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ProjectMetadataError):
            # Never replace the recovery backup with a damaged primary index.
            pass
    _write_json_atomic(PROJECT_INDEX_PATH, normalized)
    _remember_project_directories(normalized)


def _quarantine_corrupt_index() -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    quarantine_path = f"{PROJECT_INDEX_PATH}.corrupt-{timestamp}-{os.getpid()}"
    try:
        shutil.copy2(PROJECT_INDEX_PATH, quarantine_path)
    except OSError as exc:
        raise ProjectMetadataError(
            "Project index is unreadable and could not be quarantined. No metadata was overwritten."
        ) from exc
    return quarantine_path


def _known_project_directories() -> list[str]:
    directories = {os.path.join(os.path.dirname(PROJECT_INDEX_PATH), "projects")}
    try:
        saved = _read_json(_project_roots_path())
        if isinstance(saved, list):
            directories.update(os.path.abspath(str(item)) for item in saved if str(item).strip())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    return sorted(directories, key=str.lower)


def _load_manifest(manifest_path: Path) -> dict[str, Any]:
    raw = _read_json(str(manifest_path))
    raw_kind = str(raw.get("project_type") or "").strip().lower() if isinstance(raw, dict) else ""
    if raw_kind and raw_kind not in PROJECT_TYPES:
        raise ProjectMetadataError(f"Project manifest uses an unsupported project type: {raw_kind}")
    record, migrated = _migrate_project_record(raw)
    expected_root = os.path.realpath(manifest_path.parent)
    if os.path.normcase(os.path.realpath(_record_root(record))) != os.path.normcase(expected_root):
        raise ProjectMetadataError(f"Project manifest root does not match its folder: {manifest_path}")
    if migrated:
        _write_migration_backup(str(manifest_path), raw)
        _write_json_atomic(str(manifest_path), record)
    return record


def _rebuild_index_from_manifests() -> list[dict[str, Any]]:
    records_by_key: dict[str, dict[str, Any]] = {}
    roots_by_key: dict[str, str] = {}
    for directory_value in _known_project_directories():
        directory = Path(directory_value)
        if not directory.is_dir():
            continue
        try:
            children = tuple(directory.iterdir())
        except OSError:
            continue
        for child in children:
            manifest_path = child / PROJECT_MANIFEST_NAME
            if not child.is_dir() or not manifest_path.is_file():
                continue
            try:
                record = _load_manifest(manifest_path)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ProjectMetadataError):
                continue
            key = record["key"]
            root = os.path.normcase(_record_root(record))
            if key in records_by_key or root in roots_by_key.values():
                continue
            records_by_key[key] = record
            roots_by_key[key] = root
    return list(records_by_key.values())


def _merge_recovered_records(
    recovered: list[dict[str, Any]], manifests: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    records_by_key = {record["key"]: record for record in recovered}
    roots_by_key = {key: os.path.normcase(_record_root(record)) for key, record in records_by_key.items()}
    for record in manifests:
        key = record["key"]
        root = os.path.normcase(_record_root(record))
        conflicting_key = next((item_key for item_key, item_root in roots_by_key.items() if item_root == root), None)
        if conflicting_key is not None and conflicting_key != key:
            continue
        records_by_key[key] = record
        roots_by_key[key] = root
    return list(records_by_key.values())


def _migrate_registered_manifests(records: list[dict[str, Any]]) -> None:
    for record in records:
        try:
            manifest_path = Path(_record_root(record)) / PROJECT_MANIFEST_NAME
            if manifest_path.is_file():
                manifest = _load_manifest(manifest_path)
                if (manifest["key"] == record["key"]
                        and manifest["project_name"] != record["project_name"]):
                    _write_json_atomic(str(manifest_path), record)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ProjectMetadataError):
            continue


def _load_index() -> list[dict[str, Any]]:
    primary_existed = os.path.exists(PROJECT_INDEX_PATH)
    if primary_existed:
        try:
            records, migrated, raw_records = _read_index_file(PROJECT_INDEX_PATH)
            if migrated:
                _write_migration_backup(PROJECT_INDEX_PATH, raw_records)
                _save_index(records)
            else:
                _remember_project_directories(records)
            _migrate_registered_manifests(records)
            return records
        except UnsupportedProjectSchemaError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ProjectMetadataError):
            _quarantine_corrupt_index()

    backup_path = _index_backup_path()
    if os.path.isfile(backup_path):
        try:
            records, _migrated, _raw_records = _read_index_file(backup_path)
            records = _merge_recovered_records(records, _rebuild_index_from_manifests())
            _save_index(records, backup_existing=False)
            _migrate_registered_manifests(records)
            return records
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ProjectMetadataError):
            pass

    rebuilt = _rebuild_index_from_manifests()
    if rebuilt:
        _save_index(rebuilt, backup_existing=False)
        _migrate_registered_manifests(rebuilt)
        return rebuilt
    if primary_existed:
        raise ProjectMetadataError(
            "Project index was damaged and no valid backup or project manifest could rebuild it. "
            "The damaged index was quarantined and no empty index was written."
        )
    return []


def remove_empty_legacy_exports(record: dict[str, Any]) -> bool:
    """Remove only the unused, empty export folder of a verified project.

    Nonempty legacy exports remain importable. Managed render artifacts live
    under each video's cache; user-chosen exported copies remain external.
    """
    if normalize_project_type(record.get("project_type")) not in {"single", "manual", "batch"}:
        return False
    try:
        root = _record_root(record)
        with open(os.path.join(root, PROJECT_MANIFEST_NAME), encoding="utf-8") as file:
            manifest = json.load(file)
        if manifest.get("key") != record.get("key"):
            return False
        directory = owned_path(os.path.join(root, "exports"), root)
        if not directory.is_dir():
            return False
        os.rmdir(directory)  # Atomic empty-only removal; never recursive.
        return True
    except (OSError, ValueError, TypeError):
        return False


def _write_project_record(records: list[dict[str, Any]], record: dict[str, Any]) -> dict[str, Any]:
    """Persist one already-normalized record and its owned directory layout."""
    root = _record_root(record)
    owned_path(root, root, allow_root=True)
    if any(item.get("key") == record["key"] for item in records) and not os.path.isdir(root):
        raise FileNotFoundError("The registered project storage is unavailable. No replacement project was created.")
    project_type = normalize_project_type(record.get("project_type"))
    os.makedirs(root, exist_ok=True)
    if project_type in {"single", "manual", "batch"}:
        os.makedirs(os.path.join(root, "videos"), exist_ok=True)
    if project_type == "download":
        for category in ("channel", "video", "audio"):
            os.makedirs(os.path.join(root, "downloads", category), exist_ok=True)
    elif project_type == "publish":
        os.makedirs(os.path.join(root, "publishing", "media"), exist_ok=True)
        os.makedirs(os.path.join(root, "publishing", "thumbnails"), exist_ok=True)
    _write_json_atomic(os.path.join(root, PROJECT_MANIFEST_NAME), record)
    remove_empty_legacy_exports(record)
    records = [item for item in records if item.get("key") != record["key"]]
    records.append(record)
    _save_index(records)
    return record


def create_project(project_name: str, project_directory: str, project_type: str) -> dict[str, Any]:
    """Create a distinct project, even when its display name is already used.

    The name is presentation only.  The UUID and its `project:<uuid>` key own
    the manifest and the type-specific directories used by later operations.
    """
    name = project_name.strip()
    directory_input = project_directory.strip()
    if not directory_input:
        raise ValueError("Choose a project folder.")
    name = validate_new_project_name(name)
    directory = validate_project_directory(directory_input)
    kind = normalize_project_type(project_type)
    now = _now()

    with _index_guard():
        records = _load_index()
        while True:
            project_id = str(uuid.uuid4())
            key = project_identity_key(project_id)
            storage_name = _compact_storage_name(name, project_id)
            root = _validate_project_root(os.path.join(directory, storage_name), directory)
            if not os.path.exists(root) and not any(item.get("key") == key for item in records):
                break

        record = {
            "schema_version": PROJECT_SCHEMA_VERSION,
            "metadata_type": PROJECT_METADATA_TYPE,
            "project_id": project_id,
            "key": key,
            "project_name": name,
            "project_directory": directory,
            "project_root": root,
            "storage_name": storage_name,
            "storage_layout": "compact-v1",
            "project_type": kind,
            "created_at": now,
            "updated_at": now,
            "activity_at": now,
        }
        return _write_project_record(records, record)


def ensure_project(
    project_name: str,
    project_directory: str,
    project_type: str,
    *,
    project_key_value: str = "",
) -> dict[str, Any]:
    """Resolve an existing project or create one for legacy callers.

    New UI flows must call :func:`create_project`.  This compatibility method
    accepts an immutable key whenever one is known; without it, it can only
    resolve a unique legacy name/type/directory tuple.
    """
    key = str(project_key_value or "").strip()
    if key:
        with _index_guard():
            records = _load_index()
            existing = next((record for record in records if record.get("key") == key), None)
            if not existing:
                raise ValueError("The selected project no longer exists.")
            existing["updated_at"] = _now()
            return _write_project_record(records, existing)

    directory_input = project_directory.strip()
    if not directory_input:
        raise ValueError("Choose a project folder.")
    with _index_guard():
        matches = _matching_records(
            _load_index(),
            project_name,
            os.path.abspath(directory_input),
            project_type,
        )
        if len(matches) == 1:
            existing = matches[0]
            existing["updated_at"] = _now()
            return _write_project_record(_load_index(), existing)
        if len(matches) > 1:
            raise RuntimeError("Multiple projects share this name. Select the project from the project list.")
    return create_project(project_name, project_directory, project_type)


def list_projects() -> list[dict[str, Any]]:
    """Return registered projects, including projects without imported videos."""
    with _index_guard():
        records = _load_index()
    valid = [record for record in records if record.get("key") and record.get("project_name")]
    return sorted(
        valid,
        key=lambda record: record.get("activity_at") or record.get("created_at", ""),
        reverse=True,
    )


def rename_project_by_key(project_key_value: str, new_name: str) -> dict[str, Any]:
    """Rename presentation metadata; never move media or change ownership IDs."""
    name = validate_new_project_name(str(new_name or ""))
    existing = get_project(project_key_value)
    if not existing:
        raise ValueError("The selected project no longer exists.")
    if not os.path.isdir(_record_root(existing)):
        raise FileNotFoundError("The project's storage is unavailable. Reconnect it before renaming.")
    if existing["project_name"] == name:
        return existing
    # Video writers acquire video -> index locks. Do not invert that order.
    if existing["project_type"] in {"single", "manual", "batch"}:
        from haizflow.services import video_store

        video_store.bind_project_video_identity(existing)
    with _index_guard():
        records = _load_index()
        current = next((item for item in records if item["key"] == existing["key"]), None)
        if current is None or _record_root(current) != _record_root(existing):
            raise ValueError("The selected project no longer exists.")
        updated = dict(current, project_name=name, updated_at=_now())
        next_records = [updated if item["key"] == current["key"] else item for item in records]
        try:
            _save_index(next_records)
        except OSError:
            committed, _, _ = _read_index_file(PROJECT_INDEX_PATH)
            if not any(item["key"] == updated["key"] and item["project_name"] == name for item in committed):
                raise
        # The atomically replaced index is authoritative. A mirror interrupted
        # here is repaired on the next index read, including after a crash.
        try:
            _write_json_atomic(os.path.join(_record_root(updated), PROJECT_MANIFEST_NAME), updated)
        except OSError:
            logging.getLogger(__name__).warning("Project rename committed; manifest repair deferred: %s", updated["key"])
        return updated


def list_download_project_videos(*, include_audio: bool = False,
                                 project_key: str | None = None) -> list[dict[str, Any]]:
    """List owned output files; only the Library opts into audio downloads."""
    from haizflow.services.source_media import SOURCE_AUDIO_EXTENSIONS

    categories = (*DOWNLOAD_VIDEO_CATEGORIES, "audio") if include_audio else DOWNLOAD_VIDEO_CATEGORIES
    items: list[dict[str, Any]] = []
    for record in list_projects():
        if normalize_project_type(record.get("project_type")) != "download":
            continue
        project_key_value = str(record.get("key") or "")
        if project_key is not None and project_key_value != project_key:
            continue
        project_name = str(record.get("project_name") or "")
        try:
            downloads_root = Path(project_downloads_dir_for_key(project_key_value))
            owned_path(downloads_root, downloads_root, allow_root=True)
        except (OSError, ValueError):
            continue

        for category in categories:
            is_audio = category == "audio"
            extensions = SOURCE_AUDIO_EXTENSIONS if is_audio else DOWNLOAD_VIDEO_EXTENSIONS
            try:
                category_root = owned_path(downloads_root / category, downloads_root)
                candidates = list(category_root.rglob("*")) if category_root.is_dir() else []
            except (OSError, ValueError):
                continue
            category_items = []
            for path in candidates:
                relative = path.relative_to(category_root)
                if path.suffix.lower() not in extensions or any(part.startswith(".") for part in relative.parts):
                    continue
                try:
                    resolved = owned_path(path, downloads_root)
                    stat_result = resolved.stat()
                    if not stat.S_ISREG(stat_result.st_mode) or stat_result.st_size <= 0:
                        continue
                except (OSError, ValueError):
                    continue
                thumb = ""
                if not is_audio:
                    thumb_key = hashlib.sha256(f"{category}/{relative.as_posix()}".encode()).hexdigest()
                    thumb = str(downloads_root / ".thumbnails" / f"{thumb_key}.jpg")
                category_items.append({
                    "item_id": f"{project_key_value}:{category}:{relative.as_posix()}",
                    "project_key": project_key_value,
                    "project_name": project_name,
                    "category": category,
                    "file_name": resolved.name,
                    "file_path": str(resolved),
                    "file_size": int(stat_result.st_size),
                    "modified_ns": int(stat_result.st_mtime_ns),
                    "thumbnail_root": str(downloads_root),
                    "thumbnail_path": thumb,
                })
            items.extend(sorted(category_items, key=lambda item: item["modified_ns"], reverse=True))
    return items


def resolve_library_download(item: dict) -> str:
    """Recheck the chosen file against its original download workspace."""
    from haizflow.services.source_media import SOURCE_AUDIO_EXTENSIONS

    category = item.get("category")
    if category not in (*DOWNLOAD_VIDEO_CATEGORIES, "audio"):
        raise ValueError("Unsupported download category.")
    root = Path(project_downloads_dir_for_key(item["project_key"]))
    category_root = owned_path(root / category, root)
    path = owned_path(item["file_path"], root)
    relative = path.relative_to(category_root)
    extensions = SOURCE_AUDIO_EXTENSIONS if category == "audio" else DOWNLOAD_VIDEO_EXTENSIONS
    if (any(part.startswith(".") for part in relative.parts)
            or path.suffix.lower() not in extensions or not path.is_file()):
        raise ValueError("The downloaded media is unavailable.")
    return str(path)


def touch_project_by_key(project_key_value: str) -> bool:
    """Move a project to the top of the recent list after meaningful activity."""
    key = str(project_key_value or "").strip()
    if not key:
        return False
    with _index_guard():
        records = _load_index()
        record = next((item for item in records if item.get("key") == key), None)
        if not record:
            return False
        now = _now()
        record["updated_at"] = now
        record["activity_at"] = now
        _write_project_record(records, record)
        return True


def save_batch_settings(key: str, settings: dict[str, Any]) -> None:
    """Persist shared defaults with the immutable project, including recovery manifest."""
    with _index_guard():
        records = _load_index()
        record = next((item for item in records if item.get("key") == key), None)
        if not record or record.get("project_type") != "batch":
            raise ValueError("The batch project is no longer available.")
        previous = deepcopy(record)
        record = deepcopy(record)
        record["batch_settings"] = {"version": 1, "values": deepcopy(settings)}
        record["updated_at"] = _now()
        try:
            _write_project_record(records, record)
        except (OSError, RuntimeError, ValueError) as exc:
            # The project manifest is written before the shared index. A
            # failed second write must not leave newer defaults in recovery
            # metadata after the caller has rolled back its video settings.
            try:
                root = _record_root(previous)
                owned_path(root, root, allow_root=True)
                if not os.path.isdir(root):
                    raise FileNotFoundError("The registered project storage is unavailable during recovery.")
                manifest = owned_path(os.path.join(root, PROJECT_MANIFEST_NAME), root)
                _write_json_atomic(str(manifest), previous)
                # Keep the original ordering and recovery backup. Rewriting
                # through _write_project_record would move this project and
                # could back up the rejected settings after a late failure.
                _save_index(records, backup_existing=False)
            except (OSError, RuntimeError, ValueError) as rollback_exc:
                raise ProjectMetadataError(
                    f"Could not save Batch settings: {exc}. Could not complete metadata recovery: {rollback_exc}"
                ) from exc
            raise


def _validated_deletion_record(
    records: list[dict[str, Any]], key: str, *, inspect_tree: bool = True,
) -> tuple[dict[str, Any], str] | None:
    record = next((item for item in records if item.get("key") == key), None)
    if not record:
        return None
    root = _record_root(record)
    duplicate_owners = [
        item
        for item in records
        if item.get("key") != key and os.path.normcase(_record_root(item)) == os.path.normcase(root)
    ]
    if duplicate_owners:
        raise RuntimeError("Deletion was blocked because another project references the same folder.")

    # A failed or interrupted scratch-project cleanup can leave an index entry
    # after its directory has gone. There is no filesystem target to delete in
    # that case; removing the stale record is safe. A directory that still
    # exists must continue to pass the ownership checks below.
    if not os.path.lexists(root):
        return record, root

    owned_path(root, root, allow_root=True)
    if inspect_tree:
        safe_tree(root)
    from haizflow.services import manual_artifacts

    manual_artifacts.assert_root_idle(root)

    manifest_path = os.path.join(root, PROJECT_MANIFEST_NAME)
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as file:
                manifest = json.load(file)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("Deletion was blocked because the project manifest is unreadable.") from exc
        if manifest.get("key") != key:
            raise RuntimeError("Deletion was blocked because the project manifest belongs to another project.")
    elif int(record.get("schema_version") or 1) >= PROJECT_SCHEMA_VERSION:
        raise RuntimeError("Deletion was blocked because the project manifest is missing.")
    elif os.path.normcase(root) != os.path.normcase(
        _legacy_project_root(str(record.get("project_name") or "project"), str(record.get("project_directory") or ""))
    ):
        raise RuntimeError("Deletion was blocked because legacy project ownership could not be verified.")
    return record, root


def validate_project_deletion(project_name: str, project_directory: str, project_type: str) -> bool:
    """Preflight project ownership before callers stop work or remove child data."""
    key = resolve_project_key(project_name, project_directory, project_type)
    if not key:
        return False
    return validate_project_deletion_by_key(key)


def validate_project_deletion_by_key(project_key_value: str) -> bool:
    """Preflight deletion using the immutable project identity."""
    key = str(project_key_value or "").strip()
    with _index_guard():
        return _validated_deletion_record(_load_index(), key) is not None


def delete_project(project_name: str, project_directory: str, project_type: str) -> bool:
    """Remove a registered project and its project-owned output directory."""
    key = resolve_project_key(project_name, project_directory, project_type)
    if not key:
        return False
    return delete_project_by_key(key)


def _deletion_identity(path: str) -> list:
    info = os.stat(path, follow_symlinks=False)
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)]


def _deletion_journal_dir() -> Path:
    return Path(PROJECT_INDEX_PATH).parent / "project-deletions"


def _purge_detached_project(receipt: dict, journal: Path) -> None:
    """Never hold catalog/pin locks while visiting or unlinking media files."""
    root = str(receipt["retired_root"])
    original = str(receipt["original_root"])
    expected_name = f".haizflow-project-delete-{journal.stem}"
    if (not re.fullmatch(r"[0-9a-f]{32}", journal.stem)
            or Path(root).name != expected_name or Path(root).parent != Path(original).parent):
        raise ValueError("Invalid project deletion receipt.")
    _validate_project_root(original, str(Path(original).parent))
    _validate_project_root(root, str(Path(original).parent))
    owned_path(root, root, allow_root=True)
    if os.path.lexists(root):
        if _deletion_identity(root) != receipt["identity"]:
            raise ValueError("Project deletion folder identity changed; cleanup blocked.")
        _remove_project_root(root)
    journal.unlink(missing_ok=True)


def recover_project_deletions() -> None:
    """Resume only exact journalled deletions, or roll back an uncommitted move."""
    with _DELETION_LOCK:
        _recover_project_deletions()


def _recover_project_deletions() -> None:
    for journal in _deletion_journal_dir().glob("*.json"):
        try:
            receipt = _read_json(str(journal))
            key, original, retired = receipt["key"], receipt["original_root"], receipt["retired_root"]
            if not re.fullmatch(r"[0-9a-f]{32}", journal.stem):
                raise ValueError("Invalid project deletion journal.")
            if (Path(retired).name != f".haizflow-project-delete-{journal.stem}"
                    or Path(retired).parent != Path(original).parent):
                raise ValueError("Invalid project deletion paths.")
            with managed_storage_guard, _index_guard():
                registered = next((row for row in _load_index() if row.get("key") == key), None)
                if registered:
                    if _record_root(registered) != original:
                        raise ValueError("Project ownership changed during deletion recovery.")
                    _validate_project_root(retired, str(Path(original).parent))
                    owned_path(retired, retired, allow_root=True)
                    if os.path.lexists(retired):
                        if os.path.lexists(original) or _deletion_identity(retired) != receipt["identity"]:
                            raise ValueError("Cannot safely restore interrupted project deletion.")
                        os.replace(retired, original)
                    journal.unlink(missing_ok=True)
                    continue
            _purge_detached_project(receipt, journal)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            logging.getLogger(__name__).exception("Pending project cleanup retained for retry: %s", journal)


def delete_project_by_key(project_key_value: str, *, on_detached=None) -> bool:
    """Atomically detach one owned project, then purge it outside shared locks.

    The write-ahead receipt makes both phases recoverable after app shutdown:
    an uncommitted move is restored; a committed deletion is finished later.
    """
    with _DELETION_LOCK:
        return _delete_project_by_key(project_key_value, on_detached=on_detached)


def _delete_project_by_key(project_key_value: str, *, on_detached=None) -> bool:
    key = str(project_key_value or "").strip()
    journal = None
    receipt = None
    with managed_storage_guard, _index_guard():
        records = _load_index()
        validated = _validated_deletion_record(records, key, inspect_tree=False)
        if not validated:
            return False
        _record, root = validated
        if os.path.isdir(root):
            token = uuid.uuid4().hex
            retired = str(Path(root).with_name(f".haizflow-project-delete-{token}"))
            owned_path(retired, str(Path(root).parent))
            journal = _deletion_journal_dir() / f"{token}.json"
            receipt = {"key": key, "original_root": root, "retired_root": retired,
                       "identity": _deletion_identity(root)}
            _write_json_atomic(str(journal), receipt)
            try:
                os.replace(root, retired)
            except OSError:
                journal.unlink(missing_ok=True)
                raise
        else:
            _save_index([item for item in records if item.get("key") != key])
    if receipt is not None:
        try:
            # Renaming a directory never follows its child links. Validate the
            # complete tree here, before deletion, without freezing the GUI's
            # index reads or other projects' pin acquisition.
            safe_tree(receipt["retired_root"])
            with managed_storage_guard, _index_guard():
                records = _load_index()
                current = next((row for row in records if row.get("key") == key), None)
                if not current or _record_root(current) != root or os.path.lexists(root):
                    raise RuntimeError("Project storage changed while preparing deletion.")
                _save_index([item for item in records if item.get("key") != key])
        except Exception:
            with managed_storage_guard, _index_guard():
                if (not os.path.lexists(root) and os.path.lexists(receipt["retired_root"])
                        and _deletion_identity(receipt["retired_root"]) == receipt["identity"]):
                    os.replace(receipt["retired_root"], root)
                    journal.unlink(missing_ok=True)
            raise
    if on_detached is not None:
        on_detached()
    if receipt is not None:
        _purge_detached_project(receipt, journal)
    return True
