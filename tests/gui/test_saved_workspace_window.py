"""已儲存的工作區只換面板；主視窗的大小與顯示模式屬於目前的工作階段。"""

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QInputDialog

from qcs.gui import motion

pytestmark = pytest.mark.gui


def _choose(window, monkeypatch, name):
    def select(_parent, _title, _prompt, entries, *_args):
        assert name in entries
        return name, True

    monkeypatch.setattr(QInputDialog, "getItem", select)
    window.actions.actions["workspace.switch"].trigger()
    assert window.workspaces.current == f"user.{name}"


def _active(window):
    return [layer for layer in window.findChildren(motion._TransitionLayer) if layer.isVisible()]


@pytest.mark.parametrize("mode", ["normal", "filled", "fullscreen"])
def test_saved_workspace_keeps_window_and_plays_panel_transition(gui, qtbot, monkeypatch, mode):
    window = gui.window
    manager = window.workspaces
    window.setGeometry(44, 56, 1130, 674)
    assert manager.switch("builtin.edit")
    QApplication.processEvents()
    manager.save_current("編輯配置")
    assert manager.switch("builtin.code")
    window.setGeometry(23, 34, 1212, 703)
    QApplication.processEvents()
    normal = window.geometry()
    if mode == "filled":
        window.fill_screen()
    elif mode == "fullscreen":
        gui.ctx.run_command("view.toggle_fullscreen")
    gui.ctx.settings.set("appearance.motion", "on")
    QApplication.processEvents()
    before = window.geometry(), window.normalGeometry(), window.windowState(), window.filled
    _choose(window, monkeypatch, "編輯配置")
    assert (
        window.geometry(),
        window.normalGeometry(),
        window.windowState(),
        window.filled,
    ) == before
    qtbot.waitUntil(lambda: bool(_active(window)), timeout=5000)
    assert window.docking.is_panel_open("gates.palette")
    assert not window.docking.is_panel_open("code.view")
    assert (
        window.geometry(),
        window.normalGeometry(),
        window.windowState(),
        window.filled,
    ) == before
    _active(window)[0].finish()
    if mode == "filled":
        window.unfill_screen()
    elif mode == "fullscreen":
        gui.ctx.run_command("view.toggle_fullscreen")
    QApplication.processEvents()
    assert window.geometry() == normal


@pytest.mark.parametrize("source", ["builtin.edit", "builtin.code"])
def test_saved_workspace_has_no_temporary_title_gap_above_the_live_ribbon(
    gui, qtbot, monkeypatch, source
):
    window = gui.window
    manager = window.workspaces
    assert manager.switch("builtin.edit")
    QApplication.processEvents()
    manager.save_current("自訂配置")
    assert manager.switch(source)
    gui.ctx.settings.set("appearance.motion", "on")
    QApplication.processEvents()

    def ribbon_top():
        return window.toolbar.mapTo(window, QPoint()).y()

    top = ribbon_top()
    _choose(window, monkeypatch, "自訂配置")
    # 功能區不會被過場快照遮住。不能等 processEvents 把首幀的錯位修好才量。
    assert ribbon_top() == top
    qtbot.waitUntil(lambda: not motion._workspace_active(window), timeout=5000)
    assert ribbon_top() == top


def test_session_file_still_restores_geometry_but_workspace_never_calls_restore_geometry(
    gui, monkeypatch, tmp_path
):
    window = gui.window
    restores = []
    original = window.restoreGeometry

    def record(data):
        restores.append(bytes(data))
        return original(data)

    monkeypatch.setattr(window, "restoreGeometry", record)
    path = tmp_path / "last.json"
    before = bytes(window.saveGeometry())
    window.docking.save_to_file(path)
    window.workspaces.save_current("存檔")
    _choose(window, monkeypatch, "存檔")
    assert not restores
    assert window.docking.restore_from_file(path)
    assert restores == [before]
