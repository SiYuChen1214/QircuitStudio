"""複製按鈕的回饋：按下之後，按鈕上的字短暫換成「✓ 已複製」，再變回原本的字。

只是回饋，複製本身由命令做（命令照舊會在狀態列顯示訊息）。連按會重新計時；
按鈕在這段時間被銷毀也不會出錯。動態設定不影響（只是換字，沒有動畫）。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QAbstractButton
from shiboken6 import isValid

FEEDBACK_MS = 1400
ORIGINAL = "qcsCopyOriginalText"


def flash_copied(button: QAbstractButton, ctx: Any, *, ms: int = FEEDBACK_MS) -> None:
    """把按鈕的字換成「已複製」ms 毫秒。"""
    if not isValid(button):
        return
    if button.property(ORIGINAL) is None:
        button.setProperty(ORIGINAL, button.text())
    button.setText("✓ " + ctx.tr("copy.done"))
    button.setProperty("qcsFeedback", "copied")
    _repolish(button)
    token = object()
    button._qcs_copy_token = token  # 之後又按一次：舊的計時到了不要動它

    def restore() -> None:
        if not isValid(button) or getattr(button, "_qcs_copy_token", None) is not token:
            return
        original = button.property(ORIGINAL)
        if original is not None:
            button.setText(str(original))
        button.setProperty(ORIGINAL, None)
        button.setProperty("qcsFeedback", None)
        _repolish(button)

    QTimer.singleShot(ms, restore)


def _repolish(button: QAbstractButton) -> None:
    style = button.style()
    style.unpolish(button)
    style.polish(button)
