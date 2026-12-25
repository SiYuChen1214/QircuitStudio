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

from qcs.gui.docking.host import TabScrollSnap, snap_tab_scroll, tab_strip_min_width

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


def test_selecting_a_tab_peeks_right_with_only_the_needed_scroll() -> None:
    keep, following = SPANS[6], (SPANS[7][1], SPANS[8][1])
    # 左側仍然貼齊一個完整分頁，且保留目前分頁和右邊兩個。
    assert (
        snap_tab_scroll(141, LEFTS, maximum=440, viewport=661, keep=keep, next_rights=following)
        == 331
    )
    assert (
        snap_tab_scroll(331, LEFTS, maximum=440, viewport=661, keep=keep, next_rights=following)
        == 331
    )
    # 不夠放兩個完整分頁時，退到一個；連一個也放不下則保留目前分頁即可。
    assert (
        snap_tab_scroll(658, LEFTS, maximum=929, viewport=190, keep=keep, next_rights=following)
        == 658
    )
    assert (
        snap_tab_scroll(658, LEFTS, maximum=929, viewport=150, keep=keep, next_rights=following)
        == 658
    )
    # 沒有溢出時不捲。
    assert (
        snap_tab_scroll(0, LEFTS, maximum=0, viewport=1100, keep=keep, next_rights=following) == 0
    )


def test_peeking_left_fits_two_one_or_no_whole_neighbors() -> None:
    opts = dict(maximum=929, keep=SPANS[4], previous_lefts=(331, 222), next_rights=(658, 767))
    assert snap_tab_scroll(440, LEFTS, viewport=545, **opts) == 222
    assert snap_tab_scroll(331, LEFTS, viewport=545, **opts) == 222
    assert snap_tab_scroll(222, LEFTS, viewport=545, **opts) == 222
    assert snap_tab_scroll(440, LEFTS, viewport=218, **opts) == 331
    assert snap_tab_scroll(440, LEFTS, viewport=217, **opts) == 440
    # 同一個窄視窗，若是點最右邊，仍需往右露出下一頁。
    assert snap_tab_scroll(331, LEFTS, viewport=218, **opts) == 440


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
@pytest.mark.parametrize("selected", ["results.vqe", "physics.model"])
def test_no_tab_is_cut_on_the_left_after_switching_workspaces(gui, selected) -> None:
    """編輯工作區收合整個結果區。切回全面後，必須還原原先的分頁，再量真正顯示的分頁列。"""
    area, _ = _results_area(gui)
    host = gui.window.docking
    chosen = host.docks[selected]
    assert host.is_panel_open(selected)
    area.setCurrentDockWidget(chosen)
    _pump()
    assert area.currentDockWidget() is chosen and chosen.isVisible()
    for workspace in ("builtin.analysis", "builtin.edit"):
        assert gui.window.workspaces.switch(workspace)
        _pump()
    assert not host.is_panel_open(selected) and not host.is_panel_open("results.steps")
    assert not chosen.tabWidget().isVisible()
    assert gui.window.workspaces.switch("builtin.all")
    _pump()
    # QtAds 可能重建了區域，不能沿用切換前的物件。
    area = host.docks["results.steps"].dockAreaWidget()
    outline = next(c for c in area.children() if type(c).__name__ == "FolderOutline")
    assert area.currentDockWidget() is chosen and chosen.isVisible()
    assert chosen.tabWidget().isVisible() and _fully_visible(area, chosen)
    assert outline.cut_tabs()[0] is None
    _check_every_tab(gui, area, outline)


def _check_every_tab(gui, area, outline) -> None:
    strip = area.titleBar().tabBar()
    docks = list(area.dockWidgets())
    assert area.isVisible() and strip.isVisible()
    assert {"results.vqe", "physics.model"} <= {dock.objectName() for dock in docks}
    assert strip.horizontalScrollBar().maximum() > 0
    # 先到最右端，再切回中間的「逐步檢視」，接著逐一確認選中的就是要求的分頁。
    for dock in (docks[-1], gui.window.docking.docks["results.steps"], *docks):
        area.setCurrentDockWidget(dock)
        _pump()
        assert area.currentDockWidget() is dock and dock.isVisible(), dock.objectName()
        assert dock.tabWidget().isVisible(), dock.objectName()
        assert outline.cut_tabs()[0] is None, dock.windowTitle()
        assert _fully_visible(area, dock), dock.windowTitle()


@pytest.mark.gui
def test_clicking_quantum_info_reveals_the_next_two_result_tabs(gui, qtbot) -> None:
    area, outline = _results_area(gui)
    strip = area.titleBar().tabBar()
    bar = strip.horizontalScrollBar()
    info = gui.window.docking.docks["results.info"]
    tab = info.tabWidget()
    following = sorted(
        [d for d in area.dockWidgets() if d.tabWidget().x() > tab.x()],
        key=lambda d: d.tabWidget().x(),
    )
    assert len(following) >= 2
    area.setCurrentDockWidget(info)
    _pump()
    # 按下量子資訊時那一頁仍應在最右邊完整露出，但右鄰都藏著。
    strip.setFixedWidth(tab.x() + tab.width() + 1)
    area.setCurrentDockWidget(area.dockWidgets()[0])
    bar.setValue(0)
    _pump()
    assert bar.maximum() > 0 and bar.value() == 0
    assert _fully_visible(area, info)
    assert not _fully_visible(area, following[0])
    qtbot.mousePress(tab, Qt.MouseButton.LeftButton)
    _pump()
    assert bar.value() == 0  # 尚未放開滑鼠，可能接下來要拖曳，不能先移走頁籤
    qtbot.mouseRelease(tab, Qt.MouseButton.LeftButton)
    _pump()
    assert area.currentDockWidget() is info
    assert bar.value() > 0 and outline.cut_tabs()[0] is None
    assert _fully_visible(area, info)
    assert all(_fully_visible(area, dock) for dock in following[:2])
    # 手動往回捲一格時不會被自動拉回；再按同一頁才重新露出右鄰。
    prior = bar.value()
    _wheel(strip, 120)
    assert bar.value() < prior
    assert _fully_visible(area, info)
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton)
    _pump()
    assert bar.value() == prior


@pytest.mark.gui
@pytest.mark.parametrize("neighbors", [2, 1])
def test_clicking_the_leftmost_tab_reveals_preceding_tabs(gui, qtbot, neighbors) -> None:
    area, outline = _results_area(gui)
    strip = area.titleBar().tabBar()
    bar = strip.horizontalScrollBar()
    steps = gui.window.docking.docks["results.steps"]
    tab = steps.tabWidget()
    area.setCurrentDockWidget(steps)
    _pump()
    docks = sorted(
        (d for d in area.dockWidgets() if d.tabWidget().isVisible()),
        key=lambda d: d.tabWidget().x(),
    )
    i = docks.index(steps)
    previous = docks[i - neighbors : i]
    # 一般寬度能同時容納左右各兩頁；窄視窗只放得下目前分頁和一個鄰居。
    last = docks[i + 2].tabWidget() if neighbors == 2 else tab
    strip.setFixedWidth(last.x() + last.width() - previous[0].tabWidget().x())
    area.setCurrentDockWidget(docks[-1])
    _pump()
    bar.setValue(tab.x())
    _pump()
    before = bar.value()
    assert _fully_visible(area, steps) and not _fully_visible(area, previous[-1])
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton)
    _pump()
    assert area.currentDockWidget() is steps
    assert bar.value() < before and outline.cut_tabs()[0] is None
    assert _fully_visible(area, steps)
    assert all(_fully_visible(area, dock) for dock in previous)
    shown = bar.value()
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton)
    _pump()
    assert bar.value() == shown  # 窄視窗不能反覆在左鄰和右鄰之間跳動
    _wheel(strip, -120)
    assert bar.value() > shown and _fully_visible(area, steps)
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton)
    _pump()
    assert bar.value() == shown


def _ready_to_peek(gui, qtbot, mode="on"):
    from qcs.gui.motion import _transition_active

    area, outline = _results_area(gui)
    strip = area.titleBar().tabBar()
    info = gui.window.docking.docks["results.info"]
    tab = info.tabWidget()
    strip.setFixedWidth(tab.x() + tab.width() + 1)
    gui.ctx.settings.set("appearance.motion", mode)
    _pump()
    # 更改偏好設定本身會觸發主題過場；它完畢後才是一般分頁切換。
    qtbot.waitUntil(lambda: not _transition_active(gui.window), timeout=4000)
    bar = strip.horizontalScrollBar()
    bar.setValue(0)
    _pump()
    # 由測試推進動畫時鐘：即使完整測試時機器繁忙也能精準檢查中途狀態。
    animation = area.findChild(TabScrollSnap)._animation

    def pause(state, _old):
        if state == animation.State.Running:
            animation.pause()

    animation.stateChanged.connect(pause)
    return area, outline, strip, info, animation


@pytest.mark.gui
@pytest.mark.parametrize("mode", ["on", "reduced", "off"])
def test_reveal_glides_without_snapping_each_frame_and_respects_motion(gui, qtbot, mode) -> None:
    area, outline, strip, info, animation = _ready_to_peek(gui, qtbot, mode)
    bar = strip.horizontalScrollBar()
    samples = []
    bar.valueChanged.connect(lambda v: samples.append((v, _fully_visible(area, info))))
    qtbot.mouseClick(info.tabWidget(), Qt.MouseButton.LeftButton)
    _pump()
    if mode == "on":
        assert animation.state() == animation.State.Paused
        for fraction in (0.2, 0.5, 0.8, 1.0):
            animation.setCurrentTime(round(fraction * animation.duration()))
            _pump()
    assert animation.state() == animation.State.Stopped
    assert _fully_visible(area, gui.window.docking.docks["results.scan"])
    assert outline.cut_tabs()[0] is None
    assert all(shown for _, shown in samples)
    values = [v for v, _ in samples]
    assert values and values[-1] == bar.value() > 0
    if mode == "on":
        stops = {d.tabWidget().x() for d in area.dockWidgets()}
        assert any(0 < v < bar.value() and v not in stops for v in values)
        assert all(a < b for a, b in pairwise(values))
        # 按下去就有反應，接近終點才慢下來：前五分之一的時間走掉三成以上，最後五分之一幾乎不動
        assert values[0] > bar.value() * 0.3
        assert values[-2] > bar.value() * 0.95
    else:
        assert values == [bar.value()]


@pytest.mark.gui
def test_wheel_stops_an_in_flight_reveal_and_reclick_still_works(gui, qtbot) -> None:
    area, outline, strip, info, animation = _ready_to_peek(gui, qtbot)
    bar = strip.horizontalScrollBar()
    qtbot.mouseClick(info.tabWidget(), Qt.MouseButton.LeftButton)
    _pump()
    animation.setCurrentTime(animation.duration() // 4)
    assert animation.state() == animation.State.Paused and bar.value() > 0
    _wheel(strip, 120)
    manual = bar.value()
    assert outline.cut_tabs()[0] is None
    assert animation.state() == animation.State.Stopped
    animation.setCurrentTime(animation.duration())
    assert bar.value() == manual
    qtbot.mouseClick(info.tabWidget(), Qt.MouseButton.LeftButton)
    _pump()
    animation.setCurrentTime(animation.duration())
    _pump()
    assert _fully_visible(area, gui.window.docking.docks["results.scan"])
    assert _fully_visible(area, info)
    assert bar.value() > manual


@pytest.mark.gui
def test_dragging_during_a_reveal_stops_it_without_restarting_on_drop(gui, qtbot) -> None:
    from tests.gui.test_tab_drag_preview import _drag, _event

    area, outline, strip, info, animation = _ready_to_peek(gui, qtbot)
    bar = strip.horizontalScrollBar()
    tab = info.tabWidget()
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton)
    _pump()
    animation.setCurrentTime(animation.duration() // 8)
    before = bar.value()
    assert 0 < before < animation.endValue()
    docks = list(area.dockWidgets())
    neighbor = docks[docks.index(info) - 1]
    target = neighbor.tabWidget()
    drop = target.mapToGlobal(target.rect().center())
    _drag(tab, tab.mapToGlobal(tab.rect().center()), drop)
    assert animation.state() == animation.State.Stopped and bar.value() == before
    _event(tab, QEvent.Type.MouseButtonRelease, drop)
    docks = list(area.dockWidgets())
    assert docks.index(info) < docks.index(neighbor)
    assert animation.state() == animation.State.Stopped
    assert outline.cut_tabs()[0] is None and _fully_visible(area, info)


@pytest.mark.gui
def test_reopening_tabs_with_enter_uses_the_final_layout(gui, qtbot) -> None:
    import PySide6QtAds as ads  # noqa: N813

    from qcs.gui.motion import _transition_active

    area, outline = _results_area(gui)
    host = gui.window.docking
    snap = area.findChild(TabScrollSnap)
    animation = snap._animation
    gui.ctx.settings.set("appearance.motion", "on")
    _pump()
    qtbot.waitUntil(lambda: not _transition_active(gui.window), timeout=4000)
    for pid in ("results.info", "results.steps"):
        dock = host.docks[pid]
        host.hide_panel(pid)
        _pump()
        menu = area.titleBar().button(ads.TitleBarButtonTabsMenu).menu()
        menu.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        menu.popup(QPoint(0, 0))
        _pump()
        menu.setActiveAction(next(a for a in menu.actions() if a.text() == dock.windowTitle()))
        qtbot.keyClick(menu, Qt.Key.Key_Return)
        _pump()
        assert area.currentDockWidget() is dock
        qtbot.waitUntil(
            lambda: not snap._reveal_pending and animation.state() == animation.State.Stopped,
            timeout=2500,
        )
        _pump()
        assert _fully_visible(area, dock)
        assert outline.cut_tabs()[0] is None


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
def test_tabs_menu_button_draws_one_themed_arrow_and_lists_closed_panels(gui) -> None:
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
    host = gui.window.docking
    closed = [d.windowTitle() for pid, d in host.docks.items() if not host.is_panel_open(pid)]
    assert titles == (closed or [gui.window.ctx.tr("panel.closed_menu.empty")])


@pytest.mark.gui
def test_results_menu_reopens_a_closed_panel_without_tab_overflow(gui, qtbot) -> None:
    import PySide6QtAds as QtAds

    area, _outline = _results_area(gui)
    host = gui.window.docking
    # 靠使用者真的會做的關閉操作讓分頁全部放得下；強制改列寬反而會掩蓋延遲隱藏。
    for pid in (
        "results.compare",
        "results.scan",
        "results.transpile",
        "results.numbers",
        "results.advanced",
        "results.steps",
        "results.info",
    ):
        host.hide_panel(pid)
        _pump()
    # 在版面排好後才更新 QtAds 選單，重現它排隊覆寫按鈕可見性的順序。
    area.titleBar().markTabsMenuOutdated()
    qtbot.wait(80)
    assert area.titleBar().tabBar().horizontalScrollBar().maximum() == 0

    button = area.titleBar().button(QtAds.TitleBarButtonTabsMenu)
    assert button.isVisible()
    menu = button.menu()
    menu.aboutToShow.emit()
    closed = [d.windowTitle() for pid, d in host.docks.items() if not host.is_panel_open(pid)]
    assert [action.text() for action in menu.actions()] == closed

    numbers = host.docks["results.numbers"]
    next(a for a in menu.actions() if a.text() == numbers.windowTitle()).trigger()
    _pump()
    assert host.is_panel_open("results.numbers") and area.currentDockWidget() is numbers
    assert button.isVisible()
    menu.aboutToShow.emit()
    assert numbers.windowTitle() not in [action.text() for action in menu.actions()]


@pytest.mark.gui
def test_other_dock_areas_keep_overflow_only_menu(gui) -> None:
    import PySide6QtAds as QtAds

    _results_area(gui)
    host = gui.window.docking
    dock = host.docks["circuit.canvas"]
    area = dock.dockAreaWidget()
    strip = area.titleBar().tabBar()
    button = area.titleBar().button(QtAds.TitleBarButtonTabsMenu)
    assert strip.isVisible() and strip.horizontalScrollBar().maximum() == 0
    assert not button.isVisible()
    title = dock.windowTitle()
    dock.setWindowTitle(title * 48)
    _pump()
    assert strip.horizontalScrollBar().maximum() > 0
    assert button.isVisible()
    dock.setWindowTitle(title)
    _pump()
    assert strip.horizontalScrollBar().maximum() == 0
    assert not button.isVisible()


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
