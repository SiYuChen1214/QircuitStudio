r"""參數算式：只允許白名單裡的語法，**絕不使用 eval／exec**。

可以寫：數字、pi、tau、具名參數（變數）、+ - * / **、括號、一元正負號，
以及函式 sqrt、sin、cos、tan、exp、log。例如 `pi/4`、`2*pi/3`、`-theta/2`。
也可以用 LaTeX 寫法：`\frac{\pi}{4}`、`2\pi`、`\sqrt{2}/2`、`\theta^{2}`。
做法：先把 LaTeX 換成一般算式，再用 ast 解析成語法樹，只走訪被允許的節點，其他一律拒絕。
"""

from __future__ import annotations

import ast
import cmath
import keyword
import math
import operator
import re
from collections.abc import Callable, Mapping

from qcs.core.messages import lmsg

MAX_LENGTH = 200
MAX_EXPONENT = 64  # 擋掉 9**9**9 這類會算很久的式子
CONSTANTS: dict[str, float] = {"pi": math.pi, "tau": math.tau}
FUNCTIONS: dict[str, Callable[[float], float]] = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "exp": math.exp,
    "log": math.log,
}
# 產生的 Qiskit 程式碼用到這些名稱，所以變數不能和它們（或程式碼裡其他名稱）同名
RESERVED_NAMES = frozenset(
    {
        *CONSTANTS,
        *FUNCTIONS,
        "qc",
        "psi",
        "noise",
        "result",
        "rho",
        "sim",
        "counts",
        "basis",
        "SHOTS",
        "SEED",
        "BASES",
        "NOISE_ENABLED",
        "P1",
        "P2",
        "P_RO",
    }
)
_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
# LaTeX 的希臘字母 → 參數名稱（和「新增參數」建議的名稱一致）
GREEK = {
    "theta": "theta",
    "phi": "phi",
    "varphi": "phi",
    "lambda": "lam",
    "alpha": "alpha",
    "beta": "beta",
    "gamma": "gamma",
    "delta": "delta",
    "omega": "omega",
}
_SPACING = frozenset(",;:! ")
# 省略的乘號：數字或右括號後面直接接名稱或左括號，例如 2π/3、2(theta+pi)、(1+1)π。
# 數字前面不能是名稱的一部分（theta1a 是一個名稱，不是 theta1 乘 a）；
# 科學記號 1e-3、2E5 的 e 是數字的一部分，不能當成「乘上變數 e」（實測 1e-3\pi 會噴錯）。
_OMITTED_TIMES = re.compile(
    r"((?<![\w.])(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|\))(?![eE][+-]?\d)\s*(?=[^\W\d]|\()"
)


class ExprError(ValueError):
    """算式有問題。訊息是給使用者看的白話文。"""


# ── LaTeX → 一般算式 ──────────────────────────────────
def _group(text: str, i: int) -> tuple[str, int]:
    """讀 text[i] 開頭的 {...}（可以巢狀），回傳（裡面的內容, 下一個位置）。"""
    while i < len(text) and text[i] == " ":
        i += 1
    if i >= len(text) or text[i] != "{":
        raise ExprError(lmsg("core.expr.01"))
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i + 1 : j], j + 1
    raise ExprError(lmsg("core.expr.02"))


def _latex_to_plain(text: str) -> str:
    """LaTeX → 一般算式。只認得少數指令，其他一律拒絕（不會被當成程式執行）。"""
    out: list[str] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", text[i:])
            if m is None:
                raise ExprError(lmsg("core.expr.03"))
            cmd = m.group(1)
            i += len(m.group(0))
            if cmd in ("frac", "dfrac", "tfrac"):
                a, i = _group(text, i)
                b, i = _group(text, i)
                out.append(f"(({_latex_to_plain(a)})/({_latex_to_plain(b)}))")
            elif cmd == "sqrt":
                a, i = _group(text, i)
                out.append(f"sqrt({_latex_to_plain(a)})")
            elif cmd in ("left", "right") or cmd in _SPACING:
                continue
            elif cmd in ("cdot", "times"):
                out.append("*")
            elif cmd == "div":
                out.append("/")
            elif cmd in ("mathrm", "text", "operatorname", "mathit"):
                a, i = _group(text, i)
                out.append(_latex_to_plain(a))  # \mathrm{i} → i
            elif cmd in CONSTANTS or cmd in FUNCTIONS or cmd in GREEK:
                if out and re.search(r"\w$", out[-1]):
                    out.append("*")  # i\pi → i*pi（否則會變成名稱 ipi）；2\pi、theta_1\pi 也一樣
                out.append(GREEK.get(cmd, cmd))
            else:
                raise ExprError(lmsg("core.expr.04", cmd=cmd))
        elif c == "^":
            j = i + 1
            while j < len(text) and text[j] == " ":
                j += 1
            if j < len(text) and text[j] == "{":
                a, i = _group(text, j)
                out.append(f"**({_latex_to_plain(a)})")
            else:
                out.append("**")
                i += 1
        elif c == "{":
            a, i = _group(text, i)
            out.append(f"({_latex_to_plain(a)})")
        elif c == "}":
            raise ExprError(lmsg("core.expr.02"))
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _is_latex(text: str) -> bool:
    return "\\" in text or "{" in text or "}" in text


def _normalize(text: str) -> str:
    text = text.strip()
    if _is_latex(text):
        text = _latex_to_plain(text)
    text = _OMITTED_TIMES.sub(r"\1*", text)
    return text.replace("π", "pi").replace("^", "**").replace("×", "*").replace("÷", "/")


def pretty(text: str) -> str:
    """畫在閘上的樣子：π/4、2π/3、theta^2（看不懂的算式就原樣回傳）。"""
    try:
        plain = _normalize(text)
    except ExprError:
        return text.strip()
    plain = re.sub(r"\bpi\b", "π", plain).replace("**", "^").replace(" ", "")
    plain = re.sub(r"\btau\b", "τ", plain)
    plain = re.sub(r"\(\(([^()]+)\)/\(([^()]+)\)\)", r"\1/\2", plain)  # ((a)/(b)) → a/b
    plain = re.sub(r"(?<![A-Za-z])\(([\w.πτ]+)\)", r"\1", plain)  # (π) → π（函式的括號保留）
    # 2*π → 2π；數字是名稱的一部分時不能省（theta1*phi 省了會變成另一個名稱 theta1phi）
    return re.sub(r"(?<![\w.])(\d+\.?\d*)\*(?=[πτA-Za-z])", r"\1", plain)


# ── 解析與計算 ────────────────────────────────────────
def _parse(text: str) -> ast.expr:
    text = _normalize(text)
    if not text:
        raise ExprError(lmsg("core.expr.05"))
    if len(text) > MAX_LENGTH:
        raise ExprError(lmsg("core.expr.06"))
    try:
        return ast.parse(text, mode="eval").body
    except SyntaxError as exc:
        raise ExprError(lmsg("core.expr.07", text=text)) from exc


def _walk(node: ast.expr, env: Mapping[str, float]) -> float:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, int | float):
            raise ExprError(lmsg("core.expr.08"))
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        if node.id in env:
            return float(env[node.id])
        raise ExprError(lmsg("core.expr.09", id=node.id))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        value = _walk(node.operand, env)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _walk(node.left, env), _walk(node.right, env)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ExprError(lmsg("core.expr.10"))
        try:
            return float(_BINARY[type(node.op)](left, right))
        except ZeroDivisionError as exc:
            raise ExprError(lmsg("core.analysis.pauli_expr.15")) from exc
        except (OverflowError, ValueError, TypeError) as exc:
            raise ExprError(lmsg("core.expr.11")) from exc
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FUNCTIONS
        and len(node.args) == 1
        and not node.keywords
    ):
        try:
            return float(FUNCTIONS[node.func.id](_walk(node.args[0], env)))
        except (ValueError, OverflowError) as exc:
            raise ExprError(lmsg("core.expr.12", id=node.func.id)) from exc
    raise ExprError(lmsg("core.expr.13"))


_CFUNCS: dict[str, Callable[[complex], complex]] = {
    "sqrt": cmath.sqrt,
    "sin": cmath.sin,
    "cos": cmath.cos,
    "tan": cmath.tan,
    "exp": cmath.exp,
    "log": cmath.log,
}
_IMPLICIT_MUL = re.compile(r"(?<=[0-9)])(?![eE][+-]?\d)\s*(?=[A-Za-z(])")


def _principal_input(z: complex) -> complex:
    # Unary minus can introduce -0j. Use the upper lip for exactly real inputs.
    return complex(z.real, 0.0) if z.imag == 0 else z


def _walk_complex(node: ast.expr) -> complex:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, int | float | complex):
            raise ExprError(lmsg("core.expr.08"))
        return complex(node.value)
    if isinstance(node, ast.Name):
        if node.id in ("i", "j"):
            return 1j  # 虛數單位
        if node.id == "e":
            return complex(math.e)  # 自然對數的底（寫 e^{i\pi/4} 用）
        if node.id in CONSTANTS:
            return complex(CONSTANTS[node.id])
        raise ExprError(lmsg("core.expr.14", id=node.id))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        value = _walk_complex(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _walk_complex(node.left), _walk_complex(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ExprError(lmsg("core.expr.10"))
        try:
            if isinstance(node.op, ast.Pow):
                left = _principal_input(left)
            return complex(_BINARY[type(node.op)](left, right))
        except ZeroDivisionError as exc:
            raise ExprError(lmsg("core.analysis.pauli_expr.15")) from exc
        except (OverflowError, ValueError) as exc:
            raise ExprError(lmsg("core.expr.15")) from exc
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _CFUNCS
        and len(node.args) == 1
        and not node.keywords
    ):
        try:
            arg = _walk_complex(node.args[0])
            if node.func.id in ("sqrt", "log"):
                arg = _principal_input(arg)
            return complex(_CFUNCS[node.func.id](arg))
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            raise ExprError(lmsg("core.expr.12", id=node.func.id)) from exc
    raise ExprError(lmsg("core.expr.16"))


def evaluate_complex(text: str) -> complex:
    """複數版的 evaluate（矩陣元素用）：多了虛數單位 i（或 j）與 e，例如
    `\\frac{1+i}{\\sqrt{2}}`、`e^{i\\pi/4}`、`0.5i`。一樣走白名單語法樹，不使用 eval。"""
    plain = _normalize(text)
    plain = re.sub(r"(?<![A-Za-z])([ij])(?=\()", r"\1*", plain)  # i(…) → i*(…)
    plain = _IMPLICIT_MUL.sub("*", plain)  # 2i → 2*i、(1+i)i → (1+i)*i（科學記號 1e-3 不受影響）
    if not plain:
        raise ExprError(lmsg("core.expr.17"))
    if len(plain) > MAX_LENGTH:
        raise ExprError(lmsg("core.expr.06"))
    try:
        tree = ast.parse(plain, mode="eval").body
    except SyntaxError as exc:
        raise ExprError(lmsg("core.expr.18", strip=text.strip())) from exc
    value = _walk_complex(tree)
    if not (math.isfinite(value.real) and math.isfinite(value.imag)):
        raise ExprError(lmsg("core.expr.15"))
    return value


def evaluate(text: str, variables: Mapping[str, float] | None = None) -> float:
    """算出數值（弧度）。出錯時丟 ExprError。"""
    value = _walk(_parse(text), variables or {})
    if not math.isfinite(value):
        raise ExprError(lmsg("core.expr.11"))
    return value


def check_syntax(text: str) -> None:
    """只檢查寫法是不是白名單裡的語法，不代入數值；不合就丟 ExprError。

    具名參數的值這時還不知道，不能隨便代一個數字進去試：代 0 會把 90/theta 說成「不能除以 0」。"""

    def ok(node: ast.expr) -> bool:
        if isinstance(node, ast.Constant):
            return isinstance(node.value, int | float) and not isinstance(node.value, bool)
        if isinstance(node, ast.UnaryOp):
            return isinstance(node.op, ast.USub | ast.UAdd) and ok(node.operand)
        if isinstance(node, ast.BinOp):
            return type(node.op) in _BINARY and ok(node.left) and ok(node.right)
        if isinstance(node, ast.Call):
            known = isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS
            return known and len(node.args) == 1 and not node.keywords and ok(node.args[0])
        return isinstance(node, ast.Name)

    if not ok(_parse(text)):
        raise ExprError(lmsg("core.expr.13"))


def _has_variable(node: ast.expr) -> bool:
    return any(isinstance(n, ast.Name) and n.id not in CONSTANTS for n in ast.walk(node))


def is_linear(text: str) -> bool:
    """算式對具名參數是不是「線性」的（只有 + - 以及和常數相乘、除以常數）。

    QASM 3 的 input 參數只有這種算式能被 Qiskit 讀回來；sin、次方等只能先算成數字再匯出。
    """
    try:
        tree = _parse(text)
    except ExprError:
        return False

    def ok(node: ast.expr) -> bool:
        if isinstance(node, ast.Constant):
            return isinstance(node.value, int | float) and not isinstance(node.value, bool)
        if isinstance(node, ast.Name):
            return True
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
            return ok(node.operand)
        if isinstance(node, ast.BinOp):
            left, right = node.left, node.right
            if isinstance(node.op, ast.Add | ast.Sub):
                return ok(left) and ok(right)
            if isinstance(node.op, ast.Mult):
                return ok(left) and ok(right) and not (_has_variable(left) and _has_variable(right))
            if isinstance(node.op, ast.Div):
                return ok(left) and ok(right) and not _has_variable(right)
        return False

    return ok(tree)


def evaluate_symbolic(text: str, symbols: Mapping[str, object]) -> object:
    """和 evaluate 一樣走白名單語法樹，但具名參數用傳入的符號（Qiskit 的 Parameter）代入。

    只用於線性算式（見 is_linear）；結果是 float 或 Qiskit 的 ParameterExpression。
    """
    if not is_linear(text):
        raise ExprError(lmsg("core.expr.19"))

    def walk(node: ast.expr) -> object:
        if isinstance(node, ast.Constant):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id in CONSTANTS:
                return CONSTANTS[node.id]
            if node.id in symbols:
                return symbols[node.id]
            raise ExprError(lmsg("core.expr.09", id=node.id))
        if isinstance(node, ast.UnaryOp):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        assert isinstance(node, ast.BinOp)
        left, right = walk(node.left), walk(node.right)
        try:
            return _BINARY[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise ExprError(lmsg("core.analysis.pauli_expr.15")) from exc

    return walk(_parse(text))


def free_names(text: str) -> set[str]:
    """算式用到的「具名參數」（不含 pi、tau 與函式名稱）。"""
    tree = _parse(text)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    funcs = {
        n.func.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    return names - set(CONSTANTS) - funcs


def to_plain(text: str) -> str:
    """只把 LaTeX、π、^ 等寫法換成一般算式，不檢查長度與語法。給接著會自己解析的呼叫端用。"""
    return _normalize(text)


def to_python(text: str) -> str:
    """產生程式碼時用：把 LaTeX、π、^ 等寫法換成合法的 Python 算式。"""
    _parse(text)  # 先驗證
    return _normalize(text)


def validate_variable_name(name: str) -> None:
    if not name.isidentifier() or keyword.iskeyword(name):
        raise ExprError(lmsg("core.expr.20"))
    if name in RESERVED_NAMES or name.startswith("__"):
        raise ExprError(lmsg("core.expr.21", name=name))
