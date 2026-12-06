"""雜訊通道：每一種建出的 NoiseModel，都要和直接用 Aer 的函式建出來的完全相同；
並且用已知的解析值驗證物理（ROADMAP 階段 5 驗收）。"""

from __future__ import annotations

import numpy as np
import pytest
from qiskit import QuantumCircuit
from qiskit.quantum_info import DensityMatrix, Statevector, SuperOp, state_fidelity
from qiskit_aer import AerSimulator
from qiskit_aer.noise import (
    NoiseModel,
    ReadoutError,
    amplitude_damping_error,
    depolarizing_error,
    pauli_error,
    phase_damping_error,
    thermal_relaxation_error,
)

from qcs.core.model.experiment import NoiseProfile, NoiseRule
from qcs.core.noise.build import basis_gate_names, build_noise_model, noisy_gate_names
from qcs.core.noise.channels import NOISE_CHANNELS
from qcs.core.noise.plan import (
    build_error,
    error_source,
    plan_gate_errors,
    plan_readout,
)

AER_NAMES = {
    "depolarizing_error": depolarizing_error,
    "amplitude_damping_error": amplitude_damping_error,
    "phase_damping_error": phase_damping_error,
    "thermal_relaxation_error": thermal_relaxation_error,
    "pauli_error": pauli_error,
}
ONE, TWO = noisy_gate_names()


def reference_model() -> NoiseModel:
    """和 build_noise_model 一樣的基底（每個閘原樣模擬）；各測試再自己加誤差。"""
    model = NoiseModel()
    model.add_basis_gates(basis_gate_names())
    return model


def profile(*rules: NoiseRule, p1: float = 0.0, p2: float = 0.0, readout: float = 0.0):
    return NoiseProfile(True, p1, p2, readout, rules)


def same_model(a: NoiseModel, b: NoiseModel) -> bool:
    return a == b  # NoiseModel.__eq__ 比的是每個誤差的內容（to_dict 的亂數 id 每次都不同，不能比）


# ── 沒有進階規則：和以前（直接用 Aer 的去極化）一模一樣 ─────────────────
def test_the_quick_settings_build_exactly_the_homework_noise_model() -> None:
    p1, p2, e = 0.01, 0.05, 0.03
    expected = reference_model()
    expected.add_all_qubit_quantum_error(depolarizing_error(p1, 1), ONE)
    expected.add_all_qubit_quantum_error(depolarizing_error(p2, 2), TWO)
    expected.add_all_qubit_readout_error(ReadoutError([[1 - e, e], [e, 1 - e]]))
    assert same_model(build_noise_model(NoiseProfile(True, p1, p2, e)), expected)


def test_the_model_comparison_used_here_can_tell_models_apart() -> None:
    a, b = reference_model(), reference_model()
    a.add_all_qubit_quantum_error(depolarizing_error(0.01, 1), ["h"])
    b.add_all_qubit_quantum_error(depolarizing_error(0.02, 1), ["h"])
    assert not same_model(a, b)


def test_a_disabled_profile_has_no_noise_model() -> None:
    assert build_noise_model(NoiseProfile(False)) is None


# ── 每一種通道：建出的模型 = 直接用 Aer 函式建的 ────────────────────────
CHANNEL_CASES = [
    ("depolarizing", {"p": 0.02}, lambda n: depolarizing_error(0.02, n)),
    ("amplitude_damping", {"gamma": 0.1}, lambda n: _per_qubit(amplitude_damping_error(0.1), n)),
    ("phase_damping", {"gamma": 0.2}, lambda n: _per_qubit(phase_damping_error(0.2), n)),
    (
        "thermal_relaxation",
        {"t1": 50e-6, "t2": 70e-6, "gate_time": 1e-6},
        lambda n: _per_qubit(thermal_relaxation_error(50e-6, 70e-6, 1e-6), n),
    ),
    ("bit_flip", {"p": 0.03}, lambda n: _per_qubit(pauli_error([("X", 0.03), ("I", 0.97)]), n)),
    ("phase_flip", {"p": 0.04}, lambda n: _per_qubit(pauli_error([("Z", 0.04), ("I", 0.96)]), n)),
    (
        "pauli",
        {"px": 0.01, "py": 0.02, "pz": 0.03},
        lambda n: _per_qubit(pauli_error([("X", 0.01), ("Y", 0.02), ("Z", 0.03), ("I", 0.94)]), n),
    ),
]


def _per_qubit(error, n):
    return error if n == 1 else error.tensor(error)


@pytest.mark.parametrize(("channel", "params", "reference"), CHANNEL_CASES)
def test_each_channel_builds_the_same_noise_model_as_plain_aer(channel, params, reference) -> None:
    rules = (
        NoiseRule.make(channel, gates="all_1q", **params),
        NoiseRule.make(channel, gates="all_2q", **params),
    )
    expected = reference_model()
    expected.add_all_qubit_quantum_error(reference(1), ONE)
    expected.add_all_qubit_quantum_error(reference(2), TWO)
    assert same_model(build_noise_model(profile(*rules)), expected)


@pytest.mark.parametrize(("channel", "params", "reference"), CHANNEL_CASES)
def test_the_generated_source_builds_the_same_error_as_the_simulation(
    channel, params, reference
) -> None:
    for gates, n in (("all_1q", 1), ("all_2q", 2)):
        (item,) = plan_gate_errors(profile(NoiseRule.make(channel, gates=gates, **params)))
        built = SuperOp(build_error(item))
        from_text = SuperOp(eval(error_source(item), {"__builtins__": {}}, AER_NAMES))
        assert np.allclose(built.data, from_text.data, atol=1e-14), (channel, n)


def test_all_registered_gate_channels_are_covered_by_the_cases() -> None:
    covered = {c[0] for c in CHANNEL_CASES}
    registered = {c.id for c in NOISE_CHANNELS if c.build is not None}
    assert covered == registered


# ── 解析值 ──────────────────────────────────────────────────────────────
def exact_probabilities(circuit: QuantumCircuit, model: NoiseModel) -> dict[str, float]:
    qc = circuit.copy()
    qc.save_density_matrix()
    sim = AerSimulator(method="density_matrix", noise_model=model)
    rho = DensityMatrix(sim.run(qc, shots=1).result().data()["density_matrix"])
    return rho.probabilities_dict()


@pytest.mark.parametrize("gamma", [0.0, 0.05, 0.3, 1.0])
def test_amplitude_damping_on_one_gives_probability_gamma_of_zero(gamma) -> None:
    """|1⟩ 經過振幅阻尼 γ：P(0) = γ（把 x 閘後面接振幅阻尼）。"""
    model = build_noise_model(
        profile(NoiseRule.make("amplitude_damping", gates=["x"], gamma=gamma))
    )
    qc = QuantumCircuit(1)
    qc.x(0)
    probs = exact_probabilities(qc, model)
    assert probs.get("0", 0.0) == pytest.approx(gamma, abs=1e-12)
    assert probs.get("1", 0.0) == pytest.approx(1 - gamma, abs=1e-12)


def test_depolarizing_fidelity_matches_the_homework_formula() -> None:
    """H→CX 做 Bell 態：F = (1−p₂)(1−p₁/2) + p₂/4（作業的解析式；密度矩陣法，沒有取樣誤差）。"""
    for p1, p2 in ((0.01, 0.05), (0.0, 0.2), (0.1, 0.0), (0.03, 0.12)):
        qc = QuantumCircuit(2)
        qc.h(0)
        qc.cx(0, 1)
        model = build_noise_model(NoiseProfile(True, p1, p2, 0.0))
        noisy = qc.copy()
        noisy.save_density_matrix()
        sim = AerSimulator(method="density_matrix", noise_model=model)
        rho = DensityMatrix(sim.run(noisy, shots=1).result().data()["density_matrix"])
        fidelity = state_fidelity(rho, Statevector.from_instruction(qc))
        assert fidelity == pytest.approx((1 - p2) * (1 - p1 / 2) + p2 / 4, abs=1e-10)


def test_bit_flip_flips_with_the_given_probability() -> None:
    model = build_noise_model(profile(NoiseRule.make("bit_flip", gates=["id"], p=0.2)))
    qc = QuantumCircuit(1)
    qc.id(0)
    assert exact_probabilities(qc, model)["1"] == pytest.approx(0.2, abs=1e-12)


def test_phase_flip_does_not_change_z_probabilities_but_kills_x_coherence() -> None:
    model = build_noise_model(profile(NoiseRule.make("phase_flip", gates=["h"], p=0.25)))
    qc = QuantumCircuit(1)
    qc.h(0)
    qc.save_density_matrix()
    sim = AerSimulator(method="density_matrix", noise_model=model)
    rho = DensityMatrix(sim.run(qc, shots=1).result().data()["density_matrix"])
    assert rho.probabilities()[0] == pytest.approx(0.5, abs=1e-12)
    assert rho.data[0, 1].real == pytest.approx(0.5 * (1 - 2 * 0.25), abs=1e-12)  # 相干項縮成 1−2p


def test_thermal_relaxation_decays_the_excited_state_as_exp_minus_t_over_t1() -> None:
    t1, t2, t = 50e-6, 60e-6, 20e-6
    model = build_noise_model(
        profile(NoiseRule.make("thermal_relaxation", gates=["x"], t1=t1, t2=t2, gate_time=t))
    )
    qc = QuantumCircuit(1)
    qc.x(0)
    assert exact_probabilities(qc, model)["0"] == pytest.approx(1 - np.exp(-t / t1), abs=1e-12)


def test_pauli_channel_probabilities() -> None:
    model = build_noise_model(
        profile(NoiseRule.make("pauli", gates=["id"], px=0.1, py=0.2, pz=0.3))
    )
    qc = QuantumCircuit(1)
    qc.id(0)
    # |0⟩：X 和 Y 讓它翻成 |1⟩，Z 不改變 Z 基底機率
    assert exact_probabilities(qc, model)["1"] == pytest.approx(0.1 + 0.2, abs=1e-12)


# ── 規則怎麼組成 ────────────────────────────────────────────────────────
def test_a_per_qubit_rule_adds_to_the_all_qubit_error_instead_of_replacing_it() -> None:
    """Aer 的陷阱：對 q0 單獨指定的誤差會取代「全部位元」的誤差。這裡要的是疊加。"""
    dep = NoiseRule.make("depolarizing", gates=["x"], p=0.1)
    amp = NoiseRule.make("amplitude_damping", gates=["x"], qubits=[0], gamma=0.2)
    built = build_noise_model(profile(dep, amp))
    expected = reference_model()
    expected.add_all_qubit_quantum_error(depolarizing_error(0.1, 1), ["x"])
    expected.add_quantum_error(
        depolarizing_error(0.1, 1).compose(amplitude_damping_error(0.2)), ["x"], [0]
    )
    assert same_model(built, expected)


def test_per_qubit_rule_is_measurable_q0_is_damped_and_q1_is_not() -> None:
    dep = NoiseRule.make("depolarizing", gates=["x"], p=0.1)
    amp = NoiseRule.make("amplitude_damping", gates=["x"], qubits=[0], gamma=0.4)
    model = build_noise_model(profile(dep, amp))
    qc = QuantumCircuit(2)
    qc.x(0)
    qc.x(1)
    rho = DensityMatrix(
        AerSimulator(method="density_matrix", noise_model=model)
        .run(_with_dm(qc), shots=1)
        .result()
        .data()["density_matrix"]
    )
    p_q0_is_0 = rho.probabilities([0])[0]
    p_q1_is_0 = rho.probabilities([1])[0]
    # 去極化 p：P(0) = p/2；再接振幅阻尼 γ：P(0) = p/2 + γ(1 − p/2)（先去極化，再阻尼）
    assert p_q1_is_0 == pytest.approx(0.05, abs=1e-12)
    assert p_q0_is_0 == pytest.approx(0.05 + 0.4 * 0.95, abs=1e-12)


def _with_dm(qc: QuantumCircuit) -> QuantumCircuit:
    out = qc.copy()
    out.save_density_matrix()
    return out


def test_rules_act_in_the_listed_order() -> None:
    a = NoiseRule.make("amplitude_damping", gates=["x"], gamma=0.3)
    b = NoiseRule.make("bit_flip", gates=["x"], p=0.1)
    (first,) = plan_gate_errors(profile(a, b))
    (second,) = plan_gate_errors(profile(b, a))
    forward = SuperOp(amplitude_damping_error(0.3)).compose(
        SuperOp(pauli_error([("X", 0.1), ("I", 0.9)]))
    )
    backward = SuperOp(pauli_error([("X", 0.1), ("I", 0.9)])).compose(
        SuperOp(amplitude_damping_error(0.3))
    )
    assert np.allclose(SuperOp(build_error(first)).data, forward.data, atol=1e-14)
    assert np.allclose(SuperOp(build_error(second)).data, backward.data, atol=1e-14)
    assert not np.allclose(forward.data, backward.data)  # 順序真的有差


def test_two_qubit_gates_get_a_pair_scope_and_both_qubits_must_be_listed() -> None:
    rule = NoiseRule.make("depolarizing", gates=["cx"], qubits=[0, 1], p=0.05)
    keys = {item.qubits for item in plan_gate_errors(profile(rule))}
    assert keys == {(0, 1), (1, 0)}
    expected = reference_model()
    expected.add_quantum_error(depolarizing_error(0.05, 2), ["cx"], [0, 1])
    expected.add_quantum_error(depolarizing_error(0.05, 2), ["cx"], [1, 0])
    assert same_model(build_noise_model(profile(rule)), expected)


def test_identical_errors_are_merged_into_one_call() -> None:
    plan = plan_gate_errors(profile(NoiseRule.make("bit_flip", gates="all_1q", p=0.01)))
    assert len(plan) == 1 and set(plan[0].gates) == set(ONE)


def test_a_zero_probability_rule_changes_nothing() -> None:
    zero = build_noise_model(profile(NoiseRule.make("bit_flip", gates="all_1q", p=0.0)))
    assert same_model(zero, reference_model())


def test_disabled_rules_are_ignored() -> None:
    rule = NoiseRule.make("bit_flip", gates="all_1q", p=0.3, enabled=False)
    assert same_model(build_noise_model(profile(rule)), reference_model())


# ── 讀取錯誤 ────────────────────────────────────────────────────────────
def test_readout_rules_replace_the_quick_setting_and_override_single_qubits() -> None:
    quick = build_noise_model(NoiseProfile(True, 0.0, 0.0, 0.03))
    base = reference_model()
    base.add_all_qubit_readout_error(ReadoutError([[0.97, 0.03], [0.03, 0.97]]))
    assert same_model(quick, base)

    rules = (
        NoiseRule.make("readout", p01=0.01, p10=0.02),
        NoiseRule.make("readout", qubits=[1], p01=0.1, p10=0.2),
    )
    built = build_noise_model(NoiseProfile(True, 0.0, 0.0, 0.03, rules))
    expected = reference_model()
    expected.add_all_qubit_readout_error(ReadoutError([[0.99, 0.01], [0.02, 0.98]]))
    expected.add_readout_error(ReadoutError([[0.9, 0.1], [0.2, 0.8]]), [1])
    assert same_model(built, expected)
    assert [r.qubits for r in plan_readout(NoiseProfile(True, 0.0, 0.0, 0.03, rules))] == [
        None,
        (1,),
    ]


def test_asymmetric_readout_error_gives_the_expected_counts_distribution() -> None:
    model = build_noise_model(profile(NoiseRule.make("readout", p01=0.1, p10=0.3)))
    qc = QuantumCircuit(1, 1)
    qc.x(0)
    qc.measure(0, 0)
    counts = (
        AerSimulator(noise_model=model).run(qc, shots=40000, seed_simulator=3).result().get_counts()
    )
    assert counts.get("0", 0) / 40000 == pytest.approx(0.3, abs=0.01)  # 實際是 1，讀成 0 的機率


# ── 輸入檢查（白話的錯誤）───────────────────────────────────────────────
@pytest.mark.parametrize(
    ("channel", "params", "message"),
    [
        ("depolarizing", {"p": 1.5}, "必須介於 0 到 1"),
        ("amplitude_damping", {"gamma": -0.1}, "必須介於 0 到 1"),
        ("thermal_relaxation", {"t1": 10e-6, "t2": 30e-6, "gate_time": 1e-6}, "T2 不能超過 2"),
        ("thermal_relaxation", {"t1": 0.0, "t2": 1e-6, "gate_time": 1e-6}, "大於 0"),
        ("pauli", {"px": 0.5, "py": 0.4, "pz": 0.3}, "不能超過 1"),
        ("depolarizing", {"q": 0.1}, "沒有參數 q"),
        ("depolarizing", {"p": float("nan")}, "有限的數字"),
        ("nonsense", {}, "不認得的雜訊通道"),
    ],
)
def test_bad_rules_are_refused_with_a_plain_message(channel, params, message) -> None:
    with pytest.raises(ValueError, match=message):
        NoiseRule.make(channel, **params)


def test_bad_gate_and_qubit_lists_are_refused() -> None:
    with pytest.raises(ValueError, match="all_1q、all_2q"):
        NoiseRule.make("bit_flip", gates="everything", p=0.1)
    with pytest.raises(ValueError, match="不能是空的"):
        NoiseRule.make("bit_flip", gates=[], p=0.1)
    with pytest.raises(ValueError, match="重複"):
        NoiseRule.make("bit_flip", qubits=[0, 0], p=0.1)
    with pytest.raises(ValueError, match="至少要指定兩個"):
        NoiseRule.make("depolarizing", gates="all_2q", qubits=[0], p=0.1)


def test_an_unknown_gate_name_is_reported_when_the_model_is_built() -> None:
    with pytest.raises(ValueError, match="不認得的閘：foo"):
        build_noise_model(profile(NoiseRule.make("bit_flip", gates=["foo"], p=0.1)))


def test_rules_are_hashable_so_profiles_can_be_compared_and_cached() -> None:
    a = NoiseRule.make("thermal_relaxation", gates=["x"], t1=1e-4, t2=1e-4, gate_time=1e-7)
    b = NoiseRule.make("thermal_relaxation", gates=["x"], gate_time=1e-7, t2=1e-4, t1=1e-4)
    assert a == b and hash(a) == hash(b)
    assert NoiseProfile(True, 0.0, 0.0, 0.0, (a,)) == NoiseProfile(True, 0.0, 0.0, 0.0, (b,))
