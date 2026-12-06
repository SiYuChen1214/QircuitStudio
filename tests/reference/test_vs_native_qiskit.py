"""和 Qiskit 原生寫法比對：同電路、同 seed、同轉譯設定，計數必須「完全相同」。"""

from __future__ import annotations

import numpy as np
import pytest
from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import DensityMatrix, Operator, Statevector, state_fidelity
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, ReadoutError, depolarizing_error

from qcs.core.convert import to_qiskit
from qcs.core.gates import GATES
from qcs.core.model import CircuitModel, Experiment, NoiseProfile, homework_experiment
from qcs.core.sim import SimRequest, compute_statevector, run_simulation
from qcs.core.templates import TEMPLATES

pytestmark = pytest.mark.reference


def native_counts(
    qc: QuantumCircuit, noise: NoiseModel | None, shots: int, seed: int
) -> dict[str, int]:
    sim = AerSimulator(noise_model=noise) if noise else AerSimulator()
    t = transpile(qc, sim, optimization_level=0)
    counts = sim.run(t, shots=shots, seed_simulator=seed).result().get_counts()
    return {k.replace(" ", ""): v for k, v in counts.items()}


def native_noise(p1: float, p2: float, e: float) -> NoiseModel:
    """作業腳本的寫法（只對 h 與 cx 加雜訊）。"""
    nm = NoiseModel()
    nm.add_all_qubit_quantum_error(depolarizing_error(p1, 1), ["h"])
    nm.add_all_qubit_quantum_error(depolarizing_error(p2, 2), ["cx"])
    nm.add_all_qubit_readout_error(ReadoutError([[1 - e, e], [e, 1 - e]]))
    return nm


def test_bell_counts_match_native_qiskit_exactly() -> None:
    model = TEMPLATES.get("bell.phi_plus").build()
    result = run_simulation(SimRequest(model.snapshot(), homework_experiment()))

    bell = QuantumCircuit(2)
    bell.h(0)
    bell.cx(0, 1)
    qc_z = bell.copy()
    qc_z.measure_all()
    qc_x = bell.copy()
    qc_x.h([0, 1])
    qc_x.measure_all()
    noise = native_noise(0.01, 0.05, 0.03)

    assert result.bases["Z"].ideal_counts == native_counts(qc_z, None, 4096, 42)
    assert result.bases["X"].ideal_counts == native_counts(qc_x, None, 4096, 42)
    assert result.bases["Z"].noisy_counts == native_counts(qc_z, noise, 4096, 42)
    assert result.bases["X"].noisy_counts == native_counts(qc_x, noise, 4096, 42)


def test_large_state_keeps_phase_qubit_order_and_terminal_measurement() -> None:
    model = CircuitModel(num_qubits=18)
    for gate, qubits, params in [
        ("h", (17,), ()),
        ("cx", (17, 0), ()),
        ("rz", (0,), ("pi/7",)),
        ("measure", (17,), ()),
    ]:
        model.operations.append(model.new_operation(gate, qubits, params))
    native = QuantumCircuit(18)
    native.h(17)
    native.cx(17, 0)
    native.rz(np.pi / 7, 0)
    expected = Statevector.from_instruction(native).data
    snap = model.snapshot()
    exp = Experiment(bases=("Z",), shots=128, seed=42, noise=NoiseProfile(False))
    result = run_simulation(SimRequest(snap, exp))
    np.testing.assert_allclose(compute_statevector(snap), expected, rtol=0, atol=1e-12)
    np.testing.assert_allclose(result.statevector, expected, rtol=0, atol=1e-12)
    measured = QuantumCircuit(18, 18)
    measured.compose(native, inplace=True)
    measured.measure(17, 17)
    assert result.bases["Z"].ideal_counts == native_counts(measured, None, 128, 42)


def test_fidelity_matches_native_density_matrix() -> None:
    model = TEMPLATES.get("bell.phi_plus").build()
    result = run_simulation(SimRequest(model.snapshot(), homework_experiment()))
    bell = QuantumCircuit(2)
    bell.h(0)
    bell.cx(0, 1)
    psi = Statevector.from_instruction(bell)
    dm_circ = bell.copy()
    dm_circ.save_density_matrix()
    sim = AerSimulator(method="density_matrix", noise_model=native_noise(0.01, 0.05, 0.03))
    rho = DensityMatrix(
        sim.run(transpile(dm_circ, sim, optimization_level=0)).result().data()["density_matrix"]
    )
    assert result.fidelity == pytest.approx(float(state_fidelity(rho, psi)), abs=1e-12)


@pytest.mark.parametrize("p2", [0.0, 0.02, 0.05, 0.2])
@pytest.mark.parametrize("p1", [0.0, 0.01, 0.1])
def test_fidelity_matches_analytic_formula(p1: float, p2: float) -> None:
    """F = (1−p2)(1−p1/2) + p2/4（作業的解析式），誤差 < 1e-9。"""
    model = TEMPLATES.get("bell.phi_plus").build()
    exp = Experiment(bases=("Z",), shots=16, noise=NoiseProfile(True, p1, p2, 0.0))
    result = run_simulation(SimRequest(model.snapshot(), exp))
    assert result.fidelity == pytest.approx((1 - p2) * (1 - p1 / 2) + p2 / 4, abs=1e-9)


PARAM_VALUES = [0.7, -0.4, 1.3]


@pytest.mark.parametrize(
    "spec", [s for s in GATES if s.category != "measure"], ids=lambda s: s.id
)  # 測量、重置、隔板另有測試
def test_every_gate_operator_matches_native_qiskit(spec) -> None:
    """每一種閘（含參數）：本程式的電路 Operator ＝ 直接呼叫 QuantumCircuit 方法的 Operator。

    位元刻意用「反過來」的順序，才驗得到 little-endian 的處理。
    """
    n = spec.num_qubits + 1
    qubits = tuple(reversed(range(spec.num_qubits)))
    values = PARAM_VALUES[: spec.num_params]
    model = CircuitModel(num_qubits=n)
    model.operations.append(model.new_operation(spec.id, qubits, tuple(repr(v) for v in values)))
    ours = Operator(to_qiskit(model))

    native = QuantumCircuit(n)
    method = getattr(native, spec.instruction().name)
    if spec.id == "c3x":
        native.mcx(list(qubits[:3]), qubits[3])
    else:
        method(*values, *qubits)
    assert np.allclose(ours.data, Operator(native).data, atol=1e-12)


@pytest.mark.parametrize(
    ("template_id", "expected"),
    [
        ("bell.phi_plus", [1, 0, 0, 1]),
        ("bell.phi_minus", [1, 0, 0, -1]),
        ("bell.psi_plus", [0, 1, 1, 0]),
        ("bell.psi_minus", [0, 1, -1, 0]),  # 差一個整體相位
    ],
)
def test_bell_templates_are_the_four_bell_states(template_id: str, expected: list[int]) -> None:
    state = Statevector.from_instruction(to_qiskit(TEMPLATES.get(template_id).build()))
    target = Statevector(np.array(expected) / np.sqrt(2))
    assert state.equiv(target)
    # 確認是糾纏態：任一位元的約化密度矩陣是完全混合態（純度 1/2）
    from qiskit.quantum_info import partial_trace

    assert float(partial_trace(state, [1]).purity().real) == pytest.approx(0.5)
