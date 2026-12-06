"""表格整列選取的圓角高亮：整列連成一條兩端圓的長條，只有最左與最右的角是圓的。"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
)

from qcs.gui.widgets.rounded_rows import RoundedRowDelegate

pytestmark = pytest.mark.gui


class OwnDelegate(QStyledItemDelegate):
    pass


def make_table(rows: int = 4, columns: int = 4, *, select_rows: bool = True) -> QTableWidget:
    table = QTableWidget(rows, columns)
    if select_rows:
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    for r in range(rows):
        for c in range(columns):
            table.setItem(r, c, QTableWidgetItem("0"))
    table.verticalHeader().setVisible(False)
    table.resize(520, 260)
    return table


def pixel(table: QTableWidget, x: int, y: int) -> QColor:
    return QColor(table.viewport().grab().toImage().pixel(x, y))


def test_row_selection_tables_get_the_rounded_delegate_and_transparent_qss_selection(gui) -> None:
    table = make_table()
    table.show()
    QApplication.processEvents()
    assert isinstance(table.itemDelegate(), RoundedRowDelegate)
    assert table.property("qcsRoundedRows") is True
    assert "selection-background-color: transparent" in gui.theme.stylesheet
    table.close()


def test_tables_that_are_not_row_selection_or_have_their_own_delegate_are_left_alone(gui) -> None:
    cells = make_table(select_rows=False)
    cells.show()
    custom = make_table()
    mine = OwnDelegate()  # 自訂的繪製器（一定是子類別）：不去動它
    custom.setItemDelegate(mine)
    custom.show()
    QApplication.processEvents()
    assert not isinstance(cells.itemDelegate(), RoundedRowDelegate)
    assert custom.itemDelegate() is mine
    cells.close()
    custom.close()


def test_selected_row_is_rounded_only_at_its_two_ends(gui) -> None:
    gui.ctx.settings.set("appearance.theme", "studio-light")  # 圓角 11、強調色 #0066cc
    table = make_table()
    table.show()
    table.selectRow(1)
    QApplication.processEvents()
    top = table.rowViewportPosition(1)
    height = table.rowHeight(1)
    accent = QColor(gui.theme.tokens["color.accent"])
    right = table.viewport().width() - 1
    # 中間的格子：頂邊中間是強調色
    mid_x = table.columnViewportPosition(1) + table.columnWidth(1) // 2
    assert pixel(table, mid_x, top + 4).rgb() == accent.rgb()
    # 整列最左、最右的上角是圓的：角落那一點不是強調色
    assert pixel(table, 0, top).rgb() != accent.rgb()
    assert pixel(table, right, top).rgb() != accent.rgb()
    # 但同一個位置再往內一點就是強調色（確認真的有畫，不是整列都沒畫）
    assert pixel(table, 14, top + height // 2).rgb() == accent.rgb()
    # 格子之間的接縫不能有缺口：第一、二欄交界處的上緣是強調色
    seam = table.columnViewportPosition(1)
    assert pixel(table, seam + 1, top + 4).rgb() == accent.rgb()
    assert pixel(table, seam - 3, top + 4).rgb() == accent.rgb()
    table.close()


def test_corner_radius_follows_the_theme(gui) -> None:
    table = make_table()
    table.show()
    table.selectRow(1)
    gui.ctx.settings.set("appearance.theme", "studio-light")
    QApplication.processEvents()
    delegate = table.itemDelegate()
    assert delegate._style.radius == gui.theme.tokens["radius.md"] == 11
    gui.ctx.settings.set("appearance.theme", "emerald-light")
    QApplication.processEvents()
    assert delegate._style.radius == gui.theme.tokens["radius.md"] == 2
    assert delegate._style.fill == gui.theme.tokens["color.accent"]
    table.close()


def test_qt_grid_is_off_and_only_horizontal_hairlines_between_unselected_rows(gui) -> None:
    """Qt 的格線關掉（直線會穿過選取的長條、橫線會在長條上下凸出來）：改由繪製器畫橫的細線。"""
    gui.ctx.settings.set("appearance.theme", "studio-light")
    table = make_table()
    table.show()
    table.selectRow(2)
    QApplication.processEvents()
    assert table.showGrid() is False
    line = QColor(gui.theme.tokens["color.border"])
    mid_x = table.columnViewportPosition(1) + table.columnWidth(1) // 2

    def bottom_of(row: int) -> int:
        return table.rowViewportPosition(row) + table.rowHeight(row) - 1

    assert pixel(table, mid_x, bottom_of(0)).rgb() == line.rgb()  # 第 0 列下面有線
    # 選取列（第 2 列）的上下緣不畫線；它上面那列（第 1 列）的下緣、選取列本身的下緣都沒有線
    assert pixel(table, mid_x, bottom_of(1)).rgb() != line.rgb()
    assert pixel(table, mid_x, bottom_of(2)).rgb() != line.rgb()
    # 直的線：兩欄之間的接縫在未選取的列也沒有線
    seam = table.columnViewportPosition(1)
    assert pixel(table, seam, table.rowViewportPosition(0) + 10).rgb() != line.rgb()
    table.close()
