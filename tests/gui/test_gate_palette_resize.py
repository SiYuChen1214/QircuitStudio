"""拉動分隔線改變閘清單的寬度時，同一列的方塊要一起等比例變寬（不是只有某一個在動）。

用獨立的面板測（不放進停靠系統）：停靠視窗會自己決定寬度，resize 沒有效果，量不到差別。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from qcs.gui.panels.gate_palette import COLUMNS, GatePalette

pytestmark = pytest.mark.gui


@pytest.fixture
def palette(gui, qtbot):
    widget = GatePalette(gui.ctx)
    qtbot.addWidget(widget)
    widget.show()
    return widget


def widths_by_row(palette) -> dict[int, list[int]]:
    rows: dict[int, list[int]] = {}
    for tile in palette.tiles:
        if tile.isVisible():
            rows.setdefault(tile.geometry().top(), []).append(tile.width())
    return rows


@pytest.mark.parametrize("width", [260, 340, 480, 640])
def test_tiles_have_the_same_width_in_every_row_at_every_panel_width(palette, width) -> None:
    palette.resize(width, 700)
    QApplication.processEvents()
    rows = widths_by_row(palette)
    assert any(len(w) == COLUMNS for w in rows.values()), "沒有找到完整的一列方塊"
    all_widths = [w for row in rows.values() for w in row]
    assert max(all_widths) - min(all_widths) <= 1, sorted(set(all_widths))  # 最多差 1 像素的進位
    assert min(all_widths) >= 44  # 沒有縮到小於最小寬度


def test_widening_the_panel_widens_every_tile_together(palette) -> None:
    palette.resize(300, 700)
    QApplication.processEvents()
    narrow = widths_by_row(palette)
    palette.resize(600, 700)
    QApplication.processEvents()
    wide = widths_by_row(palette)
    for (_top_a, row_a), (_top_b, row_b) in zip(
        sorted(narrow.items()), sorted(wide.items()), strict=True
    ):
        gains = {b - a for a, b in zip(row_a, row_b, strict=True)}
        assert max(gains) - min(gains) <= 1, (row_a, row_b)  # 一列的每個方塊增加的寬度一樣
        assert min(gains) > 30, (row_a, row_b)  # 真的有一起變寬


def test_all_columns_stretch_equally(palette) -> None:
    assert {palette.grid.columnStretch(c) for c in range(COLUMNS)} == {1}
