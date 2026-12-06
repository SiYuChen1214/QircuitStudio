"""量子與古典暫存器：命名、分組、編輯、QASM、程式碼、存檔。"""

from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
import pytest
from qiskit.quantum_info import Operator

from qcs.app.document import Document
from qcs.app.edits import (
    AddQubit,
    AddRegister,
    DeleteRegister,
    RemoveLastQubit,
    RenameRegister,
    ReplaceCircuit,
)
from qcs.core.convert import to_qiskit
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.io.project import Experiment, Project, load_project, save_project
from qcs.core.io.qasm import from_qasm, to_qasm2, to_qasm3
from qcs.core.model import CircuitModel
from qcs.core.model.experiment import NoiseProfile
from qcs.core.model.registers import effective, locate, validate_register_name
from tests.core.test_measure_condition import build


def doc3() -> Document:
    doc = Document(CircuitModel(num_qubits=1))
    doc.execute(AddRegister("q", "data", 2))  # q(1) + data(2) = 3 個位元
    return doc


# ── 純函式 ─────────────────────────────────────────────
def test_effective_pads_and_trims() -> None:
    assert effective([], 3, "q") == [("q", 3)]
    assert effective([("a", 2)], 4, "q") == [("a", 2), ("q", 2)]
    assert effective([("q", 2)], 3, "q") == [("q", 2), ("q_", 1)]  # 補的名稱不能和既有的重複
    assert effective([("a", 2), ("b", 3)], 3, "q") == [("a", 2), ("b", 1)]
    assert effective([("a", 2)], 0, "q") == []


def test_locate() -> None:
    regs = [("a", 2), ("b", 3)]
    assert [locate(regs, i) for i in range(5)] == [("a", 0), ("a", 1), ("b", 0), ("b", 1), ("b", 2)]
    with pytest.raises(IndexError):
        locate(regs, 5)


def test_names_are_validated() -> None:
    for bad in ("", "1a", "has space", "中文", "qubit", "measure", "if", "a" * 40):
        with pytest.raises(ValueError):
            validate_register_name(bad)
    validate_register_name("ancilla_1")


# ── 編輯 ───────────────────────────────────────────────
def test_add_quantum_register_adds_qubits_and_labels() -> None:
    doc = doc3()
    model = doc.model
    assert model.num_qubits == 3
    assert model.effective_qregs() == [("q", 1), ("data", 2)]
    assert [model.qubit_label(i) for i in range(3)] == ["q[0]", "data[0]", "data[1]"]
    doc.undo()
    assert model.num_qubits == 1 and model.qregs == []


def test_register_name_rules() -> None:
    doc = doc3()
    with pytest.raises(ValueError, match="已經有"):
        doc.execute(AddRegister("q", "data", 1))
    with pytest.raises(ValueError, match="已經有"):
        doc.execute(AddRegister("c", "q", 1))
    with pytest.raises(ValueError, match="保留字"):
        doc.execute(AddRegister("q", "qubit", 1))
    with pytest.raises(ValueError, match="大小"):
        doc.execute(AddRegister("q", "big", 0))
    doc.model.set_variable("theta", 1.0)
    with pytest.raises(ValueError, match="具名參數"):
        doc.execute(AddRegister("q", "theta", 1))
    assert doc.model.num_qubits == 3


def test_adding_and_removing_qubits_keeps_registers_consistent() -> None:
    doc = doc3()
    doc.execute(AddQubit())
    assert doc.model.effective_qregs() == [("q", 1), ("data", 3)]
    doc.execute(RemoveLastQubit())
    doc.execute(RemoveLastQubit())
    doc.execute(RemoveLastQubit())
    assert doc.model.effective_qregs() == [("q", 1)]  # data 拿光就整組消失
    assert doc.model.num_qubits == 1


def test_delete_quantum_register_removes_its_gates_and_renumbers() -> None:
    model = build(4, [("h", (0,)), ("x", (1,)), ("cx", (0, 3)), ("z", (3,)), ("y", (2,))])
    doc = Document(model)
    doc.execute(RenameRegister("q", "q", "main"))  # 單一暫存器 → 先拆開才能刪
    doc.model.qregs = [("a", 1), ("b", 2), ("c", 1)]
    doc.execute(DeleteRegister("q", "b"))  # 刪掉 q1、q2
    assert doc.model.num_qubits == 2
    assert [(o.gate, o.qubits) for o in doc.model.operations] == [
        ("h", (0,)),
        ("cx", (0, 1)),
        ("z", (1,)),
    ]
    assert doc.model.effective_qregs() == [("a", 1), ("c", 1)]
    doc.undo()
    assert doc.model.num_qubits == 4 and len(doc.model.operations) == 5


def test_cannot_delete_the_only_quantum_register() -> None:
    doc = Document(CircuitModel(num_qubits=2))
    with pytest.raises(ValueError, match="至少要保留"):
        doc.execute(DeleteRegister("q", "q"))


def test_classical_registers_add_rename_delete() -> None:
    doc = Document(build(2, [("h", (0,)), ("measure", (0,), {"clbits": (0,)})]))
    doc.execute(AddRegister("c", "extra", 2))  # 預設 c（1 位元，已用）＋ extra（2 位元）
    assert doc.model.effective_cregs() == [("c", 1), ("extra", 2)]
    assert doc.model.clbit_label(0) == "c[0]" and doc.model.clbit_label(2) == "extra[1]"
    doc.execute(RenameRegister("c", "c", "result"))
    assert doc.model.clbit_label(0) == "result[0]"
    with pytest.raises(ValueError, match="在用"):
        doc.execute(DeleteRegister("c", "result"))
    doc.execute(DeleteRegister("c", "extra"))
    assert doc.model.effective_cregs() == [("result", 1)]


def test_deleting_a_classical_register_shifts_higher_bits() -> None:
    model = build(
        2,
        [("measure", (0,), {"clbits": (2,)}), ("x", (1,), {"condition": (2, 1)})],
    )
    doc = Document(model)
    doc.model.cregs = [("lo", 2), ("hi", 1)]
    doc.execute(DeleteRegister("c", "lo"))
    assert doc.model.operations[0].clbits == (0,) and doc.model.operations[1].condition == (0, 1)


# ── Qiskit、QASM、程式碼、存檔 ─────────────────────────
def test_qiskit_circuit_has_the_named_quantum_registers_and_same_operator() -> None:
    doc = doc3()
    for q in (0, 1, 2):
        doc.model.operations.append(doc.model.new_operation("h", (q,)))
    doc.model.operations.append(doc.model.new_operation("cx", (0, 2)))
    qc = to_qiskit(doc.model)
    assert [(r.name, r.size) for r in qc.qregs] == [("q", 1), ("data", 2)]
    flat = build(3, [("h", (0,)), ("h", (1,)), ("h", (2,)), ("cx", (0, 2))])
    assert np.allclose(Operator(qc).data, Operator(to_qiskit(flat)).data)


def test_default_circuit_is_unchanged() -> None:
    qc = to_qiskit(build(2, [("h", (0,)), ("measure", (0,), {"clbits": (0,)})]))
    assert [(r.name, r.size) for r in qc.qregs] == [("q", 2)]
    assert [(r.name, r.size) for r in qc.cregs] == [("c", 1)]


def test_qasm_export_uses_register_names_and_roundtrips() -> None:
    doc = doc3()
    doc.execute(AddRegister("c", "res", 2))
    model = doc.model
    model.operations.append(model.new_operation("h", (1,)))
    model.operations.append(model.new_operation("measure", (1,), clbits=(1,)))
    text3 = to_qasm3(model)
    assert "qubit[2] data;" in text3 and "bit[2] res;" in text3 and "res[1]" in text3
    back = from_qasm(text3).model
    assert back.effective_qregs() == model.effective_qregs()
    assert [n for n, _ in back.effective_cregs()][-1] == "res"
    assert back.operations[-1].clbits == (1,)
    assert "qreg data[2];" in to_qasm2(model)


def test_imported_qasm_registers_become_named_groups() -> None:
    text = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] alice;\nqubit[1] bob;\nh alice[0];\ncx alice[0], bob[0];\n'
    model = from_qasm(text).model
    assert model.effective_qregs() == [("alice", 2), ("bob", 1)]
    assert [model.qubit_label(i) for i in range(3)] == ["alice[0]", "alice[1]", "bob[0]"]
    assert [o.qubits for o in model.operations] == [(0,), (0, 2)]


def test_plain_qasm_stays_default() -> None:
    model = from_qasm('OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\nh q[0];\n').model
    assert model.qregs == [("q", 2)] and "qregs" not in model.snapshot()


def test_project_roundtrip_and_old_files(tmp_path) -> None:
    doc = doc3()
    doc.execute(AddRegister("c", "res", 2))
    path = tmp_path / "regs.qcs"
    save_project(path, Project(doc.model, Experiment()))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["circuit"]["qregs"] == [["q", 1], ["data", 2]]
    loaded = load_project(path).model
    assert loaded.effective_qregs() == doc.model.effective_qregs()
    assert loaded.cregs == doc.model.cregs
    plain = Project(CircuitModel(num_qubits=2), Experiment())
    save_project(path, plain)
    assert "qregs" not in json.loads(path.read_text(encoding="utf-8"))["circuit"]  # 預設不寫


def test_replace_circuit_takes_the_imported_registers() -> None:
    doc = doc3()
    snap = from_qasm(
        'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] alice;\nh alice[0];\n'
    ).model.snapshot()
    doc.execute(ReplaceCircuit(snap))
    assert doc.model.effective_qregs() == [("alice", 2)]


def test_generated_code_keeps_register_names_and_matches(tmp_path) -> None:
    doc = doc3()
    model = doc.model
    for q in (0, 1, 2):
        model.operations.append(model.new_operation("h", (q,)))
    model.operations.append(model.new_operation("measure", (2,), clbits=(0,)))
    exp = Experiment(bases=("Z",), shots=256, seed=5, noise=NoiseProfile(enabled=False))
    code = generate_qiskit_code(model, exp)
    assert "QuantumRegister(2, 'data')" in code
    script = tmp_path / "g.py"
    script.write_text(code, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True, text=True, encoding="utf-8", timeout=180,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))["bases"]["Z"]["ideal_counts"]
    from qcs.core.sim import SimRequest, run_simulation

    app = run_simulation(SimRequest(model.snapshot(), exp)).bases["Z"].ideal_counts
    assert produced == app


def test_explicit_default_classical_register_survives_redo_and_file(tmp_path) -> None:
    doc = Document()
    doc.execute(AddRegister("c", "c", 4))
    path = tmp_path / "declared.qcs"
    save_project(path, Project(doc.model, Experiment()))
    assert load_project(path).model.effective_cregs() == [("c", 4)]
    assert doc.undo() and not doc.model.effective_cregs()
    assert doc.redo() and doc.model.effective_cregs() == [("c", 4)]
    assert "bit[4] c;" in to_qasm3(doc.model)
