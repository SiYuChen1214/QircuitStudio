"""單一時間點的量子態分析量：機率、單位元布洛赫向量（由約化密度矩陣）、純度、相對相位，
以及兩個態之間的差異（前／後、理想／雜訊）。

數學定義（測試逐一對照 Qiskit，見 tests/reference/test_inspector_metrics.py）：
- 輸入的「態」是一維陣列（純態的狀態向量）或二維陣列（密度矩陣）。位元順序是 Qiskit 的
  little-endian：索引的最低位是 q0。
- 單位元布洛赫向量：r_i = Tr(ρ_q σ_i)，ρ_q 是約化密度矩陣。**不正規化**：純態 |r| = 1，
  和其他位元糾纏或有雜訊時 |r| < 1。
- 相對相位只對純態有意義：以「振幅最大的基底態」為參考（並列取索引最小的），其他基底態的
  相位減去參考的相位，所以整體相位（global phase）不會出現。振幅小於 AMP_TOL 的基底態沒有
  定義，回傳 None（不是 0）。
- 機率差異用解析機率（由態直接算），不是取樣估計。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from qcs.core.messages import lmsg

AMP_TOL = 1e-9  # 振幅小於這個值，相位沒有定義
RADIUS_TOL = 1e-9  # 布洛赫向量長度小於這個值，方位角沒有定義
PURE_TOL = 1e-9

State = np.ndarray


def is_vector(state: State) -> bool:
    return np.ndim(state) == 1


def num_qubits(state: State) -> int:
    dim = np.asarray(state).shape[0]
    n = int(dim).bit_length() - 1
    if 2**n != dim:
        raise ValueError(lmsg("core.inspector.metrics.01"))
    return n


def probabilities(state: State) -> np.ndarray:
    """解析機率 p_i = |ψ_i|² 或 ρ_ii，索引的最低位是 q0。"""
    arr = np.asarray(state)
    p = np.abs(arr) ** 2 if is_vector(arr) else np.real(np.diag(arr))
    return np.clip(p, 0.0, None)


def purity(state: State) -> float:
    """Tr(ρ²)：純態 1，完全混合 1/2ⁿ。"""
    arr = np.asarray(state)
    if is_vector(arr):
        return float(np.real(np.vdot(arr, arr)) ** 2)
    return float(np.real(np.sum(arr * arr.T)))  # Tr(ρ²) = Σ_ij ρ_ij ρ_ji


def is_pure(state: State) -> bool:
    return abs(purity(state) - 1.0) < PURE_TOL


def reduced_qubit(state: State, qubit: int) -> np.ndarray:
    """單一位元的約化密度矩陣（2×2）。純態用張量縮併，不配置 4ⁿ 的密度矩陣。"""
    arr = np.asarray(state, dtype=complex)
    n = num_qubits(arr)
    if not 0 <= qubit < n:
        raise ValueError(lmsg("core.inspector.metrics.02"))
    axis = n - 1 - qubit  # 張量第 i 軸對應位元 n−1−i
    if is_vector(arr):
        m = np.moveaxis(arr.reshape([2] * n), axis, 0).reshape(2, -1)
        return m @ m.conj().T
    rest = [i for i in range(n) if i != axis]
    t = np.moveaxis(
        arr.reshape([2] * (2 * n)),
        [axis, n + axis, *rest, *[n + i for i in rest]],
        list(range(2 * n)),
    ).reshape(4, 2 ** (n - 1), 2 ** (n - 1))
    return np.trace(t, axis1=1, axis2=2).reshape(2, 2)  # 其餘位元的列＝行才有貢獻：取跡


def bloch_vector_of(rho_q: np.ndarray) -> tuple[float, float, float]:
    """r = (Tr ρX, Tr ρY, Tr ρZ)：x = 2Re ρ01、y = −2Im ρ01、z = ρ00 − ρ11。"""
    return (
        float(2 * rho_q[0, 1].real),
        float(-2 * rho_q[0, 1].imag),
        float(rho_q[0, 0].real - rho_q[1, 1].real),
    )


def bloch_vectors(state: State) -> list[tuple[float, float, float]]:
    """每個位元的 (x, y, z)，順序 q0, q1, …；純態與混合態都適用，長度由密度矩陣決定。"""
    return [bloch_vector_of(reduced_qubit(state, q)) for q in range(num_qubits(state))]


def bloch_azimuth(vec: tuple[float, float, float]) -> float | None:
    """方位角 φ（弧度，0～2π）；向量在球心或在 z 軸上時沒有定義。"""
    x, y, z = vec
    if math.sqrt(x * x + y * y + z * z) < RADIUS_TOL or math.hypot(x, y) < RADIUS_TOL:
        return None
    return float(math.atan2(y, x) % (2 * math.pi))


def wrap_pi(angle: float) -> float:
    """折到 (−π, π]。"""
    a = (angle + math.pi) % (2 * math.pi) - math.pi
    return math.pi if a <= -math.pi + 1e-12 else a


def reference_index(vector: np.ndarray, *, tol: float = AMP_TOL) -> int | None:
    """相位的參考基底態：振幅最大者，並列時取索引最小的；全部小於 tol 就是 None。"""
    amps = np.abs(vector)
    top = float(amps.max()) if amps.size else 0.0
    if top < tol:
        return None
    return int(np.flatnonzero(amps >= top - 1e-9)[0])


def _vector_of_pure(rho: np.ndarray) -> np.ndarray:
    """純態密度矩陣 → 狀態向量（差一個整體相位，沒有影響）。"""
    _, vectors = np.linalg.eigh(rho)
    return vectors[:, -1]  # eigh 由小到大排，最大特徵值（純態是 1）在最後


def pure_vector(state: State) -> np.ndarray | None:
    """純態的狀態向量；混合態回傳 None。"""
    arr = np.asarray(state, dtype=complex)
    if is_vector(arr):
        return arr
    return _vector_of_pure(arr) if is_pure(arr) else None


def relative_phases(state: State, *, tol: float = AMP_TOL) -> list[float | None] | None:
    """各基底態相對於參考基底態的相位（弧度，(−π, π]；參考本身是 0）。

    混合態沒有單一的相位，回傳 None。振幅小於 tol 的基底態是 None（相位未定義，不是 0）。
    """
    vec = pure_vector(state)
    if vec is None:
        return None
    ref = reference_index(vec, tol=tol)
    if ref is None:
        return None
    base = np.angle(vec[ref])
    return [wrap_pi(float(np.angle(a) - base)) if abs(a) >= tol else None for a in vec]


def common_phase_difference(
    before: State, after: State, *, tol: float = AMP_TOL
) -> tuple[list[float | None] | None, int | None]:
    """兩個純態的相位差，各自減掉「共同參考基底態」的相位，所以全域相位互相抵消。

    共同參考 = min(|b_i|, |a_i|) 最大的基底態。例如 X|0⟩ = |1⟩：兩邊沒有共同的基底態，
    相位差沒有定義（None），不會顯示任意的角度。混合態沒有相位，回傳 None。
    """
    b, a = pure_vector(before), pure_vector(after)
    if b is None or a is None:
        return None, None
    common = np.minimum(np.abs(b), np.abs(a))
    ref = int(np.argmax(common))
    if common[ref] < tol:
        return None, None
    shift = np.angle(a[ref]) - np.angle(b[ref])
    out: list[float | None] = []
    for bi, ai in zip(b, a, strict=True):
        if abs(bi) < tol or abs(ai) < tol:
            out.append(None)
        else:
            out.append(wrap_pi(float(np.angle(ai) - np.angle(bi) - shift)))
    return out, ref


def probability_tvd(p: np.ndarray, q: np.ndarray) -> float:
    """解析機率分布的總變差距離 ½Σ|p−q|（不是取樣的估計）。"""
    return float(0.5 * np.sum(np.abs(np.asarray(p) - np.asarray(q))))


@dataclass(frozen=True)
class StateDelta:
    """兩個態（前→後，或理想→雜訊）的差異。不適用的項目是 None（介面顯示 N/A）。"""

    probability_diff: np.ndarray  # after − before（解析機率）
    tvd: float
    fidelity: float  # F(before, after)
    trace_distance: float
    purity_before: float
    purity_after: float
    purity_diff: float
    bloch_before: list[tuple[float, float, float]]
    bloch_after: list[tuple[float, float, float]]
    bloch_diff: list[tuple[float, float, float]]  # 每個位元的向量差
    bloch_shift: list[float]  # |Δr|
    azimuth_diff: list[float | None]  # 每個位元方位角的變化（兩邊都有定義才有）
    phase_before: list[float | None] | None
    phase_after: list[float | None] | None
    phase_diff: list[float | None] | None  # 以共同參考算的相位變化；沒有共同參考就是 None
    phase_reference: int | None  # 算 phase_diff 用的共同參考基底態


def _fidelity_and_distance(before: State, after: State) -> tuple[float, float]:
    """保真度與跡距離。兩個都是純態向量時用閉式（F = |⟨a|b⟩|²、D = √(1−F)），
    不建 4ⁿ 的密度矩陣：16 個位元時密度矩陣要 68 GB，閉式只要 O(2ⁿ)。"""
    if is_vector(before) and is_vector(after):
        a, b = np.asarray(before, dtype=complex), np.asarray(after, dtype=complex)
        overlap = np.vdot(a, b)
        fidelity = float(min(abs(overlap) ** 2, 1.0))
        # D = √(1−F) = ‖b − ⟨a|b⟩a‖（b 垂直於 a 的那一份的長度）。F 接近 1 時直接算 1−F
        # 會損失精度（兩個一樣的態會得到 1e-8 而不是 0），用殘差向量就很穩
        distance = float(np.linalg.norm(b - overlap * a))
        return fidelity, min(distance, 1.0)
    from qcs.core.analysis import state_fidelity, trace_distance

    return float(state_fidelity(before, after)), float(trace_distance(before, after))


def compare_states(before: State, after: State) -> StateDelta:
    fidelity, distance = _fidelity_and_distance(before, after)

    bb, ba = bloch_vectors(before), bloch_vectors(after)
    diff = [(a[0] - b[0], a[1] - b[1], a[2] - b[2]) for b, a in zip(bb, ba, strict=True)]
    azb = [bloch_azimuth(v) for v in bb]
    aza = [bloch_azimuth(v) for v in ba]
    az_diff = [
        None if x is None or y is None else wrap_pi(y - x) for x, y in zip(azb, aza, strict=True)
    ]
    pb, pa = probabilities(before), probabilities(after)
    phase_diff, ref = common_phase_difference(before, after)
    pu_b, pu_a = purity(before), purity(after)
    return StateDelta(
        probability_diff=pa - pb,
        tvd=probability_tvd(pb, pa),
        fidelity=fidelity,
        trace_distance=distance,
        purity_before=pu_b,
        purity_after=pu_a,
        purity_diff=pu_a - pu_b,
        bloch_before=bb,
        bloch_after=ba,
        bloch_diff=diff,
        bloch_shift=[float(math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)) for d in diff],
        azimuth_diff=az_diff,
        phase_before=relative_phases(before),
        phase_after=relative_phases(after),
        phase_diff=phase_diff,
        phase_reference=ref,
    )


def interpolate_bloch(
    a: tuple[float, float, float], b: tuple[float, float, float], t: float
) -> tuple[float, float, float]:
    """兩個布洛赫向量之間的內插（只用在動畫的箭頭，數字永遠是快照的值）。

    方向沿大圓走（球面線性內插），長度線性變化，所以純態之間的路徑留在球面上，
    而不是直線穿過球內；任一邊在球心（方向沒有定義）就直接線性內插。
    """
    t = max(0.0, min(1.0, t))
    va, vb = np.array(a, dtype=float), np.array(b, dtype=float)
    ra, rb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
    if ra < RADIUS_TOL or rb < RADIUS_TOL:
        out = va + (vb - va) * t
        return float(out[0]), float(out[1]), float(out[2])
    ua, ub = va / ra, vb / rb
    cos = float(np.clip(np.dot(ua, ub), -1.0, 1.0))
    angle = math.acos(cos)
    if angle < 1e-9:
        direction = ua
    elif math.pi - angle < 1e-6:
        # 正好相反：大圓不唯一，選一條垂直於 ua 的路徑
        helper = np.array([1.0, 0.0, 0.0]) if abs(ua[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        side = np.cross(ua, helper)
        side /= np.linalg.norm(side)
        direction = math.cos(math.pi * t) * ua + math.sin(math.pi * t) * side
    else:
        direction = (math.sin((1 - t) * angle) * ua + math.sin(t * angle) * ub) / math.sin(angle)
    out = direction * (ra + (rb - ra) * t)
    return float(out[0]), float(out[1]), float(out[2])
