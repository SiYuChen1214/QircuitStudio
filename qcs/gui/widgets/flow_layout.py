"""放不下就換行的一排按鈕（FlowLayout，改寫自 Qt 官方範例）。

為什麼需要：停靠區可以拉得很窄（雜訊面板預設 365 px），英文標籤、大字級、寬鬆密度都會讓一排按鈕
變寬。用一般的 QHBoxLayout，整排的寬度就是面板的最小寬度，右邊會被切掉；這裡改成寬度夠時排一行、
不夠時往下折，面板的最小寬度只剩「最寬的那一顆按鈕」（第四份設計審查第 3 點：預留寬度）。
"""

from __future__ import annotations

from PySide6.QtCore import QMargins, QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QSizePolicy, QStyle, QWidget


class FlowLayout(QLayout):
    """由左到右排，放不下就換到下一行。間距沒指定時沿用樣式的版面間距（和 QHBoxLayout 一樣）。"""

    def __init__(self, parent: QWidget | None = None, spacing: int = -1) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    # ── QLayout 必須實作的部分 ─────────────────────────
    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:
        """想要的大小：全部排成一行。"""
        width, height = 0, 0
        gap = self._gap(Qt.Orientation.Horizontal)
        visible = [i for i in self._items if not i.isEmpty()]
        for n, item in enumerate(visible):
            hint = item.sizeHint()
            width += hint.width() + (gap if n else 0)
            height = max(height, hint.height())
        return QSize(width, height).grownBy(self.contentsMargins())

    def minimumSize(self) -> QSize:
        """最小寬度只到最寬的那一顆（其他的可以換行）。"""
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size.grownBy(self.contentsMargins())

    # ── 排版 ──────────────────────────────────────────
    def _gap(self, orientation: Qt.Orientation) -> int:
        if self._spacing >= 0:
            return self._spacing
        parent = self.parent()
        if isinstance(parent, QWidget):
            metric = (
                QStyle.PixelMetric.PM_LayoutHorizontalSpacing
                if orientation == Qt.Orientation.Horizontal
                else QStyle.PixelMetric.PM_LayoutVerticalSpacing
            )
            return parent.style().pixelMetric(metric, None, parent)
        if isinstance(parent, QLayout):
            return parent.spacing()
        return 0

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        """把項目排進 rect；回傳需要的總高度。apply=False 只算高度、不動元件。"""
        margins: QMargins = self.contentsMargins()
        area = rect.marginsRemoved(margins)
        across = self._gap(Qt.Orientation.Horizontal)
        down = self._gap(Qt.Orientation.Vertical)
        x, y, line_height = area.x(), area.y(), 0
        for item in self._items:
            if item.isEmpty():  # 隱藏的按鈕不佔位置
                continue
            hint = item.sizeHint()
            policy = item.widget().sizePolicy() if item.widget() else None
            if policy is not None and policy.horizontalPolicy() == QSizePolicy.Policy.Ignored:
                hint.setWidth(item.minimumSize().width())
            hint = hint.boundedTo(QSize(max(area.width(), 0), hint.height())).expandedTo(
                item.minimumSize()
            )
            if x > area.x() and x + hint.width() > area.right() + 1:
                x, y = area.x(), y + line_height + down
                line_height = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + across
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()
