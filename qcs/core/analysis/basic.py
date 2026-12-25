"""由計數算出的基本量。計數字串依 Qiskit 慣例：最右邊是 q0（little-endian）。"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from qcs.core.messages import lmsg


def _clean(key: str) -> str:
    return key.replace(" ", "")


def merge_counts(counts: Mapping[str, int]) -> dict[str, int]:
    """同一結果可能混用含暫存器空格與不含空格的表示法，合併時保留所有取樣。"""
    merged: dict[str, int] = {}
    for key, count in counts.items():
        outcome = _clean(key)
        merged[outcome] = merged.get(outcome, 0) + count
    return merged


def probabilities(counts: Mapping[str, int]) -> dict[str, float]:
    total = sum(counts.values())
    if total == 0:
        return {}
    return {k: v / total for k, v in merge_counts(counts).items()}


def parity_expectation(counts: Mapping[str, int]) -> float:
    """所有位元乘積的期望值 ⟨σ⊗…⊗σ⟩ = Σ (-1)^(1 的個數) · P。

    兩個位元時就是作業的 ⟨AB⟩ = P(00)+P(11)−P(01)−P(10)。
    Z 基底的計數給 ⟨Z⊗n⟩；X 基底（測量前加了 H）的計數給 ⟨X⊗n⟩。
    """
    total = sum(counts.values())
    if total == 0:
        raise ValueError(lmsg("core.analysis.basic.01"))
    acc = 0
    for key, value in counts.items():
        acc += (-1 if _clean(key).count("1") % 2 else 1) * value
    return acc / total


def odd_parity_probability(counts: Mapping[str, int]) -> float:
    """「1 的個數是奇數」的機率。Bell 態的 Z 基底就是 P(01)+P(10)。"""
    return (1 - parity_expectation(counts)) / 2


def total_variation_distance(a: Mapping[str, int], b: Mapping[str, int]) -> float:
    """兩個測量分布的差異：逐項機率差的絕對值總和的一半（總變差距離）。

    0＝完全一樣，1＝完全不重疊。不預設「哪個結果才是對的」，所以疊加態（Bell、GHZ）、
    任何電路都適用；用理想分布當基準，量的是雜訊讓分布偏離了多少。"""
    pa, pb = probabilities(a), probabilities(b)
    return 0.5 * sum(abs(pa.get(k, 0.0) - pb.get(k, 0.0)) for k in set(pa) | set(pb))


def analytic_parity(state: np.ndarray, basis: str) -> float:
    """理想純態的 ⟨Z⊗n⟩ 或 ⟨X⊗n⟩ 的解析值（不靠取樣，沒有統計誤差）。

    Z：Σ (-1)^(1 的個數) |ψᵢ|²。
    X：X⊗n 把每個位元翻面，也就是基底 i ↔ N−1−i，所以 ⟨X⊗n⟩ = Σ ψᵢ* ψ_{N−1−i}（實數）。
    """
    amp = np.asarray(state, dtype=complex).reshape(-1)
    if basis == "Z":
        # 一次收掉一個位元：是 0 的機率減掉是 1 的。逐個數 1 的個數在 22 個位元時要一秒多
        remaining = np.abs(amp) ** 2
        while remaining.size > 1:
            remaining = remaining[0::2] - remaining[1::2]
        return float(remaining[0])
    if basis == "X":
        return float(np.real(np.vdot(amp, amp[::-1])))
    raise ValueError(basis)
