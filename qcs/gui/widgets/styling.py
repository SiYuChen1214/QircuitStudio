"""在動態屬性變更後重新套用樣式。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QStyle, QWidget


def widget_style(widget: QWidget) -> QStyle:
    """保留元件指定的樣式及上層的區域樣式表。"""
    if widget.testAttribute(Qt.WidgetAttribute.WA_SetStyle):
        return widget.style()
    owner: QWidget | None = widget
    while owner is not None:
        if owner.styleSheet():
            return widget.style()
        owner = owner.parentWidget()
    # PySide6 6.12 的 QWidget.style() 會讓 QApplication 持有全域樣式的
    # Python 物件。切換主題後原生樣式已失效，舊物件仍在。直接向程式取用可避免累積。
    return QApplication.style()


def repolish(widget: QWidget) -> None:
    """屬性改變時，讓 Qt 重新計算樣式表的選擇器。"""
    style = widget_style(widget)
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
