"""畫布的最小高度：放得下每一條量子線（實測：面板互相擠壓時，Bell 電路的第二條線被裁掉）。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddQubit

pytestmark = pytest.mark.gui


def canvas(gui):
    return gui.ctx.services["canvas_view"]


def test_minimum_height_follows_the_number_of_qubits(gui) -> None:
    view = canvas(gui)
    two = view.minimumHeight()
    assert two >= int(view.scene_.sceneRect().height())  # 兩條線放得下
    gui.ctx.document.execute(AddQubit())
    gui.ctx.document.execute(AddQubit())
    assert view.minimumHeight() > two  # 四條線需要更高


def test_a_very_tall_circuit_is_capped_and_scrolls_instead(gui) -> None:
    for _ in range(15):
        gui.ctx.document.execute(AddQubit())
    view = canvas(gui)
    assert view.minimumHeight() == view.MAX_MINIMUM_HEIGHT
    assert view.scene_.sceneRect().height() > view.MAX_MINIMUM_HEIGHT


def test_the_canvas_keeps_room_for_every_wire_even_in_a_short_window(gui, qtbot) -> None:
    gui.window.show()
    gui.window.resize(1100, 300)  # 很矮：其他面板想把畫布擠扁
    QApplication.processEvents()
    QApplication.processEvents()
    view = canvas(gui)
    need = int(view.scene_.sceneRect().height())
    assert view.viewport().height() >= need - 2  # 兩條線都完整露出
    # 拖分隔線的上限：試著把畫布所在的分隔區壓到最小，畫布仍有最小高度
    assert view.minimumHeight() >= need
