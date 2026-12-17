"""Cancellation of coincident sparse entries must not depend on term order.

Pauli strings are written with q0 leftmost (the reverse of Qiskit labels).
"""

from itertools import permutations

import numpy as np
import pytest

from qcs.core.analysis.pauli_expr import pauli_expectation

ORDERS = list(permutations(range(3)))


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize(("large", "small"), [(1e16, 1.0), (1e10, 1e-5)])
@pytest.mark.parametrize("mixed", [False, True])
def test_diagonal_cancellation_does_not_depend_on_order(order, large, small, mixed):
    probabilities = np.array([0.25, 0.25, 0, 0, 0, 0, 0.25, 0.25])
    state = np.diag(probabilities) if mixed else np.sqrt(probabilities)
    terms = (f"{large}*IIZ", f"{small}*ZII", f"(-{large})*IZI")
    result = pauli_expectation(state, " + ".join(terms[i] for i in order), 3)
    assert result.value == pytest.approx(0, abs=1e-15)
    assert result.variance == pytest.approx(small**2, rel=1e-12, abs=0)


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("gate", ["X", "Y"])
def test_flipped_support_keeps_real_and_imaginary_entries(order, gate):
    state = np.diag([0.25, 0.25, 0, 0, 0.25, 0.25, 0, 0])
    terms = (f"1e16*II{gate}", f"1.0*ZI{gate}", f"(-1e16)*IZ{gate}")
    result = pauli_expectation(state, " + ".join(terms[i] for i in order), 3)
    assert result.value == pytest.approx(0, abs=1e-15)
    assert result.variance == pytest.approx(1.0, rel=1e-12, abs=0)


@pytest.mark.parametrize("order", list(permutations(range(4))))
@pytest.mark.parametrize("mixed", [False, True])
def test_near_equal_large_terms_keep_the_small_residual(order, mixed):
    probabilities = np.zeros(16)
    probabilities[[0, 15]] = 0.5
    state = np.diag(probabilities) if mixed else np.sqrt(probabilities)
    terms = (
        "1e16*IIIZ",
        "5000000000000001*IIZI",
        "(-1e16)*IZII",
        "(-5000000000000000)*ZIII",
    )
    result = pauli_expectation(state, " + ".join(terms[i] for i in order), 4)
    assert result.value == pytest.approx(0, abs=1e-15)
    assert result.variance == pytest.approx(1.0, rel=1e-12, abs=0)
