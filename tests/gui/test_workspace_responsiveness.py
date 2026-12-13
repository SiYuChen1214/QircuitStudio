"""切換工作區不應逐一造訪未選取的結果，也不應蓋住仍在滑動的工作區按鈕。"""

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.step_inspector import READY
from qcs.gui import motion
from qcs.gui.panels import noise_panel

pytestmark = pytest.mark.gui


def test_reopening_results_keeps_the_background_tabs_inactive_but_selectable(gui) -> None:
    ws, host = gui.window.workspaces, gui.window.docking
    QApplication.processEvents()
    area = host.docks["results.histogram"].dockAreaWidget()
    tabs = {
        pid: dock
        for pid, dock in host.docks.items()
        if dock.dockAreaWidget() is area and pid != "results.histogram"
    }
    assert {"results.numbers", "results.statevector", "results.steps"} <= tabs.keys()
    assert ws.switch("builtin.edit")
    shown = []
    opened = []

    class Observe(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show:
                shown.append(obj)
            return False

    observer = Observe(gui.window)
    for pid, dock in tabs.items():
        dock.widget().installEventFilter(observer)
        dock.viewToggled.connect(lambda on, pid=pid: opened.append(pid) if on else None)
    assert ws.switch("builtin.all")
    QApplication.processEvents()
    assert shown == []
    assert sorted(opened) == sorted(tabs)
    assert ws._results_tab() == "results.histogram"
    for pid, dock in tabs.items():
        assert not dock.isClosed() and dock.toggleViewAction().isChecked(), pid
        assert not dock.tabWidget().isHidden(), pid
        assert host.show_panel(pid)
        assert area.currentDockWidget() is dock and dock.widget().isVisible(), pid
    assert ws.switch("builtin.edit")
    assert all(d.isClosed() and not d.toggleViewAction().isChecked() for d in tabs.values())


def test_background_open_falls_back_when_the_binding_cannot_restore_a_tab(gui, monkeypatch):
    ws, host = gui.window.workspaces, gui.window.docking
    assert ws.switch("builtin.code")
    dock = host.docks["results.numbers"]

    def unavailable(_):
        raise AttributeError("no direct tab restoration")

    monkeypatch.setattr(dock, "setToggleViewActionChecked", unavailable)
    assert ws.switch("builtin.analysis")
    assert not dock.isClosed() and dock.toggleViewAction().isChecked()
    assert host.show_panel("results.numbers") and dock.widget().isVisible()


def test_returning_to_steps_uses_the_latest_circuit_even_when_switched_away_mid_load(gui, qtbot):
    ws, host = gui.window.workspaces, gui.window.docking
    assert ws.switch("builtin.code")
    gui.ctx.document.execute(AddOperation("h", (0,)))
    assert ws.switch("builtin.analysis")
    assert host.show_panel("results.steps")
    inspector = host.docks["results.steps"].widget().insp
    assert ws.switch("builtin.code")
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    assert ws.switch("builtin.analysis")
    assert ws._results_tab() == "results.steps"
    qtbot.waitUntil(
        lambda: (
            inspector.status == READY and inspector.timeline.revision == gui.ctx.document.revision
        ),
        timeout=60000,
    )
    inspector.set_step(2)
    assert inspector.step == 2
    assert ws.switch("builtin.edit")


def test_live_toolbar_and_window_resize_or_close_restore_real_panels(gui, qtbot):
    gui.ctx.settings.set("appearance.motion", "on")
    window = gui.window
    host = window.docking

    def active():
        return [w for w in window.findChildren(motion._TransitionLayer) if w.isVisible()]

    QApplication.processEvents()
    initial = motion._panel_rects(window, host.docks)["app.toolbar"]
    assert window.workspaces.switch("builtin.code")
    qtbot.waitUntil(lambda: bool(active()), timeout=5000)
    rects = motion._panel_rects(window, host.docks)
    assert rects["app.toolbar"] == initial
    layer = active()[0]
    assert not layer.mask().contains(initial.center())
    assert layer.mask().contains(rects["circuit.canvas"].center())
    window.resize(window.width() + 20, window.height())
    assert not active()
    assert host.docks["circuit.canvas"].dockAreaWidget().graphicsEffect() is None
    assert window.workspaces.switch("builtin.all")
    qtbot.waitUntil(lambda: bool(active()), timeout=5000)
    window.close()
    assert host.docks["circuit.canvas"].dockAreaWidget().graphicsEffect() is None
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not window.findChildren(motion._TransitionLayer)


def test_switches_coalesce_optional_prewarm_but_do_not_block_an_explicit_choice(
    themed, qtbot, monkeypatch
):
    from types import SimpleNamespace

    from qcs.core.events import Signal

    ctx, _ = themed
    ws = SimpleNamespace(changed=Signal())
    ctx.services["workspaces"] = ws
    calls = []
    monkeypatch.setattr(noise_panel, "prewarm", lambda: calls.append("warm"))
    monkeypatch.setattr(noise_panel, "fake_backend_names", lambda: ["FakeManilaV2"])
    panel = noise_panel.NoisePanel(ctx)
    qtbot.addWidget(panel)
    (timer,) = [
        t for t in panel.findChildren(QTimer) if t.interval() == noise_panel.PREWARM_DELAY_MS
    ]
    for _ in range(3):
        before = timer.timerId()
        ws.changed.emit()
        assert timer.isActive() and timer.timerId() != before
    chooser = noise_panel.FakeBackendDialog(ctx, panel)
    assert chooser.names == ["FakeManilaV2"] and calls == []
    timer.setInterval(1)
    qtbot.waitUntil(lambda: calls == ["warm"])
    ws.changed.emit()
    assert not timer.isActive()
    assert calls == ["warm"]


def test_a_previously_hidden_result_reflects_edits_when_it_is_selected(gui, qtbot):
    ws, host = gui.window.workspaces, gui.window.docking
    assert ws.switch("builtin.edit")
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision,
        timeout=30000,
    )
    assert ws.switch("builtin.analysis")
    panel = host.docks["results.info"].widget()
    assert not panel.isVisible()
    assert host.show_panel("results.info")
    assert panel.values["concurrence"].text() == "1"
    assert ws.switch("builtin.edit")
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision,
        timeout=30000,
    )
    assert ws.switch("builtin.analysis")
    assert panel.isVisible() and ws._results_tab() == "results.info"
    assert panel.values["concurrence"].text() == "0"
