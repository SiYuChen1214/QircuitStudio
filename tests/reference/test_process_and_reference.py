"""含雜訊的密度矩陣與通道（過程保真度）、比較用的參考。解析值都是手算的。"""

from __future__ import annotations

import math

import numpy as np
import pytest
from qiskit.quantum_info import DensityMatrix, Statevector, SuperOp

from qcs.core.analysis import info as I  # noqa: N812
from qcs.core.analysis.info import AnalysisError
from qcs.core.analysis.reference import (
    IDEAL,
    PLUS,
    ZERO,
    build_reference,
    reference_choices,
    reference_operator,
    reference_state,
)
from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.sim.channel import MAX_CHANNEL_QUBITS, circuit_operator, noisy_channel
from qcs.core.templates import TEMPLATES
from qcs.core.templates.user import save_user_template

pytestmark = pytest.mark.reference

S = 1 / math.sqrt(2)
TOL = 1e-10


def model_of(n: int, *ops) -> CircuitModel:
    model = CircuitModel(num_qubits=n)
    for gate, qubits, *params in ops:
        model.operations.append(
            model.new_operation(gate, tuple(qubits), tuple(params[0]) if params else ())
        )
    return model


def noise(p1: float = 0.0, p2: float = 0.0) -> NoiseProfile:
    return NoiseProfile(True, p1, p2, 0.0)


# ── 含雜訊的密度矩陣 ────────────────────────────────────
def test_the_result_carries_the_noisy_density_matrix_and_it_is_a_valid_state() -> None:
    model = model_of(2, ("h", (0,)), ("cx", (0, 1)))
    result = run_simulation(
        SimRequest(model.snapshot(), Experiment(("Z",), 64, 1, noise(0.01, 0.05)))
    )
    rho = result.density_matrix
    assert rho is not None and rho.shape == (4, 4)
    assert np.allclose(rho, rho.conj().T, atol=TOL)  # Hermitian
    assert np.trace(rho).real == pytest.approx(1.0, abs=TOL)  # 跡 = 1
    assert np.linalg.eigvalsh(rho).min() > -1e-12  # 半正定
    assert I.state_fidelity(DensityMatrix(rho), Statevector(result.statevector)) == pytest.approx(
        result.fidelity, abs=TOL
    )


def test_there_is_no_density_matrix_without_noise_or_without_a_pure_state() -> None:
    model = model_of(2, ("h", (0,)), ("cx", (0, 1)))
    quiet = run_simulation(
        SimRequest(model.snapshot(), Experiment(("Z",), 64, 1, NoiseProfile(False)))
    )
    assert quiet.density_matrix is None  # 沒有雜訊：理想態就是純態，看 statevector
    mid = model_of(1, ("h", (0,)), ("measure", (0,)), ("h", (0,)))
    result = run_simulation(
        SimRequest(mid.snapshot(), Experiment(("Z",), 64, 1, noise(0.01, 0.05)))
    )
    assert result.density_matrix is None and result.state_unavailable == "measure"


def test_the_noisy_bell_state_matches_a_hand_computed_pauli_error_analysis() -> None:
    """H（p1）→ CX（p2），從 |00⟩ 出發，末態和理想的 Bell 態 Φ⁺ 的保真度（手算）。

    雜訊是 Pauli 通道：H 之後 q0 有 p1/4 的機率各自發生 X、Y、Z，經過 CX 傳播成 XX、YX、ZI；
    CX 之後整體去極化：II 留 1−15p2/16，其他 15 種 Pauli 各 p2/16。
    Φ⁺ 的穩定子群是 {II, XX, ZZ, YY}：發生這些錯誤，態不變，所以
    F = 這四種錯誤的總機率（逐一把兩個通道的機率「卷積」起來，見各行註解）。
    """
    p1, p2 = 0.1, 0.05
    a0, a1 = 1 - 0.75 * p1, p1 / 4  # H 之後的錯誤：II 與（傳播後的）XX、ZI、YX
    b0, b1 = 1 - 15 * p2 / 16, p2 / 16  # CX 之後的全域去極化
    c_ii = a0 * b0 + 3 * a1 * b1  # II：不出錯，或兩邊的錯誤剛好相消
    c_xx = (
        a0 * b1 + a1 * b0 + 2 * a1 * b1
    )  # XX：只有 CX 的 XX 錯誤；或只有 H 的 XX（傳播）；或其他組合成 XX
    c_zz = (
        a0 * b1 + 3 * a1 * b1
    )  # ZZ、YY：沒有任何傳播後的單一錯誤等於它們，只能靠 CX 的錯誤或兩個錯誤相乘
    expected = c_ii + c_xx + 2 * c_zz
    model = model_of(2, ("h", (0,)), ("cx", (0, 1)))
    result = run_simulation(SimRequest(model.snapshot(), Experiment(("Z",), 64, 1, noise(p1, p2))))
    assert expected == pytest.approx(0.915, abs=1e-12)  # 代入數字
    assert result.fidelity == pytest.approx(expected, abs=TOL)
    rho = DensityMatrix(result.density_matrix)
    assert I.purity(rho) < 1.0 and I.negativity(rho, [0]) > 0.0  # 髒了，但還有糾纏


# ── 通道：過程保真度 ───────────────────────────────────
@pytest.mark.parametrize("p", [0.0, 0.02, 0.1, 0.4])
def test_a_chain_of_single_qubit_gates_has_the_compounded_depolarizing_fidelity(p) -> None:
    """每個閘去極化 p：k 個閘 = 去極化 p' = 1−(1−p)^k，過程保真度 = 1 − p' + p'/4。"""
    for k in (1, 2, 3):
        model = model_of(1, *[("h", (0,))] * k)
        channel = noisy_channel(model, noise(p1=p))
        p_total = 1 - (1 - p) ** k
        expected = 1 - p_total + p_total / 4
        assert I.process_fidelity(channel, circuit_operator(model)) == pytest.approx(
            expected, abs=TOL
        )


@pytest.mark.parametrize(
    "gate", ["cx", "cz", "swap", "ch", "iswap", "ecr", "crx", "rzz", "dcx_like"]
)
def test_every_two_qubit_gate_gets_its_noise_exactly_once_in_the_channel(gate) -> None:
    """單獨一個雙位元閘：過程保真度 = 1 − p2 + p2/16（只套一次去極化；CH、iSWAP、ECR 不能被拆開重複套）。"""
    p2 = 0.2
    if gate == "dcx_like":  # 兩個 CX：各套一次，合起來等於去極化 1−(1−p2)²
        model = model_of(2, ("cx", (0, 1)), ("cx", (1, 0)))
        p_total = 1 - (1 - p2) ** 2
        expected = 1 - p_total + p_total / 16
    else:
        params = [("0.7",)] if gate in ("crx", "rzz") else []
        model = model_of(2, (gate, (0, 1), *params))
        expected = 1 - p2 + p2 / 16
    channel = noisy_channel(model, noise(p2=p2))
    assert I.process_fidelity(channel, circuit_operator(model)) == pytest.approx(expected, abs=TOL)


def test_a_mixed_circuit_matches_the_hand_computed_pauli_channel() -> None:
    """H（p1，q0）→ CX（p2）。理由見 test_the_noisy_bell_state_has_the_analytic_purity_and_entanglement。"""
    p1, p2 = 0.1, 0.05
    model = model_of(2, ("h", (0,)), ("cx", (0, 1)))
    channel = noisy_channel(model, noise(p1, p2))
    expected = (1 - 0.75 * p1) * (1 - 15 * p2 / 16) + 3 * p1 * p2 / 64
    assert I.process_fidelity(channel, circuit_operator(model)) == pytest.approx(expected, abs=TOL)
    d = 4
    f_pro = I.process_fidelity(channel, circuit_operator(model))
    assert I.average_gate_fidelity(channel, circuit_operator(model)) == pytest.approx(
        (d * f_pro + 1) / (d + 1), abs=TOL
    )


def test_without_noise_the_channel_is_the_ideal_unitary() -> None:
    model = model_of(2, ("h", (0,)), ("cx", (0, 1)), ("t", (1,)))
    channel = noisy_channel(model, NoiseProfile(False))
    assert channel == SuperOp(circuit_operator(model))
    assert I.process_fidelity(channel, circuit_operator(model)) == pytest.approx(1.0, abs=TOL)


def test_the_channel_applied_to_zero_equals_the_aer_density_matrix_of_the_same_run() -> None:
    """兩個不同的 Aer 方法（density_matrix 與 superop）對同一個雜訊模型必須給出同一個末態。"""
    model = model_of(3, ("h", (0,)), ("cx", (0, 1)), ("cx", (1, 2)), ("ry", (2,), ("0.6",)))
    profile = noise(0.03, 0.08)
    run = run_simulation(SimRequest(model.snapshot(), Experiment(("Z",), 16, 1, profile)))
    from_channel = DensityMatrix.from_label("000").evolve(noisy_channel(model, profile))
    assert np.allclose(from_channel.data, run.density_matrix, atol=TOL)


def test_the_channel_does_not_include_readout_error() -> None:
    model = model_of(1, ("h", (0,)))
    with_readout = noisy_channel(model, NoiseProfile(True, 0.0, 0.0, 0.3))
    assert I.process_fidelity(with_readout, circuit_operator(model)) == pytest.approx(1.0, abs=TOL)


def test_not_unitary_or_too_big_circuits_get_plain_errors() -> None:
    with pytest.raises(AnalysisError, match="中途測量"):
        circuit_operator(model_of(1, ("h", (0,)), ("measure", (0,)), ("h", (0,))))
    big = model_of(MAX_CHANNEL_QUBITS + 1, ("h", (0,)))
    with pytest.raises(AnalysisError, match="最多支援 5 個量子位元"):
        noisy_channel(big, noise(0.01, 0.01))
    # 結尾的測量不算：單純的測量不會讓電路變成「非么正」
    assert circuit_operator(model_of(1, ("h", (0,)), ("measure", (0,)))).dim == (2, 2)


def test_a_five_qubit_channel_is_computed_and_stays_a_valid_channel() -> None:
    model = model_of(5, *[("h", (q,)) for q in range(5)], ("cx", (0, 1)), ("cx", (3, 4)))
    channel = noisy_channel(model, noise(0.01, 0.03))
    assert channel.dim == (32, 32)
    assert channel.is_cptp(atol=1e-8)
    assert 0.0 < I.process_fidelity(channel, circuit_operator(model)) < 1.0


# ── 參考 ──────────────────────────────────────────────
def ids(choices) -> set[str]:
    return {c.id for c in choices}


def test_the_choices_depend_on_the_qubit_count_and_always_start_with_ideal() -> None:
    two, three = reference_choices(2), reference_choices(3)
    assert two[0].id == IDEAL and three[0].id == IDEAL
    assert {ZERO, PLUS} <= ids(two) and {ZERO, PLUS} <= ids(three)
    assert "template:bell.phi_plus" in ids(two) and "template:bell.phi_plus" not in ids(three)
    assert "template:ghz" in ids(three) and "template:w" in ids(three)
    # 有中途測量的範本（隱形傳態、演算法的測量…）沒有單一的末態，不能當參考
    assert "template:teleport" not in ids(three)
    for choice in (*two, *three):
        if choice.id != IDEAL:
            assert build_reference(choice.id, 2 if choice in two else 3).num_qubits in (2, 3)


def test_reference_states_match_their_textbook_vectors() -> None:
    assert reference_state(ZERO, 2).equiv(Statevector([1, 0, 0, 0]))
    assert reference_state(PLUS, 2).equiv(Statevector([0.5, 0.5, 0.5, 0.5]))
    assert reference_state("template:bell.phi_plus", 2).equiv(Statevector([S, 0, 0, S]))
    assert reference_state("template:bell.psi_minus", 2).equiv(Statevector([0, S, -S, 0]))
    ghz = np.zeros(8)
    ghz[0] = ghz[7] = S
    assert reference_state("template:ghz", 3).equiv(Statevector(ghz))
    w = np.zeros(8)
    w[[1, 2, 4]] = 1 / math.sqrt(3)  # |001⟩ + |010⟩ + |100⟩（little-endian 索引 1、2、4）
    assert reference_state("template:w", 3).equiv(Statevector(w))


def test_reference_operators_match_the_textbook_matrices() -> None:
    h = np.array([[1, 1], [1, -1]]) / math.sqrt(2)
    assert np.allclose(reference_operator(PLUS, 2).data, np.kron(h, h), atol=TOL)
    assert np.allclose(reference_operator(ZERO, 3).data, np.eye(8), atol=TOL)
    bell = reference_operator("template:bell.phi_plus", 2)
    assert np.allclose(bell.data[:, 0], [S, 0, 0, S], atol=TOL)  # 第一行 = 對 |00⟩ 的作用


def test_the_ideal_reference_and_impossible_ones_are_refused_with_plain_messages() -> None:
    with pytest.raises(AnalysisError, match="就是目前的電路本身"):
        build_reference(IDEAL, 2)
    with pytest.raises(AnalysisError, match="不能用"):
        build_reference("template:bell.phi_plus", 3)  # Bell 只有 2 個位元
    with pytest.raises(AnalysisError, match="不能用"):
        build_reference("template:no-such-template", 2)
    with pytest.raises(AnalysisError, match="不能用"):
        build_reference("template:teleport", 3)


def test_a_users_own_template_shows_up_as_a_reference_for_its_qubit_count(tmp_path) -> None:
    from qcs.core.templates.user import refresh_user_templates

    try:
        model = model_of(2, ("h", (0,)), ("s", (1,)))
        save_user_template(tmp_path, "我的態", model)
        assert refresh_user_templates(tmp_path) == []
        mine = [c for c in reference_choices(2) if c.group == "user"]
        assert [c.template_id for c in mine] == ["user.我的態"]
        assert not [c for c in reference_choices(3) if c.group == "user"]
        # H(q0)、S(q1)：q0 是 |+⟩，q1 是 |0⟩（S 不改變 |0⟩）
        assert reference_state(mine[0].id, 2).equiv(Statevector([S, S, 0, 0]))
    finally:
        TEMPLATES.unregister_owner("user")
