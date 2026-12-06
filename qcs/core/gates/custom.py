"""自訂閘：複合閘（把一段電路包成一個閘）與矩陣閘（直接輸入么正矩陣）。

自訂閘的定義存在「電路」裡（CircuitModel.definitions），隨專案一起存檔；電路上的閘代號是
`custom:<名稱>`。定義是純資料（dict），所以存檔、Undo 快照、跨行程傳遞都不必特別處理。

限制（刻意的）：
- 複合閘的內容不能有具名參數，建立時就把算式算成數字固定下來；
- 複合閘裡不能再包自訂閘、測量、重置、條件（它必須是么正的）；
- 位元數 1～5（矩陣閘最多 5 位元，也就是 32×32）。
"""

from __future__ import annotations

import re
from typing import Any

from qcs.core.expr import ExprError, evaluate, evaluate_complex
from qcs.core.gates.registry import GATES, GateSpec
from qcs.core.messages import lmsg

CUSTOM_PREFIX = "custom:"
MAX_CUSTOM_QUBITS = 5
UNITARY_TOLERANCE = 1e-10  # ARCHITECTURE：檢查 U†U ≈ I，容許誤差 1e-10
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
# QASM 的保留字與常見內建名稱：自訂閘如果用這些名稱，匯出的 QASM 會壞掉
_RESERVED = frozenset(
    {"gate", "qubit", "bit", "measure", "reset", "barrier", "if", "else", "for", "while", "include",
     "U", "CX", "pi", "input", "output", "const", "def", "return", "qreg", "creg", "opaque", "mcx"}
)  # fmt: skip


def is_custom(gate: str) -> bool:
    return gate.startswith(CUSTOM_PREFIX)


def custom_name(gate: str) -> str:
    return gate.removeprefix(CUSTOM_PREFIX)


def custom_id(name: str) -> str:
    return CUSTOM_PREFIX + name


def validate_name(name: str) -> None:
    if not _NAME.match(name):
        raise ValueError(lmsg("core.gates.custom.01"))
    if name in _RESERVED or name.lower() in GATES or name.lower() in {"x", "y", "z"}:
        raise ValueError(lmsg("core.gates.custom.02", name=name))


def custom_spec(name: str, definition: dict[str, Any]) -> GateSpec:
    return GateSpec(
        id=custom_id(name),
        label=name,
        category="custom",
        num_qubits=int(definition["num_qubits"]),
        qiskit_class="",
        owner="document",
        tile_label=name,
    )


# ── 驗證 ─────────────────────────────────────────────
def validate_definition(definition: dict[str, Any]) -> None:
    """定義壞掉（手動改檔、版本不合）時丟 ValueError，訊息是白話文。"""
    kind = definition.get("kind")
    n = int(definition.get("num_qubits", 0))
    if not 1 <= n <= MAX_CUSTOM_QUBITS:
        raise ValueError(lmsg("core.gates.custom.03", MAX_CUSTOM_QUBITS=MAX_CUSTOM_QUBITS))
    if kind == "matrix":
        matrix = matrix_from_definition(definition)
        check_unitary(matrix, n)
    elif kind == "composite":
        _check_composite_ops(definition)
    else:
        raise ValueError(lmsg("core.gates.custom.04", kind=kind))


def _check_composite_ops(definition: dict[str, Any]) -> None:
    n = int(definition["num_qubits"])
    ops = definition.get("operations", [])
    if not ops:
        raise ValueError(lmsg("core.gates.custom.05"))
    for item in ops:
        gate = str(item["gate"])
        spec = GATES.get(gate)
        if spec is None or is_custom(gate) or spec.category == "measure":
            raise ValueError(lmsg("core.gates.custom.06"))
        qubits = tuple(int(q) for q in item["qubits"])
        if not spec.is_valid_arity(len(qubits)) or len(set(qubits)) != len(qubits):
            raise ValueError(lmsg("core.gates.custom.07", label=spec.label))
        if any(not 0 <= q < n for q in qubits):
            raise ValueError(lmsg("core.gates.custom.08"))
        for text in item.get("params", ()):
            evaluate(str(text), {})  # 不能含具名參數；算不出來會丟 ExprError（ValueError）


def check_unitary(matrix: Any, num_qubits: int) -> None:
    import numpy as np

    dim = 2**num_qubits
    if matrix.shape != (dim, dim):
        raise ValueError(
            lmsg(
                "core.gates.custom.09",
                num_qubits=num_qubits,
                dim=dim,
                v=matrix.shape[0],
                v2=matrix.shape[1],
            )
        )
    error = float(np.abs(matrix.conj().T @ matrix - np.eye(dim)).max())
    if error > UNITARY_TOLERANCE:
        raise ValueError(
            lmsg("core.gates.custom.10", error=error, UNITARY_TOLERANCE=UNITARY_TOLERANCE)
        )


# ── 矩陣的文字輸入（LaTeX 優先）──────────────────────
_ENV = re.compile(r"\\begin\{(?P<env>[A-Za-z]+\*?)\}(?P<body>.*?)\\end\{(?P=env)\}", re.DOTALL)
_MATRIX_ENVS = frozenset(
    {"matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix", "smallmatrix", "array"}
)


def parse_complex(text: str) -> complex:
    r"""解析一個複數元素：LaTeX 或一般寫法都可以，例如 `\frac{1+i}{\sqrt{2}}`、`e^{i\pi/4}`、
    `-i`、`0.5i`、`1/sqrt(2)`。虛數單位寫 i（或 j）。交給 core.expr 的白名單解析器，不使用 eval。"""
    try:
        return evaluate_complex(text)
    except ExprError as exc:
        raise ValueError(str(exc)) from exc


def _latex_rows(text: str) -> list[list[str]] | None:
    r"""LaTeX 矩陣（\begin{pmatrix} a & b \\ c & d \end{pmatrix} 等）→ 元素文字的二維清單；
    不是 LaTeX 矩陣就回傳 None。"""
    s = text.strip().strip("$").strip()
    if not (_ENV.search(s) or "&" in s or "\\\\" in s):
        return None
    m = _ENV.search(s)
    if m is not None:
        if m.group("env").rstrip("*") not in _MATRIX_ENVS:
            raise ValueError(lmsg("core.gates.custom.11", v=m.group("env")))
        s = m.group("body")
        if m.group("env") == "array":  # \begin{array}{cc} … 要去掉欄位格式
            s = re.sub(r"^\s*\{[^{}]*\}", "", s)
    s = s.replace("\\hline", "")
    rows = [r for r in (row.strip() for row in re.split(r"\\\\", s)) if r]
    if not rows:
        raise ValueError(lmsg("core.gates.custom.12"))
    return [[cell.strip() for cell in row.split("&")] for row in rows]


def parse_matrix(text: str) -> Any:
    r"""矩陣文字 → numpy 陣列。

    建議用 LaTeX：`\begin{pmatrix} a & b \\ c & d \end{pmatrix}`（pmatrix、bmatrix、matrix 都可以，
    也可以只寫 `a & b \\ c & d`）。也接受一般寫法：每行一列，元素用空白或逗號分開。
    """
    import numpy as np

    rows = _latex_rows(text)
    if rows is None:
        lines = [line for line in text.replace(";", "\n").splitlines() if line.strip()]
        if not lines:
            raise ValueError(lmsg("core.gates.custom.13"))
        rows = [[c for c in re.split(r"[,\s]+", line.strip()) if c] for line in lines]
    parsed = [[parse_complex(cell) for cell in row] for row in rows]
    if len({len(r) for r in parsed}) != 1:
        raise ValueError(lmsg("core.gates.custom.14"))
    return np.array(parsed, dtype=complex)


def matrix_to_definition(matrix: Any) -> dict[str, Any]:
    import numpy as np

    dim = matrix.shape[0]
    n = int(np.log2(dim)) if dim > 0 else 0
    if matrix.shape[0] != matrix.shape[1] or 2**n != dim:
        raise ValueError(lmsg("core.gates.custom.15"))
    check_unitary(matrix, n)
    return {
        "kind": "matrix",
        "num_qubits": n,
        "matrix": [[[float(z.real), float(z.imag)] for z in row] for row in matrix],
    }


def matrix_from_definition(definition: dict[str, Any]) -> Any:
    import numpy as np

    rows = definition["matrix"]
    return np.array([[complex(re, im) for re, im in row] for row in rows], dtype=complex)


# ── 轉成 Qiskit ──────────────────────────────────────
def build_instruction(name: str, definition: dict[str, Any]) -> Any:
    """自訂閘 → Qiskit 的 Gate。複合閘保留內部結構（QASM 匯出會寫成 gate 定義）。"""
    kind = definition["kind"]
    n = int(definition["num_qubits"])
    if kind == "matrix":
        from qiskit.circuit.library import UnitaryGate

        return UnitaryGate(matrix_from_definition(definition), label=name)
    from qiskit import QuantumCircuit

    body = QuantumCircuit(n, name=name)
    for item in definition["operations"]:
        spec = GATES.get(str(item["gate"]))
        qubits = [int(q) for q in item["qubits"]]
        values = [evaluate(str(t), {}) for t in item.get("params", ())]
        body.append(spec.instruction(values, num_qubits=len(qubits)), qubits)
    return body.to_gate(label=name)
