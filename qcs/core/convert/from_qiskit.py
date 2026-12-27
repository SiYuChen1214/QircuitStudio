"""Qiskit QuantumCircuit → CircuitModel（QASM 匯入、程式碼面板的 QASM 編輯都靠它）。

原則：認得的閘一對一轉成本程式的閘；認不得的**不默默丟掉**，直接說明哪些指令不支援。
測量、重置、隔板與「單一古典位元」的條件（if）都有對應的元件；QASM 的 input 參數變成具名參數。
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from typing import TYPE_CHECKING

from qcs.core.expr import ExprError, evaluate, validate_variable_name
from qcs.core.gates import GATES
from qcs.core.messages import lmsg
from qcs.core.model.circuit import MAX_QUBITS, CircuitModel

if TYPE_CHECKING:
    from qiskit import QuantumCircuit

MAX_DENOMINATOR = 64  # 角度寫成 π 的分數時，分母最大到多少
IMPORTED_VARIABLE_DEFAULT = 0.0  # QASM 的 input 參數沒有數值，匯入時先設這個值
MAX_COMPARED_QUBITS = 6  # 檔案自己定義的閘最多比對到幾個位元（64×64 的矩陣，幾毫秒）


class ImportFailure(ValueError):
    """匯入失敗。訊息是給使用者看的白話文。"""


@dataclass
class ImportResult:
    model: CircuitModel
    warnings: list[str] = field(default_factory=list)


def angle_to_expression(value: float) -> str:
    """把弧度數值寫成好讀的算式：0.785398… → `pi/4`、1.5 → `1.5`。

    只有「幾乎剛好是 π 的簡單分數」才寫成 π，其他一律保留完整的浮點數（不損失精度）。
    """
    if value == 0:
        return "0"
    ratio = Fraction(value / math.pi).limit_denominator(MAX_DENOMINATOR)
    if ratio != 0 and math.isclose(float(ratio) * math.pi, value, rel_tol=0, abs_tol=1e-12):
        num, den = ratio.numerator, ratio.denominator
        sign = "-" if num < 0 else ""
        num = abs(num)
        top = "pi" if num == 1 else f"{num}*pi"
        return f"{sign}{top}" if den == 1 else f"{sign}{top}/{den}"
    return repr(float(value))


def _registry_by_qiskit_name() -> dict[str, str]:
    """Qiskit 指令名稱 → 本程式的閘代號（位元數固定的閘）。"""
    table: dict[str, str] = {}
    for spec in GATES:
        if spec.variable or spec.category == "measure":
            continue  # 隔板、測量、重置、多控制 X 另外處理
        table.setdefault(spec.instruction().name, spec.id)
    table["mcx"] = "c3x"  # C3XGate 的名稱是 mcx（其他位元數的 mcx 在 _convert 裡處理）
    return table


def _convert(
    name: str, params: list[str], table: dict[str, str], n_qubits: int
) -> tuple[str, list[str]] | None:
    """舊式與別名的閘改寫成本程式有的閘；不認得就回傳 None。params 是算式文字。"""
    # 本程式匯出大小不同的多控制 X 時，名稱帶位元數（見 io/qasm.py），例如 mcx_5
    if name in ("mcx", "mcx_gray", f"mcx_{n_qubits}") and n_qubits >= 3:
        return ("c3x" if n_qubits == 4 else "mcx"), params
    if name in table:
        return table[name], params
    if name == "u1":
        return "p", params
    if name == "u2":
        return "u", ["pi/2", *params]
    if name == "u3":
        return "u", params
    if name == "cu1":
        return "cp", params
    return None


def _param_text(param: object, found: dict[str, None], names: Mapping[str, str]) -> str:
    """Qiskit 的參數值 → 算式文字。含未綁定的 Parameter 時，名稱記到 found（保持出現順序）。

    names：檔案裡的名稱 → 電路裡的名稱（見 io/qasm.py 的 renamed_parameters、renamed_registers）。"""
    from qiskit.circuit import ParameterExpression

    if isinstance(param, ParameterExpression) and param.parameters:
        for p in param.parameters:
            name = names.get(p.name, p.name)
            validate_variable_name(name)  # 不合法的名稱丟 ExprError
            found.setdefault(name, None)
        return re.sub(r"(?<![\w.])[^\W\d]\w*", lambda m: names.get(m[0], m[0]), str(param))
    return angle_to_expression(float(param))


def _redefined(
    operation: object, gate: str, exprs: list[str], n_qubits: int, names: Mapping[str, str]
) -> bool:
    """這個閘是檔案自己定義的，而且內容和同名的內建閘不同。

    QASM 可以用 gate 定義任何名稱。只看名稱就換成內建的閘，物理會默默變掉，所以要比對矩陣
    （只差一個整體相位沒關係）。具名參數代入幾個不特別的數字來比。"""
    from qiskit.quantum_info import Operator

    if (operation.base_class.__module__ or "").startswith("qiskit.circuit.library"):
        return False  # 標準閘，不是檔案定義的
    definition = operation.definition
    if definition is None or n_qubits > MAX_COMPARED_QUBITS:
        return False
    values = {p: 0.37 + 0.61 * k for k, p in enumerate(definition.parameters)}
    try:
        written = Operator(definition.assign_parameters(values))
    except Exception:  # 定義裡有 opaque 之類沒有內容的閘：無法確認是同一個
        return True
    env = {names.get(p.name, p.name): value for p, value in values.items()}
    builtin = GATES.get(gate).instruction([evaluate(t, env) for t in exprs], num_qubits=n_qubits)
    return not written.equiv(Operator(builtin))


def _condition_of(op: object, qc: QuantumCircuit) -> tuple[int, int]:
    """IfElseOp 的條件 → (古典位元, 值)。只支援單一古典位元（或 1 位元的暫存器）。"""
    from qiskit.circuit import Clbit

    cond = op.condition
    if not isinstance(cond, tuple) or len(cond) != 2:
        raise ImportFailure(lmsg("core.convert.from_qiskit.01"))
    target, value = cond
    if isinstance(target, Clbit):
        bit = qc.find_bit(target).index
    elif hasattr(target, "__len__") and len(target) == 1:
        bit = qc.find_bit(target[0]).index
    else:
        raise ImportFailure(lmsg("core.convert.from_qiskit.02"))
    if int(value) not in (0, 1):
        raise ImportFailure(lmsg("core.convert.from_qiskit.03"))
    return bit, int(value)


def _has_global_phase(qc: QuantumCircuit) -> bool:
    """電路有沒有全域相位。含有還沒給值的參數也算有。

    不能只看相位帶不帶參數：宣告了卻沒用到的 input，Qiskit 會以 theta - theta 記在這裡，相位其實是 0。"""
    try:
        return abs(float(qc.global_phase)) > 1e-12
    except TypeError:  # 參數沒有值，換不成數字
        return True


def from_qiskit(qc: QuantumCircuit, names: Mapping[str, str] | None = None) -> ImportResult:
    """names：參數和暫存器在 qc 裡的名稱 → 模型裡的名稱，沒列出的維持原樣。"""
    from qiskit.circuit import ControlFlowOp, IfElseOp

    names = names or {}
    if qc.num_qubits < 1:
        raise ImportFailure(lmsg("core.convert.from_qiskit.04"))
    if qc.num_qubits > MAX_QUBITS:
        raise ImportFailure(lmsg("app.edits.01", MAX_QUBITS=MAX_QUBITS))
    table = _registry_by_qiskit_name()
    model = CircuitModel(num_qubits=qc.num_qubits)
    model.qregs = [(names.get(r.name, r.name), r.size) for r in qc.qregs]  # 暫存器的名稱與分組
    model.cregs = [(names.get(r.name, r.name), r.size) for r in qc.cregs]
    warnings: list[str] = []
    unsupported: dict[str, int] = {}
    new_names: dict[str, None] = {}
    redefined: dict[tuple, bool] = {}  # （名稱, 參數, 位元數）→ 比對結果；同一種閘只比一次
    has_phase = _has_global_phase(qc)

    def reject(name: str) -> None:
        unsupported[name] = unsupported.get(name, 0) + 1

    def add_gate(
        operation: object, qubits: tuple[int, ...], condition: tuple[int, int] | None
    ) -> None:
        name = operation.name
        try:
            exprs = [_param_text(p, new_names, names) for p in operation.params]
        except ExprError as exc:
            raise ImportFailure(lmsg("core.convert.from_qiskit.05", exc=exc)) from exc
        except (TypeError, ValueError):
            reject(name)
            return
        found = _convert(name, exprs, table, len(qubits))
        if found is None:
            reject(name)
            return
        gate, exprs = found
        spec = GATES.get(gate)
        if spec is None or len(exprs) != spec.num_params or not spec.is_valid_arity(len(qubits)):
            reject(name)
            return
        key = (name, tuple(exprs), len(qubits))
        if key not in redefined:
            redefined[key] = _redefined(operation, gate, exprs, len(qubits), names)
        if redefined[key]:
            raise ImportFailure(lmsg("core.convert.from_qiskit.12", name=name))
        model.variables.update({n: IMPORTED_VARIABLE_DEFAULT for n in new_names})
        model.operations.append(
            model.new_operation(gate, qubits, tuple(exprs), condition=condition)
        )

    for inst in qc.data:
        op = inst.operation
        name = op.name
        qubits = tuple(qc.find_bit(q).index for q in inst.qubits)
        if name == "barrier":
            if qubits:
                model.operations.append(model.new_operation("barrier", qubits))
        elif name == "measure":
            clbit = qc.find_bit(inst.clbits[0]).index
            model.operations.append(model.new_operation("measure", qubits, clbits=(clbit,)))
        elif name == "reset":
            model.operations.append(model.new_operation("reset", qubits))
        elif isinstance(op, IfElseOp):
            condition = _condition_of(op, qc)
            body = op.blocks[0]
            if len(op.blocks) != 1 or len(body.data) != 1 or body.data[0].clbits:
                raise ImportFailure(lmsg("core.convert.from_qiskit.06"))
            inner = body.data[0]
            inner_qubits = tuple(qubits[body.find_bit(q).index] for q in inner.qubits)
            if inner.operation.name in ("barrier", "measure") or isinstance(
                inner.operation, ControlFlowOp
            ):
                raise ImportFailure(lmsg("core.convert.from_qiskit.07"))
            # if 裡的 gphase 記在區塊自己的電路上，不在 qc.global_phase
            has_phase = has_phase or _has_global_phase(body)
            if inner.operation.name == "reset":
                model.operations.append(
                    model.new_operation("reset", inner_qubits, condition=condition)
                )
            else:
                add_gate(inner.operation, inner_qubits, condition)
        else:
            add_gate(op, qubits, None)

    if unsupported:
        listed = lmsg("app.style.themes.05").join(
            lmsg("core.convert.from_qiskit.08", n=n, c=c) for n, c in sorted(unsupported.items())
        )
        raise ImportFailure(lmsg("core.convert.from_qiskit.09", listed=listed))
    if new_names:
        listed = lmsg("app.style.themes.05").join(new_names)
        warnings.append(
            lmsg(
                "core.convert.from_qiskit.10",
                listed=listed,
                IMPORTED_VARIABLE_DEFAULT=IMPORTED_VARIABLE_DEFAULT,
            )
        )
    if has_phase:
        warnings.append(lmsg("core.convert.from_qiskit.11"))
    return ImportResult(model, warnings)
