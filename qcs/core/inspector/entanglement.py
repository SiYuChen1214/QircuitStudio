"""一串量子態 → 糾纏曲線：每一步對同一個二分（A｜B）的子系統熵與對數負性。

這是通用函式（ROADMAP 階段 5f、8、10 共用）：輸入任何「(步驟或時間點, 態)」的序列，
輸出每一點的兩種量，所以逐步檢視、時間演化、Floquet 週期都用同一份，不各寫一份。

兩種量（單位都是位元，以 2 為底）：
- 子系統熵 S(ρ_A) = −Tr ρ_A log₂ ρ_A。整個態是**純態**時，它就是 A｜B 的糾纏熵；
  是**混態**（含雜訊、或做過測量／重置的整體態）時，裡面混了古典的不確定性，不是糾纏量。
  混態時 S(ρ_A) 和 S(ρ_B) 一般不相等，這裡一律算使用者選的 A 那一邊。
- 對數負性 E_N = log₂ ‖ρ^{T_A}‖₁（部分轉置後的跡範數）。純態與混態都是糾纏量，所以理想和
  含雜訊的曲線可以直接比。純態時 E_N = 2 log₂(Σ λᵢ)（λᵢ 是 Schmidt 係數），是 Rényi-½
  熵，一般**不等於** S（例如 |ψ⟩ = √0.9|00⟩ + √0.1|11⟩），這是正確的物理，不是誤差。

做法：純態（一維向量）只做一次奇異值分解（SVD），兩個量都由 Schmidt 係數算出，不建 4ⁿ 的
密度矩陣（16 個位元時密度矩陣要 68 GB）。混態（二維密度矩陣，最多 8 個位元）用部分跡與部分轉置。
位元順序是 Qiskit 的 little-endian：張量的第 i 軸是位元 n−1−i。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from qcs.core.inspector.metrics import is_pure, num_qubits, pure_vector
from qcs.core.messages import lmsg

ENTROPY = "entropy"
NEGATIVITY = "negativity"
MEASURES = (ENTROPY, NEGATIVITY)
EIG_TOL = 1e-12  # 比這小的特徵值（機率）當成 0：log 0 沒有定義，0·log 0 = 0

Cancelled = Callable[[], bool]


class CurveCancelled(Exception):
    """背景計算被取消（時間軸換新、二分改了）。"""


def default_partition(n: int) -> tuple[int, ...]:
    """預設的 A：編號較小的 ⌊n/2⌋ 個位元（2 個位元時是 q0｜q1）。只有 1 個位元時沒有二分。"""
    return tuple(range(n // 2)) if n >= 2 else ()


def valid_partition(subsystem: Sequence[int], n: int) -> bool:
    """A 不能是空的、不能是全部、不能有重複或不存在的位元。"""
    qubits = list(subsystem)
    return (
        0 < len(qubits) < n
        and len(set(qubits)) == len(qubits)
        and all(
            isinstance(q, (int, np.integer)) and not isinstance(q, bool) and 0 <= q < n
            for q in qubits
        )
    )


def _axes(qubits: Sequence[int], n: int) -> list[int]:
    """這些位元在張量裡的軸（由高位元到低位元，和 Qiskit 的 reshape 一致）。"""
    return [n - 1 - q for q in sorted(qubits, reverse=True)]


def schmidt_coefficients(vector: np.ndarray, subsystem: Sequence[int]) -> np.ndarray:
    """純態對 A｜B 的 Schmidt 係數 λ₁ ≥ λ₂ ≥ … ≥ 0（Σλ² = 1）：振幅排成 (A)×(B) 矩陣做 SVD。"""
    psi = np.asarray(vector, dtype=complex)
    n = num_qubits(psi)
    rest = [q for q in range(n) if q not in subsystem]
    tensor = psi.reshape([2] * n).transpose(_axes(subsystem, n) + _axes(rest, n))
    matrix = tensor.reshape(2 ** len(subsystem), 2 ** len(rest))
    return np.clip(np.linalg.svd(matrix, compute_uv=False), 0.0, None)


def _entropy_bits(probabilities: np.ndarray) -> float:
    p = probabilities[probabilities > EIG_TOL]
    if p.size == 0:
        return 0.0
    value = float(-np.sum(p * np.log2(p)))
    return value if value > 0 else 0.0  # 不回傳 −0.0（介面會顯示成「−0.0000」）


def reduced_density(rho: np.ndarray, subsystem: Sequence[int]) -> np.ndarray:
    """密度矩陣對其餘位元取部分跡，留下 A。A 的位元依編號由大到小排（和 Qiskit partial_trace 一致）。"""
    arr = np.asarray(rho, dtype=complex)
    n = num_qubits(arr)
    keep = _axes(subsystem, n)
    rest = _axes([q for q in range(n) if q not in subsystem], n)
    dim_a, dim_b = 2 ** len(keep), 2 ** len(rest)
    tensor = arr.reshape([2] * (2 * n)).transpose(
        keep + rest + [n + a for a in keep] + [n + a for a in rest]
    )
    return np.einsum("ijkj->ik", tensor.reshape(dim_a, dim_b, dim_a, dim_b))


def partial_transpose(rho: np.ndarray, subsystem: Sequence[int]) -> np.ndarray:
    """對 A 的位元做部分轉置（列軸與行軸互換）。"""
    arr = np.asarray(rho, dtype=complex)
    n = num_qubits(arr)
    perm = list(range(2 * n))
    for q in subsystem:
        row, col = n - 1 - q, 2 * n - 1 - q
        perm[row], perm[col] = perm[col], perm[row]
    return arr.reshape([2] * (2 * n)).transpose(perm).reshape(2**n, 2**n)


@dataclass(frozen=True)
class Entanglement:
    """一個態對 A｜B 的兩種量。pure：整個態是不是純態（S 只有在純態時才是糾纏熵）。"""

    entropy: float
    negativity: float
    pure: bool


def measure_state(state: np.ndarray, subsystem: Sequence[int]) -> Entanglement:
    """一個態的子系統熵 S(ρ_A) 與對數負性 E_N（位元）。state：一維＝純態，二維＝密度矩陣。"""
    arr = np.asarray(state)
    n = num_qubits(arr)
    if not valid_partition(subsystem, n):
        raise ValueError(lmsg("core.inspector.entanglement.01", n=n))
    vector = arr if arr.ndim == 1 else (pure_vector(arr) if is_pure(arr) else None)
    if vector is not None:
        coefficients = schmidt_coefficients(vector, subsystem)
        total = float(np.sum(coefficients))
        negativity = 2.0 * math.log2(total) if total > 0 else 0.0
        return Entanglement(_entropy_bits(coefficients**2), max(negativity, 0.0), True)
    reduced = reduced_density(arr, subsystem)
    entropy = _entropy_bits(np.clip(np.linalg.eigvalsh(reduced).real, 0.0, None))
    values = np.linalg.eigvalsh(partial_transpose(arr, subsystem))
    trace_norm = float(np.sum(np.abs(values)))
    negativity = math.log2(trace_norm) if trace_norm > 0 else 0.0
    return Entanglement(entropy, max(negativity, 0.0), False)


@dataclass(frozen=True)
class EntanglementCurve:
    """整條序列的曲線。steps[i] 是第 i 個點的步驟（或時間點）；三個陣列一樣長。"""

    subsystem: tuple[int, ...]
    steps: np.ndarray
    entropy: np.ndarray
    negativity: np.ndarray
    pure: np.ndarray  # bool：那一點的整個態是不是純態

    def values(self, measure: str) -> np.ndarray:
        return self.negativity if measure == NEGATIVITY else self.entropy

    def at(self, step: int) -> Entanglement | None:
        hits = np.flatnonzero(self.steps == step)
        if hits.size == 0:
            return None
        i = int(hits[0])
        return Entanglement(float(self.entropy[i]), float(self.negativity[i]), bool(self.pure[i]))


def entanglement_curve(
    states: Iterable[tuple[int, np.ndarray]],
    subsystem: Sequence[int],
    cancelled: Cancelled | None = None,
) -> EntanglementCurve:
    """對序列裡的每個態算 measure_state。cancelled() 為真就丟 CurveCancelled（背景執行用）。"""
    steps: list[int] = []
    entropy: list[float] = []
    negativity: list[float] = []
    pure: list[bool] = []
    for step, state in states:
        if cancelled is not None and cancelled():
            raise CurveCancelled
        m = measure_state(state, subsystem)
        steps.append(int(step))
        entropy.append(m.entropy)
        negativity.append(m.negativity)
        pure.append(m.pure)
    return EntanglementCurve(
        subsystem=tuple(sorted(subsystem)),
        steps=np.asarray(steps, dtype=int),
        entropy=np.asarray(entropy, dtype=float),
        negativity=np.asarray(negativity, dtype=float),
        pure=np.asarray(pure, dtype=bool),
    )
