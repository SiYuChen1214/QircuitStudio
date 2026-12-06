"""縮放與欄位命令。"""

from __future__ import annotations

import pytest

from qcs.core.model.layout import compute_columns
from qcs.gui.canvas.view import CircuitView

pytestmark = pytest.mark.gui


def view(gui) -> CircuitView:
    return gui.window.docking.docks["circuit.canvas"].widget().findChild(CircuitView)


def ops(gui):
    return gui.ctx.document.model.operations


def test_zoom_commands_and_limits(gui) -> None:
    v = view(gui)
    assert v.zoom == 1.0
    gui.ctx.run_command("view.zoom_in")
    assert v.zoom == pytest.approx(1.2)
    for _ in range(30):
        gui.ctx.run_command("view.zoom_in")
    assert v.zoom == v.ZOOM_MAX
    for _ in range(60):
        gui.ctx.run_command("view.zoom_out")
    assert v.zoom == v.ZOOM_MIN
    gui.ctx.run_command("view.zoom_reset")
    assert v.zoom == 1.0 and v.transform().m11() == 1.0


def test_drop_still_lands_in_the_right_column_when_zoomed(gui) -> None:
    v = view(gui)
    v.set_zoom(1.5)
    v.drop_gate("h", 2, 0)
    assert compute_columns(ops(gui)) == [2]


def test_column_commands(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    gui.ctx.selection.set({ops(gui)[1].id})  # cx 在第 1 欄
    assert gui.ctx.run_command("circuit.insert_column")
    assert compute_columns(ops(gui)) == [0, 2]
    assert gui.ctx.run_command("circuit.compact_columns")
    assert compute_columns(ops(gui)) == [0, 1]
    assert gui.ctx.run_command("circuit.delete_column")
    assert [o.gate for o in ops(gui)] == ["h"]
    gui.ctx.run_command("edit.undo")
    assert [o.gate for o in ops(gui)] == ["h", "cx"]


def test_register_commands_and_canvas_labels(gui, monkeypatch) -> None:
    from PySide6.QtWidgets import QGraphicsSimpleTextItem, QInputDialog

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("data", True))
    monkeypatch.setattr(QInputDialog, "getInt", lambda *a, **k: (2, True))
    assert gui.ctx.run_command("register.add_q")
    labels = [i.text() for i in view(gui).scene_.items() if isinstance(i, QGraphicsSimpleTextItem)]
    assert {"q[0]", "q[1]", "data[0]", "data[1]"} <= set(labels)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("量子 data（2 個位元）", True))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("work", True))
    assert gui.ctx.run_command("register.rename")
    assert gui.ctx.document.model.effective_qregs()[-1][0] == "work"
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("量子 work（2 個位元）", True))
    assert gui.ctx.run_command("register.delete")
    assert gui.ctx.document.model.num_qubits == 2
