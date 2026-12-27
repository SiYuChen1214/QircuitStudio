"""OpenQASM 2／3 的匯出與匯入。QASM 的解析與產生都交給 Qiskit，本專案只做轉換。"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import TYPE_CHECKING

from qcs.core.convert import to_qiskit
from qcs.core.convert.from_qiskit import ImportResult, from_qiskit
from qcs.core.gates.custom import custom_name, is_custom
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel

if TYPE_CHECKING:
    from qiskit import QuantumCircuit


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


def _name_mcx_by_size(qc: QuantumCircuit) -> QuantumCircuit:
    """多控制 X 的名稱只看大小：大小不同時加上位元數（mcx_5、mcx_6），大小相同就是同一個閘。

    QASM 的 gate 名稱不分位元數，Qiskit 遇到同名的會自己改成 mcx_0 或帶記憶體位址的名稱：
    本程式讀不回來，而且同一個電路每次匯出的文字都不一樣。

    4 個位元的有兩種類別：c3x 是 C3XGate，mcx 是 MCXGate。內容相同，但 C3XGate 比較時只認自己的類別，
    某些先後順序下 Qiskit 會當成兩種閘而改名。所以兩種都有時，一律換成 C3XGate。"""
    from qiskit.circuit import ControlFlowOp
    from qiskit.circuit.library import C3XGate

    def gates(circuit):
        for inst in circuit.data:
            if isinstance(inst.operation, ControlFlowOp):
                for block in inst.operation.blocks:
                    yield from gates(block)
            else:
                yield inst.operation

    mcx = [op for op in gates(qc) if op.name == "mcx"]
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


# OpenQASM 3 詞法分析器保留、但 Qiskit qasm3.dumps() 漏掉未改名的關鍵字；
# 直接輸出會讓 qasm3.loads() 報 parse failed，所以在匯出前先替換成不撞名的安全名稱。
_QASM3_UNESCAPED_KEYWORDS = frozenset(
    {"switch", "case", "default", "nop", "pragma", "readonly", "void", "true", "false", "im"}
)
_ASCII_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _is_qasm3_name(name: str) -> bool:
    """QASM 3 的名稱可以用各種文字的字母（Unicode 的這幾類）、底線和 0–9。

    Python 的名稱還可以有附加符號（θ̂）和其他文字的數字，QASM 3 不行。"""
    letters = ("Lu", "Ll", "Lt", "Lm", "Lo", "Nl")
    return all(c in "_0123456789" or unicodedata.category(c) in letters for c in name)


def _fresh_qasm3_name(base: str, taken: set[str]) -> str:
    i = 0
    while f"{base}_{i}" in taken:
        i += 1
    chosen = f"{base}_{i}"
    taken.add(chosen)
    return chosen


def _escape_qasm3_keywords(
    qc: QuantumCircuit,
) -> tuple[QuantumCircuit, dict[str, str], dict[str, str]]:
    """把 Qiskit 漏掉未閃避的 QASM 3 關鍵字（參數與暫存器）先改成安全名稱，回傳（安全電路, 安全參數名→原名, 安全暫存器名→原名）。"""
    param_hits = [p for p in qc.parameters if p.name in _QASM3_UNESCAPED_KEYWORDS]
    qreg_hits = [r for r in qc.qregs if r.name in _QASM3_UNESCAPED_KEYWORDS]
    creg_hits = [r for r in qc.cregs if r.name in _QASM3_UNESCAPED_KEYWORDS]
    if not param_hits and not qreg_hits and not creg_hits:
        return qc, {}, {}

    from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
    from qiskit.circuit import Parameter

    taken = (
        {p.name for p in qc.parameters}
        | {r.name for r in qc.qregs}
        | {r.name for r in qc.cregs}
        | set(_QASM3_UNESCAPED_KEYWORDS)
    )
    reg_forward: dict[str, str] = {}
    reg_back: dict[str, str] = {}
    for r in (*qreg_hits, *creg_hits):
        if r.name not in reg_forward:
            safe = _fresh_qasm3_name(r.name, taken)
            reg_forward[r.name] = safe
            reg_back[safe] = r.name

    param_back: dict[str, str] = {}
    param_assign: dict[object, object] = {}
    for p in param_hits:
        safe = _fresh_qasm3_name(p.name, taken)
        param_assign[p] = Parameter(safe)
        param_back[safe] = p.name

    out = qc
    if reg_forward:
        new_qregs = [
            QuantumRegister(bits=list(r), name=reg_forward.get(r.name, r.name)) for r in qc.qregs
        ]
        new_cregs = [
            ClassicalRegister(bits=list(r), name=reg_forward.get(r.name, r.name)) for r in qc.cregs
        ]
        rebuilt = QuantumCircuit(*new_qregs, *new_cregs)
        rebuilt.global_phase = qc.global_phase
        for inst in qc.data:
            rebuilt.append(inst)
        out = rebuilt
    if param_assign:
        out = out.assign_parameters(param_assign)
    return out, param_back, reg_back


def _qasm3_loads(text: str) -> tuple[QuantumCircuit, list[str], list[str]]:
    """讀 QASM 3，回傳（電路, 量子暫存器名稱清單, 古典暫存器名稱清單），名稱依文字裡的宣告順序。

    做的事和 qiskit.qasm3.loads 相同，只是留下中間的語法樹來取名稱（Qiskit 會把 Data 改成 esc_Data）。
    openqasm3 的解析器很慢，100 個閘要約 0.2 秒，又在介面執行緒上跑，所以同一份文字只解析一次。"""
    import qiskit_qasm3_import
    from openqasm3 import ast, parser
    from qiskit.qasm3 import QASM3ImporterError

    program = parser.parse(text)
    qnames: list[str] = []
    cnames: list[str] = []
    for stmt in program.statements:
        if isinstance(stmt, ast.QubitDeclaration):
            qnames.append(stmt.qubit.name)
        elif isinstance(stmt, ast.ClassicalDeclaration) and isinstance(stmt.type, ast.BitType):
            cnames.append(stmt.identifier.name)
    try:
        return qiskit_qasm3_import.convert(program), qnames, cnames
    except qiskit_qasm3_import.ConversionError as exc:
        raise QASM3ImporterError(str(exc)) from exc


def _qasm3_dumps(qc: QuantumCircuit) -> tuple[str, dict[str, str], dict[str, str]]:
    """把電路轉成 QASM 3，並回傳（文字, 文字裡的參數名→原名, 文字裡的暫存器名→原名）。"""
    from qiskit import qasm3

    safe_qc, pre_params, pre_regs = _escape_qasm3_keywords(qc)
    text = qasm3.dumps(safe_qc)
    # Qiskit 依 qc.parameters 的順序宣告
    written = re.findall(r"^input\s+\S+\s+(\w+)\s*;", text, flags=re.MULTILINE)
    names = dict(
        zip(written, (pre_params.get(p.name, p.name) for p in safe_qc.parameters), strict=True)
    )
    # Qiskit 只留英文和希臘字母，其他字母逐字換成底線：角度、相位變成 ___、____0，本程式讀不回來。
    # 這些字母 QASM 3 都能用，所以換回原名。只加了編號的（t 變成 t_0）是為了避開保留的名稱，不能換
    restored = {w: n for w, n in names.items() if not w.startswith(n) and _is_qasm3_name(n)}
    if restored:
        text = re.sub(r"\w+", lambda m: restored.get(m[0], m[0]), text)
    param_map = {restored.get(w, w): n for w, n in names.items()}

    # 暫存器也依 qc.qregs、qc.cregs 的順序宣告。不要為了名稱去解析文字：電路每改一次就匯出一次，
    # 解析器又很慢（見 _qasm3_loads），每放一個閘畫面就會停一下
    written_q = re.findall(r"^qubit\[\d+\]\s+(\w+)\s*;", text, flags=re.MULTILINE)
    written_c = re.findall(r"^bit\[\d+\]\s+(\w+)\s*;", text, flags=re.MULTILINE)
    reg_map: dict[str, str] = {}
    if len(written_q) == len(safe_qc.qregs):
        for w, r in zip(written_q, safe_qc.qregs, strict=True):
            reg_map[w] = pre_regs.get(r.name, r.name)
    if len(written_c) == len(safe_qc.cregs):
        for w, r in zip(written_c, safe_qc.cregs, strict=True):
            reg_map[w] = pre_regs.get(r.name, r.name)
    return text, param_map, reg_map


def _qasm3_parameter_names(qc: QuantumCircuit) -> tuple[str, dict[str, str]]:
    """把含符號參數的電路轉成 QASM 3，並回傳（文字, 文字裡的參數名稱 → 原名）。"""
    text, param_map, _reg_map = _qasm3_dumps(qc)
    return text, param_map


def _symbolic_qasm3(model: CircuitModel) -> tuple[str, dict[str, str]]:
    """線性的具名參數寫成 input float theta;（QASM 3 原生支援），其他算式寫成算好的數字。

    回傳文字，以及每個參數在文字裡的名稱 → 電路裡的名稱。"""
    return _qasm3_parameter_names(_qasm_circuit(model, symbolic=True))


def to_qasm3(model: CircuitModel) -> str:
    try:
        try:
            return _symbolic_qasm3(model)[0]
        except Exception:
            return _qasm3_dumps(_qasm_circuit(model))[0]  # 例如參數名稱無法以符號輸出時改寫數字
    except Exception as exc:
        raise QasmError(lmsg("core.io.qasm.01", exc=_short(exc))) from exc


def to_qasm2(model: CircuitModel) -> str:
    from qiskit import qasm2

    try:
        return qasm2.dumps(_qasm_circuit(model))
    except Exception as exc:
        raise QasmError(lmsg("core.io.qasm.02", exc=_short(exc))) from exc


def qasm_version(text: str) -> int:
    """看檔頭判斷版本：`OPENQASM 2.0;` 是 2，`OPENQASM 3…;` 是 3。"""
    match = re.search(r"^\s*OPENQASM\s+(\d+)", _strip_comments(text), flags=re.IGNORECASE)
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
        _text, names = _qasm3_parameter_names(probe)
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
        _text, names = _symbolic_qasm3(model)
        mapping = {written: name for written, name in names.items() if written != name}
    except Exception:  # 匯出時改寫成數字，或整個寫不出來：檔案裡沒有參數名稱
        pass
    unused = [name for name in model.variables if name not in mapping.values()]
    if unused:
        for written, name in _probe_unused_parameters(model).items():
            if written not in mapping and name in unused:
                mapping[written] = name
    return mapping


def renamed_registers(model: CircuitModel) -> dict[str, str]:
    """這個電路匯出成 QASM 3 時被改名的暫存器：檔案裡的名稱 → 電路裡的名稱。"""
    try:
        _text, _params, regs = _qasm3_dumps(_qasm_circuit(model, symbolic=True))
    except Exception:
        try:
            _text, _params, regs = _qasm3_dumps(_qasm_circuit(model))
        except Exception:
            return {}
    return {written: name for written, name in regs.items() if written != name}


def _restore_qasm3_registers(
    model: CircuitModel,
    declared_q: list[str],
    declared_c: list[str],
    register_names: Mapping[str, str] | None,
) -> None:
    """還原 Qiskit 匯入 QASM 3 時加上的 esc_ 前綴（大寫或底線開頭）與匯出時避開保留字的改名。"""
    renames = register_names or {}

    def apply(
        regs: list[tuple[str, int]],
        declared: list[str],
        other_names: set[str],
    ) -> list[tuple[str, int]]:
        raw = (
            [
                decl if (decl and _ASCII_IDENT.match(decl)) else name
                for (name, _), decl in zip(regs, declared, strict=True)
            ]
            if len(declared) == len(regs)
            else [name for name, _ in regs]
        )
        taken = set(other_names)
        out: list[tuple[str, int]] = []
        for idx, ((_orig_name, size), name) in enumerate(zip(regs, raw, strict=True)):
            restored = renames.get(name, name)
            remaining_raw = set(raw[idx + 1 :])
            if restored in taken or restored in remaining_raw:
                restored = name
            taken.add(restored)
            out.append((restored, size))
        return out

    c_raw = (
        [
            d if _ASCII_IDENT.match(d) else n
            for (n, _), d in zip(model.cregs, declared_c, strict=True)
        ]
        if len(declared_c) == len(model.cregs)
        else [n for n, _ in model.cregs]
    )
    model.qregs = apply(model.qregs, declared_q, set(c_raw))
    model.cregs = apply(model.cregs, declared_c, {n for n, _ in model.qregs})


def from_qasm(
    text: str,
    names: Mapping[str, str] | None = None,
    register_names: Mapping[str, str] | None = None,
) -> ImportResult:
    """讀 QASM 文字（自動判斷 2 或 3），回傳電路模型與警告。失敗丟 QasmError。

    names：檔案裡的參數名稱 → 要換成的名稱（見 renamed_parameters）。
    register_names：檔案裡的暫存器名稱 → 要換成的名稱（見 renamed_registers）。"""
    text = text.removeprefix("\ufeff")  # 記事本、PowerShell 存的檔可能帶 BOM，看不見但檔頭會對不上
    version = qasm_version(text)
    declared_q: list[str] = []
    declared_c: list[str] = []
    try:
        if version == 2:
            from qiskit import qasm2

            # Qiskit 自己輸出的 QASM 2 會用到 sx、rzz 等 qelib1 沒有的閘，要告訴解析器它們是什麼
            qc = qasm2.loads(text, custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
        else:
            qc, declared_q, declared_c = _qasm3_loads(text)
    except Exception as exc:
        raise QasmError(lmsg("core.io.qasm.05", version=version, exc=_short(exc))) from exc
    try:
        result = from_qiskit(qc, names)
    except ValueError as exc:  # ImportFailure，或電路模型不收的內容（例如 ExprError）
        raise QasmError(str(exc)) from exc
    if version == 3:
        _restore_qasm3_registers(result.model, declared_q, declared_c, register_names)
    return result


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
