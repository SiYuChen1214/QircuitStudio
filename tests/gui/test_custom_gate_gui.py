"""自訂閘的介面：包成複合閘、矩陣閘對話框、閘清單、畫布、展開、刪除。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog

from qcs.app.edits import AddOperation, CreateCompositeGate
from qcs.gui.canvas.view import CircuitView
from qcs.gui.dialogs.matrix_gate_dialog import MatrixGateDialog
from qcs.gui.panels.gate_palette import GatePalette
from qcs.gui.widgets.ribbon import RibbonButton

pytestmark = pytest.mark.gui


def panel(gui, panel_id):
    return gui.window.docking.docks[panel_id].widget()


def ops(gui):
    return gui.ctx.document.model.operations


def tile_names(gui) -> list[str]:
    return [t.spec.id for t in panel(gui, "gates.palette").tiles]


def test_make_composite_gate_from_selection(gui, monkeypatch) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("bellpair", True))
    gui.ctx.run_command("circuit.select_all")
    assert gui.ctx.run_command("gate.make_custom")
    assert [o.gate for o in ops(gui)] == ["custom:bellpair"]
    assert "custom:bellpair" in tile_names(gui)  # 出現在閘清單
    gui.ctx.run_command("edit.undo")
    assert [o.gate for o in ops(gui)] == ["h", "cx"]
    assert "custom:bellpair" not in tile_names(gui)


def test_bad_name_reports_error_and_changes_nothing(gui, monkeypatch) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("1 bad name", True))
    gui.ctx.run_command("circuit.select_all")
    errors = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda where, exc: errors.append(str(exc)))
    gui.ctx.run_command("gate.make_custom")
    assert errors and "英文字母" in errors[0]
    assert [o.gate for o in ops(gui)] == ["h", "cx"]


def test_place_expand_and_delete_custom_gate(gui, monkeypatch) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("bellpair", True))
    gui.ctx.run_command("circuit.select_all")
    gui.ctx.run_command("gate.make_custom")
    gui.ctx.document.model.num_qubits = 3
    view = panel(gui, "circuit.canvas").findChild(CircuitView)
    view.drop_gate("custom:bellpair", 3, 1)  # 再放一個到 q1、q2
    assert ops(gui)[-1].qubits == (1, 2)
    gui.ctx.qiskit_ready = True  # 引擎載入後也不能把複合閘當成內建 Qiskit 類別查詢
    assert "bellpair" in view.tooltip_for(ops(gui)[-1].id)
    gui.ctx.selection.set({ops(gui)[-1].id})
    assert gui.ctx.run_command("gate.expand_custom")
    assert [o.gate for o in ops(gui)] == ["custom:bellpair", "h", "cx"]
    # 還有一個在用，不能刪
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("bellpair", True))
    errors = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda where, exc: errors.append(str(exc)))
    gui.ctx.run_command("gate.delete_custom")
    assert errors and "還有 1 個" in errors[0]
    gui.ctx.selection.set({ops(gui)[0].id})
    gui.ctx.run_command("gate.expand_custom")
    gui.ctx.run_command("gate.delete_custom")
    assert gui.ctx.document.model.definitions == {}
    assert "custom:bellpair" not in tile_names(gui)


def test_inspector_shows_the_custom_gate_name(gui, monkeypatch) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("bellpair", True))
    gui.ctx.run_command("circuit.select_all")
    gui.ctx.run_command("gate.make_custom")
    assert "bellpair" in panel(gui, "gate.inspector").gate_title.text()


def test_matrix_dialog_validates_live_and_creates(gui) -> None:
    dialog = MatrixGateDialog(gui.ctx, gui.window)
    dialog.name.setText("myh")
    dialog.text.setPlainText("1 1\n0 1")
    assert not dialog.check() and "不是么正" in dialog.status.text()
    dialog.text.setPlainText(
        r"\begin{pmatrix} \frac{1}{\sqrt{2}} & \frac{1}{\sqrt{2}} \\ \frac{1}{\sqrt{2}} & -\frac{1}{\sqrt{2}} \end{pmatrix}"
    )
    assert dialog.check()
    assert "0.7071" in dialog.status.text()  # 顯示讀到的數值
    dialog.name.setText("bad name")
    assert not dialog.check()
    dialog.name.setText("myh")
    assert dialog.create()
    assert "custom:myh" in tile_names(gui)
    gui.ctx.run_command("edit.undo")
    assert "custom:myh" not in tile_names(gui)


def test_palette_search_finds_custom_gates(gui, monkeypatch) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("zeta", True))
    gui.ctx.run_command("circuit.select_all")
    gui.ctx.run_command("gate.make_custom")
    palette = panel(gui, "gates.palette")
    assert isinstance(palette, GatePalette)
    palette.search.setText("zeta")
    assert [t.spec.id for t in palette.tiles if t.isVisibleTo(palette)] == ["custom:zeta"]


def test_delete_custom_gate_from_the_palette_right_click_action(gui, monkeypatch) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("xx", True))
    gui.ctx.run_command("circuit.select_all")
    gui.ctx.run_command("gate.make_custom")
    palette = panel(gui, "gates.palette")
    errors = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda where, exc: errors.append(str(exc)))
    palette.delete_custom("xx")  # 電路裡還在用：擋下並說明
    assert errors and "還有 1 個" in errors[0]
    gui.ctx.selection.set({ops(gui)[0].id})
    gui.ctx.run_command("gate.expand_custom")
    palette.delete_custom("xx")
    assert "custom:xx" not in tile_names(gui) and gui.ctx.document.model.definitions == {}


def test_custom_gate_ribbon_follows_canvas_selection(gui, qtbot, monkeypatch) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    view = panel(gui, "circuit.canvas").findChild(CircuitView)
    ribbon = gui.window.toolbar.ribbon
    ribbon._tab_buttons["insert"].click()
    buttons = {
        button.property("commandId"): button
        for button in ribbon._page_widgets["insert"].findChildren(RibbonButton)
    }
    make, expand, delete = (buttons[f"gate.{verb}_custom"] for verb in ("make", "expand", "delete"))
    assert not any(button.isEnabled() for button in (make, expand, delete))

    op = ops(gui)[0]
    target = view.scene_.op_items[op.id][0].sceneBoundingRect().center()
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(target))
    assert gui.ctx.selection.ids == {op.id}
    assert make.isEnabled() and not expand.isEnabled() and not delete.isEnabled()

    cx = ops(gui)[1]
    target = view.scene_.op_items[cx.id][0].sceneBoundingRect().center()
    qtbot.mouseClick(
        view.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        pos=view.mapFromScene(target),
    )
    assert gui.ctx.selection.ids == {op.id, cx.id}

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("belltile", True))
    qtbot.mouseClick(make, Qt.MouseButton.LeftButton)
    assert [o.gate for o in ops(gui)] == ["custom:belltile"]
    assert expand.isEnabled() and delete.isEnabled()

    qtbot.mouseClick(expand, Qt.MouseButton.LeftButton)
    assert [o.gate for o in ops(gui)] == ["h", "cx"]
    assert not expand.isEnabled() and delete.isEnabled()

    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("belltile", True))
    qtbot.mouseClick(delete, Qt.MouseButton.LeftButton)
    assert gui.ctx.document.model.definitions == {}
    assert not delete.isEnabled()


def test_status_bar_shows_the_name_the_user_gave(gui) -> None:
    """自訂閘的內部代號是 custom:bell_pair；狀態列以前顯示成「CUSTOM:BELL_PAIR×1」。"""
    ctx = gui.ctx
    for gate, qubits in (("h", (0,)), ("cx", (0, 1))):
        ctx.document.execute(AddOperation(gate, qubits))
    ids = {op.id for op in ctx.document.model.operations}
    ctx.document.execute(CreateCompositeGate("bell_pair", ids))
    label = gui.window.gates_label
    for text in (label.text(), label.toolTip()):
        assert "bell_pair×1" in text and "custom" not in text.lower()
