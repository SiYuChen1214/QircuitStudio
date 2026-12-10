"""分頁列捲動停在分頁左緣、分頁清單按鈕只有一個箭頭、實驗設定面板不被長的後端名稱撐寬。

使用者回報（2026-12-10）：下方結果區的分頁列捲到最右邊再切到「逐步檢視」，最左邊的分頁被切掉
一截又被外框圖層蓋掉，左邊空出一大段，看起來像分頁被改成置中；分頁清單按鈕疊著兩個箭頭；
啟用範例外掛後「實驗設定」右邊整排被切掉。"""

from __future__ import annotations

from itertools import pairwise

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from qcs.gui.docking.host import snap_tab_scroll, tab_strip_min_width

# 實測的分頁位置（1463×790、結果區十個分頁、可見寬度 661）
SPANS = [(0, 141), (141, 222), (222, 331), (331, 440), (440, 549), (549, 658), (658, 767),
         (767, 848), (848, 929), (929, 1010)]  # fmt: skip
LEFTS = [left for left, _ in SPANS]


# ── 純計算 ────────────────────────────────────────────


def test_tabs_that_fit_are_not_padded() -> None:
    assert tab_strip_min_width(SPANS[:3], 661) == 0
    assert tab_strip_min_width([], 661) == 0


def test_the_strip_is_padded_so_the_last_tab_shows_with_a_whole_tab_on_the_left() -> None:
    # 不撐的話最多只能捲到 1010 - 661 = 349，落在「布洛赫球」中間
    width = tab_strip_min_width(SPANS, 661)
    assert width - 661 in LEFTS  # 最右邊的捲動位置是某個分頁的左緣
    assert width - 661 + 661 >= 1010  # 而且最後一個分頁完整露出
    assert width - 661 == 440


def test_scrolling_right_stops_at_the_next_tab_edge_and_left_at_the_previous_one() -> None:
    kw = {"maximum": 440, "viewport": 661}
    assert snap_tab_scroll(60, LEFTS, direction=1, **kw) == 141  # 滾輪一格 60 px 也會前進一個分頁
    assert snap_tab_scroll(141 - 60, LEFTS, direction=-1, **kw) == 0
    assert snap_tab_scroll(222, LEFTS, direction=1, **kw) == 222  # 已經在分頁左緣：不動
    assert snap_tab_scroll(400, LEFTS, direction=1, **kw) == 440


def test_the_newly_selected_tab_stays_fully_visible() -> None:
    kw = {"maximum": 440, "viewport": 661, "direction": 0}
    assert snap_tab_scroll(349, LEFTS, keep=(440, 549), **kw) == 331
    assert snap_tab_scroll(0, LEFTS, keep=(929, 1010), **kw) == 440
    assert snap_tab_scroll(440, LEFTS, keep=(141, 222), **kw) == 141


# ── 實際的分頁列 ─────────────────────────────────────


def _pump() -> None:
    for _ in range(4):
        QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()


def _results_area(gui):
    gui.window.resize(1463, 790)
    gui.window.show()
    _pump()
    area = gui.window.docking.docks["results.steps"].dockAreaWidget()
    outline = next(c for c in area.children() if type(c).__name__ == "FolderOutline")
    return area, outline


def _wheel(strip, dy: int) -> None:
    pos = QPointF(strip.width() / 2, strip.height() / 2)
    event = QWheelEvent(pos, strip.mapToGlobal(pos), QPoint(0, 0), QPoint(0, dy),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)  # fmt: skip
    QApplication.sendEvent(strip.viewport(), event)
    _pump()


def _fully_visible(area, dock) -> bool:
    strip = area.titleBar().tabBar()
    tab = dock.tabWidget()
    left = tab.mapTo(strip.viewport(), QPoint(0, 0)).x()
    return left >= 0 and left + tab.width() <= strip.viewport().width()


@pytest.mark.gui
def test_no_tab_is_ever_cut_on_the_left_edge(gui) -> None:
    area, outline = _results_area(gui)
    _check_every_tab(gui, area, outline)


@pytest.mark.gui
def test_no_tab_is_cut_on_the_left_after_switching_workspaces(gui) -> None:
    """切換工作區（還原版面）時 QtAds 重建面板區域，新區域可能只是普通的 QWidget 包裝：
    靠區域物件的寫法在這裡會悄悄失效。使用者每次開程式也是走還原版面這條路。"""
    _results_area(gui)
    for workspace in ("builtin.analysis", "builtin.edit"):
        assert gui.window.workspaces.switch(workspace)
        _pump()
    area = gui.window.docking.docks["results.steps"].dockAreaWidget()
    outline = next(c for c in area.children() if type(c).__name__ == "FolderOutline")
    _check_every_tab(gui, area, outline)


def _check_every_tab(gui, area, outline) -> None:
    strip = area.titleBar().tabBar()
    bar = strip.horizontalScrollBar()
    if bar.maximum() <= 0:
        pytest.skip("這個視窗大小分頁放得下，沒有溢出")
    # 使用者的步驟：先到最後一個分頁（捲到最右），再切回中間的「逐步檢視」
    area.setCurrentDockWidget(area.dockWidgets()[-1])
    _pump()
    area.setCurrentDockWidget(gui.window.docking.docks["results.steps"])
    _pump()
    assert outline.cut_tabs()[0] is None
    assert _fully_visible(area, area.currentDockWidget())
    # 從清單裡挑任何一個分頁也一樣
    for dock in area.dockWidgets():
        area.setCurrentDockWidget(dock)
        _pump()
        assert outline.cut_tabs()[0] is None, dock.windowTitle()
        assert _fully_visible(area, dock), dock.windowTitle()


@pytest.mark.gui
def test_the_mouse_wheel_still_scrolls_tab_by_tab_both_ways(gui) -> None:
    area, outline = _results_area(gui)
    strip = area.titleBar().tabBar()
    bar = strip.horizontalScrollBar()
    if bar.maximum() <= 0:
        pytest.skip("這個視窗大小分頁放得下，沒有溢出")
    bar.setValue(0)
    _pump()
    seen = [bar.value()]
    for _ in range(20):
        _wheel(strip, -120)
        assert outline.cut_tabs()[0] is None
        seen.append(bar.value())
        if bar.value() == bar.maximum():
            break
    assert seen[-1] == bar.maximum()  # 捲得到底，不會卡在半路
    assert all(b > a for a, b in pairwise(seen))  # 每一格都有前進
    _wheel(strip, 120)
    assert bar.value() < bar.maximum()  # 往回捲也動得了
    assert outline.cut_tabs()[0] is None


@pytest.mark.gui
def test_tabs_are_not_padded_once_the_window_is_wide_enough(gui) -> None:
    area, _outline = _results_area(gui)
    strip = area.titleBar().tabBar()
    gui.window.resize(2400, 790)
    _pump()
    from PySide6.QtWidgets import QWidget

    container = strip.findChild(QWidget, "tabsContainerWidget")
    if strip.horizontalScrollBar().maximum() > 0:
        pytest.skip("離屏環境的字型太寬，2400 px 仍放不下")
    assert container.minimumWidth() == 0


# ── 分頁清單按鈕 ────────────────────────────────────


@pytest.mark.gui
def test_tabs_menu_button_draws_one_themed_arrow_and_lists_every_tab(gui) -> None:
    import PySide6QtAds as QtAds

    area, _outline = _results_area(gui)
    button = next(
        b for b in area.findChildren(QtAds.CTitleBarButton) if b.objectName() == "tabsMenuButton"
    )
    sheet = QApplication.instance().styleSheet()
    # 帶選單的按鈕 Qt 會另外畫一個小三角形，和圖示疊成兩個箭頭：樣式表要把它關掉
    assert "tabsMenuButton::menu-indicator" in sheet
    assert not button.icon().isNull()
    menu = button.menu()
    menu.aboutToShow.emit()  # QtAds 在選單打開前才填入項目
    titles = [a.text() for a in menu.actions()]
    assert titles == [d.windowTitle() for d in area.dockWidgets()]


# ── 實驗設定面板 ────────────────────────────────────


LONG_BACKEND = "一個名稱非常非常非常非常非常非常非常非常非常非常非常非常長的取樣後端（範例外掛）"


@pytest.mark.gui
def test_a_long_backend_name_does_not_widen_the_experiment_panel(qapp, qtbot, paths) -> None:
    """外掛在主視窗建立之前就載入（gui/app.py）：後端要先註冊、再建視窗才重現得出來。
    下拉選單預設只在第一次顯示時依內容決定寬度，視窗開好之後才加的名稱不會撐寬，測不出問題。"""
    from PySide6.QtWidgets import QScrollArea

    from qcs.core.sim.backends import SAMPLING_BACKENDS, SamplingBackend
    from tests.gui.conftest import make_gui

    SAMPLING_BACKENDS.register(
        SamplingBackend(
            id="test.long", title_key="", run_counts=lambda *a: {}, owner="test.backends",
            title_literal=LONG_BACKEND,
        )
    )  # fmt: skip
    try:
        gui = make_gui(qapp, qtbot, paths)
        gui.window.resize(1463, 790)
        _pump()
        panel = gui.window.docking.docks["experiment.card"].widget()
        body = panel.findChild(QScrollArea).widget()
        combo = panel.backend
        assert combo.isVisibleTo(body)  # 有兩個以上的後端，這一列才出現
        name_width = combo.fontMetrics().horizontalAdvance(LONG_BACKEND)
        # 依最長名稱決定寬度的話，選單比名稱還寬；現在只留幾個字的寬度
        assert combo.minimumSizeHint().width() < name_width * 0.6
        assert body.minimumSizeHint().width() < name_width
    finally:
        SAMPLING_BACKENDS.unregister_owner("test.backends")
