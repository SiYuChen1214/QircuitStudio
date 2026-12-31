"""Qiskit 輸出文字及 LaTeX 原始碼時需要標準串流，pythonw 及無主控台的 exe 可能沒有。"""

from __future__ import annotations

import io
import sys
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from threading import RLock
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from qiskit import QuantumCircuit

_DRAW_LOCK = RLock()


def draw_source(
    circuit: QuantumCircuit, output: Literal["text", "latex_source"], **options: Any
) -> str:
    """只在繪圖期間補上缺少的串流。條件區塊會在 LaTeX 繪圖內再呼叫文字繪圖。"""
    # sys 的串流由整個行程共用。兩個繪圖入口不能在對方尚未完成時就還原。
    with _DRAW_LOCK, ExitStack() as stack:
        for stream, redirect in ((sys.stdout, redirect_stdout), (sys.stderr, redirect_stderr)):
            if stream is None:
                buffer = stack.enter_context(io.TextIOWrapper(io.BytesIO(), encoding="utf-8"))
                stack.enter_context(redirect(buffer))
        return str(circuit.draw(output, **options))
