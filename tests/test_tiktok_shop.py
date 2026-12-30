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
VIDEO_LINK = "https://www.tiktok.com/@example/video/123456789?ref=one%2Btwo"
PRODUCT = {"name": "Sản phẩm thử", "description": "Chỉ dùng kiểm thử", "url": LINK, "image": "sample.jpg"}


def catalog(enabled=True, products=None):
    return {"version": 1, "enabled": enabled, "products": [dict(PRODUCT)] if products is None else products}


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
        assert limit == shop.MAX_JSON
        if url == shop.VIDEO_CATALOG_URL:
            raise shop._CatalogNotFound
        assert url == shop.CATALOG_URL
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


def test_video_catalog_is_optional_strict_and_cached(tmp_path, monkeypatch):
    updated = {**catalog(products=[{**PRODUCT, "video_url": VIDEO_LINK}]), "version": 3}
    assert shop.valid_video_link(VIDEO_LINK)
    for link in ("https://www.tiktok.com/shop/p/12", "https://www.tiktok.com.evil.invalid/@a/video/1",
                 "https://www.tiktok.com@evil.invalid/@a/video/1", "file:///C:/test"):
        assert not shop.valid_video_link(link)
        with pytest.raises(ValueError):
            shop.validate_catalog({**updated, "products": [{**PRODUCT, "video_url": link}]}, video_links=True)
    with pytest.raises(ValueError):
        shop.validate_catalog({**updated, "products": [{**PRODUCT, "video_url": LINK}]}, video_links=True)
    with pytest.raises(ValueError):
        shop.validate_catalog(updated)
    visited = []
    monkeypatch.setattr(shop, "download", lambda url, *_: visited.append(url) or json.dumps(updated).encode())
    path = tmp_path / "shop.json"
    assert shop.load_catalog(path, time.monotonic() + 1) == updated
    assert visited == [shop.VIDEO_CATALOG_URL]
    assert shop.cached_catalog(path, now=time.time()) == updated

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
    folder = tmp_path / "build" / "tiktok-shop-local"
    fixture = folder / "tiktok-shop-v3.json"
    assert desktop.local_preview_catalog(tmp_path, frozen=False) is None
    legacy = folder / "tiktok-shop.json"
    shop.atomic_write(legacy, json.dumps(catalog()).encode())
    assert desktop.local_preview_catalog(tmp_path, frozen=False) == legacy
    local_catalog = catalog()
    local_catalog["version"] = 3
    local_catalog["products"][0]["video_url"] = VIDEO_LINK
    shop.atomic_write(fixture, json.dumps(local_catalog).encode())
    assert desktop.local_preview_catalog(tmp_path, frozen=False) == fixture
    assert desktop.local_preview_catalog(tmp_path, frozen=True) is None
    assert desktop.local_preview_directory(fixture) == fixture
    directory = folder / "tiktok-products-v3.json"
    shop.atomic_write(directory, json.dumps(local_catalog).encode())
    assert desktop.local_preview_directory(fixture) == directory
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
    directory_controller = desktop.TikTokShopController(tmp_path / "remote-directory.json", preview_catalog=directory, directory=True)
    directory_controller.start()
    try:
        assert _wait_for(lambda: "sample.jpg" in controller.images)
        assert len(controller.products) == 1
        assert controller.images["sample.jpg"].startswith("data:image/jpeg;base64,")
        assert controller.openProduct(0) and info
        assert controller.openVideo(0) and len(info) == 2
        assert _wait_for(lambda: len(directory_controller.products) == 1)
        assert directory_controller.products[0]["hasVideo"] is True
        assert not (tmp_path / "remote-directory.json").exists()
        assert not cache_path.exists()
    finally:
        controller.stop_refresh()
        directory_controller.stop_refresh()
    assert app is not None


@pytest.mark.parametrize("dismiss", ["escape", "close", "leave", "busy", "view_all"])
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
    property int directoryOpens: 0
    property bool overlapped: false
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
        onDirectoryRequested: {{
            testWindow.overlapped = dialogVisible;
            testWindow.directoryOpens += 1;
        }}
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
        count = {"view_all": 6, "close": 3}.get(dismiss, 1)
        controller._products = [
            {**PRODUCT, "name": f"Món {i + 1}", "url": LINK if i == 0 else f"https://vt.tiktok.com/Zsample{i}/"}
            for i in range(count)
        ]
        controller._products[0]["video_url"] = VIDEO_LINK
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
        found = []
        items = [window.contentItem()]
        while items:
            item = items.pop()
            items.extend(item.childItems())
            if item.objectName() == "startupShopProductRow":
                found.append(item)
        assert len(found) == count
        video_buttons = [row.findChild(QQuickItem, "shopVideoOpenButton") for row in found]
        assert sum(bool(button and button.isVisible()) for button in video_buttons) == 1
        visible_row = next(row for row, button in zip(found, video_buttons) if button and button.isVisible())
        for name in ("shopVideoOpenButton", "shopVideoCopyButton"):
            action = visible_row.findChild(QQuickItem, name)
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=action.mapToScene(action.boundingRect().center()).toPoint())
        assert opened[-1] == VIDEO_LINK.encode("ascii")
        assert app.clipboard().text() == VIDEO_LINK
        close = window.findChild(QQuickItem, "startupShopViewAllButton" if dismiss == "view_all" else "tiktokShopCloseButton")
        assert close is not None
        if dismiss == "escape":
            QTest.keyClick(window, Qt.Key.Key_Escape)
        else:
            center = close.mapToScene(close.boundingRect().center()).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
        assert _wait_for(lambda: not window.property("dialogVisible"))
        if dismiss == "view_all":
            assert _wait_for(lambda: window.property("directoryOpens") == 1)
            assert not window.property("overlapped")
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


def test_directory_uses_separate_endpoint_and_cache_without_startup_limit(tmp_path, monkeypatch):
    entries = [{**PRODUCT, "url": f"https://vt.tiktok.com/Zexample{i}/"} for i in range(8)]
    directory = {"version": 2, "enabled": True, "products": entries}
    raw = json.dumps(directory).encode()
    path = tmp_path / "directory.json"
    with pytest.raises(ValueError):
        shop.parse_catalog(raw)
    with pytest.raises(ValueError):
        shop.parse_catalog(json.dumps({**directory, "version": 1}).encode())

    def download(url, limit, deadline):
        if url == shop.VIDEO_DIRECTORY_URL:
            raise shop._CatalogNotFound
        assert url == shop.DIRECTORY_URL and limit == shop.MAX_DIRECTORY_JSON
        return raw

    monkeypatch.setattr(shop, "download", download)
    assert shop.load_catalog(path, time.monotonic() + 1, directory=True) == directory
    raw = b"bad"
    assert shop.load_catalog(path, time.monotonic() + 1, directory=True) == directory
    assert shop.cached_catalog(path, now=time.time()) is None


def test_unpublished_directory_can_show_legacy_published_products(tmp_path, monkeypatch):
    from urllib.error import HTTPError

    requested = []

    def open_request(self, req, *, timeout):
        requested.append(req.full_url)
        if req.full_url in {shop.VIDEO_DIRECTORY_URL, shop.DIRECTORY_URL}:
            raise HTTPError(req.full_url, 404, "No directory", {}, io.BytesIO())
        response = io.BytesIO(json.dumps(catalog()).encode())
        response.status = 200
        response.headers = {}
        return response

    monkeypatch.setattr("urllib.request.OpenerDirector.open", open_request)
    path = tmp_path / "directory.json"
    assert shop.load_catalog(path, time.monotonic() + 1, directory=True) == catalog()
    assert requested == [shop.VIDEO_DIRECTORY_URL, shop.DIRECTORY_URL, shop.CATALOG_URL]
    assert not path.exists()


def test_product_directory_qml_loads_only_when_opened_and_opens_right_product(tmp_path, monkeypatch):
    app = QGuiApplication.instance() or QGuiApplication([])
    calls = []
    opened = []
    rows = [
        {**PRODUCT, "name": "Món %s" % i, "image": "", "url": f"https://vt.tiktok.com/Zexample{i}/"}
        for i in range(8)
    ]

    def load(path, deadline, *, directory):
        calls.append(directory)
        return {"version": 2, "enabled": True, "products": rows}

    monkeypatch.setattr(shop, "load_catalog", load)
    monkeypatch.setattr(desktop.QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded())) or True)
    controller = desktop.TikTokShopController(tmp_path / "directory.json", directory=True)
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("testCatalog", controller)
    component = QQmlComponent(engine)
    component.setData(f'''
import QtQuick
import QtQuick.Controls
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 1120; height: 720; visible: true
    property alias directoryOpen: pageLoader.active
    Loader {{
        id: pageLoader
        anchors.fill: parent
        active: false
        sourceComponent: ProductDirectoryPage {{ catalog: testCatalog }}
    }}
}}
'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None, [error.toString() for error in component.errors()]
    try:
        assert not calls
        window.setProperty("directoryOpen", True)
        assert _wait_for(lambda: len(controller.products) == 8)
        assert calls == [True]
        page = window.findChild(QQuickItem, "productDirectoryPage")
        assert page is not None
        assert page.property("contentWidth") <= 1120
        assert controller.openProduct(7)
        assert opened == [rows[7]["url"].encode("ascii")]
        window.setProperty("directoryOpen", False)
        window.setProperty("directoryOpen", True)
        QTest.qWait(50)
        assert calls == [True]
    finally:
        window.close()
        controller.stop_refresh()
        engine.deleteLater()
        app.processEvents()


def test_product_shop_is_a_dismissible_modal_over_the_current_workspace(tmp_path, monkeypatch):
    app = QGuiApplication.instance() or QGuiApplication([])
    opened = []
    monkeypatch.setattr(desktop.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    catalog_controller = desktop.TikTokShopController(tmp_path / "directory.json", directory=True)
    catalog_controller._started = time.monotonic()
    catalog_controller._status = "ready"
    catalog_controller._products = [
        {**PRODUCT, "image": "", "name": f"Món {i + 1}", "url": f"https://vt.tiktok.com/Zsample{i}/"}
        for i in range(15)
    ]
    catalog_controller._products[12]["video_url"] = VIDEO_LINK
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("testCatalog", catalog_controller)
    component = QQmlComponent(engine)
    component.setData(f'''
import QtQuick
import QtQuick.Controls
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 1120; height: 720; visible: true
    property alias showShop: launch.checked
    property bool shopVisible: loader.status === Loader.Ready && loader.item.visible
    property real shopWidth: shopVisible ? loader.item.width : 0
    property real shopHeight: shopVisible ? loader.item.height : 0
    property string currentWorkspace: "manual-workspace"
    Button {{
        id: launch
        objectName: "openShopInTest"
        checkable: true
        onToggled: if (checked) loader.invoke("open", [])
    }}
    LazyDialogLoader {{
        id: loader
        sourceComponent: ProductShopDialog {{
            catalog: testCatalog
            onClosed: loader.release()
        }}
    }}
}}
'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    try:
        launch = window.findChild(QQuickItem, "openShopInTest")
        assert launch is not None
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=launch.mapToScene(launch.boundingRect().center()).toPoint())
        assert _wait_for(lambda: window.property("shopVisible"))
        assert 1000 <= window.property("shopWidth") < window.width()
        footer = window.findChild(QQuickItem, "productShopDisclosure")
        page = window.findChild(QQuickItem, "productDirectoryPage")
        assert footer is not None and footer.isVisible() and page is not None
        pager_label = window.findChild(QQuickItem, "shopPageLabel")
        assert pager_label.property("text") == "Trang 1 / 2"

        def shown_cards():
            pending = [page]
            cards = []
            while pending:
                item = pending.pop()
                pending.extend(item.childItems())
                if item.objectName() == "directoryProductCard":
                    cards.append(item)
            return sorted(cards, key=lambda item: (item.mapToScene(QPoint(0, 0)).y(), item.mapToScene(QPoint(0, 0)).x()))

        assert len(shown_cards()) == 12
        assert _wait_for(lambda: page.property("contentHeight") > page.height() + 1)
        full_height = window.property("shopHeight")
        footer_position = footer.mapToScene(QPoint(0, 0))
        view = page.property("contentItem")
        view.setProperty("contentY", 200)
        QTest.qWait(40)
        assert view.property("contentY") > 0
        assert footer.mapToScene(QPoint(0, 0)) == footer_position
        assert footer_position.y() + footer.height() > window.height() - 72
        next_page = window.findChild(QQuickItem, "shopNextPageButton")
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=next_page.mapToScene(next_page.boundingRect().center()).toPoint())
        assert _wait_for(lambda: pager_label.property("text") == "Trang 2 / 2")
        cards = shown_cards()
        assert [card.property("name") for card in cards] == ["Món 13", "Món 14", "Món 15"]
        assert abs(cards[0].width() - 208) <= 1
        def centered():
            left = cards[0].mapToItem(page, 0, 0).x()
            right = cards[-1].mapToItem(page, cards[-1].width(), 0).x()
            return abs((left + right) / 2 - page.property("availableWidth") / 2) <= 2

        assert _wait_for(centered)
        assert _wait_for(lambda: abs(page.height() - page.property("contentHeight")) <= 1)
        assert window.property("shopHeight") < full_height
        assert view.property("contentY") == view.property("originY")
        product_button = cards[0].findChild(QQuickItem, "shopProductOpenButton")
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=product_button.mapToScene(product_button.boundingRect().center()).toPoint())
        assert opened == ["https://vt.tiktok.com/Zsample12/"]
        for name in ("shopVideoOpenButton", "shopVideoCopyButton"):
            action = cards[0].findChild(QQuickItem, name)
            assert action and action.isVisible()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=action.mapToScene(action.boundingRect().center()).toPoint())
        assert opened[-1] == VIDEO_LINK
        assert app.clipboard().text() == VIDEO_LINK
        QTest.keyClick(window, Qt.Key.Key_Escape)
        assert _wait_for(lambda: not window.property("shopVisible"))
        assert window.property("currentWorkspace") == "manual-workspace"
    finally:
        window.close()
        engine.deleteLater()
        app.processEvents()
