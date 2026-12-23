"""命令面板的清單：只建看得到的列，捲動、搜尋、選取都要跟得上。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

pytestmark = pytest.mark.gui


@pytest.fixture
def palette(gui):
    gui.ctx.run_command("view.command_palette")
    QApplication.processEvents()
    return gui.window._palette


def titles(palette) -> list[QLabel]:
    return palette.list.findChildren(QLabel, "PaletteTitle")


def test_opening_builds_only_the_rows_in_view(palette) -> None:
    """兩百多個命令各建三個元件，按下 Ctrl+P 要等 0.3 秒以上才出現；打字時每按一個鍵再等一次。"""
    assert len(palette.visible_command_ids()) > 100
    assert 5 <= len(titles(palette)) <= 30


def test_every_row_in_view_shows_its_command(gui, palette) -> None:
    view = palette.list
    bar = view.verticalScrollBar()
    for position in (0, bar.maximum() // 2, bar.maximum()):
        bar.setValue(position)
        QApplication.processEvents()
        shown = [
            view.item(row)
            for row in range(view.count())
            if view.visualItemRect(view.item(row)).intersects(view.viewport().rect())
        ]
        assert shown
        for item in shown:
            title = view.itemWidget(item).findChild(QLabel, "PaletteTitle")
            command = gui.ctx.commands.get(item.data(Qt.ItemDataRole.UserRole))
            assert title.text() == gui.ctx.command_title(command)


def test_only_the_current_row_is_marked_as_selected(palette, qtbot) -> None:
    view = palette.list

    def marked() -> list[int]:
        return [
            row
            for row in range(view.count())
            if (widget := view.itemWidget(view.item(row))) is not None
            and any(label.property("qcsSelected") for label in widget.findChildren(QLabel))
        ]

    assert marked() == [0]
    for _ in range(25):  # 一路按到畫面外，清單會自己往下捲
        qtbot.keyClick(palette.input, Qt.Key.Key_Down)
    assert view.currentRow() == 25 and marked() == [25]
    palette.input.setText("dark")
    assert view.currentRow() == 0 and marked() == [0]


def test_no_match_shows_one_message_and_survives_resizing(gui, palette, qtbot) -> None:
    palette.input.setText("zzzzqqqq")
    palette.resize(palette.width(), palette.height() + 80)
    QApplication.processEvents()
    assert palette.list.count() == 1
    assert palette.list.item(0).text() == gui.ctx.tr("palette.empty")
    qtbot.keyClick(palette.input, Qt.Key.Key_Return)  # 沒有命令可執行：面板留著
    assert palette.isVisible()
    palette.input.setText("")
    assert len(titles(palette)) >= 5


def test_a_taller_palette_fills_the_extra_rows(palette) -> None:
    before = len(titles(palette))
    palette.resize(palette.width(), palette.height() + 200)
    QApplication.processEvents()
    assert len(titles(palette)) > before
