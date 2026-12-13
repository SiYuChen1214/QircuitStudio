"""An identity shift changes absolute energies, not states, gaps, or thermal populations."""

import math

import numpy as np
import pytest
from qiskit.quantum_info import SparsePauliOp

from qcs.core.physics.evolution import evolve_exact
from qcs.core.physics.exact import gibbs_state, ground_energy, ground_state, lowest_eigenpairs


@pytest.mark.parametrize("qubits", [2, 9])
@pytest.mark.parametrize("shift", [1e15, -1e15, 1e17])
def test_uniform_field_keeps_state_and_gap_when_absolute_levels_round_together(qubits, shift):
    # Independent spins: the unique ground state is |−⟩⊗n, and the first excited
    # level is n-fold degenerate. At 1e17 even float(E1) − float(E0) is unreliable.
    terms = [("I" * qubits, shift)]
    terms.extend(("I" * i + "X" + "I" * (qubits - i - 1), 1.0) for i in range(qubits))
    operator = SparsePauliOp.from_list(terms)
    result = ground_state(operator)
    expected = np.array([(-1.0) ** i.bit_count() for i in range(1 << qubits)]) / math.sqrt(
        1 << qubits
    )
    assert result.gap == pytest.approx(2.0, abs=1e-10, rel=0)
    assert abs(np.vdot(expected, result.state)) ** 2 == pytest.approx(1, abs=1e-10, rel=0)
    assert result.energy == ground_energy(operator) == shift - qubits
    levels, vectors = lowest_eigenpairs(operator, 3)
    np.testing.assert_array_equal(levels, [shift - qubits, *([shift + (2 - qubits)] * 2)])
    np.testing.assert_allclose(vectors.conj().T @ vectors, np.eye(3), atol=1e-10, rtol=0)


@pytest.mark.parametrize("beta", [-0.6, 1.1])
def test_shifted_gibbs_state_preserves_boltzmann_weights(beta):
    # 1e17 ± 1 round to the very same binary64 number.
    op = SparsePauliOp.from_list([("I", 1e17), ("Z", 1.0)])
    expected = np.diag(np.exp([-beta, beta])) / (2 * math.cosh(beta))
    np.testing.assert_allclose(gibbs_state(op, beta), expected, rtol=0, atol=1e-12)


def test_identity_only_is_degenerate_and_nonhermitian_identity_is_rejected():
    for n in (2, 9):
        op = SparsePauliOp("I" * n, coeffs=[-3.25])
        report = ground_state(op)
        assert report.energy == -3.25 and report.gap == 0
        values, vectors = lowest_eigenpairs(op, 4)
        np.testing.assert_array_equal(values, np.full(4, -3.25))
        np.testing.assert_allclose(vectors.conj().T @ vectors, np.eye(4), atol=1e-12)
    with pytest.raises(ValueError):
        ground_state(SparsePauliOp.from_list([("I", 1j), ("X", 1)]))


def test_diagonalization_does_not_remove_the_time_evolution_phase():
    op = SparsePauliOp.from_list([("I", 0.71), ("Z", -0.45)])
    ground_state(op)
    state = np.array([1.0, 1.0j]) / math.sqrt(2)
    expected = np.exp(-0.42j * np.array([0.71 - 0.45, 0.71 + 0.45])) * state
    np.testing.assert_allclose(evolve_exact(op, state, 0.42), expected, atol=1e-12, rtol=0)
