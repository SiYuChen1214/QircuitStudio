"""自旋鏈與自訂 Pauli 哈密頓量。

使用者寫的 Pauli 字串最左邊是 q0（介面順序）；`preview_terms` 回傳的是 Qiskit 的字串（最右邊是 q0），
要顯示時用 `bitorder.pauli_to_display`。"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from qcs.core.analysis.pauli_expr import MAX_TEXT, parse_terms
from qcs.core.expr import to_python
from qcs.core.messages import lmsg

if TYPE_CHECKING:
    from qiskit.quantum_info import SparsePauliOp

MAX_QUBITS = 16
# VQE 只需要 Pauli 和，不計算精確解時可要求更多位元；專案與精確解仍用上限 16。
MAX_OPERATOR_QUBITS = 18
MODELS = ("transverse", "cluster", "longitudinal", "custom")


@dataclass(frozen=True)
class HamiltonianSpec:
    kind: str = "transverse"
    qubits: int = 4
    J: float = 1.0
    h: float = 1.0
    g: float = 1.0
    periodic: bool = False
    expression: str = "-Z_0 Z_1 - 0.5 X_0"


def _normalise(expression: str, qubits: int) -> str:
    if len(expression) > MAX_TEXT:
        raise ValueError(lmsg("core.analysis.pauli_expr.17", MAX_TEXT=MAX_TEXT))
    text = expression.strip().replace("−", "-")
    indexed = r"([IXYZ])_(?:\{(\d+)\}|(\d+))"
    pattern = re.compile(indexed)
    # 先合併站點算符，再使用共用的 LaTeX 算式轉換。
    # index 位置的花括號不是係數括號，順序不能反過來。
    if pattern.search(text):
        text = text.replace(r"\,", " ").replace(r"\cdot", "*").replace(r"\times", "*")

        def convert_word(match: re.Match[str]) -> str:
            sites: dict[int, str] = {}
            for pauli, braced, plain in pattern.findall(match[0]):
                i = int(braced or plain)
                if i >= qubits or i in sites:
                    raise ValueError(lmsg("physics.error.site", site=i))
                sites[i] = pauli
            # 寫成介面順序（最左邊是 q0），之後 parse_terms 再轉成 Qiskit 慣例
            return "".join(sites.get(i, "I") for i in range(qubits))

        word = rf"{indexed}(?:\s*(?:\*\s*)?{indexed})*"
        text = re.sub(word, convert_word, text)
        text = re.sub(r"(?<=[\d.)])\s*(?=[IXYZ])", "*", text)
        text = re.sub(r"(?<=pi)\s*(?=[IXYZ])", "*", text)
    try:
        return to_python(text) if any(symbol in text for symbol in "\\{}") else text
    except RecursionError as exc:
        raise ValueError(lmsg("core.analysis.pauli_expr.23")) from exc


def validate_spec(spec: HamiltonianSpec, *, parse: bool = True, limit: int = MAX_QUBITS) -> None:
    if type(limit) is not int or not 1 <= limit <= MAX_OPERATOR_QUBITS:
        raise ValueError(lmsg("physics.error.size", limit=MAX_OPERATOR_QUBITS))
    if (
        spec.kind not in MODELS
        or type(spec.qubits) is not int
        or not 1 <= spec.qubits <= limit
        or type(spec.periodic) is not bool
        or not isinstance(spec.expression, str)
    ):
        raise ValueError(lmsg("physics.error.spec", limit=limit))
    if len(spec.expression) > MAX_TEXT:
        raise ValueError(lmsg("core.analysis.pauli_expr.17", MAX_TEXT=MAX_TEXT))
    if not all(
        type(value) in (float, int) and math.isfinite(value) for value in (spec.J, spec.h, spec.g)
    ):
        raise ValueError(lmsg("physics.error.coeff"))
    if parse and spec.kind == "custom":
        parse_terms(_normalise(spec.expression, spec.qubits), spec.qubits)


def spec_from_dict(data: dict) -> HamiltonianSpec:
    try:
        spec = HamiltonianSpec(**data)
    except TypeError as exc:
        raise ValueError(lmsg("physics.error.spec", limit=MAX_QUBITS)) from exc
    validate_spec(spec)
    return spec


def spec_to_dict(spec: HamiltonianSpec) -> dict:
    return asdict(spec)


def _bonds(n: int, periodic: bool) -> list[tuple[int, int]]:
    pairs = [(i, i + 1) for i in range(n - 1)]
    if periodic and n > 2:
        pairs.append((n - 1, 0))
    return pairs


def transverse_ising(
    qubits: int,
    J: float = 1.0,  # noqa: N803 - 物理量 J 與 HamiltonianSpec 的參數同名
    h: float = 1.0,
    *,
    periodic: bool = False,
) -> SparsePauliOp:
    return build_hamiltonian(HamiltonianSpec("transverse", qubits, J, h, periodic=periodic))


def preview_terms(spec: HamiltonianSpec, *, limit: int = MAX_QUBITS) -> list[tuple[str, float]]:
    # 輸入預覽在介面執行，不必為了列字串而先載入 Qiskit。
    validate_spec(spec, parse=False, limit=limit)
    n = spec.qubits
    if spec.kind == "custom":
        return [(t.label, t.coeff) for t in parse_terms(_normalise(spec.expression, n), n)]

    # Huang–Yang Eq. (1) 寫成 XX + Z + XZX，預設 K=1。
    # https://arxiv.org/html/2607.25345v2#S2.SS1
    bond, field = ("XX", "Z") if spec.kind == "cluster" else ("ZZ", "X")
    terms = [(bond, [i, j], -spec.J) for i, j in _bonds(n, spec.periodic)]
    terms += [(field, [i], -spec.h) for i in range(n)]
    if spec.kind == "longitudinal":
        # Lin–Huang Eq. (2)–(3)，此處為靜態 H_J+H_x；不是 Floquet 驅動。
        # https://arxiv.org/html/2607.00381v1#S2.SS1
        terms += [("Z", [i], -spec.g) for i in range(n)]
    elif spec.kind == "cluster" and n >= 3:
        centers = range(n) if spec.periodic else range(1, n - 1)
        terms += [("XZX", [(i - 1) % n, i, (i + 1) % n], -spec.g) for i in centers]
    words = []
    for word, sites, coeff in terms:
        if coeff != 0:
            label = ["I"] * n
            for pauli, site in zip(word, sites, strict=True):
                label[n - 1 - site] = pauli
            words.append(("".join(label), coeff))
    return words or [("I" * n, 0.0)]


def build_hamiltonian(spec: HamiltonianSpec, *, limit: int = MAX_QUBITS) -> SparsePauliOp:
    from qiskit.quantum_info import SparsePauliOp

    return SparsePauliOp.from_list(preview_terms(spec, limit=limit))
