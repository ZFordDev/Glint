import os
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from src.core import settings_storage
from src.ui import hud as hud_module
from src.ui import layout

app = QApplication.instance() or QApplication([])


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_storage, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(layout, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(hud_module.SensorWorker, "start", lambda *args: None)
    hud = hud_module.GlassHUD()
    hud.show()
    yield hud
    hud._shutdown_timer.stop()
    for notice in hud.findChildren(QMessageBox):
        notice.close()
    hud.close()
    app.processEvents()


def test_settings_save_failure_leaves_window_usable(window, tmp_path):
    window.apply_settings({**window.settings, "title": "Original"})
    original = (tmp_path / "settings.json").read_bytes()
    blocker = tmp_path / "settings.tmp"
    blocker.mkdir()

    window.apply_settings({**window.settings, "title": "Retry"})

    assert (tmp_path / "settings.json").read_bytes() == original
    assert window.settings["title"] == "Original"
    notice = window.findChild(QMessageBox)
    assert notice.isVisible() and not notice.isModal()
    assert "settings" in notice.text()

    blocker.rmdir()
    window.apply_settings({**window.settings, "title": "Retry"})
    assert settings_storage.load_settings()["title"] == "Retry"
    assert window.settings["title"] == "Retry"
    assert not notice.isVisible()


def test_layout_save_failure_keeps_edits_for_retry(window, tmp_path):
    layout.save_layout(window.widgets, window.width(), window.height())
    original = (tmp_path / "default_layout.json").read_bytes()
    blocker = tmp_path / "default_layout.tmp"
    blocker.mkdir()
    window.enter_edit_mode()
    window.resize(window.width() + 20, window.height())

    window.exit_edit_mode(save=True)

    assert window.editor.active
    assert (tmp_path / "default_layout.json").read_bytes() == original
    notice = window.findChild(QMessageBox)
    assert "layout" in notice.text()

    window.apply_settings({**window.settings, "title": "Settings still save"})
    assert notice.isVisible()

    blocker.rmdir()
    window.exit_edit_mode(save=True)
    assert not window.editor.active
    assert layout.load_layout()["width"] == window.width()
    assert not notice.isVisible()


@pytest.mark.parametrize("existing_warning", [False, True])
def test_shutdown_continues_after_layout_save_error(window, tmp_path, monkeypatch, existing_warning):
    runtime_notice = None
    if existing_warning:
        (tmp_path / "settings.tmp").mkdir()
        window.apply_settings({**window.settings, "title": "Unsaved"})
        runtime_notice = window.findChild(QMessageBox)
        assert runtime_notice.isVisible()

    (tmp_path / "default_layout.tmp").mkdir()
    quit_app = Mock()
    monkeypatch.setattr(app, "quit", quit_app)
    notices = []

    def acknowledge():
        modal = app.activeModalWidget()
        notice = next((box for box in window.findChildren(QMessageBox) if box.isVisible()), None)
        if notice is not None:
            notices.append((notice is modal, notice is not runtime_notice, notice.informativeText()))
            notice.accept()

    QTimer.singleShot(0, acknowledge)
    window.shutdown()

    assert notices == [(True, True, "Glint will close without saving the current layout.")]
    if runtime_notice is not None:
        assert not runtime_notice.isVisible()
    assert not window._shutdown_timer.isActive()
    quit_app.assert_called_once_with()
