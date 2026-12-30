"""功能區按鈕的標籤：每個圖示旁邊盡量都有文字（太長的命令標題有簡短說法 ribbon.short.*）、
命令面板按鈕寫 CMD、大按鈕不能太寬。

使用者說大按鈕「還是有點太寬」、部分文字太長可以只用圖示、「開啟命令面板」改成 CMD。
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QToolButton

from qcs.gui.widgets.ribbon import (
    MAX_LABEL_UNITS,
    label_units,
    shows_icon_only,
)
from qcs.gui.widgets.ribbon_icons import glyph_for_command

MODES = ("full", "compact")
# 大按鈕的邊距（按鈕寬度減掉文字寬度，和字型無關）。離屏測試環境實測 35、真實螢幕約 17；舊的留白／字級是 45 和 27
LARGE_MAX_OVERHEAD = 40


def ribbon_in(gui, mode: str):
    gui.ctx.settings.set("ribbon.mode", mode)
    QCoreApplication.sendPostedEvents(
        None, QEvent.Type.DeferredDelete
    )  # 換模式時舊的功能區還在等著被刪
    QApplication.processEvents()
    return gui.window.toolbar.ribbon


def command_buttons(ribbon) -> list[QToolButton]:
    return [
        b
        for b in ribbon.findChildren(QToolButton, "RibbonButton")
        if b.property("commandId") in ribbon._actions
    ]


def test_label_units_count_cjk_as_two() -> None:
    assert label_units("執行模擬") == 8
    assert label_units("CMD") == 3
    assert label_units("複製 OpenQASM") == 4 + 1 + 8  # 兩個中文字＝4，空格 1，OpenQASM 8


def test_icon_only_needs_both_a_long_label_and_its_own_icon() -> None:
    assert shows_icon_only("複製 Qiskit 程式碼", has_own_icon=True)
    assert not shows_icon_only("複製 Qiskit 程式碼", has_own_icon=False)  # 只有通用方塊：必須留文字
    assert not shows_icon_only("執行模擬", has_own_icon=True)  # 4 個中文字剛好不算長
    assert not shows_icon_only("複製 Qiskit", has_own_icon=True)  # 簡短說法放得下
    assert MAX_LABEL_UNITS == 14


@pytest.mark.parametrize("mode", MODES)
def test_long_labels_show_only_the_icon_and_short_ones_keep_their_text(gui, mode) -> None:
    ribbon = ribbon_in(gui, mode)
    buttons = command_buttons(ribbon)
    assert len(buttons) > 40
    for button in buttons:
        cid = button.property("commandId")
        label = ribbon.label_for(cid, ribbon._actions[cid])
        own_icon = glyph_for_command(cid) != "dot" and ribbon._icon_for(cid) is not None
        icon_only = button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
        assert icon_only == shows_icon_only(label, has_own_icon=own_icon), (cid, label)
        if not icon_only and not own_icon:
            continue  # 沒有專屬圖示的命令一律留文字，長短都一樣
        if not icon_only:
            assert label_units(label) <= MAX_LABEL_UNITS, (cid, label)


@pytest.mark.parametrize("mode", MODES)
def test_icon_only_buttons_explain_themselves_on_hover(gui, mode) -> None:
    """只剩圖示的按鈕，滑鼠停上去要有完整標題（有快捷鍵就一起寫）。"""
    ribbon = ribbon_in(gui, mode)
    icon_only = [
        b
        for b in command_buttons(ribbon)
        if b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    ]
    for button in icon_only:
        cid = button.property("commandId")
        full = ribbon._actions[cid].text().replace("&", "")
        assert full in button.toolTip(), (cid, button.toolTip())
        shortcut = ribbon._actions[cid].shortcut().toString()
        if shortcut:
            assert shortcut in button.toolTip(), (cid, button.toolTip())


@pytest.mark.parametrize("mode", MODES)
def test_every_ribbon_button_has_a_text_label_in_chinese(gui, mode) -> None:
    ribbon = ribbon_in(gui, mode)
    icon_only = [
        b.property("commandId")
        for b in command_buttons(ribbon)
        if b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    ]
    assert not icon_only, icon_only


def test_every_ribbon_button_has_a_text_label_in_english(qapp, qtbot, paths) -> None:
    import json

    from qcs.app.settings import SETTINGS_FORMAT_VERSION
    from tests.gui.conftest import make_gui

    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": SETTINGS_FORMAT_VERSION, "values": {"ui.language": "en"}}),
        encoding="utf-8",
    )
    gui = make_gui(qapp, qtbot, paths)
    icon_only = [
        b.property("commandId")
        for b in command_buttons(gui.window.toolbar.ribbon)
        if b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    ]
    assert not icon_only, icon_only


@pytest.mark.parametrize("mode", MODES)
def test_the_command_palette_button_says_command_palette_not_cmd(gui, mode) -> None:
    ribbon = ribbon_in(gui, mode)
    (button,) = [
        b for b in command_buttons(ribbon) if b.property("commandId") == "view.command_palette"
    ]
    assert button.text() == "指令面板"
    assert button.toolTip().startswith("開啟命令面板") and "Ctrl+P" in button.toolTip()


def test_the_command_keeps_its_full_name_so_searching_for_it_still_works(gui) -> None:
    """只有按鈕上的字改成 CMD；命令本身的名稱（命令面板搜尋、選單）還是「開啟命令面板」。"""
    action = gui.window.actions.actions["view.command_palette"]
    assert "開啟命令面板" in action.text()


def test_large_buttons_with_four_cjk_characters_are_narrow(gui) -> None:
    """大按鈕「還是有點太寬」：留白縮小、字級小一級。比的是邊距（寬度減文字寬度），不是絕對寬度，
    因為字型不同寬度就不同（真實螢幕的 65 px 在離屏測試環境是 83 px）。"""
    ribbon = ribbon_in(gui, "full")
    ribbon.select("home", expand=True)
    QApplication.processEvents()
    large = [
        b
        for b in command_buttons(ribbon)
        if b.property("qcsLarge") and b.isVisibleTo(ribbon) and b.text() in ("執行模擬", "取消計算")
    ]
    assert {b.text() for b in large} == {"執行模擬", "取消計算"}
    for button in large:
        overhead = button.width() - button.fontMetrics().horizontalAdvance(button.text())
        assert overhead <= LARGE_MAX_OVERHEAD, (button.text(), button.width(), overhead)


def test_large_dropdown_buttons_draw_their_own_chevron_and_stay_one_line(gui) -> None:
    """大按鈕高度只有 LARGE_HEIGHT：標籤只能一行（「Bell 態」曾經被截掉一半）。
    下拉箭頭是按鈕自己畫的 V 形（不是文字符號），右邊留位置給它。"""
    ribbon = ribbon_in(gui, "full")
    menus = [
        b
        for b in ribbon.findChildren(QToolButton, "RibbonButton")
        if b.property("qcsLarge") and b.menu() is not None
    ]
    assert menus, "完整模式應該有大的下拉按鈕（匯出、Bell 態、顯示面板…）"
    for button in menus:
        assert "\n" not in button.text(), button.text()
        assert not any(ch in button.text() for ch in "⌄▾▼⌃"), button.text()  # 箭頭不在文字裡
        assert button.property("qcsMenu") is True


def test_large_dropdown_buttons_reserve_room_for_their_chevron(gui) -> None:
    """回歸：大按鈕的樣式把右邊留白蓋回 4 px，「Bell 態」的字壓到右邊自己畫的下拉箭頭。"""
    from qcs.gui.widgets.ribbon import RibbonButton

    ribbon = ribbon_in(gui, "full")
    menus = [
        b
        for b in ribbon.findChildren(RibbonButton)
        if b.property("qcsLarge") and b.menu() is not None
    ]
    assert menus
    for button in menus:
        text_width = button.fontMetrics().horizontalAdvance(button.text())
        # 文字寬 + 右邊給箭頭的 22 px + 左邊的內距 ＜ 按鈕的建議寬度
        assert button.sizeHint().width() >= text_width + 22 + 4, (button.text(), button.sizeHint())
