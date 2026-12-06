"""相位色環：和狀態向量長條用同一個函式（phase_color）上色（0 在右，逆時針增加）。"""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget

from qcs.app.angles import DEG, RAD, format_phase
from qcs.core.messages import lmsg
from qcs.core.viz import phase_color
from qcs.gui.widgets.rounded_tip import hide_tip, show_tip

SIZE = 64
RING_INNER, RING_OUTER = 9.0, 23.0  # 色環的環帶（離中心的像素距離），滑鼠在這裡才有相位提示


class PhaseWheel(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(SIZE, SIZE)
        self._accent = "#8b5cf6"  # 相位 0 的顏色；主題改變時由面板呼叫 set_accent
        self.setMouseTracking(True)
        self.unit = lambda: RAD  # 面板換成「回傳目前角度單位」的函式
        self.tokens = lambda: None  # 面板換成「回傳目前設計權杖」的函式（提示框的底色、圓角用）

    def set_accent(self, accent: str) -> None:
        """相位 0 的顏色（主題的強調色）。"""
        if accent != self._accent:
            self._accent = accent
            self.update()

    def phase_at(self, x: float, y: float) -> float | None:
        """滑鼠在色環上的哪個相位（弧度，0～2π，0 在右、逆時針增加）；不在環上就是 None。"""
        dx, dy = x - SIZE / 2, SIZE / 2 - y  # 畫面的 y 向下，相位向上為正
        radius = math.hypot(dx, dy)
        if not RING_INNER <= radius <= RING_OUTER:
            return None
        return math.atan2(dy, dx) % (2 * math.pi)

    def tip_text(self, phase: float) -> str:
        """提示：目前的角度單位為主，另一種單位放在括號裡，兩種都看得到。"""
        unit = self.unit()
        other = RAD if unit == DEG else DEG
        return lmsg(
            "gui.widgets.phase_wheel.01",
            unit=format_phase(phase, unit),
            other=format_phase(phase, other),
        )

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        phase = self.phase_at(pos.x(), pos.y())
        if phase is None:
            hide_tip()
        else:
            show_tip(self.tip_text(phase), event.globalPosition().toPoint(), self.tokens())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        hide_tip()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        # 黑底圓角：色環不管放在哪裡都一樣清楚
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(pal.color(pal.ColorRole.Window))
        tokens = self.tokens()
        radius = min(float(tokens["radius.lg"]), SIZE / 2) if tokens else 14.0
        p.drawRoundedRect(QRectF(0, 0, SIZE, SIZE), radius, radius)
        # QConicalGradient 的 0 度在右邊、逆時針，剛好符合「相位 0 在右」
        grad = QConicalGradient(SIZE / 2, SIZE / 2, 0)
        for i in range(25):
            r, g, b = phase_color(2 * math.pi * (i % 24) / 24, self._accent)
            grad.setColorAt(min(i / 24, 1.0), QColor.fromRgbF(r, g, b))
        p.setPen(QPen(grad, 6))
        p.drawEllipse(QRectF(17, 17, SIZE - 34, SIZE - 34))
        p.setPen(pal.color(pal.ColorRole.WindowText))
        f = p.font()
        f.setPixelSize(8)
        p.setFont(f)
        full = QRectF(0, 0, SIZE, SIZE)
        p.drawText(full, Qt.AlignmentFlag.AlignCenter, lmsg("core.viz.quantum_plots.03"))
        p.drawText(full, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter, "π/2")
        p.drawText(full, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, "3π/2")
        p.drawText(full, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "0")
        p.drawText(full, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "π")
