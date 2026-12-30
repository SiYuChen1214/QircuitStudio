"""模擬服務：請求 → 結果。全部由 Qiskit / Aer / quantum_info 計算，本專案不自己寫模擬器。

特性：
- SimRequest / SimResult 都只含純資料，可以序列化，所以能送到別的行程計算（D2）。
- 結果帶 revision；呼叫端若發現 revision 已經過期，就直接丟棄。
- 取消只能發生在階段與階段之間（Aer 開始算之後停不下來）；要立刻取消，要在獨立行程裡跑（worker.py）。
- 轉譯一律 optimization_level=0，以免改變雜訊套用的位置。
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from qcs.core.analysis import odd_parity_probability, parity_expectation
from qcs.core.analysis.basic import merge_counts
from qcs.core.convert import lower_for_noise, measured_circuit, to_qiskit
from qcs.core.convert.to_qiskit import aer_unsupported_gates
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment
from qcs.core.noise import build_noise_model
from qcs.core.sim.backends import DEFAULT_BACKEND, resolve_backend
from qcs.core.sim.versions import runtime_versions

if TYPE_CHECKING:
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Statevector

    from qcs.core.sim.truncation import MpsFidelity

MAX_FIDELITY_QUBITS = 10  # 密度矩陣 4ⁿ，超過就不算保真度
MAX_STATEVECTOR_QUBITS = 22
AER_STATEVECTOR_MIN_QUBITS = 18

ProgressFn = Callable[[float, str], None]


class SimCancelled(Exception):
    """使用者取消了計算。"""


@dataclass(frozen=True)
class SimRequest:
    circuit: dict[str, Any]  # CircuitModel.snapshot()
    experiment: Experiment
    revision: int = 0


@dataclass
class BasisResult:
    basis: str
    ideal_counts: dict[str, int]
    noisy_counts: dict[str, int] | None  # 雜訊關閉時是 None
    ideal_parity: float
    noisy_parity: float | None
    noisy_odd_probability: float | None


@dataclass
class SimResult:
    revision: int
    num_qubits: int
    shots: int
    seed: int
    noise_enabled: bool
    statevector: np.ndarray | None  # 測量前、換基底前的理想狀態
    fidelity: float | None  # 含雜訊密度矩陣與理想狀態的保真度
    # 含雜訊的末態密度矩陣（雜訊開著、有精確狀態、位元數 ≤ MAX_FIDELITY_QUBITS 才有）。
    # 純度、熵、糾纏量、城市圖都從這裡算；沒有雜訊時理想態就是純態，直接看 statevector
    density_matrix: np.ndarray | None = None
    bases: dict[str, BasisResult] = field(default_factory=dict)
    elapsed: float = 0.0
    # 沒有精確狀態向量的原因：measure／reset／condition（中途測量、重置、條件）、size（位元太多）
    state_unavailable: str | None = None
    measure_bits: int = (
        0  # 電路有測量元件時，計數字串的位元數（古典位元）；沒有就是 0（用量子位元數）
    )
    depth: int = 0  # 執行時的電路深度（狀態列摘要用）
    finished_at: float = 0.0  # 完成的時間（time.time()）
    backend: str = DEFAULT_BACKEND  # 取樣用的後端代號
    config_hash: str = ""  # 執行時「電路＋模擬設定」的雜湊，由執行端填入；和目前的雜湊不同就是過期
    non_noise_hash: str = ""  # 排除雜訊設定的雜湊，用來區分「電路已改」與「只改雜訊」
    # 執行紀錄用（qcs.core.io.run_record）：實際執行的實驗設定（開隨機種子時，種子只有這裡有）與套件版本
    experiment: Experiment | None = None
    versions: dict[str, str] = field(default_factory=dict)
    # MPS 截斷後的估計保真度，由執行端另外檢查後填入。不會截斷、或檢查沒有完成時是 None
    mps_fidelity: MpsFidelity | None = None


def _exact_state(qc: QuantumCircuit) -> Statevector:
    """小電路直接求值，大電路用 Aer 的雙精度核心處理完整狀態向量。"""
    from qiskit.quantum_info import Statevector

    if qc.num_qubits < AER_STATEVECTOR_MIN_QUBITS or not qc.data:
        return Statevector.from_instruction(qc)

    from qiskit import transpile
    from qiskit_aer import AerSimulator

    backend = AerSimulator(method="statevector", device="CPU", precision="double")
    circuit = qc.copy()
    circuit.save_statevector()
    compiled = transpile(circuit, backend, optimization_level=0)
    return backend.run(compiled, shots=1).result().get_statevector()


def compute_statevector(circuit: dict[str, Any]) -> np.ndarray | None:
    """精確的狀態向量（自動更新用）。太多位元時回傳 None。"""
    model = CircuitModel.from_snapshot(circuit)
    if model.num_qubits > MAX_STATEVECTOR_QUBITS or model.state_blocker() is not None:
        return None
    return np.asarray(_exact_state(to_qiskit(model, for_state=True)).data)


def state_unavailable_reason(circuit: dict[str, Any]) -> str | None:
    """為什麼沒有精確狀態向量（給介面顯示原因用）；有的話回傳 None。"""
    model = CircuitModel.from_snapshot(circuit)
    if model.num_qubits > MAX_STATEVECTOR_QUBITS:
        return "size"
    return model.state_blocker()


def sampled_circuit(
    model: CircuitModel, basis: str, replace: Collection[str] | None = None
) -> QuantumCircuit:
    """真正送去取樣的電路。replace：含雜訊時要先換成矩陣閘的閘；理想電路不用換，是 None。

    截斷檢查（truncation.py）也從這裡拿電路，檢查的才會是實際取樣的那一個。
    """
    explicit = model.has_explicit_measure()  # 電路裡有測量元件：只測那些，不再自動測全部
    qc = to_qiskit(model, basis=basis) if explicit else to_qiskit(model)
    if replace is not None:
        qc = lower_for_noise(qc, replace)
    return qc if explicit else measured_circuit(qc, basis)


def _counts(
    qc: Any,
    noise_model: Any,
    shots: int,
    seed: int,
    result_bits: int,
    backend: str = DEFAULT_BACKEND,
) -> dict[str, int]:
    from qiskit.result import marginal_counts

    # 取樣由後端做（預設 Aer；外掛可以換）；位元順序、暫存器、空格的整理一律在這裡，後端不用管
    counts = resolve_backend(backend).run_counts(qc, shots, seed, noise_model)
    if qc.num_clbits > result_bits:
        # measure_all 另加的測量暫存器在高位；低位是條件閘讀取的古典位元。
        return marginal_counts(counts, list(range(qc.num_clbits - result_bits, qc.num_clbits)))
    return merge_counts(counts)


def _noisy_density_matrix(qc: Any, noise_model: Any) -> Any:
    """含雜訊的末態密度矩陣（不含讀取錯誤：它不改變量子態）。給保真度、純度、熵、城市圖用。"""
    from qiskit import transpile
    from qiskit.quantum_info import DensityMatrix
    from qiskit_aer import AerSimulator

    circ = qc.copy()
    circ.save_density_matrix()
    sim = AerSimulator(method="density_matrix", noise_model=noise_model)
    compiled = transpile(circ, sim, optimization_level=0)
    return DensityMatrix(sim.run(compiled).result().data()["density_matrix"])


def _fidelity(qc: Any, noise_model: Any, ideal_state: Any) -> float:
    from qiskit.quantum_info import state_fidelity

    return float(state_fidelity(_noisy_density_matrix(qc, noise_model), ideal_state))


def run_simulation(
    request: SimRequest,
    progress: ProgressFn | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> SimResult:
    started = time.perf_counter()
    exp = request.experiment
    model = CircuitModel.from_snapshot(request.circuit)

    def step(fraction: float, message: str) -> None:
        if cancelled is not None and cancelled():
            raise SimCancelled
        if progress is not None:
            progress(fraction, message)

    explicit = model.has_explicit_measure()
    result_bits = model.num_clbits if explicit else model.num_qubits
    reason = state_unavailable_reason(request.circuit)
    qc_state = to_qiskit(model, for_state=True) if reason is None else None
    noise_model = build_noise_model(exp.noise)
    # 各模擬方法內建的閘不同（MPS 法另外缺 CRX、CRY、CRZ）：沒換成矩陣閘的會被轉譯拆開、雜訊多套幾次
    replace = aer_unsupported_gates(resolve_backend(exp.backend).aer_method)

    total = 1 + len(exp.bases) * (2 if noise_model is not None else 1) + (1 if noise_model else 0)
    done = 0

    step(0.0, "state")
    state = _exact_state(qc_state) if qc_state is not None else None
    done += 1

    bases: dict[str, BasisResult] = {}
    for basis in exp.bases:
        mc = sampled_circuit(model, basis)
        step(done / total, f"ideal.{basis}")
        ideal = _counts(mc, None, exp.shots, exp.seed, result_bits, exp.backend)
        done += 1
        noisy = None
        if noise_model is not None:
            step(done / total, f"noisy.{basis}")
            mc = sampled_circuit(model, basis, replace)
            noisy = _counts(mc, noise_model, exp.shots, exp.seed, result_bits, exp.backend)
            done += 1
        bases[basis] = BasisResult(
            basis=basis,
            ideal_counts=ideal,
            noisy_counts=noisy,
            ideal_parity=parity_expectation(ideal),
            noisy_parity=parity_expectation(noisy) if noisy is not None else None,
            noisy_odd_probability=odd_parity_probability(noisy) if noisy is not None else None,
        )

    fidelity = None
    noisy_rho = None
    if noise_model is not None and state is not None and model.num_qubits <= MAX_FIDELITY_QUBITS:
        step(done / total, "fidelity")
        lowered = lower_for_noise(qc_state, aer_unsupported_gates("density_matrix"))
        from qiskit.quantum_info import state_fidelity

        density = _noisy_density_matrix(lowered, noise_model)
        fidelity = float(state_fidelity(density, state))
        noisy_rho = np.asarray(density.data)
    step(1.0, "done")

    return SimResult(
        revision=request.revision,
        num_qubits=model.num_qubits,
        shots=exp.shots,
        seed=exp.seed,
        noise_enabled=noise_model is not None,
        statevector=np.asarray(state.data) if state is not None else None,
        fidelity=fidelity,
        density_matrix=noisy_rho,
        bases=bases,
        elapsed=time.perf_counter() - started,
        state_unavailable=reason,
        measure_bits=model.num_clbits if explicit else 0,
        depth=model.depth(),
        finished_at=time.time(),
        backend=exp.backend,
        experiment=exp,
        versions=runtime_versions(exp),
    )
