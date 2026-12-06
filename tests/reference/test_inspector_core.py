"""電路檢視器核心的數學驗證：逐步的量子態、布洛赫向量、相位、前後比較、理想／雜訊。

基準全部來自 Qiskit（Statevector、DensityMatrix、partial_trace、Aer）或可推導的解析值。
"""

from __future__ import annotations

import math
import random

import numpy as np
import pytest
from qiskit import QuantumCircuit
from qiskit.quantum_info import DensityMatrix, Statevector, partial_trace, state_fidelity

from qcs.core.analysis.bloch import bloch_vectors as legacy_bloch_vectors
from qcs.core.convert import to_qiskit
from qcs.core.inspector import NOISY, build_timeline, compare_states, execution_order, metrics
from qcs.core.inspector import timeline as tl
from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.sim import SimRequest, compute_statevector, run_simulation

pytestmark = pytest.mark.reference

ATOL = 1e-10


def build(n: int, ops: list[tuple]) -> CircuitModel:
    model = CircuitModel(num_qubits=n)
    for item in ops:
        gate, qubits, *rest = item
        params = tuple(rest[0]) if rest else None
        model.operations.append(model.new_operation(gate, tuple(qubits), params))
    return model


def equal_up_to_phase(a: np.ndarray, b: np.ndarray) -> bool:
    return abs(abs(np.vdot(a, b)) - 1.0) < 1e-9


def random_model(rng: random.Random, n: int, count: int, pin_columns: bool = False) -> CircuitModel:
    one = ["h", "x", "y", "z", "s", "t", "sx"]
    model = CircuitModel(num_qubits=n)
    for _ in range(count):
        kind = rng.random()
        if kind < 0.45:
            op = model.new_operation(rng.choice(one), (rng.randrange(n),))
        elif kind < 0.65:
            op = model.new_operation(
                rng.choice(["rx", "ry", "rz", "p"]),
                (rng.randrange(n),),
                (f"{rng.uniform(-3, 3):.4f}",),
            )
        elif kind < 0.95 and n >= 2:
            a, b = rng.sample(range(n), 2)
            op = model.new_operation(rng.choice(["cx", "cz", "swap", "cy"]), (a, b))
        elif n >= 3:
            a, b, c = rng.sample(range(n), 3)
            op = model.new_operation("ccx", (a, b, c))
        else:
            continue
        if pin_columns and rng.random() < 0.2:
            op = type(op)(
                op.id, op.gate, op.qubits, op.params, op.clbits, op.condition, rng.randrange(0, 6)
            )
        model.operations.append(op)
    return model


# ── 步驟順序 ───────────────────────────────────────────
@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize("pin", [False, True])
def test_final_step_equals_full_statevector(seed: int, pin: bool) -> None:
    rng = random.Random(seed)
    model = random_model(rng, rng.choice([2, 3, 4, 5]), 25, pin_columns=pin)
    t = build_timeline(model.snapshot())
    full = compute_statevector(model.snapshot())
    assert full is not None
    assert t.last_step == len(model.operations)
    assert equal_up_to_phase(t.state(t.num_steps), full)
    assert np.allclose(t.state(t.num_steps), full, atol=1e-12)  # 連全域相位也一致


@pytest.mark.parametrize("seed", range(6))
def test_column_prefix_equals_circuit_of_those_columns(seed: int) -> None:
    """點畫布第 c 欄之後 = 只執行欄位 ≤ c 的閘（和寫入順序無關）。"""
    rng = random.Random(100 + seed)
    model = random_model(rng, 4, 20, pin_columns=True)
    t = build_timeline(model.snapshot())
    for column in range(0, max(s.column for s in t.steps) + 1):
        step = t.step_after_column(column)
        kept = [op for op, s in zip(model.operations, _columns(model), strict=True) if s <= column]
        sub = CircuitModel(num_qubits=model.num_qubits, operations=kept, next_id=model.next_id)
        want = Statevector(to_qiskit(sub, for_state=True)).data
        assert np.allclose(t.state(step), want, atol=1e-12), (seed, column)


def _columns(model: CircuitModel) -> list[int]:
    from qcs.core.model.layout import compute_columns

    return compute_columns(model.operations)


def test_execution_order_respects_wire_dependencies() -> None:
    model = build(3, [("h", (0,)), ("cx", (0, 2)), ("x", (1,)), ("z", (0,))])
    order = execution_order(model)
    pos = {i: k for k, i in enumerate(order)}
    assert pos[0] < pos[1] < pos[3]  # q0 上的先後不能顛倒
    assert pos[1] < pos[2]  # cx(0,2) 的範圍蓋住 q1，x(q1) 在它之後


def test_step_lookup_by_op_and_initial_state() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    t = build_timeline(model.snapshot())
    assert t.step_of_op(model.operations[1].id) == 2
    assert t.step_of_op(999) is None
    assert np.allclose(t.state(0), [1, 0, 0, 0])
    assert t.step_after_column(-1) == 0


# ── 單閘的布洛赫向量（解析值）──────────────────────────
S2 = 1 / math.sqrt(2)


@pytest.mark.parametrize(
    ("ops", "expect"),
    [
        ([("h", (0,))], (1, 0, 0)),
        ([("x", (0,))], (0, 0, -1)),
        ([("h", (0,)), ("z", (0,))], (-1, 0, 0)),
        ([("h", (0,)), ("s", (0,))], (0, 1, 0)),
        ([("h", (0,)), ("t", (0,))], (S2, S2, 0)),
        ([("h", (0,)), ("y", (0,))], (-1, 0, 0)),
        ([("rx", (0,), ["pi/2"])], (0, -1, 0)),
        ([("ry", (0,), ["pi/2"])], (1, 0, 0)),
        ([("h", (0,)), ("rz", (0,), ["pi/2"])], (0, 1, 0)),
    ],
)
def test_single_gate_bloch_vectors(ops, expect) -> None:
    t = build_timeline(build(1, ops).snapshot())
    got = t.snapshot(t.num_steps).bloch[0]
    assert np.allclose(got, expect, atol=ATOL)
    assert math.isclose(np.linalg.norm(got), 1.0, abs_tol=ATOL)  # 純態長度是 1


def test_bloch_matches_legacy_implementation_and_qiskit_density_matrix() -> None:
    rng = random.Random(5)
    model = random_model(rng, 4, 30)
    t = build_timeline(model.snapshot())
    vec = t.state(t.num_steps)
    assert np.allclose(metrics.bloch_vectors(vec), legacy_bloch_vectors(vec), atol=1e-12)
    rho = DensityMatrix(vec)
    for q in range(4):
        red = partial_trace(rho, [i for i in range(4) if i != q]).data
        assert np.allclose(metrics.reduced_qubit(vec, q), red, atol=1e-12)
        assert np.allclose(metrics.reduced_qubit(rho.data, q), red, atol=1e-12)
    assert np.allclose(metrics.bloch_vectors(rho.data), metrics.bloch_vectors(vec), atol=1e-12)


@pytest.mark.parametrize("gate", ["swap", "cz", "cx"])
def test_two_qubit_gates_match_qiskit(gate: str) -> None:
    ops = [("h", (0,)), ("ry", (1,), ["0.9"]), (gate, (0, 1))]
    t = build_timeline(build(2, ops).snapshot())
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.ry(0.9, 1)
    getattr(qc, gate)(0, 1)
    assert np.allclose(t.state(3), Statevector(qc).data, atol=ATOL)


# ── 糾纏：約化態是混合態 ───────────────────────────────
def test_bell_state_reduced_qubits_are_maximally_mixed() -> None:
    t = build_timeline(build(2, [("h", (0,)), ("cx", (0, 1))]).snapshot())
    snap = t.snapshot(2)
    assert snap.pure and snap.purity == pytest.approx(1.0)
    for vec in snap.bloch:
        assert np.allclose(vec, 0, atol=ATOL)  # 長度 0，沒有被強制正規化
        assert metrics.bloch_azimuth(vec) is None  # 方位角沒有定義
    assert np.allclose(metrics.reduced_qubit(snap.state, 0), np.eye(2) / 2, atol=ATOL)


def test_ghz_each_qubit_is_maximally_mixed_and_probabilities() -> None:
    t = build_timeline(build(3, [("h", (0,)), ("cx", (0, 1)), ("cx", (1, 2))]).snapshot())
    snap = t.snapshot(3)
    assert all(np.linalg.norm(v) < 1e-10 for v in snap.bloch)
    assert np.allclose(snap.probabilities[[0, 7]], 0.5)
    assert snap.probabilities.sum() == pytest.approx(1.0)


def test_partially_entangled_bloch_length() -> None:
    """ry(θ) 後做 CNOT：q0 的 |r| = |cos θ|（解析值）。"""
    theta = 0.8
    t = build_timeline(build(2, [("ry", (0,), [str(theta)]), ("cx", (0, 1))]).snapshot())
    r = np.linalg.norm(t.snapshot(2).bloch[0])
    assert r == pytest.approx(abs(math.cos(theta)), abs=ATOL)


# ── 相位 ───────────────────────────────────────────────
def test_global_phase_is_not_observable() -> None:
    a = build_timeline(build(1, [("h", (0,)), ("rz", (0,), ["1.1"])]).snapshot())
    b = build_timeline(build(1, [("h", (0,)), ("p", (0,), ["1.1"])]).snapshot())
    # rz 與 p 只差一個全域相位 e^{-iφ/2}
    assert not np.allclose(a.state(2), b.state(2))
    assert np.allclose(a.snapshot(2).phases, b.snapshot(2).phases, atol=ATOL)
    delta = metrics.common_phase_difference(a.state(2), b.state(2))[0]
    assert all(abs(d) < 1e-9 for d in delta if d is not None)
    assert metrics.compare_states(a.state(2), b.state(2)).fidelity == pytest.approx(1.0)


def test_relative_phase_values_and_wrapping() -> None:
    plus = np.array([1, 1]) * S2
    assert metrics.relative_phases(plus) == [0.0, 0.0]
    z = np.array([1, -1]) * S2
    assert metrics.relative_phases(z)[1] == pytest.approx(math.pi)
    # 整體相位不影響
    assert metrics.relative_phases(z * np.exp(0.7j))[1] == pytest.approx(math.pi)
    # (−π, π]：−3π/2 折成 π/2
    assert metrics.wrap_pi(-1.5 * math.pi) == pytest.approx(0.5 * math.pi)
    assert metrics.wrap_pi(-math.pi) == pytest.approx(math.pi)
    assert metrics.wrap_pi(3 * math.pi) == pytest.approx(math.pi)


def test_zero_amplitude_has_undefined_phase_not_zero() -> None:
    phases = metrics.relative_phases(np.array([1, 0, 0, 0], dtype=complex))
    assert phases == [0.0, None, None, None]
    # 1e-12 的雜訊振幅也不給任意的角度
    noisy = np.array([1, 1e-12j, 0, 0])
    assert metrics.relative_phases(noisy)[1] is None


def test_phase_difference_of_z_on_plus() -> None:
    t = build_timeline(build(1, [("h", (0,)), ("z", (0,))]).snapshot())
    d = t.before_after(2)
    assert d.phase_diff[0] == pytest.approx(0.0, abs=ATOL)
    assert d.phase_diff[1] == pytest.approx(math.pi)
    assert d.probability_diff == pytest.approx([0, 0], abs=ATOL)  # 機率完全沒變，只有相位變
    assert d.bloch_shift[0] == pytest.approx(2.0)  # 從 +x 到 −x


def test_phase_difference_undefined_without_common_basis_state() -> None:
    t = build_timeline(build(1, [("x", (0,))]).snapshot())
    d = t.before_after(1)
    assert d.phase_diff is None and d.phase_reference is None
    assert d.phase_before == [0.0, None] and d.phase_after == [None, 0.0]


def test_phase_none_for_mixed_state() -> None:
    assert metrics.relative_phases(np.eye(2) / 2) is None
    assert metrics.common_phase_difference(np.eye(2) / 2, np.array([1, 0])) == (None, None)


# ── 前後比較 ───────────────────────────────────────────
def test_before_after_matches_qiskit_definitions() -> None:
    model = build(2, [("h", (0,)), ("ry", (1,), ["0.4"]), ("cx", (0, 1))])
    t = build_timeline(model.snapshot())
    d = t.before_after(3)
    before, after = Statevector(t.state(2)), Statevector(t.state(3))
    assert d.fidelity == pytest.approx(state_fidelity(before, after), abs=1e-10)
    assert d.tvd == pytest.approx(
        0.5 * np.abs(after.probabilities() - before.probabilities()).sum(), abs=ATOL
    )
    assert d.purity_diff == pytest.approx(0.0, abs=ATOL)
    assert t.before_after(0) is None  # 第 0 步沒有「前」


def test_before_after_bloch_diff_is_vector_difference() -> None:
    t = build_timeline(build(1, [("h", (0,)), ("s", (0,))]).snapshot())
    d = t.before_after(2)
    assert np.allclose(d.bloch_diff[0], np.array([0, 1, 0]) - np.array([1, 0, 0]), atol=ATOL)
    assert d.azimuth_diff[0] == pytest.approx(math.pi / 2)


def test_entangling_gate_changes_purity_of_one_qubit() -> None:
    t = build_timeline(build(2, [("h", (0,)), ("cx", (0, 1))]).snapshot())
    # 全域純度不變（幺正），但每個位元的 |r| 從 1 掉到 0
    d = t.before_after(2)
    assert d.purity_diff == pytest.approx(0.0, abs=ATOL)
    assert d.bloch_shift[0] == pytest.approx(1.0)


# ── 測量與重置：整體態 ─────────────────────────────────
def test_mid_circuit_measure_is_dephasing_ensemble() -> None:
    model = build(1, [("h", (0,)), ("measure", (0,)), ("h", (0,))])
    t = build_timeline(model.snapshot())
    after_measure = t.snapshot(2)
    assert not after_measure.pure
    assert after_measure.purity == pytest.approx(0.5)
    assert np.allclose(after_measure.probabilities, [0.5, 0.5])
    assert np.allclose(after_measure.state, np.eye(2) / 2)
    # 再做 H：完全混合態不變（沒有干涉）
    assert np.allclose(t.state(3), np.eye(2) / 2)
    assert metrics.relative_phases(t.state(2)) is None
    # 對照 Qiskit：不做測量的話會回到 |0⟩
    assert t.snapshot(1).pure


def test_reset_gives_zero_state() -> None:
    t = build_timeline(build(2, [("h", (0,)), ("cx", (0, 1)), ("reset", (0,))]).snapshot())
    # reset q0 之後：q0 在 |0⟩，q1 是完全混合
    want = np.kron(np.eye(2) / 2, np.diag([1, 0]))
    assert np.allclose(t.state(3), want, atol=ATOL)


def test_unsupported_condition_blocks_following_steps() -> None:
    """古典位元太多、沒辦法分支時，條件閘那一步起沒有狀態（有白話原因）。"""
    from qcs.core.inspector import branching

    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("h", (0,)))
    for c in range(branching.MAX_BRANCH_CLBITS + 1):
        model.operations.append(model.new_operation("measure", (0,), clbits=(c,)))
    model.operations.append(model.new_operation("x", (0,), condition=(0, 1)))
    model.operations.append(model.new_operation("z", (0,)))
    t = build_timeline(model.snapshot())
    first_condition = 1 + (branching.MAX_BRANCH_CLBITS + 1) + 1  # h、全部的測量、然後是條件閘
    assert t.last_step == first_condition - 1 and t.blocked_reason == "condition"
    assert t.snapshot(t.last_step) is not None and t.snapshot(first_condition) is None
    assert t.before_after(first_condition) is None


def test_too_many_qubits_is_rejected() -> None:
    with pytest.raises(ValueError, match="最多支援"):
        build_timeline(CircuitModel(num_qubits=tl.MAX_IDEAL_QUBITS + 1).snapshot())


def test_barrier_is_a_step_but_does_not_change_state() -> None:
    t = build_timeline(build(2, [("h", (0,)), ("barrier", (0, 1)), ("x", (1,))]).snapshot())
    assert np.allclose(t.state(1), t.state(2))
    assert not t.steps[1].changes_state


# ── 檢查點（大電路不存全部的狀態）──────────────────────
def test_checkpointed_store_equals_full_store(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = random.Random(3)
    model = random_model(rng, 5, 40)
    full = build_timeline(model.snapshot())
    monkeypatch.setattr(tl, "STATE_BUDGET_BYTES", 2 * (2**5) * 16)  # 只夠存 2 個態
    cp = build_timeline(model.snapshot())
    assert cp.ideal_store.stride > 10
    assert len(cp.ideal_store.kept) < 8
    for k in (0, 1, 7, 19, 33, full.num_steps):
        assert np.allclose(cp.state(k), full.state(k), atol=1e-12), k
    assert cp.nbytes() < full.nbytes()


def test_snapshot_cache_is_bounded() -> None:
    model = build(1, [("h", (0,))] * 100)
    t = build_timeline(model.snapshot())
    for k in range(t.num_steps + 1):
        t.snapshot(k)
    assert len(t._snapshots) <= tl.SNAPSHOT_CACHE
    assert t.snapshot(5) is t.snapshot(5)


def test_cancelled_build_raises() -> None:
    model = build(2, [("h", (0,))] * 5)
    with pytest.raises(tl.TimelineCancelled):
        build_timeline(model.snapshot(), cancelled=lambda: True)


# ── 雜訊 ───────────────────────────────────────────────
def noisy_experiment(p1: float, p2: float = 0.0) -> Experiment:
    return Experiment(shots=64, noise=NoiseProfile(enabled=True, p1=p1, p2=p2))


def test_noisy_final_step_matches_run_simulation_density_matrix() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    exp = noisy_experiment(0.01, 0.05)
    res = run_simulation(SimRequest(model.snapshot(), exp))
    t = build_timeline(model.snapshot(), exp.noise)
    assert np.abs(t.state(2, NOISY) - res.density_matrix).max() < 1e-12
    f = t.ideal_vs_noisy(2).fidelity
    assert f == pytest.approx(res.fidelity, abs=1e-12)


def test_noisy_matches_run_simulation_with_lowered_gates() -> None:
    """3 位元閘（ccx）、CH、iSWAP 在雜訊路徑會被拆開／換成矩陣閘：逐步的結果必須一樣。"""
    model = build(
        3, [("h", (0,)), ("h", (1,)), ("ccx", (0, 1, 2)), ("ch", (0, 2)), ("iswap", (1, 2))]
    )
    exp = noisy_experiment(0.02, 0.04)
    res = run_simulation(SimRequest(model.snapshot(), exp))
    t = build_timeline(model.snapshot(), exp.noise)
    assert np.abs(t.state(t.num_steps, NOISY) - res.density_matrix).max() < 1e-12


def test_depolarizing_shrinks_bloch_vector_analytically() -> None:
    """去極化 ρ → (1−p)ρ + pI/2：|r| 縮成 (1−p)。H 之後 r = (1,0,0) → (1−p, 0, 0)。"""
    p = 0.1
    t = build_timeline(build(1, [("h", (0,))]).snapshot(), noisy_experiment(p).noise)
    noisy = t.snapshot(1, NOISY)
    assert noisy.bloch[0] == pytest.approx((1 - p, 0, 0), abs=1e-10)
    assert not noisy.pure
    # 純度 (1 + |r|²)/2 與保真度 ⟨ψ|ρ|ψ⟩ = (1 + (1−p))/2
    assert noisy.purity == pytest.approx((1 + (1 - p) ** 2) / 2, abs=1e-10)
    d = t.ideal_vs_noisy(1)
    assert d.fidelity == pytest.approx(1 - p / 2, abs=1e-10)
    assert d.purity_diff == pytest.approx(noisy.purity - 1.0, abs=1e-10)
    # 解析機率：H|0⟩ 的 Z 機率本來就是 50/50，去極化不改變
    assert d.tvd == pytest.approx(0.0, abs=1e-10)
    assert d.phase_diff is None  # 混合態沒有相位


def test_noisy_initial_state_is_noise_free() -> None:
    t = build_timeline(build(1, [("x", (0,))]).snapshot(), noisy_experiment(0.5).noise)
    assert np.allclose(t.state(0, NOISY), np.diag([1, 0]))


def test_noisy_tvd_matches_probability_definition() -> None:
    """x 閘後的去極化：P(1) = 1 − p/2；TVD = p/2。"""
    p = 0.2
    t = build_timeline(build(1, [("x", (0,))]).snapshot(), noisy_experiment(p).noise)
    d = t.ideal_vs_noisy(1)
    assert d.tvd == pytest.approx(p / 2, abs=1e-10)
    assert np.allclose(t.snapshot(1, NOISY).probabilities, [p / 2, 1 - p / 2], atol=1e-10)


def test_noise_off_has_no_noisy_states() -> None:
    t = build_timeline(build(1, [("h", (0,))]).snapshot(), NoiseProfile(enabled=False))
    assert not t.has_noisy and t.noisy_reason == "off"
    assert t.snapshot(1, NOISY) is None and t.ideal_vs_noisy(1) is None


def test_noisy_too_many_qubits_is_unavailable_not_error() -> None:
    model = CircuitModel(num_qubits=tl.MAX_NOISY_QUBITS + 1)
    model.operations.append(model.new_operation("h", (0,)))
    t = build_timeline(model.snapshot(), noisy_experiment(0.01).noise)
    assert t.noisy_reason == "size" and t.snapshot(1) is not None


def test_noisy_measure_is_ensemble_and_does_not_get_gate_noise() -> None:
    model = build(1, [("h", (0,)), ("measure", (0,))])
    t = build_timeline(model.snapshot(), NoiseProfile(enabled=True, p1=0.1))
    # p1=0.1 只套在 h 上；measure 之後完全去相干
    rho = t.state(2, NOISY)
    assert np.allclose(rho, np.diag(np.diag(rho)), atol=1e-12)


def test_density_matrix_inputs_are_valid_states_every_step() -> None:
    rng = random.Random(11)
    model = random_model(rng, 3, 12)
    t = build_timeline(model.snapshot(), noisy_experiment(0.02, 0.03).noise)
    for k in range(t.num_steps + 1):
        rho = t.state(k, NOISY)
        assert np.trace(rho).real == pytest.approx(1.0, abs=1e-10)
        assert np.allclose(rho, rho.conj().T, atol=1e-10)
        assert np.linalg.eigvalsh(rho).min() > -1e-10
        assert 1 / 8 - 1e-9 <= t.snapshot(k, NOISY).purity <= 1 + 1e-9


def test_compare_states_symmetry_and_identity() -> None:
    rng = random.Random(2)
    t = build_timeline(random_model(rng, 3, 10).snapshot())
    s = t.state(t.num_steps)
    d = compare_states(s, s)
    assert (
        d.fidelity == pytest.approx(1.0)
        and d.tvd == 0
        and d.trace_distance == pytest.approx(0, abs=1e-7)
    )
    assert all(abs(x) < 1e-12 for x in d.bloch_shift)
    assert all(abs(x) < 1e-9 for x in d.phase_diff if x is not None)


# ── 動畫用的向量內插 ───────────────────────────────────
def test_interpolate_bloch_stays_on_sphere_between_pure_states() -> None:
    a, b = (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
    assert metrics.interpolate_bloch(a, b, 0.0) == pytest.approx(a)
    assert metrics.interpolate_bloch(a, b, 1.0) == pytest.approx(b)
    for t in np.linspace(0, 1, 11):
        v = metrics.interpolate_bloch(a, b, float(t))
        assert np.linalg.norm(v) == pytest.approx(1.0, abs=1e-12)  # 沿大圓，不穿過球內
    mid = metrics.interpolate_bloch(a, b, 0.5)
    assert mid == pytest.approx((S2, 0.0, S2))


def test_interpolate_bloch_opposite_and_mixed_endpoints() -> None:
    v = metrics.interpolate_bloch((0, 0, 1), (0, 0, -1), 0.5)
    assert np.linalg.norm(v) == pytest.approx(1.0) and abs(v[2]) < 1e-9  # 繞過去，不是穿過球心
    assert metrics.interpolate_bloch((0, 0, 0), (1, 0, 0), 0.25) == pytest.approx((0.25, 0, 0))
    assert metrics.interpolate_bloch((0, 0, 1), (0, 0, 1), 0.3) == pytest.approx((0, 0, 1))
    # 長度線性變化
    r = np.linalg.norm(metrics.interpolate_bloch((0, 0, 1), (0, 0.5, 0), 0.5))
    assert r == pytest.approx(0.75, abs=1e-12)


# ── 大電路：純態的前後比較不能建 4ⁿ 的密度矩陣 ─────────────
def test_pure_before_after_never_builds_a_density_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    from qcs.core import analysis
    from qcs.core.analysis import info

    def boom(*_a, **_k):
        raise AssertionError("純態的比較不該建密度矩陣")

    model = random_model(random.Random(9), 13, 12)
    t = build_timeline(model.snapshot())
    monkeypatch.setattr(info, "as_density", boom)
    monkeypatch.setattr(analysis, "as_density", boom, raising=False)
    d = t.before_after(t.num_steps)
    assert 0.0 <= d.fidelity <= 1.0
    assert d.trace_distance == pytest.approx(math.sqrt(1 - d.fidelity), abs=1e-7)
    assert t.before_after(t.num_steps) is d  # 同一步第二次是快取（同一個物件）


def test_pure_closed_forms_match_qiskit_density_definitions() -> None:
    from qiskit.quantum_info import DensityMatrix, state_fidelity

    rng = random.Random(4)
    t = build_timeline(random_model(rng, 4, 20).snapshot())
    for step in range(1, t.num_steps + 1, 4):
        d = t.before_after(step)
        b, a = t.state(step - 1), t.state(step)
        assert d.fidelity == pytest.approx(
            state_fidelity(Statevector(b), Statevector(a)), abs=1e-10
        )
        diff = DensityMatrix(a).data - DensityMatrix(b).data
        assert d.trace_distance == pytest.approx(
            0.5 * np.abs(np.linalg.eigvalsh(diff)).sum(), abs=1e-9
        )


def test_delta_cache_is_bounded() -> None:
    t = build_timeline(build(1, [("h", (0,))] * 80).snapshot())
    for k in range(1, t.num_steps + 1):
        t.before_after(k)
    assert len(t._deltas) <= tl.DELTA_CACHE


# ── 假後端：一般的假後端雜訊模型也要能逐步算（含測量的 Kraus 通道）─────
@pytest.mark.slow
def test_fake_backend_noisy_timeline_matches_run_simulation_and_accepts_measure() -> None:
    from qcs.core.noise.fake import source_for

    noise = NoiseProfile(enabled=True, source=source_for("FakeManilaV2"))
    bell = build(2, [("h", (0,)), ("cx", (0, 1))])
    exp = Experiment(shots=64, noise=noise)
    res = run_simulation(SimRequest(bell.snapshot(), exp))
    t = build_timeline(bell.snapshot(), noise)
    assert np.abs(t.state(2, NOISY) - res.density_matrix).max() < 1e-12
    assert t.ideal_vs_noisy(2).fidelity == pytest.approx(res.fidelity, abs=1e-12)
    # 中途測量：Kraus 通道要能通過假後端的轉譯
    mid = build(2, [("h", (0,)), ("measure", (0,)), ("cx", (0, 1))])
    t2 = build_timeline(mid.snapshot(), noise)
    rho = t2.state(2, NOISY)
    assert np.allclose(rho, rho.conj().T, atol=1e-10) and np.trace(rho).real == pytest.approx(1.0)
    assert t2.snapshot(2, NOISY).purity < 1.0
