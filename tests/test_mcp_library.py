import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from haizflow.desktop.mcp_commands import McpCommands
from haizflow.services import project_store


@pytest.fixture
def library_mcp():
    link = SimpleNamespace(state="ready", busy=False, url="https://www.youtube.com/watch?v=test-library",
                           progress=0, platform="YouTube", title="Example", status="", begin=Mock(),
                           cancel=Mock())
    link.inspect = Mock(side_effect=lambda url: setattr(link, "busy", True))
    library = SimpleNamespace(state="", summary={"added": 1, "items": [{"path": "private"}]},
                              urlImporter=link, add_local_files=Mock(return_value=True),
                              add_downloaded_files=Mock(return_value=True), downloadLink=Mock(return_value=True),
                              removeMany=Mock(return_value=True))
    allowed = {"write", "online", "delete"}

    def require(permission):
        if permission not in allowed:
            raise ValueError(f"Permission denied: {permission}")

    projects = {"downloads": {"project_type": "download"}, "manual": {"project_type": "manual"}}
    host = SimpleNamespace(mediaLibrary=library, _project_summaries_by_key=projects,
                           _project_commands=SimpleNamespace(is_deleting=lambda _: False))
    commands = McpCommands(host, SimpleNamespace(require=Mock(side_effect=require)))
    return commands.dispatch, library, allowed


def test_library_discovery_can_be_read_only(library_mcp):
    dispatch, library, allowed = library_mcp
    allowed.clear()
    discovery = dispatch("capabilities", {"area": "library", "include_schemas": True})["commands"]
    assert discovery["library_status"]["read_only"]
    assert discovery["library_downloads"]["read_only"]
    assert not discovery["library_add_files"]["read_only"]
    assert not discovery["library_remove"]["read_only"]
    status = dispatch("library_status", {})
    assert status["summary"] == {"added": 1}
    assert status["link"]["title"] == "Example"
    assert "url" not in status["link"]


def test_library_file_import_and_remove_use_distinct_permissions(library_mcp, tmp_path):
    dispatch, library, allowed = library_mcp
    fixture = tmp_path / "image.png"
    fixture.write_bytes(b"fixture")
    path = str(fixture)
    with pytest.raises(ValueError, match="supported extension"):
        dispatch("library_add_files", {"paths": [path, str(tmp_path / "invalid.txt")]})
    library.add_local_files.assert_not_called()
    with pytest.raises(ValueError, match="network"):
        dispatch("library_add_files", {"paths": ["//example.invalid/share/photo.png"]})
    allowed.remove("write")
    with pytest.raises(ValueError, match="write"):
        dispatch("library_add_files", {"paths": [path]})
    library.add_local_files.assert_not_called()
    allowed.add("write")
    assert dispatch("library_add_files", {"paths": [path, path]})["accepted"]
    library.add_local_files.assert_called_once_with([str(fixture.resolve())])

    allowed.remove("delete")
    with pytest.raises(ValueError, match="delete"):
        dispatch("library_remove", {"media_ids": ["media-a"]})
    library.removeMany.assert_not_called()
    allowed.add("delete")
    assert dispatch("library_remove", {"media_ids": ["media-a"]})["accepted"]
    library.removeMany.assert_called_once_with(["media-a"])


def test_copy_downloads_requires_exact_current_ids_and_hides_local_paths(library_mcp, monkeypatch):
    dispatch, library, _ = library_mcp
    record = {"item_id": "downloads:audio:sample.wav", "file_name": "sample.wav", "category": "audio",
              "file_size": 10, "modified_ns": 15, "file_path": "private/local/folder/sample.wav"}
    listing = Mock(return_value=[record])
    resolve = Mock(return_value=record["file_path"])
    monkeypatch.setattr(project_store, "list_download_project_videos", listing)
    monkeypatch.setattr(project_store, "resolve_library_download", resolve)
    with pytest.raises(ValueError, match="Download project"):
        dispatch("library_downloads", {"project_id": "manual"})
    listing.assert_not_called()
    items = dispatch("library_downloads", {"project_id": "downloads"})["items"]
    listing.assert_called_once_with(include_audio=True, project_key="downloads")
    assert len(items) == 1 and set(items[0]) == {"download_id", "name", "category", "bytes"}
    identifier = items[0]["download_id"]
    arguments = {"project_id": "downloads", "download_ids": [identifier]}
    assert dispatch("library_add_downloads", arguments)["accepted"]
    resolve.assert_called_once_with(record)
    library.add_downloaded_files.assert_called_once_with([record["file_path"]])
    record["modified_ns"] += 1
    with pytest.raises(ValueError, match="changed"):
        dispatch("library_add_downloads", arguments)
    assert resolve.call_count == library.add_downloaded_files.call_count == 1


def test_library_links_require_network_permission_and_exact_inspected_target(library_mcp):
    dispatch, library, allowed = library_mcp
    link = library.urlImporter
    url, other = link.url, "https://www.youtube.com/watch?v=other-library"
    allowed.remove("online")
    for operation in ("library_link_inspect", "library_link_start"):
        with pytest.raises(ValueError, match="online"):
            dispatch(operation, {"url": url})
    link.inspect.assert_not_called()
    library.downloadLink.assert_not_called()
    allowed.add("online")
    assert dispatch("library_link_inspect", {"url": url})["accepted"]
    link.begin.assert_called_once_with("single")
    link.inspect.assert_called_once_with(url)
    with pytest.raises(ValueError, match="exact link"):
        dispatch("library_link_start", {"url": other})
    assert dispatch("library_link_start", {"url": url, "kind": "audio"})["accepted"]
    library.downloadLink.assert_called_once_with(True)
    with pytest.raises(ValueError, match="active library task"):
        dispatch("library_link_cancel", {"url": other})
    allowed.remove("online")
    assert dispatch("library_link_cancel", {"url": url})["accepted"]
    link.cancel.assert_called_once_with()


def test_mcp_library_worker_keeps_local_original_without_opening_library(tmp_path, monkeypatch):
    from PIL import Image
    from PySide6.QtCore import QObject
    from PySide6.QtGui import QGuiApplication
    from haizflow.desktop.media_library_controller import MediaLibraryController
    from haizflow.services import media_library

    app = QGuiApplication.instance() or QGuiApplication([])
    monkeypatch.setattr(media_library, "LIBRARY_ROOT", tmp_path / "library")
    original = tmp_path / "picture.png"
    Image.new("RGB", (16, 12), "teal").save(original)
    original_bytes = original.read_bytes()
    host = QObject()
    host.mediaLibrary = MediaLibraryController(host)
    dispatch = McpCommands(host, SimpleNamespace(require=Mock())).dispatch

    def wait_until_idle():
        for _ in range(100):
            if not dispatch("library_status", {})["busy"]:
                return
            app.processEvents()
            time.sleep(.02)
        pytest.fail("The Library worker did not finish.")

    try:
        assert dispatch("library_add_files", {"paths": [str(original)]})["accepted"]
        wait_until_idle()
        [item] = dispatch("library_items", {})["items"]
        assert item["name"] == "picture.png"
        # A newly opened controller can use a saved media ID without an open
        # library page or a populated QML model.
        host.mediaLibrary.shutdown()
        host.mediaLibrary = MediaLibraryController(host)
        assert host.mediaLibrary.items == []
        assert dispatch("library_remove", {"media_ids": [item["id"]]})["accepted"]
        wait_until_idle()
        assert dispatch("library_items", {})["items"] == []
        assert original.read_bytes() == original_bytes
    finally:
        host.mediaLibrary.shutdown()
        app.processEvents()


def test_library_source_and_music_use_media_ids_without_implicit_source_replacement(tmp_path, monkeypatch):
    from haizflow.services import media_library

    source = tmp_path / "example.mp4"
    source.write_bytes(b"fixture")
    monkeypatch.setattr(media_library, "find_path", lambda identifier, usage:
                        str(source) if identifier == "library-id" and usage == "source" else "")
    importer = SimpleNamespace(import_video=Mock(return_value=True), import_batch_videos=Mock(return_value=True),
                               set_background_music=Mock(return_value=True))
    host = SimpleNamespace(_project_summaries_by_key={"auto": {"project_type": "single"},
                                                     "batch": {"project_type": "batch"}},
                           _project_commands=SimpleNamespace(is_deleting=lambda _: False),
                           _selected_project_key="auto", _catalog_videos={},
                           _video_project_key=lambda video: video.project_key,
                           _manual_subtitles=SimpleNamespace(_states={}),
                           _project_import=importer)
    commands = McpCommands(host, SimpleNamespace(require=Mock()))
    dispatch = commands.dispatch
    assert dispatch("library_source", {"project_id": "auto", "media_id": "library-id"})["accepted"]
    importer.import_video.assert_called_once_with(str(source.resolve()))
    host._catalog_videos["auto-video"] = SimpleNamespace(project_key="auto")
    with pytest.raises(ValueError, match="not implicit"):
        dispatch("library_source", {"project_id": "auto", "media_id": "library-id"})
    assert importer.import_video.call_count == 1
    host._selected_project_key = "batch"
    assert dispatch("library_source", {"project_id": "batch", "media_id": "library-id"})["accepted"]
    importer.import_batch_videos.assert_called_once_with([str(source.resolve())])

    monkeypatch.setattr(commands, "_selected", Mock())
    assert dispatch("background_music", {"video_id": "auto-video", "media_id": "library-id"})["accepted"]
    importer.set_background_music.assert_called_once_with(str(source))
    with pytest.raises(ValueError, match="either"):
        dispatch("background_music", {"video_id": "auto-video", "media_id": "library-id", "path": str(source)})
