"""Regression tests for variance on exact Pauli eigenspaces."""

import numpy as np
import pytest

from qcs.core.analysis.pauli_expr import pauli_expectation


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize(("large", "small"), [(1e16, 1.0), (1e10, 1e-5)])
@pytest.mark.parametrize("mixed", [False, True])
def test_variance_preserves_small_term_on_pauli_eigenspace(sign, large, small, mixed):
    if mixed:
        # q1 is in a fixed X eigenspace; q0 is maximally mixed.
        # Pauli strings are written with q0 leftmost, so q1 is the second letter.
        rho = np.array([[1.0, sign], [sign, 1.0]]) / 2
        state = np.kron(rho, np.eye(2) / 2)
        expr = f"{large}*IX + {small}*IZ"
        n = 2
    else:
        state = np.array([1.0, sign]) / np.sqrt(2)
        expr = f"{large}*X + {small}*Z"
        n = 1
    result = pauli_expectation(state, expr, n)
    assert result.value == pytest.approx(sign * large, rel=1e-12, abs=0)
    assert result.variance == pytest.approx(small**2, rel=1e-12, abs=0)


def test_near_eigenstate_does_not_remove_nonzero_variance():
    # Qiskit expectation is close to one, but X does not act as an exact scalar.
    theta = 1e-7
    state = (
        np.cos(theta) * np.array([1.0, 1.0]) + np.sin(theta) * np.array([1.0, -1.0])
    ) / np.sqrt(2)
    large = 1e8
    result = pauli_expectation(state, f"{large}*X + Z", 1)
    expected = (large * np.sin(2 * theta) - np.cos(2 * theta)) ** 2
    assert result.variance == pytest.approx(expected, rel=1e-8)


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("mixed", [False, True])
@pytest.mark.parametrize("constant", ["", " + I"])
def test_single_pauli_on_exact_eigenspace_has_zero_variance(sign, mixed, constant):
    psi = np.array([1.0, sign * 1j]) / np.sqrt(2)
    state = np.outer(psi, psi.conj()) if mixed else psi
    result = pauli_expectation(state, "1e16*Y" + constant, 1)
    assert result.variance == 0.0
