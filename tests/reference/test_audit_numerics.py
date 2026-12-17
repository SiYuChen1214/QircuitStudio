"""Numerical regression cases with analytic or independent dense-matrix answers."""

import numpy as np
import pytest

from qcs.core.analysis import info, probabilities
from qcs.core.analysis.pauli_expr import PauliExprError, pauli_expectation
from qcs.core.sim import service

pytestmark = pytest.mark.reference


@pytest.mark.parametrize("mixed", [False, True])
def test_small_variance_survives_identity_offset(mixed):
    state = np.diag([0.75, 0.25]) if mixed else np.array([1, 0])
    for text in ["1e-5*X", "1e10*I + 1e-5*X"]:
        result = pauli_expectation(state, text, 1)
        assert result.variance == pytest.approx(1e-10, abs=1e-23)
    if not mixed:
        assert pauli_expectation(state, "1e-5*Z", 1).variance == 0


def test_random_pauli_against_dense_centered_moments():
    rng = np.random.default_rng(787)
    x = np.array([[0, 1], [1, 0]])
    y = np.array([[0, -1j], [1j, 0]])
    z = np.diag([1, -1])
    for _ in range(20):
        v = rng.normal(size=4) + 1j * rng.normal(size=4)
        v /= np.linalg.norm(v)
        a, b, c = rng.normal(size=3) * 1e-6
        op = a * np.kron(x, y) + b * np.kron(z, z) + c * np.kron(x, np.eye(2))
        expected = np.vdot(v, op @ v).real
        # np.kron(A, B) 的 A 作用在 q1；介面上的字串最左邊是 q0，所以寫成 BA
        actual = pauli_expectation(v, f"{a}*YX + {b}*ZZ + {c}*IX", 2)
        assert actual.value == pytest.approx(expected, abs=1e-19)
        assert actual.variance == pytest.approx(
            np.linalg.norm(op @ v - expected * v) ** 2, abs=1e-24
        )


@pytest.mark.parametrize("text", ["1e309*Z", "1e308*Z + 1e308*Z", "1e308*X", "-" * 1500 + "X"])
def test_invalid_pauli_calculation_has_user_facing_error(text):
    with pytest.raises(PauliExprError):
        pauli_expectation(np.array([1, 0]), text, 1)


def test_count_aliases_preserve_shots_and_probabilities(monkeypatch):
    from types import SimpleNamespace

    counts = {"0 1": 2, "01": 3, "10": 5}
    backend = SimpleNamespace(run_counts=lambda *args: counts)
    monkeypatch.setattr(service, "resolve_backend", lambda name: backend)
    assert service._counts(SimpleNamespace(num_clbits=2), None, 10, 42, 2) == {"01": 5, "10": 5}
    expected = {"01": 0.5, "10": 0.5}
    assert probabilities(counts) == expected
    result = info.compare_probabilities(expected, counts)
    assert result.shots == 10
    assert result.total_variation == 0


def test_pure_analysis_avoids_full_density_matrix(monkeypatch):
    source = np.zeros(2**12, dtype=complex)
    source[0], source[-1] = 1 / np.sqrt(2), 1j / np.sqrt(2)
    original = info.as_density

    def guard(state):
        assert info.num_qubits_of(state) < 12
        return original(state)

    monkeypatch.setattr(info, "as_density", guard)
    assert info.purity(source) == pytest.approx(1)
    np.testing.assert_allclose(info.reduced_state(source, [5]).data, np.eye(2) / 2)
    assert info.entanglement_entropy(source, list(range(11))) == pytest.approx(1)


def test_mixed_purity_includes_imaginary_coherences():
    rho = np.array([[0.5, 0.3j], [-0.3j, 0.5]])
    assert info.purity(rho) == pytest.approx(0.68)


def test_random_circuit_amplitudes_and_inverse():
    from qcs.core.model import CircuitModel
    from tests.reference.test_independent_physics import TEXTBOOK, apply, rx, ry, rz

    rng = np.random.default_rng(20261203)
    rotations = {"rx": rx, "ry": ry, "rz": rz}
    for n in range(1, 7):
        gates = ["h", "x", "y", "z", "rx", "ry", "rz"]
        if n >= 2:
            gates += ["cx", "cz", "swap"]
        if n >= 3:
            gates += ["ccx", "cswap"]
        if n >= 4:
            gates += ["c3x"]
        for _ in range(10):
            model = CircuitModel(num_qubits=n)
            expected = np.zeros(2**n, complex)
            expected[0] = 1
            inverse = []
            for _ in range(30):
                gate = str(rng.choice(gates))
                angle = float(rng.uniform(-20, 20))
                matrix = rotations[gate](angle) if gate in rotations else TEXTBOOK[gate]
                arity = matrix.shape[0].bit_length() - 1
                wires = tuple(map(int, rng.choice(n, size=arity, replace=False)))
                params = (repr(angle),) if gate in rotations else ()
                model.operations.append(model.new_operation(gate, wires, params))
                inverse.append((gate, wires, (repr(-angle),) if params else ()))
                expected = apply(expected, matrix, wires, n)
            actual = service.compute_statevector(model.snapshot())
            np.testing.assert_allclose(actual, expected, rtol=0, atol=2e-12)
            for args in reversed(inverse):
                model.operations.append(model.new_operation(*args))
            initial = np.zeros(2**n, complex)
            initial[0] = 1
            np.testing.assert_allclose(
                service.compute_statevector(model.snapshot()), initial, rtol=0, atol=3e-12
            )
