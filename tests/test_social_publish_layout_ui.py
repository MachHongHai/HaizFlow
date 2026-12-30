"""Queue proximity and actual wheel scrolling with a virtualised long list."""

import os
import subprocess
import sys
import time
from pathlib import Path
import unittest

from PySide6.QtCore import QObject, QPoint, QPointF, Property, Qt, QUrl, Slot
from PySide6.QtGui import QFontDatabase, QGuiApplication, QWheelEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlPropertyMap
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from haizflow.desktop.models import SocialPublishListModel


QML_DIR = Path(__file__).resolve().parents[1] / "src/haizflow/desktop/qml"


class BulkController(QObject):
    def __init__(self, model):
        super().__init__()
        self.model = model
        self.requests = []
        self.publications = []

    @Property(str, constant=True)
    def zernioSelectedAccountName(self):
        return "Tài khoản thử"

    @Property(str, constant=True)
    def zernioSelectedPlatform(self):
        return "tiktok"

    @Slot(str, result="QVariantList")
    def removableSocialItemIds(self, project_key):
        if project_key != "posts":
            return []
        items = [self.model.item_at(row) for row in range(self.model.rowCount())]
        return [item["id"] for item in items if item["status"] in {"published", "ready"}]

    @Slot(str, "QVariantList", result="QVariantMap")
    def socialPublishSelectionPlan(self, project_key, ids):
        if project_key != "posts":
            return {}
        items = [self.model.item_at(row) for row in range(self.model.rowCount())]
        ready = [item["id"] for item in items if item["id"] in ids and item["status"] == "ready"]
        return {"target": {"platform": "tiktok", "publishNow": True}, "accountName": self.zernioSelectedAccountName,
                "itemIds": ready, "skipped": len(ids) - len(ready)}

    @Slot("QVariantMap", result=bool)
    def publishSelectedSocialItems(self, plan):
        self.publications.append(plan)
        return True

    @Slot(str, "QVariantList", result=bool)
    def removeSocialPublishItems(self, project_key, ids):
        self.requests.append((project_key, ids))
        return True


class SocialPublishLayoutUiTests(unittest.TestCase):
    # The main test process registers the real AppController singleton in
    # other QML engines. Run this mock-controller fixture in its own Qt process.
    __test__ = False
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        for font in ("SegUIVar.ttf", "segoeui.ttf", "SegoeIcons.ttf", "segmdl2.ttf"):
            path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / font
            if path.is_file():
                QFontDatabase.addApplicationFont(str(path))

    def create_page(self, count, height=720):
        engine = QQmlEngine()
        state = QQmlPropertyMap()
        model = SocialPublishListModel()
        model.set_items([{
            "id": f"post-{index}", "file_name": f"Video {index + 1}.mp4",
            "file_path": "", "caption": "Nội dung bài đăng", "hashtags": "#video",
            "post_text": "Nội dung bài đăng #video", "status": "published",
            "error": "", "thumbnail_source": "", "upload_progress": 100,
            "zernio_post_id": f"remote-{index}", "target_platform": "tiktok",
            "platform_post_url": "https://example.com/post", "platform_post_url_verified": True,
        } for index in range(count)])
        for name, value in {
            "projectName": "Hàng đợi", "projectKey": "posts", "tiktokPublishBusy": False, "socialImportBusy": False,
            "tiktokWaitingCount": 0, "tiktokPublishCount": count, "tiktokPublishModel": model,
            "tiktokDefaultCaption": "Nội dung mặc định", "tiktokDefaultHashtags": "#video",
            "zernioApiKeyConfigured": True, "zernioApiKeyVerified": True, "zernioCredentialBusy": False,
            "zernioAccountReady": True, "zernioAccountSyncing": False,
            "zernioOauthSyncPending": False, "zernioConnectedAccountCount": 1,
            "zernioCanPostMore": True, "zernioSelectedAccountIndex": 0,
            "zernioSelectedPlatform": "tiktok", "zernioSelectedAccountName": "Tài khoản",
        }.items():
            state.insert(name, value)
        engine.rootContext().setContextProperty("TestController", state)
        engine.rootContext().setContextProperty("AppController", state)
        self.bulk = BulkController(model)
        engine.rootContext().setContextProperty("BulkController", self.bulk)
        component = QQmlComponent(engine)
        qml = (QML_DIR / "SocialPublishPage.qml").read_text(encoding="utf-8").replace(
            "AppController", "TestController")
        for method in ("removableSocialItemIds", "socialPublishSelectionPlan", "removeSocialPublishItems"):
            qml = qml.replace("TestController." + method, "BulkController." + method)
        qml = qml.replace("SocialPublishConfirmDialog {", "SocialPublishConfirmDialog {\n                controller: BulkController")
        component.setData(qml.encode(),
                          QUrl.fromLocalFile(str(QML_DIR / "SocialPublishPage.qml")))
        self.assertTrue(component.isReady(), "\n".join(error.toString() for error in component.errors()))
        page = component.create()
        self.assertIsNotNone(page)
        window = QQuickWindow()
        window.setColor("#101010")
        window.resize(1280, height)
        page.setParent(window)
        page.setParentItem(window.contentItem())
        page.setSize(window.size())
        window.show()
        QTest.qWait(80)
        self.addCleanup(self.dispose, window, page, engine)
        # Keep the context objects alive until after their QML bindings die.
        self.context_objects = (state, model)
        return window, page

    def dispose(self, window, page, engine):
        window.close()
        page.deleteLater()
        window.deleteLater()
        engine.deleteLater()
        self.app.processEvents()

    def test_short_queue_is_close_to_heading_without_stretching_rows(self):
        window, page = self.create_page(6, height=900)
        header = page.findChild(QQuickItem, "socialQueueHeader")
        surface = page.findChild(QQuickItem, "socialQueueSurface")
        queue = page.findChild(QQuickItem, "socialQueueList")
        header_bottom = header.mapToScene(QPointF(0, header.height())).y()
        surface_top = surface.mapToScene(QPointF()).y()
        self.assertGreaterEqual(surface_top - header_bottom, 0)
        self.assertLessEqual(surface_top - header_bottom, 20)
        self.assertEqual(queue.property("count"), 6)
        self.assertAlmostEqual(queue.property("contentHeight"), 6 * 64, delta=1)
        self.assertLessEqual(surface.height(), 6 * 64 + 1)
        if os.environ.get("HAIZFLOW_UI_CAPTURE"):
            target = QML_DIR.parents[3] / "build" / "social-queue-short.png"
            self.assertTrue(window.grabWindow().save(str(target)))

    def test_bulk_selection_excludes_post_that_starts_uploading(self):
        window, page = self.create_page(4)
        state, model = self.context_objects

        def click(name):
            item = page.findChild(QQuickItem, name)
            self.assertIsNotNone(item, name)
            self.assertTrue(item.isEnabled(), name)
            point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
            QTest.qWait(60)

        click("bulkSelectionStart")
        click("bulkSelectionAll")
        original = dict(model.item_at(1))
        model.update_item(original["id"], {**original, "status": "uploading"})
        QTest.qWait(60)
        QTest.keyClick(window, Qt.Key_Delete)
        QTest.qWait(80)
        click("bulkRemovalConfirm")
        self.assertEqual(self.bulk.requests, [("posts", ["post-0", "post-2", "post-3"])])
        click("bulkSelectionStart")
        click("bulkSelectionAll")
        state.insert("projectKey", "another")
        QTest.qWait(60)
        self.assertFalse(page.findChild(QQuickItem, "bulkSelectionBar").property("active"))

    def test_bulk_publish_needs_confirmation_and_keeps_toggle_position(self):
        window, page = self.create_page(4)
        _, model = self.context_objects
        first = dict(model.item_at(0))
        model.update_item(first["id"], {**first, "status": "ready", "zernio_post_id": ""})

        def click(name):
            item = page.findChild(QQuickItem, name)
            self.assertIsNotNone(item, name)
            self.assertTrue(item.isEnabled(), name)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint())
            QTest.qWait(150)

        toggle = page.findChild(QQuickItem, "bulkSelectionStart")
        position = toggle.mapToScene(QPointF())
        click("bulkSelectionStart")
        self.assertEqual(toggle.objectName(), "bulkSelectionDone")
        self.assertAlmostEqual(toggle.mapToScene(QPointF()).x(), position.x(), delta=1)
        click("bulkSelectionAll")
        click("bulkSelectionSecondary")
        dialog = page.findChild(QObject, "socialPublishConfirmDialog")
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.property("visible"))
        self.assertFalse(self.bulk.publications)
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(150)
        self.assertFalse(self.bulk.publications)
        click("bulkSelectionSecondary")
        click("socialPublishConfirmButton")
        self.assertEqual(len(self.bulk.publications), 1)
        self.assertEqual(self.bulk.publications[0]["itemIds"], ["post-0"])
        self.assertEqual(self.bulk.publications[0]["skipped"], 3)
        self.assertEqual(toggle.objectName(), "bulkSelectionStart")

    def test_long_queue_scrolls_down_up_and_after_resize(self):
        window, page = self.create_page(80)
        queue = page.findChild(QQuickItem, "socialQueueList")
        self.assertGreater(queue.property("contentHeight"), queue.height())
        self.assertGreater(queue.height(), 100)
        surface = page.findChild(QQuickItem, "socialQueueSurface")
        self.assertLessEqual(surface.mapToScene(QPointF(0, surface.height())).y(), page.height() - 12)
        queue.setProperty("contentY", queue.property("contentHeight") - queue.height())
        QTest.qWait(30)
        self.assertAlmostEqual(queue.property("contentY") + queue.height(), queue.property("contentHeight"), delta=1)
        queue.setProperty("contentY", 0)

        def wheel(delta):
            position = queue.mapToScene(QPointF(queue.width() / 2, queue.height() / 2))
            event = QWheelEvent(position, QPointF(window.mapToGlobal(position.toPoint())),
                                QPoint(), QPoint(0, delta), Qt.NoButton, Qt.NoModifier,
                                Qt.NoScrollPhase, False)
            event.setTimestamp(int(time.monotonic() * 1000))
            self.app.sendEvent(window, event)
            QTest.qWait(30)
            for _ in range(60):
                if not queue.property("moving"):
                    break
                QTest.qWait(30)
            self.assertFalse(queue.property("moving"))

        wheel(-1200)
        after_down = queue.property("contentY")
        self.assertGreater(after_down, 0)
        wheel(1200)
        self.assertLess(queue.property("contentY"), after_down)
        window.resize(1280, 540)
        page.setSize(window.size())
        QTest.qWait(30)
        self.assertGreater(queue.height(), 80)
        self.assertLessEqual(surface.mapToScene(QPointF(0, surface.height())).y(), page.height() - 12)
        self.assertGreater(queue.property("contentHeight"), queue.height())
        wheel(-1200)
        self.assertGreater(queue.property("contentY"), 0)

    def test_published_row_actions_remain_enabled_while_other_video_uploads(self):
        window, page = self.create_page(2)
        state, model = self.context_objects
        state.insert("tiktokPublishBusy", True)
        QTest.qWait(30)
        def visual_descendants(item):
            for child in item.childItems():
                yield child
                yield from visual_descendants(child)
        for name in ("socialRemoveButton", "socialPostButton"):
            buttons = [item for item in visual_descendants(page) if item.objectName() == name]
            self.assertEqual(len(buttons), 2)
            self.assertTrue(all(button.isEnabled() for button in buttons), name)

    def test_add_videos_is_available_during_upload_but_not_during_another_import(self):
        _, page = self.create_page(2)
        state, _ = self.context_objects
        add = page.findChild(QQuickItem, "socialAddVideosButton")
        self.assertTrue(add.isEnabled())
        state.insert("tiktokPublishBusy", True)
        QTest.qWait(20)
        self.assertTrue(add.isEnabled())
        state.insert("socialImportBusy", True)
        QTest.qWait(20)
        self.assertFalse(add.isEnabled())
        state.insert("socialImportBusy", False)
        QTest.qWait(20)
        self.assertTrue(add.isEnabled())

    def test_individual_post_can_queue_while_uploading_then_disables_queued_actions(self):
        _, page = self.create_page(1)
        state, model = self.context_objects
        state.insert("tiktokPublishBusy", True)
        item = dict(model.item_at(0))
        item.update(status="ready", zernio_post_id="", upload_progress=0)
        model.update_item(item["id"], item)
        QTest.qWait(30)
        def find_visual(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = find_visual(child, name)
                if found is not None:
                    return found
            return None
        post = find_visual(page, "socialPostButton")
        remove = find_visual(page, "socialRemoveButton")
        self.assertIsNotNone(post)
        self.assertTrue(post.isEnabled())
        item["status"] = "queued_local"
        model.update_item(item["id"], item)
        QTest.qWait(30)
        self.assertFalse(post.isEnabled())
        self.assertFalse(remove.isEnabled())
        item["status"] = "ready"
        model.update_item(item["id"], item)
        QTest.qWait(30)
        self.assertTrue(post.isEnabled())

        item["status"] = "verify_post"
        model.update_item(item["id"], item)
        QTest.qWait(30)
        self.assertFalse(post.isEnabled())
        self.assertFalse(remove.isEnabled())
        state.insert("tiktokPublishBusy", False)
        QTest.qWait(30)
        self.assertTrue(post.isEnabled())
        self.assertEqual(post.property("text"), "Xác nhận chưa đăng")
        self.assertFalse(remove.isEnabled())


def test_social_publish_queue_layout_in_isolated_qt_process():
    completed = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--run-qt-tests"],
                               capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stdout + completed.stderr


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
