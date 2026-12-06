"""閘記住自己的欄位（留空欄）：排版、編輯命令、存檔與舊檔相容。"""

from __future__ import annotations

from pathlib import Path

from qcs.app.document import Document
from qcs.app.edits import AddOperation, MoveOperation, RemoveOperations
from qcs.core.io.migrations import CURRENT_VERSION
from qcs.core.io.project import load_project
from qcs.core.model import CircuitModel
from qcs.core.model.circuit import Operation
from qcs.core.model.layout import compute_columns

DATA = Path(__file__).parent.parent / "data" / "projects"


def make(n: int = 3) -> Document:
    return Document(CircuitModel(num_qubits=n))


def test_gate_without_column_stays_left_aligned() -> None:
    doc = make()
    doc.execute(AddOperation("h", (0,), column=0))
    doc.execute(AddOperation("x", (0,), column=1))  # 剛好是自動算出的欄：不需要記住
    assert compute_columns(doc.model.operations) == [0, 1]
    assert all(op.column == 0 for op in doc.model.operations)


def test_gate_can_be_placed_after_empty_columns() -> None:
    doc = make()
    doc.execute(AddOperation("h", (0,), column=4))
    assert compute_columns(doc.model.operations) == [4]
    assert doc.model.operations[0].column == 4
    doc.execute(AddOperation("x", (1,), column=2))  # 另一條線也可以自己決定欄
    cols = compute_columns(doc.model.operations)
    assert sorted(cols) == [2, 4]


def test_later_gates_follow_a_pinned_gate_on_the_same_wire() -> None:
    doc = make()
    doc.execute(AddOperation("h", (0,), column=3))
    doc.execute(AddOperation("x", (0,)))  # 沒指定：接在 h 右邊
    assert compute_columns(doc.model.operations) == [3, 4]


def test_undo_redo_restores_column() -> None:
    doc = make()
    doc.execute(AddOperation("h", (0,), column=5))
    doc.undo()
    assert doc.model.operations == []
    doc.redo()
    assert compute_columns(doc.model.operations) == [5]


def test_move_to_empty_column_and_back_to_left() -> None:
    doc = make()
    doc.execute(AddOperation("h", (0,)))
    op_id = doc.model.operations[0].id
    doc.execute(MoveOperation(op_id, (1,), 0, column=3))
    assert compute_columns(doc.model.operations) == [3]
    doc.execute(MoveOperation(op_id, (1,), 0, column=0))  # 拖回最左：記憶清掉
    assert compute_columns(doc.model.operations) == [0]
    assert doc.model.operations[0].column == 0


def test_empty_columns_do_not_change_execution_order_or_circuit() -> None:
    """欄位只影響畫面；順序（也就是電路內容）與有沒有留空欄無關。"""
    a, b = make(), make()
    for doc, col in ((a, 0), (b, 6)):
        doc.execute(AddOperation("h", (0,), column=col))
        doc.execute(AddOperation("cx", (0, 1)))
    assert [(o.gate, o.qubits) for o in a.model.operations] == [
        (o.gate, o.qubits) for o in b.model.operations
    ]


def test_deleting_a_gate_keeps_the_gap_of_others() -> None:
    doc = make()
    doc.execute(AddOperation("h", (0,)))
    doc.execute(AddOperation("x", (1,), column=3))
    doc.execute(RemoveOperations({doc.model.operations[0].id}))
    assert compute_columns(doc.model.operations) == [3]


def test_column_roundtrips_and_is_omitted_when_zero() -> None:
    assert "col" not in Operation(1, "h", (0,)).to_dict()
    op = Operation(1, "h", (0,), column=3)
    assert op.to_dict()["col"] == 3
    assert Operation.from_dict(op.to_dict()) == op
    model = CircuitModel(num_qubits=2)
    model.operations.append(op)
    assert CircuitModel.from_snapshot(model.snapshot()).operations == [op]


def test_negative_column_in_a_file_is_treated_as_zero() -> None:
    data = {"id": 1, "gate": "h", "qubits": [0], "col": -4}
    assert Operation.from_dict(data).column == 0


def test_historical_v2_file_still_opens() -> None:
    assert CURRENT_VERSION >= 3
    project = load_project(DATA / "v2_measure_condition.qcs")
    ops = project.model.operations
    assert [o.gate for o in ops] == ["h", "measure", "x", "measure"]
    assert ops[2].condition == (0, 1)
    assert compute_columns(ops) == [0, 1, 2, 3]  # 舊檔沒有欄位記憶：照舊靠左


def test_save_and_load_keeps_columns_measures_and_conditions(tmp_path) -> None:
    from qcs.core.io.project import Experiment, Project, save_project

    doc = make(2)
    doc.execute(AddOperation("h", (0,), column=2))
    doc.execute(AddOperation("measure", (0,)))
    doc.execute(AddOperation("x", (1,), condition=(0, 1), column=7))
    path = tmp_path / "gaps.qcs"
    save_project(path, Project(doc.model, Experiment()))
    loaded = load_project(path).model.operations
    assert loaded == doc.model.operations
    assert compute_columns(loaded) == compute_columns(doc.model.operations)
