"""analytic_parity：和 Qiskit 的 Pauli 期望值逐項比對（本程式 vs Qiskit 原生）。"""

from __future__ import annotations

import numpy as np
import pytest
from qiskit.quantum_info import Pauli, Statevector

from qcs.core.analysis import analytic_parity


@pytest.mark.parametrize("n", [1, 2, 3, 4, 9])
@pytest.mark.parametrize("basis", ["Z", "X"])
def test_analytic_parity_matches_qiskit_pauli_expectation(n: int, basis: str) -> None:
    rng = np.random.default_rng(7 + n)
    vec = rng.normal(size=2**n) + 1j * rng.normal(size=2**n)
    vec /= np.linalg.norm(vec)
    expected = Statevector(vec).expectation_value(Pauli(basis * n)).real
    assert analytic_parity(vec, basis) == pytest.approx(expected, abs=1e-12)


def test_bell_phi_plus_has_unit_zz_and_xx() -> None:
    bell = np.array([1, 0, 0, 1], dtype=complex) / np.sqrt(2)
    assert analytic_parity(bell, "Z") == pytest.approx(1.0)
    assert analytic_parity(bell, "X") == pytest.approx(1.0)


def test_unknown_basis_is_rejected() -> None:
    with pytest.raises(ValueError):
        analytic_parity(np.array([1, 0], dtype=complex), "Y")
