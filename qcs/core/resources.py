"""記憶體估算與警告。狀態向量要 16·2ⁿ bytes，密度矩陣要 16·4ⁿ bytes（複數 = 16 bytes）。
MPS 不看 2ⁿ，看鍵維度上限 χ：每個位元的張量最多 2·χ² 個複數。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

BYTES_PER_AMPLITUDE = 16
OVERHEAD_FACTOR = 2.0  # Aer 計算時還需要暫存空間，保守抓兩倍
Level = Literal["ok", "warn", "block"]


def estimate_bytes(
    num_qubits: int, method: str = "statevector", *, bond_dimension: int | None = None
) -> int:
    """bond_dimension：MPS 的鍵維度上限。None＝沒有上限，照狀態向量估。"""
    if method in ("density_matrix", "unitary"):
        base = BYTES_PER_AMPLITUDE * 4**num_qubits
    else:
        base = BYTES_PER_AMPLITUDE * 2**num_qubits
    if method == "matrix_product_state" and bond_dimension is not None:
        # Aer 每個執行緒各用一份 MPS：含雜訊時各跑一條軌跡，沒有雜訊時各自取樣。同時進行的
        # 截斷檢查另外用一份
        copies = (os.cpu_count() or 1) + 1
        tensors = BYTES_PER_AMPLITUDE * 2 * bond_dimension**2 * num_qubits
        # 上限很大時，最壞情況會超過狀態向量，但糾纏很少強到用滿，所以最多估到和狀態向量一樣
        base = min(base, tensors * copies)
    return int(base * OVERHEAD_FACTOR)


@dataclass(frozen=True)
class MemoryVerdict:
    level: Level
    needed: int
    available: int


def check_memory(
    num_qubits: int,
    method: str,
    available_bytes: int,
    *,
    bond_dimension: int | None = None,
    warn_fraction: float = 0.4,
) -> MemoryVerdict:
    """需要量超過可用記憶體 → block；超過 warn_fraction → warn。"""
    needed = estimate_bytes(num_qubits, method, bond_dimension=bond_dimension)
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
