"""全域變數、數字欄、位元上限與參數輸入（#122）。"""

from __future__ import annotations

import logging
import math

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog
from qiskit.quantum_info import Operator

from qcs.app.edits import (
    AddOperation,
    AddQubit,
    CreateCompositeGate,
    ExpandCustomGate,
    PasteOperations,
    SetVariable,
)
from qcs.core.convert import to_qiskit
from qcs.core.model.circuit import MAX_QUBITS
from qcs.gui.widgets.strict_spin import StrictDoubleSpinBox, StrictSpinBox

pytestmark = pytest.mark.gui


def inspector(gui):
    return gui.window.docking.docks["gate.inspector"].widget()


def test_pressing_enter_without_changes_keeps_the_exact_value(gui) -> None:
    doc = gui.ctx.document
    doc.execute(SetVariable("theta", math.pi / 3))
    panel = inspector(gui)
    revision = doc.revision
    edit = panel.rows["theta"].edit
    panel.commit_variable_text("theta", edit)
    assert doc.model.variables["theta"] == math.pi / 3 and doc.revision == revision


def test_a_bad_value_says_why(gui) -> None:
    gui.ctx.document.execute(SetVariable("theta", 1.0))
    panel = inspector(gui)
    edit = panel.rows["theta"].edit
    edit.setText("abc+")
    panel.commit_variable_text("theta", edit)
    assert panel.error.text() and not panel.error.isHidden()
    assert gui.ctx.document.model.variables["theta"] == 1.0


@pytest.mark.parametrize(
    ("low", "high", "typed"), [(0, 30, "99"), (0, 30, "2.5"), (0, 30, "-5"), (0, 100, "1e3")]
)
def test_a_number_field_never_keeps_part_of_what_was_typed(qtbot, low, high, typed) -> None:
    spin = StrictSpinBox()
    qtbot.addWidget(spin)
    spin.setRange(low, high)
    spin.setValue(7)
    spin.show()
    spin.selectAll()
    qtbot.keyClicks(spin, typed)
    assert spin.text() == typed  # 打的字原樣留著
    qtbot.keyClick(spin, Qt.Key.Key_Return)
    assert spin.value() == 7 and spin.text() == "7"


def test_a_valid_number_is_still_accepted(qtbot) -> None:
    for spin, typed, value in ((StrictSpinBox(), "12", 12), (StrictDoubleSpinBox(), "2.5", 2.5)):
        qtbot.addWidget(spin)
        spin.setRange(0, 30)
        spin.show()
        spin.selectAll()
        qtbot.keyClicks(spin, typed)
        qtbot.keyClick(spin, Qt.Key.Key_Return)
        assert spin.value() == value


def test_add_qubit_is_disabled_at_the_limit(gui) -> None:
    while gui.ctx.document.model.num_qubits < MAX_QUBITS:
        gui.ctx.document.execute(AddQubit())
    assert not gui.ctx.commands.is_enabled("circuit.add_qubit", gui.ctx.command_context)
    assert not gui.window.actions.actions["circuit.add_qubit"].isEnabled()


def test_input_errors_are_warnings_and_point_up(gui, caplog) -> None:
    with caplog.at_level(logging.WARNING):
        info = gui.ctx.report_error("x", ValueError("壞的輸入"))
    assert [r.levelno for r in caplog.records if "壞的輸入" in r.getMessage()] == [logging.WARNING]
    assert "上方" in gui.ctx.tr(info.fix_key)


def test_pasting_a_larger_circuit_says_how_many_qubits_are_needed(gui) -> None:
    with pytest.raises(ValueError, match="至少 5 個"):
        gui.ctx.document.execute(PasteOperations([("h", (4,), ())]))


def test_a_taken_register_name_is_refused_as_soon_as_it_is_typed(gui, monkeypatch) -> None:
    prompts: list[str] = []
    answers = iter([("1bad", True), ("", False)])
    monkeypatch.setattr(
        QInputDialog,
        "getText",
        lambda _w, _t, label, **_k: (prompts.append(label), next(answers))[1],
    )
    asked_size: list[bool] = []
    monkeypatch.setattr(QInputDialog, "getInt", lambda *a: (asked_size.append(True), (1, False))[1])
    gui.ctx.run_command("register.add_q")
    assert len(prompts) == 2 and len(prompts[1]) > len(prompts[0]) and not asked_size


def test_a_degree_variable_has_a_degree_slider(gui) -> None:
    gui.ctx.document.execute(SetVariable("theta", 90.0))
    gui.ctx.document.execute(AddOperation("ry", (0,), params=("(theta)*pi/180",)))
    row = inspector(gui).rows["theta"]
    assert "度" in row.edit.toolTip() and "45°" in row.slider.toolTip()


def test_packing_a_custom_gate_keeps_the_expressions(gui) -> None:
    doc = gui.ctx.document
    doc.execute(AddOperation("rz", (0,), params=("2*pi/3",)))
    doc.execute(AddOperation("rx", (0,), params=("sqrt(2)",)))
    before = Operator(to_qiskit(doc.model))
    doc.execute(CreateCompositeGate("pair", {op.id for op in doc.model.operations}))
    doc.execute(ExpandCustomGate(doc.model.operations[0].id))
    assert [op.params for op in doc.model.operations] == [("2*pi/3",), ("sqrt(2)",)]
    assert Operator(to_qiskit(doc.model)).equiv(before)
