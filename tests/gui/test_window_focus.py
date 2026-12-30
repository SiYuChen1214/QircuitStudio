"""視窗縮放的欄寬、鍵盤焦點、設定視窗的 Enter、開檔後的視窗標題（#121）。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPushButton

from qcs.app.edits import AddOperation
from qcs.gui.dialogs.settings_dialog import SettingsDialog
from qcs.gui.panels.scan_panel import ScanPanel

pytestmark = pytest.mark.gui


def shown(gui, qtbot):
    gui.window.show()
    qtbot.waitExposed(gui.window)
    gui.window.activateWindow()
    qtbot.wait(50)
    return gui.window


def widths(window) -> list[int]:
    docking = window.docking
    return docking._find_column_splitter(docking.manager.rootSplitter()).sizes()


def test_all_three_columns_shrink_with_the_window(gui, qtbot) -> None:
    window = shown(gui, qtbot)
    window.resize(1920, 1080)
    qtbot.wait(100)
    wide = widths(window)
    window.resize(1024, 640)
    qtbot.wait(100)
    narrow = widths(window)
    assert all(n < w for n, w in zip(narrow, wide, strict=True)), (wide, narrow)
    assert min(narrow[0], narrow[2]) >= 270, narrow  # 左右欄不縮到放不下內容
    assert narrow[1] >= 360, narrow
    window.resize(1920, 1080)
    qtbot.wait(100)
    assert widths(window) == pytest.approx(wide, abs=8)


def test_the_open_side_column_still_shrinks_when_the_other_is_closed(gui, qtbot) -> None:
    window = shown(gui, qtbot)
    window.resize(1920, 1080)
    qtbot.wait(100)
    docking = window.docking
    left_column = docking._find_column_splitter(docking.manager.rootSplitter()).widget(0)
    for dock in [d for d in docking.docks.values() if left_column.isAncestorOf(d)]:
        dock.toggleView(False)  # 左欄的面板全部關掉
    qtbot.wait(100)
    wide = widths(window)
    assert wide[0] == 0, wide
    window.resize(1024, 640)
    qtbot.wait(100)
    narrow = widths(window)
    assert narrow[0] == 0 and narrow[2] < wide[2], (wide, narrow)


def test_focus_never_lands_on_a_window_button(gui, qtbot) -> None:
    window = shown(gui, qtbot)
    docking = window.docking
    docking.docks["results.histogram"].raise_()
    qtbot.wait(50)
    histogram = docking.docks["results.histogram"].widget()
    button = next(
        w
        for w in histogram.findChildren(QPushButton)
        if w.isVisible() and w.focusPolicy() != Qt.FocusPolicy.NoFocus
    )
    button.setFocus()
    for move in (docking.docks["results.numbers"].raise_, docking.reset_layout):
        move()
        qtbot.wait(100)
        focus = QApplication.focusWidget()
        assert focus is None or focus.objectName() != "TitleButton"


def test_running_a_scan_does_not_move_focus_to_export(gui, qtbot, monkeypatch) -> None:
    monkeypatch.setattr(ScanPanel, "USE_PROCESS", False)
    window = shown(gui, qtbot)
    gui.ctx.document.execute(AddOperation("h", (0,)))
    dock = window.docking.docks["results.scan"]
    dock.toggleView(True)
    dock.raise_()
    qtbot.wait(50)
    panel = dock.widget()
    panel.points.setValue(3)
    panel.run_button.setFocus()
    assert panel.run_button.hasFocus()
    assert panel.run()
    assert QApplication.focusWidget() is not panel.export_button
    qtbot.waitUntil(lambda: not panel.running and panel._result is not None, timeout=60000)
    qtbot.waitUntil(panel.run_button.hasFocus, timeout=10000)


def test_enter_in_the_settings_search_opens_nothing(gui, qtbot) -> None:
    ran: list[str] = []
    dialog = SettingsDialog(gui.ctx, gui.window)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.wait(50)
    gui.ctx.run_command = lambda command, *a, **k: ran.append(command)
    dialog.search.setFocus()
    qtbot.keyClick(dialog.search, Qt.Key.Key_Return)
    assert ran == [] and dialog.isVisible()
    assert not any(b.autoDefault() for b in dialog.findChildren(QPushButton))


def test_the_window_title_follows_opening_and_new(gui, tmp_path) -> None:
    files = gui.window.files
    path = tmp_path / "貝爾.qcs"
    gui.ctx.document.execute(AddOperation("h", (0,)))
    assert files._save_to(path)
    files.new()
    assert "貝爾" not in gui.window.windowTitle()
    files.open(path)
    assert "貝爾.qcs" in gui.window.windowTitle()
