"""讀取錯誤緩解（readout error mitigation）：用校正矩陣把「量到的分布」還原成「實際的分布」。

做法（和 Qiskit 的「逐位元」校正一樣）：
1. 校正：跑兩個電路——全部位元都不動（|0…0⟩）、全部位元都翻成 |1…1⟩——各量測 shots 次。
   每個位元 q 的校正矩陣是 2×2：A_q[量到的][實際]，欄的和是 1。
2. 假設各位元的讀取錯誤彼此獨立，整體矩陣是張量積 A = A_{n−1} ⊗ … ⊗ A_0
   （位元順序和 Qiskit 一樣：計數字串最右邊是 q0，向量的索引就是那個二進位數）。
3. 量到的機率 p_meas = A · p_true。反推 p_true 用「非負最小平方法」：
   min ‖A·x − p_meas‖，x ≥ 0，再除以總和讓它加起來是 1。直接反矩陣可能算出負的機率
   （取樣的統計雜訊被放大），非負的限制可以避免。

校正只含讀取錯誤：模擬可以把讀取錯誤和閘的誤差分開（校正電路用「只有讀取錯誤」的雜訊模型），
所以這裡校正出來的就是純讀取錯誤。真機的校正電路用的 X 閘本身也有誤差，會混進去（階段 7 處理）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import reduce
from typing import TYPE_CHECKING

import numpy as np

from qcs.core.messages import lmsg

if TYPE_CHECKING:
    from qiskit import QuantumCircuit

MAX_MITIGATION_QUBITS = 10  # 整體矩陣是 2ⁿ × 2ⁿ；NNLS 在 10 個位元約 0.2 秒


class MitigationError(ValueError):
    """緩解做不了。訊息是白話文；code 讓介面挑對應的說明（noise_off、measure、size…）。"""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, eq=False)  # 內含 numpy 陣列，不比對內容
class Calibration:
    """每個量子位元的 2×2 校正矩陣 A_q[量到的][實際]，索引就是位元編號。"""

    matrices: tuple[np.ndarray, ...]
    shots: int

    @property
    def num_qubits(self) -> int:
        return len(self.matrices)

    def p01(self, qubit: int) -> float:
        """P(讀成 1 | 實際是 0)。"""
        return float(self.matrices[qubit][1, 0])

    def p10(self, qubit: int) -> float:
        """P(讀成 0 | 實際是 1)。"""
        return float(self.matrices[qubit][0, 1])


@dataclass(frozen=True)
class Mitigated:
    probabilities: dict[str, float]  # 緩解後的機率（非負、總和 1）
    quasi_negative: float  # 直接用反矩陣會出現的負機率總量（0＝沒有負的，NNLS 沒有動手）
    residual: float  # ‖A·x − p_meas‖：還原出來的分布「重新加上讀取錯誤」後，離量到的有多遠


# ── 校正 ───────────────────────────────────────────────────────────────
def calibration_circuits(num_qubits: int) -> tuple[QuantumCircuit, QuantumCircuit]:
    """（全部是 0, 全部是 1）兩個校正電路，各自量測所有位元。"""
    from qiskit import QuantumCircuit

    zeros = QuantumCircuit(num_qubits)
    zeros.measure_all()
    ones = QuantumCircuit(num_qubits)
    ones.x(range(num_qubits))
    ones.measure_all()
    return zeros, ones


def _marginal_ones(counts: Mapping[str, int], qubit: int) -> float:
    """計數裡「q 讀成 1」的比例（字串最右邊是 q0，所以從右邊數）。"""
    total = sum(counts.values())
    if total == 0:
        raise MitigationError(lmsg("core.mitigation.readout.01"))
    ones = sum(v for key, v in counts.items() if key.replace(" ", "")[::-1][qubit] == "1")
    return ones / total


def calibration_from_counts(
    zeros: Mapping[str, int], ones: Mapping[str, int], num_qubits: int
) -> Calibration:
    mats = []
    for q in range(num_qubits):
        p01 = _marginal_ones(zeros, q)  # 實際 0，讀成 1
        p10 = 1.0 - _marginal_ones(ones, q)  # 實際 1，讀成 0
        mats.append(np.array([[1 - p01, p10], [p01, 1 - p10]]))
    shots = sum(zeros.values())
    return Calibration(tuple(mats), shots)


def calibration_from_probabilities(p01: list[float], p10: list[float]) -> Calibration:
    """直接給定每個位元的 P(1|0)、P(0|1)（測試與「已知校正」用）。"""
    mats = tuple(np.array([[1 - a, b], [a, 1 - b]]) for a, b in zip(p01, p10, strict=True))
    return Calibration(mats, 0)


def run_calibration(
    num_qubits: int, noise_model: object | None, shots: int, seed: int
) -> Calibration:
    """在給定的（只含讀取錯誤的）雜訊模型下跑校正電路，用 Aer。"""
    from qiskit import transpile
    from qiskit_aer import AerSimulator

    sim = AerSimulator(noise_model=noise_model) if noise_model is not None else AerSimulator()
    circuits = [transpile(qc, sim, optimization_level=0) for qc in calibration_circuits(num_qubits)]
    result = sim.run(circuits, shots=shots, seed_simulator=seed).result()
    return calibration_from_counts(result.get_counts(0), result.get_counts(1), num_qubits)


# ── 緩解 ───────────────────────────────────────────────────────────────
def assignment_matrix(calibration: Calibration) -> np.ndarray:
    """整體的 2ⁿ × 2ⁿ 矩陣 A = A_{n−1} ⊗ … ⊗ A_0（索引的第 k 個位元是 qk）。"""
    return reduce(np.kron, reversed(calibration.matrices))


def probability_vector(counts: Mapping[str, float], num_qubits: int) -> np.ndarray:
    vec = np.zeros(2**num_qubits)
    for key, value in counts.items():
        vec[int(key.replace(" ", ""), 2)] += value
    total = vec.sum()
    if total <= 0:
        raise MitigationError(lmsg("core.mitigation.readout.02"))
    return vec / total


def vector_to_probabilities(vec: np.ndarray, num_qubits: int) -> dict[str, float]:
    return {format(i, f"0{num_qubits}b"): float(v) for i, v in enumerate(vec)}


def mitigate_probabilities(calibration: Calibration, measured: Mapping[str, float]) -> Mitigated:
    """把量到的分布（計數或機率都可以）還原。"""
    from scipy.optimize import nnls

    n = calibration.num_qubits
    if n > MAX_MITIGATION_QUBITS:
        raise MitigationError(
            lmsg("core.mitigation.readout.03", MAX_MITIGATION_QUBITS=MAX_MITIGATION_QUBITS, n=n),
            "size",
        )
    matrix = assignment_matrix(calibration)
    p_meas = probability_vector(measured, n)
    try:
        quasi = np.linalg.solve(matrix, p_meas)
    except np.linalg.LinAlgError as exc:
        raise MitigationError(
            lmsg("core.mitigation.readout.04"),
            "singular",
        ) from exc
    solution, _ = nnls(matrix, p_meas)
    total = solution.sum()
    if total <= 0:
        raise MitigationError(lmsg("core.mitigation.readout.05"))
    solution = solution / total
    return Mitigated(
        probabilities=vector_to_probabilities(solution, n),
        quasi_negative=float(-quasi[quasi < 0].sum()),
        residual=float(np.linalg.norm(matrix @ solution - p_meas)),
    )
