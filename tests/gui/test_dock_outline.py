"""面板外框（FolderOutline）：拖動分頁時不能在卡片上緣留下殘影。

真實的殘影只在螢幕合成時才看得到（離屏測試擷取不到舊的像素），所以這裡測成因：
外框有變化時要連底下的面板區域一起重畫，而且分頁移動時外框要得到通知。"""

from __future__ import annotations

import pytest

from qcs.gui.docking.host import FolderOutline, _cpp_id

pytestmark = pytest.mark.gui


def results_area(gui):
    dock = gui.window.docking.docks["results.statevector"]
    area = dock.dockAreaWidget()
    outline = area.findChild(FolderOutline)
    assert outline is not None
    return area, outline, dock


def count_area_updates(area, monkeypatch) -> list[int]:
    calls: list[int] = []
    original = area.update
    monkeypatch.setattr(area, "update", lambda *a: (calls.append(1), original(*a))[1])
    return calls


def test_every_tab_of_the_area_is_watched_for_moves(gui) -> None:
    area, outline, _dock = results_area(gui)
    outline.sync()
    tabs = [d.tabWidget() for d in area.dockWidgets()]
    assert len(tabs) >= 4  # 機率直方圖、狀態向量、數值、布洛赫球
    assert {_cpp_id(t) for t in tabs} <= outline._watched_tabs


def test_moving_a_tab_repaints_the_whole_area_not_just_the_outline(gui, qtbot, monkeypatch) -> None:
    """回歸：頁籤與卡片連接處的小圓弧在頁籤範圍之外。只重畫外框圖層，舊的圓弧不會被擦掉，
    每移動一格就多留一道刻痕（卡片上緣一排鋸齒）。"""
    area, outline, dock = results_area(gui)
    area.setCurrentDockWidget(dock)  # 真實拖曳時，按下去的分頁會先變成使用中的分頁（外框跟著它）
    outline.sync()
    qtbot.wait(100)
    calls = count_area_updates(area, monkeypatch)
    tab = dock.tabWidget()
    tab.move(tab.x() + 17, tab.y())  # 拖動時，分頁自己會一格一格地移動
    qtbot.waitUntil(lambda: bool(calls), timeout=2000)


def test_a_settled_outline_does_not_keep_repainting(gui, qtbot, monkeypatch) -> None:
    """外框沒有變化時不重畫整個區域：否則「重畫 → 觸發重畫」會無限循環。"""
    area, outline, _dock = results_area(gui)
    outline.sync()
    qtbot.wait(100)
    calls = count_area_updates(area, monkeypatch)
    for _ in range(5):
        outline.sync()
    qtbot.wait(100)
    assert calls == []


def test_switching_tabs_repaints_the_area(gui, qtbot, monkeypatch) -> None:
    area, outline, _dock = results_area(gui)
    outline.sync()
    qtbot.wait(100)
    calls = count_area_updates(area, monkeypatch)
    other = gui.window.docking.docks["results.numbers"]
    other.toggleView(True)
    other.raise_()
    qtbot.waitUntil(lambda: bool(calls), timeout=2000)


# ── 外框不能依賴 QtAds 的標題列、畫失敗要重試 ───────────────────────────
def all_outlines(gui) -> list[FolderOutline]:
    return [o for o in gui.window.findChildren(FolderOutline) if o.isVisible()]


def test_every_panel_draws_its_outline(gui, qtbot) -> None:
    """回歸：外框圖層曾經在啟動時完全畫不出來（卡片外框與頁籤外框都不見了）。"""
    qtbot.wait(200)
    outlines = all_outlines(gui)
    assert len(outlines) >= 7
    for outline in outlines:
        image = outline.grab().toImage()
        drawn = sum(
            1
            for x in range(0, image.width(), 2)
            for y in range(0, image.height(), 2)
            if image.pixelColor(x, y).alpha() > 0
        )
        assert drawn > 20, outline.area.currentDockWidget().objectName()


def test_the_outline_never_touches_the_qtads_title_bar(gui, monkeypatch) -> None:
    """回歸：QtAds 刪掉舊的面板區域時連標題列一起刪掉，新物件剛好用到同一個記憶體位址，PySide 就把
    舊的、已失效的包裝物件交給新物件，碰它（連 isVisible()）都丟「already deleted」。外框的每次重畫都碰了
    它，例外被吞掉，結果外框一直是空白。所以外框完全不能去碰標題列。"""
    import PySide6QtAds as ads  # noqa: N813 - 慣例上 QtAds 都簡稱 ads

    def stale(_self):
        raise RuntimeError("Internal C++ object (CDockAreaTitleBar) already deleted")

    monkeypatch.setattr(ads.CDockAreaWidget, "titleBar", stale)
    for outline in all_outlines(gui):
        path, _focused = outline._outline()  # 不丟例外
        assert path is not None
        outline.sync()


def test_the_toolbar_panel_has_an_outline_without_a_tab(gui) -> None:
    """工具列面板的頁籤是隱藏的：外框只畫卡片，沒有頁籤的凸起。"""
    area = gui.window.docking.docks["app.toolbar"].dockAreaWidget()
    outline = area.findChild(FolderOutline)
    assert not gui.window.docking.docks["app.toolbar"].tabWidget().isVisible()
    path, _focused = outline._outline()
    assert path is not None and path.boundingRect().height() < 220


def test_a_failed_paint_is_retried_instead_of_staying_blank(gui, qtbot, monkeypatch) -> None:
    """面板區域還沒建好時畫不出來是正常的，但之後一定要再畫：否則沒有任何東西會再叫這個圖層重畫。"""
    outline = gui.window.docking.docks["results.bloch"].dockAreaWidget().findChild(FolderOutline)
    original = FolderOutline._outline
    calls: list[int] = []

    def flaky(self):
        calls.append(1)
        if len(calls) <= 2:
            raise RuntimeError("Internal C++ object (CDockAreaWidget) already deleted")
        return original(self)

    monkeypatch.setattr(FolderOutline, "_outline", flaky)
    outline.update()
    qtbot.waitUntil(lambda: len(calls) >= 3 and outline._paint_retries == 0, timeout=3000)
