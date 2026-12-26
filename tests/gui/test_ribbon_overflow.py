"""功能區橫向邊界：不能裁掉半顆按鈕、壓成省略號，或捲到找不到焦點。"""

from __future__ import annotations

from itertools import pairwise

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QToolButton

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
    for label in rb._page_widgets[rb.current].findChildren(QLabel):  # 群組名稱也不能切一半
        width = label.sizeHint().width()
        left = label.mapTo(viewport, QPoint()).x() + (label.width() - width) // 2
        assert (
            left + width <= 0
            or left >= viewport.width()
            or (left >= 0 and left + width <= viewport.width())
        ), (rb.current, label.text())
    return visible


def turn(rb, delta: int, *, horizontal: bool = False, on=None) -> None:
    """在功能區上轉滾輪。delta 負的是往下（往右捲），一格 120。"""
    target = on or rb.strip.viewport()
    window = target.window()
    # 經由視窗送，和真的滑鼠一樣：直接送給按鈕的話，Qt 不會往上傳給功能區
    point = QPointF(target.mapTo(window, target.rect().center()))
    QTest.wheelEvent(
        window.windowHandle(), point, QPoint(delta, 0) if horizontal else QPoint(0, delta)
    )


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
    assert not rb.strip._spans


def test_the_wheel_reaches_every_command_with_whole_buttons(gui) -> None:
    gui.ctx.settings.set("appearance.motion", "off")
    crowded = 0
    for mode in ("full", "compact"):
        gui.ctx.settings.set("ribbon.mode", mode)
        for width in (1280, 1024):
            gui.window.resize(width, 720)
            settle()
            rb = gui.window.toolbar.ribbon
            strip = rb.strip
            assert not strip.findChildren(QToolButton, "RibbonIconButton")  # 沒有左右箭頭
            for key, page in rb._page_widgets.items():
                rb.select(key)
                settle()
                assert strip.horizontalScrollBar().value() == (
                    strip._inset() if strip._spans else 0
                )  # 換分頁一律從最左邊開始
                seen = on_screen(rb)
                start = set(seen)
                crowded += bool(strip._spans)
                for _ in range(strip._last):
                    before = strip._index
                    turn(rb, -120)
                    settle()
                    assert strip._index == before + 1  # 一格一欄
                    seen |= on_screen(rb)
                assert seen == set(page.findChildren(RibbonButton)), (mode, width, key)
                turn(rb, -120)  # 到底了：不再動
                assert strip._index == strip._last
                turn(rb, 120 * (strip._last + 1))
                settle()
                assert strip._index == 0 and on_screen(rb) == start
    assert crowded


def test_wheel_works_over_buttons_and_adds_up_small_touchpad_steps(gui) -> None:
    rb, _at = _crowded(gui, "off")
    strip = rb.strip
    turn(rb, -120, on=rb._page_widgets["view"].findChildren(RibbonButton)[1])
    assert strip._index == 1
    turn(rb, 120)
    for _ in range(3):
        turn(rb, -30, horizontal=True)
    assert strip._index == 0
    turn(rb, -30, horizontal=True)
    assert strip._index == 1
    page = rb._page_widgets["home"]  # 停用的按鈕上面也要能捲
    rb.select("home")
    settle()
    disabled = next(b for b in page.findChildren(RibbonButton) if not b.isEnabled())
    turn(rb, -120, on=disabled)
    assert strip._index == 1


def test_keyboard_focus_is_always_on_screen(gui) -> None:
    rb, _at = _crowded(gui, "off")
    gui.window.activateWindow()
    settle()
    first, *_, last = rb._page_widgets["view"].findChildren(RibbonButton)
    assert first in on_screen(rb) and last not in on_screen(rb)
    last.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    assert last.hasFocus() and last in on_screen(rb)
    turn(rb, 120 * 50)
    settle()
    assert last not in on_screen(rb) and QApplication.focusWidget() in on_screen(rb)
    first.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    assert first.hasFocus() and first in on_screen(rb)


def _crowded(gui, motion_mode: str):
    """功能區放不下的情況。回傳（功能區, 第一顆按鈕在功能區裡的水平位置）。"""
    gui.window.resize(1024, 820)
    gui.ctx.settings.set("ribbon.mode", "compact")
    gui.ctx.settings.set("appearance.motion", motion_mode)  # 會重建功能區：之後才能取
    for _ in range(400):
        if not motion._transition_active(gui.window):
            break
        QTest.qWait(10)
    settle()
    rb = gui.window.toolbar.ribbon
    rb.select("view")
    settle()
    assert rb.strip._last > 1
    first = rb._page_widgets["view"].findChildren(RibbonButton)[0]
    return rb, lambda: first.mapTo(rb.strip, QPoint()).x()


def _slide_frames(strip, at) -> list[int]:
    """把滑動一格一格走完（每格 1/60 秒），回傳每一格的位置。"""
    seen = []
    while strip._ticker.running:
        if not strip._tick(1 / 60):
            strip._ticker.stop()
        seen.append(at())
        assert len(seen) < 120, "停不下來"
    return seen


def test_the_wheel_slides_to_the_same_place(gui) -> None:
    rb, at = _crowded(gui, "off")
    start = at()
    turn(rb, -120)
    end = at()
    assert end < start

    rb, at = _crowded(gui, "on")
    assert at() == start
    turn(rb, -120)
    assert at() == start  # 剛轉：還沒動
    seen = _slide_frames(rb.strip, at)
    assert seen[-1] == end and all(a >= b for a, b in pairwise(seen))
    assert max(a - b for a, b in pairwise([start, *seen])) < 0.25 * (start - end)
    on_screen(rb)

    turn(rb, -120)  # 滑到一半換方向：從目前的位置接著走
    for _ in range(5):
        rb.strip._tick(1 / 60)
    middle = at()
    assert middle < end
    turn(rb, 240)
    assert at() == middle
    assert _slide_frames(rb.strip, at)[-1] == start


def test_other_tabs_and_resizes_do_not_slide(gui) -> None:
    """只有滾輪才滑：換分頁、改視窗大小要立刻到位。"""
    rb, _at = _crowded(gui, "on")
    strip = rb.strip
    turn(rb, -120)
    assert strip._ticker.running
    rb.select("home")
    settle()
    assert not strip._ticker.running and strip._index == 0
    rb.select("view")
    settle()
    turn(rb, -120)
    assert strip._ticker.running
    gui.window.resize(gui.window.width() + 40, 820)
    settle()
    assert strip._spans and not strip._ticker.running
    on_screen(rb)
