"""功能區圖示不重複：每個命令一個自己的圖示。

為什麼：標籤太長的按鈕只剩圖示（懸停才有說明），如果「對調控制與目標位元」「逐步檢視同步」「切換工作區」
都用同一個 ⇄，使用者只能靠猜。評語指出圖示太抽象、被不同命令共用（17 種圖示各被 2～3 個命令共用）。
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor

from qcs.gui.ribbon_layout import RIBBON_TABS, MenuItem
from qcs.gui.widgets import ribbon_icons as icons


def commands_by_glyph() -> dict[str, list[str]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for command_id, glyph in icons._BY_COMMAND.items():
        groups[glyph].append(command_id)
    return groups


def test_no_two_commands_share_an_icon(qapp) -> None:
    shared = {g: ids for g, ids in commands_by_glyph().items() if len(ids) > 1}
    assert not shared, shared


def test_every_icon_in_the_table_exists(qapp) -> None:
    missing = sorted({g for g in icons._BY_COMMAND.values() if g not in icons.GLYPHS})
    assert not missing, missing


def test_no_command_falls_back_to_the_generic_square(qapp) -> None:
    """通用方塊（dot）是「沒有專屬圖示」的記號；對照表裡的命令都該有自己的。"""
    assert "dot" not in icons._BY_COMMAND.values()


def _png_hash(glyph: str) -> str:
    pixmap = icons._render(glyph, QColor("#000000"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buffer, "PNG")
    return hashlib.sha1(bytes(buffer.data())).hexdigest()


def test_different_icon_names_never_draw_the_same_picture(qapp) -> None:
    """名字不同、畫出來一模一樣（複製貼上的圖示）也算重複。"""
    seen: dict[str, str] = {}
    twins: list[tuple[str, str]] = []
    for name in icons.GLYPHS:
        digest = _png_hash(name)
        if digest in seen:
            twins.append((seen[digest], name))
        seen[digest] = name
    assert not twins, twins


def test_dropdown_buttons_do_not_reuse_a_command_icon(qapp) -> None:
    """下拉按鈕（匯出、Bell 態、顯示面板…）自己也有圖示；不能和某個命令的圖示撞在一起。"""
    used = set(icons._BY_COMMAND.values())
    clashes = {
        item.label_key: item.glyph
        for tab in RIBBON_TABS
        for group in tab.groups
        for item in group.items
        if isinstance(item, MenuItem) and item.glyph in used
    }
    assert not clashes, clashes


def test_every_icon_actually_draws_something(qapp) -> None:
    for name in icons.GLYPHS:
        image = icons._render(name, QColor("#000000")).toImage()
        opaque = sum(
            1
            for x in range(0, image.width(), 2)
            for y in range(0, image.height(), 2)
            if image.pixelColor(x, y).alpha() > 0
        )
        assert opaque > 10, f"{name} 畫出來是空的"


def test_an_icon_is_drawn_once_per_colour(qapp) -> None:
    """功能區一次要兩百多個圖示，換模式、換主題都重建；同圖示同顏色共用一張，不重畫。"""
    first = icons._render("bell", QColor("#123456"))
    assert icons._render("bell", QColor("#123456")).cacheKey() == first.cacheKey()
    assert icons._render("bell", QColor("#654321")).cacheKey() != first.cacheKey()
