from __future__ import annotations

import base64
import time
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread

from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QMessageBox

from haizflow.services import tiktok_shop as shop

_OFFER_DURATION = 6.0
_PHOTO_DURATION = 3.0
_LOCAL_OFFER_FILES = ("tiktok-shop-v3.json", "tiktok-shop.json")
_LOCAL_DIRECTORY_FILES = ("tiktok-products-v3.json", "tiktok-products.json")


def _first_preview_file(folder: Path, names: tuple[str, ...]) -> Path | None:
    return next((path for name in names if (path := folder / name).is_file()), None)


def local_preview_catalog(root: Path, *, frozen: bool) -> Path | None:
    if frozen:
        return None
    return _first_preview_file(root / "build" / "tiktok-shop-local", _LOCAL_OFFER_FILES)


def local_preview_directory(catalog: Path | None) -> Path | None:
    if catalog is None:
        return None
    return _first_preview_file(catalog.parent, _LOCAL_DIRECTORY_FILES) or catalog


def _read_local(path: Path, limit: int) -> bytes:
    with path.open("rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Local shop preview file is too large")
    return data


def _read_local_catalog(path: Path, *, directory: bool = False) -> dict:
    raw = _read_local(path, shop.MAX_DIRECTORY_JSON if directory else shop.MAX_JSON)
    try:
        return shop.parse_catalog(raw, directory=directory, video_links=True)
    except ValueError:
        return shop.parse_catalog(raw, directory=directory)


def _load_offer(path: Path, mailbox: SimpleQueue, started: float, preview: Path | None) -> None:
    if preview is None:
        catalog = shop.load_catalog(path, started + 4.0)
    else:
        try:
            catalog = _read_local_catalog(preview)
        except (OSError, ValueError):
            catalog = None
    products = (catalog["products"] if catalog and catalog["enabled"] else [])
    mailbox.put(("products", products))
    if products:
        images = {}
        deadline = time.monotonic() + _PHOTO_DURATION
        for product in products:
            name = product["image"]
            if not name or name in images or time.monotonic() >= deadline:
                continue
            try:
                raw = (
                    _read_local(preview.parent / "media" / name, shop.MAX_PHOTO)
                    if preview is not None
                    else shop.download(shop.CATALOG_ROOT + "media/" + name, shop.MAX_PHOTO, deadline)
                )
                images[name] = "data:image/jpeg;base64," + base64.b64encode(shop.thumbnail(raw)).decode("ascii")
            except (OSError, ValueError, SyntaxError, OverflowError):
                images[name] = ""
        if images:
            mailbox.put(("images", images))
    mailbox.put(("done", None))


def _load_directory(path: Path, mailbox: SimpleQueue, started: float, preview: Path | None) -> None:
    try:
        if preview is None:
            catalog = shop.load_catalog(path, started + 4.0, directory=True)
        else:
            catalog = _read_local_catalog(preview, directory=preview.name not in _LOCAL_OFFER_FILES)
    except (OSError, ValueError):
        catalog = None
    if catalog is None:
        mailbox.put(("unavailable", None))
        mailbox.put(("done", None))
        return
    products = catalog["products"] if catalog["enabled"] else []
    mailbox.put(("products", products))
    pending: SimpleQueue[str] = SimpleQueue()
    names = {product["image"] for product in products if product["image"]}
    for name in names:
        pending.put(name)

    def load_images() -> None:
        while time.monotonic() < started + 18.0:
            try:
                name = pending.get_nowait()
            except Empty:
                return
            try:
                raw = (
                    _read_local(preview.parent / "media" / name, shop.MAX_PHOTO)
                    if preview is not None
                    else shop.download(shop.CATALOG_ROOT + "media/" + name, shop.MAX_PHOTO, started + 18.0)
                )
                image = "data:image/jpeg;base64," + base64.b64encode(shop.thumbnail(raw)).decode("ascii")
                mailbox.put(("image", (name, image)))
            except (OSError, ValueError, SyntaxError, OverflowError):
                continue

    workers = [Thread(target=load_images, daemon=True) for _ in range(min(len(names), 4))]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    mailbox.put(("done", None))


class TikTokShopController(QObject):
    productsChanged = Signal()
    imagesChanged = Signal()
    statusChanged = Signal()

    def __init__(
        self, cache_path: Path, parent: QObject | None = None, *, preview_catalog: Path | None = None,
        directory: bool = False,
    ) -> None:
        super().__init__(parent)
        self._cache_path = cache_path
        self._preview_catalog = preview_catalog
        self._directory = directory
        self._status = "idle"
        self._products: list[dict] = []
        self._images: dict[str, str] = {}
        self._mailbox: SimpleQueue = SimpleQueue()
        self._started: float | None = None
        self._poll = QTimer(self, interval=75)
        self._poll.timeout.connect(self._receive)

    @Property("QVariantList", notify=productsChanged)
    def products(self) -> list[dict]:
        # Keep opening links behind the controller; QML requests display text separately.
        return [{**{key: row[key] for key in ("name", "description", "image")},
                 "hasVideo": bool(self._video_link(index))} for index, row in enumerate(self._products)]

    @Property("QVariantMap", notify=imagesChanged)
    def images(self) -> dict[str, str]:
        return self._images

    @Property(str, notify=statusChanged)
    def status(self) -> str:
        return self._status

    def _set_status(self, status: str) -> None:
        if self._status != status:
            self._status = status
            self.statusChanged.emit()

    @Slot()
    def start(self) -> None:
        if self._started is not None:
            return
        self._started = time.monotonic()
        self._set_status("loading")
        Thread(
            target=_load_directory if self._directory else _load_offer,
            args=(self._cache_path, self._mailbox, self._started, self._preview_catalog),
            daemon=True,
            name="tiktok-shop-catalog",
        ).start()
        self._poll.start()

    @Slot()
    def retry(self) -> None:
        if self._directory and self._status == "unavailable" and not self._poll.isActive():
            self._started = None
            self._mailbox = SimpleQueue()
            self.start()

    @Slot()
    def stop_refresh(self) -> None:
        self._poll.stop()

    def _receive(self) -> None:
        if self._started is None:
            return
        elapsed = time.monotonic() - self._started
        if elapsed >= (21.0 if self._directory else _OFFER_DURATION + _PHOTO_DURATION):
            if self._status == "loading":
                self._set_status("unavailable")
            self.stop_refresh()
            return
        images_changed = False
        while True:
            try:
                event, payload = self._mailbox.get_nowait()
            except Empty:
                break
            if event == "done":
                self.stop_refresh()
                break
            if event == "unavailable":
                self._set_status("unavailable")
            if event == "products" and (self._directory or elapsed < _OFFER_DURATION):
                self._products = payload
                self._set_status("ready")
                self.productsChanged.emit()
            if event == "images" and self._products:
                self._images = payload
                images_changed = True
            if event == "image":
                name, image = payload
                self._images[name] = image
                images_changed = True
        if images_changed:
            self.imagesChanged.emit()

    @Slot(int, result=str)
    def productLink(self, index: int) -> str:
        if not 0 <= index < len(self._products):
            return ""
        link = self._products[index].get("url")
        return link if shop.valid_product_link(link) else ""

    @Slot(int, result=bool)
    def openProduct(self, index: int) -> bool:
        if not 0 <= index < len(self._products):
            return False
        if self._preview_catalog is not None:
            QMessageBox.information(
                None, "TikTok Shop · Bản xem thử", "Bản xem thử không mở liên kết bán hàng. Bạn vẫn có thể sao chép link."
            )
            return True
        link = self.productLink(index)
        if not link:
            return False
        url = QUrl.fromEncoded(link.encode("ascii"), QUrl.ParsingMode.StrictMode)
        return url.isValid() and QDesktopServices.openUrl(url)

    def _video_link(self, index: int) -> str:
        if not 0 <= index < len(self._products):
            return ""
        link = self._products[index].get("video_url")
        return link if shop.valid_video_link(link) and link != self.productLink(index) else ""

    @Slot(int, result=bool)
    def openVideo(self, index: int) -> bool:
        link = self._video_link(index)
        if not link:
            return False
        if self._preview_catalog is not None:
            QMessageBox.information(None, "TikTok · Bản xem thử", "Bản xem thử không mở video. Bạn vẫn có thể sao chép link.")
            return True
        url = QUrl.fromEncoded(link.encode("ascii"), QUrl.ParsingMode.StrictMode)
        return url.isValid() and QDesktopServices.openUrl(url)

    @Slot(int, result=bool)
    def copyVideo(self, index: int) -> bool:
        link = self._video_link(index)
        if not link or QGuiApplication.instance() is None:
            return False
        QGuiApplication.clipboard().setText(link)
        return True
