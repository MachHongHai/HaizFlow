"""Manage the shared Media Library through the same controller as the desktop."""

import hashlib
from pathlib import Path
from typing import Literal

from haizflow.services import media_library, project_store
from haizflow.services.video_download import validate_video_url


class McpLibraryCommands:
    def _library_status(self) -> dict:
        library = self.host.mediaLibrary
        link = library.urlImporter
        summary = library.summary
        return {
            "busy": bool(library.state or link.busy),
            "state": library.state or "idle",
            "summary": {key: summary[key] for key in ("added", "duplicates", "failed", "lastId", "error")
                        if key in summary},
            "link": {"state": link.state, "progress": link.progress, "platform": link.platform,
                     "title": link.title, "detail": self._safe_detail(link.status)},
        }

    def _library_add_files(self, paths: list[str]) -> dict:
        if not 1 <= len(paths) <= 50:
            raise ValueError("Add 1–50 media files at a time.")
        if any(path.startswith(("\\\\", "//")) or Path(path).drive.startswith("\\\\") for path in paths):
            raise ValueError("Choose local media files, not network or device paths.")
        extensions = set().union(*media_library.EXTENSIONS.values())
        files = list(dict.fromkeys(str(self._local_file(path, extensions)) for path in paths))
        return self._accepted(self.host.mediaLibrary.add_local_files(files))

    def _library_download_records(self, project_id):
        if self._known_project(project_id)["project_type"] != "download":
            raise ValueError("Choose a Download project ID from projects.")
        rows = project_store.list_download_project_videos(include_audio=True, project_key=project_id)
        return {
            hashlib.sha256(f"{row['item_id']}:{row['file_size']}:{row['modified_ns']}".encode()).hexdigest(): row
            for row in rows
        }

    def _library_downloads(self, project_id: str, offset: int = 0, limit: int = 20) -> dict:
        from haizflow.desktop.mcp_commands import page

        rows = self._library_download_records(project_id)
        return page([{"download_id": identifier, "name": row["file_name"], "category": row["category"],
                      "bytes": row["file_size"]} for identifier, row in rows.items()], offset, min(limit, 50))

    def _library_add_downloads(self, project_id: str, download_ids: list[str]) -> dict:
        if not 1 <= len(download_ids) <= 50 or len(set(download_ids)) != len(download_ids):
            raise ValueError("Choose 1–50 unique download IDs.")
        rows = self._library_download_records(project_id)
        if not set(download_ids).issubset(rows):
            raise ValueError("A download is unknown or has changed. Read library_downloads again.")
        try:
            files = [project_store.resolve_library_download(rows[identifier]) for identifier in download_ids]
        except (OSError, RuntimeError, ValueError):
            raise ValueError("A downloaded file is unavailable. Read library_downloads again.") from None
        return self._accepted(self.host.mediaLibrary.add_downloaded_files(files))

    def _library_link_inspect(self, url: str) -> dict:
        self.bridge.require("online")
        library = self.host.mediaLibrary
        if library.state or library.urlImporter.busy:
            raise ValueError("Wait for the current library task.")
        normalized, _ = validate_video_url(url)
        library.urlImporter.begin("single")
        library.urlImporter.inspect(normalized)
        return self._accepted(library.urlImporter.busy)

    def _library_link_start(self, url: str, kind: Literal["video", "audio"] = "video") -> dict:
        self.bridge.require("online")
        library = self.host.mediaLibrary
        normalized, _ = validate_video_url(url)
        if library.urlImporter.state not in {"ready", "retry"} or library.urlImporter.url != normalized:
            raise ValueError("Inspect this exact link and wait until it is ready in library_status.")
        return self._accepted(library.downloadLink(kind == "audio"))

    def _library_link_cancel(self, url: str) -> dict:
        importer = self.host.mediaLibrary.urlImporter
        normalized, _ = validate_video_url(url)
        if not importer.busy or importer.url != normalized:
            raise ValueError("That link is not the active library task.")
        importer.cancel()
        return self._accepted()

    def _library_remove(self, media_ids: list[str]) -> dict:
        self.bridge.require("delete")
        if not 1 <= len(media_ids) <= 50 or len(set(media_ids)) != len(media_ids):
            raise ValueError("Choose 1–50 unique IDs from library_items.")
        return self._accepted(self.host.mediaLibrary.removeMany(media_ids))
