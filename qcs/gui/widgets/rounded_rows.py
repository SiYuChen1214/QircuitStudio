"""表格「整列選取」的圓角高亮。

為什麼要自己畫：Qt 的表格選取是逐格畫方塊（每個儲存格各畫一個矩形），樣式表的 border-radius 管不到，
所以被選中的那一列是一條方形的長條，蓋在圓角的介面上很突兀。這裡改成：整列連成一個圓角矩形——
第一格只有左邊兩個角是圓的、最後一格只有右邊兩個角是圓的、中間的格子是直的，接起來就是一條
兩端圓的長條。圓角大小與顏色讀設計權杖（由 ThemeEngine 更新 RowStyle）。

由應用程式層的過濾器（theme/engine.py 的 RoundedPopupFilter）自動套給「整列選取、而且沒有自己
自訂繪製器」的表格，所以之後新增的表格不用一個一個處理；有自訂繪製器的表格維持原樣。
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
)


@dataclass
class RowStyle:
    """目前主題的列選取外觀（所有表格共用一份，換主題時整份換掉）。"""

    radius: float = 8.0
    fill: str = "#0066cc"
    text: str = "#ffffff"
    line: str = "#3a3a3c"  # 列與列之間的細分隔線


class RoundedRowDelegate(QStyledItemDelegate):
    def __init__(self, view: QTableView, style: RowStyle) -> None:
        super().__init__(view)
        self._style = style

    BAR_INSET = 2  # 選取的長條上下各內縮幾像素：像一顆浮起來的膠囊，不貼著上下的分隔線

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            self._paint_bar(painter, option, index)
        else:
            super().paint(painter, option, index)
        self._paint_separator(painter, option, index, selected)

    def _paint_separator(self, painter, option, index, selected: bool) -> None:
        """列與列之間只畫橫的細線（Qt 的格線關掉了：直線會穿過選取的長條、橫線會在長條上下凸出來）。
        選取列自己的上下、以及最後一列的下面都不畫。"""
        model = index.model()
        view = self.parent()
        row = index.row()
        if selected or row >= model.rowCount(index.parent()) - 1:
            return
        selection = view.selectionModel() if view is not None else None
        if selection is not None and selection.isRowSelected(row + 1, index.parent()):
            return  # 下一列是選取的長條：它的上緣不畫線
        painter.save()
        painter.setPen(QPen(QColor(self._style.line), 1))
        y = option.rect.bottom()
        painter.drawLine(option.rect.left(), y, option.rect.right(), y)
        painter.restore()

    def _paint_bar(self, painter, option, index) -> None:
        style = self._style
        model = index.model()
        last = model.columnCount(index.parent()) - 1
        # 相鄰的格子各往中間多畫 1 像素（重疊）：兩個格子的邊緣各自抗鋸齒，剛好接在一起會露出一條淡淡的縫
        left_overlap = 1 if index.column() > 0 else 0
        right_overlap = 1 if index.column() < last else 0
        rect = QRectF(option.rect).adjusted(
            -left_overlap, self.BAR_INSET, right_overlap, -self.BAR_INSET
        )
        radius = min(style.radius, rect.height() / 2)
        path = QPainterPath()
        # 先畫整格的圓角矩形，再用「聯集」把不該圓的那一側補成直角（和旁邊的格子接起來）。
        # 不能直接 addRect：QPainterPath 預設是奇偶填色，重疊的部分會被挖空，格子之間就出現缺口
        path.addRoundedRect(rect, radius, radius)
        if index.column() > 0:  # 左邊接著前一格：補回左側的直角
            square = QPainterPath()
            square.addRect(QRectF(rect.left(), rect.top(), radius, rect.height()))
            path = path.united(square)
        if index.column() < last:  # 右邊接著下一格：補回右側的直角
            square = QPainterPath()
            square.addRect(QRectF(rect.right() - radius, rect.top(), radius, rect.height()))
            path = path.united(square)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillPath(path, QBrush(QColor(style.fill)))
        painter.restore()
        # 其餘（文字、勾選符號…）照原本的畫法，只是不要再畫一次方形的選取底色
        plain = QStyleOptionViewItem(option)
        plain.state &= ~QStyle.StateFlag.State_Selected
        plain.state &= ~QStyle.StateFlag.State_HasFocus  # 沒有選取就不畫焦點框（它是方的）
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.HighlightedText):
            plain.palette.setColor(role, QColor(style.text))
        # 樣式表的 selection-background-color 會被放進選項的調色盤，Qt 照樣會畫一次方形的選取底色
        # （只清掉 State_Selected 擋不住）：把選取底色換成透明，只留上面畫的圓角那一份
        plain.palette.setColor(QPalette.ColorRole.Highlight, QColor(0, 0, 0, 0))
        plain.backgroundBrush = QBrush(Qt.BrushStyle.NoBrush)
        super().paint(painter, plain, index)


def wants_rounded_rows(view: QAbstractItemView) -> bool:
    """整列選取、而且還在用 Qt 預設的繪製器（沒有自訂）的表格才套用。"""
    if not isinstance(view, QTableView):
        return False
    if view.selectionBehavior() != QAbstractItemView.SelectionBehavior.SelectRows:
        return False
    delegate = view.itemDelegate()
    return type(delegate) is QStyledItemDelegate or delegate is None


def install(view: QTableView, style: RowStyle) -> bool:
    """套用圓角列選取；回傳有沒有套用（已經套過、或表格不符合條件就不做）。"""
    if view.property("qcsRoundedRows"):
        return False
    if not wants_rounded_rows(view):
        return False
    view.setItemDelegate(RoundedRowDelegate(view, style))
    view.setShowGrid(False)  # 格線由繪製器自己畫（只有橫的細線），Qt 的格線會穿過選取的長條
    view.setProperty("qcsRoundedRows", True)
    # 屬性變了，樣式表要重新套用（QSS 的 [qcsRoundedRows="true"] 才會生效）
    view.style().unpolish(view)
    view.style().polish(view)
    return True


__all__ = ["RoundedRowDelegate", "RowStyle", "install", "wants_rounded_rows"]
