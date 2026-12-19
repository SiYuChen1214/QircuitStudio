"""閘清單、畫布與閘屬性的矩陣顯示。Qiskit 在函式裡才匯入，不拖慢啟動。"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, Any

from qcs.core import bitorder
from qcs.core.expr import evaluate
from qcs.core.gates.custom import custom_name, is_custom, matrix_from_definition
from qcs.core.gates.registry import GateSpec

if TYPE_CHECKING:
    from qcs.core.model.circuit import CircuitModel, Operation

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


def has_small_matrix(spec: GateSpec) -> bool:
    return (
        not spec.variable
        and spec.category != "measure"
        and spec.num_qubits <= MAX_QUBITS_SHOWN
        and bool(spec.qiskit_class)
    )


def can_show_matrix(model: CircuitModel, op: Operation) -> bool:
    if is_custom(op.gate):
        # 自訂閘沒有 Qiskit 類別。複合閘不在滑鼠事件裡展開計算。
        definition = model.definitions[custom_name(op.gate)]
        return definition["kind"] == "matrix" and len(op.qubits) <= MAX_QUBITS_SHOWN
    spec = model.spec(op.gate)
    return spec is not None and has_small_matrix(spec)


def operation_matrix(model: CircuitModel, op: Operation) -> Any | None:
    """依畫布上實際的參數與顯示順序取小矩陣，不更動內部 Qiskit 順序。"""
    if not can_show_matrix(model, op):
        return None
    if is_custom(op.gate):
        return bitorder.matrix(matrix_from_definition(model.definitions[custom_name(op.gate)]))
    try:
        values = model.param_values(op) if op.params else None
    except ValueError:  # 具名參數尚未定義或算式無效
        return None
    return bitorder.matrix(model.spec(op.gate).matrix(values))


@cache
def gate_matrix_text(spec: GateSpec) -> str | None:
    """內建閘（預設參數）的矩陣；不適用（可變位元數、3 位元以上、非內建）回傳 None。"""
    if not has_small_matrix(spec):
        return None
    try:
        params = [evaluate(p) for p in spec.default_params]
        return format_matrix(bitorder.matrix(spec.matrix(params)))
    except Exception:
        return None
