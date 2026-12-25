"""讓捲動區裡的圖配合看得到的範圍。

整個面板多高由內容決定，圖不會自己配合：旁邊是一長排選項時，圖跟著變高，橫軸就在畫面外；
下面接著一長排設定時，面板拉得再大，圖也只有最小高度。
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QEvent, QObject, QPoint
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid

from qcs.gui.widgets.scroll_fade import FADE_HEIGHT


class VisibleHeight(QObject):
    """panel 是捲動區的內容；host 裡疊著 pages（說明、圖），每一頁最高只到看得到的底部。

    看得到的不到 least 就不再縮，改成往下捲；說明文字需要更高時以文字為準。
    fill：host 下面還有別的內容時，每一頁就固定成剩下的高度，底下只留一點露出後面的內容。"""

    def __init__(
        self,
        panel: QWidget,
        host: QWidget,
        pages: Sequence[QWidget],
        least: int,
        *,
        fill: bool = False,
    ) -> None:
        super().__init__(host)
        self._panel, self._host, self._pages, self._least = panel, host, tuple(pages), least
        self._fill = fill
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
            if self._fill:
                page.setFixedHeight(max(room - FADE_HEIGHT, self._least))
                continue
            needed = page.heightForWidth(self._host.width())
            page.setMaximumHeight(max(room, self._least, needed))
