"""功能區橫向邊界：不能裁掉半顆按鈕、壓成省略號，或捲到找不到焦點。"""

from __future__ import annotations

from itertools import pairwise

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from qcs.app.commands import Command
from qcs.gui import motion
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


def _crowded(gui, qtbot, mode: str):
    """功能區放不下、要翻頁的情況。回傳（功能區, 第一顆按鈕在翻頁區裡的水平位置）。"""
    gui.window.resize(1024, 820)
    gui.ctx.settings.set("ribbon.mode", "compact")
    gui.ctx.settings.set("appearance.motion", mode)  # 會重建功能區：之後才能取
    qtbot.waitUntil(lambda: not motion._transition_active(gui.window), timeout=4000)
    settle()
    rb = gui.window.toolbar.ribbon
    rb.select("view")
    settle()
    assert rb.strip.next_button.isEnabled()
    first = rb._page_widgets["view"].findChildren(RibbonButton)[0]
    return rb, lambda: first.mapTo(rb.strip, QPoint()).x()


def _slide_frames(strip, at) -> list[int]:
    """把翻頁的滑動一格一格走完（每格 1/60 秒），回傳每一格的位置。"""
    seen = []
    while strip._ticker.running:
        if not strip._tick(1 / 60):
            strip._ticker.stop()
        seen.append(at())
        assert len(seen) < 120, "停不下來"
    return seen


def test_turning_the_ribbon_page_slides_to_the_same_place(gui, qtbot) -> None:
    """按箭頭、滾輪、方向鍵都是滑過去（約 0.2 秒），看得出是往哪邊翻；停的位置和直接換一樣。"""
    rb, at = _crowded(gui, qtbot, "off")
    start = at()
    rb.strip.next_button.click()
    end = at()
    assert end < start - 100

    rb, at = _crowded(gui, qtbot, "on")
    strip = rb.strip
    assert at() == start
    strip.next_button.click()
    assert at() == start  # 剛按下去：還沒動
    seen = _slide_frames(strip, at)
    assert seen[-1] == end and all(a >= b for a, b in pairwise(seen))
    assert max(a - b for a, b in pairwise([start, *seen])) < 0.25 * (start - end)  # 沒有一格跳很遠
    assert start - seen[11] > 0.95 * (start - end)  # 12 格＝0.2 秒
    on_screen(rb)  # 停下來時沒有半顆按鈕


def test_turning_back_mid_slide_carries_on_from_there(gui, qtbot) -> None:
    rb, at = _crowded(gui, qtbot, "on")
    strip = rb.strip
    start = at()
    strip.next_button.click()
    for _ in range(5):
        strip._tick(1 / 60)
    middle = at()
    assert middle < start
    strip.previous_button.click()
    assert at() == middle  # 換方向的那一刻不能跳
    assert _slide_frames(strip, at)[-1] == start


def test_other_tabs_and_resizes_do_not_slide(gui, qtbot) -> None:
    """只有翻頁才滑：換分頁、改視窗大小要立刻到位。"""
    rb, _at = _crowded(gui, qtbot, "on")
    strip = rb.strip
    strip.next_button.click()
    assert strip._ticker.running
    rb.select("home")
    settle()
    assert not strip._ticker.running and strip.horizontalScrollBar().value() == 0
    rb.select("view")
    settle()
    strip.next_button.click()
    assert strip._ticker.running
    before = strip.width()
    gui.window.resize(gui.window.width() + 40, 820)
    settle()
    assert strip.width() > before and strip.next_button.isVisible()  # 變寬了，但還是要翻頁
    assert not strip._ticker.running
    on_screen(rb)
