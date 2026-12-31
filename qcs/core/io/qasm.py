"""OpenQASM 2／3 的匯出與匯入。QASM 的解析與產生都交給 Qiskit，本專案只做轉換。"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING

from qcs.core.convert import to_qiskit
from qcs.core.convert.from_qiskit import ImportResult, from_qiskit
from qcs.core.gates.custom import custom_name, is_custom
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel

if TYPE_CHECKING:
    from openqasm3.ast import Identifier
    from qiskit import QuantumCircuit
    from qiskit.circuit import Operation


class QasmError(ValueError):
    """QASM 讀不懂或寫不出來。訊息是給使用者看的白話文。"""


def _qasm_circuit(model: CircuitModel, **kwargs):
    """轉成可以輸出 QASM 的電路。自訂閘一律拆成基本閘：矩陣閘 QASM 沒有對應的寫法，
    複合閘寫成 gate 定義的話，本程式自己也讀不回來，拆開後匯出的檔案到處都能用。"""
    qc = to_qiskit(model, named_cregs=True, **kwargs)
    used = {custom_name(op.gate) for op in model.operations if is_custom(op.gate)}
    if used:
        names = sorted(
            used
            | (
                {"unitary"}
                if any(model.definitions[n]["kind"] == "matrix" for n in used)
                else set()
            )
        )
        qc = qc.decompose(gates_to_decompose=names)
        qc = _split_conditions(qc, names)
    return _name_mcx_by_size(qc)


def _split_conditions(qc: QuantumCircuit, names: list[str]) -> QuantumCircuit:
    """條件裡的自訂閘也拆開（decompose 只處理最外層）：每個基本閘各自帶同一個條件。

    條件只看古典位元，拆出來的閘不會改到它，所以和「條件成立就做整個自訂閘」一樣。"""
    from qiskit.circuit import IfElseOp

    def needs(inst) -> bool:
        op = inst.operation
        return isinstance(op, IfElseOp) and any(i.operation.name in names for i in op.blocks[0])

    if not any(needs(inst) for inst in qc.data):
        return qc
    out = qc.copy_empty_like()
    for inst in qc.data:
        if not needs(inst):
            out.append(inst)
            continue
        body = inst.operation.blocks[0].decompose(gates_to_decompose=names)
        for inner in body.data:
            qubits = [inst.qubits[body.find_bit(q).index] for q in inner.qubits]
            with out.if_test(inst.operation.condition):
                out.append(inner.operation, qubits)
    return out


def _operations(qc: QuantumCircuit) -> Iterator[Operation]:
    """電路裡的每個閘，包含條件裡的。"""
    from qiskit.circuit import ControlFlowOp

    for inst in qc.data:
        if isinstance(inst.operation, ControlFlowOp):
            for block in inst.operation.blocks:
                yield from _operations(block)
        else:
            yield inst.operation


def _name_mcx_by_size(qc: QuantumCircuit) -> QuantumCircuit:
    """多控制 X 的名稱只看大小：大小不同時加上位元數（mcx_5、mcx_6），大小相同就是同一個閘。

    QASM 的 gate 名稱不分位元數，Qiskit 遇到同名的會自己改成 mcx_0 或帶記憶體位址的名稱：
    本程式讀不回來，而且同一個電路每次匯出的文字都不一樣。

    4 個位元的有兩種類別：c3x 是 C3XGate，mcx 是 MCXGate。內容相同，但 C3XGate 比較時只認自己的類別，
    某些先後順序下 Qiskit 會當成兩種閘而改名。所以兩種都有時，一律換成 C3XGate。"""
    from qiskit.circuit import ControlFlowOp
    from qiskit.circuit.library import C3XGate

    mcx = [op for op in _operations(qc) if op.name == "mcx"]
    mixed_sizes = len({op.num_qubits for op in mcx}) > 1
    # 只有一種類別時不換：QASM 3 匯出器不理會 C3XGate 改過的名稱，大小混用時的 mcx_4 會變成 mcx
    mixed_classes = len({isinstance(op, C3XGate) for op in mcx if op.num_qubits == 4}) > 1
    if not mixed_sizes and not mixed_classes:
        return qc

    def renamed(circuit):
        out = circuit.copy_empty_like()
        for inst in circuit.data:
            op = inst.operation
            if isinstance(op, ControlFlowOp):
                op = op.replace_blocks([renamed(block) for block in op.blocks])
            elif op.name == "mcx":
                if mixed_classes and op.num_qubits == 4:
                    op = C3XGate()
                if mixed_sizes:
                    op = op.to_mutable().copy(name=f"mcx_{op.num_qubits}")
            out.append(op, inst.qubits, inst.clbits)
        return out

    return renamed(qc)


# ── 匯出時的名稱 ─────────────────────────────────────
# Qiskit 匯出時沒有避開的關鍵字：拿來當名稱的話，整個檔案都讀不回來
_QASM3_KEYWORDS = frozenset(
    {"case", "default", "false", "im", "nop", "pragma", "readonly", "switch", "true", "void"}
)
_QASM2_KEYWORDS = frozenset({"cos", "exp", "ln", "opaque", "sin", "sqrt", "tan"})
# Qiskit 匯出的文字裡，宣告參數和暫存器的那幾行。只看這幾行，不剖析整份文字：
# 每改一次電路就要匯出一次，剖析整份的話，300 個閘就要卡住介面半秒多
_DECLARED = re.compile(r"^(?:input \S+|(?:qu)?bit\[\d+\]|[qc]reg) (\w+)", re.MULTILINE)


def _is_qasm3_name(name: str) -> bool:
    """QASM 3 的名稱可以用各種文字的字母（Unicode 的這幾類）、底線和 0–9。

    Python 的名稱還可以有附加符號（θ̂）和其他文字的數字，QASM 3 不行。"""
    letters = ("Lu", "Ll", "Lt", "Lm", "Lo", "Nl")
    return all(c in "_0123456789" or unicodedata.category(c) in letters for c in name)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text))


def _unused(name: str, taken: set[str]) -> str:
    """已經有人用的名稱加上編號，寫法和 Qiskit 一樣：t 變成 t_0。"""
    numbered = (f"{name}_{k}" for k in itertools.count())
    new = next(n for n in itertools.chain([name], numbered) if n not in taken)
    taken.add(new)
    return new


def _replace_words(text: str, changes: Mapping[str, str], word: str = r"\w+") -> str:
    return re.sub(word, lambda m: changes.get(m[0], m[0]), text) if changes else text


def _dump_qasm3(qc: QuantumCircuit) -> tuple[str, dict[str, str], dict[str, str]]:
    """QASM 3 的文字，以及參數、暫存器各一份對照：文字裡的名稱 → 電路裡的名稱（沒改名的也列）。"""
    from qiskit import qasm3

    text = qasm3.dumps(qc)
    symbols = (*qc.parameters, *qc.cregs, *qc.qregs)  # Qiskit 依這個順序宣告
    names = dict(zip(_DECLARED.findall(text), (s.name for s in symbols), strict=True))
    changes: dict[str, str] = {}
    taken = _words(text)
    for written, name in names.items():
        # Qiskit 只留英文和希臘字母，其他字母逐字換成底線：角度、相位變成 ___、____0，本程式讀不回來。
        # 這些字母 QASM 3 都能用，所以換回原名。只加了編號的（t 變成 t_0）是為了避開保留的名稱，不能換
        restorable = not written.startswith(name) and _is_qasm3_name(name)
        if restorable or written in _QASM3_KEYWORDS:
            changes[written] = _unused(name, taken)
    # 參數（或暫存器）和電路用到的閘同名時，Qiskit 改的是閘的名稱（iswap_0），讀回來就認不出是哪個閘。
    # 改成參數讓開
    own = {op.name for op in _operations(qc)}  # 大小不同的 mcx 本來就叫 mcx_5
    for gate, name in re.findall(r"^gate ((\w+)_\d+)\b", text, re.MULTILINE):
        if gate not in own and name in names:
            changes |= {gate: name, name: gate}
    renamed = [(changes.get(w, w), name) for w, name in names.items()]
    split = len(qc.parameters)  # 參數排在最前面
    return _replace_words(text, changes), dict(renamed[:split]), dict(renamed[split:])


def _dump_qasm2(qc: QuantumCircuit) -> tuple[str, dict[str, str]]:
    """QASM 2 的文字，以及每個暫存器在文字裡的名稱 → 電路裡的名稱。具名參數都算成數字了。"""
    from qiskit import qasm2

    text = qasm2.dumps(qc)
    symbols = (*qc.qregs, *qc.cregs)
    names = dict(zip(_DECLARED.findall(text), (s.name for s in symbols), strict=True))
    # 閘的名稱也不能拿來宣告暫存器，Qiskit 同樣沒有避開
    reserved = _QASM2_KEYWORDS | {gate.name for gate in qasm2.LEGACY_CUSTOM_INSTRUCTIONS}
    reserved |= set(re.findall(r"^gate (\w+)", text, re.MULTILINE))
    taken = _words(text)
    changes = {written: _unused(written, taken) for written in names if written in reserved}
    # 文字裡也有同名的閘：後面接 [ 的才是暫存器
    text = _replace_words(text, changes, r"\w+(?=\[)")
    return text, {changes.get(w, w): name for w, name in names.items()}


def _qasm3_text(model: CircuitModel) -> tuple[str, dict[str, str], dict[str, str]]:
    try:
        # 線性的具名參數寫成 input float theta;（QASM 3 原生支援），其他算式寫成算好的數字
        return _dump_qasm3(_qasm_circuit(model, symbolic=True))
    except Exception:
        return _dump_qasm3(_qasm_circuit(model))  # 符號寫不出來：全部寫成數字


def to_qasm3(model: CircuitModel) -> str:
    try:
        return _qasm3_text(model)[0]
    except Exception as exc:
        raise QasmError(lmsg("core.io.qasm.01", exc=_short(exc))) from exc


def to_qasm2(model: CircuitModel) -> str:
    try:
        return _dump_qasm2(_qasm_circuit(model))[0]
    except Exception as exc:
        if "register-equality conditions" in str(exc):
            raise QasmError(lmsg("core.io.qasm.11")) from exc
        raise QasmError(lmsg("core.io.qasm.02", exc=_short(exc))) from exc


def qasm_version(text: str) -> int:
    """看檔頭判斷版本：`OPENQASM 2.0;` 是 2，`OPENQASM 3…;` 是 3。"""
    # 記事本、PowerShell 存的檔開頭可能有看不見的 BOM（\ufeff）
    match = re.search(r"^[\ufeff\s]*OPENQASM\s+(\d+)", _strip_comments(text), flags=re.IGNORECASE)
    if match is None:
        raise QasmError(lmsg("core.io.qasm.03"))
    version = int(match.group(1))
    if version not in (2, 3):
        raise QasmError(lmsg("core.io.qasm.04", version=version))
    return version


def _probe_unused_parameters(model: CircuitModel) -> dict[str, str]:
    """查出 model.variables 裡目前沒出現在任何閘上的參數，匯出成 QASM 3 時會被改名成什麼。

    使用者在 QASM 面板先剪掉用到 t_0 的那幾行、等套用後再貼回來時，電路已經沒有閘用到 t，
    但 model.variables 還留著 t 的數值；這裡補上對照，貼回來才不會變成新的 t_0 = 0。"""
    if not model.variables:
        return {}
    from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
    from qiskit.circuit import Parameter

    qregs = [QuantumRegister(size, name) for name, size in model.effective_qregs()]
    cregs = (
        [ClassicalRegister(size, name) for name, size in model.effective_cregs()]
        if model.cregs
        else []
    )
    probe = QuantumCircuit(*qregs, *cregs)
    for name in model.variables:
        probe.rx(Parameter(name), 0)
    try:
        names = _dump_qasm3(probe)[1]
    except Exception:
        return {}
    return {
        written: name
        for written, name in names.items()
        if written != name and written not in model.variables
    }


def renamed_parameters(model: CircuitModel) -> dict[str, str]:
    """這個電路匯出成 QASM 3 時被改名的具名參數：檔案裡的名稱 → 電路裡的名稱。

    t、h、angle 這些名稱在 QASM 3 有別的意思，Qiskit 會寫成 t_0。使用者在程式碼面板改了一行再讀回來時
    要換回原名，不然參數會變成另一個叫 t_0 的，數值也歸零。θ̂ 這種 QASM 3 寫不出來的名稱（變成 _θ_）也一樣。"""
    mapping: dict[str, str] = {}
    try:
        names = _dump_qasm3(_qasm_circuit(model, symbolic=True))[1]
        mapping = {written: name for written, name in names.items() if written != name}
    except Exception:  # 匯出時改寫成數字，或整個寫不出來：檔案裡沒有參數名稱
        pass
    unused = [name for name in model.variables if name not in mapping.values()]
    if unused:
        for written, name in _probe_unused_parameters(model).items():
            if written not in mapping and name in unused:
                mapping[written] = name
    return mapping


def renamed_registers(model: CircuitModel, version: int = 3) -> dict[str, str]:
    """這個電路匯出成 QASM 時被改名的暫存器：檔案裡的名稱 → 電路裡的名稱。"""
    try:
        names = _dump_qasm2(_qasm_circuit(model))[1] if version == 2 else _qasm3_text(model)[2]
    except Exception:
        return {}
    return {written: name for written, name in names.items() if written != name}


def _identifiers(node: object) -> Iterator[Identifier]:
    """QASM 3 語法樹裡的每個名稱。"""
    from openqasm3 import ast

    if isinstance(node, ast.Identifier):
        yield node
    elif isinstance(node, ast.QASMNode | list | tuple):
        for child in vars(node).values() if isinstance(node, ast.QASMNode) else node:
            yield from _identifiers(child)


def _load_qasm3(text: str) -> tuple[QuantumCircuit, dict[str, str]]:
    """讀 QASM 3。回傳電路，以及暫存器在電路裡的名稱 → 文字裡的名稱（只列不一樣的）。

    轉換用的套件會在大寫、底線等開頭的暫存器前面加 esc_。讀完再拿掉的話，分不出使用者真的取名
    esc_data 的；同時有 Data 和 esc_Data 時，還會因為同名而讀不進來。所以先換成它不會動的名稱再轉換。"""
    import openqasm3
    from openqasm3 import ast
    from qiskit_qasm3_import import convert

    program = openqasm3.parse(text)
    taken = _words(text)
    changes = {}
    for statement in program.statements:
        match statement:
            case (
                ast.QubitDeclaration(qubit=ast.Identifier(name))
                | ast.ClassicalDeclaration(identifier=ast.Identifier(name))
                | ast.AliasStatement(target=ast.Identifier(name))
            ) if not "a" <= name[0] <= "z":
                changes[name] = _unused(f"r_{name}", taken)
    if changes:
        for identifier in _identifiers(program):
            identifier.name = changes.get(identifier.name, identifier.name)
    written = {new: name for name, new in changes.items()}
    try:
        return convert(program), written
    except Exception as exc:
        raise ValueError(_replace_words(str(exc), written)) from exc  # 訊息裡寫檔案用的名稱


def _original_names(
    loaded: Iterable[str], written: Mapping[str, str], names: Mapping[str, str]
) -> dict[str, str]:
    """讀進來的名稱 → 電路裡原來的名稱。names 見 renamed_registers，written 見 _load_qasm3。"""
    in_text = {name: written.get(name, name) for name in loaded}
    original = {name: names.get(w, w) for name, w in in_text.items()}
    # 文字裡另外加了一個叫原名的，換回去就有兩個同名：照文字寫的
    return original if len(set(original.values())) == len(original) else in_text


def from_qasm(
    text: str,
    names: Mapping[str, str] | None = None,
    register_names: Mapping[str, str] | None = None,
) -> ImportResult:
    """讀 QASM 文字（自動判斷 2 或 3），回傳電路模型與警告。失敗丟 QasmError。

    names：檔案裡的參數名稱 → 要換成的名稱（見 renamed_parameters）。
    register_names：檔案裡的暫存器名稱 → 要換成的名稱（見 renamed_registers）。"""
    text = text.removeprefix("﻿")  # 記事本、PowerShell 存的檔可能帶 BOM，看不見但檔頭會對不上
    version = qasm_version(text)
    written: dict[str, str] = {}
    try:
        if version == 2:
            from qiskit import qasm2

            # Qiskit 自己輸出的 QASM 2 會用到 sx、rzz 等 qelib1 沒有的閘，要告訴解析器它們是什麼
            qc = qasm2.loads(text, custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
        else:
            qc, written = _load_qasm3(text)
    except Exception as exc:
        reason = _qasm3_problem(exc) if version == 3 else None
        raise QasmError(
            lmsg("core.io.qasm.05", version=version, exc=reason or _short(exc))
        ) from exc
    original = _original_names((p.name for p in qc.parameters), written, names or {})
    for registers in (qc.qregs, qc.cregs):  # 兩種暫存器分開換：可以都叫 c
        original |= _original_names((r.name for r in registers), written, register_names or {})
    try:
        return from_qiskit(qc, original)
    except ValueError as exc:  # ImportFailure，或電路模型不收的內容（例如 ExprError）
        raise QasmError(str(exc)) from exc


def _qasm3_problem(exc: Exception) -> str | None:
    """常見的 QASM 3 錯誤改成看得懂的說明（行號從 1 起算）；認不得就回傳 None。"""
    condition = re.match(r"(\d+),\d+: conditions must be .*'bit == const int'", str(exc))
    if condition:
        return lmsg("core.io.qasm.06", line=condition[1])
    lexer = re.match(r"L(\d+):C(\d+): token recognition error at: (.*)", str(exc))
    if lexer:
        return lmsg("core.io.qasm.07", line=lexer[1], column=int(lexer[2]) + 1, text=lexer[3])
    # 語法錯誤的例外訊息只有 parse failed，出錯的位置藏在它包住的 ANTLR 例外裡
    cause = exc.__cause__
    inner = cause.args[0] if cause is not None and cause.args else None
    token = getattr(inner, "offendingToken", None)
    if token is None:
        return None
    stream = inner.recognizer.getTokenStream()
    previous = next(
        (t for t in reversed(stream.tokens[: token.tokenIndex]) if t.channel == 0), None
    )
    at_end = token.text == "<EOF>"
    if previous is not None and previous.text not in ";{}" and token.line > previous.line:
        return lmsg("core.io.qasm.08", line=previous.line)
    if at_end:
        return lmsg("core.io.qasm.09")
    return lmsg("core.io.qasm.10", line=token.line, column=token.column + 1, text=token.text)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def _short(exc: Exception, limit: int = 240) -> str:
    message = " ".join(str(exc).split())
    return message if len(message) <= limit else message[: limit - 1] + "…"


# 宣告的那幾行。關鍵字後面一定要斷開：古典暫存器叫 bits 時，`bits[0] = measure q[0];` 是一個閘
_DECLARATION = re.compile(
    r"(?:OPENQASM|include|qubit|bit|qreg|creg|input|output|defcalgrammar)\b|\}"
)


def operation_lines(model: CircuitModel, text: str) -> dict[int, int] | None:
    """每個閘（Operation.id）對應 QASM 文字的第幾行（從 0 算起）。

    匯出的順序就是 model.operations 的順序，一個閘一行；宣告、include、自訂閘定義不算。
    只要行數對不上（例如自訂閘被拆成好幾行），就整個放棄，回傳 None——寧可不標，也不要標錯。"""
    lines = text.split("\n")
    statement_lines = []
    in_gate_definition = False
    in_condition = False  # QASM 3 的條件閘：if (c[0]) { x q[1]; } 佔三行，但只是一個閘
    for i, raw in enumerate(lines):
        line = raw.strip()
        if in_gate_definition:
            in_gate_definition = line != "}"
            continue
        if in_condition:
            in_condition = line != "}"
            continue
        if line.startswith("if ") and line.endswith("{"):
            statement_lines.append(i)  # 高亮「if」那一行
            in_condition = True
            continue
        if line.startswith("gate "):
            in_gate_definition = not line.endswith("}")
            continue
        if not line or line.startswith("//") or _DECLARATION.match(line):
            continue
        statement_lines.append(i)
    if len(statement_lines) != len(model.operations):
        return None
    return {op.id: statement_lines[k] for k, op in enumerate(model.operations)}
