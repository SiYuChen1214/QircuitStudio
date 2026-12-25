"""電路的欄位排版（靠左對齊）。畫布與匯出都用這份結果。"""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from qcs.core.model.circuit import Operation


def span(op: Operation) -> range:
    """閘在畫面上佔據的位元範圍（雙位元閘中間跨過的線也算，因為連接線會畫過去）。"""
    return range(min(op.qubits), max(op.qubits) + 1)


def _place(operations: Sequence[Operation]) -> Iterator[tuple[int, int]]:
    """依序放每個閘，交出（盡量靠左會放在哪一欄, 實際放在哪一欄）。"""
    next_free: dict[int, int] = {}
    next_free_c: dict[int, int] = {}
    for op in operations:
        reads = [*op.clbits, *([op.condition[0]] if op.condition is not None else [])]
        leftmost = max(
            (*(next_free.get(q, 0) for q in span(op)), *(next_free_c.get(c, 0) for c in reads)),
            default=0,
        )
        col = max(op.column, leftmost)
        yield leftmost, col
        for q in span(op):
            next_free[q] = col + 1
        for c in reads:
            next_free_c[c] = col + 1


def compute_columns(operations: Sequence[Operation]) -> list[int]:
    """每個閘所在的欄（從 0 開始）。順序在前的閘先放，盡量靠左。

    古典位元也算相依：條件閘一定排在寫入那個位元的測量右邊，才不會看起來「先於測量執行」。
    閘若有 column（使用者刻意留的空欄），就不會放在那一欄的左邊。
    """
    return [col for _leftmost, col in _place(operations)]


def needed_columns(operations: Sequence[Operation]) -> list[int]:
    """每個閘真正要記住的 column：本來就會排到那一欄（或更右邊）的不必記，填 0。"""
    return [
        op.column if op.column > leftmost else 0
        for op, (leftmost, _col) in zip(operations, _place(operations), strict=True)
    ]


def insertion_index(
    operations: Sequence[Operation], target_column: int, qubits: Sequence[int]
) -> int:
    """把新閘放在「第 target_column 欄、這些位元上」時，應該插入 operations 的哪個位置。

    規則：插在第一個「欄位 ≥ target_column 且和新閘佔用同一條線」的閘前面；找不到就接在最後。
    """
    cols = compute_columns(operations)
    lo, hi = min(qubits), max(qubits)
    for i, (op, col) in enumerate(zip(operations, cols, strict=True)):
        if col >= target_column and not (max(op.qubits) < lo or min(op.qubits) > hi):
            return i
    return len(operations)
