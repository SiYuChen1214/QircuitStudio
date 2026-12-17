"""量子資訊分析量：每一個都和 qiskit.quantum_info 直接計算的結果比對（1e-10），再用已知的解析值檢查。

隨機態用固定的 seed（可重現）。位元順序一律是 Qiskit 的 little-endian（q0 是最低位）。
"""

from __future__ import annotations

import math

import numpy as np
import pytest
import qiskit.quantum_info as qi
from qiskit.quantum_info import DensityMatrix, Operator, Statevector

from qcs.core.analysis import info as I  # noqa: N812 - 測試裡常用的簡寫
from qcs.core.analysis.info import AnalysisError
from qcs.core.analysis.pauli_expr import parse_pauli_expression, pauli_expectation

pytestmark = pytest.mark.reference

TOL = 1e-10
S = 1 / math.sqrt(2)


def bell(kind: str = "phi+") -> Statevector:
    """Bell 態（little-endian：基底 |q1 q0⟩ 的索引 = 2·q1 + q0）。"""
    vec = {
        "phi+": [S, 0, 0, S],
        "phi-": [S, 0, 0, -S],
        "psi+": [0, S, S, 0],
        "psi-": [0, S, -S, 0],
    }[kind]
    return Statevector(np.array(vec, dtype=complex))


def ghz(n: int) -> Statevector:
    vec = np.zeros(2**n, dtype=complex)
    vec[0] = vec[-1] = S
    return Statevector(vec)


RANDOM_PURE = [
    qi.random_statevector(2**n, seed=100 + n + k) for n in (2, 3, 4, 5) for k in range(3)
]
RANDOM_MIXED = [
    qi.random_density_matrix(2**n, seed=200 + n + k) for n in (2, 3, 4) for k in range(3)
]


# ── 純度與熵 ───────────────────────────────────────────
@pytest.mark.parametrize("state", [*RANDOM_PURE, *RANDOM_MIXED])
def test_purity_matches_qiskit(state) -> None:
    assert I.purity(state) == pytest.approx(qi.purity(DensityMatrix(state)), abs=TOL)


@pytest.mark.parametrize("state", [*RANDOM_PURE, *RANDOM_MIXED])
def test_von_neumann_entropy_matches_qiskit(state) -> None:
    assert I.von_neumann_entropy(state) == pytest.approx(qi.entropy(DensityMatrix(state)), abs=TOL)
    assert I.von_neumann_entropy(state, base=math.e) == pytest.approx(
        qi.entropy(DensityMatrix(state), base=math.e), abs=TOL
    )


@pytest.mark.parametrize("state", RANDOM_MIXED)
def test_reduced_state_matches_qiskit_for_every_choice_of_kept_qubits(state) -> None:
    n = int(math.log2(state.dim))
    for keep in ([0], [n - 1], [0, n - 1], list(range(n - 1))):
        ours = I.reduced_state(state, keep)
        traced = [q for q in range(n) if q not in keep]
        theirs = qi.partial_trace(state, traced)
        assert np.allclose(ours.data, theirs.data, atol=TOL), keep


@pytest.mark.parametrize("state", RANDOM_PURE)
def test_entanglement_entropy_matches_qiskit_for_every_bipartition(state) -> None:
    n = int(math.log2(state.dim))
    for size in range(1, n):
        for first in range(n - size + 1):
            part = list(range(first, first + size))
            theirs = qi.entropy(qi.partial_trace(state, [q for q in range(n) if q not in part]))
            assert I.entanglement_entropy(state, part) == pytest.approx(theirs, abs=TOL), part


@pytest.mark.parametrize("state", RANDOM_PURE)
def test_the_entropy_of_a_pure_state_is_the_same_from_either_side(state) -> None:
    n = int(math.log2(state.dim))
    for q in range(n):
        rest = [r for r in range(n) if r != q]
        assert I.entanglement_entropy(state, [q]) == pytest.approx(
            I.entanglement_entropy(state, rest), abs=1e-9
        )


@pytest.mark.parametrize("state", RANDOM_MIXED)
def test_mutual_information_matches_qiskit(state) -> None:
    n = int(math.log2(state.dim))
    a, b = [0], [n - 1]
    s_a = qi.entropy(qi.partial_trace(state, [q for q in range(n) if q not in a]))
    s_b = qi.entropy(qi.partial_trace(state, [q for q in range(n) if q not in b]))
    s_ab = qi.entropy(qi.partial_trace(state, [q for q in range(n) if q not in a + b]))
    assert I.mutual_information(state, a, b) == pytest.approx(s_a + s_b - s_ab, abs=TOL)


# ── Schmidt 分解 ───────────────────────────────────────
@pytest.mark.parametrize("state", RANDOM_PURE)
def test_schmidt_coefficients_match_qiskit(state) -> None:
    n = int(math.log2(state.dim))
    for part in ([0], [n - 1], list(range(max(1, n // 2)))):
        ours = I.schmidt_decomposition(state, part)
        # qiskit 的 schmidt_decomposition 給 (係數, 向量, 向量) 的清單，係數由大到小
        theirs = np.array([c for c, _a, _b in qi.schmidt_decomposition(state, part)])
        assert np.allclose(ours.coefficients[: len(theirs)], theirs, atol=TOL), part
        assert np.sum(ours.coefficients**2) == pytest.approx(1.0, abs=TOL)
        assert ours.entropy == pytest.approx(I.entanglement_entropy(state, part), abs=TOL)


def test_schmidt_rank_and_entropy_of_known_states() -> None:
    assert I.schmidt_decomposition(bell(), [0]).rank == 2
    assert I.schmidt_decomposition(bell(), [0]).coefficients == pytest.approx([S, S], abs=TOL)
    product = Statevector.from_label("+0")
    assert I.schmidt_decomposition(product, [0]).rank == 1
    assert I.schmidt_decomposition(product, [0]).entropy == pytest.approx(0.0, abs=TOL)
    assert I.schmidt_decomposition(ghz(3), [0]).rank == 2  # GHZ 切成 1｜2，秩 2、熵 1
    assert I.schmidt_decomposition(ghz(3), [0, 1]).entropy == pytest.approx(1.0, abs=TOL)


# ── concurrence、negativity ────────────────────────────
@pytest.mark.parametrize(
    "state", [*[s for s in RANDOM_PURE if s.dim == 4], *[s for s in RANDOM_MIXED if s.dim == 4]]
)
def test_concurrence_matches_qiskit(state) -> None:
    assert I.concurrence(state) == pytest.approx(qi.concurrence(DensityMatrix(state)), abs=TOL)


@pytest.mark.parametrize("state", [*RANDOM_PURE, *RANDOM_MIXED])
def test_negativity_matches_qiskit_for_every_bipartition(state) -> None:
    n = int(math.log2(state.dim))
    for part in ([0], [n - 1], [0, n - 1]) if n > 2 else ([0], [1]):
        if len(part) >= n:
            continue
        assert I.negativity(state, part) == pytest.approx(qi.negativity(state, part), abs=TOL), part


def test_negativity_defaults_to_transposing_q0() -> None:
    state = RANDOM_MIXED[0]
    assert I.negativity(state) == pytest.approx(qi.negativity(state, [0]), abs=TOL)


# ── 保真度、跡距離 ─────────────────────────────────────
@pytest.mark.parametrize("n", [2, 3])
def test_state_fidelity_matches_qiskit_for_all_pure_and_mixed_pairs(n) -> None:
    pure = [s for s in RANDOM_PURE if s.dim == 2**n]
    mixed = [s for s in RANDOM_MIXED if s.dim == 2**n]
    for a in (*pure, *mixed):
        for b in (*pure, *mixed):
            ours = I.state_fidelity(a, b)
            theirs = qi.state_fidelity(a, b)
            assert ours == pytest.approx(theirs, abs=TOL)


def test_trace_distance_of_pure_states_is_sqrt_one_minus_overlap_squared() -> None:
    """純態的解析式 D = √(1 − |⟨ψ|φ⟩|²)；和 qiskit 的內積（獨立算）比對。"""
    for a in RANDOM_PURE[:6]:
        for b in RANDOM_PURE[:6]:
            if a.dim != b.dim:
                continue
            overlap = abs(a.inner(b)) ** 2
            assert I.trace_distance(a, b) == pytest.approx(
                math.sqrt(max(1 - overlap, 0.0)), abs=1e-7
            )


def test_trace_distance_of_mixed_states_matches_the_definition_via_singular_values() -> None:
    """D = ½‖ρ−σ‖₁，用「奇異值總和」（另一種算法：核範數）獨立比對。"""
    for a, b in zip(RANDOM_MIXED, reversed(RANDOM_MIXED), strict=True):
        if a.dim != b.dim:
            continue
        nuclear = np.linalg.norm(a.data - b.data, ord="nuc")
        assert I.trace_distance(a, b) == pytest.approx(0.5 * nuclear, abs=TOL)


def test_trace_distance_bounds_and_symmetry() -> None:
    a, b = RANDOM_MIXED[0], RANDOM_MIXED[1]
    assert I.trace_distance(a, a) == pytest.approx(0.0, abs=TOL)
    assert I.trace_distance(a, b) == pytest.approx(I.trace_distance(b, a), abs=TOL)
    # Fuchs–van de Graaf：1 − √F ≤ D ≤ √(1 − F)
    f, d = I.state_fidelity(a, b), I.trace_distance(a, b)
    assert 1 - math.sqrt(f) - 1e-9 <= d <= math.sqrt(1 - f) + 1e-9


# ── 已知的解析值 ───────────────────────────────────────
@pytest.mark.parametrize("kind", ["phi+", "phi-", "psi+", "psi-"])
def test_bell_states_are_maximally_entangled(kind) -> None:
    state = bell(kind)
    assert I.entanglement_entropy(state, [0]) == pytest.approx(1.0, abs=TOL)
    assert I.entanglement_entropy(state, [1]) == pytest.approx(1.0, abs=TOL)
    assert I.concurrence(state) == pytest.approx(1.0, abs=TOL)
    assert I.negativity(state, [0]) == pytest.approx(0.5, abs=TOL)
    assert I.logarithmic_negativity(state, [0]) == pytest.approx(1.0, abs=TOL)
    assert I.purity(state) == pytest.approx(1.0, abs=TOL)
    assert I.von_neumann_entropy(state) == pytest.approx(0.0, abs=TOL)  # 整體是純態
    assert I.purity(I.reduced_state(state, [0])) == pytest.approx(0.5, abs=TOL)


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_the_maximally_mixed_state_has_purity_one_over_two_to_the_n(n) -> None:
    rho = DensityMatrix(np.eye(2**n) / 2**n)
    assert I.purity(rho) == pytest.approx(1 / 2**n, abs=TOL)
    assert I.von_neumann_entropy(rho) == pytest.approx(n, abs=TOL)  # S = n 位元


def test_product_states_have_no_entanglement() -> None:
    product = Statevector.from_label("+1")
    assert I.concurrence(product) == pytest.approx(0.0, abs=TOL)
    assert I.negativity(product, [0]) == pytest.approx(0.0, abs=TOL)
    assert I.entanglement_entropy(product, [0]) == pytest.approx(0.0, abs=TOL)
    assert I.mutual_information(product, [0], [1]) == pytest.approx(0.0, abs=TOL)


def test_ghz_states_across_every_cut() -> None:
    for n in (3, 4, 5):
        state = ghz(n)
        for q in range(n):
            assert I.entanglement_entropy(state, [q]) == pytest.approx(1.0, abs=TOL)
        assert I.entanglement_entropy(state, [0, 1]) == pytest.approx(1.0, abs=TOL)
        assert I.negativity(state, [0]) == pytest.approx(0.5, abs=TOL)


def test_a_noisy_bell_state_has_known_concurrence_and_negativity() -> None:
    """Werner 態 ρ = (1−p)|Φ⁺⟩⟨Φ⁺| + p·I/4：concurrence = max(0, 1 − 3p/2)，negativity = max(0, (1 − 3p/2)/2)。"""
    for p in (0.0, 0.2, 0.5, 2 / 3, 0.8, 1.0):
        rho = DensityMatrix((1 - p) * np.outer(bell().data, bell().data.conj()) + p * np.eye(4) / 4)
        expected = max(0.0, 1 - 1.5 * p)
        assert I.concurrence(rho) == pytest.approx(expected, abs=1e-7)
        assert I.negativity(rho, [0]) == pytest.approx(expected / 2, abs=1e-7)
        assert I.purity(rho) == pytest.approx(
            (1 - p) ** 2 + 2 * (1 - p) * p / 4 + p**2 / 4, abs=TOL
        )  # Tr ρ² = (1−p)² + 2(1−p)p/4 + p²/4


def test_state_fidelity_between_bell_states_and_with_itself() -> None:
    assert I.state_fidelity(bell("phi+"), bell("phi+")) == pytest.approx(1.0, abs=TOL)
    assert I.state_fidelity(bell("phi+"), bell("phi-")) == pytest.approx(0.0, abs=TOL)
    assert I.state_fidelity(bell("phi+"), bell("psi+")) == pytest.approx(0.0, abs=TOL)
    plus_zero, zero_zero = Statevector.from_label("+0"), Statevector.from_label("00")
    assert I.state_fidelity(plus_zero, zero_zero) == pytest.approx(0.5, abs=TOL)
    assert I.trace_distance(plus_zero, zero_zero) == pytest.approx(math.sqrt(0.5), abs=1e-7)


# ── 過程保真度 ─────────────────────────────────────────
def depolarizing(p: float, n: int) -> qi.SuperOp:
    """E(ρ) = (1−p)ρ + p·I/d 的超算符。"""
    d = 2**n
    ident = qi.SuperOp(np.eye(d * d, dtype=complex))
    vec = np.eye(d).reshape(-1, order="F")
    mix = qi.SuperOp(np.outer(vec, vec.conj()) / d)
    return (1 - p) * ident + p * mix


@pytest.mark.parametrize("n", [1, 2])
@pytest.mark.parametrize("p", [0.0, 0.05, 0.3, 1.0])
def test_process_fidelity_of_the_depolarizing_channel_is_one_minus_p_plus_p_over_d_squared(
    n, p
) -> None:
    d = 2**n
    target = Operator(np.eye(d))
    channel = depolarizing(p, n)
    f_pro = I.process_fidelity(channel, target)
    assert f_pro == pytest.approx(1 - p + p / d**2, abs=TOL)
    assert I.average_gate_fidelity(channel, target) == pytest.approx(
        (d * f_pro + 1) / (d + 1), abs=TOL
    )


def test_process_fidelity_matches_qiskit_for_unitaries() -> None:
    a, b = qi.random_unitary(4, seed=1), qi.random_unitary(4, seed=2)
    assert I.process_fidelity(a, a) == pytest.approx(1.0, abs=TOL)
    assert I.process_fidelity(a, b) == pytest.approx(qi.process_fidelity(a, b), abs=TOL)
    assert I.average_gate_fidelity(a, b) == pytest.approx(qi.average_gate_fidelity(a, b), abs=TOL)
    # 解析式：|Tr(U†V)|² / d²
    assert I.process_fidelity(a, b) == pytest.approx(
        abs(np.trace(a.data.conj().T @ b.data)) ** 2 / 16, abs=TOL
    )


# ── Pauli 期望值 ───────────────────────────────────────
@pytest.mark.parametrize("state", [*RANDOM_PURE, *RANDOM_MIXED])
def test_pauli_expectation_matches_qiskit(state) -> None:
    n = int(math.log2(state.dim))
    for text in (
        "Z" * n,
        "X" * n,
        "Y" + "I" * (n - 1),
        f"0.5*{'X' * n} + {'Y' * n} - 0.25*{'I' * n}",
    ):
        ours = pauli_expectation(state, text, n)
        theirs = state.expectation_value(parse_pauli_expression(text, n))
        assert ours.value == pytest.approx(float(np.real(theirs)), abs=TOL), text
        assert ours.variance >= -1e-12


def test_pauli_expectation_of_bell_states() -> None:
    """⟨ZZ⟩ = ⟨XX⟩ = 1（Φ⁺），⟨YY⟩ = −1；ZI、IZ 的期望值是 0。"""
    state = bell("phi+")
    assert pauli_expectation(state, "ZZ", 2).value == pytest.approx(1.0, abs=TOL)
    assert pauli_expectation(state, "XX", 2).value == pytest.approx(1.0, abs=TOL)
    assert pauli_expectation(state, "YY", 2).value == pytest.approx(-1.0, abs=TOL)
    assert pauli_expectation(state, "ZI", 2).value == pytest.approx(0.0, abs=TOL)
    assert pauli_expectation(state, "IZ", 2).value == pytest.approx(0.0, abs=TOL)
    result = pauli_expectation(state, "0.5*XX + YY", 2)
    assert result.value == pytest.approx(0.5 - 1.0, abs=TOL)
    assert [(c, p) for c, p, _v in result.terms] == [(0.5, "XX"), (1.0, "YY")]


def test_pauli_string_order_has_q0_on_the_left() -> None:
    """|10⟩（q0 = 1、q1 = 0）：ZI 看 q0，所以 ⟨ZI⟩ = −1，⟨IZ⟩ = +1。"""
    state = Statevector(np.array([0, 1, 0, 0], dtype=complex))  # Qiskit 索引 1 = q0 為 1
    assert pauli_expectation(state, "ZI", 2).value == pytest.approx(-1.0, abs=TOL)
    assert pauli_expectation(state, "IZ", 2).value == pytest.approx(1.0, abs=TOL)


def test_the_variance_of_a_single_pauli_string_is_one_minus_the_square() -> None:
    state = RANDOM_PURE[0]
    result = pauli_expectation(state, "ZZ", 2)
    assert result.variance == pytest.approx(1 - result.value**2, abs=TOL)
    assert result.std == pytest.approx(math.sqrt(1 - result.value**2), abs=1e-7)


# ── 精確機率 vs 取樣 ───────────────────────────────────
def test_compare_probabilities_against_a_hand_computed_case() -> None:
    exact = {"00": 0.5, "11": 0.5}
    counts = {"00": 520, "11": 480}
    result = I.compare_probabilities(exact, counts)
    assert result.shots == 1000
    rows = {r.outcome: r for r in result.rows}
    assert rows["00"].sampled == pytest.approx(0.52) and rows["00"].difference == pytest.approx(
        0.02
    )
    sigma = math.sqrt(0.5 * 0.5 / 1000)
    assert rows["00"].sigma == pytest.approx(sigma) and rows["00"].z == pytest.approx(0.02 / sigma)
    assert result.total_variation == pytest.approx(0.02)
    assert result.max_abs_difference == pytest.approx(0.02)


def test_compare_probabilities_includes_outcomes_that_only_appear_on_one_side() -> None:
    result = I.compare_probabilities({"00": 1.0}, {"00": 90, "01": 10})
    rows = {r.outcome: r for r in result.rows}
    assert rows["01"].exact == 0.0 and rows["01"].sampled == pytest.approx(0.1)
    assert rows["01"].z is None  # 理論上不該出現：sigma = 0，沒有定義 z
    assert result.total_variation == pytest.approx(0.1)


def test_compare_probabilities_strips_register_spaces_and_matches_the_exact_distribution() -> None:
    state = bell()
    exact = {k: v for k, v in state.probabilities_dict().items() if v > 1e-12}
    from qiskit import QuantumCircuit
    from qiskit_aer import AerSimulator

    qc = QuantumCircuit(2, 2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure([0, 1], [0, 1])
    counts = AerSimulator().run(qc, shots=20000, seed_simulator=5).result().get_counts()
    spaced = {f"{k[0]} {k[1]}": v for k, v in counts.items()}
    result = I.compare_probabilities(exact, spaced)
    assert result.max_abs_z < 4  # 真的取樣，差距在正常的統計波動內
    assert {r.outcome for r in result.rows} == {"00", "11"}


def test_compare_probabilities_without_any_counts_is_an_error() -> None:
    with pytest.raises(AnalysisError, match="沒有任何取樣"):
        I.compare_probabilities({"0": 1.0}, {})


# ── 不適用的情況：白話錯誤 ─────────────────────────────
def test_not_applicable_requests_get_plain_language_errors() -> None:
    mixed = DensityMatrix(np.eye(4) / 4)
    with pytest.raises(AnalysisError, match="只適用於純態"):
        I.entanglement_entropy(mixed, [0])
    with pytest.raises(AnalysisError, match="混合態"):
        I.schmidt_decomposition(mixed, [0])
    with pytest.raises(AnalysisError, match="兩個量子位元"):
        I.concurrence(ghz(3))
    with pytest.raises(AnalysisError, match="至少要有兩個"):
        I.negativity(Statevector.from_label("0"))
    with pytest.raises(AnalysisError, match="不存在的量子位元"):
        I.reduced_state(bell(), [5])
    with pytest.raises(AnalysisError, match="重複"):
        I.reduced_state(ghz(3), [0, 0])
    with pytest.raises(AnalysisError, match="不能是空的"):
        I.entanglement_entropy(bell(), [])
    with pytest.raises(AnalysisError, match="不能是空的，也不能是全部"):
        I.entanglement_entropy(bell(), [0, 1])
    with pytest.raises(AnalysisError, match="量子位元數不同"):
        I.state_fidelity(bell(), ghz(3))
    with pytest.raises(AnalysisError, match="共同的位元"):
        I.mutual_information(ghz(3), [0, 1], [1])


def test_accepts_plain_numpy_arrays_as_states() -> None:
    vec = np.array([S, 0, 0, S], dtype=complex)
    assert I.entanglement_entropy(vec, [0]) == pytest.approx(1.0, abs=TOL)
    assert I.purity(np.outer(vec, vec.conj())) == pytest.approx(1.0, abs=TOL)
    with pytest.raises(AnalysisError, match="2 的次方"):
        I.num_qubits_of(np.zeros(3))
