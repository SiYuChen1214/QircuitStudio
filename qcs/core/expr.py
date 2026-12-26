r"""參數算式：只允許白名單裡的語法，**絕不使用 eval／exec**。

可以寫：數字、pi、tau、具名參數（變數）、+ - * / **、括號、一元正負號，
以及函式 sqrt、sin、cos、tan、exp、log。例如 `pi/4`、`2*pi/3`、`-theta/2`。
也可以用 LaTeX 寫法：`\frac{\pi}{4}`、`2\pi`、`\sqrt{2}/2`、`\theta^{2}`。
π 和 τ 就是 pi 和 tau。τ 也可以當參數名稱，所以電路裡有參數叫 τ 時，τ 是那個參數：
下面的函式要用 `variables` 傳入電路的具名參數，才分得出來。
做法：先把 LaTeX 換成一般算式，再用 ast 解析成語法樹，只走訪被允許的節點，其他一律拒絕。
"""

from __future__ import annotations

import ast
import cmath
import keyword
import math
import operator
import re
import unicodedata
from collections.abc import Callable, Container, Mapping

from qcs.core.messages import lmsg
from qcs.core.traced_text import TracedText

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
_COMMAND = re.compile(r"\\([A-Za-z]+|.)")
_SPECIAL = re.compile(r"[\\^{}]")
# 省略的乘號：數字或右括號後面直接接名稱或左括號，例如 2π/3、2(theta+pi)、(1+1)π。
# 數字前面不能是名稱的一部分（theta1a 是一個名稱，不是 theta1 乘 a）；
# 科學記號 1e-3、2E5 的 e 是數字的一部分，不能當成「乘上變數 e」（實測 1e-3\pi 會噴錯）。
# 1_000、0x1f 這些 Python 的數字寫法也是一個數字，不能拆開。
_DIGITS = r"\d+(?:_\d+)*"
_OMITTED_TIMES = re.compile(
    rf"""((?<![\w.])(?!0[xX]_?[\da-fA-F]|0[bB]_?[01]|0[oO]_?[0-7])
          (?:{_DIGITS}(?:\.(?:{_DIGITS})?)?|\.{_DIGITS})(?:[eE][+-]?{_DIGITS})?
         |\))
        (?![eE][+-]?\d)\s*(?=[^\W\d_]|\()""",
    re.VERBOSE,
)
# LaTeX 省略得更多，只要數字後面接名稱或左括號就是：\theta_1 \phi、\theta_1x、\theta_1(\phi+\pi)。
# 不用 LaTeX 時不能這樣讀：log2(8) 是沒有這個函式，不是參數 log2 乘 8。
_LATEX_OMITTED_TIMES = re.compile(r"(?<=[\d)])(?![eE][+-]?\d)\s*(?=[^\W\d_]|\()")
_NAME_WITH_DIGIT = re.compile(r"(?<!\w)[^\W\d_]\w*\d\w*")
# 單獨的 τ，也就是兩邊只有運算符號、括號或空白。τ_1、Δτ 是參數的名稱
_TAU = re.compile(r"(?<![^\s()+*/-])τ(?![^\s()+*/-])")


class ExprError(ValueError):
    """算式有問題。訊息是給使用者看的白話文。"""


# ── LaTeX → 一般算式 ──────────────────────────────────
def _group(text: str, i: int, end: int) -> tuple[int, int]:
    """讀 text[i] 開頭的 {...}（可以巢狀，不超過 end），回傳裡面內容的（起點, 終點）。"""
    while i < end and text[i] == " ":
        i += 1
    if i >= end or text[i] != "{":
        raise ExprError(lmsg("core.expr.01"))
    depth = 0
    for j in range(i, end):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return i + 1, j
    raise ExprError(lmsg("core.expr.02"))


def _latex_pieces(text: str, i: int, end: int) -> list[tuple[str, int]]:
    """把 text[i:end] 的 LaTeX 換成一般算式，切成一段段的（文字, 它來自 text 的第幾個字）。

    只認得少數指令，其他一律拒絕（不會被當成程式執行）。
    """
    out: list[tuple[str, int]] = []
    while i < end:
        start = i
        c = text[i]
        if c == "\\":
            m = _COMMAND.match(text, i, end)
            if m is None:
                raise ExprError(lmsg("core.expr.03"))
            cmd = m.group(1)
            i = m.end()
            if cmd in ("frac", "dfrac", "tfrac"):
                a, a_end = _group(text, i, end)
                b, b_end = _group(text, a_end + 1, end)
                out += [("((", start), *_latex_pieces(text, a, a_end)]
                out += [(")/(", a_end), *_latex_pieces(text, b, b_end), ("))", b_end)]
                i = b_end + 1
            elif cmd == "sqrt":
                a, a_end = _group(text, i, end)
                out += [("sqrt(", start), *_latex_pieces(text, a, a_end), (")", a_end)]
                i = a_end + 1
            elif cmd in ("left", "right") or cmd in _SPACING:
                continue
            elif cmd in ("cdot", "times"):
                out.append(("*", start))
            elif cmd == "div":
                out.append(("/", start))
            elif cmd in ("mathrm", "text", "operatorname", "mathit"):
                a, a_end = _group(text, i, end)
                out += _latex_pieces(text, a, a_end) or [("", start)]  # \mathrm{i} → i
                i = a_end + 1
            elif cmd in CONSTANTS or cmd in FUNCTIONS or cmd in GREEK:
                if out and out[-1][0][-1:].isalpha():
                    out.append(("*", start))  # i\pi → i*pi（否則會變成名稱 ipi）
                out.append((GREEK.get(cmd, cmd), start))
            else:
                raise ExprError(lmsg("core.expr.04", cmd=cmd))
        elif c == "^":
            j = i + 1
            while j < end and text[j] == " ":
                j += 1
            if j < end and text[j] == "{":
                a, a_end = _group(text, j, end)
                out += [("**(", start), *_latex_pieces(text, a, a_end), (")", a_end)]
                i = a_end + 1
            else:
                out.append(("**", start))
                i += 1
        elif c == "{":
            a, a_end = _group(text, i, end)
            out += [("(", start), *_latex_pieces(text, a, a_end), (")", a_end)]
            i = a_end + 1
        elif c == "}":
            raise ExprError(lmsg("core.expr.02"))
        else:
            m = _SPECIAL.search(text, i, end)
            i = m.start() if m else end
            out.append((text[start:i], start))
    return [piece for piece in out if piece[0]]


def _latex_times(pieces: list[tuple[str, int]]) -> Callable[[re.Match[str]], str]:
    """`_LATEX_OMITTED_TIMES` 找到的地方補上乘號，直接打的名稱中間除外（theta1a 是一個名稱）。"""
    inside: set[int] = set()
    done = 0
    for piece, _start in pieces:
        for name in _NAME_WITH_DIGIT.finditer(piece):
            inside.update(range(done + name.start() + 1, done + name.end()))
        done += len(piece)
    return lambda m: "" if m.start() in inside else "*"


def _is_latex(text: str) -> bool:
    return "\\" in text or "{" in text or "}" in text


def _plain_symbols[T: (str, TracedText)](text: T) -> T:
    return text.replace("π", "pi").replace("^", "**").replace("×", "*").replace("÷", "/")


def _normalize(text: str, variables: Container[str] = ()) -> str:
    text = text.strip()
    if _is_latex(text):
        pieces = _latex_pieces(text, 0, len(text))
        text = "".join([piece for piece, _start in pieces])
        text = _LATEX_OMITTED_TIMES.sub(_latex_times(pieces), text)
    text = _plain_symbols(_OMITTED_TIMES.sub(r"\1*", text))
    return _TAU.sub("tau", text) if "τ" in text and "τ" not in variables else text


def to_plain(text: TracedText) -> TracedText:
    """和 `_normalize` 一樣只換寫法，不檢查長度與語法，另外查得到每個字原本的位置。

    給接著會自己解析、出錯時要指回原文的呼叫端用。參數算式很常算，仍走 `_normalize`。
    τ 不換成 tau：Pauli 的和沒有這個常數，出錯時要照使用者打的說。
    """
    text = text.strip()
    if _is_latex(text.text):
        pieces = _latex_pieces(text.text, 0, len(text.text))
        text = text.rebuild(pieces).sub(_LATEX_OMITTED_TIMES, _latex_times(pieces))
    pieces = []
    done = 0
    for m in _OMITTED_TIMES.finditer(text.text):  # 數字是照抄的，只有乘號是補上的
        pieces += [(text.text[done : m.end(1)], done), ("*", m.end(1))]
        done = m.end()
    return _plain_symbols(text.rebuild([*pieces, (text.text[done:], done)]))


# ── 畫在閘上的字 ──────────────────────────────────────
# 一段算式結合得多緊，數字越大越緊。比旁邊的運算需要的鬆，就要加括號，照著打才會是同一個數值
_SUM, _PRODUCT, _SIGN, _POWER, _ATOM = range(5)
_SHOWN: dict[type[ast.operator], tuple[str, int, int, int]] = {
    # 運算：符號、整段多緊、左邊至少要多緊、右邊至少要多緊
    ast.Add: ("+", _SUM, _SUM, _PRODUCT),  # 1+(1e20-1e20) 的括號要留，拿掉會算成 0
    ast.Sub: ("-", _SUM, _SUM, _PRODUCT),
    ast.Mult: ("*", _PRODUCT, _PRODUCT, _PRODUCT),  # 2*(π/4) 和 2*π/4 是同一個數值
    ast.Div: ("/", _PRODUCT, _PRODUCT, _SIGN),
    ast.Pow: ("^", _POWER, _ATOM, _SIGN),
}
_SHOWN_NAMES = {"pi": "π", "tau": "τ"}
_SHOWN_TIMES = re.compile(r"(?<![\w.])(\d+\.?\d*)\*(?=[πτA-Za-z])")


def _bracket(part: tuple[str, int], needed: int) -> str:
    text, tight = part
    return text if tight >= needed else f"({text})"


def _show(node: ast.expr, lines: list[bytes], variables: Container[str]) -> tuple[str, int]:
    """語法樹 → 閘上的字，以及它結合得多緊。lines 是解析前的算式：數字照抄，1e-3 才不會變成 0.001。"""
    if isinstance(node, ast.BinOp) and type(node.op) in _SHOWN:
        sign, tight, left, right = _SHOWN[type(node.op)]
        a, b = _show(node.left, lines, variables), _show(node.right, lines, variables)
        return _bracket(a, left) + sign + _bracket(b, right), tight
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        part = _show(node.operand, lines, variables)
        sign = "-" if isinstance(node.op, ast.USub) else "+"
        # -(π/4) 和 -π/4 是同一個數值，不加括號；這樣寫的整段就和 π/4 一樣鬆
        tight = _PRODUCT if part[1] == _PRODUCT else _SIGN
        return sign + _bracket(part, _PRODUCT), tight
    if isinstance(node, ast.Name):
        shown = _SHOWN_NAMES.get(node.id, node.id)
        return (node.id if shown in variables else shown), _ATOM  # 有參數叫 τ 時，tau 不能也畫成 τ
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return lines[node.lineno - 1][node.col_offset : node.end_col_offset].decode(), _ATOM
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FUNCTIONS
        and len(node.args) == 1
        and not node.keywords
    ):
        return f"{node.func.id}({_show(node.args[0], lines, variables)[0]})", _ATOM
    raise ExprError(lmsg("core.expr.13"))


def pretty(text: str, variables: Container[str] = ()) -> str:
    """畫在閘上的樣子：π/4、2π/3、theta^2（看不懂的算式就原樣回傳）。

    照著打回輸入框，`evaluate` 會算出同一個數值，所以 (π+1)/2 不能寫成 π+1/2。
    """
    try:
        plain = _normalize(text, variables)
        shown, _tight = _show(_parse_plain(plain), plain.encode().splitlines(), variables)
    except ValueError:  # ExprError，或 ast 讀不了的字元
        return text.strip()
    # 2*π → 2π；數字是名稱的一部分時不能省（theta1*phi 省了會變成另一個名稱 theta1phi）
    short = _SHOWN_TIMES.sub(r"\1", shown)
    # 輸入框補不回來的乘號也不能省：2*e1 省了是 2e1（20），0*x1 省了是 0x1（十六進位）
    return short if _OMITTED_TIMES.sub(r"\1*", short) == shown else shown


# ── 解析與計算 ────────────────────────────────────────
def _parse(text: str, variables: Container[str] = ()) -> ast.expr:
    return _parse_plain(_normalize(text, variables))


def _parse_plain(text: str) -> ast.expr:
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
    variables = variables or {}
    value = _walk(_parse(text, variables), variables)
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


def is_linear(text: str, variables: Container[str] = ()) -> bool:
    """算式對具名參數是不是「線性」的（只有 + - 以及和常數相乘、除以常數）。

    QASM 3 的 input 參數只有這種算式能被 Qiskit 讀回來；sin、次方等只能先算成數字再匯出。
    """
    try:
        tree = _parse(text, variables)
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
    if not is_linear(text, symbols):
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

    return walk(_parse(text, symbols))


def free_names(text: str, variables: Container[str] = ()) -> set[str]:
    """算式用到的「具名參數」（不含 pi、tau 與函式名稱）。"""
    tree = _parse(text, variables)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    funcs = {
        n.func.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    return names - set(CONSTANTS) - funcs


def to_python(text: str, variables: Container[str] = ()) -> str:
    """產生程式碼時用：把 LaTeX、π、^ 等寫法換成合法的 Python 算式。

    名稱也換成 Python 讀到的寫法（全形的 ｔｈｅｔａ 是 theta），才能直接拿文字比對。"""
    _parse(text, variables)  # 先驗證
    return unicodedata.normalize("NFKC", _normalize(text, variables))


# v1.0.3 和更早的程式只在用到 LaTeX 時補乘號，規則就是這一條。那些版本不會再變，所以這裡不跟著改
_OLD_LATEX_TIMES = re.compile(r"(?<=[0-9)])(?![eE][+-]?\d)\s*(?=[A-Za-z(])")


def for_old_versions(text: str, variables: Container[str] = ()) -> str:
    """寫進檔案的算式：v1.0.3 和更早的程式讀起來一樣的照原文，不一樣的改成補好乘號的一般寫法。

    它們讀到看不懂的角度（例如 2pi/3、τ/2），就拒絕開啟整個專案。
    """
    plain = _normalize(text, variables)
    old = text.strip()
    if _is_latex(old):
        old = "".join([piece for piece, _start in _latex_pieces(old, 0, len(old))])
        old = _OLD_LATEX_TIMES.sub("*", old)
    return text if _plain_symbols(old) == plain else plain


def validate_variable_name(name: str) -> None:
    if not name.isidentifier() or keyword.iskeyword(name):
        raise ExprError(lmsg("core.expr.20"))
    if name in RESERVED_NAMES or name.startswith("__"):
        raise ExprError(lmsg("core.expr.21", name=name))
    # ast 會把算式裡的識別字正規化（全形的 ｔａｕ 變成 tau），名稱卻照原樣存。
    # 兩邊不同時，算式會找不到這個參數，或對到別的參數與常數
    normalized = unicodedata.normalize("NFKC", name)
    if normalized != name:
        raise ExprError(lmsg("core.expr.22", name=name, normalized=normalized))
