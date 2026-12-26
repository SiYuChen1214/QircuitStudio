"""布洛赫向量：把 n 位元的純態拆成「每個位元單獨看」的 (x, y, z)。

和其他位元糾纏時，單一位元是混合態，向量會比 1 短（Bell 態的兩個位元都是 0 向量）。
直接求單位元 Pauli 期望值，避免配置完整的 4ⁿ 密度矩陣。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from qcs.core.messages import lmsg

_EPS = 1e-9  # 長度小於這個值，方向沒有意義（向量在球心）


@dataclass(frozen=True)
class BlochInfo:
    """一顆球的完整資訊：向量座標、長度、純度，以及向量的方向角。"""

    x: float
    y: float
    z: float
    radius: float  # |r|：1＝純態，0＝最大混合（例如 Bell 態裡的單一位元）
    purity: float  # Tr(ρ²) = (1 + |r|²) / 2，單一位元一律介於 1/2 到 1
    theta_deg: float | None  # 與 +z 軸的夾角 0°～180°；向量在球心時沒有定義
    phi_deg: float | None  # 在 xy 平面的方位角 0°～360°；向量在 z 軸上（或球心）時沒有定義


def bloch_info(vector: tuple[float, float, float]) -> BlochInfo:
    """由布洛赫向量 (x, y, z) 算出長度、純度與方向角。

    單一量子位元的密度矩陣是 ρ = (I + x·X + y·Y + z·Z) / 2，所以 Tr(ρ²) = (1 + |r|²) / 2。
    """
    x, y, z = (float(c) for c in vector)
    radius = float(np.sqrt(x * x + y * y + z * z))
    purity = (1.0 + radius * radius) / 2.0
    theta = phi = None
    if radius > _EPS:
        theta = float(np.degrees(np.arccos(np.clip(z / radius, -1.0, 1.0))))
        if np.hypot(x, y) > _EPS:
            phi = float(np.degrees(np.arctan2(y, x)) % 360.0)
    return BlochInfo(x, y, z, radius, purity, theta, phi)


def bloch_vectors(vector: np.ndarray) -> list[tuple[float, float, float]]:
    """回傳每個量子位元的 (x, y, z)，順序是 q0, q1, …（Qiskit 的 little-endian）。"""
    from qiskit.quantum_info import Pauli

    from qcs.core.analysis.info import as_statevector

    vec = np.asarray(vector, dtype=complex)
    if vec.ndim != 1 or vec.size == 0 or vec.size & (vec.size - 1):
        raise ValueError(lmsg("core.analysis.bloch.01"))
    state = as_statevector(vec)
    axes = [Pauli(axis) for axis in "XYZ"]
    vectors = []
    for q in range(vec.size.bit_length() - 1):
        x, y, z = (float(state.expectation_value(axis, qargs=[q]).real) for axis in axes)
        vectors.append((x, y, z))
    return vectors
