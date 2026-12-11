"""Asynchronous adapter shared by the library page and project pickers."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, Property, Qt, QUrl, Signal, Slot

from haizflow.desktop.localization import QFileDialog, native_media_dialog_directory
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
        self._start("loading", ())

    @Slot(str)
    def addFiles(self, usage):
        if self._state:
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
            self._start("adding", tuple(files))

    @Slot(str, result=bool)
    def remove(self, media_id):
        if getattr(self._host, "mediaImportBusy", False):
            return False
        return self._start("removing", (media_id,))

    @Slot(str, str, result=str)
    def pathFor(self, media_id, usage):
        return media_library.find_path(media_id, usage)

    def _start(self, state, args):
        if self._state or self._cancel.is_set():
            return False
        self._state = state
        if state != "loading":
            self._summary = {}
        self.changed.emit()
        self._executor.submit(self._work, state, args)
        return True

    def _work(self, state, args):
        result = {"state": state, "added": 0, "duplicates": 0, "failed": 0, "lastId": ""}
        try:
            if state == "adding":
                for filename in args:
                    try:
                        identifier, added = media_library.add_file(filename, self._cancel)
                        result["lastId"] = identifier
                        result["added" if added else "duplicates"] += 1
                    except media_library.ImportCancelled:
                        return
                    except Exception as exc:
                        result["failed"] += 1
                        _LOG.warning("Library import failed for %s: %s", Path(filename).name, exc)
            elif state == "removing":
                media_library.remove_item(args[0])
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
            self._summary = {key: value for key, value in result.items() if key != "items"}
        self.changed.emit()

    def shutdown(self):
        self._cancel.set()
        self._executor.shutdown(wait=True, cancel_futures=True)
