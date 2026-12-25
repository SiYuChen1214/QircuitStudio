"""Pauli 算式：把「ZZ」「0.5*XX + YY」「(1/2)*XZ - 0.25*II」這樣的文字讀成 Qiskit 的 SparsePauliOp。

文法（絕不使用 eval／exec，一個字元一個字元自己讀）：

    算式   := 項 (('+' | '-') 項)*
    項     := 因子 (('*' | '/') 因子)*
    因子   := 數字 | pi | sqrt(算式) | Pauli 字串 | '(' 算式 ')' | '-' 因子

- **Pauli 字串**由大寫的 I、X、Y、Z 組成，長度要等於位元數，**最左邊是 q0**（介面順序，
  見 `qcs.core.bitorder`）。例如 3 個位元的 "XIZ"：q0 做 X、q1 不動、q2 做 Z。
  讀進來之後一律轉成 Qiskit 的字串（最右邊是 q0），所以 `Term.label`、SparsePauliOp 都是 Qiskit 慣例；
  要顯示給使用者看，用 `bitorder.pauli_to_display`。
- 係數可以是數字、分數（1/2）、pi、sqrt(2)、括號算式；一個項裡只能有「一個」Pauli 字串
  （不能把兩個 Pauli 字串相乘，因為會冒出虛數相位，期望值就不再是實數）。
- 係數一律是實數，所以結果是 Hermitian 運算子，期望值一定是實數。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from qcs.core import bitorder
from qcs.core.messages import lmsg

if TYPE_CHECKING:
    from qiskit.quantum_info import SparsePauliOp

MAX_TEXT = 2000  # 算式最長幾個字（防止貼進一大段東西把介面卡住）
MAX_TERMS = 4096


class PauliExprError(ValueError):
    """算式讀不懂。訊息是白話，會標出出問題的位置。"""


@dataclass(frozen=True)
class Term:
    coeff: float
    label: str  # Qiskit 的 Pauli 字串（最右邊是 q0；使用者輸入的最左邊是 q0）


# ── 詞彙 ───────────────────────────────────────────────
def _tokenize(text: str, locate: Callable[[int], int]) -> list[tuple[str, str, int]]:
    """（種類, 內容, 位置）。種類：num、pauli、name、op、lparen、rparen。"""
    tokens: list[tuple[str, str, int]] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch.isdigit() or ch == ".":
            j = i
            while j < n and (text[j].isdigit() or text[j] == "."):
                j += 1
            if (
                j < n
                and text[j] in "eE"
                and j + 1 < n
                and (text[j + 1].isdigit() or text[j + 1] in "+-")
            ):
                k = j + 1
                if text[k] in "+-":
                    k += 1
                if k < n and text[k].isdigit():  # 1e-3 這種科學記號
                    while k < n and text[k].isdigit():
                        k += 1
                    j = k
            tokens.append(("num", text[i:j], i))
            i = j
        elif ch.isalpha():
            j = i
            while j < n and text[j].isalpha():
                j += 1
            word = text[i:j]
            tokens.append(("pauli" if set(word) <= set("IXYZ") else "name", word, i))
            i = j
        elif ch in "+-*/":
            tokens.append(("op", ch, i))
            i += 1
        elif ch == "(":
            tokens.append(("lparen", ch, i))
            i += 1
        elif ch == ")":
            tokens.append(("rparen", ch, i))
            i += 1
        else:
            raise PauliExprError(lmsg("core.analysis.pauli_expr.01", v=locate(i) + 1, ch=ch))
    return tokens


# ── 值：純量，或「Pauli 項的清單」 ─────────────────────────
class _Op:
    """一串 (係數, Pauli 字串) 的和。"""

    def __init__(self, terms: list[Term]) -> None:
        self.terms = terms

    def scaled(self, k: float) -> _Op:
        return _Op([Term(t.coeff * k, t.label) for t in self.terms])


class _Parser:
    def __init__(self, text: str, num_qubits: int, locate: Callable[[int], int]) -> None:
        self.text = text
        self.n = num_qubits
        self.locate = locate
        self.tokens = _tokenize(text, locate)
        self.pos = 0

    # 基本操作
    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self):
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def fail(self, message: str, token=None):
        where = ""
        if token is not None:
            where = lmsg("core.analysis.pauli_expr.02", v=self.locate(token[2]) + 1)
        raise PauliExprError(f"{message}{where}")

    # 文法
    def expression(self):
        value = self.term()
        while (token := self.peek()) and token[0] == "op" and token[1] in "+-":
            self.take()
            right = self.term()
            sign = 1.0 if token[1] == "+" else -1.0
            value = self.add(value, right, sign, token)
        return value

    def term(self):
        value = self.factor()
        while (token := self.peek()) and token[0] == "op" and token[1] in "*/":
            self.take()
            right = self.factor()
            value = (
                self.mul(value, right, token) if token[1] == "*" else self.div(value, right, token)
            )
        return value

    def factor(self):
        token = self.peek()
        if token is None:
            self.fail(lmsg("core.analysis.pauli_expr.03"))
        kind, text, _pos = token
        if kind == "op" and text == "-":
            self.take()
            value = self.factor()
            return -value if isinstance(value, float) else value.scaled(-1.0)
        if kind == "op" and text == "+":
            self.take()
            return self.factor()
        if kind == "num":
            self.take()
            try:
                value = float(text)
            except ValueError:
                self.fail(lmsg("core.analysis.pauli_expr.04", text=text), token)
            if not math.isfinite(value):
                self.fail(lmsg("core.analysis.pauli_expr.22"), token)
            return value
        if kind == "pauli":
            self.take()
            if len(text) != self.n:
                self.fail(
                    lmsg("core.analysis.pauli_expr.05", text=text, text2=len(text), n=self.n),
                    token,
                )
            return _Op([Term(1.0, bitorder.pauli_from_display(text))])
        if kind == "name":
            self.take()
            if text == "pi":
                return math.pi
            if text == "sqrt":
                inner = self.parenthesized()
                if not isinstance(inner, float):
                    self.fail(lmsg("core.analysis.pauli_expr.06"), token)
                if inner < 0:
                    self.fail(lmsg("core.analysis.pauli_expr.07"), token)
                return math.sqrt(inner)
            self.fail(
                lmsg("core.analysis.pauli_expr.08", text=text),
                token,
            )
        if kind == "lparen":
            return self.parenthesized()
        self.fail(lmsg("core.analysis.pauli_expr.09", text=text), token)

    def parenthesized(self):
        token = self.peek()
        if token is None or token[0] != "lparen":
            self.fail(lmsg("core.analysis.pauli_expr.10"), token)
        self.take()
        value = self.expression()
        closing = self.peek()
        if closing is None or closing[0] != "rparen":
            self.fail(lmsg("core.analysis.pauli_expr.11"), closing)
        self.take()
        return value

    # 運算
    def add(self, a, b, sign, token):
        if isinstance(a, float) != isinstance(b, float):
            self.fail(lmsg("core.analysis.pauli_expr.12"), token)
        if isinstance(a, float):
            return a + sign * b
        return _Op([*a.terms, *b.scaled(sign).terms])

    def mul(self, a, b, token):
        if isinstance(a, float) and isinstance(b, float):
            return a * b
        if isinstance(a, _Op) and isinstance(b, _Op):
            self.fail(
                lmsg("core.analysis.pauli_expr.13"),
                token,
            )
        scalar, op = (a, b) if isinstance(a, float) else (b, a)
        return op.scaled(scalar)

    def div(self, a, b, token):
        if not isinstance(b, float):
            self.fail(lmsg("core.analysis.pauli_expr.14"), token)
        if b == 0:
            self.fail(lmsg("core.analysis.pauli_expr.15"), token)
        return a / b if isinstance(a, float) else a.scaled(1.0 / b)


def parse_terms(
    text: str,
    num_qubits: int,
    *,
    max_text: int | None = MAX_TEXT,
    locate: Callable[[int], int] = lambda i: i,
) -> list[Term]:
    """把算式展開成（係數, Pauli 字串）的清單，相同的 Pauli 字串係數會合併。

    `max_text` 限制的是使用者打的字。傳進來的不是原文、而且原文已經檢查過長度時，用 None。
    `locate` 用在傳進來的不是原文時：把去掉頭尾空白後的第幾個字（從 0 數）換成原文的第幾個字，
    錯誤訊息才會指對地方。
    """
    text = text.strip()
    if not text:
        raise PauliExprError(lmsg("core.analysis.pauli_expr.16"))
    if max_text is not None and len(text) > max_text:
        raise PauliExprError(lmsg("core.analysis.pauli_expr.17", MAX_TEXT=max_text))
    if num_qubits < 1:
        raise PauliExprError(lmsg("core.analysis.pauli_expr.18"))
    parser = _Parser(text, num_qubits, locate)
    try:
        value = parser.expression()
    except RecursionError as exc:
        raise PauliExprError(lmsg("core.analysis.pauli_expr.23")) from exc
    if parser.peek() is not None:
        parser.fail(lmsg("core.analysis.pauli_expr.19"), parser.peek())
    if isinstance(value, float):
        raise PauliExprError(lmsg("core.analysis.pauli_expr.20"))
    grouped: dict[str, list[float]] = {}
    for term in value.terms:
        grouped.setdefault(term.label, []).append(term.coeff)
    try:
        merged = {label: math.fsum(coeffs) for label, coeffs in grouped.items()}
    except (ValueError, OverflowError) as exc:
        raise PauliExprError(lmsg("core.analysis.pauli_expr.22")) from exc
    if not all(math.isfinite(c) for c in merged.values()):
        raise PauliExprError(lmsg("core.analysis.pauli_expr.22"))
    if len(merged) > MAX_TERMS:
        raise PauliExprError(lmsg("core.analysis.pauli_expr.21", MAX_TERMS=MAX_TERMS))
    return [Term(coeff, label) for label, coeff in merged.items()]


def parse_pauli_expression(text: str, num_qubits: int) -> SparsePauliOp:
    """文字 → SparsePauliOp。讀不懂就丟 PauliExprError（白話）。"""
    from qiskit.quantum_info import SparsePauliOp

    terms = parse_terms(text, num_qubits)
    return SparsePauliOp([t.label for t in terms], coeffs=[t.coeff for t in terms])


@dataclass(frozen=True)
class PauliExpectation:
    """一個算式的期望值，以及每一項各自的貢獻（讓使用者看得出哪一項最大）。"""

    value: float
    variance: float  # ⟨O²⟩ − ⟨O⟩²
    terms: tuple[tuple[float, str, float], ...]  # （係數, Qiskit 的 Pauli 字串, 這一項的 ⟨P⟩）

    @property
    def std(self) -> float:
        return math.sqrt(max(self.variance, 0.0))


def _centered_matrix(words: list[tuple[str, float]]):
    from qiskit.quantum_info import SparsePauliOp

    def native(terms):
        return SparsePauliOp.from_list(terms).to_matrix(sparse=True, force_serial=True)

    if len(words) < 3:
        return native(words)

    # Equal X/Y masks map each column to the same row. Different masks
    # cannot collide, so only recompute groups with risky sums.
    groups: dict[int, list[tuple[str, float]]] = {}
    for label, coeff in words:
        if coeff:
            flip = int("".join("1" if p in "XY" else "0" for p in label), 2)
            groups.setdefault(flip, []).append((label, coeff))

    regular = []
    risky = {}
    for flip, terms in groups.items():
        if len(terms) < 3:
            regular.extend(terms)
            continue
        real, imag = [], []
        for label, coeff in terms:
            z = int("".join("1" if p in "ZY" else "0" for p in label), 2)
            y = label.count("Y") % 4
            (imag if y & 1 else real).append((z, -coeff if y >= 2 else coeff))
        # A single binary addition is already correctly rounded. Three terms
        # can lose a small residual even with similar coefficient magnitudes.
        if len(real) >= 3 or len(imag) >= 3:
            risky[flip] = (real, imag)
        else:
            regular.extend(terms)
    if not risky:
        return native(words)

    import numpy as np
    from scipy.sparse import csc_matrix

    # P|j> = i**#Y * (-1)**popcount(j & z) |j xor flip>.
    def component(axis, j):
        return math.fsum(-c if (j & z).bit_count() & 1 else c for z, c in axis)

    size = 1 << len(words[0][0])
    width = len(risky)
    columns = np.arange(size)
    rows = columns[:, None] ^ np.array(list(risky))
    data = np.empty((size, width), dtype=complex)
    for k, (real, imag) in enumerate(risky.values()):
        # Unused bits never change a group's phase.
        used = 0
        for mask, _ in real + imag:
            used |= mask
        if (1 << used.bit_count()) * 4 <= size:
            keys, inverse = np.unique(columns & used, return_inverse=True)
            values = [complex(component(real, j), component(imag, j)) for j in keys.tolist()]
            data[:, k] = np.asarray(values)[inverse]
        else:
            for j in range(size):
                data[j, k] = complex(component(real, j), component(imag, j))
    ptr = np.arange(size + 1) * width
    stable = csc_matrix((data.ravel(), rows.ravel(), ptr), shape=(size, size)).tocsr()
    stable.eliminate_zeros()
    return native(regular) + stable if regular else stable


def pauli_expectation(state, text: str, num_qubits: int) -> PauliExpectation:
    """算式在這個態（Statevector／DensityMatrix／numpy 陣列）上的期望值。"""
    import numpy as np
    from qiskit.quantum_info import DensityMatrix, SparsePauliOp, Statevector

    if isinstance(state, np.ndarray):
        state = DensityMatrix(state) if state.ndim == 2 else Statevector(state)
    terms = parse_terms(text, num_qubits)
    parts = tuple(
        (t.coeff, t.label, float(np.real(state.expectation_value(SparsePauliOp(t.label)))))
        for t in terms
    )
    # 常數平移不改變變異數。先拿掉 I，再算中心矩，避免大常數淹沒微小波動。
    identity = "I" * num_qubits
    active = [(label, c) for c, label, _ in parts if label != identity and c]
    try:
        value = math.fsum(c * mean for c, _, mean in parts)
        variance = 0.0
        if active:
            # A Pauli that acts as a scalar on the state's support contributes no
            # variance. Remove it before building the matrix so a large scalar
            # contribution cannot round away small fluctuations. The expectation
            # is only a prefilter; exact action, not a tolerance, decides removal.
            scalar_labels = set()
            for c, label, mean in parts:
                if not c or label == identity or abs(mean) < 1 - 1e-12:
                    continue
                pauli = SparsePauliOp(label).to_matrix(sparse=True, force_serial=True)
                sign = 1 if mean > 0 else -1
                image = pauli @ state.data
                if sign == -1:
                    image *= -1
                if np.array_equal(image, state.data):
                    scalar_labels.add(label)
                del image, pauli
            active = [(label, c) for label, c in active if label not in scalar_labels]
        if active:
            active_labels = {label for label, _ in active}
            mean = math.fsum(c * v for c, label, v in parts if label in active_labels)
            with np.errstate(over="raise", invalid="raise"):
                # 先作用在態上，再取內積。先展開平方會在大項抵銷前丟失小項。
                # A = O − ⟨O⟩I，純態用 ‖Aψ‖²，混合態用 Tr(A·Aρ)。
                matrix = _centered_matrix([*active, (identity, -mean)])
                residual = matrix @ state.data
                if isinstance(state, Statevector):
                    variance = float(np.vdot(residual, residual).real)
                else:
                    variance = float(matrix.multiply(residual.T).sum().real)
    except (OverflowError, FloatingPointError, ValueError) as exc:
        raise PauliExprError(lmsg("core.analysis.pauli_expr.22")) from exc
    if not math.isfinite(value) or not math.isfinite(variance):
        raise PauliExprError(lmsg("core.analysis.pauli_expr.22"))
    return PauliExpectation(value=value, variance=max(0.0, variance), terms=parts)
