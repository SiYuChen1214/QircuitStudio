"""移動分頁與還原工作區之後，版面、模式和結果區都要回到可操作的狀態。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from qcs.gui.widgets.scroll_fade import ScrollFade

pytestmark = pytest.mark.gui


def _settle(qapp) -> None:
    qapp.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


@pytest.mark.parametrize("command", ["view.reset_layout", "view.workspace.analysis"])
def test_a_floating_result_returns_to_its_group(gui, qapp, command) -> None:
    host = gui.window.docking
    dock = host.docks["results.histogram"]
    dock.setFloating()
    _settle(qapp)
    assert dock.window() is not gui.window
    assert gui.ctx.run_command(command)
    _settle(qapp)
    assert dock.window() is gui.window
    assert dock.dockAreaWidget() is host.docks["results.numbers"].dockAreaWidget()
    assert dock.isVisible() and host._dock_topology() == host._default_topology


def test_saved_floating_scan_can_be_reopened_and_redocked_repeatedly(gui, qapp) -> None:
    host = gui.window.docking
    ws = gui.window.workspaces
    dock = host.docks["results.scan"]
    assert host.show_panel("results.scan")
    dock.setFloating()
    _settle(qapp)
    assert dock.isInFloatingContainer() and dock.window() is not gui.window
    ws.save_current("floating")
    for _ in range(2):
        assert ws.reset_to_default()
        _settle(qapp)
        # QtAds 會暫時解除背景分頁的 QWidget 父子關係，先驗證分區，再切到前景檢查視窗。
        assert not dock.isInFloatingContainer()
        assert dock.dockAreaWidget() is host.docks["results.histogram"].dockAreaWidget()
        assert host.show_panel("results.scan")
        _settle(qapp)
        assert dock.isVisible() and dock.window() is gui.window
        assert ws.switch("user.floating")
        _settle(qapp)
        assert dock.isInFloatingContainer() and dock.window() is not gui.window
    assert ws.switch("builtin.analysis")
    _settle(qapp)
    assert not dock.isInFloatingContainer() and host._has_default_topology()
    assert host.show_panel("results.scan")
    _settle(qapp)
    assert dock.isVisible() and dock.window() is gui.window


def test_a_result_dragged_to_the_wrong_column_returns_on_reset(gui, qapp) -> None:
    host = gui.window.docking
    dock = host.docks["results.numbers"]
    wrong = host.docks["gates.palette"].dockAreaWidget()
    host.manager.addDockWidgetTabToArea(dock, wrong)
    _settle(qapp)
    assert dock.dockAreaWidget() is wrong
    assert gui.ctx.run_command("view.reset_layout")
    _settle(qapp)
    assert dock.dockAreaWidget() is host.docks["results.histogram"].dockAreaWidget()
    assert host._dock_topology() == host._default_topology


def test_reopened_workspace_and_manual_beginner_return_to_full_mode(gui, qapp, tmp_path) -> None:
    ws = gui.window.workspaces
    host = gui.window.docking
    assert ws.switch("builtin.all")
    ws.save_current("saved")
    path = tmp_path / "last.json"
    host.save_to_file(path)
    assert host.restore_from_file(path)
    _settle(qapp)
    assert ws.switch("user.saved")
    assert gui.ctx.run_command("view.workspace.beginner")
    for _ in range(2):
        assert gui.ctx.run_command("ui.mode.beginner")
        _settle(qapp)
        assert ws.current == "builtin.beginner"
        assert gui.ctx.run_command("ui.mode.research")
        _settle(qapp)
        assert ws.current == "builtin.all"
        assert {"code.view", "noise.editor", "results.numbers"} <= set(host.open_panel_ids())
    assert gui.ctx.run_command("view.reset_layout")
    assert host._dock_topology() == host._default_topology


def test_a_custom_workspace_keeps_its_layout_across_mode_switches(gui, qapp) -> None:
    host = gui.window.docking
    ws = gui.window.workspaces
    dock = host.docks["results.numbers"]
    palette = host.docks["gates.palette"]
    host.manager.addDockWidgetTabToArea(dock, palette.dockAreaWidget())
    ws.save_current("custom")
    for _ in range(3):
        assert gui.ctx.run_command("ui.mode.beginner")
        _settle(qapp)
        assert ws.current == "builtin.beginner"
        assert dock.isClosed() and host._dock_topology() == host._default_topology
        assert gui.ctx.run_command("ui.mode.research")
        _settle(qapp)
        assert ws.current == "user.custom"
        assert not dock.isClosed()
        assert dock.dockAreaWidget() is palette.dockAreaWidget()
        for fade in gui.window.findChildren(ScrollFade):
            assert fade.area is fade.parentWidget()
            if fade.isVisible():
                assert fade.geometry() == fade._band()
    assert ws.reset_to_default()
    _settle(qapp)
    assert host._dock_topology() == host._default_topology


def test_a_result_area_rebuilt_while_sizing_does_not_break_mode_switches(
    gui, qapp, monkeypatch
) -> None:
    host = gui.window.docking
    ws = gui.window.workspaces
    ws.save_current("saved")
    apply_sizes = host.apply_default_sizes

    def rebuild_once() -> None:
        apply_sizes()
        # QtAds 在版面套用期間重建分區。保留相同的可見面板，讓舊分區確實失效。
        monkeypatch.setattr(host, "apply_default_sizes", apply_sizes)
        assert host.manager.restoreState(host.manager.saveState())
        _settle(qapp)

    monkeypatch.setattr(host, "apply_default_sizes", rebuild_once)
    assert gui.ctx.run_command("ui.mode.beginner")
    _settle(qapp)
    assert ws.current == "builtin.beginner"
    assert gui.ctx.run_command("ui.mode.research")
    _settle(qapp)
    assert ws.current == "user.saved"
    assert host.is_panel_open("results.numbers")
