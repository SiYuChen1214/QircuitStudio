"""右鍵「指定量子位元」：選單內容、點選後的結果、命令面板的對話框。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QComboBox, QMenu

from qcs.app.edits import AddOperation
from qcs.gui.dialogs.assign_qubits_dialog import AssignQubitsDialog

pytestmark = pytest.mark.gui


def _setup(gui, *ops):
    ctx = gui.ctx
    ctx.document.model.num_qubits = 3  # 以外的位元數由測試自己加
    ids = []
    for gate, qubits in ops:
        edit = AddOperation(gate, qubits)
        ctx.document.execute(edit)
        ids.append(edit.created_id)
    return ctx, ctx.services["canvas_view"], ids


def _menu_for(view, op_id) -> QMenu:
    menu = QMenu(view)  # 有父元件：不會在測試還在用它的子選單時被回收
    view._add_assign_menu(menu, op_id)
    return menu


def _texts(menu: QMenu) -> list[str]:
    return [a.text() for a in menu.actions()]


def test_a_single_qubit_gate_lists_every_wire_with_the_current_one_checked(gui) -> None:
    ctx, view, (h,) = _setup(gui, ("h", (1,)))
    menu = _menu_for(view, h)
    entries = menu.actions()[0].menu().actions()
    assert [a.text() for a in entries] == [ctx.document.model.qubit_label(q) for q in range(3)]
    assert [a.isChecked() for a in entries] == [False, True, False]
    assert all(a.isEnabled() for a in entries)


def test_picking_a_wire_moves_the_gate_and_undo_brings_it_back(gui) -> None:
    ctx, view, (h,) = _setup(gui, ("h", (0,)))
    menu = _menu_for(view, h)
    menu.actions()[0].menu().actions()[2].trigger()
    assert ctx.document.model.operations[0].qubits == (2,)
    ctx.run_command("edit.undo")
    assert ctx.document.model.operations[0].qubits == (0,)


def test_a_controlled_gate_has_one_submenu_per_role_and_greys_out_used_wires(gui) -> None:
    ctx, view, (cx,) = _setup(gui, ("cx", (0, 1)))
    menu = _menu_for(view, cx)
    top = menu.actions()[0].menu()
    control, target = (a.menu() for a in top.actions())
    assert "控制位元" in top.actions()[0].text() and "q[0]" in top.actions()[0].text()
    assert "目標位元" in top.actions()[1].text() and "q[1]" in top.actions()[1].text()
    assert [a.isEnabled() for a in control.actions()] == [True, False, True]  # q1 被目標用掉
    assert [a.isEnabled() for a in target.actions()] == [False, True, True]  # q0 被控制用掉
    control.actions()[2].trigger()
    assert ctx.document.model.operations[0].qubits == (2, 1)


def test_picking_the_current_wire_does_nothing(gui) -> None:
    ctx, view, (h,) = _setup(gui, ("h", (1,)))
    revision = ctx.document.revision
    menu = _menu_for(view, h)
    menu.actions()[0].menu().actions()[1].trigger()
    assert ctx.document.revision == revision


def test_the_right_click_menu_shows_the_entry_only_for_exactly_one_selected_gate(gui) -> None:
    ctx, view, (h, x) = _setup(gui, ("h", (0,)), ("x", (1,)))
    entry = ctx.tr("assign.menu")
    ctx.selection.set({h})
    assert entry in _texts(view.build_context_menu(h))
    ctx.selection.set({h, x})  # 選了兩個：不顯示（不知道要改哪一個）
    assert entry not in _texts(view.build_context_menu(h))
    ctx.selection.clear()  # 點在空白處
    assert entry not in _texts(view.build_context_menu(None))


def test_the_command_is_enabled_only_for_one_selected_gate_and_opens_the_dialog(gui) -> None:
    ctx, _view, (h, x) = _setup(gui, ("h", (0,)), ("x", (1,)))
    ctx.selection.clear()
    assert not ctx.commands.is_enabled("gate.assign_qubits", ctx.command_context)
    ctx.selection.set({h, x})
    assert not ctx.commands.is_enabled("gate.assign_qubits", ctx.command_context)
    ctx.selection.set({h})
    assert ctx.commands.is_enabled("gate.assign_qubits", ctx.command_context)
    ctx.run_command("gate.assign_qubits")
    assert isinstance(ctx.services["assign_qubits_dialog"], AssignQubitsDialog)
    ctx.services["assign_qubits_dialog"].reject()


def test_the_dialog_applies_all_changes_as_one_undo_step(gui) -> None:
    ctx, _view, (cx,) = _setup(gui, ("cx", (0, 1)))
    ctx.document.model.num_qubits = 4
    dialog = AssignQubitsDialog(ctx, cx)
    boxes = dialog.findChildren(QComboBox)
    assert len(boxes) == 2
    control, target = dialog.boxes[0], dialog.boxes[1]
    assert control.currentData() == 0 and target.currentData() == 1
    assert not control.model().item(1).isEnabled()  # q1 已被目標用掉
    control.setCurrentIndex(control.findData(2))
    target.setCurrentIndex(target.findData(3))
    dialog.apply()
    assert ctx.document.model.operations[0].qubits == (2, 3)
    ctx.run_command("edit.undo")
    assert ctx.document.model.operations[0].qubits == (0, 1)
    assert ctx.document.undo_label_key == "edit.add_gate"  # 下一步 Undo 是放閘，不是指定位元
