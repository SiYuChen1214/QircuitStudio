"""介面上的位元順序：**q0 在最左邊**（位元字串、ket、Pauli 字串都寫成 q0 q1 … q(n−1)）。

為什麼分兩層：Qiskit、Aer、IBM 真機回傳的計數、狀態向量的索引、存檔與外掛 API 一律是 Qiskit 的
little-endian（最右邊是 q0）。全部改掉會和 Qiskit 原生結果對不上，舊的存檔與 IBM 工作也要搬家。
所以**內部一律維持 Qiskit 慣例**，只在「顯示給使用者看」與「使用者輸入」的地方經過這個模組轉換：

- 計數、機率的位元字串：`to_display(key)`／`from_display(text)`（就是左右反過來）。
- 狀態向量的索引 i → 介面上的字串：`label(i, n)`；介面上的字串 → 索引：`index_of(text)`。
- 向量、矩陣要依介面順序排列（|00⟩、|01⟩、|10⟩、|11⟩，第一個字是 q0）：`vector()`、`matrix()`。
- Pauli 字串：`pauli_to_display()`／`pauli_from_display()`（同樣是反過來）。

在介面順序下，基底態 |q0 q1 … q(n−1)⟩ 的二進位數，q0 是最高位，和教科書的寫法一致。
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from typing import Any

import numpy as np


def to_display(key: str) -> str:
    """Qiskit 的位元字串（最右邊是 q0，可能含暫存器之間的空格）→ 介面上的字串（最左邊是 q0）。"""
    return key.replace(" ", "")[::-1]


def from_display(text: str) -> str:
    """介面上的位元字串（最左邊是 q0）→ Qiskit 的位元字串（最右邊是 q0）。"""
    return text[::-1]


def display_counts(counts: Mapping[str, Any]) -> dict[str, Any]:
    """計數或機率的鍵換成介面順序（同一結果的不同寫法會合併）。"""
    out: dict[str, Any] = {}
    for key, value in counts.items():
        k = to_display(key)
        out[k] = out[k] + value if k in out else value
    return out


def label(index: int, n: int) -> str:
    """狀態向量的索引（Qiskit：q0 是最低位）→ 介面上的位元字串（最左邊是 q0）。"""
    if n <= 0:
        return ""
    return format(int(index), f"0{n}b")[::-1]


def index_of(text: str) -> int:
    """介面上的位元字串（最左邊是 q0）→ 狀態向量的索引（Qiskit 慣例）。"""
    return int(text[::-1], 2) if text else 0


@cache
def _order(n: int) -> np.ndarray:
    # 顯示順序每多一個高位，後半段就是前半段加上對應的 Qiskit 位元。
    # 逐段填入，不必為 22 位元的算式預覽反覆掃過 419 萬個索引。
    out = np.empty(1 << n, dtype=np.intp)
    out[0] = 0
    for bit in range(n):
        half = 1 << bit
        np.add(out[:half], 1 << (n - 1 - bit), out=out[half : 2 * half])
    out.setflags(write=False)
    return out


def order(n: int) -> np.ndarray:
    """介面順序的第 j 個基底態，在 Qiskit 狀態向量裡的索引（把 n 個位元左右反過來；自己是自己的反函數）。"""
    return _order(int(n))


def num_qubits_of_length(length: int) -> int:
    n = int(round(np.log2(length))) if length else 0
    if 2**n != length:
        raise ValueError(f"length {length} is not a power of 2")
    return n


def vector(vec: Any) -> np.ndarray:
    """狀態向量（或機率陣列）依介面順序重排：第 j 個元素是 `label` 為 format(j, "0nb") 的基底態。"""
    data = np.asarray(getattr(vec, "data", vec))
    n = num_qubits_of_length(data.shape[0])
    return data[order(n)]


def matrix(mat: Any) -> np.ndarray:
    """矩陣（么正、密度矩陣）的列與行依介面順序重排。自己是自己的反函數。"""
    data = np.asarray(getattr(mat, "data", mat))
    n = num_qubits_of_length(data.shape[0])
    o = order(n)
    return data[np.ix_(o, o)]


def pauli_to_display(label_: str) -> str:
    """Qiskit 的 Pauli 字串（最右邊是 q0）→ 介面上的字串（最左邊是 q0）。"""
    return label_[::-1]


def pauli_from_display(text: str) -> str:
    """介面上的 Pauli 字串（最左邊是 q0）→ Qiskit 的 Pauli 字串（最右邊是 q0）。"""
    return text[::-1]
