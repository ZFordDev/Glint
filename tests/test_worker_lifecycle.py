"""ZFordDev: regression coverage for worker cancellation and joined shutdown."""

import os
import threading
from copy import deepcopy
from unittest.mock import Mock, patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from src.core.sensors import SensorReader
from src.core.settings_storage import DEFAULT_SETTINGS
from src.ui import hud as hud_module
from src.ui.tray import TrayManager

# ZFordDev: keep Qt alive and use real worker signals, mocking only thread startup and join completion.
app = QApplication.instance() or QApplication([])


@pytest.fixture
def hud(monkeypatch):
    checker_type = hud_module.UpdateChecker
    for cls in (hud_module.SensorWorker, checker_type):
        monkeypatch.setattr(cls, "start", lambda *args: None)
    sensor = hud_module.SensorWorker(1000)
    sensor.wait = Mock(return_value=False)

    def checker():
        worker = checker_type()
        worker.wait = Mock(return_value=False)
        return worker

    monkeypatch.setattr(hud_module, "SensorWorker", lambda *args: sensor)
    monkeypatch.setattr(hud_module, "UpdateChecker", Mock(side_effect=checker))
    monkeypatch.setattr(hud_module, "load_settings", lambda: deepcopy(DEFAULT_SETTINGS))
    monkeypatch.setattr(hud_module, "save_settings", deepcopy)
    monkeypatch.setattr(hud_module, "load_layout", lambda *args: {"widgets": []})
    monkeypatch.setattr(hud_module, "save_layout", Mock())
    monkeypatch.setattr(app, "quit", Mock())
    window = hud_module.GlassHUD()
    yield window
    window._shutdown_timer.stop()
    if window._shutdown_notice is not None:
        window._shutdown_notice.close()
    if window.tray is not None:
        window.tray.tray.hide()
    window.close()
    app.processEvents()


@pytest.mark.parametrize("cancel_in", ["_gpu", "_temperatures"])
def test_cancellation_skips_remaining_probes(cancel_in):
    # ZFordDev: cancellation inside either expensive probe must skip the remaining probes.
    stop = threading.Event()
    probes = {
        "_gpu": Mock(return_value={"usage": None, "temperature": None}),
        "_temperatures": Mock(return_value={"cpu": None, "gpu": None}),
        "_disks": Mock(),
    }
    probes[cancel_in].side_effect = lambda: stop.set() or probes[cancel_in].return_value
    reader = SensorReader()
    with patch.multiple(reader, **probes):
        assert reader.get_all(stop)["disks"] == {}
    probes["_disks"].assert_not_called()
    if cancel_in == "_gpu":
        probes["_temperatures"].assert_not_called()


def test_stopped_workers_do_not_start_operations(monkeypatch):
    # ZFordDev: a pre-start stop must skip sensor discovery and update requests.
    reader, latest = Mock(), Mock()
    monkeypatch.setattr("src.core.sensors.SensorReader", reader)
    monkeypatch.setattr(hud_module, "latest_version", latest)
    for worker in (hud_module.SensorWorker(1000), hud_module.UpdateChecker()):
        worker.stop()
        worker.run()
    reader.assert_not_called()
    latest.assert_not_called()


@pytest.mark.parametrize("kind", ["sensor", "update"])
def test_cancelled_inflight_workers_suppress_results(monkeypatch, kind):
    # ZFordDev: exercise real QThreads with an operation held until cancellation has been requested.
    entered, release = threading.Event(), threading.Event()

    def operation(*args, **kwargs):
        entered.set()
        release.wait(3)
        return "999.0.0" if kind == "update" else {}

    if kind == "update":
        monkeypatch.setattr(hud_module, "latest_version", operation)
        worker = hud_module.UpdateChecker()
        signal = worker.checked
    else:
        monkeypatch.setattr("src.core.sensors.SensorReader", lambda: Mock(get_all=operation))
        worker = hud_module.SensorWorker(1000)
        signal = worker.ready
    received = []
    signal.connect(received.append)
    worker.start()
    try:
        assert entered.wait(2)
        worker.stop()
        assert not worker.wait(0)
    finally:
        release.set()
        worker.stop()
        assert worker.wait(3000)
    app.processEvents()
    assert received == []


def test_update_retirement_and_reenable_do_not_overlap(hud):
    # ZFordDev: retain the cancelled checker through native cleanup before starting its replacement.
    hud.apply_settings({**hud.settings, "check_updates": True})
    first = hud.update_worker
    hud.apply_settings({**hud.settings, "check_updates": False})
    assert hud.update_worker is first and first._stop.is_set()
    hud.apply_settings({**hud.settings, "check_updates": True})
    first.finished.emit()
    assert hud.update_worker is first
    assert hud_module.UpdateChecker.call_count == 1
    first.wait.return_value = True
    QTest.qWait(50)
    assert hud.update_worker is not first
    assert hud_module.UpdateChecker.call_count == 2
    hud.apply_settings({**hud.settings, "check_updates": False})
    hud.update_worker.wait.return_value = True
    hud.update_worker.finished.emit()
    assert hud.update_worker is None
    assert hud_module.UpdateChecker.call_count == 2


@pytest.mark.parametrize("state", ["current", "disabled", "cancelled", "replaced", "shutdown"])
def test_queued_update_results(hud, state):
    # ZFordDev: accept only the current, opted-in checker's results, including signals already queued.
    hud.apply_settings({**hud.settings, "check_updates": True})
    worker = hud.update_worker
    worker.checked.disconnect(hud._on_update_check)
    worker.checked.connect(hud._on_update_check, Qt.ConnectionType.QueuedConnection)
    worker.checked.emit(True)
    if state == "disabled":
        hud.settings["check_updates"] = False
    elif state in ("cancelled", "replaced"):
        hud.stop_update_checker()
        if state == "replaced":
            worker.wait.return_value = True
            worker.finished.emit()
            assert hud.update_worker is not worker
    elif state == "shutdown":
        hud.shutdown()
    app.processEvents()
    assert hud.update_available is (state == "current")


@pytest.mark.parametrize("exit_path", ["hud", "tray"])
def test_shutdown_waits_visibly_for_both_workers(hud, exit_path):
    # ZFordDev: both exit paths signal both workers first and only hide or quit after successful joins.
    hud.apply_settings({**hud.settings, "check_updates": True})
    sensor, update = hud.sensor_worker, hud.update_worker

    def join_sensor(timeout):
        assert timeout == 0 and sensor._stop.is_set() and update._stop.is_set()
        return sensor.wait.return_value

    sensor.wait.side_effect = join_sensor
    hud.tray = TrayManager(app, hud)
    (hud.shutdown if exit_path == "hud" else hud.tray.exit_app)()
    update.wait.assert_called_with(0)
    assert hud.isVisible() and hud.tray.tray.isVisible()
    assert not hud.close() and hud.isVisible()
    assert hud._shutdown_timer.isActive()
    hud_module.save_layout.assert_not_called()
    app.quit.assert_not_called()
    hud._shutdown_started -= 6
    hud._finish_shutdown()
    assert hud._shutdown_notice.isVisible() and hud.update_worker is update
    sensor.wait.return_value = True
    hud._finish_shutdown()
    app.quit.assert_not_called()
    update.wait.return_value = True
    update.finished.emit()
    hud._finish_shutdown()
    assert not hud._shutdown_timer.isActive()
    assert not hud._shutdown_notice.isVisible() and not hud.tray.tray.isVisible()
    hud_module.save_layout.assert_called_once()
    app.quit.assert_called_once()
    hud.shutdown()
    app.quit.assert_called_once()
