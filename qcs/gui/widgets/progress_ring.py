"""進度環：一圈會被填滿的弧，從 12 點鐘方向順時針走。用在匯出圖片這類「一件一件做」的進度。

這是真的進度（做完幾件／共幾件），不是動畫：value 由呼叫的人設定，0～1。完成（1.0）時中間畫一個勾。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from qcs.gui.widgets.anim import tokens_of


class ProgressRing(QWidget):
    def __init__(self, ctx: Any = None, *, size: int = 22, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ProgressRing")
        self.setProperty("qcsRole", "progress-ring")
        self._ctx = ctx
        self._value = 0.0
        self.setFixedSize(QSize(size, size))

    def value(self) -> float:
        return self._value

    def setValue(self, value: float) -> None:
        value = max(0.0, min(1.0, float(value)))
        if value != self._value:
            self._value = value
            self.update()

    def paintEvent(self, _event) -> None:
        t = tokens_of(self._ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = 2.4
        rect = QRectF(self.rect()).adjusted(width, width, -width, -width)
        track = QPen(QColor(t["color.border-strong"]), width)
        p.setPen(track)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)
        if self._value > 0:
            arc = QPen(QColor(t["color.accent"]), width)
            arc.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(arc)
            # Qt 的角度單位是 1/16 度；12 點鐘＝90 度，順時針是負的
            p.drawArc(rect, 90 * 16, round(-self._value * 360 * 16))
        if self._value >= 1.0:
            tick = QPen(QColor(t["color.accent"]), width * 0.8)
            tick.setCapStyle(Qt.PenCapStyle.RoundCap)
            tick.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(tick)
            cx, cy, r = rect.center().x(), rect.center().y(), rect.width() / 2
            p.drawPolyline(
                [
                    QPointF(cx - r * 0.38, cy + r * 0.02),
                    QPointF(cx - r * 0.08, cy + r * 0.32),
                    QPointF(cx + r * 0.42, cy - r * 0.28),
                ]
            )
        p.end()
