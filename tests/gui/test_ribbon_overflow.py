"""功能區橫向邊界：不能裁掉半顆按鈕、壓成省略號，或捲到找不到焦點。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from qcs.app.commands import Command
from qcs.gui.metrics import space
from qcs.gui.widgets.ribbon import RibbonButton


def settle() -> None:
    for _ in range(4):
        QApplication.processEvents()


def on_screen(rb) -> set[RibbonButton]:
    strip = rb.strip
    viewport = strip.viewport()
    visible = set()
    for button in rb._page_widgets[rb.current].findChildren(RibbonButton):
        left = button.mapTo(viewport, QPoint()).x()
        right = left + button.width()
        if right <= 0 or left >= viewport.width():
            continue
        assert 0 <= left < right <= viewport.width(), (rb.current, button.text(), left, right)
        assert button.width() >= button.sizeHint().width(), button.text()
        x = button.mapTo(strip, QPoint()).x()
        assert min(x, strip.width() - x - button.width()) >= space(rb.ctx, 3)
        visible.add(button)
    assert visible
    return visible


def test_quirk_exporter_uses_spare_group_padding_before_it_needs_to_scroll(gui) -> None:
    """「常用」最後一組正好多了一個外掛，實機 175% 時 Quirk JSON 曾經超出藍框。"""
    gui.ctx.commands.register(
        Command(
            id="export.format.quirk-json",
            title_key="test.quirk",
            title_literal="Quirk JSON",
            category="cat.file",
            handler=lambda _c: None,
            owner="test",
        )
    )
    rb = gui.window.toolbar.ribbon
    rb.select("home")
    gui.window.resize(2600, 820)
    settle()
    page = rb._page_widgets["home"]
    buttons = set(page.findChildren(RibbonButton))
    assert any(b.property("commandId") == "export.format.quirk-json" for b in buttons)
    # 不依賴平台字型：用目前字型的自然寬度製造只差一小段就放得下的情況。
    width = gui.window.width() - rb.strip.width() + page.sizeHint().width() - space(rb.ctx, 2)
    gui.window.resize(width, 820)
    settle()
    assert buttons == on_screen(rb)
    assert not rb.strip.next_button.isVisible()


def test_every_command_is_reachable_with_whole_buttons_and_tab_changes_reset_the_offset(
    gui,
) -> None:
    gui.window.resize(1024, 820)
    for mode in ("full", "compact"):
        gui.ctx.settings.set("ribbon.mode", mode)
        settle()
        rb = gui.window.toolbar.ribbon
        for key, page in rb._page_widgets.items():
            rb.select(key)
            settle()
            assert rb.strip.horizontalScrollBar().value() == 0
            if key in rb.hidden_tabs:
                assert rb.more_button.isChecked()
                assert rb.folder_geometry()[1] is not None
            seen = on_screen(rb)
            expected = set(page.findChildren(RibbonButton))
            more = rb.strip.next_button
            for _ in range(len(expected)):
                if not (more.isVisible() and more.isEnabled()):
                    break
                QTest.mouseClick(more, Qt.MouseButton.LeftButton)
                settle()
                seen.update(on_screen(rb))
            assert seen == expected, (mode, key, expected - seen)
            if more.isVisible():
                assert not more.isEnabled()
                assert rb.strip.previous_button.isEnabled()


def test_wheel_and_keyboard_move_by_whole_columns_and_keep_focus_visible(gui) -> None:
    gui.window.resize(1024, 820)
    gui.ctx.settings.set("ribbon.mode", "compact")
    rb = gui.window.toolbar.ribbon
    rb.select("view")
    gui.window.activateWindow()
    settle()
    first, *_, last = rb._page_widgets["view"].findChildren(RibbonButton)
    assert first in on_screen(rb) and last not in on_screen(rb)
    last.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    assert last.hasFocus() and last in on_screen(rb)
    viewport = rb.strip.viewport()
    point = viewport.rect().center()
    wheel = QWheelEvent(
        point,
        viewport.mapToGlobal(point),
        QPoint(),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(viewport, wheel)
    settle()
    assert last not in on_screen(rb)
    assert QApplication.focusWidget() in on_screen(rb)
    forward = rb.strip.next_button
    forward.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(forward, Qt.Key.Key_Return)
    settle()
    assert last in on_screen(rb) and rb.strip.previous_button.hasFocus()
    first.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    assert first.hasFocus() and first in on_screen(rb)
