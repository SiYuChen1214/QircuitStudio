"""Aer MPS 取樣失真提示：估計保真度和「截斷後的量子態 vs 精確態」比對。

對照組直接用 Qiskit／Aer 寫，不經過程式自己的轉換：MPS 法與狀態向量法用同一個種子，會抽到同樣的
雜訊，逐條比對保真度。鍵維度上限調小，少量位元就會截斷。
"""

from __future__ import annotations

import numpy as np
import pytest
from qiskit import QuantumCircuit, transpile
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, depolarizing_error

from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.sim.backends import MPS_BACKEND, SAMPLING_BACKENDS, mps_options
from qcs.core.sim.service import SimRequest, run_simulation
from qcs.core.sim.truncation import TRAJECTORIES, estimate_mps_fidelity

pytestmark = pytest.mark.reference

P1, P2 = 0.01, 0.05
SEED = 42


def random_gates(qubits: int, layers: int, seed: int) -> list[tuple[str, tuple, tuple]]:
    """隨機角度、隨機配對：很快就產生強糾纏，而且沒有對稱性。"""
    rng = np.random.default_rng(seed)
    gates = []
    for _ in range(layers):
        for q in range(qubits):
            gates.append(("u", (q,), tuple(float(a) for a in rng.uniform(0, 2 * np.pi, 3))))
        order = [int(q) for q in rng.permutation(qubits)]
        gates += [("cx", pair, ()) for pair in zip(order[::2], order[1::2], strict=True)]
    return gates


def heisenberg_gates(qubits: int, steps: int) -> list[tuple[str, tuple, tuple]]:
    """|0…0⟩ 是海森堡模型的本徵態：理想時完全沒有糾纏，雜訊翻轉一個位元之後才開始糾纏。"""
    gates = []
    for _ in range(steps):
        for start in (0, 1):
            for q in range(start, qubits - 1, 2):
                gates += [(name, (q, q + 1), (0.5,)) for name in ("rxx", "ryy", "rzz")]
    return gates


def request_for(
    qubits: int, gates: list, *, noise: bool, shots: int = 4096, seed: int = SEED
) -> SimRequest:
    model = CircuitModel(num_qubits=qubits)
    for name, targets, params, *condition in gates:
        values = tuple(map(repr, params))
        operation = model.new_operation(name, targets, values, condition=(condition or [None])[0])
        model.operations.append(operation)
    profile = NoiseProfile(noise, P1, P2, 0.03)
    return SimRequest(model.snapshot(), Experiment(("Z",), shots, seed, profile, MPS_BACKEND))


def native_circuit(qubits: int, gates: list) -> QuantumCircuit:
    qc = QuantumCircuit(qubits)
    for name, targets, params in gates:
        getattr(qc, name)(*params, *targets)
    return qc


def native_simulator(method: str, *, noise: bool, limit: int | None = None) -> AerSimulator:
    options = {}
    if noise:
        model = NoiseModel()
        model.add_all_qubit_quantum_error(depolarizing_error(P1, 1), ["u"])
        model.add_all_qubit_quantum_error(depolarizing_error(P2, 2), ["cx", "rxx", "ryy", "rzz"])
        options["noise_model"] = model
    if limit is not None:
        options["matrix_product_state_max_bond_dimension"] = limit
        options["matrix_product_state_truncation_threshold"] = 1e-12
    return AerSimulator(method=method, **options)


def exact_fidelities(
    qubits: int, gates: list, *, noise: bool, limit: int, shots: int
) -> list[float]:
    """原生 Aer 逐條軌跡的 |⟨精確態|截斷後的 MPS⟩|²。"""
    qc = native_circuit(qubits, gates)
    qc.save_statevector()

    def states(sim: AerSimulator) -> list[np.ndarray]:
        compiled = transpile(qc, sim, optimization_level=0)
        runs = [sim.run(compiled, shots=1, seed_simulator=SEED + i) for i in range(shots)]
        return [np.asarray(run.result().get_statevector()) for run in runs]

    truncated = states(native_simulator("matrix_product_state", noise=noise, limit=limit))
    exact = states(native_simulator("statevector", noise=noise))
    return [abs(np.vdot(a, b)) ** 2 for a, b in zip(truncated, exact, strict=True)]


@pytest.mark.parametrize(("limit", "layers"), [(16, 5), (8, 4), (4, 4)])
def test_ideal_estimate_matches_the_exact_fidelity(limit: int, layers: int) -> None:
    gates = random_gates(10, layers, seed=1)
    request = request_for(10, gates, noise=False)
    estimate = estimate_mps_fidelity(request, mps_options(max_bond_dimension=limit))
    (exact,) = exact_fidelities(10, gates, noise=False, limit=limit, shots=1)
    assert exact < 0.95  # 確實有截斷，不是 1 對 1
    assert estimate.ideal == pytest.approx(exact, abs=0.05)
    assert estimate.noisy is None and estimate.distorted


@pytest.mark.parametrize("limit", [8, 4])
def test_noisy_estimate_matches_the_exact_fidelity(limit: int) -> None:
    gates = random_gates(8, 4, seed=1)
    request = request_for(8, gates, noise=True)
    estimate = estimate_mps_fidelity(request, mps_options(max_bond_dimension=limit))
    exact = exact_fidelities(8, gates, noise=True, limit=limit, shots=TRAJECTORIES)
    assert np.mean(exact) < 0.98  # 確實有截斷
    assert estimate.noisy == pytest.approx(np.mean(exact), abs=0.05)


def test_noise_can_distort_a_circuit_that_is_exact_without_it() -> None:
    """只看理想電路會漏掉。這種一直重複的電路估計會偏高（最多約 0.13），但仍然要抓得到失真。"""
    gates = heisenberg_gates(8, 10)
    estimate = estimate_mps_fidelity(
        request_for(8, gates, noise=True), mps_options(max_bond_dimension=4)
    )
    ideal = exact_fidelities(8, gates, noise=False, limit=4, shots=1)
    noisy = exact_fidelities(8, gates, noise=True, limit=4, shots=TRAJECTORIES)
    assert estimate.ideal == pytest.approx(1) and ideal == pytest.approx([1])
    assert np.mean(noisy) < 0.8 and estimate.noisy < 0.95
    assert estimate.distorted


def test_trajectories_are_the_first_samples_of_the_real_run() -> None:
    """Aer 第 i 次取樣的種子是 seed + i，所以檢查看的是實際執行的前幾次取樣，不是另外抽的。"""
    qc = native_circuit(8, random_gates(8, 3, seed=2))
    qc.measure_all()
    sim = native_simulator("matrix_product_state", noise=True, limit=4)
    compiled = transpile(qc, sim, optimization_level=0)

    def samples(shots: int, seed: int) -> list[str]:
        return (
            sim.run(compiled, shots=shots, seed_simulator=seed, memory=True).result().get_memory()
        )

    replayed = [samples(1, SEED + i)[0] for i in range(TRAJECTORIES)]
    assert len(set(replayed)) > 4  # 結果夠分散，一致就不是巧合
    assert samples(64, SEED)[:TRAJECTORIES] == replayed


def test_estimate_averages_the_first_trajectories_of_the_real_run() -> None:
    """各條軌跡抽到的雜訊不同，失真也不同：種子不對、多看或少看幾條，都會對不上。
    換 40 組種子試過，相關係數都在 0.9 以上；種子錯開時都低於 0.85。"""
    gates = heisenberg_gates(8, 6)
    options = mps_options(max_bond_dimension=4)

    def noisy(shots: int, seed: int) -> float:
        request = request_for(8, gates, noise=True, shots=shots, seed=seed)
        return estimate_mps_fidelity(request, options).noisy

    single = [noisy(1, SEED + i) for i in range(TRAJECTORIES)]
    exact = exact_fidelities(8, gates, noise=True, limit=4, shots=TRAJECTORIES)
    assert np.ptp(exact) > 0.05
    assert np.corrcoef(single, exact)[0, 1] > 0.85
    for shots in (1, 2, 5, 4096):
        assert noisy(shots, SEED) == pytest.approx(np.mean(single[:shots])), shots


def test_ideal_circuit_with_a_mid_circuit_measurement_averages_the_branches() -> None:
    """量到 1 才加上強糾纏的閘：只跑一次的話，答案不是完全沒失真，就是嚴重失真。"""
    gates = [("h", (7,), ()), ("measure", (7,), ())]
    gates += [(*gate, (7, 1)) for gate in random_gates(8, 4, seed=1)]
    gates += [("measure", (q,), ()) for q in range(8)]  # Aer 會略過不影響測量結果的閘

    def ideal(shots: int, seed: int) -> float:
        request = request_for(8, gates, noise=False, shots=shots, seed=seed)
        return estimate_mps_fidelity(request, mps_options(max_bond_dimension=4)).ideal

    single = [ideal(1, SEED + i) for i in range(TRAJECTORIES)]
    assert max(single) == 1 and min(single) < 0.9
    assert ideal(4096, SEED) == pytest.approx(np.mean(single))


def test_weakly_entangled_large_circuit_is_not_flagged() -> None:
    """30 位元 GHZ 每個鍵只要 2 個 Schmidt 係數：位元再多也不能誤報。"""
    gates = [("h", (0,), ()), *(("cx", (q, q + 1), ()) for q in range(29))]
    backend = SAMPLING_BACKENDS.get(MPS_BACKEND)
    assert backend.may_truncate(30)
    estimate = estimate_mps_fidelity(request_for(30, gates, noise=True), backend.aer_options)
    assert (estimate.ideal, estimate.noisy) == (1, 1) and not estimate.distorted


def test_estimates_in_the_same_process_do_not_add_up() -> None:
    """Aer 的記錄在行程結束前不會清掉：沒扣掉舊的，第二次的保真度會變成平方。"""
    request = request_for(8, random_gates(8, 4, seed=1), noise=True, shots=2)
    options = mps_options(max_bond_dimension=4)
    first = estimate_mps_fidelity(request, options)
    assert first.ideal < 0.9
    assert estimate_mps_fidelity(request, options) == first


def test_check_runs_what_was_really_sampled(monkeypatch) -> None:
    """攔下真正的 Aer 呼叫逐項比對：電路、雜訊模型與後端參數有一樣不同，估計的就是別的東西。
    CRX 是 MPS 法沒有內建的閘、CCX 要先拆開，兩者都經過含雜訊前的整理。"""
    calls = []
    run = AerSimulator.run

    def spy(self, circuit, **kwargs):
        if self.options.method == "matrix_product_state" and circuit.num_qubits > 1:
            calls.append((circuit, dict(self.options.items()), kwargs["seed_simulator"]))
        return run(self, circuit, **kwargs)

    monkeypatch.setattr(AerSimulator, "run", spy)
    gates = [("u", (0,), (0.6, 0.2, 0.1)), ("crx", (0, 1), (0.9,)), ("ccx", (0, 1, 2), ())]
    gates += [("measure", (0,), ()), ("x", (2,), (), (0, 1)), ("measure", (2,), ())]
    request = request_for(3, gates, noise=True)
    run_simulation(request)
    (ideal, noisy), calls = calls, []
    estimate_mps_fidelity(request, SAMPLING_BACKENDS.get(MPS_BACKEND).aer_options)

    assert len(calls) == 2 * TRAJECTORIES
    for i, (circuit, options, seed) in enumerate(calls):
        real_circuit, real_options, real_seed = ideal if i < TRAJECTORIES else noisy
        assert circuit == real_circuit
        assert seed == real_seed + i % TRAJECTORIES
        assert options.pop("mps_log_data") and options.pop("max_parallel_threads") == 1
        assert options == {k: v for k, v in real_options.items() if k in options}
