"""面板外框（FolderOutline）：拖動分頁時不能在卡片上緣留下殘影。

真實的殘影只在螢幕合成時才看得到（離屏測試擷取不到舊的像素），所以這裡測成因：
外框有變化時要連底下的面板區域一起重畫，而且分頁移動時外框要得到通知。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF
from PySide6.QtWidgets import QApplication

from qcs.gui.docking.host import FolderOutline, _cpp_id, parse_css_color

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


def test_card_lines_are_one_solid_pixel_at_100_percent(gui, qtbot) -> None:
    """線寬 1.25、或畫在小數座標上，100% 縮放時會攤成一深一淡兩列像素，看起來糊。"""
    qtbot.wait(200)
    outlines = all_outlines(gui)
    assert len(outlines) >= 7
    for outline in outlines:
        image = outline.grab().toImage()
        assert image.devicePixelRatio() == 1.0
        path, focused = outline._outline()
        card = path.boundingRect()
        name = outline.area.currentDockWidget().objectName()
        across, down = round(card.center().x()), round(card.bottom() - card.height() / 4)
        near = range(-3, 4)
        sides = {
            "下緣": [(across, round(card.bottom()) + i) for i in near],
            "左緣": [(round(card.left()) + i, down) for i in near],
            "右緣": [(round(card.right()) + i, down) for i in near],
        }
        color = gui.theme.tokens["color.accent" if focused else "color.border"]
        for side, points in sides.items():
            inside = [p for p in points if image.rect().contains(*p)]
            drawn = [alpha for p in inside if (alpha := image.pixelColor(*p).alpha())]
            assert drawn == [parse_css_color(color).alpha()], (name, side)


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 1.75])
def test_aligning_the_lines_keeps_the_shape_of_the_first_tab(gui, monkeypatch, scale) -> None:
    """第一個分頁剛好從卡片圓角結束的地方凸起。對齊像素移動的那一點點，不能讓它變成貼齊卡片左緣。"""
    monkeypatch.setattr(FolderOutline, "devicePixelRatioF", lambda _self: scale)
    docks = gui.window.docking.docks
    for name in ("gates.palette", "circuit.canvas", "code.view", "results.histogram"):
        dock = docks[name]
        area, tab = dock.dockAreaWidget(), dock.tabWidget()
        area.setCurrentDockWidget(dock)
        QApplication.processEvents()
        left = tab.mapTo(area, QPoint(0, 0)).x()
        above_card = dock.mapTo(area, QPoint(0, 0)).y() - 8
        path, _focused = area.findChild(FolderOutline)._outline()
        assert left > 10 and path.contains(QPointF(left + 12, above_card)), name  # 分頁本身
        assert not path.contains(QPointF(left / 2, above_card)), name  # 卡片左上角的上方是空的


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


def test_the_active_results_tab_geometry_obeys_the_tab_radius_token(
    gui, qtbot, monkeypatch
) -> None:
    from PySide6.QtGui import QFontDatabase

    # 分頁寬度取決於分頁文字的字型；主題字型沒安裝時 Qt 改用替代字型。
    # 這種情況下若下面的檢查失敗，是字型缺失而不是程式壞掉，改成跳過並說明原因；
    # 字型有安裝、或檢查本來就通過時，行為和以前完全一樣。
    tab_font = gui.window.docking.docks["results.bloch"].tabWidget().font()
    requested = tab_font.families()[0] if tab_font.families() else tab_font.family()
    installed = {f.casefold() for f in QFontDatabase.families()}
    font_missing = requested.casefold() not in installed
    try:
        area, outline, _dock = results_area(gui)
        bloch = gui.window.docking.docks["results.bloch"]
        area.setCurrentDockWidget(bloch)
        qtbot.wait(100)
        assert area.currentDockWidget() is bloch
        outline.sync()
        radius_before = gui.theme.tokens["radius.lg"]
        calls = count_area_updates(area, monkeypatch)

        def tab_shape(radius: int):
            gui.theme.tokens["radius.tab"] = radius
            gui.theme.changed.emit(dict(gui.theme.tokens))
            path, _focused = outline._outline()
            assert path is not None
            bounds = path.boundingRect()
            tab = bloch.tabWidget()
            tab_top = tab.mapTo(area, tab.rect().topLeft()).y() + 0.5  # 線中心在像素正中間
            assert bounds.top() == pytest.approx(tab_top)  # 不能因為圓角太大把頁籤整個畫掉
            y = tab_top + 0.5
            return next(x + 0.5 for x in range(area.width()) if path.contains(QPointF(x + 0.5, y)))

        square = tab_shape(0)
        qtbot.waitUntil(lambda: bool(calls), timeout=2000)
        calls.clear()
        rounded = tab_shape(10)
        qtbot.waitUntil(lambda: bool(calls), timeout=2000)
        assert rounded >= square + 2  # 上緣起點內縮，是真的畫圓角，而不只是更換權杖
        assert tab_shape(24) >= rounded
        assert gui.theme.tokens["radius.lg"] == radius_before

    except AssertionError:
        if not font_missing:
            raise
        pytest.skip(f"字型 {requested} 未安裝，分頁改用替代字型，無法檢查頁籤圓角幾何")


def test_bloch_tab_is_drawn_when_following_theme_or_at_maximum_manual_radius(gui, qtbot) -> None:

    settings = gui.ctx.settings
    settings.set("appearance.radius", 24)
    settings.set("appearance.radius_mode", "theme")

    def assert_tab(radius: int) -> None:
        assert gui.theme.tokens["radius.tab"] == radius
        area, outline, _dock = results_area(gui)
        bloch = gui.window.docking.docks["results.bloch"]
        area.setCurrentDockWidget(bloch)
        qtbot.wait(30)
        QApplication.processEvents()
        path, _focused = outline._outline()
        assert path is not None
        tab = bloch.tabWidget()
        top = tab.mapTo(area, tab.rect().topLeft()).y() + 0.5
        assert path.boundingRect().top() == pytest.approx(top)

    settings.set("appearance.theme", "emerald-dark")
    assert_tab(2)
    settings.set("appearance.theme", "studio-dark")
    assert_tab(10)
    settings.set("appearance.radius_mode", "manual")
    assert_tab(15)
    settings.set("appearance.radius", 0)
    assert_tab(0)
