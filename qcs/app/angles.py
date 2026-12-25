"""角度參數的單位（弧度或度）。

電路裡的參數一律以**弧度**的算式文字存（例如 pi/2），模擬、程式碼、QASM 都用這個；單位只是
「在閘屬性面板裡怎麼輸入、怎麼顯示」。選了「度」，輸入的數字就當作度數，存進電路時換成弧度算式：
90 → pi/2、45 → pi/4、30 → pi/6；不是 π 的簡單分數的（例如 37.3）寫成 37.3*pi/180；
含具名參數的（例如 theta）寫成 (theta)*pi/180。反過來顯示時，沒有具名參數的算式算成度數。
"""

from __future__ import annotations

import math
import re
from collections.abc import Container
from fractions import Fraction

from qcs.core.expr import ExprError, check_syntax, evaluate, free_names

RAD, DEG = "rad", "deg"
UNITS = (RAD, DEG)
_WRAPPED = re.compile(r"^\((.*)\)\*pi/180$")


def _unwrap(text: str) -> str | None:
    """`(…)*pi/180` 括號裡的內容；頭尾的括號不是同一對就回傳 None。

    `(theta)*pi/180+(phi)*pi/180` 的頭尾也像這個樣子，硬拆會變成讀不懂的 `theta)*pi/180+(phi`。"""
    match = _WRAPPED.match(text)
    if match is None:
        return None
    depth = 0
    for char in match.group(1):
        depth += (char == "(") - (char == ")")
        if depth < 0:
            return None
    return match.group(1)


def _clean_degrees(text: str) -> str:
    r"""去掉使用者可能順手寫上的度數符號：90°、90^\circ、90^{\circ}。"""
    return text.replace(r"^{\circ}", "").replace(r"^\circ", "").replace("°", "").strip()


def format_degrees(value: float) -> str:
    """度數的顯示：整數就不帶小數點，否則最多 10 位有效數字。"""
    rounded = round(value)
    if abs(value - rounded) < 1e-9:
        return str(int(rounded))
    return f"{value:.10g}"


def to_radian_text(text: str, unit: str, variables: Container[str] = ()) -> str:
    """使用者輸入的文字 → 存進電路的弧度算式。算不出來就丟 ExprError（白話訊息）。

    variables 是電路的具名參數（有參數叫 τ 時，τ 不是 2π）。"""
    text = text.strip()
    if unit != DEG:
        return text
    text = _clean_degrees(text)
    if free_names(text, variables):  # 含具名參數：沒辦法換成數字，整個乘上 π/180
        check_syntax(text)  # 數值由電路用參數的實際值檢查
        return f"({text})*pi/180"
    degrees = evaluate(text)
    ratio = Fraction(degrees / 180.0).limit_denominator(360)
    if abs(float(ratio) * 180.0 - degrees) < 1e-9:
        p, q = ratio.numerator, ratio.denominator
        if p == 0:
            return "0"
        sign = "-" if p < 0 else ""
        p = abs(p)
        top = "pi" if p == 1 else f"{p}*pi"
        return f"{sign}{top}" if q == 1 else f"{sign}{top}/{q}"
    return f"{degrees:.12g}*pi/180"


def from_radian_text(text: str, unit: str, variables: Container[str] = ()) -> str:
    """電路裡的弧度算式 → 輸入框要顯示的文字。"""
    if unit != DEG:
        return text
    inner = _unwrap(text.strip())
    if inner is not None:  # 之前用度輸入的含具名參數算式：還原成使用者寫的樣子
        return inner
    try:
        if free_names(text, variables):
            return f"({text})*180/pi"
        return format_degrees(evaluate(text) * 180.0 / math.pi)
    except ExprError:
        return text


NA = "N/A"


def format_phase(value: float | None, unit: str = RAD) -> str:
    """相位（弧度）的顯示；未定義（振幅是 0、混合態…）是 N/A，不是 0。

    弧度顯示成 π 的倍數（0.5000π），度顯示成 90.00°；和閘屬性面板選的角度單位一致。"""
    if value is None:
        return NA
    if unit == DEG:
        return f"{math.degrees(value):.2f}°"
    return f"{value / math.pi:.4f}π"
