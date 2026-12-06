"""右鍵「指定量子位元」背後的編輯與位置描述（不需要 Qt）。"""

from __future__ import annotations

import numpy as np
import pytest

from qcs.app.document import Document
from qcs.app.edits import AssignQubits
from qcs.app.qubit_slots import available_qubits, qubit_slots
from qcs.core.model import CircuitModel
from qcs.core.sim import compute_statevector


def doc_with(n: int, *ops) -> tuple[Document, list[int]]:
    model = CircuitModel(num_qubits=n)
    ids = []
    for gate, qubits, *rest in ops:
        kwargs = rest[0] if rest else {}
        op = model.new_operation(gate, tuple(qubits), **kwargs)
        model.operations.append(op)
        ids.append(op.id)
    doc = Document()
    doc.load(model.snapshot())
    return doc, ids


def qubits_of(doc: Document, op_id: int) -> tuple[int, ...]:
    model = doc.model
    return model.operations[model.index_of(op_id)].qubits


def test_assigning_a_single_qubit_gate_moves_it_and_undo_restores() -> None:
    doc, (h,) = doc_with(3, ("h", (0,)))
    doc.execute(AssignQubits(h, {0: 2}))
    assert qubits_of(doc, h) == (2,)
    doc.undo()
    assert qubits_of(doc, h) == (0,)
    doc.redo()
    assert qubits_of(doc, h) == (2,)


def test_only_the_chosen_slot_changes_on_a_controlled_gate() -> None:
    doc, (cx,) = doc_with(4, ("cx", (0, 1)))
    doc.execute(AssignQubits(cx, {0: 3}))  # 控制換成 q3，目標不動
    assert qubits_of(doc, cx) == (3, 1)
    doc.execute(AssignQubits(cx, {1: 0}))  # 目標換成 q0，控制不動
    assert qubits_of(doc, cx) == (3, 0)


def test_several_slots_in_one_edit_is_one_undo_step() -> None:
    doc, (ccx,) = doc_with(5, ("ccx", (0, 1, 2)))
    doc.execute(AssignQubits(ccx, {0: 3, 2: 4}))
    assert qubits_of(doc, ccx) == (3, 1, 4)
    doc.undo()
    assert qubits_of(doc, ccx) == (0, 1, 2)
    assert not doc.can_undo


@pytest.mark.parametrize(
    ("changes", "why"),
    [({0: 1}, "重複：控制不能和目標同一條線"), ({0: 7}, "超出範圍"), ({5: 0}, "沒有這個位置")],
)
def test_invalid_assignments_are_rejected_and_leave_the_circuit_alone(changes, why) -> None:
    doc, (cx,) = doc_with(3, ("cx", (0, 1)))
    before = doc.model.snapshot()
    revision = doc.revision
    with pytest.raises(ValueError):
        doc.execute(AssignQubits(cx, changes))
    assert doc.model.snapshot() == before, why
    assert doc.revision == revision
    assert not doc.can_undo


def test_a_measure_takes_its_default_classical_bit_along_but_not_a_manual_one() -> None:
    doc, (default, manual) = doc_with(
        3,
        ("measure", (0,), {"clbits": (0,)}),  # 預設：同編號
        ("measure", (1,), {"clbits": (2,)}),  # 手動指定過
    )
    doc.execute(AssignQubits(default, {0: 2}))
    doc.execute(AssignQubits(manual, {0: 0}))
    ops = {op.id: op for op in doc.model.operations}
    assert ops[default].qubits == (2,) and ops[default].clbits == (2,)
    assert ops[manual].qubits == (0,) and ops[manual].clbits == (2,)


def test_condition_column_and_other_gates_are_kept() -> None:
    doc, (a, b) = doc_with(3, ("x", (0,), {"condition": (0, 1)}), ("h", (1,)))
    doc.execute(AssignQubits(a, {0: 2}))
    ops = {op.id: op for op in doc.model.operations}
    assert ops[a].condition == (0, 1)
    assert ops[b].qubits == (1,)
    assert [op.id for op in doc.model.operations] == [a, b]  # 順序不變


def test_the_result_matches_a_circuit_built_directly_on_those_qubits() -> None:
    """和「一開始就畫在那條線上」的電路比對：本程式的狀態向量必須完全相同（Qiskit 計算）。"""
    moved, (_, cx, ry) = doc_with(
        3, ("h", (0,)), ("cx", (0, 1)), ("ry", (0,), {"params": ("0.7",)})
    )
    moved.execute(AssignQubits(cx, {0: 2, 1: 0}))
    moved.execute(AssignQubits(ry, {0: 1}))
    direct, _ = doc_with(3, ("h", (0,)), ("cx", (2, 0)), ("ry", (1,), {"params": ("0.7",)}))
    assert np.allclose(
        compute_statevector(moved.model.snapshot()),
        compute_statevector(direct.model.snapshot()),
        atol=1e-12,
    )


def test_slot_roles_and_numbers() -> None:
    doc, (h, cx, ccx, swap, barrier) = doc_with(
        4, ("h", (0,)), ("cx", (0, 1)), ("ccx", (0, 1, 2)), ("swap", (1, 3)), ("barrier", (0, 1))
    )
    model = doc.model

    def describe(op_id: int) -> list[tuple[str, int | None]]:
        op = model.operations[model.index_of(op_id)]
        return [(s.role, s.number) for s in qubit_slots(model, op)]

    assert describe(h) == [("qubit", None)]
    assert describe(cx) == [("control", None), ("target", None)]
    assert describe(ccx) == [("control", 1), ("control", 2), ("target", None)]
    assert describe(swap) == [("qubit", 1), ("qubit", 2)]
    assert describe(barrier) == [("qubit", 1), ("qubit", 2)]


def test_available_qubits_disables_the_ones_other_slots_use() -> None:
    doc, _ids = doc_with(4, ("cx", (0, 1)))
    model = doc.model
    op = model.operations[0]
    control, target = qubit_slots(model, op)
    assert available_qubits(model, op, control) == [(0, True), (1, False), (2, True), (3, True)]
    assert available_qubits(model, op, target) == [(0, False), (1, True), (2, True), (3, True)]
