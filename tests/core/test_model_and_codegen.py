from __future__ import annotations

import json
import subprocess
import sys

import pytest
from qiskit import QuantumCircuit

from qcs.core.analysis import odd_parity_probability, parity_expectation
from qcs.core.convert import to_qiskit
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.io.exports import numbers_rows, write_csv
from qcs.core.io.qasm import to_qasm2, to_qasm3
from qcs.core.model import CircuitModel, Experiment, NoiseProfile, homework_experiment
from qcs.core.model.layout import compute_columns, insertion_index
from qcs.core.resources import check_memory, estimate_bytes
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.sim.service import SimCancelled
from qcs.core.templates import TEMPLATES


def build(n: int, ops: list[tuple[str, tuple[int, ...]]]) -> CircuitModel:
    m = CircuitModel(num_qubits=n)
    for gate, qubits in ops:
        m.operations.append(m.new_operation(gate, qubits))
    return m


# ── 模型 ────────────────────────────────────────────
def test_invalid_operations_are_rejected() -> None:
    m = CircuitModel(num_qubits=2)
    with pytest.raises(ValueError, match="需要 2 個"):
        m.new_operation("cx", (0,))
    with pytest.raises(ValueError, match="重複"):
        m.new_operation("cx", (1, 1))
    with pytest.raises(ValueError, match="超出範圍"):
        m.new_operation("h", (2,))
    with pytest.raises(ValueError, match="沒有這個閘"):
        m.new_operation("nope", (0,))


def test_snapshot_roundtrip_and_ids_are_stable() -> None:
    m = build(3, [("h", (0,)), ("cx", (0, 1)), ("x", (2,))])
    snap = m.snapshot()
    assert CircuitModel.from_snapshot(snap).snapshot() == snap
    assert [op.id for op in m.operations] == [1, 2, 3]


def test_depth_matches_qiskit_depth() -> None:
    m = build(
        3, [("h", (0,)), ("h", (1,)), ("cx", (0, 1)), ("x", (2,)), ("cz", (1, 2)), ("swap", (0, 2))]
    )
    assert m.depth() == to_qiskit(m).depth()
    assert m.gate_counts() == {"h": 2, "cx": 1, "x": 1, "cz": 1, "swap": 1}


# ── 欄位排版 ─────────────────────────────────────────
def test_columns_are_left_aligned() -> None:
    m = build(3, [("h", (0,)), ("h", (1,)), ("cx", (0, 1)), ("x", (2,))])
    assert compute_columns(m.operations) == [0, 0, 1, 0]


def test_cx_spanning_a_wire_blocks_it() -> None:
    m = build(3, [("cx", (0, 2)), ("x", (1,))])
    assert compute_columns(m.operations) == [0, 1]  # 連接線畫過 q1，所以 X 放到下一欄


def test_insertion_index_places_gate_in_requested_column() -> None:
    m = build(2, [("h", (0,)), ("cx", (0, 1))])  # 欄 0、欄 1
    assert insertion_index(m.operations, 1, (0,)) == 1  # 放在 q0 欄 1 → 在 CX 前面
    assert insertion_index(m.operations, 5, (0,)) == 2  # 很後面 → 接在最後
    assert insertion_index(m.operations, 0, (1,)) == 1  # q1 欄 0 沒被佔 → 排在 CX 前


# ── 分析 ────────────────────────────────────────────
def test_parity_expectation_matches_homework_formula() -> None:
    counts = {"00": 1840, "11": 1840, "01": 208, "10": 208}
    assert parity_expectation(counts) == pytest.approx((2 * 3680 - 4096) / 4096)
    assert odd_parity_probability(counts) == pytest.approx(416 / 4096)
    with pytest.raises(ValueError):
        parity_expectation({})


# ── 取消、記憶體 ─────────────────────────────────────
def test_cancel_between_stages_raises() -> None:
    model = TEMPLATES.get("bell.phi_plus").build()
    calls = {"n": 0}

    def cancelled() -> bool:
        calls["n"] += 1
        return calls["n"] > 2  # 第三次檢查時取消

    with pytest.raises(SimCancelled):
        run_simulation(SimRequest(model.snapshot(), homework_experiment()), cancelled=cancelled)


def test_progress_is_reported_and_monotonic() -> None:
    model = TEMPLATES.get("bell.phi_plus").build()
    seen: list[float] = []
    run_simulation(
        SimRequest(model.snapshot(), homework_experiment()), progress=lambda f, _m: seen.append(f)
    )
    assert seen == sorted(seen)
    assert seen[0] == 0.0
    assert seen[-1] == 1.0


def test_memory_estimate_and_levels() -> None:
    assert estimate_bytes(10, "statevector") == 16 * 2**10 * 2
    assert estimate_bytes(10, "density_matrix") == 16 * 4**10 * 2
    gb = 1024**3
    assert check_memory(10, "statevector", 8 * gb).level == "ok"
    assert check_memory(29, "statevector", 8 * gb).level == "block"
    assert check_memory(27, "statevector", 8 * gb).level in ("warn", "block")


def test_noise_off_gives_ideal_only_and_no_fidelity() -> None:
    model = TEMPLATES.get("bell.phi_plus").build()
    exp = Experiment(bases=("Z",), shots=100, noise=NoiseProfile(enabled=False))
    result = run_simulation(SimRequest(model.snapshot(), exp))
    assert result.bases["Z"].noisy_counts is None
    assert result.fidelity is None
    assert not result.noise_enabled


# ── 程式碼產生：產生的程式碼可以獨立執行，數字和程式內一致 ──
def test_generated_qiskit_code_runs_standalone_and_matches_app(tmp_path) -> None:
    model = TEMPLATES.get("bell.phi_plus").build()
    exp = homework_experiment()
    code = generate_qiskit_code(model, exp)
    script = tmp_path / "generated.py"
    script.write_text(code, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))

    app = run_simulation(SimRequest(model.snapshot(), exp))
    for basis in ("Z", "X"):
        assert produced["bases"][basis]["ideal_counts"] == app.bases[basis].ideal_counts
        assert produced["bases"][basis]["noisy_counts"] == app.bases[basis].noisy_counts
        assert produced["bases"][basis]["noisy_parity"] == pytest.approx(
            app.bases[basis].noisy_parity
        )
    assert produced["fidelity"] == pytest.approx(app.fidelity, abs=1e-12)


def test_generated_code_is_valid_python_for_other_circuits() -> None:
    m = build(3, [("h", (0,)), ("cx", (0, 1)), ("sdg", (2,)), ("swap", (1, 2))])
    code = generate_qiskit_code(m, Experiment(bases=("Z",), noise=NoiseProfile(False)))
    compile(code, "<generated>", "exec")
    assert "qc.sdg(2)" in code
    assert "qc.swap(1, 2)" in code
    assert "NOISE_ENABLED = False" in code


def test_empty_circuit_code_still_compiles() -> None:
    compile(generate_qiskit_code(CircuitModel(1), homework_experiment()), "<generated>", "exec")


def test_qasm_export_mentions_gates() -> None:
    m = TEMPLATES.get("bell.phi_plus").build()
    assert "OPENQASM 3" in to_qasm3(m)
    assert "cx" in to_qasm3(m)
    assert "OPENQASM 2.0" in to_qasm2(m)
    # QASM 匯入（往返測試）在第 2 階段，需要另外安裝 qiskit_qasm3_import
    assert isinstance(to_qiskit(m), QuantumCircuit)


def test_csv_export(tmp_path) -> None:
    result = run_simulation(
        SimRequest(TEMPLATES.get("bell.phi_plus").build().snapshot(), homework_experiment())
    )
    rows = numbers_rows(result)
    path = tmp_path / "numbers.csv"
    write_csv(path, rows)
    text = path.read_text(encoding="utf-8-sig")
    assert text.splitlines()[0] == "項目,值,說明"
    assert "F," in text
    assert f"{result.fidelity:.6f}" in text


def test_generated_code_matches_app_for_gates_aer_lacks(tmp_path) -> None:
    """CH、iSWAP 在含雜訊時換成帶標籤的矩陣閘：產生的程式碼要做同樣的事，計數才會完全相同。"""
    m = build(3, [("h", (0,)), ("ch", (0, 1)), ("iswap", (1, 2)), ("ry", (2,)), ("ccx", (0, 1, 2))])
    m.operations[3] = m.new_operation("ry", (2,), ("0.4",))
    exp = Experiment(
        bases=("Z", "X"), shots=2048, seed=11, noise=NoiseProfile(True, 0.02, 0.1, 0.03)
    )
    script = tmp_path / "generated.py"
    script.write_text(generate_qiskit_code(m, exp), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))
    app = run_simulation(SimRequest(m.snapshot(), exp))
    for basis in ("Z", "X"):
        assert produced["bases"][basis]["noisy_counts"] == app.bases[basis].noisy_counts
    assert produced["fidelity"] == pytest.approx(app.fidelity, abs=1e-12)
