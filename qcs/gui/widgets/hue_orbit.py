"""色相軌道：一圈彩色的環，圓點沿著環走，圓點在哪裡就是哪個色相；中間是目前挑到的顏色。

用在外觀設定挑強調色：拖圓點繞一圈就能看遍所有色相，比色塊或色碼直覺。只換「色相」，
飽和度與明度沿用目前的強調色（所以不會挑出一個太暗或太灰的顏色）。

拖動中只送 `previewed`（中間的顏色預覽跟著變）；放開（或鍵盤方向鍵）才送 `committed`——
換強調色會重新套用整個介面的樣式，拖動時每個像素都做一次太重了。
真正寫入設定仍然走外觀視窗原本的 `_set_accent`（對比度修正照常）。
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from qcs.gui.widgets.anim import SpringValue, tokens_of
from qcs.gui.widgets.apple_slider import DISABLED_OPACITY, PRESS_GROW, THUMB_W, paint_thumb

RING_W = 12.0
KEY_STEP = 5.0  # 方向鍵一次轉幾度
MIN_SATURATION = 0.35  # 灰的起點（沒有色相可言）：用這個飽和度，避免整圈都是灰
MIN_VALUE = 0.55


class HueOrbit(QWidget):
    previewed = Signal(str)  # 拖動中：#rrggbb
    committed = Signal(str)  # 放開、鍵盤

    def __init__(self, color: str = "#0066cc", ctx: Any = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("HueOrbit")
        self.setProperty("qcsRole", "hue-orbit")
        self._ctx = ctx
        self._dragging = False
        self._press = SpringValue(ctx, 0.0, response=0.14, parent=self)
        self._press.changed.connect(lambda _v: self.update())
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(QSize(144, 144))  # 圓鈕比環寬，貼著邊的時候才不會被切掉
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hue, self._sat, self._val = 0.0, 0.7, 0.9
        self.set_color(color)

    # ── 顏色 ──
    def hue(self) -> float:
        """0～360 度。"""
        return self._hue

    def color(self) -> str:
        c = QColor.fromHsvF(self._hue / 360.0, self._sat, self._val)
        return c.name()

    def set_color(self, color: str) -> None:
        """程式設定（不送訊號）：目前的強調色改了，圓點移過去。灰色（沒有色相）時保留原本的色相。"""
        c = QColor(color)
        if not c.isValid():
            return
        h, s, v, _a = c.getHsvF()
        if h >= 0:
            self._hue = h * 360.0
        self._sat = max(s, MIN_SATURATION)
        self._val = max(v, MIN_VALUE)
        self.update()

    # ── 幾何：0 度在右邊、逆時針增加（和相位色環一致） ──
    def _center(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() / 2)

    def _radius(self) -> float:
        return min(self.width(), self.height()) / 2 - THUMB_W / 2 - 5

    def _handle_pos(self) -> QPointF:
        angle = math.radians(self._hue)
        c, r = self._center(), self._radius()
        return QPointF(c.x() + r * math.cos(angle), c.y() - r * math.sin(angle))

    def _hue_at(self, pos: QPointF) -> float:
        c = self._center()
        return math.degrees(math.atan2(c.y() - pos.y(), pos.x() - c.x())) % 360.0

    # ── 滑鼠與鍵盤 ──
    def _move_to(self, pos: QPointF) -> None:
        self._hue = self._hue_at(pos)
        self.update()
        self.previewed.emit(self.color())

    def thumb_scale(self) -> float:
        """圓點現在的大小（按下去放大）。"""
        return 1.0 + PRESS_GROW * self._press.value

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._press.retarget(1.0)  # 按下去，圓點馬上放大
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._move_to(event.position())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._move_to(event.position())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._press.retarget(0.0)
            self.committed.emit(self.color())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        step = {Qt.Key.Key_Left: KEY_STEP, Qt.Key.Key_Up: KEY_STEP, Qt.Key.Key_Right: -KEY_STEP,
                Qt.Key.Key_Down: -KEY_STEP}.get(event.key())  # fmt: skip
        if step is None:
            super().keyPressEvent(event)
            return
        self._hue = (self._hue + step) % 360.0
        self.update()
        self.committed.emit(self.color())
        event.accept()

    # ── 畫 ──
    def paintEvent(self, _event) -> None:
        t = tokens_of(self._ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, r = self._center(), self._radius()
        if self.isEnabled():
            gradient = QConicalGradient(c, 0.0)  # 0 度在右邊、逆時針
            for i in range(0, 13):
                gradient.setColorAt(i / 12, QColor.fromHsvF((i % 12) / 12, self._sat, self._val))
            p.setBrush(QBrush(gradient))
            fill = QColor(self.color())
        else:
            # 只改繪製，不把灰色寫回色相或手動色碼。
            fill = QColor.fromHsv(0, 0, QColor(t["color.text-muted"]).value())
            p.setOpacity(DISABLED_OPACITY)
            p.setBrush(fill)
        # 色相環畫成「填色的圓環」（外圓減內圓），不靠漸層的筆畫：不受筆刷、筆的狀態影響
        band = QPainterPath()
        band.addEllipse(c, r + RING_W / 2, r + RING_W / 2)
        band.addEllipse(c, r - RING_W / 2, r - RING_W / 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(band)
        # 中間：目前的顏色
        p.setBrush(fill)
        inner = r - RING_W / 2 - 8
        p.drawEllipse(c, inner, inner)
        # 圓點：蘋果的白色圓鈕（有陰影），中間填目前的顏色；按下去放大
        # 膠囊的長軸順著環的切線（環上 θ 度的切線方向是 θ + 90 度；畫面 y 軸向下，所以取負）
        paint_thumb(
            p,
            self._handle_pos(),
            self.thumb_scale(),
            t,
            fill=fill,
            angle=-(self._hue + 90.0),
        )
        if self.hasFocus():
            p.setPen(QPen(QColor(t["color.accent"]), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)  # 上一步的筆刷是實心的，不清掉整圈會被塗滿
            p.drawEllipse(QRectF(2, 2, self.width() - 4, self.height() - 4))
        p.end()
