import os
import plistlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtWidgets import QApplication

from src.core.settings_storage import DEFAULT_SETTINGS
from src.ui.settings import SettingsWindow


def test_settings_is_an_independent_window():
    app = QApplication.instance() or QApplication([])
    window = SettingsWindow(DEFAULT_SETTINGS)
    assert window.parentWidget() is None
    assert window.isWindow()
    window.close()
    app.processEvents()


def test_settings_window_emits_custom_title():
    app = QApplication.instance() or QApplication([])
    window = SettingsWindow(DEFAULT_SETTINGS)
    emitted = []
    window.settings_changed.connect(emitted.append)
    window.title.setText("My Rig")
    assert emitted[-1]["title"] == "My Rig"
    window.title.setText("")
    assert emitted[-1]["title"] == "Glint"
    window.close()
    app.processEvents()


def test_settings_window_emits_check_updates():
    app = QApplication.instance() or QApplication([])
    window = SettingsWindow(DEFAULT_SETTINGS)
    emitted = []
    window.settings_changed.connect(emitted.append)
    window.update_notify.setChecked(True)
    assert emitted[-1]["check_updates"] is True
    window.update_notify.setChecked(False)
    assert emitted[-1]["check_updates"] is False
    window.close()
    app.processEvents()


def test_settings_window_custom_theme_populates_rows():
    from PyQt6.QtGui import QColor

    app = QApplication.instance() or QApplication([])
    window = SettingsWindow({**DEFAULT_SETTINGS, "custom_theme": {"text": "#80ABCDEF"}})
    for key, _swatch, hex_label in window._rows:
        if key == "text":
            assert QColor(hex_label.text()).name(QColor.NameFormat.HexArgb) == "#80abcdef"
            break
    else:
        raise AssertionError("text color row missing")
    window.close()
    app.processEvents()


def test_settings_window_apply_override_emits_custom_theme():
    from PyQt6.QtGui import QColor

    app = QApplication.instance() or QApplication([])
    window = SettingsWindow(DEFAULT_SETTINGS)
    emitted = []
    window.settings_changed.connect(emitted.append)
    window.apply_override("warning", QColor("#80FFC850"))
    assert window.overrides == {"warning": "#80ffc850"}
    assert emitted[-1]["custom_theme"] == {"warning": "#80ffc850"}
    window.close()
    app.processEvents()


def test_settings_window_reset_restores_theme_defaults():
    app = QApplication.instance() or QApplication([])
    window = SettingsWindow({**DEFAULT_SETTINGS, "custom_theme": {"text": "#FF123456", "border": "#FFFF0000"}})
    emitted = []
    window.settings_changed.connect(emitted.append)
    window._reset_override("text")
    assert window.overrides == {"border": "#FFFF0000"}
    window._reset_all()
    assert window.overrides == {}
    assert emitted[-1]["custom_theme"] == {}
    window.close()
    app.processEvents()


def test_hud_builds_theme_with_overrides(monkeypatch):
    app = QApplication.instance() or QApplication([])
    hud, _ = _make_hud(
        monkeypatch,
        {**DEFAULT_SETTINGS, "custom_theme": {"warning": "#FF123456", "bogus": "#ABCDEF"}},
    )
    assert hud.theme["colors"]["warning"] == "#ff123456"
    assert "bogus" not in hud.theme["colors"]
    assert hud.theme["colors"]["border"] == "#2DFFFFFF"  # untouched base value stays raw
    app.processEvents()


def test_hud_apply_settings_merges_custom_theme(monkeypatch):
    from PyQt6.QtGui import QColor

    app = QApplication.instance() or QApplication([])
    hud, _ = _make_hud(monkeypatch)
    updated = {**DEFAULT_SETTINGS, "custom_theme": {"track": "#FF654321"}}
    hud.apply_settings(updated)
    assert hud.theme["colors"]["track"] == QColor("#FF654321").name(QColor.NameFormat.HexArgb)
    app.processEvents()


def test_tray_get_update_visibility(monkeypatch):
    from src.ui.tray import TrayManager

    app = QApplication.instance() or QApplication([])
    hud = _fake_hud_hooks()
    tray = TrayManager(app, hud)
    tray.set_update_available(False)
    assert not tray.get_update_action.isVisible()
    tray.set_update_available(True)
    assert tray.get_update_action.isVisible()
    app.processEvents()


@pytest.mark.parametrize("has_screen", [True, False])
def test_show_glint_recenters_on_primary_display(monkeypatch, has_screen):
    from src.ui.tray import TrayManager

    app = QApplication.instance() or QApplication([])
    hud = Mock()
    hud.frameGeometry.return_value = QRect(-1800, 400, 280, 290)
    tray = TrayManager(app, hud)
    screen = Mock()
    screen.availableGeometry.return_value = QRect(120, 40, 1000, 800)
    monkeypatch.setattr(app, "primaryScreen", lambda: screen if has_screen else None)

    tray.tray.contextMenu().actions()[0].trigger()

    if has_screen:
        hud.move.assert_called_once_with(QPoint(480, 295))
    else:
        hud.move.assert_not_called()
    hud.show.assert_called_once_with()
    hud.raise_.assert_called_once_with()
    hud.activateWindow.assert_called_once_with()


def test_open_releases_uses_github_page(monkeypatch):
    from src.ui.tray import TrayManager

    app = QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr("src.ui.tray.webbrowser.open", lambda url: calls.append(url))
    tray = TrayManager(app, Mock())
    tray.open_releases()
    assert calls == ["https://github.com/ZFordDev/Glint/releases/latest"]
    app.processEvents()


def _make_hud(monkeypatch, settings=None):
    """Build a real GlassHUD with storage redirected away from the user config."""
    import src.ui.hud as hud_module

    baseline = dict(settings) if settings is not None else dict(DEFAULT_SETTINGS)
    monkeypatch.setattr(hud_module, "load_settings", lambda: dict(baseline))
    monkeypatch.setattr(hud_module, "save_settings", lambda settings: settings)
    monkeypatch.setattr(hud_module, "load_layout", lambda *a, **k: {"width": 280, "height": 290, "widgets": []})
    saved_layouts = []
    monkeypatch.setattr(hud_module, "save_layout", lambda *a: saved_layouts.append(a))
    return hud_module.GlassHUD(), saved_layouts


def test_hud_shutdown_saves_layout(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("src.ui.hud.QApplication.instance", staticmethod(lambda: Mock()))
    hud, saved = _make_hud(monkeypatch)
    hud.shutdown()
    # ZFordDev: complete the deferred shutdown once the sensor thread has joined.
    assert hud.sensor_worker.wait(5000)
    if hud._shutdown_timer.isActive():
        hud._finish_shutdown()
    assert len(saved) == 1  # Regression: every exit path must persist the layout.
    assert not hud.sensor_worker.isRunning()  # Sampling must stop before quit.
    app.processEvents()


def _fake_hud_hooks():
    return SimpleNamespace(open_settings=lambda: None, enter_edit_mode=lambda: None, shutdown=Mock())


def test_tray_exit_routes_through_hud_shutdown(monkeypatch):
    from src.ui.tray import TrayManager

    app = QApplication.instance() or QApplication([])
    hud = _fake_hud_hooks()
    tray = TrayManager(app, hud)
    tray.exit_app()
    hud.shutdown.assert_called_once()  # Regression: tray Exit used to quit without saving.
    app.processEvents()


def test_startup_launch_arguments_frozen_vs_source(monkeypatch):
    import sys

    from src.ui.tray import TrayManager

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert TrayManager._launch_arguments() == [sys.executable]  # Frozen builds must not pass -m src.
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert TrayManager._launch_arguments() == [sys.executable, "-m", "src"]


def test_autostart_content_quotes_executable_paths(monkeypatch):
    from src.ui.tray import TrayManager

    spaced = "C:\\Program Files\\Glint.exe"
    monkeypatch.setattr(TrayManager, "_launch_arguments", staticmethod(lambda: [spaced]))

    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Windows")
    assert TrayManager._startup_content() == f'@start "" "{spaced}"\n'

    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Linux")
    assert f'Exec="{spaced}"' in TrayManager._startup_content()

    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Darwin")
    assert f"<string>{spaced}</string>" in TrayManager._startup_content()


def test_hardware_acceleration_disabled_when_low_spec(monkeypatch):
    import src.app as app_module

    calls = []
    monkeypatch.setattr(app_module, "is_low_spec", lambda: True)
    monkeypatch.setattr(
        app_module.QApplication,
        "setAttribute",
        staticmethod(lambda attribute: calls.append(attribute)),
    )
    app_module._maybe_disable_hardware_acceleration()
    assert calls == [app_module.Qt.ApplicationAttribute.AA_UseSoftwareOpenGL]


def test_hardware_acceleration_kept_when_not_low_spec(monkeypatch):
    import src.app as app_module

    calls = []
    monkeypatch.setattr(app_module, "is_low_spec", lambda: False)
    monkeypatch.setattr(
        app_module.QApplication,
        "setAttribute",
        staticmethod(lambda attribute: calls.append(attribute)),
    )
    app_module._maybe_disable_hardware_acceleration()
    assert calls == []


def test_autostart_escapes_unusual_paths(monkeypatch):
    from src.ui.tray import TrayManager

    unusual = r"C:\Apps\Glint&Tools\python.exe"
    monkeypatch.setattr(
        TrayManager,
        "_launch_arguments",
        staticmethod(lambda: [unusual]),
    )

    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Windows")
    assert TrayManager._startup_content() == f'@start "" "{unusual}"\n'

    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Darwin")
    assert "<string>C:\\Apps\\Glint&amp;Tools\\python.exe</string>" in (TrayManager._startup_content())


def test_snap_startup_uses_snap_user_data_and_stable_command(monkeypatch, tmp_path):
    from src.ui.tray import TrayManager

    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Linux")
    monkeypatch.setenv("SNAP_USER_DATA", str(tmp_path / "42"))
    monkeypatch.setenv("SNAP_NAME", "test-glint")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "other"))
    assert TrayManager.startup_path() == tmp_path / "42/.config/autostart/glint.desktop"
    assert TrayManager._launch_arguments() == ["/snap/bin/test-glint.glint"]
    assert "Exec=/snap/bin/test-glint.glint\n" in TrayManager._startup_content()


@pytest.mark.parametrize(
    ("system", "previous", "current"),
    [
        ("Windows", r"C:\Apps\Glint-1.0.7\Glint.exe", r"C:\Apps\Glint-1.0.8\Glint.exe"),
        (
            "Darwin",
            "/Users/me/Glint-1.0.7/Glint.app/Contents/MacOS/Glint",
            "/Users/me/Glint-1.0.8/Glint.app/Contents/MacOS/Glint",
        ),
        ("Linux", "/opt/glint-1.0.7/Glint", "/opt/glint-1.0.8/Glint"),
    ],
)
def test_sync_startup_replaces_previous_build_path(monkeypatch, tmp_path, system, previous, current):
    from src.ui.tray import TrayManager

    entry = tmp_path / "startup-entry"
    monkeypatch.setattr("src.ui.tray.platform.system", lambda: system)
    monkeypatch.setattr(TrayManager, "startup_path", staticmethod(lambda: entry))
    monkeypatch.setattr(TrayManager, "_launch_arguments", staticmethod(lambda: [previous]))
    entry.write_text(TrayManager._startup_content(), encoding="utf-8")
    monkeypatch.setattr(TrayManager, "_launch_arguments", staticmethod(lambda: [current]))

    TrayManager.sync_startup()  # Regression: an upgrade left the previous executable in place.

    updated = entry.read_text(encoding="utf-8")
    assert previous not in updated
    if system == "Darwin":
        assert plistlib.loads(updated.encode("utf-8")) == plistlib.loads(TrayManager._startup_content().encode("utf-8"))
    else:
        assert updated == TrayManager._startup_content()


def test_sync_startup_does_not_enable_startup(monkeypatch, tmp_path):
    from src.ui.tray import TrayManager

    entry = tmp_path / "startup-entry"
    monkeypatch.setattr(TrayManager, "startup_path", staticmethod(lambda: entry))
    monkeypatch.setattr(TrayManager, "_launch_arguments", staticmethod(lambda: ["/opt/glint-1.0.8/Glint"]))

    TrayManager.sync_startup()

    assert not entry.exists()  # A missing entry means the user left startup off.


def test_sync_startup_leaves_current_entry_untouched(monkeypatch, tmp_path):
    from src.ui.tray import TrayManager

    entry = tmp_path / "startup-entry"
    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Linux")
    monkeypatch.setattr(TrayManager, "startup_path", staticmethod(lambda: entry))
    monkeypatch.setattr(TrayManager, "_launch_arguments", staticmethod(lambda: ["/opt/glint-1.0.8/Glint"]))
    entry.write_text(TrayManager._startup_content(), encoding="utf-8")
    os.utime(entry, (0, 0))

    TrayManager.sync_startup()

    assert entry.stat().st_mtime == 0


def test_sync_startup_keeps_disabled_linux_entry(monkeypatch, tmp_path):
    from src.ui.tray import TrayManager

    entry = tmp_path / "glint.desktop"
    entry.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Glint\n"
        "Exec=/opt/glint-1.0.7/Glint\n"
        "X-GNOME-Autostart-enabled=false\n"
        "Hidden=true\n"
        "\n"
        "[Desktop Action Extra]\n"
        "Exec=/opt/other/tool\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Linux")
    monkeypatch.setattr(TrayManager, "startup_path", staticmethod(lambda: entry))
    monkeypatch.setattr(TrayManager, "_launch_arguments", staticmethod(lambda: ["/opt/glint-1.0.8/Glint"]))

    TrayManager.sync_startup()  # Regression: a refresh must not turn a disabled entry back on.

    assert entry.read_text(encoding="utf-8") == (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Glint\n"
        "Exec=/opt/glint-1.0.8/Glint\n"
        "X-GNOME-Autostart-enabled=false\n"
        "Hidden=true\n"
        "\n"
        "[Desktop Action Extra]\n"
        "Exec=/opt/other/tool\n"
    )


@pytest.mark.parametrize("fmt", [plistlib.FMT_XML, plistlib.FMT_BINARY])
def test_sync_startup_keeps_disabled_macos_launch_agent(monkeypatch, tmp_path, fmt):
    from src.ui.tray import TrayManager

    entry = tmp_path / "dev.zford.glint.plist"
    original = {
        "Label": "dev.zford.glint",
        "ProgramArguments": ["/Users/me/Glint-1.0.7/Glint.app/Contents/MacOS/Glint"],
        "RunAtLoad": False,
        "Disabled": True,
        "KeepAlive": False,
    }
    entry.write_bytes(plistlib.dumps(original, fmt=fmt))
    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Darwin")
    monkeypatch.setattr(TrayManager, "startup_path", staticmethod(lambda: entry))
    monkeypatch.setattr(
        TrayManager,
        "_launch_arguments",
        staticmethod(lambda: ["/Users/me/Glint-1.0.8/Glint.app/Contents/MacOS/Glint"]),
    )

    TrayManager.sync_startup()

    raw = entry.read_bytes()
    assert raw.startswith(b"bplist") is (fmt == plistlib.FMT_BINARY)
    updated = plistlib.loads(raw)
    assert updated == {
        "Label": "dev.zford.glint",
        "ProgramArguments": ["/Users/me/Glint-1.0.8/Glint.app/Contents/MacOS/Glint"],
        "RunAtLoad": False,
        "Disabled": True,
        "KeepAlive": False,
    }


def test_sync_startup_leaves_current_macos_launch_agent_untouched(monkeypatch, tmp_path):
    from src.ui.tray import TrayManager

    entry = tmp_path / "dev.zford.glint.plist"
    original = {
        "Label": "dev.zford.glint",
        "ProgramArguments": ["/Users/me/Glint-1.0.8/Glint.app/Contents/MacOS/Glint"],
        "RunAtLoad": False,
        "Disabled": True,
    }
    entry.write_bytes(plistlib.dumps(original, fmt=plistlib.FMT_XML))
    os.utime(entry, (0, 0))
    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Darwin")
    monkeypatch.setattr(TrayManager, "startup_path", staticmethod(lambda: entry))
    monkeypatch.setattr(
        TrayManager,
        "_launch_arguments",
        staticmethod(lambda: ["/Users/me/Glint-1.0.8/Glint.app/Contents/MacOS/Glint"]),
    )

    TrayManager.sync_startup()

    assert entry.stat().st_mtime == 0
    assert plistlib.loads(entry.read_bytes()) == original


def test_sync_startup_ignores_unreadable_entry(monkeypatch, tmp_path):
    from src.ui.tray import TrayManager

    entry = tmp_path / "startup-entry"
    entry.write_bytes(b"\xff")
    monkeypatch.setattr(TrayManager, "startup_path", staticmethod(lambda: entry))

    TrayManager.sync_startup()  # A corrupt entry must not stop Glint from opening.

    assert entry.read_bytes() == b"\xff"


def test_sync_startup_ignores_malformed_macos_xml_plist(monkeypatch, tmp_path):
    from src.ui.tray import TrayManager

    entry = tmp_path / "dev.zford.glint.plist"
    corrupt = b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>ProgramArguments'
    entry.write_bytes(corrupt)
    monkeypatch.setattr("src.ui.tray.platform.system", lambda: "Darwin")
    monkeypatch.setattr(TrayManager, "startup_path", staticmethod(lambda: entry))

    TrayManager.sync_startup()  # A truncated XML plist must not stop Glint from opening.

    assert entry.read_bytes() == corrupt


def test_main_repairs_autostart_for_this_build(monkeypatch):
    import src.app as app_module

    repaired = []

    class FakeApp:
        def __init__(self, argv):
            self.argv = argv

        def setApplicationName(self, _name):
            return None

        def setOrganizationName(self, _name):
            return None

        def setQuitOnLastWindowClosed(self, _closed):
            return None

        def exec(self):
            return 7

    class FakeHud:
        def show(self):
            return None

    class FakeTray:
        def __init__(self, app, hud):
            self.app = app
            self.hud = hud

        def sync_startup(self):
            repaired.append(self)

    monkeypatch.setattr(app_module, "_maybe_disable_hardware_acceleration", lambda: None)
    monkeypatch.setattr(app_module, "QApplication", FakeApp)
    monkeypatch.setattr(app_module, "GlassHUD", FakeHud)
    monkeypatch.setattr(app_module, "TrayManager", FakeTray)

    assert app_module.main() == 7
    assert len(repaired) == 1
    assert repaired[0].hud.tray is repaired[0]
