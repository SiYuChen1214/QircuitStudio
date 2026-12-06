from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from qcs.app.document import Document
from qcs.app.edits import (
    AddOperation,
    AddQubit,
    ClearCircuit,
    LoadTemplate,
    MoveOperation,
    RemoveLastQubit,
    RemoveOperations,
    SwapControlTarget,
)
from qcs.core.model import CircuitModel


def doc_with(*ops: tuple[str, tuple[int, ...]], n: int = 3) -> Document:
    doc = Document(CircuitModel(num_qubits=n))
    for gate, qubits in ops:
        doc.execute(AddOperation(gate, qubits))
    return doc


def test_add_operation_inserts_at_index_and_undo_restores() -> None:
    doc = doc_with(("h", (0,)), ("x", (1,)))
    before = doc.model.snapshot()
    edit = AddOperation("z", (2,), index=1)
    doc.execute(edit)
    assert [op.gate for op in doc.model.operations] == ["h", "z", "x"]
    assert edit.created_id == doc.model.operations[1].id
    doc.undo()
    assert doc.model.snapshot() == before


def test_invalid_add_is_rejected_and_leaves_no_trace() -> None:
    doc = doc_with(("h", (0,)))
    before, rev = doc.model.snapshot(), doc.revision
    with pytest.raises(ValueError):
        doc.execute(AddOperation("cx", (0, 0)))
    assert doc.model.snapshot() == before
    assert doc.revision == rev


def test_remove_operations_and_undo() -> None:
    doc = doc_with(("h", (0,)), ("x", (1,)), ("z", (2,)))
    before = doc.model.snapshot()
    ids = {doc.model.operations[0].id, doc.model.operations[2].id}
    doc.execute(RemoveOperations(ids))
    assert [op.gate for op in doc.model.operations] == ["x"]
    doc.undo()
    assert doc.model.snapshot() == before
    with pytest.raises(ValueError, match="沒有選取"):
        doc.execute(RemoveOperations({999}))


def test_move_operation_changes_qubit_and_position_keeping_id() -> None:
    doc = doc_with(("h", (0,)), ("x", (1,)), ("z", (2,)))
    before = doc.model.snapshot()
    h_id = doc.model.operations[0].id
    doc.execute(MoveOperation(h_id, (2,), index=2))
    got = [(op.gate, op.qubits) for op in doc.model.operations]
    assert got == [("x", (1,)), ("z", (2,)), ("h", (2,))]
    assert doc.model.operations[2].id == h_id
    doc.undo()
    assert doc.model.snapshot() == before


def test_move_to_invalid_qubit_is_rejected() -> None:
    doc = doc_with(("h", (0,)))
    with pytest.raises(ValueError, match="超出範圍"):
        doc.execute(MoveOperation(doc.model.operations[0].id, (5,), 0))


def test_swap_control_and_target() -> None:
    doc = doc_with(("cx", (0, 1)), ("h", (2,)))
    cx_id, h_id = (op.id for op in doc.model.operations)
    doc.execute(SwapControlTarget(cx_id))
    assert doc.model.operations[0].qubits == (1, 0)
    doc.undo()
    assert doc.model.operations[0].qubits == (0, 1)
    with pytest.raises(ValueError, match="雙位元"):
        doc.execute(SwapControlTarget(h_id))


def test_load_template_replaces_circuit_and_is_undoable() -> None:
    doc = doc_with(("x", (0,)), n=4)
    before = doc.model.snapshot()
    doc.execute(LoadTemplate("bell.phi_plus"))
    assert doc.model.num_qubits == 2
    assert [op.gate for op in doc.model.operations] == ["h", "cx"]
    doc.undo()
    assert doc.model.snapshot() == before
    doc.redo()
    assert [op.gate for op in doc.model.operations] == ["h", "cx"]
    with pytest.raises(ValueError, match="沒有這個範本"):
        doc.execute(LoadTemplate("nope"))


def test_clear_circuit() -> None:
    doc = doc_with(("h", (0,)))
    doc.execute(ClearCircuit())
    assert doc.model.operations == []
    doc.undo()
    assert len(doc.model.operations) == 1


GATE_CHOICES = [("h", 1), ("x", 1), ("s", 1), ("t", 1), ("cx", 2), ("cz", 2), ("swap", 2)]


@settings(max_examples=60, deadline=None)
@given(st.data())
def test_random_edit_sequences_undo_all_the_way_back_and_redo_forward(data) -> None:
    """隨機編輯序列：全部復原回到初始狀態，全部重做回到最後狀態。"""
    doc = Document(CircuitModel(num_qubits=3))
    states = [doc.model.snapshot()]
    for _ in range(data.draw(st.integers(1, 12))):
        kind = data.draw(st.sampled_from(["add", "remove", "move", "swap", "qubit", "rmqubit"]))
        ops = doc.model.operations
        try:
            if kind == "add":
                gate, n = data.draw(st.sampled_from(GATE_CHOICES))
                qs = tuple(data.draw(st.permutations(range(doc.model.num_qubits)))[:n])
                doc.execute(AddOperation(gate, qs, index=data.draw(st.integers(0, len(ops)))))
            elif kind == "remove" and ops:
                doc.execute(RemoveOperations({data.draw(st.sampled_from(ops)).id}))
            elif kind == "move" and ops:
                op = data.draw(st.sampled_from(ops))
                qs = tuple(
                    data.draw(st.permutations(range(doc.model.num_qubits)))[: len(op.qubits)]
                )
                doc.execute(MoveOperation(op.id, qs, data.draw(st.integers(0, len(ops)))))
            elif kind == "swap" and ops:
                doc.execute(SwapControlTarget(data.draw(st.sampled_from(ops)).id))
            elif kind == "qubit":
                doc.execute(AddQubit())
            elif kind == "rmqubit":
                doc.execute(RemoveLastQubit())
            else:
                continue
        except ValueError:
            continue  # 不合法的編輯被擋下，狀態必須不變（下面的復原鏈會驗證）
        states.append(doc.model.snapshot())
    for expected in reversed(states[:-1]):
        assert doc.undo()
        assert doc.model.snapshot() == expected
    for expected in states[1:]:
        assert doc.redo()
        assert doc.model.snapshot() == expected


# ── 第 2 階段：參數、具名參數、貼上 ─────────────────────
def test_set_params_validates_and_undoes() -> None:
    from qcs.app.edits import SetParams

    doc = doc_with(("rx", (0,)))
    op_id = doc.model.operations[0].id
    before = doc.model.snapshot()
    doc.execute(SetParams(op_id, ("pi/4",)))
    assert doc.model.operations[0].params == ("pi/4",)
    rev = doc.revision
    with pytest.raises(ValueError, match="沒有定義"):
        doc.execute(SetParams(op_id, ("nope",)))
    with pytest.raises(ValueError, match="參數"):
        doc.execute(SetParams(op_id, ("1", "2")))
    assert doc.revision == rev  # 失敗不留痕跡
    doc.undo()
    assert doc.model.snapshot() == before


def test_variables_set_use_remove_and_undo() -> None:
    from qcs.app.edits import RemoveVariable, SetParams, SetVariable

    doc = doc_with(("ry", (0,)))
    doc.execute(SetVariable("theta", 0.5))
    doc.execute(SetParams(doc.model.operations[0].id, ("theta*2",)))
    assert doc.model.param_values(doc.model.operations[0]) == [1.0]
    doc.execute(SetVariable("theta", 0.25))
    assert doc.model.param_values(doc.model.operations[0]) == [0.5]
    with pytest.raises(ValueError, match="還有閘在使用"):
        doc.execute(RemoveVariable("theta"))
    with pytest.raises(ValueError, match="保留名稱"):
        doc.execute(SetVariable("pi", 1.0))
    doc.undo()
    assert doc.model.variables == {"theta": 0.5}


def test_paste_appends_copies_with_new_ids_and_rejects_out_of_range() -> None:
    from qcs.app.edits import PasteOperations

    doc = doc_with(("h", (0,)), ("rx", (1,)), n=2)
    items = [(op.gate, op.qubits, op.params) for op in doc.model.operations]
    before = doc.model.snapshot()
    edit = PasteOperations(items)
    doc.execute(edit)
    assert [op.gate for op in doc.model.operations] == ["h", "rx", "h", "rx"]
    assert len({op.id for op in doc.model.operations}) == 4
    assert edit.created_ids == [op.id for op in doc.model.operations[2:]]
    doc.undo()
    assert doc.model.snapshot() == before
    with pytest.raises(ValueError):
        doc.execute(PasteOperations([("h", (5,), ())]))
    with pytest.raises(ValueError, match="剪貼簿"):
        doc.execute(PasteOperations([]))
