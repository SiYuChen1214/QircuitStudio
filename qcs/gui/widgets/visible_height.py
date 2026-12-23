"""讓圖不比看得到的範圍高。

結果面板放在捲動區裡，整個面板多高由最高的一欄決定。旁邊是一長排選項時，圖跟著變高，橫軸就在畫面外。
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QEvent, QObject, QPoint
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid


class VisibleHeight(QObject):
    """panel 是捲動區的內容；host 裡疊著 pages（說明、圖），每一頁最高只到看得到的底部。

    看得到的不到 least 就不再縮，改成往下捲；說明文字需要更高時以文字為準。"""

    def __init__(self, panel: QWidget, host: QWidget, pages: Sequence[QWidget], least: int) -> None:
        super().__init__(host)
        self._panel, self._host, self._pages, self._least = panel, host, tuple(pages), least
        self._area: QWidget | None = None
        panel.installEventFilter(self)
        host.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Show, QEvent.Type.Resize, QEvent.Type.Move):
            self._fit()
        return False

    def _fit(self) -> None:
        area = self._panel.parentWidget()
        if area is not self._area:  # 面板比看得到的範圍高時，拉動分隔線只有外層的捲動區會變
            if self._area is not None and isValid(self._area):
                self._area.removeEventFilter(self)
            self._area = area
            if area is not None:
                area.installEventFilter(self)
        if area is None:
            return
        room = area.height() - self._host.mapTo(self._panel, QPoint(0, 0)).y()
        for page in self._pages:
            needed = page.heightForWidth(self._host.width())
            page.setMaximumHeight(max(room, self._least, needed))
