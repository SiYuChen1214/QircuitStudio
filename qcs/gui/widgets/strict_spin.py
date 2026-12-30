"""不會悄悄丟字的數字欄。

QSpinBox 預設在打字當下就擋掉不合格的字元：範圍 0～30 打「99」只剩 9，打「2.5」變成 25。
這裡讓打的字原樣留著，按 Enter 或離開欄位時，不合格就整個退回原本的值並說明原因。
合格的內容照舊邊打邊生效（欄位自己關掉 keyboardTracking 的除外）。
"""

from __future__ import annotations

import re

from PySide6.QtCore import QPoint
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox, QToolTip, QWidget

from qcs.core.messages import lmsg

_NUMBERISH = re.compile(r"[\s0-9eE.,+\-]*")


class _Strict:
    _before = None  # 開始打字之前的值

    def _wire(self) -> None:
        self.editingFinished.connect(self._forget)

    def _forget(self) -> None:
        self._before = None

    def keyPressEvent(self, event) -> None:
        if self._before is None and event.text().isprintable():
            self._before = self.value()
        super().keyPressEvent(event)

    def validate(self, text: str, pos: int):
        result = super().validate(text, pos)
        if result[0] == QValidator.State.Invalid:
            body = text.removeprefix(self.prefix()).removesuffix(self.suffix())
            if _NUMBERISH.fullmatch(body):
                return QValidator.State.Intermediate, text, pos
        return result

    def fixup(self, text: str) -> str:
        key = "gui.strict_spin.01" if isinstance(self, QSpinBox) else "gui.strict_spin.02"
        reason = lmsg(
            key,
            text=text.removeprefix(self.prefix()).removesuffix(self.suffix()).strip(),
            low=self.textFromValue(self.minimum()),
            high=self.textFromValue(self.maximum()),
        )
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), str(reason), self)
        # 打到一半的字首可能已經生效（99 的第一個 9）：整個退回打字前的值
        before = self.value() if self._before is None else self._before
        return f"{self.prefix()}{self.textFromValue(before)}{self.suffix()}"


class StrictSpinBox(_Strict, QSpinBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._wire()


class StrictDoubleSpinBox(_Strict, QDoubleSpinBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._wire()
