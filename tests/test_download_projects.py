import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from haizflow.desktop.media_download_controller import MediaDownloadController
from haizflow.desktop.presenters import build_project_summaries
from haizflow.services import project_store


class DownloadProjectTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.original_index = project_store.PROJECT_INDEX_PATH
        project_store.PROJECT_INDEX_PATH = str(self.root / "runtime" / "projects.json")

    def tearDown(self):
        project_store.PROJECT_INDEX_PATH = self.original_index
        self.temporary.cleanup()

    def test_download_project_is_persisted_with_owned_output_directories(self):
        project = project_store.create_project(
            "Creator archive", str(self.root / "outputs"), "download",
        )

        restored = project_store.list_projects()[0]
        downloads = Path(project_store.project_downloads_dir_for_key(project["key"]))

        self.assertEqual(restored["project_type"], "download")
        self.assertEqual(project["key"], restored["key"])
        self.assertTrue((downloads / "channel").is_dir())
        self.assertTrue((downloads / "video").is_dir())
        self.assertTrue((downloads / "audio").is_dir())
        self.assertEqual(
            build_project_summaries([], [restored])[0]["status"],
            "ready",
        )

    def test_social_publish_project_creates_only_its_owned_directories(self):
        project = project_store.create_project(
            "Social campaign", str(self.root / "outputs"), "publish",
        )
        root = Path(project["project_root"])

        self.assertTrue((root / "publishing" / "media").is_dir())
        self.assertTrue((root / "publishing" / "thumbnails").is_dir())
        self.assertFalse((root / "exports").exists())
        self.assertFalse((root / "videos").exists())

    def test_download_video_catalog_excludes_audio_metadata_and_hidden_files(self):
        project = project_store.create_project(
            "Import source", str(self.root / "outputs"), "download",
        )
        downloads = Path(project_store.project_downloads_dir_for_key(project["key"]))
        (downloads / "channel" / "creator").mkdir(parents=True)
        (downloads / "channel" / "creator" / "first.mp4").write_bytes(b"video")
        (downloads / "video" / "second.mkv").write_bytes(b"video")
        (downloads / "audio" / "sound.mp3").write_bytes(b"audio")
        (downloads / "video" / "details.json").write_text("{}", encoding="utf-8")
        (downloads / "video" / ".partial").mkdir()
        (downloads / "video" / ".partial" / "ignored.mp4").write_bytes(b"partial")

        items = project_store.list_download_project_videos()

        self.assertEqual({item["file_name"] for item in items}, {"first.mp4", "second.mkv"})
        self.assertEqual({item["category"] for item in items}, {"channel", "video"})
        self.assertTrue(all(item["project_key"] == project["key"] for item in items))
        self.assertTrue(all(Path(item["thumbnail_path"]).parent == downloads / ".thumbnails" for item in items))
        self.assertEqual(len({item["thumbnail_path"] for item in items}), len(items))
        library_items = project_store.list_download_project_videos(include_audio=True)
        audio = [item for item in library_items if item["category"] == "audio"]
        self.assertEqual(len(audio), 1)
        self.assertEqual(audio[0]["thumbnail_path"], "")
        self.assertEqual(Path(project_store.resolve_library_download(audio[0])).name, "sound.mp3")

        outside = self.root / "outside.mp3"
        outside.write_bytes(b"audio")
        with self.assertRaises(ValueError):
            project_store.resolve_library_download({**audio[0], "file_path": str(outside)})

    def test_download_picker_select_all_respects_visible_results(self):
        from haizflow.desktop.models import DownloadProjectSourceListModel

        model = DownloadProjectSourceListModel()
        model.set_items([
            {"item_id": name, "project_name": "Download", "file_name": name}
            for name in ("title.mp4", "title.wav", "other.wav")
        ])
        model.setSearch("title")
        model.selectVisible(True)
        self.assertTrue(model.allVisibleSelected)
        self.assertEqual([item["item_id"] for item in model.selected_items()], ["title.mp4", "title.wav"])
        model.setSearch("other")
        self.assertFalse(model.allVisibleSelected)
        model.selectVisible(True)
        model.setSearch("title")
        model.selectVisible(False)
        self.assertEqual([item["item_id"] for item in model.selected_items()], ["other.wav"])

    def test_thumbnail_callback_cannot_update_a_reopened_picker(self):
        from haizflow.desktop.models import DownloadProjectSourceListModel

        item = {
            "item_id": "clip", "thumbnail_path": str(self.root / "thumb.jpg"),
            "project_name": "Source", "category": "video", "file_name": "clip.mp4",
            "file_path": str(self.root / "clip.mp4"), "file_size": 42,
        }
        model = DownloadProjectSourceListModel()
        model.set_items([item])
        old_generation = model._thumbnail_cancel
        model.set_items([item])
        model._thumbnail_jobs.add("clip")
        model._accept_thumbnail("clip", item["thumbnail_path"], "file:///old.jpg", old_generation)
        assert model._thumbnail_jobs == {"clip"}
        assert model.data(model.index(0, 0), model.ThumbnailRole) == ""

        model._accept_thumbnail("clip", item["thumbnail_path"], "file:///new.jpg", model._thumbnail_cancel)
        assert not model._thumbnail_jobs
        assert model.data(model.index(0, 0), model.ThumbnailRole) == "file:///new.jpg"

    def test_each_queued_task_keeps_the_output_of_its_download_project(self):
        first = project_store.create_project("First", str(self.root / "outputs"), "download")
        second = project_store.create_project("Second", str(self.root / "outputs"), "download")
        controller = MediaDownloadController()
        try:
            controller.attach_project(first["key"], first["project_root"])
            first_video_output = controller.videoOutputDirectory
            with mock.patch.object(controller, "_start_next"):
                controller._queue_download(
                    "https://example.com/video", "video",
                    controller.videoOutputDirectory, "video download",
                )
                controller.attach_project(second["key"], second["project_root"])

            self.assertEqual(controller._pending_tasks[0]["project_key"], first["key"])
            self.assertEqual(controller._pending_tasks[0]["output"], first_video_output)
            self.assertEqual(
                controller.videoOutputDirectory,
                os.path.join(second["project_root"], "downloads", "video"),
            )
        finally:
            controller.shutdown()

    def test_channel_task_prevents_switching_projects_until_it_finishes(self):
        first = project_store.create_project("First", str(self.root / "outputs"), "download")
        second = project_store.create_project("Second", str(self.root / "outputs"), "download")
        controller = MediaDownloadController()
        try:
            controller.attach_project(first["key"], first["project_root"])
            with mock.patch.object(controller, "_start_next"):
                controller.inspectChannel(
                    "https://www.youtube.com/@creator", "youtube", "newest", 20, "all", 0,
                )

            self.assertFalse(controller.can_switch_project(second["key"]))
            self.assertTrue(controller.currentProjectHasWork)
            controller.clearQueuedDownloads()
            self.assertTrue(controller.can_switch_project(second["key"]))
            self.assertFalse(controller.currentProjectHasWork)
        finally:
            controller.shutdown()


if __name__ == "__main__":
    unittest.main()
