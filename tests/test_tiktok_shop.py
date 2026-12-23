import io
import json
import time
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from haizflow.desktop import tiktok_shop_controller as desktop
from haizflow.services import tiktok_shop as shop

QML_DIR = Path(__file__).resolve().parents[1] / "src" / "haizflow" / "desktop" / "qml"
LINK = "https://vt.tiktok.com/Zexample/?ref=one%2Btwo"
PRODUCT = {"name": "Sản phẩm thử", "description": "Chỉ dùng kiểm thử", "url": LINK, "image": "sample.jpg"}


def catalog(enabled=True, products=None):
    return {"version": 1, "enabled": enabled, "products": [PRODUCT] if products is None else products}


@pytest.mark.parametrize("url", [
    "https://vm.tiktok.com/ZMtest/",
    LINK,
    "https://www.tiktok.com/t/ZMtest/",
    "https://www.tiktok.com/shop/p/name/123456",
    "https://shop.tiktok.com/view/product/123456",
])
def test_accepts_supported_product_link(url):
    assert shop.valid_product_link(url)


@pytest.mark.parametrize("url", [
    "http://vt.tiktok.com/Ztest/",
    "https://vt.tiktok.com.evil.invalid/Ztest/",
    "https://vt.tiktok.com:444/Ztest/",
    "https://vt.tiktok.com@evil.invalid/Ztest/",
    "https://evil.invalid\\@vt.tiktok.com/Ztest/",
    "https://vt.tiktok.com/%2f%2fevil.invalid/",
    "https://vt.tiktok.com/te\nst/",
    "https://www.tiktok.com/login",
    "file:///C:/app",
    "javascript:alert(1)",
])
def test_rejects_non_product_or_non_https_destination(url):
    assert not shop.valid_product_link(url)


def test_validation_rejects_invalid_size_paths_and_duplicates():
    assert shop.validate_catalog(catalog())["products"][0]["url"] == LINK
    for entry in (
        {**PRODUCT, "image": "../media/sample.jpg"},
        {**PRODUCT, "image": "https://example.invalid/sample.jpg"},
        {**PRODUCT, "image": "sample.svg"},
        {**PRODUCT, "description": "123\u202eevil"},
        {**PRODUCT, "name": "x" * 101},
        {**PRODUCT, "command": "open"},
    ):
        with pytest.raises(ValueError):
            shop.validate_catalog(catalog(products=[entry]))
    with pytest.raises(ValueError):
        shop.validate_catalog(catalog(products=[PRODUCT, PRODUCT]))
    with pytest.raises(ValueError):
        shop.parse_catalog(b'{"version":1,"version":1,"enabled":false,"products":[]}')
    with pytest.raises(ValueError):
        shop.parse_catalog(b" " * (shop.MAX_JSON + 1))


def test_bad_response_keeps_cache_and_disabled_replaces_it(tmp_path, monkeypatch):
    path = tmp_path / "shop.json"
    body = json.dumps(catalog()).encode()

    def download(url, limit, deadline):
        assert url == shop.CATALOG_URL and limit == shop.MAX_JSON
        return body

    monkeypatch.setattr(shop, "download", download)
    assert shop.load_catalog(path, time.monotonic() + 1) == catalog()
    assert not list(tmp_path.glob("tmp*"))
    good = path.read_bytes()
    body = b"bad"
    assert shop.load_catalog(path, time.monotonic() + 1) == catalog()
    assert path.read_bytes() == good
    body = json.dumps(catalog(False, [])).encode()
    assert not shop.load_catalog(path, time.monotonic() + 1)["enabled"]
    body = b"bad"
    assert not shop.load_catalog(path, time.monotonic() + 1)["enabled"]
    assert shop.cached_catalog(path, now=time.time() + shop.MAX_CACHE_AGE + 1) is None


def test_thumbnail_is_small_and_strips_metadata():
    raw = io.BytesIO()
    exif = Image.Exif()
    exif[270] = "private metadata"
    Image.new("RGBA", (500, 100), "#bb7722").save(raw, format="PNG", exif=exif)
    with Image.open(io.BytesIO(shop.thumbnail(raw.getvalue()))) as result:
        assert result.format == "JPEG"
        assert result.size == (256, 51)
        assert not result.getexif()
    with pytest.raises(ValueError):
        shop.thumbnail(raw.getvalue(), max_pixels=10)


def test_download_declines_redirect_and_caps_body(monkeypatch):
    import urllib.request

    class Response(io.BytesIO):
        status = 200
        headers = {}

    def build_opener(handler):
        assert handler.redirect_request(None, None, 302, "", {}, "https://other.invalid") is None
        return type("FakeOpener", (), {"open": lambda self, request, timeout: Response(b"1234")})()

    monkeypatch.setattr(urllib.request, "build_opener", build_opener)
    assert shop.download(shop.CATALOG_URL, 4, time.monotonic() + 1) == b"1234"
    with pytest.raises(ValueError):
        shop.download(shop.CATALOG_URL, 3, time.monotonic() + 1)


def test_start_fetches_once_without_waiting_for_network(tmp_path, monkeypatch):
    from threading import Event

    app = QGuiApplication.instance() or QGuiApplication([])
    controller = desktop.TikTokShopController(tmp_path / "shop.json")
    release = Event()
    started = Event()
    calls = []

    def load(path, deadline):
        calls.append(path)
        started.set()
        assert release.wait(2)
        return catalog(products=[{**PRODUCT, "image": ""}])

    monkeypatch.setattr(shop, "load_catalog", load)
    try:
        controller.start()
        controller.start()
        assert started.wait(1) and not controller.products
        assert len(calls) == 1
    finally:
        release.set()
    assert _wait_for(lambda: bool(controller.products))
    assert "url" not in controller.products[0]
    controller.stop_refresh()
    assert app is not None


def test_source_preview_reads_local_products_and_never_opens_links(tmp_path, monkeypatch):
    app = QGuiApplication.instance() or QGuiApplication([])
    fixture = tmp_path / "build" / "tiktok-shop-local" / "tiktok-shop.json"
    assert desktop.local_preview_catalog(tmp_path, frozen=False) is None
    shop.atomic_write(fixture, json.dumps(catalog()).encode())
    assert desktop.local_preview_catalog(tmp_path, frozen=False) == fixture
    assert desktop.local_preview_catalog(tmp_path, frozen=True) is None
    photo = io.BytesIO()
    Image.new("RGB", (60, 60), "#332211").save(photo, format="JPEG")
    shop.atomic_write(fixture.parent / "media" / "sample.jpg", photo.getvalue())

    def unexpected_call(*args, **kwargs):
        pytest.fail("The source preview must not use the network or open an external URL")

    monkeypatch.setattr(shop, "download", unexpected_call)
    monkeypatch.setattr(desktop.QDesktopServices, "openUrl", unexpected_call)
    info = []
    monkeypatch.setattr(desktop.QMessageBox, "information", lambda *args: info.append(args[-1]))
    cache_path = tmp_path / "remote-cache.json"
    controller = desktop.TikTokShopController(cache_path, preview_catalog=fixture)
    controller.start()
    try:
        assert _wait_for(lambda: "sample.jpg" in controller.images)
        assert len(controller.products) == 1
        assert controller.images["sample.jpg"].startswith("data:image/jpeg;base64,")
        assert controller.openProduct(0) and info
        assert not cache_path.exists()
    finally:
        controller.stop_refresh()
    assert app is not None


@pytest.mark.parametrize("dismiss", ["escape", "close", "leave", "busy"])
def test_qml_shop_modal_is_explicitly_dismissed_and_does_not_reopen(tmp_path, monkeypatch, dismiss):
    app = QGuiApplication.instance() or QGuiApplication([])
    controller = desktop.TikTokShopController(tmp_path / "shop.json")
    opened = []
    monkeypatch.setattr(desktop.QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded())) or True)
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("testCatalog", controller)
    component = QQmlComponent(engine)
    component.setData(f'''
import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    id: testWindow
    width: 1120; height: 720; visible: true
    property bool onHome: true
    property bool blocked: false
    property alias dialogVisible: offer.dialogVisible
    property alias clicks: underlying.clicks
    Button {{
        id: underlying
        property int clicks: 0
        onClicked: clicks += 1
    }}
    StartupShopOffer {{
        id: offer
        catalog: testCatalog
        startupPage: testWindow.onHome
        canOpen: !testWindow.blocked
    }}
}}
'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None, [error.toString() for error in component.errors()]
    try:
        assert not window.property("dialogVisible")
        if dismiss == "leave":
            window.setProperty("onHome", False)
            window.setProperty("onHome", True)
        if dismiss == "busy":
            window.setProperty("blocked", True)
        controller._products = [PRODUCT]
        controller.productsChanged.emit()
        if dismiss in ("leave", "busy"):
            window.setProperty("blocked", False)
            controller.productsChanged.emit()
            QTest.qWait(80)
            assert not window.property("dialogVisible")
            return
        assert _wait_for(lambda: window.property("dialogVisible"))
        assert opened == []
        assert not controller.openProduct(99)
        assert controller.openProduct(0)
        assert opened == [LINK.encode("ascii")]
        QTest.qWait(250)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=QPoint(8, 8))
        assert window.property("dialogVisible")
        assert not window.property("clicks")
        close = window.findChild(QQuickItem, "tiktokShopCloseButton")
        assert close is not None
        if dismiss == "escape":
            QTest.keyClick(window, Qt.Key.Key_Escape)
        else:
            center = close.mapToScene(close.boundingRect().center()).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
        assert _wait_for(lambda: not window.property("dialogVisible"))
        controller.productsChanged.emit()
        QTest.qWait(50)
        assert not window.property("dialogVisible")
    finally:
        window.close()
        engine.deleteLater()
        app.processEvents()


def _wait_for(condition):
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if condition():
            return True
        QTest.qWait(15)
    return False
