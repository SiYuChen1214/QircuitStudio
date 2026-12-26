"""功能區橫向邊界：固定一條、不能左右動；放不下的收進「其他」，不裁掉半顆按鈕、不弄丟命令。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolButton

from qcs.app.commands import Command
from qcs.gui.metrics import space
from qcs.gui.widgets.ribbon import RibbonButton


def settle() -> None:
    for _ in range(4):
        QApplication.processEvents()


def page_buttons(page) -> set[RibbonButton]:
    return set(page.findChildren(RibbonButton)) - {page.more_button}


def on_screen(rb) -> set[RibbonButton]:
    """看得到的命令按鈕（不含「其他」），順便確認每一顆都完整。"""
    strip = rb.strip
    page = rb._page_widgets[rb.current]
    visible = {b for b in page.findChildren(RibbonButton) if b.isVisible()}
    assert visible
    for button in visible:
        left = button.mapTo(strip, QPoint()).x()
        right = left + button.width()
        assert space(rb.ctx, 3) <= left < right <= strip.width() - space(rb.ctx, 3), (
            rb.current, button.text(), left, right, strip.width(),
        )  # fmt: skip
        assert button.width() >= button.sizeHint().width(), button.text()
    assert strip.horizontalScrollBar().maximum() == 0
    return visible - {page.more_button}


def menu_ids(rb, menu) -> set[str]:
    names = {id(action): cid for cid, action in rb._actions.items()}
    found = set()
    for action in menu.actions():
        if action.menu() is not None:
            assert action.text()
            found |= menu_ids(rb, action.menu())
        elif not action.isSeparator():
            found.add(names[id(action)])
    return found


def ids_of(rb, buttons) -> set[str]:
    found = set()
    for button in buttons:
        if button.menu() is not None:
            found |= menu_ids(rb, button.menu())
        else:
            found.add(button.property("commandId"))
    return found


def test_quirk_exporter_uses_spare_group_padding_before_it_folds(gui) -> None:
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
    buttons = page_buttons(page)
    assert any(b.property("commandId") == "export.format.quirk-json" for b in buttons)
    # 不依賴平台字型：用目前字型的自然寬度製造只差一小段就放得下的情況。
    width = gui.window.width() - rb.strip.width() + page.sizeHint().width() - space(rb.ctx, 2)
    gui.window.resize(width, 820)
    settle()
    assert buttons == on_screen(rb)
    assert not page.more_button.isVisible()


@pytest.mark.parametrize("mode", ["full", "compact"])
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_every_command_is_on_the_strip_or_in_the_overflow_menu(gui, mode, language) -> None:
    gui.ctx.settings.set("ui.language", language)
    gui.ctx.settings.set("ribbon.mode", mode)
    folded_somewhere = False
    for width in (1024, 1280, 1700, 1024):  # 縮小、放大、再縮小：收起來的要能回來
        gui.window.resize(width, 720)
        settle()
        rb = gui.window.toolbar.ribbon
        for key, page in rb._page_widgets.items():
            rb.select(key)
            settle()
            shown = on_screen(rb)
            everything = page_buttons(page)
            assert shown | set(page.folded) == everything and not shown & set(page.folded)
            assert page.more_button.isVisible() == bool(page.folded)
            assert menu_ids(rb, page.more_button.menu()) == ids_of(rb, page.folded)
            folded_somewhere |= bool(page.folded)
            if page.folded:  # 收起來的一定排在看得到的後面
                order = [b for g in page.groups for b in page.buttons(g)]
                assert [b in shown for b in order] == sorted(b in shown for b in order)[::-1]
    assert folded_somewhere


def test_a_group_wider_than_the_window_folds_button_by_button(gui) -> None:
    """只剩一組仍放不下時，收那一組後面的按鈕，不能裁掉或整條空白。"""
    gui.ctx.settings.set("ribbon.mode", "compact")
    gui.window.resize(1024, 720)
    rb = gui.window.toolbar.ribbon
    rb.select("view")
    settle()
    page = rb._page_widgets["view"]
    first = page.buttons(page.groups[0])
    page.fit(page.groups[0].sizeHint().width(), 2, 6)
    left = [b for b in first if not b.isHidden()]
    assert 0 < len(left) < len(first) and left == first[: len(left)]
    assert set(page.folded) == page_buttons(page) - set(left)
    page.fit(10_000, 2, 6)
    assert not page.folded and page.more_group.isHidden()
    assert not any(b.isHidden() for b in page_buttons(page))


def test_compact_mode_leaves_no_room_for_another_button(gui) -> None:
    """精簡模式逐顆收：剩下的空位不夠再放下一顆，不會整組收掉而空出半條。"""
    gui.ctx.settings.set("ribbon.mode", "compact")
    gui.window.resize(1024, 720)
    rb = gui.window.toolbar.ribbon
    rb.select("view")
    settle()
    page = rb._page_widgets["view"]
    assert page.folded
    right = page.more_button.mapTo(rb.strip, QPoint()).x() + page.more_button.width()
    margin = 8 * space(rb.ctx, 1.5) + space(rb.ctx, 3)
    assert rb.strip.width() - right < page.folded[0].sizeHint().width() + margin


def test_the_strip_does_not_move_with_the_wheel_or_arrow_keys(gui) -> None:
    gui.ctx.settings.set("ribbon.mode", "compact")
    gui.window.resize(1024, 820)
    rb = gui.window.toolbar.ribbon
    rb.select("view")
    settle()
    assert not rb.strip.findChildren(QToolButton, "RibbonIconButton")  # 沒有左右箭頭
    page = rb._page_widgets["view"]
    first = page.buttons(page.groups[0])[0]
    before = first.mapTo(rb.strip, QPoint())
    viewport = rb.strip.viewport()
    point = viewport.rect().center()
    for delta in (QPoint(0, -120), QPoint(-120, 0)):
        wheel = QWheelEvent(
            point,
            viewport.mapToGlobal(point),
            QPoint(),
            delta,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(viewport, wheel)
    QTest.keyClick(rb.strip, Qt.Key.Key_Right)
    QTest.keyClick(rb.strip, Qt.Key.Key_PageDown)
    settle()
    assert first.mapTo(rb.strip, QPoint()) == before


def test_focus_moves_to_the_overflow_button_when_its_button_is_folded(gui) -> None:
    gui.window.resize(2600, 820)
    rb = gui.window.toolbar.ribbon
    rb.select("view")
    gui.window.activateWindow()
    settle()
    page = rb._page_widgets["view"]
    assert not page.folded
    last = page.buttons(page.groups[-1])[-1]
    last.setFocus(Qt.FocusReason.TabFocusReason)
    assert last.hasFocus()
    gui.window.resize(1024, 820)
    settle()
    assert last in page.folded and page.more_button.hasFocus()


def test_folded_commands_still_run_from_the_menu(gui) -> None:
    gui.window.resize(1024, 820)
    rb = gui.window.toolbar.ribbon
    rb.select("view")
    settle()
    page = rb._page_widgets["view"]
    action = rb._actions["ribbon.toggle_density"]
    assert action in page.more_button.menu().actions()
    before = gui.ctx.settings.get("ribbon.mode")
    action.trigger()
    settle()
    assert gui.ctx.settings.get("ribbon.mode") != before
