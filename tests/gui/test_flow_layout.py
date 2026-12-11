"""放不下就換行的按鈕排版（FlowLayout）：寬度夠時排一行，不夠時往下折，最小寬度只到最寬的一顆。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from qcs.gui.widgets.flow_layout import FlowLayout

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
