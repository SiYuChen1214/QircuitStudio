"""輸入框的程式狀態：不合法（invalid）與不作用（inactive）。

一般、滑過、焦點、唯讀、停用是 Qt 自己知道的狀態，樣式表直接選得到（:hover、:focus、:read-only、
:disabled）。這兩種是程式的判斷（算式算不出來、目前的設定下這個值不會被用到），所以用動態屬性
`qcsState` 標在元件上，樣式表用 `[qcsState="invalid"]` 選（公開的樣式片段 API）。

原因一律要講出來：畫面上的說明文字由各面板放在欄位旁邊；這裡另外放進提示框與無障礙說明
（螢幕閱讀器會念），滑過去或用鍵盤移到欄位上也知道為什麼。
"""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QDoubleSpinBox,
    QLineEdit,
    QSpinBox,
    QWidget,
)

FieldState = Literal["invalid", "inactive"]
STATE_PROPERTY = "qcsState"
HOVER_PROPERTY = "qcsHover"  # 數字框滑鼠在上面（樣式表的 :hover 到不了上下箭頭那兩個小按鈕）
_ORIGINAL_TIP = "qcsStateOriginalTip"
_ORIGINAL_DESCRIPTION = "qcsStateOriginalDescription"


def repolish(widget: QWidget) -> None:
    """動態屬性改了，樣式表要重新套用才看得到（Qt 不會自己重算屬性選擇器）。"""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def set_role(widget: QWidget, role: str) -> None:
    """換 qcsRole（例如說明文字在一般的灰字 muted 和醒目的說明框 notice 之間切換）。"""
    if widget.property("qcsRole") == role:
        return
    widget.setProperty("qcsRole", role)
    repolish(widget)


def field_state(widget: QWidget) -> str | None:
    return widget.property(STATE_PROPERTY) or None


def set_field_state(widget: QWidget, state: FieldState | None, reason: str = "") -> None:
    """標上或清掉狀態。reason 是白話原因（state 為 None 時不用給）。

    原本的提示文字會先記下來，狀態清掉時放回去：例如具名參數的輸入框本來就有「可以寫算式」的提示。
    """
    if field_state(widget) == state and (state is None or widget.accessibleDescription() == reason):
        return
    if field_state(widget) is None and state is not None:
        widget.setProperty(_ORIGINAL_TIP, widget.toolTip())
        widget.setProperty(_ORIGINAL_DESCRIPTION, widget.accessibleDescription())
    original = widget.property(_ORIGINAL_TIP) or ""
    if state is None:
        widget.setToolTip(original)
        widget.setProperty(_ORIGINAL_TIP, None)
        widget.setAccessibleDescription(widget.property(_ORIGINAL_DESCRIPTION) or "")
        widget.setProperty(_ORIGINAL_DESCRIPTION, None)
    else:
        widget.setToolTip("\n\n".join(t for t in (reason, original) if t))
        widget.setAccessibleDescription(reason)
    widget.setProperty(STATE_PROPERTY, state)
    repolish(widget)


def show_value(spin: QSpinBox | QDoubleSpinBox, value: float) -> None:
    """把設定的值顯示在數字框，不觸發 valueChanged。

    值一樣就不碰。使用者每打一個字，設定就跟著改、再通知欄位更新；這時重寫文字會補零、加上千分位的
    逗號，游標卻留在原來的位置，下一個字就插錯地方（shots 打 12345 變成 12354，p₂ 打不出 0.015）。
    """
    if isinstance(spin, QDoubleSpinBox):
        value = round(value, spin.decimals())
    if spin.value() != value:
        with QSignalBlocker(spin):
            spin.setValue(value)


def finish_typing() -> None:
    """讓正在打字的欄位先套用，和按 Enter 或點別的地方一樣。執行命令、詢問要不要存檔之前呼叫。

    快捷鍵和選單不會移走焦點，打完才套用的欄位這時還是舊的值：畫面顯示新的角度，F5 算的卻是舊的，
    Ctrl+S 也存到舊的。
    """
    field = QApplication.focusWidget()
    if isinstance(field, QAbstractSpinBox):
        field.interpretText()
    elif isinstance(field, QLineEdit) and field.isModified() and field.hasAcceptableInput():
        field.editingFinished.emit()
    elif hasattr(field, "typing_finished"):  # 程式碼面板的 QASM 編輯器
        field.typing_finished.emit()


def set_spin_hover(spin: QAbstractSpinBox, hovered: bool) -> None:
    """數字框右邊的上下箭頭只在滑鼠移上去（或有焦點）時出現。停用、唯讀的數字框不出現。"""
    hovered = hovered and spin.isEnabled() and not spin.isReadOnly()
    if bool(spin.property(HOVER_PROPERTY)) == hovered:
        return
    spin.setProperty(HOVER_PROPERTY, hovered)
    repolish(spin)
