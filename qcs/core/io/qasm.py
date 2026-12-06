"""OpenQASM 2／3 的匯出與匯入。QASM 的解析與產生都交給 Qiskit，本專案只做轉換。"""

from __future__ import annotations

import re

from qcs.core.convert import to_qiskit
from qcs.core.convert.from_qiskit import ImportFailure, ImportResult, from_qiskit
from qcs.core.gates.custom import custom_name, is_custom
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel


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
    return qc


def to_qasm3(model: CircuitModel) -> str:
    from qiskit import qasm3

    try:
        try:
            # 線性的具名參數寫成 input float theta;（QASM 3 原生支援），其他算式寫成算好的數字
            return qasm3.dumps(_qasm_circuit(model, symbolic=True))
        except Exception:
            return qasm3.dumps(_qasm_circuit(model))  # 例如參數名稱剛好是 QASM 的關鍵字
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


def from_qasm(text: str) -> ImportResult:
    """讀 QASM 文字（自動判斷 2 或 3），回傳電路模型與警告。失敗丟 QasmError。"""
    version = qasm_version(text)
    try:
        if version == 2:
            from qiskit import qasm2

            # Qiskit 自己輸出的 QASM 2 會用到 sx、rzz 等 qelib1 沒有的閘，要告訴解析器它們是什麼
            qc = qasm2.loads(text, custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
        else:
            from qiskit import qasm3

            qc = qasm3.loads(text)
    except Exception as exc:
        raise QasmError(lmsg("core.io.qasm.05", version=version, exc=_short(exc))) from exc
    try:
        return from_qiskit(qc)
    except ImportFailure as exc:
        raise QasmError(str(exc)) from exc


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def _short(exc: Exception, limit: int = 240) -> str:
    message = " ".join(str(exc).split())
    return message if len(message) <= limit else message[: limit - 1] + "…"


_NON_OPERATION_PREFIXES = (
    "OPENQASM",
    "include",
    "qubit",
    "bit",
    "qreg",
    "creg",
    "input",
    "output",
    "gate ",
    "defcalgrammar",
    "}",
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
        if not line or line.startswith("//") or line.startswith(_NON_OPERATION_PREFIXES):
            continue
        statement_lines.append(i)
    if len(statement_lines) != len(model.operations):
        return None
    return {op.id: statement_lines[k] for k, op in enumerate(model.operations)}
