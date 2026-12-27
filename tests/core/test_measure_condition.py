"""第 2 階段第 3 批（3a）：測量、重置、隔板、條件（if）與任意控制 MCX。

每一項都和 Qiskit 原生結果比對；有隨機的「本程式深度 vs Qiskit depth()」比對。
"""

from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import Operator, Statevector
from qiskit_aer import AerSimulator

from qcs.core.convert import StateUnavailable, lower_for_noise, to_qiskit
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.io.qasm import QasmError, from_qasm, to_qasm2, to_qasm3
from qcs.core.model import CircuitModel, Operation
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.sim import SimRequest, compute_statevector, run_simulation

SEED = 42


def build(n: int, ops: list[tuple]) -> CircuitModel:
    """ops 的每一項：(閘, 位元, [參數], {clbits=, condition=})。"""
    model = CircuitModel(num_qubits=n)
    for item in ops:
        gate, qubits, *rest = item
        params = rest[0] if rest and isinstance(rest[0], tuple) else None
        kwargs = rest[-1] if rest and isinstance(rest[-1], dict) else {}
        model.operations.append(model.new_operation(gate, qubits, params, **kwargs))
    return model


def simulate(model: CircuitModel, *, bases=("Z",), shots=2000, noise=None):
    exp = Experiment(bases=bases, shots=shots, seed=SEED, noise=noise or NoiseProfile(False))
    return run_simulation(SimRequest(model.snapshot(), exp))


def native_counts(qc: QuantumCircuit, shots: int = 2000) -> dict[str, int]:
    sim = AerSimulator()
    counts = sim.run(transpile(qc, sim, optimization_level=0), shots=shots, seed_simulator=SEED)
    return {k.replace(" ", ""): v for k, v in counts.result().get_counts().items()}


# ── 模型：欄位、驗證、存檔相容 ────────────────────────
def test_old_snapshots_without_new_fields_still_load() -> None:
    snap = {"num_qubits": 2, "operations": [{"id": 1, "gate": "h", "qubits": [0]}], "next_id": 2}
    op = CircuitModel.from_snapshot(snap).operations[0]
    assert op.clbits == () and op.condition is None


def test_new_fields_are_omitted_when_empty_and_roundtrip_when_present() -> None:
    plain = Operation(1, "h", (0,)).to_dict()
    assert set(plain) == {"id", "gate", "qubits"}
    model = build(2, [("measure", (0,)), ("x", (1,), {"condition": (0, 1)})])
    again = CircuitModel.from_snapshot(json.loads(json.dumps(model.snapshot())))
    assert again.snapshot() == model.snapshot()
    assert again.operations[0].clbits == (0,)
    assert again.operations[1].condition == (0, 1)


def test_validation_rejects_bad_components() -> None:
    model = CircuitModel(num_qubits=3)
    with pytest.raises(ValueError, match="不能加條件"):
        model.new_operation("measure", (0,), condition=(0, 1))
    with pytest.raises(ValueError, match="不能加條件"):
        model.new_operation("barrier", (0, 1), condition=(0, 1))
    with pytest.raises(ValueError, match="0 或 1"):
        model.new_operation("x", (0,), condition=(0, 2))
    with pytest.raises(ValueError, match="不會寫入"):
        model.new_operation("x", (0,), clbits=(0,))
    with pytest.raises(ValueError, match="至少需要"):
        model.new_operation("mcx", (0, 1))
    with pytest.raises(ValueError, match="超出範圍"):
        model.new_operation("mcx", (0, 1, 5))
    with pytest.raises(ValueError, match="重複"):
        model.new_operation("barrier", (0, 0))


def test_measure_defaults_to_the_classical_bit_with_the_same_index() -> None:
    model = CircuitModel(num_qubits=3)
    assert model.new_operation("measure", (2,)).clbits == (2,)


def test_circuit_without_classical_parts_is_built_exactly_as_before() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    qc = to_qiskit(model)
    assert qc.num_clbits == 0 and len(qc.cregs) == 0
    assert [i.operation.name for i in qc.data] == ["h", "cx"]


# ── 深度：和 Qiskit 的 depth() 一致 ───────────────────
@settings(max_examples=150, deadline=None)
@given(st.data())
def test_depth_matches_qiskit_for_random_circuits_with_new_components(data) -> None:
    n = 3
    model = CircuitModel(num_qubits=n)
    for _ in range(data.draw(st.integers(1, 10))):
        kind = data.draw(st.sampled_from(["h", "cx", "measure", "reset", "barrier", "cond"]))
        qs = tuple(data.draw(st.permutations(range(n))))
        if kind == "h":
            model.operations.append(model.new_operation("h", qs[:1]))
        elif kind == "cx":
            model.operations.append(model.new_operation("cx", qs[:2]))
        elif kind == "measure":
            model.operations.append(model.new_operation("measure", qs[:1]))
        elif kind == "reset":
            model.operations.append(model.new_operation("reset", qs[:1]))
        elif kind == "barrier":
            k = data.draw(st.integers(1, n))
            model.operations.append(model.new_operation("barrier", qs[:k]))
        elif model.num_clbits:
            bit = data.draw(st.integers(0, model.num_clbits - 1))
            model.operations.append(model.new_operation("x", qs[:1], condition=(bit, 1)))
    assert model.depth() == to_qiskit(model).depth()


# ── 狀態向量：結尾的測量不擋，中途的會擋 ──────────────
def test_terminal_measures_do_not_block_the_statevector() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1)), ("measure", (0,)), ("measure", (1,))])
    assert model.state_blocker() is None
    psi = compute_statevector(model.snapshot())
    assert np.allclose(psi, Statevector(to_qiskit(build(2, [("h", (0,)), ("cx", (0, 1))]))).data)


def test_trailing_barrier_preserves_terminal_x_measurement() -> None:
    model = build(1, [("h", (0,)), ("measure", (0,)), ("barrier", (0,))])
    result = simulate(model, bases=("X",))
    np.testing.assert_allclose(result.statevector, [1 / np.sqrt(2)] * 2)
    assert result.bases["X"].ideal_counts == {"0": 2000}


def test_automatic_measurement_excludes_condition_bits() -> None:
    model = build(2, [("x", (0,), {"condition": (2, 0)})])
    assert simulate(model).bases["Z"].ideal_counts == {"01": 2000}


@pytest.mark.parametrize(
    ("ops", "reason"),
    [
        ([("h", (0,)), ("measure", (0,)), ("h", (0,))], "measure"),
        ([("h", (0,)), ("reset", (0,))], "reset"),
        ([("measure", (0,)), ("x", (1,), {"condition": (0, 1)})], "measure"),  # 測量被條件讀取
        ([("x", (1,), {"condition": (0, 1)})], "condition"),
    ],
)
def test_mid_circuit_parts_block_the_statevector_with_a_reason(ops, reason) -> None:
    model = build(2, ops)
    assert model.state_blocker() == reason
    assert compute_statevector(model.snapshot()) is None
    with pytest.raises(StateUnavailable):
        to_qiskit(model, for_state=True)
    result = simulate(model)
    assert result.statevector is None and result.state_unavailable == reason


# ── 模擬：和 Qiskit 原生一致 ─────────────────────────
def test_bell_with_measures_matches_native_counts_exactly() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1)), ("measure", (0,)), ("measure", (1,))])
    native = QuantumCircuit(2, 2)
    native.h(0)
    native.cx(0, 1)
    native.measure([0, 1], [0, 1])
    assert simulate(model).bases["Z"].ideal_counts == native_counts(native)


def test_measuring_only_some_qubits_shows_only_those_classical_bits() -> None:
    # 只測 q1（寫進 c1）：c0 沒人寫，所以計數字串是 "c1c0"，c0 固定是 0
    model = build(2, [("x", (1,)), ("h", (0,)), ("measure", (1,))])
    counts = simulate(model).bases["Z"].ideal_counts
    assert counts == {"10": 2000}


def test_reset_returns_the_qubit_to_zero() -> None:
    model = build(1, [("x", (0,)), ("reset", (0,)), ("measure", (0,))])
    assert simulate(model).bases["Z"].ideal_counts == {"0": 2000}


def test_conditional_gate_feeds_forward_like_native_qiskit() -> None:
    # H → 測量 q0 → 如果 c0=1 就翻轉 q1 → 測量 q1：結果 c1 永遠等於 c0
    model = build(
        2,
        [("h", (0,)), ("measure", (0,)), ("x", (1,), {"condition": (0, 1)}), ("measure", (1,))],
    )
    native = QuantumCircuit(2, 2)
    native.h(0)
    native.measure(0, 0)
    with native.if_test((native.clbits[0], 1)):
        native.x(1)
    native.measure(1, 1)
    counts = simulate(model).bases["Z"].ideal_counts
    assert counts == native_counts(native)
    assert set(counts) == {"00", "11"}  # 沒有 01、10：回饋真的有發生


def test_x_basis_changes_only_the_terminal_measure() -> None:
    # 結尾的測量換成 X 基底：H|0> 在 X 基底一定是 0；中途的測量維持 Z（c0 還是 50/50）
    model = build(1, [("h", (0,)), ("measure", (0,))])
    res = simulate(model, bases=("Z", "X"))
    assert res.bases["X"].ideal_counts == {"0": 2000}
    assert len(res.bases["Z"].ideal_counts) == 2
    mid = build(2, [("h", (0,)), ("measure", (0,)), ("x", (1,), {"condition": (0, 1)}),
                    ("measure", (1,))])  # fmt: skip
    res = simulate(mid, bases=("X",))
    # q1 是結尾的測量→換 X 基底（H 之後）；q0 的測量在中途，仍是 Z，所以 c0 仍 50/50
    assert {k[-1] for k in res.bases["X"].ideal_counts} == {"0", "1"}


def test_without_explicit_measure_the_old_behaviour_is_unchanged() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    counts = simulate(model).bases["Z"].ideal_counts
    assert set(counts) == {"00", "11"}
    assert simulate(model).state_unavailable is None


def test_barrier_does_not_change_results_or_state() -> None:
    plain = build(2, [("h", (0,)), ("cx", (0, 1))])
    with_barrier = build(2, [("h", (0,)), ("barrier", (0, 1)), ("cx", (0, 1))])
    assert np.allclose(
        compute_statevector(plain.snapshot()), compute_statevector(with_barrier.snapshot())
    )


# ── 任意控制 MCX ─────────────────────────────────────
@pytest.mark.parametrize("controls", [2, 3, 4, 5])
def test_mcx_matches_native_for_any_number_of_controls(controls) -> None:
    n = controls + 2
    qubits = tuple(reversed(range(controls + 1)))  # 故意反過來：控制位元不是 0..k-1
    model = build(n, [("mcx", qubits)])
    native = QuantumCircuit(n)
    native.mcx(list(qubits[:-1]), qubits[-1])
    assert np.allclose(Operator(to_qiskit(model)).data, Operator(native).data, atol=1e-12)


def test_mcx_5_controls_gets_noise_after_lowering() -> None:
    model = build(6, [("x", (q,)) for q in range(5)] + [("mcx", tuple(range(6)))])
    exp = Experiment(bases=("Z",), shots=64, noise=NoiseProfile(True, 0.05, 0.05, 0.0))
    result = run_simulation(SimRequest(model.snapshot(), exp))
    assert result.fidelity is not None and result.fidelity < 0.999


def test_conditioned_three_qubit_gate_still_gets_noise() -> None:
    """條件裡的 CCX 也要被拆開，雜訊才套得上去（否則會默默沒有雜訊）。"""
    model = build(
        4,
        [
            ("x", (3,)), ("measure", (3,)), ("x", (0,)), ("x", (1,)),
            ("ccx", (0, 1, 2), {"condition": (3, 1)}),
            ("measure", (0,)), ("measure", (1,)), ("measure", (2,)),
        ],
    )  # fmt: skip
    ideal = simulate(model).bases["Z"].ideal_counts
    assert ideal == {"1111": 2000}  # c3=1 → CCX 執行 → q2 被翻轉
    noisy = simulate(model, noise=NoiseProfile(True, 0.0, 0.2, 0.0), shots=4000)
    counts = noisy.bases["Z"].noisy_counts
    assert counts is not None and counts.get("1111", 0) < 0.95 * 4000


def test_lowering_terminates_on_wide_barriers_and_control_flow() -> None:
    qc = QuantumCircuit(4, 1)
    qc.barrier(0, 1, 2, 3)
    qc.measure(0, 0)
    with qc.if_test((qc.clbits[0], 1)):
        qc.ccx(1, 2, 3)
    out = lower_for_noise(qc)
    names = [i.operation.name for i in out.data]
    assert "barrier" in names and "if_else" in names
    body = next(i.operation for i in out.data if i.operation.name == "if_else").blocks[0]
    assert all(i.operation.num_qubits <= 2 for i in body.data)


# ── QASM ────────────────────────────────────────────
FEEDBACK = [("h", (0,)), ("barrier", (0, 1)), ("measure", (0,)), ("reset", (1,)),
            ("x", (1,), {"condition": (0, 1)}), ("measure", (1,))]  # fmt: skip


def test_qasm3_roundtrip_keeps_measure_reset_barrier_and_condition() -> None:
    model = build(2, FEEDBACK)
    back = from_qasm(to_qasm3(model)).model
    sig = [(o.gate, o.qubits, o.clbits, o.condition) for o in back.operations]
    assert sig == [(o.gate, o.qubits, o.clbits, o.condition) for o in model.operations]
    assert simulate(back).bases["Z"].ideal_counts == simulate(model).bases["Z"].ideal_counts


def test_qasm3_roundtrip_keeps_a_conditional_reset() -> None:
    model = build(2, [("h", (0,)), ("x", (1,)), ("measure", (0,)),
                      ("reset", (1,), {"condition": (0, 1)}), ("measure", (1,))])  # fmt: skip
    back = from_qasm(to_qasm3(model)).model
    sig = [(o.gate, o.qubits, o.clbits, o.condition) for o in back.operations]
    assert sig == [(o.gate, o.qubits, o.clbits, o.condition) for o in model.operations]


@pytest.mark.parametrize("kind", ["composite", "matrix"])
def test_qasm3_export_of_a_conditional_custom_gate_can_be_read_back(kind) -> None:
    """自訂閘匯出時會拆成基本閘；放在條件裡也要拆，不然自己匯出的檔案自己讀不回來。"""
    model = build(3, [("h", (0,)), ("measure", (0,))])
    if kind == "composite":
        ops = [
            {"gate": "h", "qubits": [0], "params": []},
            {"gate": "cx", "qubits": [0, 1], "params": []},
        ]
        model.definitions["mine"] = {"kind": "composite", "num_qubits": 2, "operations": ops}
    else:
        bell = Operator.from_circuit(_bell_circuit()).data
        rows = [[[z.real, z.imag] for z in row] for row in bell]
        model.definitions["mine"] = {"kind": "matrix", "num_qubits": 2, "matrix": rows}
    model.operations.append(model.new_operation("custom:mine", (1, 2), None, condition=(0, 1)))
    model.operations += [model.new_operation("measure", (q,), None, clbits=(q,)) for q in (1, 2)]

    back = from_qasm(to_qasm3(model)).model

    assert all(o.condition == (0, 1) for o in back.operations[2:-2])
    # 000 有 1/2（條件不成立），100 與 111 各 1/4（介面順序；內部字串是反過來的）
    counts = simulate(back, shots=4000).bases["Z"].ideal_counts
    assert set(counts) == {"000", "001", "111"}
    assert counts["000"] == pytest.approx(2000, abs=250)
    assert counts["001"] == pytest.approx(1000, abs=200)


def _bell_circuit() -> QuantumCircuit:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    return qc


def test_qasm2_roundtrip_works_without_conditions() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1)), ("barrier", (0, 1)), ("measure", (0,)),
                      ("measure", (1,)), ("reset", (0,))])  # fmt: skip
    back = from_qasm(to_qasm2(model)).model
    assert [o.gate for o in back.operations] == [o.gate for o in model.operations]


def test_qasm2_cannot_express_a_single_bit_condition_and_says_so() -> None:
    model = build(2, FEEDBACK)
    with pytest.raises(QasmError, match="OpenQASM 2"):
        to_qasm2(model)


def test_qasm2_register_condition_on_one_bit_register_imports() -> None:
    text = ('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncreg c[1];\n'
            "measure q[0] -> c[0];\nif(c==1) x q[1];\n")  # fmt: skip
    model = from_qasm(text).model
    assert model.operations[1].condition == (0, 1)


def test_unsupported_conditions_are_reported_not_dropped() -> None:
    text = ('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncreg c[2];\n'
            "measure q[0] -> c[0];\nif(c==3) x q[1];\n")  # fmt: skip
    with pytest.raises(QasmError, match="單一古典位元"):
        from_qasm(text)


def test_mcx_with_many_controls_roundtrips_through_qasm3() -> None:
    model = build(6, [("mcx", (0, 1, 2, 3, 4, 5))])
    back = from_qasm(to_qasm3(model)).model
    assert [o.gate for o in back.operations] == ["mcx"]
    assert len(back.operations[0].qubits) == 6
    assert np.allclose(Operator(to_qiskit(back)).data, Operator(to_qiskit(model)).data)


@pytest.mark.parametrize("export", [to_qasm2, to_qasm3])
def test_mcx_gates_of_different_sizes_can_be_read_back(export) -> None:
    """QASM 的 gate 名稱不分位元數：大小不同的 mcx 要各有名稱，否則第二個會變成讀不回來的 mcx_0。"""
    model = build(6, [("c3x", (0, 1, 2, 3)), ("mcx", (0, 1, 2, 3, 4)), ("mcx", (5, 4, 3, 2, 1, 0))])
    text = export(model)
    back = from_qasm(text).model
    assert [(o.gate, o.qubits) for o in back.operations] == [
        (o.gate, o.qubits) for o in model.operations
    ]
    assert text == export(model)  # 名稱不能帶記憶體位址，同一個電路每次匯出都一樣


# ── 產生的程式碼：可以獨立執行，數字和程式內完全相同 ──
@pytest.mark.parametrize("noise_on", [False, True])
@pytest.mark.parametrize(
    "ops",
    [
        [("reset", (0,))],
        [("x", (0,), {"condition": (1, 0)})],
        [("h", (0,)), ("measure", (0,)), ("reset", (1,)), ("x", (1,), {"condition": (0, 1)}),
         ("ccx", (0, 1, 2), {"condition": (0, 1)}), ("barrier", (0, 1, 2)),
         ("measure", (1,)), ("measure", (2,))],
    ],
    ids=["reset", "automatic-measure", "feedback"],
)  # fmt: skip
def test_generated_code_for_measure_reset_if_matches_the_app(tmp_path, noise_on, ops) -> None:
    model = build(3, ops)
    exp = Experiment(
        bases=("Z", "X"), shots=2048, seed=SEED, noise=NoiseProfile(noise_on, 0.01, 0.05, 0.03)
    )
    script = tmp_path / "generated.py"
    script.write_text(generate_qiskit_code(model, exp), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True, text=True, encoding="utf-8", timeout=180,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))
    app = run_simulation(SimRequest(model.snapshot(), exp))
    for basis in ("Z", "X"):
        assert produced["bases"][basis]["ideal_counts"] == app.bases[basis].ideal_counts
        if noise_on:
            assert produced["bases"][basis]["noisy_counts"] == app.bases[basis].noisy_counts
    assert "fidelity" not in produced  # 有中途測量，沒有純態，也就沒有保真度
    assert app.fidelity is None


def test_generated_code_with_terminal_measures_only_still_reports_fidelity(tmp_path) -> None:
    model = build(
        2, [("h", (0,)), ("cx", (0, 1)), ("measure", (0,)), ("measure", (1,)), ("barrier", (0, 1))]
    )
    exp = Experiment(bases=("Z",), shots=512, seed=SEED, noise=NoiseProfile(True, 0.01, 0.05, 0.0))
    script = tmp_path / "g.py"
    script.write_text(generate_qiskit_code(model, exp), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True, text=True, encoding="utf-8", timeout=180,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))
    app = run_simulation(SimRequest(model.snapshot(), exp))
    assert app.fidelity is not None
    assert produced["fidelity"] == pytest.approx(app.fidelity, abs=1e-12)


# ── 條件閘作用在未被測量的量子位元（Aer enable_truncation 迴歸） ──
@pytest.mark.parametrize("backend", ["aer", "aer_mps"])
@pytest.mark.parametrize("noise_on", [False, True])
def test_conditional_gate_on_unmeasured_qubit_simulates_without_aer_truncation_error(
    backend: str, noise_on: bool
) -> None:
    """條件閘只作用在沒有測量的位元時，Aer 預設的 enable_truncation 會誤刪 mark/jump 而報錯。"""
    model = build(
        2,
        [
            ("h", (1,)),
            ("x", (0,), {"condition": (0, 1)}),
            ("measure", (1,), {"clbits": (1,)}),
        ],
    )
    exp = Experiment(
        bases=("Z",),
        shots=200,
        seed=SEED,
        noise=NoiseProfile(noise_on, 0.01, 0.05, 0.03),
        backend=backend,
    )
    result = run_simulation(SimRequest(model.snapshot(), exp))
    counts = result.bases["Z"].ideal_counts
    assert sum(counts.values()) == 200
    assert set(counts) <= {"00", "10"}


def test_conditional_multi_qubit_gate_on_unmeasured_qubits_with_sparse_clbits() -> None:
    """多條件閘＋高位元編號古典位元＋部分測量（重現 unordered_map::at）。"""
    model = build(
        4,
        [
            ("cswap", (2, 0, 3), {"condition": (0, 1)}),
            ("measure", (1,), {"clbits": (5,)}),
            ("h", (3,)),
            ("x", (1,), {"condition": (2, 0)}),
        ],
    )
    exp = Experiment(bases=("Z", "X"), shots=100, seed=SEED, noise=NoiseProfile(False))
    result = run_simulation(SimRequest(model.snapshot(), exp))
    assert sum(result.bases["Z"].ideal_counts.values()) == 100
    assert sum(result.bases["X"].ideal_counts.values()) == 100


def test_mps_truncation_check_handles_conditional_gate_on_unmeasured_qubit() -> None:
    from qcs.core.sim.backends import mps_options
    from qcs.core.sim.truncation import estimate_mps_fidelity

    model = build(
        2,
        [
            ("h", (1,)),
            ("x", (0,), {"condition": (0, 1)}),
            ("measure", (1,), {"clbits": (1,)}),
        ],
    )
    exp = Experiment(bases=("Z",), shots=4, seed=SEED, noise=NoiseProfile(False), backend="aer_mps")
    fid = estimate_mps_fidelity(SimRequest(model.snapshot(), exp), mps_options())
    assert fid.ideal == pytest.approx(1.0)


def test_generated_code_for_conditional_unmeasured_qubit_runs_cleanly(tmp_path) -> None:
    model = build(
        2,
        [
            ("h", (1,)),
            ("x", (0,), {"condition": (0, 1)}),
            ("measure", (1,), {"clbits": (1,)}),
        ],
    )
    exp = Experiment(bases=("Z",), shots=100, seed=SEED, noise=NoiseProfile(False))
    script = tmp_path / "cond_unmeasured.py"
    script.write_text(generate_qiskit_code(model, exp), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True, text=True, encoding="utf-8", timeout=180,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))
    app = run_simulation(SimRequest(model.snapshot(), exp))
    assert produced["bases"]["Z"]["ideal_counts"] == app.bases["Z"].ideal_counts


# ── 失敗才重跑：本來能跑的電路，計數和原生 Qiskit 逐項相同 ──
ISSUE = [
    ("h", (1,)),
    ("measure", (1,), {"clbits": (1,)}),
    ("x", (0,), {"condition": (1, 1)}),
    ("h", (1,)),
    ("measure", (1,), {"clbits": (1,)}),
]
UNMEASURED_BIT = [("measure", (1,), {"clbits": (1,)}), ("x", (0,), {"condition": (0, 1)})]
# 原本就能執行，而且關掉截斷的話，同一個種子的計數會不同
ALREADY_WORKED = [
    ("h", (1,)),
    ("measure", (1,), {"clbits": (1,)}),
    ("x", (1,), {"condition": (1, 1)}),
    ("h", (1,)),
    ("measure", (0,), {"clbits": (0,)}),
]
NOISE = NoiseProfile(True, 0.01, 0.05, 0.03)


def native_sampled(model: CircuitModel, basis: str, noisy: bool, **options) -> dict[str, int]:
    """直接用原生 Qiskit 取樣（X 基底的 H 也套雜訊），不經過本程式的後端。"""
    from qiskit_aer.noise import NoiseModel, ReadoutError, depolarizing_error

    qc = to_qiskit(model, basis=basis)
    if noisy:
        noise = NoiseModel()
        noise.add_all_qubit_quantum_error(depolarizing_error(0.01, 1), ["h", "x"])
        noise.add_all_qubit_readout_error(ReadoutError([[0.97, 0.03], [0.03, 0.97]]))
        options["noise_model"] = noise
    sim = AerSimulator(**options)
    run = sim.run(transpile(qc, sim, optimization_level=0), shots=200, seed_simulator=SEED)
    result = run.result()
    assert result.success, result.status
    return {k.replace(" ", ""): v for k, v in result.get_counts().items()}


@pytest.mark.parametrize("noisy", [False, True])
@pytest.mark.parametrize("ops", [ISSUE, UNMEASURED_BIT], ids=["issue", "unmeasured_bit"])
def test_circuit_aer_cannot_load_runs_with_truncation_off(ops, noisy) -> None:
    model = build(2, ops)
    result = simulate(model, bases=("Z", "X"), shots=200, noise=NOISE if noisy else None)
    for basis, br in result.bases.items():
        got = br.noisy_counts if noisy else br.ideal_counts
        assert got == native_sampled(model, basis, noisy, enable_truncation=False), basis


@pytest.mark.parametrize("noisy", [False, True])
def test_conditional_circuit_that_already_ran_keeps_its_counts(noisy) -> None:
    model = build(2, ALREADY_WORKED)
    result = simulate(model, shots=200, noise=NOISE if noisy else None)
    br = result.bases["Z"]
    got = br.noisy_counts if noisy else br.ideal_counts
    assert got == native_sampled(model, "Z", noisy)
    assert got != native_sampled(model, "Z", noisy, enable_truncation=False)


def test_comparison_runs_the_circuit_aer_cannot_load() -> None:
    from qcs.core.sim.compare import CompareEntry, run_comparison

    model = build(2, ISSUE)
    exp = Experiment(bases=("Z",), shots=200, seed=SEED, noise=NoiseProfile(False))
    result = run_comparison(
        SimRequest(model.snapshot(), exp), [CompareEntry("noisy", NOISE)], "ideal"
    )
    assert result.rows[0].counts["Z"] == native_sampled(model, "Z", False, enable_truncation=False)


@pytest.mark.parametrize("backend", ["aer", "aer_mps"])
def test_failure_after_the_rerun_says_what_aer_reported(backend, monkeypatch) -> None:
    from types import SimpleNamespace

    from qcs.app.errors import explain
    from qcs.core.sim.backends import SimulationFailed

    calls = []

    def fail(self, *args, **kwargs):
        calls.append(kwargs.get("enable_truncation", True))
        failed = SimpleNamespace(success=False, status="ERROR: boom", get_counts=list)
        return SimpleNamespace(result=lambda: failed)

    monkeypatch.setattr(AerSimulator, "run", fail)
    exp = Experiment(bases=("Z",), shots=10, noise=NoiseProfile(False), backend=backend)
    with pytest.raises(SimulationFailed, match="boom") as caught:
        run_simulation(SimRequest(build(2, ISSUE).snapshot(), exp))
    assert calls == [True, False]  # 只重跑一次
    assert "boom" in explain(caught.value).message


@pytest.mark.parametrize("ops", [ISSUE, ALREADY_WORKED], ids=["issue", "already_worked"])
def test_generated_code_reruns_only_like_the_app(tmp_path, ops) -> None:
    model = build(2, ops)
    exp = Experiment(bases=("Z", "X"), shots=200, seed=SEED, noise=NOISE)
    script = tmp_path / "rerun.py"
    script.write_text(generate_qiskit_code(model, exp), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True, text=True, encoding="utf-8", timeout=180,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))
    app = run_simulation(SimRequest(model.snapshot(), exp))
    for basis, br in app.bases.items():
        assert produced["bases"][basis]["ideal_counts"] == br.ideal_counts
        assert produced["bases"][basis]["noisy_counts"] == br.noisy_counts
