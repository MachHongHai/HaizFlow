"""Asynchronous adapter shared by the library page and project pickers."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, Property, Qt, QUrl, Signal, Slot

from haizflow.desktop.localization import QFileDialog, native_media_dialog_directory
from haizflow.desktop.url_import import VideoUrlImportCoordinator
from haizflow.services import media_library

_LOG = logging.getLogger(__name__)


class MediaLibraryController(QObject):
    changed = Signal()
    _completed = Signal(object)

    def __init__(self, host):
        super().__init__(host)
        self._host = host
        self._items = []
        self._state = ""
        self._summary = {}
        self._cancel = threading.Event()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="media-library")
        self._completed.connect(self._finish, Qt.QueuedConnection)
        self._url_importer = VideoUrlImportCoordinator(self)
        session = getattr(host, "_douyin_session", None)
        if session is not None:
            self._url_importer.set_request_guard(session.request_error)
        self._url_importer.downloadReady.connect(self._accept_link_download)

    @Property(QObject, constant=True)
    def urlImporter(self):
        return self._url_importer

    @Slot(bool, result=bool)
    def downloadLink(self, audio_only):
        if self._state or self._cancel.is_set():
            return False
        try:
            destination = media_library.download_root()
        except (OSError, ValueError):
            self._url_importer.complete_import(False, "The library storage is unavailable.")
            return False
        return self._url_importer.start_download(str(destination), audio=audio_only, require_audio=False)

    @Slot(str, str, str)
    def _accept_link_download(self, path, workspace, mode):
        link = (self._url_importer.title, self._url_importer.cancellation)
        if not self._start("adding", (path,), link=link):
            self._url_importer.complete_import(False, "The library is busy. Try again.")

    def add_downloaded_files(self, paths):
        return self.add_local_files(paths)

    def add_local_files(self, paths):
        return bool(paths and not self._url_importer.busy and self._start("adding", tuple(paths)))

    @Property("QVariantList", notify=changed)
    def items(self):
        return self._items

    @Property(str, notify=changed)
    def state(self):
        return self._state

    @Property("QVariantMap", notify=changed)
    def summary(self):
        return self._summary

    @Slot()
    def refresh(self):
        if not self._url_importer.busy:
            self._start("loading", ())

    @Slot(str)
    def addFiles(self, usage):
        if self._state or self._url_importer.busy:
            return
        if usage == "watermark-video":
            extensions = media_library.WATERMARK_VIDEO_EXTENSIONS
        elif usage == "source":
            extensions = media_library.EXTENSIONS["video"] | media_library.EXTENSIONS["audio"]
        else:
            extensions = media_library.EXTENSIONS.get(usage) or set().union(*media_library.EXTENSIONS.values())
        extension_filter = " ".join("*" + ext for ext in sorted(extensions))
        english = getattr(self._host, "_settings_language", "vi") == "en"
        files, _ = QFileDialog.getOpenFileNames(None, "Add to library" if english else "Thêm vào thư viện",
            native_media_dialog_directory(), ("Media files" if english else "Tệp đa phương tiện") + f" ({extension_filter})")
        if files:
            self.add_local_files(files)

    @Slot(str, result=bool)
    def remove(self, media_id):
        return self.removeMany([media_id])

    @Slot("QVariantList", result=bool)
    def removeMany(self, media_ids):
        if self._state or getattr(self._host, "mediaImportBusy", False) or self._url_importer.busy:
            return False
        ids = tuple(dict.fromkeys(media_ids))
        if not ids or any(not media_library.find_path(media_id, "all") for media_id in ids):
            return False
        return self._start("removing", ids)

    @Slot(str, str, result=str)
    def pathFor(self, media_id, usage):
        return media_library.find_path(media_id, usage)

    def _start(self, state, args, *, link=None):
        if self._state or self._cancel.is_set():
            return False
        self._state = state
        if state != "loading":
            self._summary = {}
        self.changed.emit()
        self._executor.submit(self._work, state, args, link)
        return True

    def _work(self, state, args, link=None):
        result = {"state": state, "added": 0, "duplicates": 0, "failed": 0, "lastId": ""}
        if link:
            result["urlImport"] = True
        try:
            if state == "adding":
                for filename in args:
                    try:
                        if link:
                            title, cancel = link
                            identifier, added = media_library.add_file(filename, cancel, display_title=title)
                        else:
                            identifier, added = media_library.add_file(filename, self._cancel)
                        result["lastId"] = identifier
                        result["added" if added else "duplicates"] += 1
                    except media_library.ImportCancelled:
                        if not link:
                            return
                        result["cancelled"] = True
                        break
                    except Exception as exc:
                        result["failed"] += 1
                        _LOG.warning("Library import failed for %s: %s", Path(filename).name, exc)
            elif state == "removing":
                for media_id in args:
                    if self._cancel.is_set():
                        return
                    try:
                        media_library.remove_item(media_id)
                    except (OSError, ValueError) as exc:
                        result["error"] = True
                        result["failed"] += 1
                        _LOG.warning("Could not remove library item %s: %s", media_id, exc)
            result["items"] = media_library.list_items()
        except Exception as exc:
            _LOG.warning("Could not update library: %s", exc)
            result["error"] = True
        if not self._cancel.is_set():
            self._completed.emit(result)

    @Slot(object)
    def _finish(self, result):
        self._state = ""
        if "items" in result:
            self._items = [{**{key: value for key, value in row.items() if key not in {"path", "thumbnail"}},
                            "mediaUrl": QUrl.fromLocalFile(row["path"]),
                            "thumbnailUrl": QUrl.fromLocalFile(row["thumbnail"]) if row["thumbnail"] else QUrl()}
                           for row in result["items"]]
        if result["state"] != "loading" or result.get("error"):
            self._summary = {} if result.get("cancelled") else {key: value for key, value in result.items() if key != "items"}
        self.changed.emit()
        if result.get("urlImport"):
            self._url_importer.complete_import(
                bool(result["added"] or result["duplicates"]),
                "" if result.get("cancelled") or result["added"] or result["duplicates"] else "Could not add the downloaded media to the library.",
                cancelled=bool(result.get("cancelled")),
                success_status="Added to library",
            )

    def shutdown(self):
        self._cancel.set()
        self._url_importer.cancel()
        self._executor.shutdown(wait=True, cancel_futures=True)
        self._url_importer.shutdown()
