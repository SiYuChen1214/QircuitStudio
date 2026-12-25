"""對話框。"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog


def release_when_closed(dialog: QDialog) -> None:
    """對話框關掉就釋放。

    父物件是主視窗的話，不刪就會一直留著：設定視窗一份有四百多個元件，之後每次換主題、換工作區
    都要替它們重新套樣式，程式會越用越慢。沒有父物件的由 Python 管，變數不用了就會釋放。"""
    if dialog.parent() is not None:
        dialog.finished.connect(dialog.deleteLater)
