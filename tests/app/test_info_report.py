"""「量子資訊」面板的報告：每個數字和 qiskit.quantum_info 一致；不適用的項目有白話原因。"""

from __future__ import annotations

import math

import numpy as np
import pytest
import qiskit.quantum_info as qi
from qiskit.quantum_info import DensityMatrix, Statevector

from qcs.app.info_report import MAX_INFO_QUBITS, build_report, exact_probabilities
from qcs.core.analysis.info import AnalysisError

S = 1 / math.sqrt(2)
BELL = Statevector([S, 0, 0, S])
TOL = 1e-10


def test_a_bell_state_report_has_the_known_values() -> None:
    r = build_report(BELL, subsystem=[0], pauli_text="ZZ + XX - YY")
    assert (
        r.pure
        and r.purity == pytest.approx(1.0, abs=TOL)
        and r.entropy == pytest.approx(0.0, abs=TOL)
    )
    assert r.entanglement_entropy == pytest.approx(1.0, abs=TOL)
    assert r.negativity == pytest.approx(0.5, abs=TOL) and r.log_negativity == pytest.approx(
        1.0, abs=TOL
    )
    assert r.concurrence == pytest.approx(1.0, abs=TOL)
    assert r.mutual_information == pytest.approx(2.0, abs=TOL)  # 純態：I(A:B) = 2·S(A)
    assert r.schmidt.rank == 2 and r.schmidt.coefficients == pytest.approx([S, S], abs=TOL)
    assert r.pauli.value == pytest.approx(3.0, abs=TOL)
    assert r.reasons.keys() >= {"state_fidelity", "trace_distance"}  # 沒給參考


def test_report_values_match_qiskit_for_random_states_and_every_subsystem() -> None:
    for n, seed in ((2, 1), (3, 2), (4, 3)):
        psi = qi.random_statevector(2**n, seed=seed)
        for sub in ([0], [n - 1], [0, 1] if n > 2 else [1]):
            r = build_report(psi, subsystem=sub)
            traced = [q for q in range(n) if q not in sub]
            assert r.entanglement_entropy == pytest.approx(
                qi.entropy(qi.partial_trace(psi, traced)), abs=TOL
            )
            assert r.negativity == pytest.approx(qi.negativity(psi, sub), abs=TOL)
            assert r.purity == pytest.approx(1.0, abs=TOL)


def test_a_mixed_state_has_no_entanglement_entropy_or_schmidt_but_still_has_negativity() -> None:
    rho = qi.random_density_matrix(4, seed=5)
    r = build_report(rho, subsystem=[0])
    assert not r.pure and 0.25 <= r.purity < 1.0
    assert r.entanglement_entropy is None and "純態" in r.reasons["entanglement_entropy"]
    assert r.schmidt is None and "混合態" in r.reasons["schmidt"]
    assert r.negativity == pytest.approx(qi.negativity(rho, [0]), abs=TOL)
    assert r.mutual_information == pytest.approx(
        qi.entropy(qi.partial_trace(rho, [1]))
        + qi.entropy(qi.partial_trace(rho, [0]))
        - qi.entropy(rho),
        abs=TOL,
    )
    assert r.entropy == pytest.approx(qi.entropy(rho), abs=TOL)


def test_the_fidelity_and_trace_distance_are_against_the_chosen_reference() -> None:
    noisy = DensityMatrix(0.8 * np.outer(BELL.data, BELL.data.conj()) + 0.2 * np.eye(4) / 4)
    r = build_report(noisy, reference=BELL)
    assert r.state_fidelity == pytest.approx(0.85, abs=TOL)  # F = 0.8 + 0.2/4 = 0.85
    assert r.trace_distance == pytest.approx(0.15, abs=1e-9)  # D = 0.2·(3/4) = 0.15
    other = build_report(noisy, reference=Statevector.from_label("00"))
    assert other.state_fidelity == pytest.approx(0.5 * 0.8 + 0.2 / 4, abs=TOL)


def test_three_qubits_have_no_concurrence_and_one_qubit_has_no_subsystem() -> None:
    three = build_report(qi.random_statevector(8, seed=1))
    assert three.concurrence is None and "兩個量子位元" in three.reasons["concurrence"]
    one = build_report(Statevector.from_label("+"))
    assert (
        one.entanglement_entropy is None
        and "只有一個量子位元" in one.reasons["entanglement_entropy"]
    )
    assert one.purity == pytest.approx(1.0, abs=TOL)


def test_a_bad_pauli_expression_is_explained_without_losing_the_other_numbers() -> None:
    r = build_report(BELL, pauli_text="ZZZ")
    assert r.pauli is None and "要寫滿 2 個字" in r.reasons["pauli"]
    assert r.entanglement_entropy == pytest.approx(1.0, abs=TOL)
    assert (
        build_report(BELL, pauli_text="").pauli is None
        and "pauli" not in build_report(BELL).reasons
    )


def test_a_bad_subsystem_is_explained_per_item() -> None:
    r = build_report(BELL, subsystem=[0, 1])  # 把全部的位元都放進 A：不能分成兩邊
    assert (
        r.entanglement_entropy is None
        and "不能是空的，也不能是全部" in r.reasons["entanglement_entropy"]
    )
    assert r.purity == pytest.approx(1.0, abs=TOL)  # 其他項照常


def test_exact_versus_sampled_uses_the_exact_probabilities_of_the_state() -> None:
    exact = exact_probabilities(BELL.data)
    assert exact == {"00": pytest.approx(0.5), "11": pytest.approx(0.5)}
    r = build_report(BELL, exact_probabilities=exact, counts={"00": 2100, "11": 1996})
    assert r.comparison.shots == 4096 and r.comparison.max_abs_z < 3
    assert build_report(BELL, exact_probabilities=exact).comparison is None  # 沒有取樣結果


def test_too_many_qubits_is_refused_with_the_limit_in_the_message() -> None:
    big = Statevector.from_label("0" * (MAX_INFO_QUBITS + 1))
    with pytest.raises(AnalysisError, match=f"最多支援 {MAX_INFO_QUBITS} 個量子位元"):
        build_report(big)
    build_report(Statevector.from_label("0" * MAX_INFO_QUBITS))  # 剛好在上限：可以


def test_pure_report_skips_dense_eigensolvers(monkeypatch):
    psi = qi.random_statevector(256, seed=123)
    sub = [0, 3, 6]
    expected = build_report(DensityMatrix(psi), subsystem=sub)

    def forbidden(*args, **kwargs):
        pytest.fail("pure report must reuse the Schmidt spectrum")

    monkeypatch.setattr(np.linalg, "eigvalsh", forbidden)
    monkeypatch.setattr(np.linalg, "eigh", forbidden)
    for state in (psi, psi.data):
        report = build_report(state, subsystem=sub)
        for key in (
            "purity",
            "entropy",
            "entanglement_entropy",
            "mutual_information",
            "negativity",
            "log_negativity",
        ):
            assert getattr(report, key) == pytest.approx(getattr(expected, key), abs=1e-10)
