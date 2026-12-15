"""參數化旋轉閘的解析值測試（docs/CONVENTIONS.md 測試策略第 4.3 節）：用物理公式驗證，不只是和 Qiskit 比。"""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit.quantum_info import Statevector

from qcs.core.analysis import bloch_vectors
from qcs.core.convert import to_qiskit
from qcs.core.expr import evaluate
from qcs.core.model import CircuitModel
from qcs.core.sim import compute_statevector

ANGLES = [0, math.pi / 7, math.pi / 4, math.pi / 2, 2 * math.pi / 3, math.pi, 3 * math.pi / 2,
          2 * math.pi, -math.pi / 3]  # fmt: skip


def state_of(*ops: tuple[str, tuple[int, ...], tuple[str, ...]], variables=None) -> np.ndarray:
    model = CircuitModel(num_qubits=1)
    for name, value in (variables or {}).items():
        model.set_variable(name, value)
    for gate, qubits, params in ops:
        model.operations.append(model.new_operation(gate, qubits, params))
    return compute_statevector(model.snapshot())


@pytest.mark.parametrize("theta", ANGLES)
@pytest.mark.parametrize("gate", ["rx", "ry"])
def test_rotation_probability_of_one_is_sin_squared_half_theta(gate, theta) -> None:
    psi = state_of((gate, (0,), (repr(theta),)))
    assert abs(psi[1]) ** 2 == pytest.approx(math.sin(theta / 2) ** 2, abs=1e-10)


@pytest.mark.parametrize("theta", ANGLES)
def test_h_then_rz_gives_x_expectation_cos_theta(theta) -> None:
    psi = state_of(("h", (0,), ()), ("rz", (0,), (repr(theta),)))
    x, y, z = bloch_vectors(psi)[0]
    assert x == pytest.approx(math.cos(theta), abs=1e-10)
    assert y == pytest.approx(math.sin(theta), abs=1e-10)  # RZ(θ) 讓向量繞 z 轉 θ
    assert z == pytest.approx(0, abs=1e-10)


@pytest.mark.parametrize("theta", ANGLES)
def test_u_gate_on_zero_gives_cos_and_phased_sin(theta) -> None:
    phi, lam = 0.9, -0.4
    psi = state_of(("u", (0,), (repr(theta), repr(phi), repr(lam))))
    expected = [math.cos(theta / 2), np.exp(1j * phi) * math.sin(theta / 2)]
    assert np.allclose(psi, expected, atol=1e-10)


@pytest.mark.parametrize(
    ("text", "value"),
    [("pi/4", math.pi / 4), ("2*pi/3", 2 * math.pi / 3), ("-pi/3", -math.pi / 3)],
)
def test_expression_gives_same_state_as_the_plain_number(text, value) -> None:
    assert np.allclose(
        state_of(("ry", (0,), (text,))), state_of(("ry", (0,), (repr(value),))), atol=1e-12
    )


def test_named_parameter_gives_same_state_as_the_plain_number() -> None:
    theta = 0.83
    via_name = state_of(("rx", (0,), ("theta",)), ("rz", (0,), ("2*theta",)),
                        variables={"theta": theta})  # fmt: skip
    plain = state_of(("rx", (0,), (repr(theta),)), ("rz", (0,), (repr(2 * theta),)))
    assert np.allclose(via_name, plain, atol=1e-12)


def test_parameter_sweep_33_points_matches_analytic_probability() -> None:
    model = CircuitModel(num_qubits=1)
    model.set_variable("theta", 0.0)
    model.operations.append(model.new_operation("rx", (0,), ("theta",)))
    for k in range(33):
        theta = 2 * math.pi * k / 32
        model.variables["theta"] = theta
        psi = Statevector.from_instruction(to_qiskit(model))
        assert abs(psi.data[1]) ** 2 == pytest.approx(math.sin(theta / 2) ** 2, abs=1e-10)


@settings(max_examples=60, deadline=None)
@given(st.floats(-12, 12, allow_nan=False))
def test_random_angles_ry_probability(theta) -> None:
    psi = state_of(("ry", (0,), (repr(theta),)))
    assert abs(psi[1]) ** 2 == pytest.approx(math.sin(theta / 2) ** 2, abs=1e-9)


def test_latex_and_plain_expressions_agree() -> None:
    for latex, plain in ((r"\frac{2\pi}{3}", "2*pi/3"), (r"-\frac{\pi}{3}", "-pi/3")):
        assert evaluate(latex) == pytest.approx(evaluate(plain), abs=1e-12)
