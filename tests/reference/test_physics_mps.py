"""階段 10（原階段 12）：Qiskit Aer MPS 大系統模擬後端驗證與精度測試。"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from qiskit import QuantumCircuit
from qiskit.exceptions import QiskitError
from qiskit.quantum_info import Pauli, Statevector

from qcs.core.model.circuit import MAX_QUBITS as CANVAS_MAX_QUBITS
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.physics.evolution import trotter_circuit
from qcs.core.physics.hamiltonian import HamiltonianSpec, build_hamiltonian, local_terms
from qcs.core.physics.mps import (
    MpsEvolutionResult,
    MpsOptions,
    evolve_mps,
    mps_expectation_values,
    mps_sample_counts,
    trotter_mps_circuit,
)
from qcs.core.physics.service import ModelRequest, calculate
from qcs.core.sim.backends import MPS_BACKEND, SAMPLING_BACKENDS, check_supported
from qcs.core.sim.service import SimRequest, run_simulation


def _exact_trotter_observables(
    spec: HamiltonianSpec,
    evolution_time: float,
    *,
    initial: str = "",
    steps: int = 4,
    order: int = 2,
) -> tuple[float, float, np.ndarray]:
    """用完整 Statevector 計算同一 Trotter 電路的精確能量、平均磁化與各站 <Z_i>。"""
    qc = trotter_mps_circuit(spec, evolution_time, initial=initial, steps=steps, order=order)
    if spec.qubits >= 16:
        from qiskit import transpile
        from qiskit_aer import AerSimulator

        sim = AerSimulator(method="statevector", device="CPU", precision="double")
        probe = qc.copy()
        probe.save_statevector()
        sv = Statevector(
            sim.run(transpile(probe, sim, optimization_level=0), shots=1).result().get_statevector()
        )
    else:
        sv = Statevector.from_instruction(qc)

    n = spec.qubits
    site_z = np.empty(n, dtype=float)
    for i in range(n):
        label = ["I"] * n
        label[n - 1 - i] = "Z"
        site_z[i] = float(np.real(sv.expectation_value(Pauli("".join(label)))))
    if n <= 14:
        op = build_hamiltonian(spec, limit=n)
        energy = float(np.real(sv.expectation_value(op)))
    else:
        energy = 0.0
        for word, sites, coeff in local_terms(spec, limit=n):
            label = ["I"] * n
            for pauli, site in zip(word, sites, strict=True):
                label[n - 1 - site] = pauli
            energy += coeff * float(np.real(sv.expectation_value(Pauli("".join(label)))))
    return energy, float(np.mean(site_z)), site_z


def test_mps_canvas_limit_remains_30():
    assert CANVAS_MAX_QUBITS == 30


def test_mps_backend_registered_and_samples_asymmetric_bitorder():
    assert MPS_BACKEND in SAMPLING_BACKENDS
    check_supported(MPS_BACKEND, noise_enabled=False, num_qubits=10)
    check_supported(MPS_BACKEND, noise_enabled=True, num_qubits=10)

    # 非對稱電路：只在 q0 施加 X 閘。依 SamplingBackend 合約，原始計數為 Qiskit 慣例（q0 在最右）。
    qc = QuantumCircuit(4)
    qc.x(0)
    qc.measure_all()
    counts = mps_sample_counts(qc, shots=64, seed=7)
    assert counts == {"0001": 64}


@pytest.mark.parametrize("gate", ["crx", "cry", "crz", "ch", "iswap", "cp"])
def test_mps_noise_hits_every_gate_exactly_once(gate: str) -> None:
    """MPS 法沒有內建 CRX、CRY、CRZ：以前沿用狀態向量法的清單，轉譯把它們拆成好幾個閘，
    雜訊跟著多套幾次。和密度矩陣的精確機率比（每個閘只套一次），p1、p2 都開大才看得出差別。"""
    from qiskit import transpile
    from qiskit_aer import AerSimulator

    from qcs.core.convert import lower_for_noise, to_qiskit
    from qcs.core.convert.to_qiskit import aer_unsupported_gates
    from qcs.core.noise import build_noise_model

    model = CircuitModel(num_qubits=2)
    params = () if gate in ("ch", "iswap") else ("0.7",)
    # 前後都放 H：相位上的差異（CRZ、CP）才會變成測得到的機率差
    for name, qubits, values in (
        ("h", (0,), ()),
        ("h", (1,), ()),
        (gate, (0, 1), params),
        ("h", (1,), ()),
    ):
        model.operations.append(model.new_operation(name, qubits, values))
    noise = NoiseProfile(True, 0.2, 0.2, 0.0)

    qc = lower_for_noise(to_qiskit(model), aer_unsupported_gates("density_matrix"))
    qc.save_density_matrix()
    sim = AerSimulator(method="density_matrix", noise_model=build_noise_model(noise))
    rho = sim.run(transpile(qc, sim, optimization_level=0)).result().data()["density_matrix"]
    exact = np.real(np.diag(np.asarray(rho)))

    shots = 40_000
    experiment = Experiment(("Z",), shots, 42, noise, MPS_BACKEND)
    counts = run_simulation(SimRequest(model.snapshot(), experiment)).bases["Z"].noisy_counts
    for index, p in enumerate(exact):
        sigma = float(np.sqrt(p * (1 - p) / shots))
        assert counts.get(format(index, "02b"), 0) / shots == pytest.approx(p, abs=5 * sigma), index


def test_mps_asymmetric_initial_state_bitorder():
    # 介面位元字串最左邊是 q0："1000" 表示 q0=|1>, q1=q2=q3=|0>
    spec = HamiltonianSpec("transverse", qubits=4, J=1.0, h=0.8)
    result = evolve_mps(spec, [0.0], initial="1000", steps=2)
    assert np.allclose(result.site_z[0], [-1.0, 1.0, 1.0, 1.0], atol=1e-12)
    assert result.magnetization_z[0] == pytest.approx(0.5, abs=1e-12)


@pytest.mark.parametrize("kind", ["transverse", "longitudinal", "cluster"])
def test_mps_matches_statevector_small_models(kind: str):
    spec = HamiltonianSpec(kind, qubits=6, J=1.0, h=0.7, g=0.35, periodic=False)
    initial = "100100"
    t_final = 0.8
    steps = 4
    exact_e, exact_mz, exact_z = _exact_trotter_observables(
        spec, t_final, initial=initial, steps=steps, order=2
    )
    mps_res = evolve_mps(
        spec,
        [0.0, t_final],
        initial=initial,
        steps=steps,
        options=MpsOptions(max_bond_dimension=64, truncation_threshold=1e-14, trotter_order=2),
    )
    assert abs(mps_res.energy[-1] - exact_e) < 1e-6
    assert abs(mps_res.magnetization_z[-1] - exact_mz) < 1e-6
    assert np.max(np.abs(mps_res.site_z[-1] - exact_z)) < 1e-6


def test_mps_matches_statevector_n10_tfim():
    spec = HamiltonianSpec("transverse", qubits=10, J=1.0, h=1.0)
    initial = "1" + "0" * 9
    t_final = 0.6
    steps = 4
    exact_e, exact_mz, exact_z = _exact_trotter_observables(
        spec, t_final, initial=initial, steps=steps, order=2
    )
    mps_res = evolve_mps(
        spec,
        [0.0, t_final],
        initial=initial,
        steps=steps,
        options=MpsOptions(max_bond_dimension=64, truncation_threshold=1e-14, trotter_order=2),
    )
    assert abs(mps_res.energy[-1] - exact_e) < 1e-6
    assert abs(mps_res.magnetization_z[-1] - exact_mz) < 1e-6
    assert np.max(np.abs(mps_res.site_z[-1] - exact_z)) < 1e-6


@pytest.mark.parametrize("order", [1, 2])
@pytest.mark.parametrize(
    "spec",
    [
        HamiltonianSpec("transverse", 5, 1.0, 0.7),
        HamiltonianSpec("transverse", 5, 1.0, 0.7, periodic=True),
        HamiltonianSpec("longitudinal", 5, 1.0, 0.7, g=0.35),
        HamiltonianSpec("cluster", 5, 1.0, 0.7, g=0.35),
        # 左右不對稱，而且頭尾各有幾項對易、中間不對易
        HamiltonianSpec("custom", 4, expression="XXII + 0.3*IIXX - 0.7*ZIII + YIYI + 0.4*IZZI"),
        HamiltonianSpec("custom", 3, expression="ZZI + 0.3*IZZ - 0.7*ZII"),  # 全部對易
    ],
    ids=lambda spec: f"{spec.kind}-{spec.qubits}-{spec.periodic}",
)
def test_trotter_circuit_matches_the_one_qiskit_builds(spec, order) -> None:
    initial = "10010"[: spec.qubits]
    ours = Statevector.from_instruction(
        trotter_mps_circuit(spec, 0.9, initial=initial, steps=3, order=order)
    )
    native = trotter_circuit(build_hamiltonian(spec), 0.9, steps=3, order=order)
    reference = Statevector.from_label(initial[::-1]).evolve(native)
    np.testing.assert_allclose(ours.data, reference.data, atol=1e-12)


def test_neighbouring_half_steps_are_applied_once() -> None:
    """二階每一步的尾巴和下一步的開頭是同一組半步，正中間的兩個半步也相同。合併後每步只要
    一輪 ZZ、一輪 X；兩位元閘每個都要做一次 SVD，少一半就快將近一倍。"""
    circuit = trotter_mps_circuit(HamiltonianSpec("transverse", 10, 1.0, 1.0), 1.0, steps=8)
    assert circuit.count_ops() == {"rzz": 9 * (8 + 1), "rx": 10 * 8}


def test_commuting_terms_need_only_one_step() -> None:
    circuit = trotter_mps_circuit(HamiltonianSpec("transverse", 10, 1.0, 0.0), 1.0, steps=8)
    assert circuit.count_ops() == {"rzz": 9}


def test_mps_expectations_work_without_an_earlier_aer_simulation():
    # Aer 會把 save_expectation_value 註冊到 QuantumCircuit。
    # 在獨立行程直接呼叫，避免其他案例先載入 Aer 而掩蓋初始化問題。
    code = """
from qiskit import QuantumCircuit
from qcs.core.physics.mps import mps_expectation_values

qc = QuantumCircuit(2)
qc.x(0)
values = mps_expectation_values(qc, [("Z", (0,), 1.0), ("Z", (1,), 1.0)])
assert abs(values[0] + 1.0) < 1e-12 and abs(values[1] - 1.0) < 1e-12, values
assert len(qc.data) == 1
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_mps_expectation_values_asymmetric_pauli_order():
    qc = QuantumCircuit(3)
    qc.h(0)  # <X_0> = +1, <Z_0> = 0
    qc.x(1)  # <Z_1> = -1
    qc.ry(0.7, 2)  # <Z_2> = cos(0.7), <X_2> = sin(0.7)
    vals = mps_expectation_values(
        qc,
        [
            ("XZ", (0, 1), 1.0),
            ("ZX", (0, 1), 1.0),
            ("XZX", (0, 1, 2), 1.0),
            ("XZ", (0, 2), 1.0),
        ],
    )
    assert vals[0] == pytest.approx(-1.0, abs=1e-12)
    assert vals[1] == pytest.approx(0.0, abs=1e-12)
    assert vals[2] == pytest.approx(-np.sin(0.7), abs=1e-12)
    assert vals[3] == pytest.approx(np.cos(0.7), abs=1e-12)


def test_mps_service_rejects_unsupported_actions_and_runs_evolution():
    spec = HamiltonianSpec("transverse", qubits=4, J=1.0, h=1.0)
    for bad_kind in ("ground", "scan", "circuit"):
        with pytest.raises(ValueError):
            calculate(ModelRequest(spec, bad_kind, method="mps"))
    result = calculate(
        ModelRequest(
            spec,
            "mps",
            stop=0.5,
            samples=3,
            method="mps",
            steps=2,
            max_bond_dimension=32,
            truncation_threshold=1e-12,
        )
    )
    assert isinstance(result, MpsEvolutionResult)
    assert len(result.times) == 3
    assert len(result.limitations) == 2
    assert result.elapsed >= 0.0


def test_mps_large_system_smoke_n40():
    # 超過畫布 30 位元上限的快速煙霧測試
    spec = HamiltonianSpec("transverse", qubits=40, J=1.0, h=1.0)
    result = evolve_mps(
        spec,
        [0.0, 0.2, 0.4],
        steps=2,
        options=MpsOptions(max_bond_dimension=16, truncation_threshold=1e-10, trotter_order=2),
    )
    assert result.site_z.shape == (3, 40)
    assert np.all(np.isfinite(result.magnetization_z))
    assert np.all(np.isfinite(result.energy))
    assert np.all((result.magnetization_z >= -1.0 - 1e-9) & (result.magnetization_z <= 1.0 + 1e-9))
    assert result.magnetization_z[0] == pytest.approx(1.0, abs=1e-12)
    assert result.magnetization_z[-1] < result.magnetization_z[0]


def test_aer_does_not_refuse_a_100_qubit_cluster():
    """cluster 模型會用到 RXX。Aer 的記憶體檢查不看鍵維度上限，把這個電路估成 8.6×10¹¹ MB。"""
    spec = HamiltonianSpec("cluster", qubits=100)
    initial = "1" + "0" * 99
    left = _exact_trotter_observables(
        replace(spec, qubits=12), 0.1, initial=initial[:12], steps=30, order=2
    )[2][:4]
    # 時間很短，右端的影響還傳不到左端，所以左邊幾個位元和 12 個位元的精確值相同
    evolved = evolve_mps(spec, [0.0, 0.1], initial=initial, steps=30)
    assert np.max(np.abs(evolved.site_z[-1][:4] - left)) < 1e-6
    circuit = trotter_mps_circuit(spec, 0.1, initial=initial, steps=30)
    values = mps_expectation_values(circuit, [("Z", (q,), 1.0) for q in range(4)])
    assert np.max(np.abs(values - left)) < 1e-6


def test_aer_still_checks_memory_when_the_bond_dimension_is_unlimited():
    """沒有上限時，用量可能真的和狀態向量一樣大。"""
    spec = HamiltonianSpec("cluster", qubits=30)
    with pytest.raises(QiskitError, match="Insufficient memory"):
        evolve_mps(spec, [0.1], steps=20, options=MpsOptions(max_bond_dimension=None))


@pytest.mark.slow
@pytest.mark.parametrize("qubits", [16, 20])
def test_mps_matches_statevector_up_to_n20(qubits: int):
    spec = HamiltonianSpec("transverse", qubits=qubits, J=1.0, h=0.8)
    initial = "1" + "0" * (qubits - 1)
    t_final = 0.5
    steps = 3
    exact_e, exact_mz, exact_z = _exact_trotter_observables(
        spec, t_final, initial=initial, steps=steps, order=2
    )
    mps_res = evolve_mps(
        spec,
        [0.0, t_final],
        initial=initial,
        steps=steps,
        options=MpsOptions(max_bond_dimension=128, truncation_threshold=1e-14, trotter_order=2),
    )
    assert abs(mps_res.energy[-1] - exact_e) < 1e-6
    assert abs(mps_res.magnetization_z[-1] - exact_mz) < 1e-6
    assert np.max(np.abs(mps_res.site_z[-1] - exact_z)) < 1e-6


def _ising_quench_z(qubits: int, times: np.ndarray) -> np.ndarray:
    """全零初態、開放鏈、J = h = 1，直接算連續時間的各站磁化。推導見 ROADMAP-validation。"""
    from scipy.linalg import expm

    # Majorana 算符的演化生成矩陣與初始關聯。X 場與 ZZ 鍵在鏈上交替排列。
    size = 2 * qubits
    upper = np.diag(np.full(size - 1, -2.0), k=1)
    bonds = np.diag(np.arange(size - 1) % 2, k=1)
    result = np.empty((len(times), qubits))
    for i, t in enumerate(times):
        rotation = expm((upper - upper.T) * t)
        corr = rotation @ (bonds - bonds.T) @ rotation.T
        # 把一點函數放在首列，各站 Z 是前 2、4、…、2n 階主子矩陣的 Pfaffian。
        matrix = np.zeros((size, size))
        matrix[0, 1:] = rotation[:-1, 0]
        matrix[1:, 0] = -matrix[0, 1:]
        matrix[1:, 1:] = corr[:-1, :-1]
        value = 1.0
        for j in range(qubits):
            pivot = matrix[0, 1]
            assert abs(pivot) > 1e-6  # 這組時間點可依序消去，不適用於樞紐接近零的情況
            value *= pivot
            result[i, j] = value
            cross = np.outer(matrix[0, 2:], matrix[1, 2:])
            matrix = matrix[2:, 2:] - (cross - cross.T) / pivot
    return result


def test_ising_quench_reference_matches_full_time_evolution():
    from scipy.linalg import expm

    # 先以小系統的完整矩陣驗證兩端、內部各站與符號，避免只檢查磁化的絕對值。
    spec = HamiltonianSpec("transverse", qubits=6, J=1.0, h=1.0)
    times = np.linspace(0.0, 1.0, 11)
    hamiltonian = build_hamiltonian(spec).to_matrix()
    exact = []
    for t in times:
        state = Statevector(expm(-1j * t * hamiltonian)[:, 0].copy())
        exact.append([state.expectation_value(Pauli("Z"), [q]).real for q in range(spec.qubits)])
    np.testing.assert_allclose(_ising_quench_z(spec.qubits, times), exact, rtol=0, atol=1e-11)


@pytest.mark.slow
def test_mps_tfim_quench_n100_benchmark():
    spec = HamiltonianSpec("transverse", qubits=100, J=1.0, h=1.0)
    times = np.linspace(0.0, 1.0, 11)
    options = MpsOptions(max_bond_dimension=32, truncation_threshold=1e-12, trotter_order=2)
    result = evolve_mps(spec, times, steps=2, options=options)
    assert result.qubits == 100
    assert result.site_z.shape == (11, 100)
    assert np.all(np.isfinite(result.magnetization_z))
    assert np.all(np.isfinite(result.energy))
    assert np.all((result.magnetization_z >= -1.0 - 1e-9) & (result.magnetization_z <= 1.0 + 1e-9))
    assert result.magnetization_z[0] == pytest.approx(1.0, abs=1e-12)
    assert result.magnetization_z[-1] < 0.7

    # 平均磁化、每一站及能量密度都必須接近連續時間的解。能量守恆，初態有 99 個 ZZ 鍵。
    exact = _ising_quench_z(spec.qubits, times)

    def max_errors(data: MpsEvolutionResult) -> np.ndarray:
        return np.array(
            [
                np.max(np.abs(data.magnetization_z - exact.mean(axis=1))),
                np.max(np.abs(data.site_z - exact)),
                np.max(np.abs(data.energy_density + 0.99)),
            ]
        )

    coarse = max_errors(result)
    assert np.all(coarse < [1.1e-3, 1.1e-3, 2.2e-3]), coarse
    refined = evolve_mps(spec, times, steps=4, options=options)
    # 二階分步的步長減半，這組參數的最大誤差應降至約四分之一。
    fine = max_errors(refined)
    assert np.all(fine < 0.3 * coarse), (coarse, fine)
