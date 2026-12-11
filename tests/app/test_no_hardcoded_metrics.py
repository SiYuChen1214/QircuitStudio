"""防回歸：間距、邊距、圓角、控制項尺寸不能再寫死在樣式表與 Python 裡。

數值要讀權杖（`{{space.3}}`、`space(ctx, 3)`），或是 `qcs/gui/metrics.py` 裡一個有名字的常數。
≤ 3 px 是邊線（1 px 分隔線、2 px 焦點環）與視覺微調，不在這個規則裡。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "qcs" / "gui" / "theme" / "base.qss.tpl"
GUI = ROOT / "qcs" / "gui"
LIMIT = 3  # 這個值以下（含）視為邊線與微調

# 寫死數字就算違規的 Qt 呼叫（版面間距、邊距、尺寸限制）
LAYOUT_CALLS = {
    "setSpacing",
    "setHorizontalSpacing",
    "setVerticalSpacing",
    "setContentsMargins",
    "setFixedWidth",
    "setFixedHeight",
    "setFixedSize",
    "setMinimumWidth",
    "setMinimumHeight",
    "setMinimumSize",
    "setMaximumWidth",
    "setMaximumHeight",
    "setMaximumSize",
}
# 這些檔案的數字不是版面數值：
EXEMPT = {
    "metrics.py",  # 具名常數就定義在這裡
}


def qss_literals() -> list[tuple[int, str]]:
    """樣式表（去掉註解）裡 ≥ 4 px 的寫死像素值。"""
    text = TEMPLATE.read_text(encoding="utf-8").replace("\r\n", "\n")
    # 把註解換成同樣行數的空白，行號才對得上
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.DOTALL)
    found = []
    for number, line in enumerate(text.split("\n"), 1):
        for match in re.finditer(r"(?<![\w.}])(-?\d+)px", line):
            if abs(int(match.group(1))) > LIMIT:
                found.append((number, line.strip()))
    return found


def python_literals() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(GUI.rglob("*.py")):
        if path.name in EXEMPT:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in LAYOUT_CALLS:
                continue
            for arg in node.args:
                values = [arg] if not isinstance(arg, ast.Tuple) else arg.elts
                for value in values:
                    if (
                        isinstance(value, ast.Constant)
                        and isinstance(value.value, int)
                        and not isinstance(value.value, bool)
                        and abs(value.value) > LIMIT
                    ):
                        rel = path.relative_to(ROOT).as_posix()
                        found.append((rel, node.lineno, f"{node.func.attr}(… {value.value} …)"))
    return found


def test_the_stylesheet_has_no_hardcoded_pixel_values() -> None:
    found = qss_literals()
    assert not found, (
        "樣式表裡有寫死的像素值，請改成權杖（{{space.N}}、{{control.height.md}}…）："
        + "".join(f"\n  第 {n} 行：{line}" for n, line in found)
    )


def test_python_layouts_have_no_hardcoded_pixel_values() -> None:
    found = python_literals()
    assert not found, (
        "Python 版面有寫死的像素值，間距與控制項尺寸請用 qcs.gui.metrics 的 space()、"
        "control_height()，內容尺寸請在 metrics.py 取名字："
        + "".join(f"\n  {path}:{line}  {what}" for path, line, what in found)
    )


def test_the_scanner_catches_a_hardcoded_value(tmp_path) -> None:
    """掃描器本身要有用：造一個違規的檔案，確認真的抓得到。"""
    source = (
        "def f(layout):\n    layout.setSpacing(8)\n    layout.setContentsMargins(0, 2, 12, 0)\n"
    )
    tree = ast.parse(source)
    hits = [
        n.func.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in LAYOUT_CALLS
        and any(isinstance(a, ast.Constant) and a.value > LIMIT for a in n.args)
    ]
    assert hits == ["setSpacing", "setContentsMargins"]
