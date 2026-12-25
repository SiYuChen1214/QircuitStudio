"""分頁溢出監看：Python 端物件被回收後，事件回呼拿到的是沒有屬性的空殼，
切換主題（觸發大量重新排版）就會丟 AttributeError。曾經按「淺色／深色」就當掉。"""

from __future__ import annotations

import gc

import pytest
import shiboken6

from qcs.gui.docking.host import TabOverflowWatcher, ads

pytestmark = pytest.mark.gui


def _watchers(gui) -> list[TabOverflowWatcher]:
    return gui.window.findChildren(TabOverflowWatcher)


def test_every_watcher_keeps_its_python_state_after_garbage_collection(gui) -> None:
    gc.collect()
    watchers = _watchers(gui)
    assert watchers
    for w in watchers:  # 被回收的物件再被找出來時，是沒有自己屬性的新包裝
        assert w._held is not None, "監看物件的 Python 端被回收了：主機必須保留參照"


def test_toggling_theme_keeps_watchers_alive_and_raises_nothing(gui, qtbot) -> None:
    for _ in range(3):
        assert gui.ctx.run_command("view.toggle_theme")
        qtbot.wait(150)
        gc.collect()
    assert all(w._held is not None for w in _watchers(gui))


def test_a_watcher_finds_its_area_again_after_the_wrapper_is_thrown_away(gui) -> None:
    """量版面的程式用完分割器就丟，PySide 會把同一格面板區的包裝物件標成已刪除（C++ 的還在）。"""
    canvas = gui.window.docking.docks["circuit.canvas"]
    watcher = next(w for w in _watchers(gui) if w.parent().currentDockWidget() is canvas)
    shiboken6.invalidate(watcher._held)
    area = canvas.dockAreaWidget()
    arrow = area.titleBarButton(ads.TitleBarButtonTabsMenu)
    arrow.setVisible(True)  # 畫布只有一個分頁，這顆按鈕應該收起來
    watcher.update()
    assert arrow.isHidden()


def test_tabs_menu_lists_only_closed_panels_and_opens_on_click(gui) -> None:
    """分頁清單按鈕：列出沒開著的面板，點了就打開。"""
    host = gui.window.docking
    host.hide_panel("results.numbers")
    assert not host.is_panel_open("results.numbers")
    watcher = next(w for w in _watchers(gui) if getattr(w, "_menu", None) is not None)
    menu = watcher._menu
    menu.aboutToShow.emit()
    titles = [a.text() for a in menu.actions()]
    assert host.docks["results.numbers"].windowTitle() in titles
    assert all(
        not host.is_panel_open(pid) for pid in host.docks if host.docks[pid].windowTitle() in titles
    )
    action = next(
        a for a in menu.actions() if a.text() == host.docks["results.numbers"].windowTitle()
    )
    action.trigger()
    assert host.is_panel_open("results.numbers")


def test_number_labels_use_lining_tabular_figures(gui) -> None:
    from qcs.gui.panels.results import NumbersPanel

    gui.window.docking.show_panel("results.numbers")
    panel = gui.window.findChild(NumbersPanel)
    from PySide6.QtGui import QFont

    for label in (*panel.values.values(), panel.meta):
        tags = list(label.font().featureTags())
        assert QFont.Tag("lnum") in tags and QFont.Tag("tnum") in tags
