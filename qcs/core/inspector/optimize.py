r"""電路最佳化提示（階段 5f 第 3 批；不依賴 Qt）。

只**找出**可以簡化的地方，不自動改電路；要套用由使用者按，走 `Document.execute`，可以 Undo。

規則直接檢查 `CircuitModel`（不是從 Qiskit 轉譯後的結果對回原本的閘：那樣閘的對應會亂），
而且**很保守**：兩個閘要「在每一條共同的線上緊鄰」才算，中間隔著任何碰到這些位元的操作
（包含隔板、測量、重置、帶條件的閘）就不提示。為什麼不去判斷交換（commute）：
提示寧可少、不能錯，每一筆都保證「套用前後的 Operator 完全相同」（測試用 Qiskit 驗證）。

- 可抵消（cancel）：相鄰、作用在同一組位元的
  自逆閘（H·H、X·X、CX·CX、CZ·CZ、SWAP·SWAP、CCX·CCX …）或互逆閘（S·S†、T·T†、√X·√X†）。
- 可合併（merge）：相鄰、同位元的旋轉 RZ(a)·RZ(b) → RZ(a+b)（RX、RY、P、CRX、CRY、CRZ、CP、
  RXX、RYY、RZZ 同理）。合併後的參數是文字算式，之後照常由 `core.expr` 的白名單解析。

提示之間互不重疊，而且每一筆各自成立（單獨套用任何一筆，結果都和原電路等價）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from qcs.core import expr
from qcs.core.inspector.timeline import execution_order
from qcs.core.messages import lmsg
from qcs.core.model import CircuitModel

CANCEL = "cancel"
MERGE = "merge"

# 自己的逆（兩個一樣的相鄰閘互相抵消）
SELF_INVERSE = frozenset(
    {"h", "x", "y", "z", "cx", "cy", "cz", "ch", "swap", "ecr", "ccx", "cswap", "c3x", "mcx"}
)
# 互為逆的閘
INVERSE_OF = {"s": "sdg", "sdg": "s", "t": "tdg", "tdg": "t", "sx": "sxdg", "sxdg": "sx"}
# 同位元相鄰時，角度可以相加的旋轉閘
MERGEABLE = frozenset({"rx", "ry", "rz", "p", "crx", "cry", "crz", "cp", "rxx", "ryy", "rzz"})
# 對調位元順序後是同一個閘：比對位元時不分順序（其餘一律要求順序完全一樣）
SYMMETRIC = frozenset({"cz", "swap", "cp", "rxx", "ryy", "rzz"})


@dataclass(frozen=True)
class Hint:
    kind: str  # CANCEL／MERGE
    first: int  # 先做的閘（op id）
    second: int  # 後做的閘
    gate: str  # 先做的閘的代號（說明用）
    other: str  # 後做的閘的代號
    qubits: tuple[int, ...]  # 先做的閘的位元
    merged: str = ""  # MERGE：合併後的參數（算式文字）

    @property
    def op_ids(self) -> tuple[int, int]:
        return (self.first, self.second)


def _key(gate: str, qubits: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(sorted(qubits)) if gate in SYMMETRIC else qubits


def _const_angle(text: str) -> float | None:
    """不含自由變數的常數角度算式 → 數值，否則 None。"""
    try:
        if expr.free_names(text):
            return None
        return float(expr.evaluate(text, {}))
    except Exception:
        return None


def _format_angle(value: float) -> str:
    """只去掉無實質精度損失的尾數（例如 0.1+0.2 → 0.3）。"""
    if value == 0:
        return "0"
    short = format(value, ".12g")
    if abs(float(short) - value) <= min(math.ulp(value), 1e-15):
        return short
    return repr(value)


def _sum_params(a: str, b: str) -> str:
    """兩個角度的和（文字算式）。兩邊都是純數字就直接算並去浮點尾數，不然包括號相加。"""
    try:
        value = float(a) + float(b)
        if math.isfinite(value):
            return _format_angle(value)
        return f"({a})+({b})"
    except ValueError:
        return f"({a})+({b})"


def _relation(model: CircuitModel, a, b) -> Hint | None:
    if a.condition is not None or b.condition is not None:
        return None  # 帶條件的閘是否執行要看測量結果：不碰
    if (
        a.gate == b.gate
        and a.gate in SELF_INVERSE
        and _key(a.gate, a.qubits) == _key(b.gate, b.qubits)
    ):
        return Hint(CANCEL, a.id, b.id, a.gate, b.gate, a.qubits)
    if INVERSE_OF.get(a.gate) == b.gate and a.qubits == b.qubits:
        return Hint(CANCEL, a.id, b.id, a.gate, b.gate, a.qubits)
    if (
        a.gate == b.gate
        and a.gate in MERGEABLE
        and len(a.params) == 1
        and len(b.params) == 1
        and _key(a.gate, a.qubits) == _key(b.gate, b.qubits)
    ):
        va, vb = _const_angle(a.params[0]), _const_angle(b.params[0])
        if va is not None and vb is not None and va == -vb:
            return Hint(CANCEL, a.id, b.id, a.gate, b.gate, a.qubits)
        merged = _sum_params(a.params[0], b.params[0])
        if va is not None and vb is not None:
            # 兩個大角度各自旋轉後，不一定能用一個 binary64 角度無損表示其和。
            # 不提供有誤差的最佳化提示；亦避免超出有限數值／算式長度。
            combined = _const_angle(merged)
            if combined is None:
                return None
            try:
                if abs(math.fsum((va, vb, -combined))) > 1e-12:
                    return None
            except OverflowError:
                return None
        return Hint(MERGE, a.id, b.id, a.gate, b.gate, a.qubits, merged)
    return None


def find_hints(model: CircuitModel) -> list[Hint]:
    """電路裡所有可抵消、可合併的相鄰閘（依執行順序）。"""
    ops = [model.operations[i] for i in execution_order(model)]
    last: dict[int, int] = {}  # 位元 → 最後一個碰到它的操作（在 ops 裡的位置）
    used: set[int] = set()
    hints: list[Hint] = []
    for pos, op in enumerate(ops):
        previous = {last.get(q) for q in op.qubits}
        if len(previous) == 1 and None not in previous:
            (p,) = previous
            prior = ops[p]
            if p not in used and set(prior.qubits) == set(op.qubits):
                hint = _relation(model, prior, op)
                if hint is not None:
                    hints.append(hint)
                    used.update((p, pos))
        for q in op.qubits:
            last[q] = pos
    return hints


def _apply_raw(model: CircuitModel, hint: Hint) -> None:
    if hint.kind == CANCEL:
        model.operations = [op for op in model.operations if op.id not in hint.op_ids]
        return
    i = model.index_of(hint.first)
    model.validate_params(model.operations[i].gate, (hint.merged,))
    model.operations[i] = replace(model.operations[i], params=(hint.merged,))
    model.operations = [op for op in model.operations if op.id != hint.second]


def apply_hints(model: CircuitModel, hints: list[Hint]) -> None:
    """把一組提示套用到模型上（直接改 model；要可以 Undo 就包在 SnapshotEdit 裡）。

    套用前**對原本的電路**重新找一次：電路已經改了、有哪一筆不成立，就丟 ValueError，不亂改。
    這些提示互不重疊、各自成立，所以驗證一次之後直接依序套用就好（不能每套一筆就重新找：
    前一筆套用後會出現新的相鄰組合，讓還沒套用的提示被重新分組而看起來失效）。"""
    current = set(find_hints(model))
    if not hints or any(h not in current for h in hints):
        raise ValueError(lmsg("core.inspector.optimize.01"))
    for hint in hints:
        _apply_raw(model, hint)


def apply_hint(model: CircuitModel, hint: Hint) -> None:
    apply_hints(model, [hint])


def describe(hint: Hint, model: CircuitModel) -> str:
    """畫在清單上的說明，例如「H · H 可以抵消（q[0]）」。"""
    first, second = (model.spec(g) for g in (hint.gate, hint.other))
    names = [s.label if s is not None else g for s, g in ((first, hint.gate), (second, hint.other))]
    where = ",".join(model.qubit_label(q) for q in hint.qubits)
    if hint.kind == CANCEL:
        return lmsg("core.inspector.optimize.02", a=names[0], b=names[1], where=where)
    return lmsg("core.inspector.optimize.03", gate=names[0], merged=hint.merged, where=where)
