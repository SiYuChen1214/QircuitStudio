"""電路模型：電路的唯一真實來源。

畫布、程式碼、QASM、結果都由它衍生。閘的欄位由順序算出來（靠左對齊，見 layout.py），
只有使用者刻意留空欄時，閘才多記一個「最小欄位」column，這樣插入、刪除、Undo 都簡單。
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

from qcs.core.expr import evaluate, for_old_versions, free_names, validate_variable_name
from qcs.core.gates import GATES, GateSpec
from qcs.core.gates.custom import custom_name, custom_spec, is_custom
from qcs.core.messages import lmsg
from qcs.core.model import registers as regs

MAX_QUBITS = 30  # 超過這個數字，狀態向量就要好幾 GB，介面層另外做記憶體警告
MAX_CLBITS = 64  # 古典位元編號的上限（匯入的 QASM 可能比量子位元多）


@dataclass(frozen=True)
class Operation:
    id: int  # 穩定的識別碼，選取、Undo 都靠它，不會因為刪除前面的閘而改變
    gate: str  # GateSpec.id
    qubits: tuple[int, ...]  # 作用的量子位元；多位元閘依序是（控制…, 目標…）
    params: tuple[str, ...] = ()  # 參數的算式文字，例如 "pi/2"、"theta*2"
    clbits: tuple[int, ...] = ()  # 測量寫入的古典位元編號（只有 measure 用）
    condition: tuple[int, int] | None = None  # (古典位元, 值)：該位元等於值才執行這個閘
    column: int = 0  # 最小欄位：排版時不會放在這一欄的左邊（0＝純靠左；使用者刻意留空欄時才 >0）

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"id": self.id, "gate": self.gate, "qubits": list(self.qubits)}
        # 沒有的欄位就不寫，舊的快照與存檔因此仍然有效
        if self.params:
            data["params"] = list(self.params)
        if self.clbits:
            data["clbits"] = list(self.clbits)
        if self.condition is not None:
            data["if"] = list(self.condition)
        if self.column > 0:
            data["col"] = self.column
        return data

    @staticmethod
    def from_dict(data: dict[str, Any]) -> Operation:
        condition = None
        if "if" in data:
            pair = data["if"]
            if (
                not isinstance(pair, (list, tuple))
                or len(pair) != 2
                or not all(type(item) is int for item in pair)
            ):
                raise ValueError("if: [clbit, 0|1]")
            condition = (pair[0], pair[1])
        return Operation(
            int(data["id"]),
            str(data["gate"]),
            tuple(int(q) for q in data["qubits"]),
            tuple(str(p) for p in data.get("params", ())),
            tuple(int(c) for c in data.get("clbits", ())),
            condition,
            max(0, int(data.get("col", 0))),
        )


@dataclass
class CircuitModel:
    num_qubits: int = 2
    operations: list[Operation] = field(default_factory=list)
    next_id: int = 1
    variables: dict[str, float] = field(default_factory=dict)  # 具名參數（θ 等）與目前的值
    # 自訂閘的定義（名稱 → 定義 dict，見 core/gates/custom.py）；隨專案存檔
    definitions: dict[str, dict[str, Any]] = field(default_factory=dict)
    # 暫存器（名稱, 大小）；空的＝預設（量子 q、古典 c 各一組），見 registers.py
    qregs: list[tuple[str, int]] = field(default_factory=list)
    cregs: list[tuple[str, int]] = field(default_factory=list)

    # ── 暫存器 ─────────────────────────────────────────
    def effective_qregs(self) -> list[tuple[str, int]]:
        return regs.effective(self.qregs, self.num_qubits, regs.DEFAULT_QNAME)

    def effective_cregs(self) -> list[tuple[str, int]]:
        declared = sum(size for _, size in self.cregs)
        return regs.effective(self.cregs, max(self.num_clbits, declared), regs.DEFAULT_CNAME)

    def qubit_label(self, q: int) -> str:
        name, i = regs.locate(self.effective_qregs(), q)
        return f"{name}[{i}]"

    def clbit_label(self, c: int) -> str:
        """預設（沒有自訂古典暫存器）寫成 c0、c1；有的話寫成 名稱[編號]。"""
        if regs.is_default(self.cregs, regs.DEFAULT_CNAME):
            return f"c{c}"
        try:
            name, i = regs.locate(self.effective_cregs(), c)
        except IndexError:
            return f"c{c}"
        return f"{name}[{i}]"

    def register_names(self) -> set[str]:
        return {n for n, _ in self.effective_qregs()} | {n for n, _ in self.effective_cregs()}

    # ── 驗證與查詢 ─────────────────────────────────────
    def spec(self, gate: str) -> GateSpec | None:
        """閘的規格：內建／外掛的閘查註冊表，自訂閘（custom:名稱）查這份電路的定義。"""
        found = GATES.get(gate)
        if found is not None:
            return found
        if is_custom(gate):
            definition = self.definitions.get(custom_name(gate))
            if definition is not None:
                return custom_spec(custom_name(gate), definition)
        return None

    def validate_operation(
        self,
        gate: str,
        qubits: tuple[int, ...],
        params: tuple[str, ...] | None = None,
        *,
        clbits: tuple[int, ...] = (),
        condition: tuple[int, int] | None = None,
    ) -> None:
        spec = self.spec(gate)
        if spec is None:
            raise ValueError(lmsg("core.convert.to_qiskit.01", gate=gate))
        if not spec.is_valid_arity(len(qubits)):
            if spec.variable:
                raise ValueError(
                    lmsg("core.model.circuit.01", label=spec.label, num_qubits=spec.num_qubits)
                )
            raise ValueError(
                lmsg("core.model.circuit.02", label=spec.label, num_qubits=spec.num_qubits)
            )
        if len(set(qubits)) != len(qubits):
            raise ValueError(lmsg("core.model.circuit.03"))
        if any(not 0 <= q < self.num_qubits for q in qubits):
            raise ValueError(lmsg("core.inspector.metrics.02"))
        if gate == "measure":
            if len(clbits) != 1:
                raise ValueError(lmsg("core.model.circuit.04"))
        elif clbits:
            raise ValueError(lmsg("core.model.circuit.05", label=spec.label))
        if any(not 0 <= c < MAX_CLBITS for c in clbits):
            raise ValueError(lmsg("core.model.circuit.06"))
        if condition is not None:
            if not spec.conditionable:
                raise ValueError(lmsg("core.model.circuit.07", label=spec.label))
            bit, value = condition
            if not 0 <= bit < MAX_CLBITS:
                raise ValueError(lmsg("core.model.circuit.08"))
            if value not in (0, 1):
                raise ValueError(lmsg("core.model.circuit.09"))
        if params is not None:
            self.validate_params(gate, params)

    def validate_params(self, gate: str, params: tuple[str, ...]) -> None:
        """參數個數要對，而且每個算式都算得出來（用到的具名參數都已定義）。"""
        spec = self.spec(gate)
        if spec is None:
            raise ValueError(lmsg("core.convert.to_qiskit.01", gate=gate))
        if len(params) != spec.num_params:
            raise ValueError(
                lmsg("core.gates.registry.01", label=spec.label, num_params=spec.num_params)
            )
        for text in params:
            evaluate(text, self.variables)  # 出錯會丟 ExprError（ValueError 的子類別）

    def param_values(self, op: Operation) -> list[float]:
        """閘的參數數值（弧度）。"""
        return [evaluate(text, self.variables) for text in op.params]

    def variable_in_use(self, name: str) -> bool:
        """有沒有算式寫到這個名稱。"""
        return any(
            name in free_names(text, (name,)) for op in self.operations for text in op.params
        )

    def set_variable(self, name: str, value: float) -> None:
        validate_variable_name(name)
        if name == "τ" and name not in self.variables and self.variable_in_use(name):
            # 這些算式裡的 τ 是 2π，多一個同名的參數，角度就會悄悄變成另一個數值
            raise ValueError(lmsg("core.expr.21", name=name))
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(lmsg("core.io.project.07", name=name))
        self.variables[name] = number

    def new_operation(
        self,
        gate: str,
        qubits: tuple[int, ...],
        params: tuple[str, ...] | None = None,
        *,
        clbits: tuple[int, ...] | None = None,
        condition: tuple[int, int] | None = None,
    ) -> Operation:
        spec = self.spec(gate)
        if params is None and spec is not None:
            params = spec.default_params
        params = tuple(params or ())
        qubits = tuple(qubits)
        if clbits is None:  # 測量預設寫進「和量子位元同編號」的古典位元
            clbits = (qubits[0],) if gate == "measure" and qubits else ()
        clbits = tuple(clbits)
        self.validate_operation(gate, qubits, params, clbits=clbits, condition=condition)
        op = Operation(self.next_id, gate, qubits, params, clbits, condition)
        self.next_id += 1
        return op

    def index_of(self, op_id: int) -> int:
        for i, op in enumerate(self.operations):
            if op.id == op_id:
                return i
        raise KeyError(op_id)

    @property
    def num_clbits(self) -> int:
        """用到的古典位元數（最大編號＋1）；沒有測量也沒有條件就是 0。"""
        used = [c for op in self.operations for c in op.clbits]
        used += [op.condition[0] for op in self.operations if op.condition is not None]
        return max(used) + 1 if used else 0

    @property
    def uses_classical(self) -> bool:
        return self.num_clbits > 0

    def terminal_measure_ids(self) -> set[int]:
        """電路最後面的測量：那個量子位元之後不再有任何操作，而且它寫的古典位元之後沒人讀。

        X 基底只改這些測量；精確狀態向量也是把這些測量拿掉之後算的。
        """
        out: set[int] = set()
        busy_qubits: set[int] = set()
        busy_clbits: set[int] = set()
        for op in reversed(self.operations):
            if op.gate == "barrier":
                continue  # 隔板只限制轉譯順序，不改變量子態，也不讀取測量結果。
            if (
                op.gate == "measure"
                and op.qubits[0] not in busy_qubits
                and op.clbits[0] not in busy_clbits
            ):
                out.add(op.id)
            busy_qubits.update(op.qubits)
            busy_clbits.update(op.clbits)
            if op.condition is not None:
                busy_clbits.add(op.condition[0])
        return out

    def has_explicit_measure(self) -> bool:
        return any(op.gate == "measure" for op in self.operations)

    def state_blocker(self) -> str | None:
        """為什麼這個電路沒有「測量前的純態」；可以算就回傳 None。

        結尾的測量與隔板不影響純態，其餘的測量、重置、條件都會讓狀態變成機率混合。
        """
        tail = self.terminal_measure_ids()
        for op in self.operations:
            if op.gate == "measure" and op.id not in tail:
                return "measure"
            if op.gate == "reset":
                return "reset"
            if op.condition is not None:
                return "condition"
        return None

    def depth(self) -> int:
        """電路深度（和 Qiskit 的 depth() 一致）：

        古典位元也算相依（測量寫入、條件讀取），隔板只讓各線對齊、本身不增加深度。
        """
        level: dict[tuple[str, int], int] = {}
        for op in self.operations:
            wires = [("q", q) for q in op.qubits] + [("c", c) for c in op.clbits]
            if op.condition is not None:
                wires.append(("c", op.condition[0]))
            top = max((level.get(w, 0) for w in wires), default=0)
            d = top if op.gate == "barrier" else top + 1
            for w in wires:
                level[w] = d
        return max(level.values(), default=0)

    def gate_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for op in self.operations:
            counts[op.gate] = counts.get(op.gate, 0) + 1
        return counts

    # ── 快照（Undo 比對、跨行程傳遞；寫進檔案用 file_snapshot）──────────────
    def snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {
            "num_qubits": self.num_qubits,
            "operations": [op.to_dict() for op in self.operations],
            "next_id": self.next_id,
            "variables": dict(self.variables),
        }
        if self.definitions:  # 沒有自訂閘就不寫，舊的快照與存檔因此仍然有效
            snap["definitions"] = copy.deepcopy(self.definitions)
        if not regs.is_default(self.qregs, regs.DEFAULT_QNAME):  # 預設的暫存器也不寫
            snap["qregs"] = [[n, s] for n, s in self.qregs]
        if self.cregs:  # An explicit c register can contain unused bits.
            snap["cregs"] = [[n, s] for n, s in self.cregs]
        return snap

    def file_snapshot(self) -> dict[str, Any]:
        """寫進檔案的快照：角度換成 v1.0.3 和更早的程式也讀得懂的寫法（見 `for_old_versions`）。"""
        snap = self.snapshot()
        for op in snap["operations"]:
            if "params" in op:
                op["params"] = [for_old_versions(text, self.variables) for text in op["params"]]
        return snap

    def restore(self, snap: dict[str, Any]) -> None:
        self.num_qubits = int(snap["num_qubits"])
        self.operations = [Operation.from_dict(d) for d in snap["operations"]]
        self.next_id = int(snap["next_id"])
        self.variables = {str(k): float(v) for k, v in snap.get("variables", {}).items()}
        self.definitions = copy.deepcopy(snap.get("definitions", {}))
        self.qregs = [(str(n), int(s)) for n, s in snap.get("qregs", [])]
        self.cregs = [(str(n), int(s)) for n, s in snap.get("cregs", [])]

    @staticmethod
    def from_snapshot(snap: dict[str, Any]) -> CircuitModel:
        model = CircuitModel()
        model.restore(snap)
        return model
