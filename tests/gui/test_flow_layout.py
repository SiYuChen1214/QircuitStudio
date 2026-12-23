"""放不下就換行的按鈕排版（FlowLayout）：寬度夠時排一行，不夠時往下折，最小寬度只到最寬的一顆。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QVBoxLayout, QWidget

from qcs.gui.widgets.flow_layout import FlowLayout, FlowRow

pytestmark = pytest.mark.gui


def row_of(qtbot, *labels: str) -> tuple[QWidget, FlowLayout, list[QPushButton]]:
    host = QWidget()
    layout = FlowLayout(host, spacing=8)
    buttons = [QPushButton(text) for text in labels]
    for button in buttons:
        button.setFixedWidth(100)
        layout.addWidget(button)
    qtbot.addWidget(host)
    host.show()
    return host, layout, buttons


def test_buttons_share_one_line_when_there_is_room(qtbot) -> None:
    host, layout, buttons = row_of(qtbot, "A", "B", "C")
    host.resize(400, layout.heightForWidth(400))
    QApplication.processEvents()
    assert len({b.y() for b in buttons}) == 1
    assert [b.x() for b in buttons] == [0, 108, 216]


def test_buttons_wrap_when_the_row_is_too_narrow(qtbot) -> None:
    host, layout, buttons = row_of(qtbot, "A", "B", "C")
    one_line = layout.heightForWidth(400)
    assert layout.heightForWidth(220) > one_line  # 兩行比一行高
    host.resize(220, layout.heightForWidth(220))
    QApplication.processEvents()
    assert buttons[0].y() == buttons[1].y() < buttons[2].y()
    assert buttons[2].x() == 0


def test_minimum_width_is_the_widest_button_not_the_whole_row(qtbot) -> None:
    _host, layout, _buttons = row_of(qtbot, "A", "B", "C")
    assert layout.minimumSize().width() == 100
    assert layout.sizeHint().width() == 3 * 100 + 2 * 8


def test_hidden_buttons_take_no_space(qtbot) -> None:
    host, layout, buttons = row_of(qtbot, "A", "B", "C")
    buttons[1].hide()
    host.resize(400, layout.heightForWidth(400))
    QApplication.processEvents()
    assert buttons[2].x() == 108


def test_a_right_aligned_button_keeps_to_the_right_until_it_wraps(qtbot) -> None:
    host, layout, buttons = row_of(qtbot, "A", "B")
    layout.setAlignment(buttons[1], Qt.AlignmentFlag.AlignRight)
    host.resize(400, layout.heightForWidth(400))
    QApplication.processEvents()
    assert [b.x() for b in buttons] == [0, 300]
    assert buttons[0].y() == buttons[1].y()
    host.resize(150, layout.heightForWidth(150))
    QApplication.processEvents()
    assert [b.x() for b in buttons] == [0, 0]
    assert buttons[1].y() > buttons[0].y()


def test_items_of_different_heights_share_a_centre_line(qtbot) -> None:
    host, layout, buttons = row_of(qtbot, "A", "B")
    for button, height in zip(buttons, (20, 41), strict=True):
        button.setFixedHeight(height)
    host.resize(400, layout.heightForWidth(400))
    QApplication.processEvents()
    assert layout.heightForWidth(400) == 41
    assert [b.y() for b in buttons] == [10, 0]


def test_an_expanding_item_fills_the_rest_of_its_line(qtbot) -> None:
    host, layout, buttons = row_of(qtbot, "A", "B")
    field = QLineEdit()
    field.setMinimumWidth(80)
    layout.addWidget(field)
    host.resize(500, layout.heightForWidth(500))
    QApplication.processEvents()
    assert field.y() < buttons[0].geometry().bottom()
    assert (field.x(), field.width()) == (216, 500 - 216)
    # 換到下一行就用整行的寬度
    host.resize(250, layout.heightForWidth(250))
    QApplication.processEvents()
    assert field.y() > buttons[0].geometry().bottom()
    assert (field.x(), field.width()) == (0, 250)


def test_an_expanding_item_moves_down_only_when_its_minimum_does_not_fit(qtbot) -> None:
    """輸入框的建議寬度比最小寬度大很多。放得下最小寬度就留在同一行，不要白白多佔一行。"""
    host, layout, buttons = row_of(qtbot, "A", "B")
    field = QLineEdit()
    field.setMinimumWidth(80)
    layout.addWidget(field)
    host.resize(296, layout.heightForWidth(296))
    QApplication.processEvents()
    assert (field.x(), field.width()) == (216, 80)
    assert field.geometry().center().y() == pytest.approx(buttons[0].geometry().center().y(), abs=1)


def test_expanding_items_on_one_line_share_the_rest(qtbot) -> None:
    host, layout, _buttons = row_of(qtbot, "A")
    first, second = QLineEdit(), QLineEdit()
    for field in (first, second):
        field.setMinimumWidth(50)
        layout.addWidget(field)
    host.resize(400, layout.heightForWidth(400))
    QApplication.processEvents()
    assert first.x() == 108 and second.geometry().right() == 399
    assert abs(first.width() - second.width()) <= 1
    assert second.x() - first.geometry().right() - 1 == 8


def test_a_flow_row_tells_its_panel_a_plain_height(qtbot) -> None:
    """外層若知道高度跟寬度有關，捲動區會改用建議高度，整個面板比需要的高很多。"""
    panel = QWidget()
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    row = FlowRow(spacing=8)
    blocks = [QWidget() for _ in range(3)]
    for block in blocks:
        block.setFixedSize(100, 30)
        row.addWidget(block)
    layout.addWidget(row)
    layout.addStretch(1)
    qtbot.addWidget(panel)
    panel.resize(400, 200)
    panel.show()
    assert not layout.hasHeightForWidth()
    assert row.height() == 30
    panel.resize(220, 200)
    qtbot.waitUntil(lambda: row.height() == 68)
    blocks[2].hide()  # 內容變少也要跟著縮回一行
    qtbot.waitUntil(lambda: row.height() == 30)
