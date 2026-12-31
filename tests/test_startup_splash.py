import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from haizflow import startup_splash
from haizflow.startup_splash import SIZE, StartupSplash, settings_language
from haizflow.update.packages import generate, reconstruct


def test_language_defaults_and_saved_preference(tmp_path):
    settings = tmp_path / "settings.json"
    assert settings_language(settings) == "vi"
    settings.write_text('{"language":"en"}', encoding="utf-8")
    assert settings_language(settings) == "en"
    settings.write_text('[]', encoding="utf-8")
    assert settings_language(settings) == "vi"
    settings.write_text('invalid', encoding="utf-8")
    assert settings_language(settings) == "vi"


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows startup UI")
@pytest.mark.parametrize("language", ["vi", "en"])
@pytest.mark.parametrize("with_artwork", [True, False])
def test_native_splash_draws_and_closes_without_qt(language, with_artwork):
    icon = Path(__file__).parents[1] / "src/haizflow/desktop/assets/branding/haizflow.ico"
    splash = StartupSplash(language=language, icon_path=icon if with_artwork else None).show()
    try:
        assert splash.error is None
        assert splash._hwnd
        splash.opening_interface()
        assert splash.status == ("Opening interface…" if language == "en" else "Đang mở giao diện…")
    finally:
        splash.close()
    assert not splash._thread.is_alive()
    assert splash.error is None
    splash.close()


def test_workers_never_show_startup_ui():
    entry = (Path(__file__).parents[1] / "haizflow_desktop.py").read_text(encoding="utf-8")
    assert entry.index('if "--release-smoke"') < entry.index("from haizflow.startup_splash")
    assert entry.index('if "--omnivoice-server"') < entry.index("from haizflow.startup_splash")
    assert entry.index('if "--app-update-worker"') < entry.index("start_for_core(settings_path=")
    assert entry.index('if "--ui-smoke-test"') < entry.index("start_for_core(settings_path=")


def test_startup_artwork_is_localized_without_baked_text_and_packaged_by_launcher():
    root = Path(__file__).parents[1]
    svg = (root / "src/haizflow/desktop/assets/branding/startup-background.svg").read_text(encoding="utf-8")
    assert "<text" not in svg
    assert "1.0.0" not in svg
    bitmap = root / "src/haizflow/desktop/assets/branding/startup-splash.bmp"
    with bitmap.open("rb") as stream:
        header = stream.read(26)
    assert header[:2] == b"BM"
    assert tuple(int.from_bytes(header[start:start + 4], "little") for start in (18, 22)) == tuple(value * 2 for value in SIZE)
    bootstrap = (root / "scripts/build-bootstrap.ps1").read_text(encoding="utf-8")
    assert "startup-splash.bmp" in bootstrap
    source = (root / "src/haizflow/startup_splash.py").read_text(encoding="utf-8")
    assert "Segoe UI Variable" in source
    assert "import PySide6" not in source and "import PIL" not in source


@pytest.fixture
def core_with_artwork(tmp_path):
    raw = tmp_path / "raw"
    asset = Path("bootstrap-update/HaizFlow/_bootstrap-1.0.10/startup-splash.bmp")
    (raw / asset).parent.mkdir(parents=True)
    (raw / asset).write_bytes(b"NEW ARTWORK")
    (raw / "HaizFlowCore.exe").write_bytes(b"CORE")
    output = tmp_path / "packages"
    manifest = generate(None, raw, output, base_version=None, target_version="1.0.10")
    core = tmp_path / "install/versions/1.0.10"
    core.parent.mkdir(parents=True)
    reconstruct(output / manifest.data["package_name"], manifest, core, None)
    return core, core / asset


def test_only_verified_versioned_artwork_is_used(core_with_artwork):
    core, bitmap = core_with_artwork
    assert startup_splash.verified_startup_artwork(core) == bitmap
    bitmap.write_bytes(b"BAD ARTWORK")
    assert startup_splash.verified_startup_artwork(core) is None
    bitmap.unlink()
    assert startup_splash.verified_startup_artwork(core) is None


@pytest.mark.parametrize(("current_launcher", "native_window"), [(False, True), (False, False), (True, True)])
def test_first_core_start_takes_over_only_a_legacy_splash(
        core_with_artwork, monkeypatch, current_launcher, native_window):
    core, bitmap = core_with_artwork
    root = core.parent.parent
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(core / "HaizFlowCore.exe"))
    monkeypatch.setenv("HAIZFLOW_STARTUP_SPLASH", "1")
    if current_launcher:
        monkeypatch.setenv("HAIZFLOW_STARTUP_SPLASH_CORE", core.name)
    else:
        monkeypatch.delenv("HAIZFLOW_STARTUP_SPLASH_CORE", raising=False)
    monkeypatch.setenv("HAIZFLOW_STARTUP_HEALTH_PENDING", "1")
    monkeypatch.setenv("HAIZFLOW_BOOTSTRAP_ROOT", str(root))
    start = Mock(return_value=SimpleNamespace(_hwnd=1 if native_window else None))
    close = Mock()
    monkeypatch.setattr(startup_splash, "start", start)
    monkeypatch.setattr(startup_splash, "_close_legacy_splash", close)
    settings, icon = root / "settings.json", root / "haizflow.ico"
    startup_splash.start_for_core(settings_path=settings, icon_path=icon)
    if current_launcher:
        start.assert_not_called()
    else:
        start.assert_called_once_with(settings_path=settings, icon_path=icon,
                                      artwork_path=bitmap, core_version=core.name)
    if not current_launcher and native_window:
        close.assert_called_once_with(os.getppid())
    else:
        close.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows splash handoff")
def test_native_handoff_closes_only_the_specified_launchers_splash():
    child_code = """
from haizflow.startup_splash import StartupSplash
splash = StartupSplash().show()
assert splash._hwnd
print("ready", flush=True)
splash._thread.join(6)
assert not splash._thread.is_alive()
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).parents[1] / "src")}
    legacy = subprocess.Popen([getattr(sys, "_base_executable", sys.executable), "-c", child_code],
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    current = StartupSplash().show()
    try:
        assert legacy.stdout.readline().strip() == "ready"
        startup_splash._close_legacy_splash(legacy.pid)
        _, errors = legacy.communicate(timeout=8)
        assert legacy.returncode == 0, errors
        assert current._hwnd and current._thread.is_alive()
    finally:
        current.close()
        if legacy.poll() is None:
            legacy.kill()
            legacy.communicate(timeout=5)
