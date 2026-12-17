r"""逐步檢視的「檢查」：條件式斷點與量子態斷言（不依賴 Qt，也不使用 eval／exec）。

- **斷點**（播放時自動停下）有兩種：
  - 條件：一行文字，寫成「量 比較 數字」，例如 `P(|11\rangle) > 0.4`、`|r_0| < 0.5`、`S > 0.9`、`E_N >= 0.5`。
    量一律用**解析**值（由狀態算出，不是取樣）；數字用 `core.expr` 的白名單算式（`\frac{1}{2}` 也可以）。
    條件從「不成立」變成「成立」的那一步才停（邊緣觸發）：條件一直成立不會每一步都停，
    停下後再按播放也能繼續往下走。
  - 閘：停在某個閘執行完的那一步。用閘的編號（op id）當錨，電路編輯後仍然指到同一個閘。
- **斷言**：在某一步（同樣用 op id 當錨；None＝初始態）指定預期的態，算保真度，低於門檻就失敗。
  預期的態可以寫 `\frac{1}{\sqrt{2}}(|00\rangle+|11\rangle)`、`(|00>+|11>)/sqrt(2)`，或選參考態。

為什麼用「把每個 |…⟩ 代成 1 或 0 再各算一次」來解析態：算式對 |…⟩ 是線性的，
把第 k 個 |…⟩ 代成 1、其他代成 0 算出來的複數就是 |k⟩ 的振幅，完全重用 `evaluate_complex`
的白名單語法樹；再用「代成 2」與「全部代成 0」兩次檢查確認算式真的是線性的（擋掉 |0⟩|1⟩、1+|0⟩）。
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from qcs.core import bitorder
from qcs.core.expr import ExprError, evaluate, evaluate_complex
from qcs.core.inspector.entanglement import measure_state
from qcs.core.inspector.timeline import IDEAL, NOISY, Timeline
from qcs.core.messages import lmsg

KIND_CONDITION = "condition"
KIND_GATE = "gate"
STATES = (IDEAL, NOISY)  # 斷點／斷言看理想態還是雜訊態
EXPECTED_TEXT = "text"
EXPECTED_REF = "ref"
OPS = (">", ">=", "<", "<=")
TOLERANCE = 1e-9  # 「P > 0.5」遇到剛好 0.5 的態（浮點數算出 0.5000000000000001）不能亂觸發
DEFAULT_THRESHOLD = 0.99
MAX_ITEMS = 64
MAX_TEXT = 200

# ── 條件 ──────────────────────────────────────────────
PROB, RADIUS, ENTROPY, NEGATIVITY = "prob", "radius", "entropy", "negativity"
_OPERATOR = re.compile(r"^(.*)(>=|<=|≥|≤|\\geq|\\leq|\\ge|\\le|\\gt|\\lt|>|<)(.*)$", re.S)
_OP_NAMES = {
    ">=": ">=", "≥": ">=", "\\geq": ">=", "\\ge": ">=",
    "<=": "<=", "≤": "<=", "\\leq": "<=", "\\le": "<=",
    ">": ">", "\\gt": ">", "<": "<", "\\lt": "<",
}  # fmt: skip
_PROB = re.compile(r"^[Pp]\(\s*(?:\\ket\{\s*([01]+)\s*\}|\|?\s*([01]+)\s*(?:\\rangle|⟩|>)?)\s*\)$")
_RADIUS = re.compile(
    r"^\|?\s*\\?r\s*(?:_\{?\s*q?(\d+)\s*\}?|\(\s*q?(\d+)\s*\)|\[\s*q?(\d+)\s*\])\s*\|?$"
)
_ENTROPY = re.compile(r"^S(?:_\{?A\}?)?$")
_NEGATIVITY = re.compile(r"^E_\{?N\}?$")


@dataclass(frozen=True)
class Condition:
    kind: str  # PROB / RADIUS / ENTROPY / NEGATIVITY
    op: str  # OPS 其中之一
    value: float
    bits: str = ""  # PROB：使用者寫的位元字串（最左邊是 q0，見 qcs.core.bitorder）
    qubit: int = -1  # RADIUS


def parse_condition(text: str, num_qubits: int) -> Condition:
    """一行文字 → 條件。看不懂就丟 ValueError（白話訊息）。"""
    text = text.strip()
    if not text or len(text) > MAX_TEXT:
        raise ValueError(lmsg("core.inspector.checks.01"))
    found = _OPERATOR.match(text)
    if found is None:
        raise ValueError(lmsg("core.inspector.checks.01"))
    left, symbol, right = found.group(1).strip(), found.group(2), found.group(3).strip()
    op = _OP_NAMES[symbol]
    try:
        value = evaluate(right)
    except ExprError as exc:
        raise ValueError(lmsg("core.inspector.checks.02", detail=exc)) from exc
    if not math.isfinite(value):
        raise ValueError(lmsg("core.inspector.checks.02", detail=right))
    flat = left.replace(" ", "")
    if (m := _PROB.match(flat)) is not None:
        bits = m.group(1) or m.group(2)
        if len(bits) != num_qubits:
            raise ValueError(
                lmsg("core.inspector.checks.03", n=num_qubits, example="0" * num_qubits)
            )
        return Condition(PROB, op, value, bits=bits)
    if (m := _RADIUS.match(flat)) is not None:
        q = int(next(g for g in m.groups() if g is not None))
        if q >= num_qubits:
            raise ValueError(lmsg("core.inspector.checks.04", q=q, n=num_qubits))
        return Condition(RADIUS, op, value, qubit=q)
    if _ENTROPY.match(flat):
        return Condition(ENTROPY, op, value)
    if _NEGATIVITY.match(flat):
        return Condition(NEGATIVITY, op, value)
    raise ValueError(lmsg("core.inspector.checks.01"))


def holds(measured: float, op: str, threshold: float) -> bool:
    """比較（帶 TOLERANCE：剛好等於門檻的浮點誤差不算「超過」）。"""
    if op == ">":
        return measured > threshold + TOLERANCE
    if op == ">=":
        return measured >= threshold - TOLERANCE
    if op == "<":
        return measured < threshold - TOLERANCE
    return measured <= threshold + TOLERANCE


def condition_value(
    cond: Condition, tl: Timeline, step: int, kind: str, partition: Sequence[int]
) -> float | None:
    """這個條件的「量」在某一步的值；那一步沒有這種態（例如雜訊態沒算）就是 None。"""
    if not tl.available(step, kind):
        return None
    if cond.kind in (ENTROPY, NEGATIVITY):
        if not partition:  # 只有 1 個位元：沒有二分
            return None
        measured = measure_state(tl.state(step, kind), partition)
        return measured.entropy if cond.kind == ENTROPY else measured.negativity
    snap = tl.snapshot(step, kind)
    if snap is None:
        return None
    if cond.kind == PROB:
        return float(snap.probabilities[bitorder.index_of(cond.bits)])
    return float(np.linalg.norm(snap.bloch[cond.qubit]))


def describe_condition(cond: Condition) -> str:
    """畫在清單上的樣子（和使用者輸入的寫法無關，統一）。"""
    symbol = {">": ">", ">=": "≥", "<": "<", "<=": "≤"}[cond.op]
    if cond.kind == PROB:
        left = f"P(|{cond.bits}⟩)"
    elif cond.kind == RADIUS:
        left = f"|r_{cond.qubit}|"
    else:
        left = "S" if cond.kind == ENTROPY else "E_N"
    return f"{left} {symbol} {cond.value:g}"


# ── 預期的態 ──────────────────────────────────────────
_KET = re.compile(r"\\ket\{\s*([01]+)\s*\}|\|\s*([01]+)\s*(?:\\rangle|⟩|>)")


def parse_state(text: str, num_qubits: int) -> np.ndarray:
    r"""`|…⟩` 的線性組合 → 正規化的狀態向量（Qiskit 的索引）。

    `|01⟩` 的最左邊是 q0（介面順序）：q0 = 0、q1 = 1。"""
    text = text.strip()
    if not text or len(text) > MAX_TEXT * 2:
        raise ValueError(lmsg("core.inspector.checks.05"))
    kets = list(_KET.finditer(text))
    if not kets:
        raise ValueError(lmsg("core.inspector.checks.05"))
    for a, b in itertools.pairwise(
        kets
    ):  # 先查相乘：|0⟩|1⟩ 的錯誤是「不能相乘」，不是「位元數不對」
        if not text[a.end() : b.start()].strip():
            raise ValueError(lmsg("core.inspector.checks.07"))
    for k in kets:
        bits = k.group(1) or k.group(2)
        if len(bits) != num_qubits:
            raise ValueError(
                lmsg("core.inspector.checks.06", n=num_qubits, ket=k.group(0), got=len(bits))
            )

    def evaluate_with(values: list[complex]) -> complex:
        out, last = [], 0
        for k, v in zip(kets, values, strict=True):
            out.append(text[last : k.start()])
            out.append(f"({v.real!r})")  # 代入的值全是實數 0、1、2
            last = k.end()
        out.append(text[last:])
        try:
            return evaluate_complex("".join(out))
        except ExprError as exc:
            raise ValueError(lmsg("core.inspector.checks.08", detail=exc)) from exc

    m = len(kets)
    if abs(evaluate_with([0j] * m)) > 1e-12:
        raise ValueError(lmsg("core.inspector.checks.09"))
    vector = np.zeros(2**num_qubits, dtype=complex)
    for i, k in enumerate(kets):
        one = [0j] * m
        one[i] = 1 + 0j
        amplitude = evaluate_with(one)
        two = [0j] * m
        two[i] = 2 + 0j
        if abs(evaluate_with(two) - 2 * amplitude) > 1e-9:
            raise ValueError(lmsg("core.inspector.checks.07"))
        vector[bitorder.index_of(k.group(1) or k.group(2))] += amplitude
    # 全部一起代成 1 的結果要等於各自振幅的總和；不等就是 |…⟩ 被乘在一起（例如 |00⟩*|00⟩）
    if abs(evaluate_with([1 + 0j] * m) - vector.sum()) > 1e-9:
        raise ValueError(lmsg("core.inspector.checks.07"))
    norm = float(np.linalg.norm(vector))
    if norm < 1e-12:
        raise ValueError(lmsg("core.inspector.checks.10"))
    return vector / norm


# ── 資料 ──────────────────────────────────────────────
@dataclass
class Breakpoint:
    id: int
    kind: str  # KIND_CONDITION／KIND_GATE
    text: str = ""  # 條件的原文
    op_id: int | None = None  # 閘斷點：停在這個閘之後
    state: str = IDEAL
    enabled: bool = True


@dataclass
class Assertion:
    id: int
    op_id: int | None  # 這個閘執行完的那一步；None＝初始態
    expected_kind: str  # EXPECTED_TEXT／EXPECTED_REF
    expected: str  # 文字，或參考態的 id
    threshold: float = DEFAULT_THRESHOLD
    state: str = IDEAL
    enabled: bool = True


@dataclass
class InspectorData:
    """存進專案檔的逐步檢視資料（第 6 版新增的 `inspector` 欄位）。"""

    breakpoints: list[Breakpoint] = field(default_factory=list)
    assertions: list[Assertion] = field(default_factory=list)
    next_id: int = 1
    partition: list[int] | None = None  # 糾纏曲線的 A；None＝預設
    base_op: int | None = None  # 固定基準的基準步（閘的編號）；None＝初始態
    base_pinned: bool = False  # 有沒有設過基準
    pinned_kind: str = IDEAL

    def is_empty(self) -> bool:
        return not to_dict(self)  # 存檔時不會寫任何東西＝空的


def to_dict(data: InspectorData) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if data.breakpoints:
        out["breakpoints"] = [
            {"id": b.id, "kind": b.kind, "text": b.text, "op": b.op_id, "state": b.state,
             "enabled": b.enabled}
            for b in data.breakpoints
        ]  # fmt: skip
    if data.assertions:
        out["assertions"] = [
            {"id": a.id, "op": a.op_id, "expected_kind": a.expected_kind, "expected": a.expected,
             "threshold": a.threshold, "state": a.state, "enabled": a.enabled}
            for a in data.assertions
        ]  # fmt: skip
    if data.partition is not None:
        out["partition"] = list(data.partition)
    if data.base_pinned:
        out["base"] = {"op": data.base_op}
    if data.pinned_kind != IDEAL:
        out["pinned_kind"] = data.pinned_kind
    return out


def _bad(detail: str) -> ValueError:
    return ValueError(lmsg("core.inspector.checks.11", detail=detail))


def _int(value: Any, field_name: str) -> int:
    if type(value) is not int:
        raise _bad(field_name)
    return value


def _op_id(value: Any, field_name: str) -> int | None:
    return None if value is None else _int(value, field_name)


def _flag(value: Any, field_name: str) -> bool:
    if type(value) is not bool:
        raise _bad(field_name)
    return value


def _state(value: Any) -> str:
    if value not in STATES:
        raise _bad("state")
    return value


def from_dict(raw: Any) -> InspectorData:
    """存檔 → 資料。欄位不對一律丟 ValueError（讓開檔失敗並說清楚，不要悄悄丟掉使用者的斷言）。"""
    if raw is None:
        return InspectorData()
    if not isinstance(raw, dict):
        raise _bad("inspector")
    data = InspectorData()
    ids: set[int] = set()
    items = raw.get("breakpoints", [])
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValueError(lmsg("core.inspector.checks.12", limit=MAX_ITEMS))
    for b in items:
        if not isinstance(b, dict) or b.get("kind") not in (KIND_CONDITION, KIND_GATE):
            raise _bad("breakpoints")
        text = b.get("text", "")
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            raise _bad("text")
        item = Breakpoint(
            _int(b.get("id"), "id"), b["kind"], text, _op_id(b.get("op"), "op"),
            _state(b.get("state", IDEAL)), _flag(b.get("enabled", True), "enabled"),
        )  # fmt: skip
        if item.id in ids:
            raise _bad("id")
        ids.add(item.id)
        data.breakpoints.append(item)
    items = raw.get("assertions", [])
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValueError(lmsg("core.inspector.checks.12", limit=MAX_ITEMS))
    for a in items:
        if not isinstance(a, dict) or a.get("expected_kind") not in (EXPECTED_TEXT, EXPECTED_REF):
            raise _bad("assertions")
        expected, threshold = a.get("expected"), a.get("threshold", DEFAULT_THRESHOLD)
        if not isinstance(expected, str) or len(expected) > MAX_TEXT * 2:
            raise _bad("expected")
        if type(threshold) not in (int, float) or not 0 <= threshold <= 1:
            raise _bad("threshold")
        item = Assertion(
            _int(a.get("id"), "id"), _op_id(a.get("op"), "op"), a["expected_kind"], expected,
            float(threshold), _state(a.get("state", IDEAL)), _flag(a.get("enabled", True), "enabled"),
        )  # fmt: skip
        if item.id in ids:
            raise _bad("id")
        ids.add(item.id)
        data.assertions.append(item)
    data.next_id = 1 + max(ids, default=0)
    partition = raw.get("partition")
    if partition is not None:
        if not isinstance(partition, list) or not all(type(q) is int and q >= 0 for q in partition):
            raise _bad("partition")
        data.partition = list(partition)
    base = raw.get("base")
    if base is not None:
        if not isinstance(base, dict):
            raise _bad("base")
        data.base_pinned, data.base_op = True, _op_id(base.get("op"), "base")
    data.pinned_kind = _state(raw.get("pinned_kind", IDEAL))
    return data


# ── 斷點：播放時要不要在這一步停 ──────────────────────
def _condition_holds(
    bp: Breakpoint, cond: Condition, tl: Timeline, step: int, partition: Sequence[int]
) -> bool:
    measured = condition_value(cond, tl, step, bp.state, partition)
    return measured is not None and holds(measured, cond.op, cond.value)


def breakpoint_hits(
    items: Sequence[Breakpoint], tl: Timeline, step: int, partition: Sequence[int]
) -> list[Breakpoint]:
    """游標剛走到 `step`（從 step − 1 來）時，哪些斷點要停。

    條件斷點只在「前一步不成立、這一步成立」時觸發；寫不通的條件（位元數變了）、
    選了雜訊但這份時間軸沒有雜訊態的，一律不觸發（清單上會標示原因，見 `breakpoint_problem`）。"""
    hits: list[Breakpoint] = []
    for bp in items:
        if not bp.enabled:
            continue
        if bp.kind == KIND_GATE:
            if bp.op_id is not None and tl.step_of_op(bp.op_id) == step:
                hits.append(bp)
            continue
        try:
            cond = parse_condition(bp.text, tl.num_qubits)
        except ValueError:
            continue
        if _condition_holds(bp, cond, tl, step, partition) and not (
            step >= 1 and _condition_holds(bp, cond, tl, step - 1, partition)
        ):
            hits.append(bp)
    return hits


def breakpoint_problem(bp: Breakpoint, tl: Timeline | None, num_qubits: int) -> str | None:
    """這個斷點現在為什麼不會觸發：invalid（條件寫不通）、missing（閘被刪了）、no_noisy；沒問題＝None。"""
    if bp.kind == KIND_CONDITION:
        try:
            parse_condition(bp.text, num_qubits)
        except ValueError:
            return "invalid"
    elif tl is not None and (bp.op_id is None or tl.step_of_op(bp.op_id) is None):
        return "missing"
    if bp.state == NOISY and tl is not None and not tl.has_noisy:
        return "no_noisy"
    return None


def describe_breakpoint(bp: Breakpoint, tl: Timeline | None, num_qubits: int) -> str:
    if bp.kind == KIND_GATE:
        step = tl.step_of_op(bp.op_id) if tl is not None and bp.op_id is not None else None
        return lmsg("core.inspector.checks.13", step=step if step is not None else "?")
    try:
        return describe_condition(parse_condition(bp.text, num_qubits))
    except ValueError:
        return bp.text.strip()


# ── 斷言 ──────────────────────────────────────────────
@dataclass(frozen=True)
class AssertionResult:
    step: int | None  # 在第幾步檢查（閘不見了就是 None）
    fidelity: float | None
    passed: bool | None  # None＝沒辦法檢查（reason 說明）
    reason: str | None  # missing（閘被刪了）、no_noisy、bad_state；正常＝None


def expected_vector(a: Assertion, num_qubits: int) -> np.ndarray:
    if a.expected_kind == EXPECTED_REF:
        from qcs.core.analysis.reference import reference_state

        return np.asarray(reference_state(a.expected, num_qubits).data, dtype=complex)
    return parse_state(a.expected, num_qubits)


def check_assertion(a: Assertion, tl: Timeline) -> AssertionResult:
    from qiskit.quantum_info import DensityMatrix, Statevector, state_fidelity

    step = 0 if a.op_id is None else tl.step_of_op(a.op_id)
    if step is None:
        return AssertionResult(None, None, None, "missing")
    if a.state == NOISY and not tl.has_noisy:
        return AssertionResult(step, None, None, "no_noisy")
    if not tl.available(step, a.state):
        return AssertionResult(step, None, None, "no_noisy")
    try:
        expected = expected_vector(a, tl.num_qubits)
    except Exception:  # 參考態在這個位元數不存在、文字寫壞：都當成「預期的態有問題」
        return AssertionResult(step, None, None, "bad_state")
    state = tl.state(step, a.state)
    actual = Statevector(state) if state.ndim == 1 else DensityMatrix(state)
    fidelity = float(state_fidelity(Statevector(expected), actual, validate=False))
    fidelity = min(max(fidelity, 0.0), 1.0)
    return AssertionResult(step, fidelity, fidelity >= a.threshold - TOLERANCE, None)
