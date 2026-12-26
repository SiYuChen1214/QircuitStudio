"""量子資訊的分析量：約化密度矩陣、純度、von Neumann 熵、糾纏熵、Schmidt 分解、concurrence、
negativity、保真度、跡距離、過程保真度、精確機率與取樣機率的對照。

不自己寫模擬器：全部交給 qiskit.quantum_info 或 numpy 做線性代數；這裡只負責「接起來」、
處理位元順序（Qiskit 的 little-endian：位元 k 對應狀態向量索引的第 k 位，q0 是最低位）、
並且在不適用的情況下丟出**白話**的錯誤（例如對混合態問「糾纏熵」）。
輸入的「態」可以是 Statevector、DensityMatrix，或 numpy 陣列（一維＝態向量，二維＝密度矩陣）。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from qcs.core.analysis.basic import merge_counts
from qcs.core.messages import lmsg

if TYPE_CHECKING:
    from qiskit.quantum_info import DensityMatrix, Statevector

PURE_TOL = 1e-9  # 純度離 1 小於這個值就當作純態
EIG_TOL = 1e-12  # 特徵值小於這個值當作 0（避免 log(0) 與數值雜訊）


class AnalysisError(ValueError):
    """這個分析量在目前的情況下沒有意義或算不了。訊息是白話，直接給使用者看。"""


# ── 轉換 ───────────────────────────────────────────────
def num_qubits_of(state: Any) -> int:
    dim = state.dim if hasattr(state, "dim") else np.asarray(state).shape[0]
    n = int(dim).bit_length() - 1
    if 2**n != dim:
        raise AnalysisError(lmsg("core.analysis.info.01"))
    return n


def as_density(state: Any) -> DensityMatrix:
    from qiskit.quantum_info import DensityMatrix, Statevector

    if isinstance(state, DensityMatrix):
        if state.data.flags.aligned:
            return state
        return DensityMatrix(state.data.copy(order="F"), dims=state.dims())
    if isinstance(state, Statevector):
        return DensityMatrix(state)
    arr = np.require(state, dtype=complex, requirements=["A"])
    if arr.ndim == 1:
        return DensityMatrix(Statevector(arr))
    if arr.ndim == 2 and arr.shape[0] == arr.shape[1]:
        return DensityMatrix(arr)
    raise AnalysisError(lmsg("core.analysis.info.02"))


def as_statevector(state: Any) -> Statevector:
    """純態才能轉成狀態向量；混合態丟白話錯誤。"""
    from qiskit.quantum_info import DensityMatrix, Statevector

    # Qiskit 原生 Pauli 核心要求向量連續、起始位址對齊。矩陣的欄或反向切片常不連續。
    if isinstance(state, Statevector):
        if state.data.flags.c_contiguous and state.data.flags.aligned:
            return state
        return Statevector(state.data.copy(), dims=state.dims())
    if isinstance(state, DensityMatrix) or np.ndim(state) == 2:
        rho = as_density(state)
        if not is_pure(rho):
            raise AnalysisError(lmsg("core.analysis.info.03"))
        values, vectors = np.linalg.eigh(rho.data)
        state = vectors[:, int(np.argmax(values))]
    return Statevector(np.require(state, dtype=complex, requirements=["C", "A"]))


def _check_qubits(qubits: Sequence[int], n: int, what: str) -> list[int]:
    out = [int(q) for q in qubits]
    if len(set(out)) != len(out):
        raise AnalysisError(lmsg("core.analysis.info.04", what=what))
    bad = [q for q in out if not 0 <= q < n]
    if bad:
        raise AnalysisError(
            lmsg("core.analysis.info.05", what=what, bad=", ".join(f"q{q}" for q in bad), v=n - 1)
        )
    return out


# ── 純度、熵 ───────────────────────────────────────────
def reduced_state(state: Any, keep: Sequence[int]) -> DensityMatrix:
    """只保留 keep 這些位元的約化密度矩陣（其餘位元做部分跡）。

    約化後的位元順序：保留的位元依「原本的編號由小到大」排列（Qiskit 的 partial_trace 慣例）。
    """
    from qiskit.quantum_info import partial_trace

    # Qiskit 可直接縮併純態，不必先配置完整的 4ⁿ 密度矩陣。
    source = _as_qiskit_state(state)
    n = num_qubits_of(source)
    kept = _check_qubits(keep, n, lmsg("core.analysis.info.06"))
    if not kept:
        raise AnalysisError(lmsg("core.analysis.info.07"))
    traced = [q for q in range(n) if q not in kept]
    return partial_trace(source, traced) if traced else as_density(source)


def purity(state: Any) -> float:
    """Tr(ρ²)：1＝純態，1/2ⁿ＝完全混合態。"""
    data = _as_qiskit_state(state).data
    if data.ndim == 1:
        return float(np.vdot(data, data).real ** 2)
    # 只需要對角線總和，不建立整個矩陣乘積。
    return float(np.einsum("ij,ji->", data, data).real)


def is_pure(state: Any) -> bool:
    return abs(purity(state) - 1.0) < PURE_TOL


def _eigenvalues(rho: Any) -> np.ndarray:
    values = np.linalg.eigvalsh(as_density(rho).data)
    values = np.clip(values.real, 0.0, None)  # 數值雜訊可能讓很小的特徵值變成 -1e-17
    return values[values > EIG_TOL]


def von_neumann_entropy(state: Any, base: float = 2.0) -> float:
    """S(ρ) = −Tr(ρ log ρ)，預設以 2 為底（單位：位元；最大值是量子位元數）。"""
    values = _eigenvalues(state)
    if values.size == 0:
        return 0.0
    entropy = float(-np.sum(values * np.log(values)) / math.log(base))
    return max(entropy, 0.0)


def entanglement_entropy(state: Any, subsystem: Sequence[int]) -> float:
    """純態的二分糾纏熵：S(ρ_A)，A 是 subsystem 這幾個位元。任意切法都可以。

    只適用於**純態**（Bell 態是 1 位元）。混合態（例如含雜訊）的 S(ρ_A) 不是糾纏的量，
    請改看 negativity 或互信息。
    """
    source = _as_qiskit_state(state)
    n = num_qubits_of(source)
    kept = _check_qubits(subsystem, n, lmsg("core.analysis.info.08"))
    if not kept or len(kept) == n:
        raise AnalysisError(lmsg("core.analysis.info.09"))
    if not is_pure(source):
        raise AnalysisError(lmsg("core.analysis.info.10"))
    if len(kept) > n // 2:
        kept = [q for q in range(n) if q not in kept]
    return von_neumann_entropy(reduced_state(source, kept))


def mutual_information(state: Any, a: Sequence[int], b: Sequence[int]) -> float:
    """I(A:B) = S(A) + S(B) − S(AB)，以 2 為底。混合態也適用（量的是總相關）。"""
    rho = as_density(state)
    n = num_qubits_of(rho)
    qa, qb = (
        _check_qubits(a, n, lmsg("core.analysis.info.08")),
        _check_qubits(b, n, lmsg("core.analysis.info.11")),
    )
    if set(qa) & set(qb):
        raise AnalysisError(lmsg("core.analysis.info.12"))
    if not qa or not qb:
        raise AnalysisError(lmsg("core.analysis.info.13"))
    s_a, s_b = (
        von_neumann_entropy(reduced_state(rho, qa)),
        von_neumann_entropy(reduced_state(rho, qb)),
    )
    s_ab = von_neumann_entropy(reduced_state(rho, sorted(qa + qb)))
    return max(s_a + s_b - s_ab, 0.0)


# ── Schmidt 分解 ───────────────────────────────────────
@dataclass(frozen=True)
class Schmidt:
    coefficients: np.ndarray  # λ₁ ≥ λ₂ ≥ … ≥ 0，Σλ² = 1
    rank: int  # 不為 0 的係數個數（Schmidt 秩；1＝乘積態）
    entropy: float  # −Σ λ² log₂ λ²（= 糾纏熵）
    subsystem: tuple[int, ...]

    @property
    def probabilities(self) -> np.ndarray:
        return self.coefficients**2


def schmidt_decomposition(state: Any, subsystem: Sequence[int]) -> Schmidt:
    """純態對 A｜B 的 Schmidt 分解：|ψ⟩ = Σ λᵢ |aᵢ⟩|bᵢ⟩。回傳係數、秩與熵。

    做法：把 2ⁿ 個振幅排成 (A 的狀態) × (B 的狀態) 的矩陣，做奇異值分解（SVD），奇異值就是 λᵢ。
    """
    psi = as_statevector(state)
    n = num_qubits_of(psi)
    kept = _check_qubits(subsystem, n, lmsg("core.analysis.info.08"))
    if not kept or len(kept) == n:
        raise AnalysisError(lmsg("core.analysis.info.09"))
    rest = [q for q in range(n) if q not in kept]
    tensor = np.asarray(psi.data, dtype=complex).reshape([2] * n)
    # 張量的第 i 個軸對應位元 n−1−i（little-endian）；把 A 的軸排在前面、B 的排在後面
    axes_a = [n - 1 - q for q in sorted(kept, reverse=True)]
    axes_b = [n - 1 - q for q in sorted(rest, reverse=True)]
    matrix = tensor.transpose(axes_a + axes_b).reshape(2 ** len(kept), 2 ** len(rest))
    coefficients = np.linalg.svd(matrix, compute_uv=False)
    coefficients = np.clip(coefficients, 0.0, None)
    probabilities = coefficients**2
    nonzero = probabilities[probabilities > EIG_TOL]
    entropy = float(-np.sum(nonzero * np.log2(nonzero))) if nonzero.size else 0.0
    return Schmidt(
        coefficients=coefficients,
        rank=int(np.sum(coefficients > math.sqrt(EIG_TOL))),
        entropy=max(entropy, 0.0),
        subsystem=tuple(sorted(kept)),
    )


# ── 糾纏的量 ───────────────────────────────────────────
def concurrence(state: Any) -> float:
    """兩個位元的 concurrence（純態與混合態都適用，Wootters 公式）。0＝可分離，1＝最大糾纏。"""
    from qiskit.quantum_info import concurrence as qi_concurrence

    rho = as_density(state)
    if num_qubits_of(rho) != 2:
        raise AnalysisError(lmsg("app.info_report.03"))
    return float(qi_concurrence(rho))


def partial_transpose_matrix(state: Any, subsystem: Sequence[int]) -> np.ndarray:
    """對 subsystem 這些位元做部分轉置後的矩陣（給 negativity 用）。"""
    rho = as_density(state)
    n = num_qubits_of(rho)
    qubits = _check_qubits(subsystem, n, lmsg("core.analysis.info.14"))
    tensor = np.asarray(rho.data).reshape([2] * (2 * n))
    perm = list(range(2 * n))
    for q in qubits:  # 位元 q 的「列」軸是 n−1−q，「行」軸是 2n−1−q：互換就是轉置那個位元
        row, col = n - 1 - q, 2 * n - 1 - q
        perm[row], perm[col] = perm[col], perm[row]
    return tensor.transpose(perm).reshape(2**n, 2**n)


def negativity(state: Any, subsystem: Sequence[int] | None = None) -> float:
    """負性 N = (‖ρ^{T_B}‖₁ − 1) / 2：部分轉置後所有負特徵值的絕對值總和。

    N > 0 一定有糾纏（混合態也適用，所以含雜訊時看這個）；N = 0 不一定是可分離（兩個位元以上
    有「束縛糾纏」）。subsystem 是被轉置的那一邊 B；沒給時，兩個位元就轉置 q0。
    Bell 態的 N = 0.5。
    """
    rho = as_density(state)
    n = num_qubits_of(rho)
    if n < 2:
        raise AnalysisError(lmsg("core.analysis.info.15"))
    if subsystem is None:
        subsystem = [0]
    qubits = _check_qubits(subsystem, n, lmsg("core.analysis.info.14"))
    if not qubits or len(qubits) == n:
        raise AnalysisError(lmsg("core.analysis.info.16"))
    values = np.linalg.eigvalsh(partial_transpose_matrix(rho, qubits))
    return float(-np.sum(values[values < 0]))


def logarithmic_negativity(state: Any, subsystem: Sequence[int] | None = None) -> float:
    """E_N = log₂(‖ρ^{T_B}‖₁) = log₂(2N + 1)。"""
    return math.log2(2 * negativity(state, subsystem) + 1)


# ── 保真度與距離 ───────────────────────────────────────
def _as_qiskit_state(state: Any):
    """純態（Statevector 或一維陣列）維持純態，不先變成密度矩陣：純態的保真度用內積算，
    比經過矩陣平方根精確很多（差 1e-8 對 1e-16）。"""
    from qiskit.quantum_info import DensityMatrix, Statevector

    if isinstance(state, Statevector):
        return as_statevector(state)
    if isinstance(state, DensityMatrix):
        return as_density(state)
    return as_statevector(state) if np.ndim(state) == 1 else as_density(state)


def state_fidelity(a: Any, b: Any) -> float:
    """態保真度 F(ρ, σ) = (Tr√(√ρ σ √ρ))²；其中一個是純態時就是 ⟨ψ|σ|ψ⟩。1＝完全一樣。"""
    from qiskit.quantum_info import state_fidelity as qi_fidelity

    sa, sb = _as_qiskit_state(a), _as_qiskit_state(b)
    if sa.dim != sb.dim:
        raise AnalysisError(lmsg("core.analysis.info.17"))
    return float(qi_fidelity(sa, sb, validate=False))


def trace_distance(a: Any, b: Any) -> float:
    """跡距離 D(ρ, σ) = ½‖ρ − σ‖₁ = ½ Σ|λᵢ(ρ − σ)|。0＝完全一樣，1＝完全可分辨。"""
    da, db = as_density(a), as_density(b)
    if da.dim != db.dim:
        raise AnalysisError(lmsg("core.analysis.info.17"))
    diff = np.asarray(da.data) - np.asarray(db.data)
    diff = (diff + diff.conj().T) / 2  # 去掉數值上的非 Hermitian 殘留
    return float(0.5 * np.sum(np.abs(np.linalg.eigvalsh(diff))))


def process_fidelity(channel: Any, target: Any) -> float:
    """過程保真度（entanglement fidelity）。channel 是 SuperOp／Operator，target 是么正的 Operator。

    1＝兩個過程一樣；對去極化通道 E(ρ) = (1−p)ρ + p·I/d，過程保真度 = 1 − p + p/d²。
    """
    from qiskit.quantum_info import process_fidelity as qi_process_fidelity

    return float(qi_process_fidelity(channel, target, require_cp=False, require_tp=False))


def average_gate_fidelity(channel: Any, target: Any) -> float:
    """平均閘保真度：對所有輸入態平均的保真度，F_avg = (d·F_pro + 1) / (d + 1)。"""
    from qiskit.quantum_info import average_gate_fidelity as qi_average

    return float(qi_average(channel, target))


# ── 精確機率 vs 取樣機率 ────────────────────────────────
@dataclass(frozen=True)
class OutcomeRow:
    outcome: str  # 位元字串，最右邊是 q0
    exact: float
    sampled: float
    difference: float  # sampled − exact
    sigma: float  # 取樣的標準誤差 √(p(1−p)/N)
    z: float | None  # difference / sigma；sigma = 0（p 為 0 或 1）時沒有定義


@dataclass(frozen=True)
class ProbabilityComparison:
    rows: tuple[OutcomeRow, ...]
    shots: int
    total_variation: float  # ½ Σ|差|
    max_abs_difference: float
    max_abs_z: float  # 差距超過幾個標準誤差；一般取樣不會超過 ≈ 4


def compare_probabilities(
    exact: Mapping[str, float], counts: Mapping[str, int]
) -> ProbabilityComparison:
    """精確機率（來自狀態向量）對照取樣的結果。

    取樣是「每次測量是獨立的」，所以每個結果的機率估計值的標準誤差是 √(p(1−p)/N)；
    差距落在 ±3σ 以內是正常的取樣波動，遠超過就代表電路或雜訊設定和理想分布真的不同。
    計數的鍵可以有空白（多個古典暫存器），會自動拿掉。
    """
    cleaned = merge_counts(counts)
    shots = sum(cleaned.values())
    if shots <= 0:
        raise AnalysisError(lmsg("core.analysis.info.18"))
    outcomes = sorted(set(exact) | set(cleaned))
    rows = []
    for key in outcomes:
        p = float(exact.get(key, 0.0))
        q = cleaned.get(key, 0) / shots
        sigma = math.sqrt(max(p * (1 - p), 0.0) / shots)
        z = (q - p) / sigma if sigma > 0 else None
        rows.append(OutcomeRow(key, p, q, q - p, sigma, z))
    zs = [abs(r.z) for r in rows if r.z is not None]
    return ProbabilityComparison(
        rows=tuple(rows),
        shots=shots,
        total_variation=0.5 * sum(abs(r.difference) for r in rows),
        max_abs_difference=max((abs(r.difference) for r in rows), default=0.0),
        max_abs_z=max(zs, default=0.0),
    )
