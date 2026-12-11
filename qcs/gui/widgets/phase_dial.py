"""相位轉盤：一個色環加兩根指針，顯示「某個基底態的相位」從前到後怎麼轉。

色環和 PhaseWheel、狀態向量圖用同一個 phase_color（0 在右、逆時針增加）。after 的指針可以
由 set_progress(0..1) 沿著**較短的那條弧**從 before 轉到 after，播放時就是連續的動畫；
動畫只影響指針的畫法，數字永遠是快照的值（由面板的表格顯示）。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from qcs.core.inspector.metrics import wrap_pi
from qcs.core.viz import phase_color
from qcs.gui.metrics import PHASE_DIAL_MIN_SIZE


class PhaseDial(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("PhaseDial")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(PHASE_DIAL_MIN_SIZE, PHASE_DIAL_MIN_SIZE)
        self._accent = "#8b5cf6"
        self._text = QColor("#888888")
        self._muted = QColor("#888888")
        self._before: float | None = None  # 弧度；None＝沒有定義（不畫指針）
        self._after: float | None = None
        self._progress = 1.0

    def sizeHint(self) -> QSize:
        return QSize(120, 120)

    def set_colors(self, accent: str, text: str, muted: str) -> None:
        self._accent, self._text, self._muted = accent, QColor(text), QColor(muted)
        self.update()

    def set_phases(self, before: float | None, after: float | None) -> None:
        self._before, self._after = before, after
        self._progress = 1.0
        self.update()

    def set_progress(self, value: float) -> None:
        self._progress = max(0.0, min(1.0, value))
        self.update()

    def shown_after(self) -> float | None:
        """目前畫出的 after 指針角度：沿著較短的弧從 before 轉到 after。"""
        if self._after is None:
            return None
        if self._before is None:
            return self._after
        return self._before + wrap_pi(self._after - self._before) * self._progress

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) - 6
        center = QPointF(self.width() / 2, self.height() / 2)
        outer = QRectF(center.x() - side / 2, center.y() - side / 2, side, side)
        ring = side * 0.11
        grad = QConicalGradient(center, 0)
        for i in range(25):
            r, g, b = phase_color(2 * math.pi * (i % 24) / 24, self._accent)
            grad.setColorAt(min(i / 24, 1.0), QColor.fromRgbF(r, g, b))
        p.setPen(QPen(grad, ring))
        p.drawEllipse(outer.adjusted(ring / 2, ring / 2, -ring / 2, -ring / 2))
        radius = side / 2 - ring

        def point(angle: float, fraction: float = 1.0) -> QPointF:
            return QPointF(
                center.x() + radius * fraction * math.cos(angle),
                center.y() - radius * fraction * math.sin(angle),  # 逆時針為正
            )

        shown = self.shown_after()
        if self._before is not None:
            ghost = QColor(self._text)
            ghost.setAlpha(110)
            pen = QPen(ghost, 2, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(center, point(self._before))
        if shown is not None:
            p.setPen(QPen(self._text, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(center, point(shown))
            p.setBrush(QColor.fromRgbF(*phase_color(shown, self._accent)))
            p.drawEllipse(point(shown), 4, 4)
        else:
            p.setPen(self._muted)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "N/A")
