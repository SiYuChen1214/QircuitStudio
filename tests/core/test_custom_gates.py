"""自訂閘：複合閘與矩陣閘。和 Qiskit 原生結果比對。"""

from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
import pytest
from qiskit import QuantumCircuit
from qiskit.quantum_info import Operator
from qiskit_aer import AerSimulator

from qcs.app.document import Document
from qcs.app.edits import (
    CreateCompositeGate,
    CreateMatrixGate,
    DeleteCustomGate,
    ExpandCustomGate,
    LoadTemplate,
    ReplaceCircuit,
)
from qcs.core.convert import lower_for_noise, to_qiskit
from qcs.core.gates.custom import parse_complex, parse_matrix, validate_name
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.io.migrations import CURRENT_VERSION
from qcs.core.io.project import Experiment, Project, load_project, save_project
from qcs.core.io.qasm import to_qasm2, to_qasm3
from qcs.core.model import CircuitModel
from qcs.core.model.experiment import NoiseProfile
from tests.core.test_measure_condition import build

H = np.array([[1, 1], [1, -1]]) / np.sqrt(2)


def bell_doc() -> Document:
    doc = Document(build(3, [("h", (0,)), ("cx", (0, 1)), ("x", (2,))]))
    return doc


def make_bell_gate(doc: Document, name: str = "bellpair") -> int:
    ids = {op.id for op in doc.model.operations[:2]}
    edit = CreateCompositeGate(name, ids)
    doc.execute(edit)
    return edit.created_id


# ── 複合閘 ─────────────────────────────────────────────
def test_composite_gate_replaces_the_selection_and_keeps_the_operator() -> None:
    doc = bell_doc()
    before = Operator(to_qiskit(doc.model))
    make_bell_gate(doc)
    assert [o.gate for o in doc.model.operations] == ["custom:bellpair", "x"]
    assert doc.model.operations[0].qubits == (0, 1)
    assert Operator(to_qiskit(doc.model)).equiv(before)
    assert np.allclose(Operator(to_qiskit(doc.model)).data, before.data)


def test_composite_gate_works_on_non_adjacent_qubits_and_keeps_params() -> None:
    model = build(3, [("h", (0,)), ("ry", (2,), ("pi/3",)), ("cx", (0, 2))])
    before = Operator(to_qiskit(model))
    doc = Document(model)
    doc.execute(CreateCompositeGate("mix", {o.id for o in model.operations}))
    op = doc.model.operations[0]
    assert op.qubits == (0, 2)  # 內部的 q0、q1 對應到電路的 q0、q2
    assert np.allclose(Operator(to_qiskit(doc.model)).data, before.data)


def test_named_parameters_are_frozen_into_numbers() -> None:
    model = CircuitModel(num_qubits=1)
    model.set_variable("theta", 0.5)
    model.operations.append(model.new_operation("ry", (0,), ("theta*2",)))
    before = Operator(to_qiskit(model))
    doc = Document(model)
    doc.execute(CreateCompositeGate("tilt", {1}))
    model.set_variable("theta", 2.0)  # 之後改參數，已經包起來的閘不受影響
    assert np.allclose(Operator(to_qiskit(doc.model)).data, before.data)


def test_composite_gate_rejects_bad_selections_with_plain_messages() -> None:
    doc = Document(build(3, [("h", (0,)), ("x", (1,)), ("cx", (0, 2)), ("measure", (0,))]))
    ids = [o.id for o in doc.model.operations]
    doc2 = Document(build(2, [("h", (0,)), ("cx", (0, 1)), ("x", (0,))]))
    first, _mid, last = (o.id for o in doc2.model.operations)
    with pytest.raises(ValueError, match="夾著別的閘"):
        doc2.execute(CreateCompositeGate("bad", {first, last}))
    with pytest.raises(ValueError, match="一般的閘"):
        doc.execute(CreateCompositeGate("bad", {ids[3]}))
    with pytest.raises(ValueError, match="請先選取"):
        doc.execute(CreateCompositeGate("bad", set()))
    assert [o.gate for o in doc.model.operations][-1] == "measure"  # 失敗不留痕跡


def test_names_are_validated() -> None:
    for bad in ("", "1abc", "has space", "中文", "h", "cx", "gate", "a" * 40):
        with pytest.raises(ValueError):
            validate_name(bad)
    validate_name("my_gate2")


def test_duplicate_name_and_undo_redo() -> None:
    doc = bell_doc()
    make_bell_gate(doc)
    snapshot = doc.model.snapshot()
    with pytest.raises(ValueError, match="已經有"):
        doc.execute(CreateCompositeGate("bellpair", {doc.model.operations[1].id}))
    doc.undo()
    assert [o.gate for o in doc.model.operations] == ["h", "cx", "x"] and not doc.model.definitions
    doc.redo()
    assert doc.model.snapshot() == snapshot


def test_expand_restores_the_original_gates_and_keeps_the_definition() -> None:
    doc = bell_doc()
    before = Operator(to_qiskit(doc.model))
    op_id = make_bell_gate(doc)
    doc.execute(ExpandCustomGate(op_id))
    assert [o.gate for o in doc.model.operations] == ["h", "cx", "x"]
    assert np.allclose(Operator(to_qiskit(doc.model)).data, before.data)
    assert "bellpair" in doc.model.definitions
    doc.undo()
    assert doc.model.operations[0].gate == "custom:bellpair"


def test_delete_definition_only_when_unused() -> None:
    doc = bell_doc()
    op_id = make_bell_gate(doc)
    with pytest.raises(ValueError, match="還有 1 個"):
        doc.execute(DeleteCustomGate("bellpair"))
    doc.execute(ExpandCustomGate(op_id))
    doc.execute(DeleteCustomGate("bellpair"))
    assert doc.model.definitions == {}


def test_custom_gate_can_be_placed_again_and_used_in_conditions() -> None:
    doc = bell_doc()
    make_bell_gate(doc)
    model = doc.model
    model.operations.append(model.new_operation("custom:bellpair", (1, 2)))
    model.operations.append(model.new_operation("measure", (0,)))
    model.operations.append(model.new_operation("custom:bellpair", (1, 2), condition=(0, 1)))
    qc = to_qiskit(model)
    assert any(inst.operation.name == "if_else" for inst in qc.data)


# ── 矩陣閘 ─────────────────────────────────────────────
def test_matrix_gate_matches_the_typed_matrix() -> None:
    doc = Document(CircuitModel(num_qubits=2))
    doc.execute(CreateMatrixGate("myh", parse_matrix("1/sqrt(2) 1/sqrt(2)\n1/sqrt(2) -1/sqrt(2)")))
    doc.model.operations.append(doc.model.new_operation("custom:myh", (1,)))
    expected = Operator(QuantumCircuit(2))
    qc = QuantumCircuit(2)
    qc.h(1)
    assert np.allclose(Operator(to_qiskit(doc.model)).data, Operator(qc).data)
    assert expected is not None


def test_non_unitary_matrix_is_rejected_with_numbers() -> None:
    doc = Document(CircuitModel(num_qubits=1))
    with pytest.raises(ValueError, match="不是么正"):
        doc.execute(CreateMatrixGate("bad", parse_matrix("1 1\n0 1")))
    assert doc.model.definitions == {}


def test_matrix_size_must_be_a_power_of_two_square() -> None:
    doc = Document(CircuitModel(num_qubits=2))
    with pytest.raises(ValueError, match="方陣"):
        doc.execute(CreateMatrixGate("bad", parse_matrix("1 0 0\n0 1 0\n0 0 1")))
    with pytest.raises(ValueError, match="一樣"):
        parse_matrix("1 0\n0")


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1", 1),
        ("-1", -1),
        ("i", 1j),
        ("-i", -1j),
        ("0.5i", 0.5j),
        ("1+i", 1 + 1j),
        ("1-2i", 1 - 2j),
        ("(1+1j)/2", (1 + 1j) / 2),
        ("1/sqrt(2)", 2**-0.5),
        ("cos(pi/8)-sin(pi/8)i", np.cos(np.pi / 8) - 1j * np.sin(np.pi / 8)),
        ("2e-1+3e-1i", 0.2 + 0.3j),
    ],
)
def test_parse_complex(text: str, value) -> None:
    if value is None:
        with pytest.raises(ValueError):  # 括號後面接 j 是不支援的寫法，要有明確的錯誤而不是亂算
            parse_complex(text)
        return
    assert parse_complex(text) == pytest.approx(value)


def test_parse_complex_never_evaluates_code() -> None:
    for evil in ("__import__('os')", "open('x')", "1+__x__i", "exec"):
        with pytest.raises(ValueError):
            parse_complex(evil)


def test_two_qubit_matrix_gate_cnot() -> None:
    cx = "1 0 0 0\n0 0 0 1\n0 0 1 0\n0 1 0 0"  # 低位元（q0）是控制位元
    doc = Document(CircuitModel(num_qubits=2))
    doc.execute(CreateMatrixGate("mycx", parse_matrix(cx)))
    doc.model.operations.append(doc.model.new_operation("custom:mycx", (0, 1)))
    qc = QuantumCircuit(2)
    qc.cx(0, 1)
    assert np.allclose(Operator(to_qiskit(doc.model)).data, Operator(qc).data)


# ── 存檔、轉換、程式碼 ─────────────────────────────────
def doc_with_both_kinds() -> Document:
    doc = bell_doc()
    make_bell_gate(doc)
    doc.execute(CreateMatrixGate("myh", parse_matrix("1/sqrt(2) 1/sqrt(2)\n1/sqrt(2) -1/sqrt(2)")))
    doc.model.operations.append(doc.model.new_operation("custom:myh", (2,)))
    return doc


def test_project_roundtrip_keeps_definitions(tmp_path) -> None:
    doc = doc_with_both_kinds()
    path = tmp_path / "custom.qcs"
    save_project(path, Project(doc.model, Experiment()))
    assert json.loads(path.read_text(encoding="utf-8"))["format_version"] == CURRENT_VERSION
    loaded = load_project(path).model
    assert loaded.definitions == doc.model.definitions
    assert loaded.operations == doc.model.operations
    assert np.allclose(Operator(to_qiskit(loaded)).data, Operator(to_qiskit(doc.model)).data)


def test_broken_definitions_in_a_file_are_reported(tmp_path) -> None:
    from qcs.core.io.migrations import FormatError

    doc = doc_with_both_kinds()
    path = tmp_path / "custom.qcs"
    save_project(path, Project(doc.model, Experiment()))
    data = json.loads(path.read_text(encoding="utf-8"))
    data["circuit"]["definitions"]["myh"]["matrix"][0][0] = [5.0, 0.0]  # 不再是么正
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError, match="么正"):
        load_project(path)


def test_historical_v3_file_still_opens() -> None:
    from pathlib import Path

    project = load_project(
        Path(__file__).parent.parent / "data" / "projects" / "v3_column_gaps.qcs"
    )
    assert project.model.operations[0].column == 3 and project.model.definitions == {}


def test_qasm_export_of_composite_and_matrix_gates() -> None:
    from qcs.core.io.qasm import from_qasm

    doc = doc_with_both_kinds()
    for text in (to_qasm3(doc.model), to_qasm2(doc.model)):
        assert "bellpair" in text or "h " in text
    # 往返：匯入後（自訂閘被拆成基本閘）電路等價
    back = from_qasm(to_qasm3(doc.model))
    assert np.allclose(
        Operator(to_qiskit(back.model)).data, Operator(to_qiskit(doc.model)).data, atol=1e-9
    )


def test_noise_lowering_decomposes_custom_gates() -> None:
    doc = doc_with_both_kinds()
    lowered = lower_for_noise(to_qiskit(doc.model))
    names = {inst.operation.name for inst in lowered.data}
    assert "bellpair" not in names and "unitary" not in names


def test_noise_actually_applies_to_custom_gates() -> None:
    from qcs.core.sim import SimRequest, run_simulation

    doc = Document(CircuitModel(num_qubits=2))
    doc.execute(CreateMatrixGate("mycx", parse_matrix("1 0 0 0\n0 0 0 1\n0 0 1 0\n0 1 0 0")))
    model = doc.model
    model.operations.append(model.new_operation("custom:mycx", (0, 1)))
    experiment = Experiment(
        bases=("Z",),
        shots=2000,
        seed=1,
        noise=NoiseProfile(enabled=True, p1=0.0, p2=0.3, readout=0.0),
    )
    result = run_simulation(SimRequest(model.snapshot(), experiment))
    assert result.bases["Z"].noisy_counts != result.bases["Z"].ideal_counts
    assert result.fidelity < 0.95


def test_generated_code_runs_standalone_and_matches(tmp_path) -> None:
    doc = doc_with_both_kinds()
    experiment = Experiment(bases=("Z",), shots=512, seed=3, noise=NoiseProfile(enabled=False))
    script = tmp_path / "gen.py"
    script.write_text(generate_qiskit_code(doc.model, experiment), encoding="utf-8")
    out = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert out.returncode == 0, out.stderr
    line = next(ln for ln in out.stdout.splitlines() if ln.startswith("RESULT_JSON"))
    generated = json.loads(line.removeprefix("RESULT_JSON").strip())["bases"]["Z"]["ideal_counts"]
    qc = to_qiskit(doc.model)
    from qiskit import transpile

    from qcs.core.convert import measured_circuit

    sim = AerSimulator(seed_simulator=3)
    expected = (
        sim.run(transpile(measured_circuit(qc, "Z"), sim, optimization_level=0), shots=512)
        .result()
        .get_counts()
    )
    assert generated == expected


def test_replace_and_template_keep_existing_definitions() -> None:
    doc = doc_with_both_kinds()
    doc.execute(LoadTemplate("bell.phi_plus"))
    assert set(doc.model.definitions) == {"bellpair", "myh"}
    doc.execute(ReplaceCircuit(build(2, [("h", (0,))]).snapshot()))
    assert set(doc.model.definitions) == {"bellpair", "myh"}


# ── LaTeX 輸入矩陣 ─────────────────────────────────────
@pytest.mark.parametrize(
    ("text", "value"),
    [
        (r"\frac{1}{\sqrt{2}}", 2**-0.5),
        (r"\frac{1+i}{\sqrt{2}}", (1 + 1j) / 2**0.5),
        (r"\frac{\sqrt{2}}{2}i", 1j * 2**0.5 / 2),
        (r"e^{i\pi/4}", np.exp(1j * np.pi / 4)),
        (r"e^{i\frac{\pi}{2}}", 1j),
        (r"-\mathrm{i}", -1j),
        (r"\cos\left(\frac{\pi}{8}\right)", np.cos(np.pi / 8)),
        (r"\cos{\frac{\pi}{8}} - i\sin{\frac{\pi}{8}}", np.cos(np.pi / 8) - 1j * np.sin(np.pi / 8)),
        (r"\dfrac{1}{2}", 0.5),
        (r"i\pi", 1j * np.pi),
    ],
)
def test_parse_complex_latex(text: str, value) -> None:
    assert parse_complex(text) == pytest.approx(value)


def test_latex_pmatrix_hadamard() -> None:
    m = parse_matrix(
        r"\begin{pmatrix} \frac{1}{\sqrt{2}} & \frac{1}{\sqrt{2}} \\ \frac{1}{\sqrt{2}} & -\frac{1}{\sqrt{2}} \end{pmatrix}"
    )
    assert np.allclose(m, H)


@pytest.mark.parametrize("env", ["pmatrix", "bmatrix", "matrix", "Bmatrix", "vmatrix"])
def test_latex_environments_and_dollar_signs(env: str) -> None:
    text = rf"$\begin{{{env}}} 0 & -i \\ i & 0 \end{{{env}}}$"
    assert np.allclose(parse_matrix(text), np.array([[0, -1j], [1j, 0]]))


def test_latex_without_environment_and_array_with_column_spec() -> None:
    assert np.allclose(parse_matrix(r"0 & 1 \\ 1 & 0"), np.array([[0, 1], [1, 0]]))
    assert np.allclose(
        parse_matrix(r"\begin{array}{cc} 1 & 0 \\ 0 & i \end{array}"), np.diag([1, 1j])
    )
    assert np.allclose(
        parse_matrix("\\begin{pmatrix}\n1 & 0\\\\\n0 & -1\\\\\n\\end{pmatrix}"), np.diag([1, -1])
    )


def test_latex_two_qubit_matrix_and_errors() -> None:
    cx = r"\begin{bmatrix} 1&0&0&0 \\ 0&0&0&1 \\ 0&0&1&0 \\ 0&1&0&0 \end{bmatrix}"
    doc = Document(CircuitModel(num_qubits=2))
    doc.execute(CreateMatrixGate("mycx", parse_matrix(cx)))
    assert doc.model.definitions["mycx"]["num_qubits"] == 2
    with pytest.raises(ValueError, match="不支援的 LaTeX 環境"):
        parse_matrix(r"\begin{align} 1 & 0 \\ 0 & 1 \end{align}")
    with pytest.raises(ValueError, match="一樣"):
        parse_matrix(r"1 & 0 \\ 0")
    with pytest.raises(ValueError, match="不支援的 LaTeX 指令"):
        parse_matrix(r"\begin{pmatrix} \foo & 0 \\ 0 & 1 \end{pmatrix}")
    with pytest.raises(ValueError):
        parse_matrix(r"\begin{pmatrix} \frac{1}{} & 0 \end{pmatrix}")


def test_latex_input_never_runs_code() -> None:
    for evil in (r"__import__('os')", r"\text{open}", "exec", r"x^{9999}"):
        with pytest.raises(ValueError):
            parse_complex(evil)
