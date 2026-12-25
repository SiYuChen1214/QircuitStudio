"""驗收：任何編輯都能 Undo／Redo 回到「完全相同」的模型（快照逐一比對）。

另外測欄位的插入、刪除與整理。
"""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from qcs.app.document import Document
from qcs.app.edits import (
    AddOperation,
    AddQubit,
    ClearCircuit,
    CompactColumns,
    CreateCompositeGate,
    CreateMatrixGate,
    DeleteColumn,
    ExpandCustomGate,
    InsertColumn,
    LoadTemplate,
    MoveOperation,
    PasteOperations,
    RemoveLastQubit,
    RemoveOperations,
    RemoveVariable,
    SetCondition,
    SetParams,
    SetQubits,
    SetVariable,
    SwapControlTarget,
)
from qcs.core.gates.custom import parse_matrix
from qcs.core.model import CircuitModel
from qcs.core.model.layout import compute_columns

UNITARY = ["h", "x", "y", "z", "s", "t", "sx", "rx", "ry", "rz", "cx", "cz", "swap", "ccx"]


def doc_with(*gates: tuple) -> Document:
    model = CircuitModel(num_qubits=3)
    for gate, qubits in gates:
        model.operations.append(model.new_operation(gate, qubits))
    return Document(model)


# ── 欄位 ──────────────────────────────────────────────
def test_insert_column_shifts_the_right_side() -> None:
    doc = doc_with(("h", (0,)), ("x", (0,)), ("z", (1,)))
    assert compute_columns(doc.model.operations) == [0, 1, 0]
    doc.execute(InsertColumn(1))
    assert compute_columns(doc.model.operations) == [0, 2, 0]
    doc.undo()
    assert compute_columns(doc.model.operations) == [0, 1, 0]


def test_insert_column_at_the_very_left_moves_everything() -> None:
    doc = doc_with(("h", (0,)), ("z", (1,)))
    doc.execute(InsertColumn(0))
    assert compute_columns(doc.model.operations) == [1, 1]


def test_insert_column_with_nothing_on_the_right_is_rejected() -> None:
    doc = doc_with(("h", (0,)))
    with pytest.raises(ValueError, match="不需要"):
        doc.execute(InsertColumn(5))
    assert not doc.can_undo  # 失敗不進入歷史


def test_delete_column_removes_its_gates_and_closes_the_gap() -> None:
    doc = doc_with(("h", (0,)), ("x", (0,)), ("z", (0,)), ("y", (1,)))
    doc.execute(DeleteColumn(1))
    assert [o.gate for o in doc.model.operations] == ["h", "z", "y"]
    assert compute_columns(doc.model.operations) == [0, 1, 0]
    doc.undo()
    assert [o.gate for o in doc.model.operations] == ["h", "x", "z", "y"]


def test_delete_column_closes_a_pinned_gap_too() -> None:
    doc = doc_with(("h", (0,)))
    doc.execute(AddOperation("x", (1,), column=3))
    doc.execute(AddOperation("z", (1,), column=6))
    doc.execute(DeleteColumn(3))
    assert compute_columns(doc.model.operations) == [0, 5]


def test_delete_empty_column_is_rejected() -> None:
    doc = doc_with(("h", (0,)))
    with pytest.raises(ValueError, match="沒有閘"):
        doc.execute(DeleteColumn(4))


def test_inserting_a_column_keeps_only_the_gaps_that_are_needed(monkeypatch) -> None:
    """每個閘只看一次。以前每個閘都把整個電路重排一次來試，1000 個閘要 2 秒、3000 個要 24 秒。

    結果要和逐一試拿掉的做法相同：拿掉以後排版會變的才留著。"""
    from qcs.app import edits

    calls = []
    real = edits.compute_columns
    monkeypatch.setattr(edits, "compute_columns", lambda ops: calls.append(1) or real(ops))
    rng = random.Random(11)
    for _ in range(60):
        model = CircuitModel(num_qubits=4)
        for _ in range(rng.randrange(1, 14)):
            column = rng.choice([0, 0, 0, rng.randrange(9)])
            kind = rng.choice(["h", "cx", "measure", "x"])
            qubits = tuple(rng.sample(range(4), 2 if kind == "cx" else 1))
            condition = (rng.randrange(2), 1) if kind == "x" and rng.random() < 0.5 else None
            clbits = (rng.randrange(2),) if kind == "measure" else ()
            op = model.new_operation(kind, qubits, clbits=clbits, condition=condition)
            model.operations.append(replace(op, column=column))
        target = real(model.operations)
        expected = list(model.operations)
        for k, op in enumerate(expected):
            expected[k] = replace(op, column=0)
            if real(expected) != target:
                expected[k] = op
        calls.clear()
        edits._normalize_columns(model)
        assert model.operations == expected
        assert real(model.operations) == target
        assert len(calls) <= 1


def test_compact_columns_removes_gaps() -> None:
    doc = doc_with(("h", (0,)))
    doc.execute(AddOperation("x", (1,), column=5))
    doc.execute(CompactColumns())
    assert compute_columns(doc.model.operations) == [0, 0]
    with pytest.raises(ValueError, match="本來就沒有"):
        doc.execute(CompactColumns())


def test_insert_then_delete_the_new_empty_column_is_a_noop_layout() -> None:
    doc = doc_with(("h", (0,)), ("x", (0,)))
    doc.execute(InsertColumn(1))
    assert doc.model.operations[1].column == 2
    doc.execute(CompactColumns())
    assert compute_columns(doc.model.operations) == [0, 1]


# ── 驗收：隨機編輯序列，逐一 Undo／Redo，快照要完全相同 ──
def random_edit(rng: random.Random, doc: Document):
    model = doc.model
    n = model.num_qubits
    ops = model.operations
    pick = rng.choice(
        ["add", "add", "add", "remove", "move", "params", "swap", "qubits", "cond", "var",
         "insert", "delete_col", "compact", "paste", "qubit", "clear", "template", "composite",
         "matrix", "expand"]
    )  # fmt: skip
    if pick == "add":
        gate = rng.choice(UNITARY)
        k = {"cx": 2, "cz": 2, "swap": 2, "ccx": 3}.get(gate, 1)
        if n < k:
            return AddQubit()
        qubits = tuple(rng.sample(range(n), k))
        params = tuple(
            rng.choice(["pi/2", "0.3", "theta"])
            for _ in range({"rx": 1, "ry": 1, "rz": 1}.get(gate, 0))
        )
        return AddOperation(
            gate,
            qubits,
            rng.randrange(len(ops) + 1),
            params or None,
            column=rng.choice([None, 0, 2, 5]),
        )
    if pick == "remove" and ops:
        return RemoveOperations({rng.choice(ops).id})
    if pick == "move" and ops:
        op = rng.choice(ops)
        if len(op.qubits) <= n:
            return MoveOperation(
                op.id,
                tuple(rng.sample(range(n), len(op.qubits))),
                rng.randrange(len(ops)),
                column=rng.choice([None, 0, 3]),
            )
    if pick == "params":
        cand = [o for o in ops if o.params]
        if cand:
            return SetParams(rng.choice(cand).id, ("pi/4",))
    if pick == "swap":
        cand = [o for o in ops if len(o.qubits) == 2]
        if cand:
            return SwapControlTarget(rng.choice(cand).id)
    if pick == "qubits":
        cand = [o for o in ops if len(o.qubits) == 1]
        if cand:
            return SetQubits(rng.choice(cand).id, (rng.randrange(n),))
    if pick == "cond" and ops:
        return SetCondition(rng.choice(ops).id, (0, 1))
    if pick == "var":
        return SetVariable("theta", rng.random()) if rng.random() < 0.8 else RemoveVariable("theta")
    if pick == "insert":
        return InsertColumn(rng.randrange(4))
    if pick == "delete_col" and ops:
        return DeleteColumn(rng.choice(compute_columns(ops)))
    if pick == "compact":
        return CompactColumns()
    if pick == "paste":
        return PasteOperations([("h", (0,), ()), ("cx", (0, 1), ())]) if n >= 2 else AddQubit()
    if pick == "qubit":
        return AddQubit() if n < 6 or rng.random() < 0.5 else RemoveLastQubit()
    if pick == "clear":
        return ClearCircuit()
    if pick == "template":
        return LoadTemplate(rng.choice(["bell.phi_plus", "bell.psi_minus", "ghz", "grover"]))
    if pick == "composite" and ops:
        return CreateCompositeGate(f"g{rng.randrange(10**6)}", {rng.choice(ops).id})
    if pick == "matrix":
        return CreateMatrixGate(f"m{rng.randrange(10**6)}", parse_matrix("0 1\n1 0"))
    if pick == "expand":
        cand = [
            o
            for o in ops
            if o.gate.startswith("custom:") and model.definitions[o.gate[7:]]["kind"] == "composite"
        ]
        if cand:
            return ExpandCustomGate(rng.choice(cand).id)
    return AddQubit() if n < 6 else ClearCircuit()


@pytest.mark.parametrize("seed", range(40))
def test_random_edit_sequences_undo_and_redo_to_identical_states(seed: int) -> None:
    rng = random.Random(seed)
    doc = Document(CircuitModel(num_qubits=3, variables={"theta": 0.7}))
    history = [doc.model.snapshot()]
    for _ in range(40):
        try:
            doc.execute(random_edit(rng, doc))
        except ValueError:
            assert doc.model.snapshot() == history[-1]  # 失敗的編輯完全不留痕跡
            continue
        history.append(doc.model.snapshot())
    for expected in reversed(history[:-1]):
        assert doc.undo()
        assert doc.model.snapshot() == expected
    assert not doc.undo()
    for expected in history[1:]:
        assert doc.redo()
        assert doc.model.snapshot() == expected
    assert not doc.redo()
