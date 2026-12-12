"""逐步檢視「最佳化」分頁（階段 5f 第 3 批）：列提示、點列高亮、套用、Undo。"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from qiskit.quantum_info import Operator

from qcs.app.edits import AddOperation
from tests.gui.test_step_inspector import panel_of, wait_ready

pytestmark = pytest.mark.gui


def operator(gui) -> np.ndarray:
    from qcs.core.convert import to_qiskit

    return Operator(to_qiskit(gui.ctx.document.model, for_state=True)).data


def setup(gui, qtbot):
    for gate, qs in (("h", (0,)), ("h", (0,)), ("rz", (1,)), ("rz", (1,)), ("cx", (0, 1))):
        gui.ctx.document.execute(AddOperation(gate, qs, params=("0.25",) if gate == "rz" else None))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    panel.page_control.set_value("optimize")
    panel._page_changed("optimize")
    QApplication.processEvents()
    return panel


def test_commands_are_registered(gui) -> None:
    for cid in ("inspect.optimize_selected", "inspect.optimize_all"):
        assert gui.ctx.commands.get(cid) is not None


def test_page_lists_hints_and_clicking_selects_the_gates(gui, qtbot) -> None:
    panel = setup(gui, qtbot)
    page = panel.optimize_page
    assert page.table.rowCount() == 2
    kinds = {page.table.item(r, 0).text() for r in range(2)}
    assert kinds == {"可抵消", "可合併"}
    assert not page.apply_one.isEnabled() and page.apply_all.isEnabled()
    page.table.selectRow(0)
    ids = {op.id for op in gui.ctx.document.model.operations[:2]}
    assert gui.ctx.selection.ids == ids  # 畫布上那兩個閘被選取
    assert page.apply_one.isEnabled()
    assert panel.insp.step == 0  # 選兩個閘不會移動游標


def test_apply_selected_then_undo(gui, qtbot) -> None:
    panel = setup(gui, qtbot)
    before = operator(gui)
    gui.ctx.document.model.snapshot()
    n = len(gui.ctx.document.model.operations)
    panel.optimize_page.table.selectRow(0)
    gui.ctx.run_command("inspect.optimize_selected")
    assert len(gui.ctx.document.model.operations) == n - 2
    assert np.allclose(operator(gui), before, atol=1e-12)
    gui.ctx.document.undo()
    assert len(gui.ctx.document.model.operations) == n


def test_apply_all_is_one_undo_step(gui, qtbot) -> None:
    panel = setup(gui, qtbot)
    before = operator(gui)
    gui.ctx.run_command("inspect.optimize_all")
    assert [op.gate for op in gui.ctx.document.model.operations] == ["rz", "cx"]
    assert np.allclose(operator(gui), before, atol=1e-12)
    QApplication.processEvents()
    assert panel.optimize_page.table.rowCount() == 0
    assert not panel.optimize_page.apply_all.isEnabled()
    gui.ctx.document.undo()  # 一次全部還原
    assert len(gui.ctx.document.model.operations) == 5


def test_commands_are_disabled_when_there_is_nothing_to_apply(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    assert not gui.ctx.commands.get("inspect.optimize_all").when(gui.ctx.command_context)
