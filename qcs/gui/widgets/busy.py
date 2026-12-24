"""進行中指示：背景還在算東西（模擬、掃描、轉譯、IBM 排隊）時，一排會起伏的小長條、圓點，或轉圈的環。

只在「真的有工作在做」的時候動：呼叫 set_active(True) 才開計時器，False、隱藏、被銷毀都會停。
動態設定不是「開」的時候不動（畫成靜止的一排），但還是看得出「進行中」。

三種畫法（style）：
- "bars"：電平，幾根高低不同的長條依序起伏（預設）；
- "dots"：點陣波，一排圓點依序放大縮小；
- "ring"：一小段弧沿著圓環轉，和文字排在同一行時用（正方形，和一個字差不多大）。
"""

from __future__ import annotations

import math
import time
from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from qcs.gui.widgets.anim import animation_allowed, tokens_of

STYLES = ("bars", "dots", "ring")
COUNT = 5
PERIOD = 1.1  # 一個起伏循環、或轉一圈（秒）
RING_SIZE = 16
RING_WIDTH = 2.0
RING_ARC = 100  # 弧的長度（度）
TICK_MS = 33  # 每秒 30 格


class BusyIndicator(QWidget):
    def __init__(self, ctx: Any = None, *, style: str = "bars", parent: QWidget | None = None):
        super().__init__(parent)
        if style not in STYLES:
            raise ValueError(style)
        self.setObjectName("BusyIndicator")
        self.setProperty("qcsRole", "busy")
        self._ctx = ctx
        self.style_name = style
        self._active = False
        self._t0 = time.monotonic()
        self._timer = QTimer(self)
        # 粗略計時器在 Windows 只有 15.6 毫秒的解析度，連續的波形會忽快忽慢
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.update)
        self.setFixedSize(QSize(RING_SIZE, RING_SIZE) if style == "ring" else QSize(30, 16))

    def active(self) -> bool:
        return self._active

    def animating(self) -> bool:
        """計時器正在跑（只有「進行中」而且動態是「開」才會）。"""
        return self._timer.isActive()

    def set_active(self, active: bool) -> None:
        if active == self._active:
            return
        self._active = active
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        should = self._active and self.isVisible() and animation_allowed(self._ctx)
        if should and not self._timer.isActive():
            self._t0 = time.monotonic()
            self._timer.start()
        elif not should and self._timer.isActive():
            self._timer.stop()

    def showEvent(self, event) -> None:
        self._sync_timer()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _level(self, i: int) -> float:
        """第 i 個元素現在的高度（0.25～1）。靜止時是固定的高低。"""
        if not self._active:
            return 0.25
        if not animation_allowed(self._ctx):
            return (0.45, 0.8, 1.0, 0.8, 0.45)[i % COUNT]
        phase = (time.monotonic() - self._t0) / PERIOD * 2 * math.pi - i * 0.7
        return 0.25 + 0.75 * (0.5 + 0.5 * math.sin(phase))

    def turn(self) -> float:
        """環轉到哪裡了（0～1 圈，順時針）。不動的時候弧停在正上方。"""
        if not self.animating():
            return 0.0
        return ((time.monotonic() - self._t0) / PERIOD) % 1.0

    def _paint_ring(self, p: QPainter, track: QColor, color: QColor) -> None:
        side = RING_SIZE - RING_WIDTH - 1
        rect = QRectF(0, 0, side, side)
        rect.moveCenter(QRectF(self.rect()).center())  # 格子可以比環寬，環仍是圓的
        p.setPen(QPen(track, RING_WIDTH))
        p.drawEllipse(rect)
        if self._active:
            p.setPen(QPen(color, RING_WIDTH, c=Qt.PenCapStyle.RoundCap))
            # Qt 的角度單位是 1/16 度，3 點鐘是 0、逆時針為正
            start = 90 - self.turn() * 360 + RING_ARC / 2
            p.drawArc(rect, round(start * 16), -RING_ARC * 16)

    def paintEvent(self, _event) -> None:
        t = tokens_of(self._ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(t["color.accent"] if self._active else t["color.border-strong"])
        if self.style_name == "ring":
            self._paint_ring(p, QColor(t["color.border-strong"]), color)
            p.end()
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        w, h = self.width(), self.height()
        step = w / COUNT
        for i in range(COUNT):
            level = self._level(i)
            cx = step * (i + 0.5)
            if self.style_name == "bars":
                bar_w = step * 0.52
                bar_h = max(3.0, h * level)
                p.drawRoundedRect(QRectF(cx - bar_w / 2, (h - bar_h) / 2, bar_w, bar_h), 1.5, 1.5)
            else:
                r = 1.6 + 2.2 * level
                p.drawEllipse(QRectF(cx - r, h / 2 - r, 2 * r, 2 * r))
        p.end()
