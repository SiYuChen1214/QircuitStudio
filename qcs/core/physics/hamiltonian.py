"""自旋鏈與自訂 Pauli 哈密頓量。

使用者寫的 Pauli 字串最左邊是 q0（介面順序）；`preview_terms` 回傳的是 Qiskit 的字串（最右邊是 q0），
要顯示時用 `bitorder.pauli_to_display`。"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from qcs.core.analysis.pauli_expr import MAX_TEXT, Term, parse_terms
from qcs.core.expr import to_plain
from qcs.core.messages import lmsg
from qcs.core.traced_text import TracedText

if TYPE_CHECKING:
    from qiskit.quantum_info import SparsePauliOp

MAX_QUBITS = 16
# VQE 只需要 Pauli 和，不計算精確解時可要求更多位元；精確解仍用上限 16。
MAX_OPERATOR_QUBITS = 18
# MPS 時間演化不展開完整 2ⁿ 狀態向量，可支援大系統自旋鏈（例如 n = 100）。
MAX_MPS_QUBITS = 256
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


def expand_sites(expression: str, qubits: int) -> str:
    """把 `Z_0 Z_2` 換成每個位元一個字母的 `ZIZ…`（最左邊是 q0）。LaTeX 係數維持原樣。"""
    return _expand_sites(expression, qubits).text


def _expand_sites(expression: str, qubits: int) -> TracedText:
    if len(expression) > MAX_TEXT:
        raise ValueError(lmsg("core.analysis.pauli_expr.17", MAX_TEXT=MAX_TEXT))
    text = TracedText(expression).strip().replace("−", "-")
    indexed = r"([IXYZ])_(?:\{(\d+)\}|(\d+))"
    pattern = re.compile(indexed)
    # 先合併站點算符，再使用共用的 LaTeX 算式轉換。
    # index 位置的花括號不是係數括號，順序不能反過來。
    if pattern.search(text.text):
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
        text = text.sub(word, convert_word)
        text = text.sub(r"(?<=[\d.)])\s*(?=[IXYZ])", "*")
        text = text.sub(r"(?<=pi)\s*(?=[IXYZ])", "*")
    return text


@lru_cache(maxsize=1)  # 每按一個鍵，預覽和存進模型各要一次同樣的結果
def _custom_terms(expression: str, qubits: int) -> tuple[Term, ...]:
    text = _expand_sites(expression, qubits)
    if any(symbol in text.text for symbol in "\\{}"):
        try:
            text = to_plain(text)
        except RecursionError as exc:
            raise ValueError(lmsg("core.analysis.pauli_expr.23")) from exc
    text = text.strip()
    # 展開後每一項都有 qubits 個字母：不能再用同一個上限量（使用者打的字在 _expand_sites 檢查過了），
    # 錯誤的位置也要換回使用者打的第幾個字
    return tuple(parse_terms(text.text, qubits, max_text=None, locate=text.source))


def validate_spec(spec: HamiltonianSpec, *, parse: bool = True, limit: int = MAX_QUBITS) -> None:
    if type(limit) is not int or not 1 <= limit <= MAX_MPS_QUBITS:
        raise ValueError(lmsg("physics.error.size", limit=MAX_MPS_QUBITS))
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
        _custom_terms(spec.expression, spec.qubits)


def spec_from_dict(data: dict, *, limit: int = MAX_QUBITS) -> HamiltonianSpec:
    try:
        spec = HamiltonianSpec(**data)
    except TypeError as exc:
        raise ValueError(lmsg("physics.error.spec", limit=limit)) from exc
    validate_spec(spec, limit=limit)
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


def local_terms(
    spec: HamiltonianSpec, *, limit: int = MAX_MPS_QUBITS
) -> list[tuple[str, tuple[int, ...], float]]:
    """回傳局域 Pauli 項 `(pauli_word, sites, coeff)`，不展開長度 n 的字串。

    `sites` 使用 0 起始的量子位元索引（0＝q0），`pauli_word[k]` 作用在 `sites[k]`。
    供大系統 MPS 時間演化與局域期望值直接重用。"""
    validate_spec(spec, parse=False, limit=limit)
    n = spec.qubits
    if spec.kind == "custom":
        out: list[tuple[str, tuple[int, ...], float]] = []
        for term in _custom_terms(spec.expression, n):
            if term.coeff == 0:
                continue
            sites: list[int] = []
            word: list[str] = []
            for i in range(n):
                ch = term.label[n - 1 - i]
                if ch != "I":
                    sites.append(i)
                    word.append(ch)
            out.append(("".join(word), tuple(sites), float(term.coeff)))
        return out

    # Huang–Yang Eq. (1) 寫成 XX + Z + XZX，預設 K=1。
    # https://arxiv.org/html/2607.25345v2#S2.SS1
    bond, field = ("XX", "Z") if spec.kind == "cluster" else ("ZZ", "X")
    raw: list[tuple[str, tuple[int, ...], float]] = []
    if spec.J != 0:
        raw += [(bond, (i, j), float(-spec.J)) for i, j in _bonds(n, spec.periodic)]
    if spec.h != 0:
        raw += [(field, (i,), float(-spec.h)) for i in range(n)]
    if spec.kind == "longitudinal" and spec.g != 0:
        # Lin–Huang Eq. (2)–(3)，此處為靜態 H_J+H_x；不是 Floquet 驅動。
        # https://arxiv.org/html/2607.00381v1#S2.SS1
        raw += [("Z", (i,), float(-spec.g)) for i in range(n)]
    elif spec.kind == "cluster" and n >= 3 and spec.g != 0:
        centers = range(n) if spec.periodic else range(1, n - 1)
        raw += [("XZX", ((i - 1) % n, i, (i + 1) % n), float(-spec.g)) for i in centers]
    return raw


def preview_terms(spec: HamiltonianSpec, *, limit: int = MAX_QUBITS) -> list[tuple[str, float]]:
    # 輸入預覽在介面執行，不必為了列字串而先載入 Qiskit。
    validate_spec(spec, parse=False, limit=limit)
    n = spec.qubits
    if spec.kind == "custom":
        return [(t.label, t.coeff) for t in _custom_terms(spec.expression, n)]

    words = []
    for word, sites, coeff in local_terms(spec, limit=limit):
        label = ["I"] * n
        for pauli, site in zip(word, sites, strict=True):
            label[n - 1 - site] = pauli
        words.append(("".join(label), coeff))
    return words or [("I" * n, 0.0)]


def build_hamiltonian(spec: HamiltonianSpec, *, limit: int = MAX_QUBITS) -> SparsePauliOp:
    from qiskit.quantum_info import SparsePauliOp

    return SparsePauliOp.from_list(preview_terms(spec, limit=limit))
