"""範本庫：GHZ、W、超密編碼、量子遙傳、Deutsch–Jozsa、Bernstein–Vazirani、Simon、
QFT／逆 QFT、QPE、Grover、量子加法器。

全部只用內建的閘（含測量與條件），所以載入後就是一般電路，可以自由修改。
位元順序依 Qiskit 慣例：計數字串最右邊是 c0。
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from qcs.core.messages import lmsg
from qcs.core.templates.registry import TEMPLATES, OpSpec, Template, TemplateParam

Built = tuple[int, list[OpSpec]]


def _angle(value: float) -> str:
    """角度（弧度）寫成算式文字。用 repr 保留完整精度，結果才和解析值一致。"""
    return repr(float(value))


def _measure(qubit: int, clbit: int) -> OpSpec:
    return ("measure", (qubit,), None, {"clbits": (clbit,)})


def _bits(value: int, n: int) -> list[int]:
    """value 的第 0～n-1 位元（低位在前）。"""
    return [i for i in range(n) if (value >> i) & 1]


def _check_fits(name: str, value: int, n: int) -> None:
    if not 0 <= value < 2**n:
        raise ValueError(lmsg("core.templates.library.01", name=name, v=2**n - 1, n=n))


# ── GHZ、W ────────────────────────────────────────────
def ghz(v: Mapping[str, int]) -> Built:
    n = v["n"]
    return n, [("h", (0,)), *(("cx", (0, i)) for i in range(1, n))]


def w_state(v: Mapping[str, int]) -> Built:
    """從 |10…0⟩ 出發，一路把「那一個 1」按比例分給下一個位元。"""
    n = v["n"]
    ops: list[OpSpec] = [("x", (0,))]
    for k in range(n - 1):
        theta = 2 * math.acos(math.sqrt(1 / (n - k)))
        ops.append(("cry", (k, k + 1), (_angle(theta),)))
        ops.append(("cx", (k + 1, k)))
    return n, ops


# ── 超密編碼、量子遙傳 ───────────────────────────────
def superdense(v: Mapping[str, int]) -> Built:
    """Alice 的 q0 與 Bob 的 q1 先糾纏；Alice 只動 q0（高位元用 X、低位元用 Z）就傳出兩個位元。"""
    m = v["message"]
    ops: list[OpSpec] = [("h", (0,)), ("cx", (0, 1))]
    if m & 2:
        ops.append(("x", (0,)))
    if m & 1:
        ops.append(("z", (0,)))
    ops += [("cx", (0, 1)), ("h", (0,)), _measure(0, 0), _measure(1, 1)]
    return 2, ops


def teleport(v: Mapping[str, int]) -> Built:
    """把 q0 的狀態（ry 轉 angle 度）傳到 q2；最後把 q2 轉回 |0⟩ 驗證，c2 應該永遠是 0。"""
    angle = math.radians(v["angle"])
    ops: list[OpSpec] = [
        ("ry", (0,), (_angle(angle),)),
        ("h", (1,)),
        ("cx", (1, 2)),
        ("cx", (0, 1)),
        ("h", (0,)),
        _measure(0, 0),
        _measure(1, 1),
        ("x", (2,), None, {"condition": (1, 1)}),
        ("z", (2,), None, {"condition": (0, 1)}),
        ("ry", (2,), (_angle(-angle),)),
        _measure(2, 2),
    ]
    return 3, ops


# ── 黑盒演算法 ──────────────────────────────────────
def deutsch_jozsa(v: Mapping[str, int]) -> Built:
    n, kind = v["n"], v["oracle"]
    anc = n
    everyone = tuple(range(n + 1))
    ops: list[OpSpec] = [("x", (anc,))]
    ops += [("h", (q,)) for q in everyone]
    ops.append(("barrier", everyone))
    if kind == 1:  # 常數 1
        ops.append(("x", (anc,)))
    elif kind == 2:  # 平衡：f(x) 是 x 的奇偶性
        ops += [("cx", (i, anc)) for i in range(n)]
    ops.append(("barrier", everyone))
    ops += [("h", (q,)) for q in range(n)]
    ops += [_measure(q, q) for q in range(n)]
    return n + 1, ops


def bernstein_vazirani(v: Mapping[str, int]) -> Built:
    n, s = v["n"], v["secret"]
    _check_fits(lmsg("core.templates.library.02"), s, n)
    anc = n
    everyone = tuple(range(n + 1))
    ops: list[OpSpec] = [("x", (anc,))]
    ops += [("h", (q,)) for q in everyone]
    ops.append(("barrier", everyone))
    ops += [("cx", (i, anc)) for i in _bits(s, n)]
    ops.append(("barrier", everyone))
    ops += [("h", (q,)) for q in range(n)]
    ops += [_measure(q, q) for q in range(n)]
    return n + 1, ops


def simon(v: Mapping[str, int]) -> Built:
    n, s = v["n"], v["secret"]
    if not 1 <= s < 2**n:
        raise ValueError(lmsg("core.templates.library.03", v=2**n - 1))
    ops: list[OpSpec] = [("h", (q,)) for q in range(n)]
    ops.append(("barrier", tuple(range(2 * n))))
    ops += [("cx", (i, n + i)) for i in range(n)]  # 先把輸入複製到輸出
    j = _bits(s, n)[0]
    ops += [("cx", (j, n + i)) for i in _bits(s, n)]  # f(x) = f(x⊕s)
    ops.append(("barrier", tuple(range(2 * n))))
    ops += [("h", (q,)) for q in range(n)]
    ops += [_measure(q, q) for q in range(n)]
    return 2 * n, ops


# ── QFT、QPE ───────────────────────────────────────
def qft_ops(qubits: list[int], inverse: bool = False) -> list[OpSpec]:
    """在 qubits（低位在前）上做 QFT；含最後的位元反轉，所以和 Qiskit 的 QFT 完全相同。"""
    n = len(qubits)
    ops: list[OpSpec] = []
    for j in range(n - 1, -1, -1):
        ops.append(("h", (qubits[j],)))
        for k in range(j - 1, -1, -1):
            ops.append(("cp", (qubits[k], qubits[j]), (_angle(math.pi / 2 ** (j - k)),)))
    ops += [("swap", (qubits[i], qubits[n - 1 - i])) for i in range(n // 2)]
    if not inverse:
        return ops
    inv: list[OpSpec] = []
    for spec in reversed(ops):
        if spec[0] == "cp":
            inv.append(("cp", spec[1], (_angle(-float(spec[2][0])),)))
        else:  # h、swap 的逆就是自己
            inv.append(spec)
    return inv


def _qft_template(inverse: bool):
    def build(v: Mapping[str, int]) -> Built:
        n, x = v["n"], v["input"]
        _check_fits(lmsg("core.templates.library.04"), x, n)
        ops: list[OpSpec] = [("x", (q,)) for q in _bits(x, n)]
        ops += qft_ops(list(range(n)), inverse)
        return n, ops

    return build


def qpe(v: Mapping[str, int]) -> Built:
    """估計相位閘 P(2πφ) 的 φ，其中 φ = phase/2^m（剛好能用 m 位元表示，所以結果是確定的）。"""
    m, num = v["m"], v["phase"]
    _check_fits(lmsg("core.templates.library.05"), num, m)
    target = m
    ops: list[OpSpec] = [("x", (target,))]  # |1⟩ 是 P 閘的本徵態
    ops += [("h", (q,)) for q in range(m)]
    for j in range(m):
        turns = (num * 2**j) % 2**m / 2**m  # 整圈（2π）數，先對 1 取餘數
        ops.append(("cp", (j, target), (_angle(2 * math.pi * turns),)))
    ops += qft_ops(list(range(m)), inverse=True)
    ops += [_measure(q, q) for q in range(m)]
    return m + 1, ops


# ── Grover ──────────────────────────────────────
def _mcz(qubits: list[int]) -> list[OpSpec]:
    """多控制 Z：對 |11…1⟩ 加負號。"""
    if len(qubits) == 2:
        return [("cz", (qubits[0], qubits[1]))]
    last = qubits[-1]
    return [("h", (last,)), ("mcx", tuple(qubits)), ("h", (last,))]


def optimal_iterations(n: int) -> int:
    # 每次迭代把角度轉 2·asin(1/√N)；轉到最接近 π/2 的次數（N=4 時剛好 1 次、機率 1）
    return max(1, round(math.pi / (4 * math.asin(1 / math.sqrt(2**n))) - 0.5))


def grover(v: Mapping[str, int]) -> Built:
    n, target = v["n"], v["target"]
    _check_fits(lmsg("core.templates.library.06"), target, n)
    k = v["iterations"] or optimal_iterations(n)
    qs = list(range(n))
    zeros = [q for q in qs if not (target >> q) & 1]
    ops: list[OpSpec] = [("h", (q,)) for q in qs]
    for _ in range(k):
        ops.append(("barrier", tuple(qs)))
        ops += [("x", (q,)) for q in zeros]  # 神諭：只對 |target⟩ 加負號
        ops += _mcz(qs)
        ops += [("x", (q,)) for q in zeros]
        ops += [("h", (q,)) for q in qs]  # 擴散算符：對平均值翻轉
        ops += [("x", (q,)) for q in qs]
        ops += _mcz(qs)
        ops += [("x", (q,)) for q in qs]
        ops += [("h", (q,)) for q in qs]
    ops.append(("barrier", tuple(qs)))
    ops += [_measure(q, q) for q in qs]
    return n, ops


# ── 量子加法器 ──────────────────────────────────
def adder(v: Mapping[str, int]) -> Built:
    """Vedral–Barenco–Ekert 加法器：b ← a + b，進位位元最後放在 b 的最高位。

    位元配置：進位 c_i＝q0…q(n-1)；a_i＝q(n)…；b_i＝q(2n)…，b 的第 n 位（和的最高位）＝q(3n)。
    """
    n, a, b = v["n"], v["a"], v["b"]
    _check_fits("a", a, n)
    _check_fits("b", b, n)
    c = list(range(n))
    qa = [n + i for i in range(n)]
    qb = [2 * n + i for i in range(n + 1)]

    def carry(i: int) -> list[OpSpec]:
        nxt = c[i + 1] if i + 1 < n else qb[n]
        return [("ccx", (qa[i], qb[i], nxt)), ("cx", (qa[i], qb[i])), ("ccx", (c[i], qb[i], nxt))]

    def carry_inv(i: int) -> list[OpSpec]:
        return list(reversed(carry(i)))

    def total(i: int) -> list[OpSpec]:
        return [("cx", (qa[i], qb[i])), ("cx", (c[i], qb[i]))]

    ops: list[OpSpec] = [("x", (qa[i],)) for i in _bits(a, n)]
    ops += [("x", (qb[i],)) for i in _bits(b, n)]
    ops.append(("barrier", tuple(range(3 * n + 1))))
    for i in range(n):
        ops += carry(i)
    ops.append(("cx", (qa[n - 1], qb[n - 1])))
    ops += total(n - 1)
    for i in range(n - 2, -1, -1):
        ops += carry_inv(i)
        ops += total(i)
    ops.append(("barrier", tuple(range(3 * n + 1))))
    ops += [_measure(qb[i], i) for i in range(n + 1)]
    return 3 * n + 1, ops


_P = TemplateParam
_LIBRARY: tuple[Template, ...] = (
    Template("ghz", group="basic", builder=ghz, params=(_P("n", 3, 2, 10),), basis="Z"),
    Template("w", group="basic", builder=w_state, params=(_P("n", 3, 2, 8),), basis="Z"),
    Template("superdense", group="algorithm", builder=superdense, params=(_P("message", 3, 0, 3),)),
    Template("teleport", group="algorithm", builder=teleport, params=(_P("angle", 60, 0, 180),)),
    Template(
        "deutsch_jozsa",
        group="algorithm",
        builder=deutsch_jozsa,
        params=(_P("n", 3, 1, 6), _P("oracle", 2, choices=(0, 1, 2))),
    ),
    Template(
        "bernstein_vazirani",
        group="algorithm",
        builder=bernstein_vazirani,
        params=(_P("n", 4, 1, 6), _P("secret", 11, 0, 63)),
    ),
    Template(
        "simon", group="algorithm", builder=simon, params=(_P("n", 3, 2, 4), _P("secret", 5, 1, 15))
    ),
    Template(
        "qft",
        group="algorithm",
        builder=_qft_template(False),
        params=(_P("n", 3, 2, 8), _P("input", 5, 0, 255)),
    ),
    Template(
        "iqft",
        group="algorithm",
        builder=_qft_template(True),
        params=(_P("n", 3, 2, 8), _P("input", 5, 0, 255)),
    ),
    Template(
        "qpe", group="algorithm", builder=qpe, params=(_P("m", 3, 2, 6), _P("phase", 3, 0, 63))
    ),
    Template(
        "grover",
        group="algorithm",
        builder=grover,
        params=(_P("n", 3, 2, 6), _P("target", 5, 0, 63), _P("iterations", 0, 0, 12)),
    ),
    Template(
        "adder",
        group="algorithm",
        builder=adder,
        params=(_P("n", 2, 1, 4), _P("a", 3, 0, 15), _P("b", 2, 0, 15)),
    ),
)

for _t in _LIBRARY:
    if _t.id not in TEMPLATES:
        TEMPLATES.register(_t)
