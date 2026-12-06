"""逐步雜訊態對照各種雜訊通道的解析解（單位元的布洛赫向量、純度、保真度）。

每個通道只掛在指定的閘上，所以其他步驟完全沒有雜訊；解析式都是 Kraus 運算的直接結果。
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from qiskit.quantum_info import DensityMatrix, Statevector, partial_trace

from qcs.core.inspector import NOISY, build_timeline
from qcs.core.model import CircuitModel, NoiseProfile
from qcs.core.model.experiment import NoiseRule

pytestmark = pytest.mark.reference


def one_gate(gate: str, rule: NoiseRule, *, prepare: str | None = None):
    model = CircuitModel(num_qubits=1)
    if prepare:
        model.operations.append(model.new_operation(prepare, (0,)))
    model.operations.append(model.new_operation(gate, (0,)))
    noise = NoiseProfile(enabled=True, p1=0.0, p2=0.0, readout=0.0, rules=(rule,))
    return build_timeline(model.snapshot(), noise)


def bloch_after(t, step: int):
    return t.snapshot(step, NOISY).bloch[0]


@pytest.mark.parametrize("gamma", [0.0, 0.1, 0.5, 0.9])
def test_amplitude_damping_on_excited_state(gamma: float) -> None:
    """x 之後的 |1⟩ 以機率 γ 衰減到 |0⟩：z = 2γ − 1，x = y = 0。"""
    rule = NoiseRule.make("amplitude_damping", gates=["x"], gamma=gamma)
    t = one_gate("x", rule)
    assert bloch_after(t, 1) == pytest.approx((0, 0, 2 * gamma - 1), abs=1e-10)
    assert t.snapshot(1, NOISY).probabilities[0] == pytest.approx(gamma, abs=1e-10)


@pytest.mark.parametrize("gamma", [0.1, 0.5, 0.9])
def test_amplitude_damping_on_plus_state(gamma: float) -> None:
    """|+⟩：相干項乘 √(1−γ)，布居向 |0⟩ 移動 γ：x = √(1−γ)，z = γ。"""
    t = one_gate("h", NoiseRule.make("amplitude_damping", gates=["h"], gamma=gamma))
    assert bloch_after(t, 1) == pytest.approx((math.sqrt(1 - gamma), 0, gamma), abs=1e-10)


@pytest.mark.parametrize("lam", [0.1, 0.5, 0.9])
def test_phase_damping_only_kills_coherence(lam: float) -> None:
    t = one_gate("h", NoiseRule.make("phase_damping", gates=["h"], gamma=lam))
    assert bloch_after(t, 1) == pytest.approx((math.sqrt(1 - lam), 0, 0), abs=1e-10)
    # 對 |1⟩ 沒有影響（沒有相干可殺）
    t1 = one_gate("x", NoiseRule.make("phase_damping", gates=["x"], gamma=lam))
    assert bloch_after(t1, 1) == pytest.approx((0, 0, -1), abs=1e-10)


@pytest.mark.parametrize("p", [0.05, 0.2, 0.5])
def test_bit_flip_and_phase_flip(p: float) -> None:
    flip = one_gate("x", NoiseRule.make("bit_flip", gates=["x"], p=p))
    assert bloch_after(flip, 1) == pytest.approx((0, 0, 2 * p - 1), abs=1e-10)
    phase = one_gate("h", NoiseRule.make("phase_flip", gates=["h"], p=p))
    assert bloch_after(phase, 1) == pytest.approx((1 - 2 * p, 0, 0), abs=1e-10)
    # 位元翻轉不影響 |+⟩（X 本徵態）
    plus = one_gate("h", NoiseRule.make("bit_flip", gates=["h"], p=p))
    assert bloch_after(plus, 1) == pytest.approx((1, 0, 0), abs=1e-10)


def test_general_pauli_channel() -> None:
    """Pauli 通道：H|0⟩ = |+⟩ 的 x 分量 = 1 − 2(py + pz)；z 分量 0。"""
    rule = NoiseRule.make("pauli", gates=["h"], px=0.1, py=0.15, pz=0.2)
    t = one_gate("h", rule)
    assert bloch_after(t, 1) == pytest.approx((1 - 2 * (0.15 + 0.2), 0, 0), abs=1e-10)


def test_thermal_relaxation_matches_t1_t2_decay() -> None:
    """熱弛豫（零溫）：|1⟩ 的布居 e^{−t/T1}，相干項 e^{−t/T2}。"""
    t1, t2, gate_time = 1e-4, 1.5e-4, 5e-5
    rule = NoiseRule.make("thermal_relaxation", gates=["x", "h"], t1=t1, t2=t2, gate_time=gate_time)
    excited = one_gate("x", rule)
    survive = math.exp(-gate_time / t1)
    assert bloch_after(excited, 1) == pytest.approx((0, 0, 2 * survive * -1 + 1), abs=1e-10)
    plus = one_gate("h", rule)
    x, _, z = bloch_after(plus, 1)
    assert x == pytest.approx(math.exp(-gate_time / t2), abs=1e-10)
    assert z == pytest.approx(1 - math.exp(-gate_time / t1), abs=1e-10)  # 向 |0⟩ 弛豫


def test_two_qubit_depolarizing_on_bell_state() -> None:
    """雙位元去極化 p：ρ = (1−p)|Φ⟩⟨Φ| + p·I/4，F = 1 − 3p/4，純度 = (1−3p/4)² + 3(p/4)²。"""
    p = 0.2
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("h", (0,)))
    model.operations.append(model.new_operation("cx", (0, 1)))
    rule = NoiseRule.make("depolarizing", gates="all_2q", p=p)
    t = build_timeline(
        model.snapshot(), NoiseProfile(enabled=True, p1=0.0, p2=0.0, readout=0.0, rules=(rule,))
    )
    d = t.ideal_vs_noisy(2)
    assert d.fidelity == pytest.approx(1 - 3 * p / 4, abs=1e-10)
    assert t.snapshot(2, NOISY).purity == pytest.approx((1 - 3 * p / 4) ** 2 + 3 * (p / 4) ** 2)
    # H 沒有雜訊：第 1 步雜訊態 = 理想態
    assert t.ideal_vs_noisy(1).fidelity == pytest.approx(1.0, abs=1e-12)
    # Bell 態的每個位元仍是最大混合：|r| = 0
    assert np.allclose(t.snapshot(2, NOISY).bloch, 0, atol=1e-10)


def test_snapshot_reduced_density_matrices_are_the_partial_traces() -> None:
    """快照存每個位元的約化密度矩陣，布洛赫向量由它算出（純態與混合態都一樣）。"""
    model = CircuitModel(num_qubits=3)
    for gate, qs in [("h", (0,)), ("cx", (0, 1)), ("ry", (2,)), ("cx", (1, 2))]:
        params = ("0.7",) if gate == "ry" else None
        model.operations.append(model.new_operation(gate, qs, params))
    rule = NoiseRule.make("depolarizing", gates="all_2q", p=0.1)
    t = build_timeline(
        model.snapshot(), NoiseProfile(enabled=True, p1=0.0, p2=0.0, readout=0.0, rules=(rule,))
    )
    for kind in ("ideal", "noisy"):
        snap = t.snapshot(t.num_steps, kind)
        rho = DensityMatrix(snap.state if snap.state.ndim == 2 else Statevector(snap.state))
        for q in range(3):
            want = partial_trace(rho, [i for i in range(3) if i != q]).data
            assert np.allclose(snap.reduced[q], want, atol=1e-12)
            r = snap.bloch[q]
            assert np.trace(snap.reduced[q] @ snap.reduced[q]).real == pytest.approx(
                (1 + float(np.dot(r, r))) / 2, abs=1e-12
            )
