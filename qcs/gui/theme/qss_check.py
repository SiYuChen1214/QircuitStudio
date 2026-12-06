"""檢查一段 QSS 能不能被 Qt 解析。

Qt 遇到壞掉的樣式表不會丟例外，只會在主控台印一行警告，然後把「壞的那一處之後」的規則全部丟掉。
所以套用任何使用者片段之前，要先在一個暫時的元件上試一次，把 Qt 的警告攔下來，
壞的片段就只略過它自己，不拖累後面的好片段。

能抓到的：少了或多了 `}`、括號或引號沒成對（語法錯誤）、拼錯的屬性名（警告）。
抓不到的：Qt 本來就靜默忽略的東西，例如不認得的偽狀態、寫錯的選擇器、缺分號。
這些「沒效果但沒報錯」的情況，在《樣式片段指南》裡有排查步驟。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QToolButton,
    QWidget,
)

from qcs.core.messages import lmsg

_UNKNOWN_PROPERTY = re.compile(r"Unknown property (\S+)")
_PROBE_WIDGETS = (QLabel, QPushButton, QToolButton, QLineEdit, QComboBox, QSpinBox, QFrame)


@dataclass
class QssCheck:
    error: str = ""  # 有值＝語法壞了，這段不能套用
    warnings: list[str] = field(default_factory=list)  # 可以套用，但有可疑之處


def _qt_messages(css: str) -> list[str]:
    """在暫時的元件上套用這段 QSS，回傳 Qt 在這段時間印出的所有警告。"""
    messages: list[str] = []
    previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
    try:
        probe = QWidget()
        children = [cls(probe) for cls in _PROBE_WIDGETS]
        probe.setStyleSheet(css)
        probe.ensurePolished()
        for child in children:
            child.ensurePolished()  # 規則是在元件被「套樣式」時才解析，所以要逐一觸發
        probe.deleteLater()
    finally:
        qInstallMessageHandler(previous)
    return messages


def _unknown_properties(messages: list[str]) -> Counter[str]:
    found = (_UNKNOWN_PROPERTY.search(m) for m in messages)
    return Counter(m.group(1) for m in found if m)


def check_qss(css: str) -> QssCheck:
    """檢查一段 QSS。需要已經建立 QApplication。

    暫時的元件也會套用目前整個應用程式的樣式表（裡面可能已經有別的片段拼錯了屬性），
    所以先對「沒有片段」的元件跑一次當基準，扣掉基準裡已經有的警告，
    不然每個片段都會被算上別人的錯。
    """
    if not css.strip():
        return QssCheck()
    baseline = _qt_messages("")
    messages = _qt_messages(css)
    result = QssCheck()
    if any("Could not parse" in m for m in messages if m not in baseline):
        result.error = lmsg("gui.theme.qss_check.01")
    # 用計數相減：片段自己也拼錯同一個屬性時，次數會比基準多，仍然抓得到
    extra = _unknown_properties(messages) - _unknown_properties(baseline)
    for prop in extra:  # Qt 對每個元件都印一次，同一個屬性只報一次
        result.warnings.append(lmsg("gui.theme.qss_check.02", prop=prop))
    return result
