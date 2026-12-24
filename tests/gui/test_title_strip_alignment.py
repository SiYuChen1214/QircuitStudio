"""標題列那一條：視窗按鈕、分頁、模式切換、收合鈕要在同一條垂直中線上；功能區的大按鈕不能太大。

使用者看到視窗按鈕比其他東西低了一截（位置寫死成 14，分頁列的中線是 21），也嫌「執行模擬／取消計算」太大。
"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QWidget

from qcs.gui.widgets.ribbon import COMPACT_ROW, LARGE_HEIGHT, LARGE_ICON, TAB_BOTTOM_PAD


def center_y(window: QWidget, widget: QWidget) -> float:
    top = widget.mapTo(window, widget.rect().topLeft()).y()
    return top + widget.height() / 2


def named(window: QWidget, name: str) -> list[QWidget]:
    return [w for w in window.findChildren(QWidget) if w.objectName() == name and w.isVisible()]


def test_window_buttons_share_the_midline_of_the_tab_row(gui) -> None:
    QApplication.processEvents()
    window = gui.window
    tab_center = (
        center_y(window, window.toolbar.ribbon.tab_row) - TAB_BOTTOM_PAD / 2
    )  # 左右兩邊的東西比分頁抬高
    buttons = named(window, "TitleButton")
    assert len(buttons) == 3
    for button in buttons:
        assert abs(center_y(window, button) - tab_center) <= 1.0, (button.text(), tab_center)


def test_the_mode_switch_and_the_collapse_button_are_on_the_same_line(gui) -> None:
    QApplication.processEvents()
    window = gui.window
    tab_center = (
        center_y(window, window.toolbar.ribbon.tab_row) - TAB_BOTTOM_PAD / 2
    )  # 左右兩邊的東西比分頁抬高
    for name in ("ToolbarModes", "RibbonCollapse"):
        (widget,) = named(window, name)
        assert abs(center_y(window, widget) - tab_center) <= 1.0, name


def test_the_alignment_survives_resizing_the_window(gui) -> None:
    window = gui.window
    window.resize(1100, 700)
    QApplication.processEvents()
    tab_center = (
        center_y(window, window.toolbar.ribbon.tab_row) - TAB_BOTTOM_PAD / 2
    )  # 左右兩邊的東西比分頁抬高
    for button in named(window, "TitleButton"):
        assert abs(center_y(window, button) - tab_center) <= 1.0


def test_without_the_ribbon_the_window_buttons_line_up_with_the_top_tabs(gui, qtbot) -> None:
    """「報告」工作區沒有功能區：按鈕以前退回寫死的 14，剛好壓在畫布的框線上。"""
    window = gui.window
    assert window.workspaces.switch("builtin.report")
    assert not window.toolbar.isVisible()
    area = window.docking.docks["circuit.canvas"].dockAreaWidget()

    def aligned() -> bool:
        middle = center_y(window, area.titleBar())
        return all(abs(center_y(window, b) - middle) <= 1 for b in named(window, "TitleButton"))

    qtbot.waitUntil(aligned, timeout=2000)


def test_compact_ribbon_buttons_are_a_single_row_high(gui) -> None:
    """精簡模式：每個按鈕都是單行，「執行模擬」「取消計算」不再是撐滿整欄的大按鈕。"""
    gui.ctx.settings.set("ribbon.mode", "compact")
    QApplication.processEvents()
    window = gui.window
    window.toolbar.ribbon.select("home", expand=True)
    QApplication.processEvents()
    # 只看現在這個功能區：換模式時舊的還在等著被刪（deleteLater），不能算進去
    ribbon = window.toolbar.ribbon
    buttons = [w for w in ribbon.findChildren(QWidget, "RibbonButton") if w.isVisibleTo(ribbon)]
    assert {w.text() for w in buttons} >= {"執行模擬", "取消計算"}
    for button in buttons:
        assert not button.property("qcsLarge")
        assert button.height() <= COMPACT_ROW, (button.text(), button.height())
        assert button.iconSize().height() <= 20


def test_the_big_run_and_cancel_buttons_of_the_full_ribbon_are_not_oversized(gui) -> None:
    """完整模式的「執行模擬」「取消計算」以前撐滿整欄（78 px、圖示 26），使用者說太大；
    功能區重寫時被蓋掉過一次，這個測試讓它不會再不知不覺變大。"""
    gui.ctx.settings.set("ribbon.mode", "full")
    QApplication.processEvents()
    large = [w for w in named(gui.window, "RibbonButton") if w.property("qcsLarge")]
    assert {w.text() for w in large} >= {"執行模擬", "取消計算"}
    for button in large:
        assert button.height() <= LARGE_HEIGHT, (button.text(), button.height())
        assert button.iconSize() == LARGE_ICON and LARGE_ICON.height() <= 20
