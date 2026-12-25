"""CircuitModel → Qiskit QuantumCircuit。Qiskit 一律延遲 import。"""

from __future__ import annotations

import functools
from collections.abc import Collection
from typing import TYPE_CHECKING

from qcs.core.expr import evaluate, evaluate_symbolic, free_names, is_linear
from qcs.core.gates.custom import build_instruction, custom_name, is_custom
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel, Operation
from qcs.core.model.registers import DEFAULT_CNAME

if TYPE_CHECKING:
    from qiskit import QuantumCircuit


class StateUnavailable(ValueError):
    """電路含有中途測量、重置或條件，沒有「測量前的純態」。reason 是 measure／reset／condition。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def to_qiskit(
    model: CircuitModel,
    *,
    for_state: bool = False,
    basis: str = "Z",
    symbolic: bool = False,
    named_cregs: bool = False,
) -> QuantumCircuit:
    """CircuitModel → Qiskit 電路。

    沒有測量與條件的電路：不含古典位元，和以前完全一樣（模擬時再由 measured_circuit 加測量）。
    for_state=True：拿掉結尾的測量，給精確狀態向量與保真度用；有中途測量、重置或條件就丟
    StateUnavailable。basis="X"：在「結尾的測量」前面加 H（中途的測量維持 Z 基底）。
    symbolic=True：線性的具名參數算式保留成 Qiskit 的 Parameter（給 QASM 3 輸出 input 用）；
    其他算式照常算成數字。
    量子暫存器的名稱一律保留（不影響結果）；古典暫存器只有 named_cregs=True（QASM 匯出）才保留，
    因為多個古典暫存器會讓計數字串多出空格，模擬與程式碼用單一暫存器 c。
    """
    from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
    from qiskit.circuit import Parameter

    tail = model.terminal_measure_ids()
    if for_state:
        reason = model.state_blocker()
        if reason is not None:
            raise StateUnavailable(reason)
    classical = model.uses_classical and not for_state
    symbols = {name: Parameter(name) for name in model.variables} if symbolic else {}

    def values_of(op: Operation) -> list:
        if not symbolic:
            return model.param_values(op)
        return [
            evaluate_symbolic(text, symbols)
            if free_names(text, symbols) and is_linear(text, symbols)
            else evaluate(text, model.variables)
            for text in op.params
        ]

    qregs = [QuantumRegister(size, name) for name, size in model.effective_qregs()]
    if named_cregs and model.cregs:
        cregs = [ClassicalRegister(size, name) for name, size in model.effective_cregs()]
    else:
        cregs = [ClassicalRegister(model.num_clbits, DEFAULT_CNAME)] if classical else []
    qc = QuantumCircuit(*qregs, *cregs)
    for op in model.operations:
        spec = model.spec(op.gate)
        if spec is None:
            raise ValueError(lmsg("core.convert.to_qiskit.01", gate=op.gate))
        if for_state and op.id in tail:
            continue  # 結尾的測量不影響測量前的狀態
        if is_custom(op.gate):
            name = custom_name(op.gate)
            inst = build_instruction(name, model.definitions[name])
        else:
            inst = spec.instruction(values_of(op), num_qubits=len(op.qubits))
        qubits = list(op.qubits)
        if op.gate == "measure":
            if basis == "X" and op.id in tail:
                qc.h(qubits[0])
            qc.append(inst, qubits, [qc.clbits[op.clbits[0]]])
        elif op.condition is not None:
            bit, value = op.condition
            with qc.if_test((qc.clbits[bit], value)):
                qc.append(inst, qubits)
        else:
            qc.append(inst, qubits)
    return qc


def _needs_lowering(operation) -> bool:
    from qiskit.circuit import Barrier, ControlFlowOp

    if isinstance(operation, Barrier | ControlFlowOp) or operation.definition is None:
        return False
    # 自訂閘（複合閘是 Gate、矩陣閘是 UnitaryGate）不論幾個位元都拆開，雜訊才套得上去
    return operation.num_qubits >= 3 or type(operation).__name__ in ("Gate", "UnitaryGate")


# Aer 沒有內建、轉譯時會被拆開的雙位元閘。拆開後雜訊會套好幾次（CH：1 次 p2＋6 次 p1；
# iSWAP：2 次 p2），所以含雜訊時改成「帶標籤的矩陣閘」，Aer 依標籤只套一次 p2。
# 狀態向量法（預設的取樣後端）缺 CH、iSWAP；密度矩陣法（保真度）與 MPS 法另外還缺 CRX、CRY、CRZ。
# 清單不寫死，而是向 Aer 問它的模擬方法支援哪些閘（見 aer_unsupported_gates），
# 這樣外掛新增的閘（例如 DCX）也自動得到同樣的處理。


@functools.cache
def _aer_supported(method: str) -> frozenset[str]:
    from qiskit_aer import AerSimulator

    return frozenset(AerSimulator(method=method).target.operation_names)


def aer_unsupported_gates(method: str = "automatic") -> tuple[str, ...]:
    """會套雜訊的 1、2 位元閘（內建與外掛的）裡，Aer 的這個模擬方法沒有內建的。

    計數傳取樣後端的方法（SamplingBackend.aer_method），保真度傳 "density_matrix"。清單要和真正執行的
    方法一致：傳錯時，沒換掉的閘會被轉譯拆開，雜訊跟著多套幾次。
    """
    from qcs.core.noise.build import noisy_gate_names

    one, two = noisy_gate_names()
    supported = _aer_supported(method)
    return tuple(sorted({name for name in (*one, *two) if name not in supported}))


def _as_labelled_unitary(operation):
    from qiskit.circuit.library import UnitaryGate
    from qiskit.quantum_info import Operator

    return UnitaryGate(Operator(operation), label=operation.name)


def lower_for_noise(qc: QuantumCircuit, replace: Collection[str] | None = None) -> QuantumCircuit:
    """含雜訊模擬前的整理（條件閘裡面的也一樣處理）。

    1. 3 個位元以上的閘拆成 1、2 位元閘：雜訊模型只掛在 1、2 位元閘上，不拆的話 CCX 之類的閘
       會「默默沒有雜訊」。
    2. Aer 不支援的閘（replace；預設是狀態向量法的，其他方法傳 aer_unsupported_gates(方法)）
       換成同一個矩陣、標籤是原名的矩陣閘，每個閘只套一次 p2。
    隔板、測量、控制流程（條件）本身不拆。只有 Aer 支援的 1、2 位元閘的電路（例如作業的 Bell
    電路）原封不動。
    """
    from qiskit.circuit import ControlFlowOp

    if replace is None:
        replace = aer_unsupported_gates("automatic")
    while True:
        names = {inst.operation.name for inst in qc.data if _needs_lowering(inst.operation)}
        if not names:
            break
        qc = qc.decompose(gates_to_decompose=sorted(names))
    if any(
        isinstance(inst.operation, ControlFlowOp) or inst.operation.name in replace
        for inst in qc.data
    ):
        out = qc.copy_empty_like()
        for inst in qc.data:
            op = inst.operation
            if isinstance(op, ControlFlowOp):
                op = op.replace_blocks([lower_for_noise(block, replace) for block in op.blocks])
            elif op.name in replace:
                op = _as_labelled_unitary(op)
            out.append(op, inst.qubits, inst.clbits)
        qc = out
    return qc


def measured_circuit(qc: QuantumCircuit, basis: str) -> QuantumCircuit:
    """加上測量。X 基底：測量前對每個位元加一個 H 閘（這些 H 也會套用雜訊）。"""
    if basis not in ("Z", "X"):
        raise ValueError(lmsg("core.convert.to_qiskit.02", basis=basis))
    out = qc.copy()
    if basis == "X":
        out.h(range(out.num_qubits))
    out.measure_all()
    return out
