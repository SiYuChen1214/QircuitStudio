"""直向捲動的選項欄：寬度至少放得下內容。

橫向捲軸是關的，內容比捲動區寬的時候，右邊會被切掉、也捲不到（大字級、英文介面、很長的選項名稱）。
固定寬度或讓版面自己決定都擋不住，所以把內容需要的寬度當成捲動區的最小寬度。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import QScrollArea, QSizePolicy, QWidget


class ColumnScroll(QScrollArea):
    def __init__(self, content: QWidget, name: str, *, width: int = 0) -> None:
        """width：平常的寬度；內容需要更寬時才跟著變寬。"""
        super().__init__()
        self._width = width
        self.setObjectName(name)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if width:
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setWidget(content)
        self.viewport().setAutoFillBackground(False)
        content.setAutoFillBackground(False)

    def _content_width(self) -> int:
        content = self.widget()
        if content is None:
            return self._width
        # 排在巢狀的列裡的元件變寬時，Qt 要等內容重排才會重算那一列。外面的版面先排到的話，
        # 會先拿到舊的寬度，換字級時就多畫一格切到的畫面，再跳到新的寬度
        if (layout := content.layout()) is not None:
            layout.activate()
        return max(self._width, content.minimumSizeHint().width())

    def minimumSizeHint(self) -> QSize:
        return QSize(self._content_width(), super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        width = self._content_width()
        return QSize(width if self._width else max(width, hint.width()), hint.height())

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # QScrollArea 本來就在看內容的事件；內容需要的大小變了，外面的版面也要重排
        if event.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()
        return super().eventFilter(watched, event)
