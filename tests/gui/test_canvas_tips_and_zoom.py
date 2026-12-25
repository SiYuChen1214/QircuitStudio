"""畫布的提示文字與滾輪縮放。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDropEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QToolTip

from qcs.app.edits import AddOperation, SetCondition
from qcs.core.messages import lmsg
from qcs.gui.canvas.scene import column_x, wire_y
from qcs.gui.canvas.view import MIME_GATE

pytestmark = pytest.mark.gui


def _tip(gui) -> list[str]:
    op = gui.ctx.document.model.operations[-1]
    return gui.ctx.services["canvas_view"].tooltip_for(op.id).splitlines()


def test_the_tip_names_wires_like_the_canvas_does(gui) -> None:
    """提示裡的位元和畫布左邊的標籤是同一個寫法；以前控制位元會寫成「qq0」。"""
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    assert "控制：q[0]" in _tip(gui)
    assert "目標：q[1]" in _tip(gui)
    gui.ctx.document.execute(AddOperation("h", (1,)))
    assert "位元：q[1]" in _tip(gui)


def test_the_tip_uses_the_names_of_custom_registers(gui) -> None:
    model = gui.ctx.document.model
    model.qregs = (("data", 1), ("anc", model.num_qubits - 1))
    model.cregs = (("syn", 2),)
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    assert "控制：data[0]" in _tip(gui)
    assert "目標：anc[0]" in _tip(gui)
    gui.ctx.document.execute(AddOperation("measure", (1,), clbits=(1,)))
    assert "寫入古典位元：syn[1]" in _tip(gui)
    gui.ctx.document.execute(AddOperation("x", (0,)))
    gui.ctx.document.execute(SetCondition(model.operations[-1].id, (1, 1)))
    assert "條件：syn[1] ＝ 1 才執行" in _tip(gui)


def _ctrl_wheel(view, dx: int, dy: int, pos: QPointF | None = None) -> None:
    pos = pos or QPointF(view.viewport().rect().center())
    event = QWheelEvent(
        pos,
        QPointF(view.viewport().mapToGlobal(pos.toPoint())),
        QPoint(),
        QPoint(dx, dy),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(view.viewport(), event)


def test_ctrl_wheel_zooms_by_how_far_the_wheel_turned(gui) -> None:
    """滑鼠一格（120）放大 1.2 倍。觸控板雙指縮放會把一格拆成很多小事件，加起來要一樣多，
    不能每個小事件都跳一整格；只有水平方向的捲動不算縮放。"""
    view = gui.ctx.services["canvas_view"]
    _ctrl_wheel(view, 0, 120)
    assert view.zoom == pytest.approx(1.2)
    _ctrl_wheel(view, 0, -120)
    assert view.zoom == pytest.approx(1.0)
    for _ in range(8):
        _ctrl_wheel(view, 0, 15)
    assert view.zoom == pytest.approx(1.2)
    _ctrl_wheel(view, 120, 0)
    assert view.zoom == pytest.approx(1.2)


def _long_circuit(gui, qapp):
    """一條夠長、左右都能捲的電路。"""
    gui.window.show()
    for _ in range(40):
        gui.ctx.document.execute(AddOperation("h", (0,)))
    qapp.processEvents()
    view = gui.ctx.services["canvas_view"]
    bar = view.horizontalScrollBar()
    bar.setValue(bar.maximum() // 2)
    assert bar.value() > 0
    return view


@pytest.mark.parametrize("how", ["command", "wheel"])
def test_zooming_a_small_circuit_keeps_its_wire_names_in_view(gui, qapp, how) -> None:
    """以前以畫面正中央為準放大，靠左上的小電路放大兩格，位元名稱和第一個閘就跑出畫面。"""
    gui.window.show()
    gui.ctx.run_command("template.load.bell.phi_plus")
    qapp.processEvents()
    view = gui.ctx.services["canvas_view"]
    for _ in range(4):
        if how == "command":
            gui.ctx.run_command("view.zoom_in")
        else:
            _ctrl_wheel(view, 0, 120, QPointF(1, 1))
        assert view.horizontalScrollBar().value() == view.verticalScrollBar().value() == 0


def test_zoom_commands_keep_the_middle_of_a_scrolled_circuit(gui, qapp) -> None:
    view = _long_circuit(gui, qapp)
    middle = QPointF(view.viewport().rect().center())
    before = view.mapToScene(middle.toPoint()).x()
    for command in ("view.zoom_in", "view.zoom_in", "view.zoom_out"):
        gui.ctx.run_command(command)
        assert view.mapToScene(middle.toPoint()).x() == pytest.approx(before, abs=1.5)


def test_the_wheel_zooms_around_the_pointer(gui, qapp) -> None:
    """滑鼠指著的閘放大之後還在滑鼠底下。"""
    view = _long_circuit(gui, qapp)
    at = QPointF(view.viewport().width() * 0.2, 60)
    before = view.mapToScene(at.toPoint()).x()
    for turn in (120, 120, -120, 40):
        _ctrl_wheel(view, 0, turn, at)
        assert view.mapToScene(at.toPoint()).x() == pytest.approx(before, abs=1.5)


def test_a_refused_drop_explains_itself_once(gui, monkeypatch) -> None:
    """拖曳時已經是紅框，放開後游標旁也有說明；不必再跳一個要按掉的錯誤視窗。"""
    shown: list[str] = []
    errors: list = []
    monkeypatch.setattr(QToolTip, "showText", lambda _pos, text, *_rest: shown.append(text))
    gui.ctx.error_occurred.connect(errors.append)
    view = gui.ctx.services["canvas_view"]
    mime = QMimeData()
    mime.setData(MIME_GATE, b"ccx")  # 三個位元的閘，電路只有兩個位元
    event = QDropEvent(
        QPointF(view.mapFromScene(column_x(0), wire_y(0))),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.dropEvent(event)
    assert shown == [lmsg("gui.canvas.view.01")] and errors == []
    assert gui.ctx.document.model.operations == []
