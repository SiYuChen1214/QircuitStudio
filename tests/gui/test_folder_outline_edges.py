"""停靠面板的資料夾外框：分頁列捲動後要重畫；最後一個分頁貼著右邊時不能畫出多餘的鉤子。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

pytestmark = pytest.mark.gui

RESULT_TABS = (
    "results.transpile",
    "results.steps",
    "results.scan",
    "results.compare",
    "results.info",
    "results.advanced",
)


def crowded_area(gui):
    """結果分頁區：視窗縮窄，分頁多到一列放不下（分頁列會出現捲軸）。"""
    window = gui.window
    window.resize(900, 700)
    window.show()
    window.workspaces.switch("builtin.analysis")
    for pid in RESULT_TABS:
        dock = window.docking.docks.get(pid)
        if dock is not None:
            dock.toggleView(True)
    window.docking.docks["results.transpile"].raise_()
    QApplication.processEvents()
    QApplication.processEvents()
    # 重建版面時 QtAds 會把舊的面板區域排進「延後刪除」；測試環境沒有真正的事件循環，要等到之後某一輪
    # processEvents 才真的刪掉，抓到舊區域就會在測試中途失效。先清掉，再抓現在真正用的那一個
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    area = window.docking.docks["results.transpile"].dockAreaWidget()
    outline = next(c for c in area.children() if type(c).__name__ == "FolderOutline")
    return area, outline


def test_scrolling_the_tab_bar_redraws_the_outline(gui) -> None:
    area, outline = crowded_area(gui)
    bar = area.titleBar().tabBar().horizontalScrollBar()
    assert bar.maximum() > 0, "分頁沒有多到需要捲動：測試沒有意義"
    outline.sync()
    before = outline._signature
    bar.setValue(bar.maximum() // 2)
    QApplication.processEvents()
    QApplication.processEvents()
    assert outline._signature != before  # 捲動之後位置簽名更新了，外框跟著重畫
    bar.setValue(bar.maximum())
    QApplication.processEvents()
    QApplication.processEvents()
    assert outline._signature == before  # 捲回去就回到原來的位置


def top_edge_xs(path, top_y: float) -> list[float]:
    """路徑上落在卡片頂邊（y = top_y）的各點，依畫的順序。"""
    return [
        path.elementAt(i).x
        for i in range(path.elementCount())
        if abs(path.elementAt(i).y - top_y) < 0.01
    ]


def test_outline_never_doubles_back_along_the_card_top_edge(gui) -> None:
    """分頁貼近右邊時，內凹曲線若畫到卡片外面，再折回右上角，路徑會在頂邊「往左走」（鉤子）。
    不論選中哪一個分頁（最左、中間、最右），頂邊的 x 都只能單調增加。"""
    area, outline = crowded_area(gui)
    assert len(area.dockWidgets()) >= 3
    for dock in area.dockWidgets():
        area.setCurrentDockWidget(dock)
        QApplication.processEvents()
        path, _focused = outline._outline()
        assert path is not None
        current = area.currentDockWidget()
        top = current.mapTo(area, current.rect().topLeft()).y() + 0.5  # 線中心在像素正中間
        xs = top_edge_xs(path, top)
        assert xs == sorted(xs), (dock.objectName(), xs)
        right = path.boundingRect().right()
        assert right <= area.width(), (dock.objectName(), right, area.width())


def test_an_overflowing_tab_strip_fades_on_the_side_with_hidden_tabs(gui) -> None:
    """分頁太多、一列放不下時，捲軸是隱藏的：被捲出去的那一邊要淡出，才看得出可以捲。"""
    from PySide6.QtWidgets import QApplication

    gui.window.resize(900, 700)
    gui.window.show()
    QApplication.processEvents()
    gui.window.workspaces.switch("builtin.analysis")
    QApplication.processEvents()
    area = gui.window.docking.docks["results.histogram"].dockAreaWidget()
    outline = next(w for w in area.children() if w.__class__.__name__ == "FolderOutline")
    bar = area.titleBar().tabBar().horizontalScrollBar()
    if bar.maximum() <= 0:
        pytest.skip("這個視窗大小分頁放得下，沒有溢出")
    bar.setValue(0)
    assert outline.tab_fade_edges() == (False, True)
    bar.setValue(bar.maximum())
    assert outline.tab_fade_edges() == (True, False)
    bar.setValue(bar.maximum() // 2)
    assert outline.tab_fade_edges() == (True, True)
