"""Issue #125 核心與繪圖修正回歸測試（純 Python / matplotlib，不依賴 Qt）。"""

from __future__ import annotations

import math

import numpy as np
import pytest

from qcs.app.style.tokens import build_tokens
from qcs.core.analysis.info import AnalysisError
from qcs.core.inspector.optimize import CANCEL, MERGE, find_hints
from qcs.core.io.exports import numbers_rows
from qcs.core.model import CircuitModel
from qcs.core.sim.channel import circuit_operator, noisy_channel
from qcs.core.sim.service import BasisResult, SimResult
from qcs.core.sim.transpile_view import (
    TranspileRequest,
    TranspileSetup,
    TranspileViewError,
    run_transpile_view,
)
from qcs.core.viz import bloch_figure, set_bloch_arrow, update_bloch_figure
from qcs.core.viz import quantum_plots as Q  # noqa: N812


def test_unitary_mid_circuit_measure_does_not_say_process_fidelity() -> None:
    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("h", (0,)))
    model.operations.append(model.new_operation("measure", (0,)))
    model.operations.append(model.new_operation("x", (0,)))
    with pytest.raises(AnalysisError) as exc_info:
        circuit_operator(model)
    msg = str(exc_info.value)
    assert "過程保真度" not in msg
    assert "么正矩陣" in msg

    from qcs.core.model.experiment import NoiseProfile

    with pytest.raises(AnalysisError) as proc_exc:
        noisy_channel(model, NoiseProfile(enabled=False))
    assert "過程保真度" in str(proc_exc.value)


def test_density_city_default_margin_avoids_bottom_clipping() -> None:
    tokens = build_tokens("light")
    rho = np.eye(4, dtype=complex) / 4.0
    fig = Q.density_city_figure(rho, tokens)
    assert fig.subplotpars.bottom >= 0.08
    assert fig.get_size_inches()[1] >= 3.6


def test_amplitude_latex_formats_negative_decimal_phase_as_e_minus_phase_i() -> None:
    phase = -0.35
    a = 0.5 * complex(math.cos(phase), math.sin(phase))
    sign, body = Q.amplitude_latex(a)
    assert sign == 1
    assert "e^{-0.35i}" in body
    assert "e^{i\\,-0.35}" not in body


def test_optimize_strips_float_tail_and_cancels_opposite_rx_pi() -> None:
    m_float = CircuitModel(num_qubits=1)
    m_float.operations.append(m_float.new_operation("rx", (0,), ("0.1",)))
    m_float.operations.append(m_float.new_operation("rx", (0,), ("0.2",)))
    hints_float = find_hints(m_float)
    assert len(hints_float) == 1
    assert hints_float[0].kind == MERGE
    assert hints_float[0].merged == "0.3"

    m_pi = CircuitModel(num_qubits=1)
    m_pi.operations.append(m_pi.new_operation("rx", (0,), ("pi",)))
    m_pi.operations.append(m_pi.new_operation("rx", (0,), ("-pi",)))
    hints_pi = find_hints(m_pi)
    assert len(hints_pi) == 1
    assert hints_pi[0].kind == CANCEL


def test_transpile_insufficient_custom_basis_reports_missing_gates_in_chinese() -> None:
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("h", (0,)))
    model.operations.append(model.new_operation("cx", (0, 1)))
    req = TranspileRequest(
        circuit=model.snapshot(),
        setup=TranspileSetup(basis_gates=("x",), topology="full", num_device_qubits=2, seed=1),
        levels=(0,),
    )
    with pytest.raises(TranspileViewError) as exc_info:
        run_transpile_view(req)
    msg = str(exc_info.value)
    assert "自訂基底閘不足" in msg
    assert "cx" in msg or "h" in msg


def test_numbers_rows_uses_consistent_odd_parity_term() -> None:
    res = SimResult(
        revision=1,
        num_qubits=2,
        shots=100,
        seed=1,
        noise_enabled=True,
        statevector=None,
        fidelity=0.95,
        bases={
            "Z": BasisResult(
                basis="Z",
                ideal_counts={"00": 50, "11": 50},
                noisy_counts={"00": 45, "01": 5, "10": 5, "11": 45},
                ideal_parity=1.0,
                noisy_parity=0.8,
                noisy_odd_probability=0.1,
            )
        },
    )
    labels = [row[0] for row in numbers_rows(res)]
    assert any("奇同位機率" in label for label in labels)
    assert not any("奇宇稱機率" in label for label in labels)


def test_bloch_axis_labels_nudge_along_axis_and_avoid_clipping() -> None:
    tokens = build_tokens("light")
    fig = bloch_figure([(0.0, 0.0, 1.0)], tokens)
    sphere = fig._qcs_bloch[0]
    z_label = sphere.axis_labels[0][3]
    assert z_label.get_clip_on() is False
    assert sphere.ax.get_xlim() == (-1.12, 1.12)
    pos_aligned = z_label.get_position_3d()
    assert pos_aligned[0] != 0.0 or pos_aligned[1] != 0.0

    assert update_bloch_figure(fig, [(1.0, 0.0, 0.0)], tokens)
    assert z_label.get_position_3d() == (0.0, 0.0, 1.24)
    x_label = sphere.axis_labels[2][3]
    assert x_label.get_position_3d()[1] != 0.0

    set_bloch_arrow(fig, 0, (0.0, 1.0, 0.0))
    y_label = sphere.axis_labels[3][3]
    assert y_label.get_position_3d()[0] != 0.0


@pytest.mark.parametrize("gate,qubits", [("rx", (0,)), ("p", (0,)), ("crx", (0, 1))])
def test_optimizer_preserves_large_representable_angle(gate, qubits) -> None:
    from qcs.core.inspector.optimize import apply_hint

    model = CircuitModel(num_qubits=2)
    for angle in ("1000000000000", "1"):
        model.operations.append(model.new_operation(gate, qubits, (angle,)))
    before = circuit_operator(model).data
    (hint,) = find_hints(model)
    assert float(hint.merged) == 1000000000001.0
    apply_hint(model, hint)
    np.testing.assert_allclose(circuit_operator(model).data, before, rtol=0, atol=1e-12)


@pytest.mark.parametrize("angles", [("1e16", "1"), ("1e308", "1e308"), ("1e12", "0.01")])
def test_optimizer_skips_unrepresentable_angle_sum(angles) -> None:
    model = CircuitModel(num_qubits=1)
    for angle in angles:
        model.operations.append(model.new_operation("rx", (0,), (angle,)))
    assert find_hints(model) == []


def test_optimizer_keeps_subpicoradian_residual_and_refuses_old_merge() -> None:
    from dataclasses import replace

    from qcs.core.inspector.optimize import apply_hint

    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("rx", (0,), ("1e-13",)))
    model.operations.append(model.new_operation("rx", (0,), ("1e-13",)))
    (hint,) = find_hints(model)
    assert hint.kind == MERGE and float(hint.merged) != 0
    model.operations[1] = replace(model.operations[1], params=("1",))
    with pytest.raises(ValueError):
        apply_hint(model, hint)


def test_transpile_basis_message_identifies_source_gates_not_missing_gates() -> None:
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("x", (0,)))
    model.operations.append(model.new_operation("cx", (0, 1)))
    req = TranspileRequest(
        circuit=model.snapshot(),
        setup=TranspileSetup(basis_gates=("x",), topology="full", num_device_qubits=2, seed=1),
        levels=(0,),
    )
    with pytest.raises(TranspileViewError, match="來源閘清單包含可能已支援的閘"):
        run_transpile_view(req)
