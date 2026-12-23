from __future__ import annotations

import base64
import time
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread

from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from haizflow.services import tiktok_shop as shop

_OFFER_DURATION = 6.0
_PHOTO_DURATION = 3.0


def local_preview_catalog(root: Path, *, frozen: bool) -> Path | None:
    if frozen:
        return None
    path = root / "build" / "tiktok-shop-local" / "tiktok-shop.json"
    return path if path.is_file() else None


def _read_local(path: Path, limit: int) -> bytes:
    with path.open("rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Local shop preview file is too large")
    return data


def _load_offer(path: Path, mailbox: SimpleQueue, started: float, preview: Path | None) -> None:
    if preview is None:
        catalog = shop.load_catalog(path, started + 4.0)
    else:
        try:
            catalog = shop.parse_catalog(_read_local(preview, shop.MAX_JSON))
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


class TikTokShopController(QObject):
    productsChanged = Signal()
    imagesChanged = Signal()

    def __init__(
        self, cache_path: Path, parent: QObject | None = None, *, preview_catalog: Path | None = None
    ) -> None:
        super().__init__(parent)
        self._cache_path = cache_path
        self._preview_catalog = preview_catalog
        self._products: list[dict] = []
        self._images: dict[str, str] = {}
        self._mailbox: SimpleQueue = SimpleQueue()
        self._started: float | None = None
        self._poll = QTimer(self, interval=75)
        self._poll.timeout.connect(self._receive)

    @Property("QVariantList", notify=productsChanged)
    def products(self) -> list[dict]:
        # QML sends only a row index on click; never hand it a remote URL to open.
        return [{key: row[key] for key in ("name", "description", "image")} for row in self._products]

    @Property("QVariantMap", notify=imagesChanged)
    def images(self) -> dict[str, str]:
        return self._images

    @Slot()
    def start(self) -> None:
        if self._started is not None:
            return
        self._started = time.monotonic()
        Thread(
            target=_load_offer,
            args=(self._cache_path, self._mailbox, self._started, self._preview_catalog),
            daemon=True,
            name="tiktok-shop-catalog",
        ).start()
        self._poll.start()

    @Slot()
    def stop_refresh(self) -> None:
        self._poll.stop()

    def _receive(self) -> None:
        if self._started is None:
            return
        elapsed = time.monotonic() - self._started
        if elapsed >= _OFFER_DURATION + _PHOTO_DURATION:
            self.stop_refresh()
            return
        while True:
            try:
                event, payload = self._mailbox.get_nowait()
            except Empty:
                return
            if event == "done":
                self.stop_refresh()
                return
            if event == "products" and elapsed < _OFFER_DURATION:
                self._products = payload
                self.productsChanged.emit()
            if event == "images" and self._products:
                self._images = payload
                self.imagesChanged.emit()

    @Slot(int, result=bool)
    def openProduct(self, index: int) -> bool:
        if not 0 <= index < len(self._products):
            return False
        if self._preview_catalog is not None:
            QMessageBox.information(
                None, "TikTok Shop · Bản xem thử", "Đây là sản phẩm mẫu, không mở liên kết bán hàng."
            )
            return True
        link = self._products[index]["url"]
        if not shop.valid_product_link(link):
            return False
        url = QUrl.fromEncoded(link.encode("ascii"), QUrl.ParsingMode.StrictMode)
        return url.isValid() and QDesktopServices.openUrl(url)
