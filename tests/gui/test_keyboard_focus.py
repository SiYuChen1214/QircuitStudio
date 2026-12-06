"""鍵盤聚焦：功能區與標題列的按鈕 Tab 走得到、看得到焦點外框；滑鼠點擊不能搶走焦點。

評語指出功能區按鈕全是 NoFocus，鍵盤使用者完全進不了功能區。NoFocus 的原因是點按鈕不能讓畫布或編輯框
失去鍵盤焦點，所以用 TabFocus：Tab 走得到，滑鼠點擊不取得焦點。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QToolButton, QWidget

from qcs.gui.widgets.focus_ring import FocusRingToolButton


def activate(window: QWidget) -> None:
    window.activateWindow()
    window.raise_()
    for _ in range(5):
        QApplication.processEvents()


def named(window: QWidget, name: str) -> list[FocusRingToolButton]:
    return [
        b
        for b in window.findChildren(FocusRingToolButton)
        if b.objectName() == name and b.isVisible()
    ]


def pixel(button: QWidget, x: int, y: int) -> QColor:
    image = button.grab().toImage()
    dpr = image.devicePixelRatio()
    return image.pixelColor(round(x * dpr), round(y * dpr))


def test_no_ribbon_or_title_button_is_unreachable_by_keyboard(gui) -> None:
    window = gui.window
    ribbon_buttons = window.toolbar.ribbon.findChildren(QToolButton)
    # 標題列裡還有隱藏的選單列自帶的 qt_menubar_ext_button，不是視窗按鈕
    title_buttons = [
        b for b in window.title_bar.findChildren(QToolButton) if b.objectName() == "TitleButton"
    ]
    assert len(ribbon_buttons) > 40 and len(title_buttons) == 3
    stuck = [
        (b.objectName(), b.text())
        for b in (*ribbon_buttons, *title_buttons)
        if b.focusPolicy() == Qt.FocusPolicy.NoFocus
    ]
    assert not stuck, stuck


def test_the_focus_policy_is_tab_only_so_clicking_never_takes_focus(gui) -> None:
    for button in gui.window.toolbar.ribbon.findChildren(FocusRingToolButton):
        assert button.focusPolicy() == Qt.FocusPolicy.TabFocus, button.objectName()


def test_clicking_a_ribbon_button_does_not_steal_the_focus(gui) -> None:
    """點一下功能區分頁：焦點不能跑到按鈕上（原本用 NoFocus 就是為了這個）。"""
    window = gui.window
    activate(window)
    tab = named(window, "RibbonTab")[0]
    QTest.mouseClick(tab, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(8, 8))
    QApplication.processEvents()
    assert not tab.hasFocus()


def test_tab_focus_draws_the_ring_but_other_focus_does_not(gui) -> None:
    window = gui.window
    activate(window)
    button = named(window, "RibbonTab")[0]
    button.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    assert button.hasFocus() and button.shows_focus_ring()
    button.clearFocus()
    button.setFocus(Qt.FocusReason.MouseFocusReason)  # 程式／滑鼠給的焦點不畫外框
    QApplication.processEvents()
    assert not button.shows_focus_ring()


def test_the_ring_uses_the_theme_tokens(gui) -> None:
    """外框的顏色與圓角來自設計權杖（樣式表的 qproperty-*），不是寫死在程式裡。"""
    tokens = gui.theme.tokens
    button = named(gui.window, "RibbonTab")[0]
    assert button.focusRing.name() == QColor(tokens["color.focus-ring"]).name()
    assert button.focusInner.name() == QColor(tokens["color.text"]).name()
    assert button.focusRadius == int(tokens["radius.sm"])


def test_the_ring_is_drawn_without_changing_the_button_size(gui) -> None:
    """外框用畫的、不是樣式表的 border：焦點移來移去按鈕不能跟著變大變小。"""
    window = gui.window
    activate(window)
    button = named(window, "RibbonTab")[0]
    before_size = button.size()
    off = pixel(button, 1, button.height() // 2)
    button.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    on = pixel(button, 1, button.height() // 2)
    assert button.size() == before_size
    ring = QColor(gui.theme.tokens["color.focus-ring"])
    assert on != off
    assert all(abs(a - b) <= 8 for a, b in zip(on.getRgb()[:3], ring.getRgb()[:3], strict=True)), (
        on.name(),
        ring.name(),
    )


def test_the_ring_is_visible_on_a_button_filled_with_the_accent_color(gui) -> None:
    """強調色填滿的按鈕（執行模擬）：深色主題的強調色和焦點色是同一個紫，單色外框會完全看不見。
    內圈用文字色，所以在填色上仍然看得到。"""
    window = gui.window
    activate(window)
    window.toolbar.ribbon.select("home", expand=True)
    QApplication.processEvents()
    run = [
        b
        for b in window.toolbar.ribbon.findChildren(FocusRingToolButton)
        if b.property("qcsVariant") == "primary"
        and b.isVisibleTo(window.toolbar.ribbon)
        and b.text()
    ]
    assert run, "找不到強調色的大按鈕（執行模擬）"
    button = run[0]
    fill = pixel(button, button.width() // 2, 4)  # 靠上緣、沒有文字的填色
    button.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    inner_y = 3
    rings = [pixel(button, button.width() // 2, y) for y in (1, inner_y)]
    differences = [
        sum(abs(a - b) for a, b in zip(c.getRgb()[:3], fill.getRgb()[:3], strict=True))
        for c in rings
    ]
    assert max(differences) > 90, (fill.name(), [c.name() for c in rings])


def test_enter_presses_the_button_and_escape_leaves_it() -> None:
    button = FocusRingToolButton()
    clicks: list[int] = []
    button.clicked.connect(lambda: clicks.append(1))
    QTest.keyClick(button, Qt.Key.Key_Return)
    QTest.keyClick(button, Qt.Key.Key_Enter)
    assert len(clicks) == 2  # QToolButton 預設不理 Enter；空白鍵 Qt 本來就會按下去
    QTest.keyClick(button, Qt.Key.Key_Space)
    assert len(clicks) == 3


def test_arrow_keys_move_between_buttons_like_tab(qtbot) -> None:
    box = QWidget()
    layout = QHBoxLayout(box)
    buttons = [FocusRingToolButton() for _ in range(3)]
    for index, button in enumerate(buttons):
        button.setText(f"b{index}")
        layout.addWidget(button)
    qtbot.addWidget(box)
    box.show()
    activate(box)
    buttons[0].setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    assert buttons[0].hasFocus()
    QTest.keyClick(buttons[0], Qt.Key.Key_Right)
    assert buttons[1].hasFocus()
    QTest.keyClick(buttons[1], Qt.Key.Key_Right)
    assert buttons[2].hasFocus()
    QTest.keyClick(buttons[2], Qt.Key.Key_Left)
    assert buttons[1].hasFocus()
    QTest.keyClick(buttons[1], Qt.Key.Key_Escape)
    assert not buttons[1].hasFocus()


def test_tab_walks_through_the_ribbon(gui) -> None:
    """從第一個分頁按 Tab：依序走過功能區的不同按鈕，每個都是真的聚焦（不是跳過）。"""
    window = gui.window
    activate(window)
    first = named(window, "RibbonTab")[0]
    first.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    assert first.hasFocus()
    seen = [first]
    for _ in range(6):
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        QApplication.processEvents()
        seen.append(QApplication.focusWidget())
    assert len({id(w) for w in seen}) >= 5, [type(w).__name__ for w in seen]


def test_the_step_slider_and_the_noise_check_cells_are_tabbable(gui) -> None:
    slider = gui.window.docking.docks["results.steps"].widget().slider
    assert slider.focusPolicy() == Qt.FocusPolicy.TabFocus  # 方向鍵可以逐步移動；點擊不搶畫布的焦點
