from __future__ import annotations

import ast
import json
import math
import subprocess
import symtable
import sys

import pytest
from qiskit import QuantumCircuit, qasm2, qasm3
from qiskit.quantum_info import Operator

from qcs.core.analysis import odd_parity_probability, parity_expectation
from qcs.core.convert import to_qiskit
from qcs.core.expr import CONSTANTS, FUNCTIONS, ExprError, validate_variable_name
from qcs.core.gates import GATES, GateSpec
from qcs.core.io.codegen import (
    generate_qiskit_circuit_code,
    generate_qiskit_code,
    operation_lines,
)
from qcs.core.io.exports import numbers_rows, write_csv
from qcs.core.io.qasm import to_qasm2, to_qasm3
from qcs.core.model import CircuitModel, Experiment, NoiseProfile, homework_experiment
from qcs.core.model.experiment import NoiseRule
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
    # 矩陣乘積態的大小跟著鍵維度走，不是 2ⁿ：30 個位元只要幾 MB
    assert check_memory(30, "matrix_product_state", 8 * gb, bond_dimension=64).level == "ok"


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


# ── 具名參數和腳本自己的名稱 ──────────────────────────
def _script_globals(code: str) -> set[str]:
    """腳本最外層用到的名稱，加上函式會往外找的。函式自己的區域變數和參數同名沒關係，不算。"""

    def walk(table: symtable.SymbolTable) -> set[str]:
        outermost = table.get_type() == "module"
        names = {s.get_name() for s in table.get_symbols() if outermost or s.is_global()}
        return names.union(*map(walk, table.get_children()))

    return walk(symtable.symtable(code, "<generated>", "exec"))


def _allowed(name: str) -> bool:
    try:
        validate_variable_name(name)
    except ExprError:
        return False
    return True


def _circuit_with_custom_gates() -> CircuitModel:
    model = build(2, [("h", (0,)), ("cx", (0, 1)), ("measure", (0,))])
    ops = [{"gate": "h", "qubits": [0], "params": []}, {"gate": "x", "qubits": [0], "params": []}]
    model.definitions["pair"] = {"kind": "composite", "num_qubits": 1, "operations": ops}
    flip = [[[0.0, 0.0], [1.0, 0.0]], [[1.0, 0.0], [0.0, 0.0]]]
    model.definitions["flip"] = {"kind": "matrix", "num_qubits": 1, "matrix": flip}
    model.operations.insert(0, model.new_operation("custom:pair", (0,)))
    model.operations.insert(0, model.new_operation("custom:flip", (1,)))
    return model


RULES = (
    NoiseRule.make("depolarizing", p=0.01),
    NoiseRule.make("thermal_relaxation", t1=5e-5, t2=7e-5, gate_time=5e-8),
    NoiseRule.make("amplitude_damping", gamma=0.01),
    NoiseRule.make("phase_damping", gamma=0.01),
    NoiseRule.make("pauli", px=0.01, py=0.0, pz=0.0),
    NoiseRule.make("readout", p01=0.02, p10=0.01),
)


@pytest.mark.parametrize("explicit", [True, False])
@pytest.mark.parametrize(
    "experiment",
    [
        Experiment(noise=NoiseProfile(True, 0.01, 0.02, 0.03)),
        Experiment(noise=NoiseProfile(True, 0.0, 0.0, 0.0, rules=RULES)),
        Experiment(noise=NoiseProfile(True, 0.0, 0.0, 0.0, (), "m", "fake_backend:FakeManilaV2")),
        Experiment(noise=NoiseProfile(False), backend="aer.mps"),
    ],
)
def test_parameters_never_replace_a_name_the_script_needs(experiment, explicit) -> None:
    """參數叫 np 或 print 時，`np = 0.5` 會把腳本要用的東西蓋掉，跑到一半才壞。"""
    model = _circuit_with_custom_gates()
    if not explicit:
        model.operations = [op for op in model.operations if op.gate != "measure"]
    needed = _script_globals(generate_qiskit_code(model, experiment))
    names = [name for name in sorted(needed) if _allowed(name)]
    assert {"np", "print", "transpile", "gate_flip"} <= set(names)

    for name in names:
        model.set_variable(name, 0.123)
        model.operations.append(model.new_operation("rx", (0,), (f"{name}/2",)))
    code = generate_qiskit_code(model, experiment)

    assigned = [
        target.id
        for node in ast.parse(code).body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and node.value.value == 0.123
        for target in node.targets
    ]
    assert len(assigned) == len(set(assigned)) == len(names)
    assert not set(assigned) & needed
    # 點選畫布上的閘時，仍要對應到腳本裡那一行
    lines = operation_lines(model, code)
    assert all(op.id in lines for op in model.operations)


def test_script_with_awkward_parameter_names_runs_and_matches_the_app(tmp_path) -> None:
    model = _circuit_with_custom_gates()
    for name in ("np", "print", "transpile", "gate_flip"):
        model.set_variable(name, 0.4)
        model.operations.insert(2, model.new_operation("ry", (0,), (f"2*{name}",)))
    exp = Experiment(bases=("Z",), shots=500, noise=NoiseProfile(True, 0.01, 0.02, 0.03))
    script = tmp_path / "generated.py"
    script.write_text(generate_qiskit_code(model, exp), encoding="utf-8")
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
    assert produced["bases"]["Z"]["ideal_counts"] == app.bases["Z"].ideal_counts
    assert produced["bases"]["Z"]["noisy_counts"] == app.bases["Z"].noisy_counts


def test_a_renamed_parameter_is_also_renamed_where_the_angle_is_full_width() -> None:
    """np 在腳本裡寫成 param_np。角度打成全形的 ｎｐ 時，也要一起改名。"""
    model = CircuitModel(num_qubits=1)
    model.set_variable("np", 0.4)
    model.operations.append(model.new_operation("rx", (0,), ("ｎｐ/2",)))
    native = QuantumCircuit(1)
    native.rx(0.2, 0)
    scope: dict = {}
    exec(compile(generate_qiskit_circuit_code(model), "<circuit>", "exec"), scope)
    assert Operator(scope["qc"]) == Operator(native)


def test_a_parameter_never_replaces_the_name_that_python_reads_it_as() -> None:
    """以前存的專案可能有 ｔａｕ 和 ｔｈｅｔａ。算式用不到它們，寫進程式碼卻會蓋掉 tau 和 theta。"""
    model = CircuitModel(num_qubits=1, variables={"theta": 0.4, "ｔｈｅｔａ": 1.0, "ｔａｕ": 0.8})
    model.operations.append(model.new_operation("rx", (0,), ("theta + tau/8",)))
    native = QuantumCircuit(1)
    native.rx(0.4 + math.tau / 8, 0)
    assert Operator(to_qiskit(model)) == Operator(native)
    scope: dict = {}
    exec(compile(generate_qiskit_circuit_code(model), "<circuit>", "exec"), scope)
    assert Operator(scope["qc"]) == Operator(native)


def test_the_short_circuit_code_defines_the_parameters_it_uses() -> None:
    """「只有電路」的程式碼是給人複製去跑的：用到 theta 就要先寫出 theta 的值。"""
    model = CircuitModel(num_qubits=1)
    model.set_variable("theta", 0.5)
    model.operations.append(model.new_operation("rx", (0,), ("theta/2",)))
    scope: dict = {}
    exec(compile(generate_qiskit_circuit_code(model), "<circuit>", "exec"), scope)
    assert Operator(scope["qc"]) == Operator(to_qiskit(model))


@pytest.mark.parametrize(
    ("angle", "value"),
    [
        ("pi/2", math.pi / 2),
        ("tau/3", math.tau / 3),
        ("sqrt(2)/2", math.sqrt(2) / 2),
        # 角度能用的每一個名稱都要匯入得到。以後多加的函式如果 math 裡沒有，這裡會失敗
        *CONSTANTS.items(),
        *((f"{name}(0.5)", function(0.5)) for name, function in FUNCTIONS.items()),
    ],
)
def test_the_short_circuit_code_imports_the_names_its_angles_use(angle, value) -> None:
    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("rx", (0,), (angle,)))
    native = QuantumCircuit(1)
    native.rx(value, 0)
    scope: dict = {}
    exec(compile(generate_qiskit_circuit_code(model), "<circuit>", "exec"), scope)
    assert Operator(scope["qc"]) == Operator(native)


def test_the_short_circuit_code_imports_the_names_custom_gates_use() -> None:
    ops = [
        {"gate": "rx", "qubits": [1], "params": ["pi/2"]},
        {"gate": "crx", "qubits": [0, 1], "params": ["-pi/3"]},
    ]
    model = CircuitModel(num_qubits=3)
    model.definitions["turn"] = {"kind": "composite", "num_qubits": 2, "operations": ops}
    model.operations.append(model.new_operation("custom:turn", (2, 0)))
    native = QuantumCircuit(3)
    native.rx(math.pi / 2, 0)
    native.crx(-math.pi / 3, 2, 0)
    scope: dict = {}
    exec(compile(generate_qiskit_circuit_code(model), "<circuit>", "exec"), scope)
    assert Operator(scope["qc"]) == Operator(native)


def test_the_short_circuit_code_imports_only_the_names_it_uses() -> None:
    model = build(2, [("measure", (0,))])
    model.operations.append(model.new_operation("ry", (1,), ("sqrt(2)/2",)))
    model.operations.append(model.new_operation("rx", (1,), ("sqrt(2)*pi",), condition=(0, 1)))
    code = generate_qiskit_circuit_code(model)
    assert code.startswith("from math import pi, sqrt\nfrom qiskit import ")


def test_the_short_circuit_code_is_unchanged_without_those_names() -> None:
    """暫存器和自訂閘可以叫 tau、sin，那不算用到，不能因此多一行匯入。"""
    ops = [{"gate": "h", "qubits": [0], "params": []}]
    model = CircuitModel(num_qubits=2, variables={"theta": 0.5}, qregs=[("tau", 2)])
    model.definitions["sin"] = {"kind": "composite", "num_qubits": 1, "operations": ops}
    model.operations.append(model.new_operation("custom:sin", (1,)))
    model.operations.append(model.new_operation("rx", (0,), ("theta/2",)))
    assert generate_qiskit_circuit_code(model) == (
        "from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister  # noqa: F401\n"
        "\n"
        "theta = 0.5  # 具名參數\n"
        "body_sin = QuantumCircuit(1, name='sin')\n"
        "body_sin.h(0)\n"
        "gate_sin = body_sin.to_gate(label='sin')  # 自訂複合閘\n"
        "qc = QuantumCircuit(QuantumRegister(2, 'tau'))\n"
        "qc.append(gate_sin, [1])\n"
        "qc.rx(theta/2, 0)"
    )


def test_the_short_circuit_code_still_shows_a_plugin_gate_with_broken_code() -> None:
    """外掛的 code_template 可能有語法錯誤。這時要照樣顯示，不能出錯，不然程式碼面板的四個分頁
    都會停在舊的電路。"""
    broken = "qc.append(DCXGate(, [{0}, {1}])"
    GATES.register(
        GateSpec("broken", "B", "multi", 2, "DCXGate", owner="plugin", code_template=broken)
    )
    try:
        code = generate_qiskit_circuit_code(build(2, [("broken", (0, 1))]))
    finally:
        GATES.unregister_owner("plugin")
    assert code.splitlines()[-1] == "qc.append(DCXGate(, [0, 1])"


@pytest.mark.parametrize(("variables", "angle"), [({}, math.tau / 3), ({"τ": 0.5}, 0.5 / 3)])
def test_the_tau_symbol_is_the_same_angle_in_qiskit_code_and_qasm(variables, angle) -> None:
    model = CircuitModel(num_qubits=1, variables=variables)
    model.operations.append(model.new_operation("rx", (0,), ("τ/3",)))
    native = QuantumCircuit(1)
    native.rx(angle, 0)
    scope: dict = {}
    exec(compile(generate_qiskit_circuit_code(model), "<circuit>", "exec"), scope)
    assert Operator(to_qiskit(model)) == Operator(native)
    assert Operator(scope["qc"]) == Operator(native)
    assert Operator(qasm2.loads(to_qasm2(model))) == Operator(native)


def test_the_tau_symbol_keeps_the_other_parameter_in_qasm3() -> None:
    """τ*theta 裡只有 theta 是參數，匯出時要留著 theta，不能先算成一個數字。"""
    model = CircuitModel(num_qubits=1, variables={"theta": 0.1})
    model.operations.append(model.new_operation("rx", (0,), ("τ*theta",)))
    exported = qasm3.loads(to_qasm3(model))
    (theta,) = exported.parameters
    native = QuantumCircuit(1)
    native.rx(math.tau * 0.3, 0)
    assert theta.name == "theta"
    assert Operator(exported.assign_parameters({theta: 0.3})) == Operator(native)
