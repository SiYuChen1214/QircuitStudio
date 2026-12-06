"""最外圍的留白：左、右、下和面板之間的縫一樣寬；標題列不要太高。

以前左、右、下都是 0（卡片直接貼著視窗邊緣），而上面因為標題列太高（44 px）顯得離很遠。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint

pytestmark = pytest.mark.gui


def gap(gui) -> int:
    return int(gui.theme.tokens["space.2"])


def area_rect(gui, panel_id: str):
    area = gui.window.docking.docks[panel_id].dockAreaWidget()
    top_left = area.mapTo(gui.window, QPoint(0, 0))
    return top_left.x(), top_left.y(), top_left.x() + area.width(), top_left.y() + area.height()


def test_left_right_and_bottom_margins_equal_the_gap_between_panels(gui, qtbot) -> None:
    qtbot.wait(200)
    g = gap(gui)
    manager = gui.window.docking.manager
    margins = manager.layout().contentsMargins()
    assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (g, 0, g, g)
    window_width = gui.window.width()
    left, _t, _r, _b = area_rect(gui, "gates.palette")
    _l, _t2, right, _b2 = area_rect(gui, "code.view")
    assert left == g  # 左邊的卡片離視窗邊緣
    assert window_width - right == g  # 右邊的卡片離視窗邊緣
    _l3, _t3, _r3, bottom = area_rect(gui, "gate.inspector")
    manager_bottom = manager.mapTo(gui.window, QPoint(0, manager.height())).y()
    assert manager_bottom - bottom == g  # 最下面的卡片離容器下緣


def test_the_outer_margin_matches_the_gap_between_two_stacked_panels(gui, qtbot) -> None:
    qtbot.wait(200)
    _l, _t, _r, palette_bottom = area_rect(gui, "gates.palette")
    _l2, inspector_top, _r2, _b2 = area_rect(gui, "gate.inspector")
    assert inspector_top - palette_bottom == gap(gui)  # 縫 = 外圍留白：四邊看起來一致


def test_the_title_bar_is_not_too_tall(gui) -> None:
    """回歸：標題列（選單＋視窗按鈕）44 px，第一排面板離視窗上緣太遠。"""
    assert gui.window.title_bar.height() <= 36


def test_margins_follow_the_density_setting(gui, qtbot) -> None:
    """「間距密度」改變時 space.2 跟著變，縫的寬度和外圍留白要一起變，才會維持四邊一致。"""
    before = gap(gui)
    gui.ctx.settings.set("appearance.density", "comfortable")
    qtbot.waitUntil(lambda: gap(gui) != before, timeout=3000)
    margins = gui.window.docking.manager.layout().contentsMargins()
    assert (margins.left(), margins.right(), margins.bottom()) == (gap(gui),) * 3


def test_tab_text_is_vertically_centred_between_the_tab_top_and_the_card_line() -> None:
    """頁籤的文字要和「頁籤上緣線」「下方卡片上緣線」等距。實測（真實螢幕、標準字型）原本文字離上緣線
    4.4 px、離下方卡片線 7.3 px，偏高；內距改成上 3／下 1（總和仍是 4，頁籤高度不變）後是 5.5／6.1。
    離屏測試沒有字型、量不到真實的筆畫，所以這裡只守住設計：上比下多、總和不變。"""
    import re
    from pathlib import Path

    qss = (
        Path(__file__).resolve().parents[2] / "qcs" / "gui" / "theme" / "base.qss.tpl"
    ).read_text(encoding="utf-8")
    block = re.search(r"ads--CDockWidgetTab \{(.*?)\n\}", qss, flags=re.DOTALL).group(1)
    match = re.search(
        r"padding:\s*(\d+)px\s+\{\{space\.4\}\}px\s+(\d+)px\s+\{\{space\.4\}\}px", block
    )
    assert match, "頁籤的內距要寫成「上 右 下 左」四個值"
    top, bottom = match.groups()
    assert int(top) > int(bottom) and int(top) + int(bottom) == 4
