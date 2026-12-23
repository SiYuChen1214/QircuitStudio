"""放置提示的磁吸滑動：拖著閘經過畫布時，虛線的「放這裡」框不是從一格跳到另一格，
而是用彈簧滑過去（像被磁鐵吸過去）。

只動提示框的「位置偏移」（QGraphicsItem.setPos），格子算法、放下的位置完全不變；
動態設定不是「開」就什麼都不做（框直接在新的格子上，和以前一樣）。
計時器只在框還在滑的時候跑，到位就停。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, QPointF

from qcs.gui.widgets.anim import SpringValue, animation_allowed


class SnapGlide:
    def __init__(self, ctx: Any, parent: QObject | None = None) -> None:
        self._ctx = ctx
        self._dx = SpringValue(ctx, 0.0, response=0.16, parent=parent)
        self._dy = SpringValue(ctx, 0.0, response=0.16, parent=parent)
        self._item = None
        self._cell: tuple[int, int] | None = None
        self._origin: QPointF | None = None  # 框現在「真正」所在格子的中心（場景座標）
        self._dx.changed.connect(self._apply)
        self._dy.changed.connect(self._apply)

    def gliding(self) -> bool:
        return self._dx.running or self._dy.running

    def offset(self) -> QPointF:
        return QPointF(self._dx.value, self._dy.value)

    def moved(self, item, cell: tuple[int, int], center: QPointF) -> None:
        """提示框換到了 cell（中心在 center）：從上一格的位置滑過來。"""
        self._item = item
        if self._cell is None or not animation_allowed(self._ctx):
            self._cell, self._origin = cell, center
            self._dx.jump(0.0)
            self._dy.jump(0.0)
            self._apply()
            return
        if cell == self._cell:
            return
        # 框現在畫在（新格子 + 目前偏移）；換格時把偏移改成「舊畫的位置 − 新格子」，再彈回 0
        shown = (self._origin or center) + self.offset()
        self._cell, self._origin = cell, center
        self._dx.jump(shown.x() - center.x())
        self._dy.jump(shown.y() - center.y())
        self._dx.retarget(0.0)
        self._dy.retarget(0.0)

    def reset(self) -> None:
        self._cell = None
        self._origin = None
        self._item = None
        self._dx.jump(0.0)
        self._dy.jump(0.0)

    def _apply(self, *_a) -> None:
        item = self._item
        if item is None:
            return
        try:
            item.setPos(self._dx.value, self._dy.value)
        except RuntimeError:  # 提示框已經被移除
            self._item = None
