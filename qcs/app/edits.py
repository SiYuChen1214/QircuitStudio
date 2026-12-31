"""編輯命令（Edit）。所有對電路模型的修改都是一個 Edit，交給 Document.execute()。

做法：每個 Edit 在第一次 apply 時存下「修改前」與「修改後」的快照，
復原與重做就是還原快照，所以保證 Undo 之後狀態「完全相同」。
"""

from __future__ import annotations

from dataclasses import replace

from qcs.core.expr import free_names
from qcs.core.gates.custom import (
    custom_id,
    custom_name,
    is_custom,
    matrix_to_definition,
    validate_definition,
    validate_name,
)
from qcs.core.inspector.optimize import Hint, apply_hints
from qcs.core.messages import lmsg
from qcs.core.model import CircuitModel
from qcs.core.model.circuit import MAX_QUBITS
from qcs.core.model.layout import compute_columns, needed_columns
from qcs.core.model.registers import MAX_REGISTER_SIZE, validate_register_name
from qcs.core.templates import TEMPLATES


class SnapshotEdit:
    label_key = "edit.generic"

    def __init__(self) -> None:
        self._before: dict | None = None
        self._after: dict | None = None

    def _mutate(self, model: CircuitModel) -> None:
        raise NotImplementedError

    def apply(self, model: CircuitModel) -> None:
        if self._after is not None:  # 重做
            model.restore(self._after)
            return
        before = model.snapshot()
        try:
            self._mutate(model)
        except BaseException:
            model.restore(before)  # 失敗就完全不留痕跡
            raise
        self._before, self._after = before, model.snapshot()

    def revert(self, model: CircuitModel) -> None:
        assert self._before is not None
        model.restore(self._before)


class AddRegister(SnapshotEdit):
    """新增暫存器。量子暫存器會一起新增量子位元；古典暫存器只是先宣告幾個古典位元。"""

    label_key = "edit.add_register"

    def __init__(self, kind: str, name: str, size: int) -> None:
        super().__init__()
        self.kind, self.name, self.size = kind, name.strip(), int(size)

    def _mutate(self, model: CircuitModel) -> None:
        check_new_register(model, self.name, self.size)
        if self.kind == "q":
            if model.num_qubits + self.size > MAX_QUBITS:
                raise ValueError(lmsg("app.edits.01", MAX_QUBITS=MAX_QUBITS))
            model.qregs = [*model.effective_qregs(), (self.name, self.size)]
            model.num_qubits += self.size
        elif self.kind == "c":
            model.cregs = [*model.effective_cregs(), (self.name, self.size)]
        else:
            raise ValueError(lmsg("app.edits.02"))


class DeleteRegister(SnapshotEdit):
    """刪除暫存器。量子暫存器：裡面的位元連同作用在上面的閘一起刪除，後面的位元編號往前補。
    古典暫存器：裡面的位元如果還有測量或條件在用，就不能刪。"""

    label_key = "edit.delete_register"

    def __init__(self, kind: str, name: str) -> None:
        super().__init__()
        self.kind, self.name = kind, name

    def _mutate(self, model: CircuitModel) -> None:
        if self.kind == "q":
            groups = model.effective_qregs()
            if len(groups) == 1:
                raise ValueError(lmsg("app.edits.03"))
        else:
            groups = model.effective_cregs()
        start = 0
        for name, size in groups:
            if name == self.name:
                break
            start += size
        else:
            raise ValueError(lmsg("app.edits.04", name=self.name))
        stop = start + size
        rest = [g for g in groups if g[0] != self.name]

        def shift(i: int) -> int:
            return i - size if i >= stop else i

        if self.kind == "q":
            model.operations = [
                replace(op, qubits=tuple(shift(q) for q in op.qubits))
                for op in model.operations
                if not any(start <= q < stop for q in op.qubits)
            ]
            model.qregs = rest
            model.num_qubits -= size
            return
        used = [
            op for op in model.operations
            if any(start <= c < stop for c in op.clbits)
            or (op.condition is not None and start <= op.condition[0] < stop)
        ]  # fmt: skip
        if used:
            raise ValueError(lmsg("app.edits.05", name=self.name, used=len(used)))
        model.operations = [
            replace(
                op,
                clbits=tuple(shift(c) for c in op.clbits),
                condition=None
                if op.condition is None
                else (shift(op.condition[0]), op.condition[1]),
            )
            for op in model.operations
        ]
        model.cregs = rest


class RenameRegister(SnapshotEdit):
    label_key = "edit.rename_register"

    def __init__(self, kind: str, old: str, new: str) -> None:
        super().__init__()
        self.kind, self.old, self.new = kind, old, new.strip()

    def _mutate(self, model: CircuitModel) -> None:
        groups = model.effective_qregs() if self.kind == "q" else model.effective_cregs()
        if self.old not in {n for n, _ in groups}:
            raise ValueError(lmsg("app.edits.06", old=self.old))
        if self.new != self.old:
            check_new_register(model, self.new, 1)
        renamed = [(self.new if n == self.old else n, s) for n, s in groups]
        if self.kind == "q":
            model.qregs = renamed
        else:
            model.cregs = renamed


def check_new_register(model: CircuitModel, name: str, size: int) -> None:
    validate_register_name(name)
    if name in model.register_names():
        raise ValueError(lmsg("app.edits.07", name=name))
    if name in model.variables:
        raise ValueError(lmsg("app.edits.08", name=name))
    if not 1 <= size <= MAX_REGISTER_SIZE:
        raise ValueError(lmsg("app.edits.09", MAX_REGISTER_SIZE=MAX_REGISTER_SIZE))


class AddQubit(SnapshotEdit):
    label_key = "edit.add_qubit"

    def _mutate(self, model: CircuitModel) -> None:
        if model.num_qubits >= MAX_QUBITS:
            raise ValueError(lmsg("app.edits.01", MAX_QUBITS=MAX_QUBITS))
        if model.qregs:  # 新位元加進最後一個暫存器
            groups = model.effective_qregs()
            model.qregs = [*groups[:-1], (groups[-1][0], groups[-1][1] + 1)]
        model.num_qubits += 1


class RemoveLastQubit(SnapshotEdit):
    """移除最後一個量子位元，同時移除作用在它上面的閘。"""

    label_key = "edit.remove_qubit"

    def _mutate(self, model: CircuitModel) -> None:
        if model.num_qubits <= 1:
            raise ValueError(lmsg("app.edits.10"))
        last = model.num_qubits - 1
        if model.qregs:  # 從最後一個暫存器拿掉一個；拿光了就整組移除
            groups = model.effective_qregs()
            name, size = groups[-1]
            model.qregs = [*groups[:-1], *([(name, size - 1)] if size > 1 else [])]
        model.operations = [op for op in model.operations if last not in op.qubits]
        model.num_qubits -= 1


def _pin_column(model: CircuitModel, index: int, column: int | None) -> None:
    """若想要的欄比自動排出來的更靠右，就讓這個閘記住它；否則維持靠左（空隙自動補上）。"""
    if column is None or column <= 0:
        return
    auto = compute_columns(model.operations)[index]  # 此時這個閘的 column 還是 0
    if column > auto:
        model.operations[index] = replace(model.operations[index], column=column)


class AddOperation(SnapshotEdit):
    label_key = "edit.add_gate"

    def __init__(
        self,
        gate: str,
        qubits: tuple[int, ...],
        index: int | None = None,
        params: tuple[str, ...] | None = None,
        *,
        clbits: tuple[int, ...] | None = None,
        condition: tuple[int, int] | None = None,
        column: int | None = None,
    ) -> None:
        super().__init__()
        self.column = column  # 想放的欄；比自動排出來的更靠右時，閘會記住它（留空欄）
        self.gate, self.qubits, self.index = gate, tuple(qubits), index
        self.params = None if params is None else tuple(params)  # None＝用閘的預設參數
        self.clbits, self.condition = clbits, condition
        self.created_id: int | None = None

    def _mutate(self, model: CircuitModel) -> None:
        op = model.new_operation(
            self.gate, self.qubits, self.params, clbits=self.clbits, condition=self.condition
        )
        i = (
            len(model.operations)
            if self.index is None
            else max(0, min(self.index, len(model.operations)))
        )
        model.operations.insert(i, op)
        self.created_id = op.id
        _pin_column(model, i, self.column)


class RemoveOperations(SnapshotEdit):
    label_key = "edit.delete_gate"

    def __init__(self, op_ids: set[int] | frozenset[int]) -> None:
        super().__init__()
        self.op_ids = frozenset(op_ids)

    def _mutate(self, model: CircuitModel) -> None:
        if not self.op_ids & {op.id for op in model.operations}:
            raise ValueError(lmsg("app.edits.11"))
        model.operations = [op for op in model.operations if op.id not in self.op_ids]


class MoveOperation(SnapshotEdit):
    """移動閘到新的位元與新的位置（index 是「拿掉這個閘之後」的插入位置）。"""

    label_key = "edit.move_gate"

    def __init__(
        self, op_id: int, qubits: tuple[int, ...], index: int, column: int | None = None
    ) -> None:
        super().__init__()
        self.op_id, self.qubits, self.index = op_id, tuple(qubits), index
        self.column = column

    def _mutate(self, model: CircuitModel) -> None:
        old = model.operations[model.index_of(self.op_id)]
        clbits = old.clbits
        if old.gate == "measure" and clbits == (old.qubits[0],):
            clbits = (self.qubits[0],)  # 預設的「同編號」古典位元跟著量子位元走；手動指定的不動
        model.validate_operation(old.gate, self.qubits, clbits=clbits, condition=old.condition)
        rest = [op for op in model.operations if op.id != self.op_id]
        i = max(0, min(self.index, len(rest)))
        rest.insert(i, replace(old, qubits=self.qubits, clbits=clbits, column=0))
        model.operations = rest
        _pin_column(model, i, self.column)


class CreateCompositeGate(SnapshotEdit):
    """把選取的一段閘包成一個自訂複合閘，並用它取代原本的那些閘。

    必須是「一段」：選取的第一個到最後一個之間，不能夾著沒選的、而且動到同樣位元的閘，
    否則包起來之後執行順序會改變。
    """

    label_key = "edit.create_composite"

    def __init__(self, name: str, op_ids: set[int] | frozenset[int]) -> None:
        super().__init__()
        self.name, self.op_ids = name.strip(), frozenset(op_ids)
        self.created_id: int | None = None

    def _mutate(self, model: CircuitModel) -> None:
        validate_name(self.name)
        if self.name in model.definitions:
            raise ValueError(lmsg("app.edits.12", name=self.name))
        picked = [(i, op) for i, op in enumerate(model.operations) if op.id in self.op_ids]
        if not picked:
            raise ValueError(lmsg("app.edits.13"))
        for _, op in picked:
            spec = model.spec(op.gate)
            if is_custom(op.gate) or spec is None or spec.category == "measure":
                raise ValueError(lmsg("app.edits.14"))
            if op.condition is not None:
                raise ValueError(lmsg("app.edits.15"))
        used = sorted({q for _, op in picked for q in op.qubits})
        if len(used) > 5:
            raise ValueError(lmsg("app.edits.16", used=len(used)))
        first, last = picked[0][0], picked[-1][0]
        for i in range(first, last + 1):
            op = model.operations[i]
            if op.id not in self.op_ids and set(op.qubits) & set(used):
                raise ValueError(lmsg("app.edits.17"))
        local = {q: n for n, q in enumerate(used)}
        body = [
            {
                "gate": op.gate,
                "qubits": [local[q] for q in op.qubits],
                # 不含具名參數的算式（pi/3）原樣留著；定義裡不能引用電路的參數，那種才代入數值
                "params": [
                    text if not free_names(text, model.variables) else repr(float(value))
                    for text, value in zip(op.params, model.param_values(op), strict=True)
                ],
            }
            for _, op in picked
        ]
        definition = {"kind": "composite", "num_qubits": len(used), "operations": body}
        validate_definition(definition)
        model.definitions[self.name] = definition
        new = model.new_operation(custom_id(self.name), tuple(used))
        rest = [op for op in model.operations if op.id not in self.op_ids]
        rest.insert(first, new)
        model.operations = rest
        self.created_id = new.id


class CreateMatrixGate(SnapshotEdit):
    """用么正矩陣定義一個自訂閘（只新增定義，要用時再從閘清單放上畫布）。"""

    label_key = "edit.create_matrix"

    def __init__(self, name: str, matrix) -> None:
        super().__init__()
        self.name, self.matrix = name.strip(), matrix

    def _mutate(self, model: CircuitModel) -> None:
        validate_name(self.name)
        if self.name in model.definitions:
            raise ValueError(lmsg("app.edits.12", name=self.name))
        definition = matrix_to_definition(self.matrix)
        validate_definition(definition)
        model.definitions[self.name] = definition


class ExpandCustomGate(SnapshotEdit):
    """把畫布上的複合閘展開成裡面的閘（定義仍保留，之後還能再用）。"""

    label_key = "edit.expand_custom"

    def __init__(self, op_id: int) -> None:
        super().__init__()
        self.op_id = op_id

    def _mutate(self, model: CircuitModel) -> None:
        i = model.index_of(self.op_id)
        op = model.operations[i]
        if not is_custom(op.gate):
            raise ValueError(lmsg("app.edits.18"))
        definition = model.definitions[custom_name(op.gate)]
        if definition["kind"] != "composite":
            raise ValueError(lmsg("app.edits.19"))
        inner = [
            model.new_operation(
                item["gate"],
                tuple(op.qubits[q] for q in item["qubits"]),
                tuple(item.get("params", ())),
                condition=op.condition,
            )
            for item in definition["operations"]
        ]
        model.operations[i : i + 1] = inner


class DeleteCustomGate(SnapshotEdit):
    label_key = "edit.delete_custom"

    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def _mutate(self, model: CircuitModel) -> None:
        if self.name not in model.definitions:
            raise ValueError(lmsg("app.edits.20", name=self.name))
        used = sum(op.gate == custom_id(self.name) for op in model.operations)
        if used:
            raise ValueError(lmsg("app.edits.21", used=used, name=self.name))
        del model.definitions[self.name]


def _normalize_columns(model: CircuitModel) -> None:
    """把「拿掉也不會改變排版」的欄位記憶拿掉，只留下真正刻意留空的。"""
    model.operations = [
        op if op.column == kept else replace(op, column=kept)
        for op, kept in zip(model.operations, needed_columns(model.operations), strict=True)
    ]


class InsertColumn(SnapshotEdit):
    """在第 column 欄前面插入一個空欄：這一欄和右邊的閘全部往右移一格。"""

    label_key = "edit.insert_column"

    def __init__(self, column: int) -> None:
        super().__init__()
        self.column = max(0, column)

    def _mutate(self, model: CircuitModel) -> None:
        cols = compute_columns(model.operations)
        if not any(c >= self.column for c in cols):
            raise ValueError(lmsg("app.edits.22"))
        model.operations = [
            replace(op, column=col + 1) if col >= self.column else op
            for op, col in zip(model.operations, cols, strict=True)
        ]
        _normalize_columns(model)


class DeleteColumn(SnapshotEdit):
    """刪除第 column 欄：這一欄的閘一起刪除，右邊的閘往左補上一格。"""

    label_key = "edit.delete_column"

    def __init__(self, column: int) -> None:
        super().__init__()
        self.column = column

    def _mutate(self, model: CircuitModel) -> None:
        cols = compute_columns(model.operations)
        if self.column not in cols:
            raise ValueError(lmsg("app.edits.23"))
        model.operations = [
            replace(op, column=col - 1 if col > self.column else op.column)
            for op, col in zip(model.operations, cols, strict=True)
            if col != self.column
        ]
        _normalize_columns(model)


class CompactColumns(SnapshotEdit):
    """移除所有刻意留的空欄，全部靠左。"""

    label_key = "edit.compact_columns"

    def _mutate(self, model: CircuitModel) -> None:
        if not any(op.column for op in model.operations):
            raise ValueError(lmsg("app.edits.24"))
        model.operations = [replace(op, column=0) for op in model.operations]


class SwapControlTarget(SnapshotEdit):
    label_key = "edit.swap_control_target"

    def __init__(self, op_id: int) -> None:
        super().__init__()
        self.op_id = op_id

    def _mutate(self, model: CircuitModel) -> None:
        i = model.index_of(self.op_id)
        op = model.operations[i]
        if len(op.qubits) != 2:
            raise ValueError(lmsg("app.edits.25"))
        model.operations[i] = replace(op, qubits=(op.qubits[1], op.qubits[0]))


class ClearCircuit(SnapshotEdit):
    label_key = "edit.clear"

    def _mutate(self, model: CircuitModel) -> None:
        model.operations = []


class LoadTemplate(SnapshotEdit):
    """用範本取代目前的電路（可以復原）。"""

    label_key = "edit.load_template"

    def __init__(self, template_id: str, values: dict[str, int] | None = None) -> None:
        super().__init__()
        self.template_id = template_id
        self.values = values

    def _mutate(self, model: CircuitModel) -> None:
        template = TEMPLATES.get(self.template_id)
        if template is None:
            raise ValueError(lmsg("app.edits.26", template_id=self.template_id))
        keep = dict(model.definitions)  # 範本不會帶走你已經建立的自訂閘
        snap = template.build(self.values).snapshot()
        model.restore({**snap, "definitions": {**keep, **snap.get("definitions", {})}})


class ReplaceCircuit(SnapshotEdit):
    """用另一份電路（例如匯入的 QASM）取代目前的閘；可以復原。具名參數保留（算式裡用到的還在）。"""

    label_key = "edit.replace_circuit"

    def __init__(self, snapshot: dict, *, drop_unused: bool = False) -> None:
        super().__init__()
        self.snapshot = snapshot
        self.drop_unused = drop_unused  # 換成別的檔案：舊電路留下、新電路沒用到的參數不帶過來

    def _mutate(self, model: CircuitModel) -> None:
        new = CircuitModel.from_snapshot(self.snapshot)
        variables = {**new.variables, **model.variables}  # 已有的值優先
        next_id = max(model.next_id, new.next_id)
        definitions = {**model.definitions, **new.definitions}  # 已有的自訂閘定義保留
        model.restore(
            {
                **new.snapshot(),
                "variables": variables,
                "next_id": next_id,
                "definitions": definitions,
            }
        )
        if self.drop_unused:
            for name in list(model.variables):
                if name not in new.variables and not model.variable_in_use(name):
                    del model.variables[name]


class SetParams(SnapshotEdit):
    """修改某個閘的參數（算式文字）。算式有問題就整個不改，並回報白話錯誤。"""

    label_key = "edit.set_params"

    def __init__(self, op_id: int, params: tuple[str, ...]) -> None:
        super().__init__()
        self.op_id, self.params = op_id, tuple(p.strip() for p in params)

    def _mutate(self, model: CircuitModel) -> None:
        i = model.index_of(self.op_id)
        op = model.operations[i]
        model.validate_params(op.gate, self.params)
        model.operations[i] = replace(op, params=self.params)


class SetQubits(SnapshotEdit):
    """改變閘作用的量子位元（多控制 X 增減控制位元、隔板增減涵蓋的位元）。"""

    label_key = "edit.set_qubits"

    def __init__(self, op_id: int, qubits: tuple[int, ...]) -> None:
        super().__init__()
        self.op_id, self.qubits = op_id, tuple(qubits)

    def _mutate(self, model: CircuitModel) -> None:
        i = model.index_of(self.op_id)
        op = model.operations[i]
        model.validate_operation(op.gate, self.qubits, clbits=op.clbits, condition=op.condition)
        model.operations[i] = replace(op, qubits=self.qubits)


class AssignQubits(SnapshotEdit):
    """用「這個位置換成哪一條線」的方式改閘的位元（右鍵選單、命令面板用）。

    changes 是 {位置: 新的量子位元}，位置指閘的位元清單裡第幾個（控制在前、目標在後）。
    和 SetQubits 的差別：只動指定的位置，其他位置不變；測量預設「同編號」的古典位元會跟著走，
    手動指定過的不動（和拖曳移動閘時一致）。新的位元重複、超出範圍都由 validate_operation 擋下。
    """

    label_key = "edit.assign_qubits"

    def __init__(self, op_id: int, changes: dict[int, int]) -> None:
        super().__init__()
        self.op_id, self.changes = op_id, dict(changes)

    def _mutate(self, model: CircuitModel) -> None:
        i = model.index_of(self.op_id)
        op = model.operations[i]
        qubits = list(op.qubits)
        for slot, qubit in self.changes.items():
            if not 0 <= slot < len(qubits):
                raise ValueError(lmsg("app.edits.27", v=slot + 1))
            qubits[slot] = qubit
        clbits = op.clbits
        if op.gate == "measure" and clbits == (op.qubits[0],):
            clbits = (qubits[0],)
        model.validate_operation(op.gate, tuple(qubits), clbits=clbits, condition=op.condition)
        model.operations[i] = replace(op, qubits=tuple(qubits), clbits=clbits)


class SetCondition(SnapshotEdit):
    """設定或取消「如果某個古典位元等於 0／1 才執行」的條件（condition 為 None 就是取消）。"""

    label_key = "edit.set_condition"

    def __init__(self, op_id: int, condition: tuple[int, int] | None) -> None:
        super().__init__()
        self.op_id, self.condition = op_id, condition

    def _mutate(self, model: CircuitModel) -> None:
        i = model.index_of(self.op_id)
        op = model.operations[i]
        model.validate_operation(op.gate, op.qubits, clbits=op.clbits, condition=self.condition)
        model.operations[i] = replace(op, condition=self.condition)


class SetMeasureTarget(SnapshotEdit):
    """改變測量寫入的古典位元。"""

    label_key = "edit.set_measure_target"

    def __init__(self, op_id: int, clbit: int) -> None:
        super().__init__()
        self.op_id, self.clbit = op_id, int(clbit)

    def _mutate(self, model: CircuitModel) -> None:
        i = model.index_of(self.op_id)
        op = model.operations[i]
        if op.gate != "measure":
            raise ValueError(lmsg("app.edits.28"))
        model.validate_operation(op.gate, op.qubits, clbits=(self.clbit,))
        model.operations[i] = replace(op, clbits=(self.clbit,))


class SetVariable(SnapshotEdit):
    """新增或修改具名參數（例如 θ）的值。滑桿拖動就是這個編輯。"""

    label_key = "edit.set_variable"

    def __init__(self, name: str, value: float) -> None:
        super().__init__()
        self.name, self.value = name, float(value)

    def _mutate(self, model: CircuitModel) -> None:
        model.set_variable(self.name, self.value)


class RemoveVariable(SnapshotEdit):
    label_key = "edit.remove_variable"

    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def _mutate(self, model: CircuitModel) -> None:
        if self.name not in model.variables:
            raise ValueError(lmsg("app.edits.29", name=self.name))
        if model.variable_in_use(self.name):
            raise ValueError(lmsg("app.edits.30", name=self.name))
        del model.variables[self.name]


class PasteOperations(SnapshotEdit):
    """把一組閘（閘、位元、參數）接在電路最後面。位元編號不變，所以超出範圍會被擋下。"""

    label_key = "edit.paste"

    def __init__(self, items: list[tuple]) -> None:
        """每一項是 (閘, 位元, 參數, 古典位元, 條件)；後兩項可以省略。"""
        super().__init__()
        self.items = list(items)
        self.created_ids: list[int] = []

    def _mutate(self, model: CircuitModel) -> None:
        if not self.items:
            raise ValueError(lmsg("app.edits.31"))
        need = max((q for _gate, qubits, *_rest in self.items for q in qubits), default=-1) + 1
        if need > model.num_qubits:
            raise ValueError(lmsg("app.edits.32", need=need, have=model.num_qubits))
        self.created_ids = []
        for gate, qubits, params, *extra in self.items:
            clbits = tuple(extra[0]) if len(extra) > 0 and extra[0] else None
            condition = extra[1] if len(extra) > 1 else None
            op = model.new_operation(gate, qubits, params, clbits=clbits, condition=condition)
            model.operations.append(op)
            self.created_ids.append(op.id)


class ApplyOptimization(SnapshotEdit):
    """套用逐步檢視的最佳化提示（抵消或合併相鄰的閘）。一次可以套用好幾筆，Undo 一次全部還原。"""

    label_key = "edit.optimize"

    def __init__(self, hints: list[Hint]) -> None:
        super().__init__()
        self.hints = list(hints)

    def _mutate(self, model: CircuitModel) -> None:
        apply_hints(model, self.hints)
