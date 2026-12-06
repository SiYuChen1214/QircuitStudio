"""程式碼的語法上色：OpenQASM 與 Python（Qiskit 程式碼）。

顏色全部取自設計權杖（不寫死）。選取行的高亮只用「背景」，所以不會蓋掉這裡的文字顏色。"""

from __future__ import annotations

import keyword
import re
from collections.abc import Mapping
from typing import Any

from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument

QASM_KEYWORDS = [
    "OPENQASM",
    "include",
    "qubit",
    "bit",
    "qreg",
    "creg",
    "gate",
    "input",
    "output",
    "measure",
    "reset",
    "barrier",
    "if",
    "else",
    "for",
    "while",
    "let",
    "const",
    "float",
    "int",
    "uint",
    "bool",
    "angle",
    "pi",
    "true",
    "false",
]
NUMBER = r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"
STRING = r'"[^"\n]*"|\'[^\'\n]*\''


def _format(color: str, *, italic: bool = False, bold: bool = False) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(color))
    if italic:
        fmt.setFontItalic(True)
    if bold:
        fmt.setFontWeight(QFont.Weight.Medium)
    return fmt


class CodeHighlighter(QSyntaxHighlighter):
    """language：「qasm」或「python」。"""

    def __init__(self, document: QTextDocument, language: str, tokens: Mapping[str, Any]) -> None:
        super().__init__(document)
        self.language = language
        self.set_tokens(tokens, rehighlight=False)

    def set_tokens(self, tokens: Mapping[str, Any], *, rehighlight: bool = True) -> None:
        keywords = QASM_KEYWORDS if self.language == "qasm" else keyword.kwlist
        comment = r"//.*" if self.language == "qasm" else r"#.*"
        # 後面的規則蓋過前面的：註解和字串最後，才不會被其他規則切碎
        self.rules: list[tuple[re.Pattern[str], int, QTextCharFormat]] = [
            (re.compile(NUMBER), 0, _format(tokens["gate.rotation"])),
            (
                re.compile(r"\b(?:" + "|".join(keywords) + r")\b"),
                0,
                _format(tokens["color.accent-text"], bold=True),
            ),
        ]
        gate_format = _format(tokens["gate.clifford"])
        if self.language == "qasm":
            # 每個敘述開頭的第一個字（閘名稱）
            self.rules.append((re.compile(r"^\s*([a-z][a-z0-9_]*)\b(?=[\s(])"), 1, gate_format))
        else:
            # qc.h(0) 這種呼叫的方法名稱
            self.rules.append((re.compile(r"\bqc(?:_x|_state)?\.([A-Za-z_]\w*)"), 1, gate_format))
        self.rules += [
            (re.compile(STRING), 0, _format(tokens["gate.phase"])),
            (re.compile(comment), 0, _format(tokens["color.text-muted"], italic=True)),
        ]
        if rehighlight:
            self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        for pattern, group, fmt in self.rules:
            for match in pattern.finditer(text):
                start, end = match.span(group)
                if end > start:
                    self.setFormat(start, end - start, fmt)
