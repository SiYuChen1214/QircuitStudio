"""閘的矩陣文字（給閘清單的提示用）。Qiskit 在函式裡才匯入，不拖慢啟動。"""

from __future__ import annotations

from functools import cache

from qcs.core.expr import evaluate
from qcs.core.gates.registry import GateSpec

MAX_QUBITS_SHOWN = 2  # 3 位元以上是 8×8，放進提示太擠


def _entry(z: complex) -> str:
    """把矩陣的一個元素寫成短字串：0、1、-1、i、0.71、0.71i、0.5+0.5i。"""
    re, im = round(z.real, 3) + 0.0, round(z.imag, 3) + 0.0
    if re == 0 and im == 0:
        return "0"

    def part(x: float) -> str:
        return f"{x:.2f}".rstrip("0").rstrip(".")

    if im == 0:
        return part(re)
    imag = {1.0: "i", -1.0: "-i"}.get(im, part(im) + "i")
    if re == 0:
        return imag
    return f"{part(re)}{'+' if im > 0 else ''}{imag}"


def format_matrix(matrix) -> str:
    rows = [[_entry(complex(v)) for v in row] for row in matrix]
    width = max(len(cell) for row in rows for cell in row)
    return "\n".join("  ".join(cell.rjust(width) for cell in row) for row in rows)


@cache
def gate_matrix_text(spec: GateSpec) -> str | None:
    """內建閘（預設參數）的矩陣；不適用（可變位元數、3 位元以上、非內建）回傳 None。"""
    if spec.variable or spec.num_qubits > MAX_QUBITS_SHOWN or not spec.qiskit_class:
        return None
    import qiskit.circuit.library as library

    cls = getattr(library, spec.qiskit_class, None)
    if cls is None:
        return None
    try:
        params = [evaluate(p) for p in spec.default_params]
        return format_matrix(cls(*params).to_matrix())
    except Exception:
        return None
