"""扇形菜單：以滑鼠位置為圓心，常用的閘排成一圈，滑到哪個扇形就亮起來，點一下就放上去。

用在電路畫布：在空白處按滑鼠中鍵（或用命令「扇形選單」），選一個閘直接放在那一格。
這是「加上去」的選法，不取代右鍵選單（右鍵選單照舊，鍵盤也照舊能用）。

操作：
- 滑鼠：滑到扇形上會亮起來，點一下送出 `chosen`；點圓心、圓外、按 Esc 都是取消；
- 鍵盤：數字鍵 1～N 直接選第幾個，方向鍵左右轉著選、Enter 送出；
- 動態設定「開」：選單從圓心彈出（縮放＋淡入），其他直接出現。
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

from qcs.gui.widgets.anim import SpringValue, tokens_of

OUTER = 108.0  # 外圈半徑
INNER = 34.0  # 圓心（取消區）半徑
GAP_DEG = 1.5  # 扇形之間的縫


class RadialMenu(QWidget):
    chosen = Signal(str)  # 閘代號
    cancelled = Signal()

    def __init__(
        self,
        items: list[tuple[str, str]],
        ctx: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        flags = Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
        super().__init__(parent, flags)
        self.setObjectName("RadialMenu")
        self.setProperty("qcsRole", "radial-menu")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._ctx = ctx
        self.items = items  # [(代號, 顯示的字)]
        self._hover: int | None = None
        self._done = False
        size = int(OUTER * 2 + 8)
        self.setFixedSize(QSize(size, size))
        self._pop = SpringValue(ctx, 1.0, response=0.2, parent=self)
        self._pop.changed.connect(lambda _v: self.update())

    # ── 開、關 ──
    def popup_at(self, global_pos: QPoint) -> None:
        """圓心放在 global_pos（限制在螢幕範圍內）。"""
        screen = QApplication.screenAt(global_pos) or QApplication.primaryScreen()
        geom = screen.availableGeometry()
        half = self.width() // 2
        x = min(max(global_pos.x(), geom.left() + half), geom.right() - half)
        y = min(max(global_pos.y(), geom.top() + half), geom.bottom() - half)
        self.move(x - half, y - half)
        self._pop.jump(0.55)
        self.show()
        self.setFocus()
        self._pop.retarget(1.0)  # 動態「開」才有彈出的縮放；其他直接 1.0

    def _finish(self, gate: str | None) -> None:
        if self._done:
            return
        self._done = True
        self.close()
        if gate is None:
            self.cancelled.emit()
        else:
            self.chosen.emit(gate)

    def hideEvent(self, event) -> None:
        if not self._done:
            self._done = True
            self.cancelled.emit()  # 點到選單外面（Popup 自動關閉）也算取消
        super().hideEvent(event)

    # ── 幾何：第 0 個在正上方，順時針排 ──
    def _sector_at(self, pos: QPointF) -> int | None:
        c = QPointF(self.width() / 2, self.height() / 2)
        dx, dy = pos.x() - c.x(), pos.y() - c.y()
        radius = math.hypot(dx, dy)
        if radius < INNER or radius > OUTER or not self.items:
            return None
        angle = (math.degrees(math.atan2(dx, -dy)) + 360.0) % 360.0  # 0 = 正上方，順時針
        width = 360.0 / len(self.items)
        return int(((angle + width / 2) % 360.0) // width)

    def sector_center(self, index: int) -> QPointF:
        """第 index 個扇形的中心點（元件座標），測試與標籤用。"""
        width = 360.0 / len(self.items)
        angle = math.radians(index * width)
        r = (INNER + OUTER) / 2
        c = QPointF(self.width() / 2, self.height() / 2)
        return QPointF(c.x() + r * math.sin(angle), c.y() - r * math.cos(angle))

    def hovered(self) -> int | None:
        return self._hover

    # ── 滑鼠與鍵盤 ──
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        hover = self._sector_at(event.position())
        if hover != self._hover:
            self._hover = hover
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        # 中鍵開的選單：放開中鍵不選，之後點左鍵才選
        if event.button() != Qt.MouseButton.LeftButton:
            return
        index = self._sector_at(event.position())
        self._finish(self.items[index][0] if index is not None else None)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._finish(None)
        elif Qt.Key.Key_1 <= key <= Qt.Key.Key_9 and key - Qt.Key.Key_1 < len(self.items):
            self._finish(self.items[key - Qt.Key.Key_1][0])
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            self._hover = 0 if self._hover is None else (self._hover + 1) % len(self.items)
            self.update()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            self._hover = (
                len(self.items) - 1 if self._hover is None else (self._hover - 1) % len(self.items)
            )
            self.update()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._hover is not None:
            self._finish(self.items[self._hover][0])
        else:
            super().keyPressEvent(event)

    # ── 畫 ──
    def paintEvent(self, _event) -> None:
        t = tokens_of(self._ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = max(0.0, min(1.2, self._pop.value))
        c = QPointF(self.width() / 2, self.height() / 2)
        p.translate(c)
        p.scale(scale, scale)
        p.setOpacity(max(0.0, min(1.0, (scale - 0.55) / 0.45)))
        p.translate(-c)
        count = len(self.items)
        if count == 0:
            p.end()
            return
        width = 360.0 / count
        outer = QRectF(c.x() - OUTER, c.y() - OUTER, OUTER * 2, OUTER * 2)
        inner = QRectF(c.x() - INNER, c.y() - INNER, INNER * 2, INNER * 2)
        base = QColor(t["color.card"])
        base.setAlpha(240)
        border = QColor(t["color.border-strong"])
        for i, (_gate, label) in enumerate(self.items):
            # Qt 的角度：0 在右邊、逆時針；第 0 個扇形要在正上方、順時針
            start = 90.0 - i * width + width / 2 - GAP_DEG / 2
            path = QPainterPath()
            path.arcMoveTo(outer, start)
            path.arcTo(outer, start, -(width - GAP_DEG))
            path.arcTo(inner, start - (width - GAP_DEG), width - GAP_DEG)
            path.closeSubpath()
            active = i == self._hover
            p.setPen(QPen(QColor(t["color.accent"]) if active else border, 1.4))
            p.setBrush(QColor(t["color.accent"]) if active else base)
            p.drawPath(path)
            center = self.sector_center(i)
            p.setPen(QColor(t["color.on-accent"] if active else t["color.text"]))
            font = p.font()
            font.setPixelSize(16)
            font.setWeight(font.Weight.DemiBold)
            p.setFont(font)
            box = QRectF(center.x() - 24, center.y() - 12, 48, 24)
            p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), label)
        # 圓心：取消
        p.setPen(QPen(border, 1.4))
        p.setBrush(base)
        p.drawEllipse(inner)
        p.setPen(QColor(t["color.text-muted"]))
        font = p.font()
        font.setPixelSize(14)
        p.setFont(font)
        p.drawText(inner, int(Qt.AlignmentFlag.AlignCenter), "✕")
        p.end()
