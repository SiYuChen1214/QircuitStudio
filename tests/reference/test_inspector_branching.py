"""條件閘（if_test）的逐步整體態：依古典位元分支加權。基準是解析解與 Qiskit／Aer。"""

from __future__ import annotations

import numpy as np
import pytest

from qcs.core.inspector import NOISY, branching, build_timeline
from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.sim import SimRequest, run_simulation

pytestmark = pytest.mark.reference


def model_of(n: int, ops: list[tuple]) -> CircuitModel:
    m = CircuitModel(num_qubits=n)
    for gate, qubits, *rest in ops:
        kwargs = rest[0] if rest else {}
        m.operations.append(m.new_operation(gate, tuple(qubits), **kwargs))
    return m


def feedforward() -> CircuitModel:
    """H(q0)、測量 q0→c0、若 c0==1 則 X(q1)。整體態 = ½(|00⟩⟨00| + |11⟩⟨11|)。"""
    return model_of(
        2,
        [("h", (0,)), ("measure", (0,)), ("x", (1,), {"condition": (0, 1)})],
    )


def test_feedforward_ensemble_state_is_exact() -> None:
    t = build_timeline(feedforward().snapshot())
    assert t.blocked_reason is None and t.last_step == 3
    want = np.zeros((4, 4), dtype=complex)
    want[0, 0] = want[3, 3] = 0.5
    assert np.allclose(t.state(3), want, atol=1e-12)
    # 測量後、條件閘前：q0 完全去相干，q1 還是 |0⟩
    after_measure = np.zeros((4, 4), dtype=complex)
    after_measure[0, 0] = after_measure[1, 1] = 0.5
    assert np.allclose(t.state(2), after_measure, atol=1e-12)
    assert t.snapshot(3).purity == pytest.approx(0.5)
    # q1 從 |0⟩（|r| = 1）變成完全混合（|r| = 0）
    assert t.before_after(3).bloch_shift[1] == pytest.approx(1.0)


def test_condition_on_unwritten_bit_never_fires() -> None:
    m = model_of(2, [("h", (0,)), ("x", (1,), {"condition": (3, 1)})])
    t = build_timeline(m.snapshot())
    assert np.allclose(t.state(2), t.state(1))  # c3 從來沒被寫過 = 0，閘不執行


def test_condition_value_zero_fires_on_the_other_branch() -> None:
    m = model_of(2, [("h", (0,)), ("measure", (0,)), ("x", (1,), {"condition": (0, 0)})])
    rho = build_timeline(m.snapshot()).state(3)
    want = np.zeros((4, 4), dtype=complex)
    want[2, 2] = 0.5  # c0=0（q0=0）→ q1 翻成 1 → 索引 2
    want[1, 1] = 0.5  # c0=1（q0=1）→ q1 不動 → 索引 1
    assert np.allclose(rho, want, atol=1e-12)


def test_branching_without_conditions_equals_the_dephasing_path() -> None:
    """沒有條件閘時兩條路徑必須一樣：measure 當成去相干通道＝分支相加。"""
    m = model_of(
        3,
        [
            ("h", (0,)),
            ("cx", (0, 1)),
            ("measure", (0,)),
            ("ry", (2,), {"params": ("0.7",)}),
            ("cx", (1, 2)),
        ],
    )
    plain = build_timeline(m.snapshot())
    ops = [plain.steps[k] for k in range(plain.num_steps)]
    by_id = {op.id: op for op in m.operations}
    ordered = [by_id[s.op_id] for s in ops]
    forced = branching.run_branching(3, ordered, branching.ideal_applier(m))
    for k in range(plain.num_steps + 1):
        state = plain.state(k)
        rho = np.outer(state, state.conj()) if state.ndim == 1 else state
        assert np.allclose(rho, forced[k], atol=1e-12), k


def test_reset_inside_branching() -> None:
    m = model_of(
        2, [("h", (0,)), ("measure", (0,)), ("reset", (0,)), ("x", (1,), {"condition": (0, 1)})]
    )
    rho = build_timeline(m.snapshot()).state(4)
    want = np.zeros((4, 4), dtype=complex)
    want[0, 0] = 0.5  # c0=0：q0 重置後 0，q1 = 0
    want[2, 2] = 0.5  # c0=1：q1 被翻成 1
    assert np.allclose(rho, want, atol=1e-12)


def test_final_diagonal_matches_aer_sampling() -> None:
    """取樣的分布（Aer，64k shots）落在精確機率的 5σ 內。"""
    m = model_of(
        2,
        [
            ("h", (0,)),
            ("measure", (0,)),
            ("x", (1,), {"condition": (0, 1)}),
            ("measure", (1,)),
        ],
    )
    t = build_timeline(m.snapshot())
    exact = np.real(np.diag(t.state(3)))  # 測量 q1 之前的整體態；測量不改變對角線
    res = run_simulation(SimRequest(m.snapshot(), Experiment(bases=("Z",), shots=65536, seed=3)))
    counts = res.bases["Z"].ideal_counts
    total = sum(counts.values())
    for i, p in enumerate(exact):
        key = format(i, "02b")
        sigma = max(np.sqrt(p * (1 - p) / total), 1e-12)
        assert abs(counts.get(key, 0) / total - p) < 5 * sigma + 1e-9


def test_noisy_branching_matches_the_noisy_single_run_when_there_are_no_conditions() -> None:
    """雜訊的「一次一個閘」路徑和整條電路的雜訊路徑，對沒有條件的電路逐步一致。"""
    m = model_of(2, [("h", (0,)), ("cx", (0, 1)), ("t", (1,)), ("cx", (0, 1))])
    noise = NoiseProfile(enabled=True, p1=0.02, p2=0.05)
    whole = build_timeline(m.snapshot(), noise)
    from qcs.core.noise import build_noise_model

    forced = branching.run_branching(
        2, list(m.operations), branching.noisy_applier(m, build_noise_model(noise))
    )
    for k in range(whole.num_steps + 1):
        assert np.allclose(whole.state(k, NOISY), forced[k], atol=1e-10), k


def test_noisy_feedforward_trace_and_hermiticity() -> None:
    noise = NoiseProfile(enabled=True, p1=0.03, p2=0.04)
    t = build_timeline(feedforward().snapshot(), noise)
    assert t.has_noisy
    for k in range(t.num_steps + 1):
        rho = t.state(k, NOISY)
        assert np.trace(rho).real == pytest.approx(1.0, abs=1e-9)
        assert np.allclose(rho, rho.conj().T, atol=1e-10)
        assert np.linalg.eigvalsh(rho).min() > -1e-9
    diag = np.real(np.diag(t.state(3, NOISY)))
    assert diag[0] + diag[3] > 0.9 and diag[0] > 0.4 and diag[3] > 0.4


def test_too_many_classical_bits_falls_back_to_blocked() -> None:
    ops: list[tuple] = [("h", (0,))]
    for c in range(branching.MAX_BRANCH_CLBITS + 1):
        ops.append(("measure", (0,), {"clbits": (c,)}))
    ops.append(("x", (0,), {"condition": (0, 1)}))
    t = build_timeline(model_of(1, ops).snapshot())
    assert t.blocked_reason == "condition"


def test_branch_cap_on_qubits() -> None:
    m = model_of(
        branching.MAX_BRANCH_QUBITS + 1,
        [("h", (0,)), ("measure", (0,)), ("x", (1,), {"condition": (0, 1)})],
    )
    assert not branching.branching_supported(m)
    # 9 個位元：測量之後的密度矩陣（4ⁿ）太大，從測量那一步起沒有狀態
    assert build_timeline(m.snapshot()).blocked_reason == "size"
