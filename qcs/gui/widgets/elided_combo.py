"""名稱放不下時以「…」結尾的下拉選單。

寬度不跟著最長的選項走的選單（使用者取的名稱、範本、變數、英文介面）用它：Qt 的下拉選單放不下時
直接切在字的中間，看起來像畫錯。展開的清單照樣顯示完整名稱。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QStyle, QStyleOptionComboBox, QStylePainter

from qcs.gui.widgets.styling import widget_style


class ElidedCombo(QComboBox):
    def paintEvent(self, _event) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        field = widget_style(self).subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, self
        )
        option.currentText = self.fontMetrics().elidedText(
            option.currentText, Qt.TextElideMode.ElideRight, field.width()
        )
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        painter.end()
