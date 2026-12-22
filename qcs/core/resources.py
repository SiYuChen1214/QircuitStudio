"""記憶體估算與警告。狀態向量要 16·2ⁿ bytes，密度矩陣要 16·4ⁿ bytes（複數 = 16 bytes）；
矩陣乘積態是 n 個 2×χ×χ 的張量，要 16·2nχ² bytes（χ 是鍵維度上限）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from qcs.core.sim.backends import DEFAULT_MPS_MAX_BOND_DIMENSION

BYTES_PER_AMPLITUDE = 16
OVERHEAD_FACTOR = 2.0  # Aer 計算時還需要暫存空間，保守抓兩倍
Level = Literal["ok", "warn", "block"]


def estimate_bytes(num_qubits: int, method: str = "statevector") -> int:
    if method in ("density_matrix", "unitary"):
        base = BYTES_PER_AMPLITUDE * 4**num_qubits
    elif method == "matrix_product_state":
        base = BYTES_PER_AMPLITUDE * 2 * num_qubits * DEFAULT_MPS_MAX_BOND_DIMENSION**2
    else:
        base = BYTES_PER_AMPLITUDE * 2**num_qubits
    return int(base * OVERHEAD_FACTOR)


@dataclass(frozen=True)
class MemoryVerdict:
    level: Level
    needed: int
    available: int


def check_memory(
    num_qubits: int, method: str, available_bytes: int, *, warn_fraction: float = 0.4
) -> MemoryVerdict:
    """需要量超過可用記憶體 → block；超過 warn_fraction → warn。"""
    needed = estimate_bytes(num_qubits, method)
    if needed > available_bytes:
        level: Level = "block"
    elif needed > available_bytes * warn_fraction:
        level = "warn"
    else:
        level = "ok"
    return MemoryVerdict(level, needed, available_bytes)


def available_memory() -> int:
    import psutil

    return int(psutil.virtual_memory().available)


def format_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"
