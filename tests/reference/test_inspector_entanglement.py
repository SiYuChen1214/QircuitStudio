"""階段 5f 第 1 批的數學驗證：任意兩步比較、糾纏曲線（子系統熵與對數負性）。

基準全部來自 Qiskit（Statevector、DensityMatrix、state_fidelity）、`core.analysis.info` 已經和
Qiskit 比對過的函式，或可推導的解析值。
"""

from __future__ import annotations

import itertools
import math
import random

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit.quantum_info import DensityMatrix, Statevector, random_density_matrix, state_fidelity

from qcs.core.analysis.info import (
    entanglement_entropy,
    logarithmic_negativity,
    reduced_state,
    von_neumann_entropy,
)
from qcs.core.convert import to_qiskit
from qcs.core.inspector import IDEAL, NOISY, build_timeline, execution_order
from qcs.core.inspector import timeline as tl_mod
from qcs.core.inspector.entanglement import (
    CurveCancelled,
    default_partition,
    entanglement_curve,
    measure_state,
    valid_partition,
)
from qcs.core.model import CircuitModel, NoiseProfile
from tests.reference.test_inspector_core import build, random_model

pytestmark = pytest.mark.reference

ATOL = 1e-10


def prefix_state(model: CircuitModel, k: int) -> Statevector:
    """執行完前 k 個操作（執行順序）的態：另外組一個只有這 k 個操作的電路，交給 Qiskit 算。"""
    ops = [model.operations[i] for i in execution_order(model)][:k]
    sub = CircuitModel(num_qubits=model.num_qubits, operations=ops, next_id=model.next_id)
    return Statevector(to_qiskit(sub, for_state=True))


# ── 任意兩步比較 ───────────────────────────────────────
@pytest.mark.parametrize("seed", range(4))
def test_compare_any_two_steps_matches_prefix_states_from_qiskit(seed: int) -> None:
    rng = random.Random(500 + seed)
    model = random_model(rng, 3, 14)
    t = build_timeline(model.snapshot())
    for _ in range(8):
        a, b = rng.randrange(t.last_step + 1), rng.randrange(t.last_step + 1)
        sa, sb = prefix_state(model, a), prefix_state(model, b)
        d = t.compare_steps(a, b)
        assert d is not None
        assert abs(d.fidelity - state_fidelity(sa, sb)) < ATOL, (seed, a, b)
        # 跡距離的基準：½ Σ|λ(ρ_b − ρ_a)|（不用 √(1−F)：F 接近 1 時它會放大捨入誤差）
        diff = DensityMatrix(sb).data - DensityMatrix(sa).data
        want_d = 0.5 * float(np.sum(np.abs(np.linalg.eigvalsh(diff))))
        assert abs(d.trace_distance - want_d) < 1e-9, (seed, a, b)
        want = sb.probabilities() - sa.probabilities()
        assert np.allclose(d.probability_diff, want, atol=ATOL), (seed, a, b)
        assert abs(d.tvd - 0.5 * np.sum(np.abs(want))) < ATOL


def test_compare_two_noisy_steps_matches_qiskit_on_the_density_matrices() -> None:
    """固定基準選「雜訊」：比的是兩步的雜訊密度矩陣（Aer 算的），數字和 Qiskit 直接比較一樣。"""
    rng = random.Random(4242)
    model = random_model(rng, 3, 10)
    noise = NoiseProfile(enabled=True, p1=0.01, p2=0.05, readout=0.03)
    t = build_timeline(model.snapshot(), noise)
    assert t.has_noisy
    for a, b in ((0, t.last_step), (2, 7), (t.last_step, 1), (4, 4)):
        ra, rb = t.state(a, NOISY), t.state(b, NOISY)
        d = t.compare_steps(a, b, NOISY)
        assert d is not None
        want_f = state_fidelity(DensityMatrix(ra), DensityMatrix(rb))
        assert abs(d.fidelity - want_f) < 1e-9, (a, b)
        want_d = 0.5 * float(np.sum(np.abs(np.linalg.eigvalsh(rb - ra))))
        assert abs(d.trace_distance - want_d) < 1e-9, (a, b)
        want_p = np.real(np.diag(rb)) - np.real(np.diag(ra))
        assert np.allclose(d.probability_diff, want_p, atol=1e-12), (a, b)
    # 雜訊和理想是兩份不同的比較（快取的鍵分開）
    ideal, noisy = t.compare_steps(0, t.last_step), t.compare_steps(0, t.last_step, NOISY)
    assert ideal is not None and noisy is not None and ideal is not noisy


def test_compare_a_step_with_itself_is_identical_and_out_of_range_is_none() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    t = build_timeline(model.snapshot())
    same = t.compare_steps(1, 1)
    assert same is not None and abs(same.fidelity - 1) < ATOL and same.trace_distance < ATOL
    assert t.compare_steps(0, 3) is None and t.compare_steps(-1, 1) is None
    assert t.compare_steps(0, 2, NOISY) is None  # 雜訊關閉：沒有雜訊態可比


def test_bell_step0_vs_step2_has_fidelity_one_half() -> None:
    """|00⟩ 和 Bell 態 (|00⟩+|11⟩)/√2：F = |⟨00|Φ⁺⟩|² = 1/2。"""
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    d = build_timeline(model.snapshot()).compare_steps(0, 2)
    assert d is not None and abs(d.fidelity - 0.5) < ATOL


# ── 糾纏曲線 ───────────────────────────────────────────
def test_bell_curve_is_zero_after_h_and_one_after_cx() -> None:
    """ROADMAP 5f 驗收：Bell 範本（q0｜q1）在 H 之後是 0、CX 之後是 1。"""
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    t = build_timeline(model.snapshot())
    curve = entanglement_curve(t.iter_states(IDEAL), (0,))
    assert list(curve.steps) == [0, 1, 2]
    assert np.allclose(curve.entropy, [0, 0, 1], atol=ATOL)
    assert np.allclose(curve.negativity, [0, 0, 1], atol=ATOL)
    assert curve.pure.all()
    assert all(v >= 0 and math.copysign(1, v) > 0 for v in curve.entropy)  # 沒有 −0.0


@pytest.mark.parametrize("seed", range(5))
def test_curve_equals_entanglement_entropy_at_every_step(seed: int) -> None:
    """ROADMAP 5f 驗收：曲線的每一點都和 entanglement_entropy 對那一步的態算出來的一致。"""
    rng = random.Random(900 + seed)
    model = random_model(rng, 4, 18)
    t = build_timeline(model.snapshot())
    size = rng.randrange(1, 4)
    part = tuple(sorted(rng.sample(range(4), size)))
    curve = entanglement_curve(t.iter_states(IDEAL), part)
    for k in range(t.last_step + 1):
        state = t.state(k)
        assert abs(curve.entropy[k] - entanglement_entropy(state, part)) < ATOL, (seed, k)
        want_en = logarithmic_negativity(DensityMatrix(state), part)
        assert abs(curve.negativity[k] - want_en) < 1e-9, (seed, k)


def test_iter_states_from_checkpoints_matches_qiskit_and_leaves_the_cache_alone(
    monkeypatch,
) -> None:
    """背景執行緒用的 iter_states：只存檢查點時要自己往前算，結果和 Qiskit 一樣，
    而且不碰介面執行緒在用的重算快取（兩個執行緒同時改它會出錯）。"""
    monkeypatch.setattr(tl_mod, "STATE_BUDGET_BYTES", 8 * 16 * 3)  # 3 位元：每 3 步存一個
    rng = random.Random(77)
    model = random_model(rng, 3, 13)
    t = build_timeline(model.snapshot())
    assert t.ideal_store.stride > 1
    for k, state in t.iter_states(IDEAL):
        assert np.allclose(state, prefix_state(model, k).data, atol=ATOL), k
    assert len(t.ideal_store._recomputed) == 0


def test_iter_states_after_measure_and_reset_matches_state() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1)), ("measure", (0,)), ("reset", (1,)), ("h", (1,))])
    t = build_timeline(model.snapshot())
    seen = dict(t.iter_states(IDEAL))
    assert sorted(seen) == list(range(t.last_step + 1))
    for k, state in seen.items():
        assert np.allclose(state, t.state(k), atol=ATOL), k
    curve = entanglement_curve(seen.items(), (0,))
    # 測量之後是 |00⟩、|11⟩ 各半的古典混合：子系統熵 1 位元，但一點糾纏都沒有
    assert not curve.pure[3] and abs(curve.entropy[3] - 1) < ATOL and curve.negativity[3] < ATOL


def test_noisy_curve_matches_reduced_state_entropy_and_log_negativity() -> None:
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    noise = NoiseProfile(enabled=True, p1=0.01, p2=0.05, readout=0.03)
    t = build_timeline(model.snapshot(), noise)
    assert t.has_noisy
    curve = entanglement_curve(t.iter_states(NOISY), (0,))
    for k in range(t.last_step + 1):
        rho = t.state(k, NOISY)
        assert abs(curve.entropy[k] - von_neumann_entropy(reduced_state(rho, [0]))) < ATOL
        assert abs(curve.negativity[k] - logarithmic_negativity(rho, [0])) < 1e-9
    assert curve.pure[0] and not curve.pure[1:].any()  # 第一個閘之後就有雜訊：混態
    assert 0 < curve.negativity[2] < 1  # 雜訊讓糾纏變少，但還有


def test_ghz_every_cut_is_one_bit() -> None:
    model = build(4, [("h", (0,)), ("cx", (0, 1)), ("cx", (1, 2)), ("cx", (2, 3))])
    state = build_timeline(model.snapshot()).state(4)
    for size in (1, 2, 3):
        for part in itertools.combinations(range(4), size):
            m = measure_state(state, part)
            assert abs(m.entropy - 1) < ATOL and abs(m.negativity - 1) < ATOL, part


def test_log_negativity_differs_from_entropy_for_an_unequal_schmidt_state() -> None:
    """√0.9|00⟩ + √0.1|11⟩：S = H(0.9)，E_N = 2 log₂(√0.9 + √0.1) = log₂ 1.6（Rényi-½，不等於 S）。"""
    vec = np.zeros(4, dtype=complex)
    vec[0], vec[3] = math.sqrt(0.9), math.sqrt(0.1)
    m = measure_state(vec, (0,))
    h = -(0.9 * math.log2(0.9) + 0.1 * math.log2(0.1))
    assert abs(m.entropy - h) < ATOL
    assert abs(m.negativity - math.log2(1.6)) < ATOL
    assert m.negativity > m.entropy + 0.1


@settings(max_examples=40, deadline=None)
@given(n=st.integers(2, 5), seed=st.integers(0, 2**31 - 1), data=st.data())
def test_pure_state_quantities_are_the_same_from_either_side(n: int, seed: int, data) -> None:
    """純態：S(ρ_A) = S(ρ_B)，E_N 也和選哪一邊無關；E_N 的閉式和部分轉置一致。"""
    rng = np.random.default_rng(seed)
    vec = rng.normal(size=2**n) + 1j * rng.normal(size=2**n)
    vec /= np.linalg.norm(vec)
    size = data.draw(st.integers(1, n - 1))
    part = tuple(sorted(data.draw(st.permutations(range(n)))[:size]))
    rest = tuple(q for q in range(n) if q not in part)
    a, b = measure_state(vec, part), measure_state(vec, rest)
    assert abs(a.entropy - b.entropy) < 1e-9 and abs(a.negativity - b.negativity) < 1e-9
    assert abs(a.negativity - logarithmic_negativity(DensityMatrix(vec), part)) < 1e-9
    assert -1e-12 <= a.entropy <= min(len(part), len(rest)) + 1e-9


@pytest.mark.parametrize("seed", range(4))
def test_mixed_state_entropy_is_taken_on_side_a(seed: int) -> None:
    rho = random_density_matrix(8, seed=seed).data
    for part in ((0,), (1, 2), (2,)):
        m = measure_state(rho, part)
        assert not m.pure
        assert abs(m.entropy - von_neumann_entropy(reduced_state(rho, list(part)))) < ATOL
        assert abs(m.negativity - logarithmic_negativity(rho, list(part))) < 1e-9


def test_partitions_and_cancellation() -> None:
    assert default_partition(1) == () and default_partition(2) == (0,)
    assert default_partition(3) == (0,) and default_partition(5) == (0, 1)
    assert valid_partition((0,), 2) and valid_partition((1, 3), 4)
    for bad in ((), (0, 1), (0, 0), (2,), (-1,), (True,)):
        assert not valid_partition(bad, 2), bad
    with pytest.raises(ValueError):
        measure_state(np.array([1, 0, 0, 0], dtype=complex), (0, 1))
    model = build(2, [("h", (0,)), ("cx", (0, 1))])
    t = build_timeline(model.snapshot())
    with pytest.raises(CurveCancelled):
        entanglement_curve(t.iter_states(IDEAL), (0,), cancelled=lambda: True)
