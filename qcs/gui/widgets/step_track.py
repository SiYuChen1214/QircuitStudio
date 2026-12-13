"""步驟條：逐步檢視的步驟滑桿。蘋果形式的軌道（見 `apple_slider.py`），每一步（每個閘）一個圓點，
走過的部分用強調色填滿，目前這一步是帶光暈的藍色圓鈕。

繼承 QSlider（objectName 照舊 "InspectSlider"）：range／value／valueChanged／方向鍵／Tab 焦點都照舊，
原本把它當 QSlider 用的程式與測試不用改。差別只有畫法與滑鼠：
- 點哪裡就跳到最近的一步，按住左右拖動可以一路掃過去（拖動中每走到新的一步就送 valueChanged，
  逐步檢視是即時預覽，不寫進文件，所以不用等放開）；按下去圓鈕立刻放大；
- 目前的位置用彈簧滑過去（動態設定不是「開」就直接到位）：播放時圓鈕是流動的，不是一格一格跳；
- 步數太多、圓點排不下（間距太小）就只畫其中幾個，不會糊成一條粗線；
- 逐步檢視在「固定基準」模式時，基準那一步多畫一個空心圈（set_base）。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from qcs.gui.widgets.anim import SpringValue, tokens_of
from qcs.gui.widgets.apple_slider import (
    DISABLED_OPACITY,
    MARK_GAP_MIN,
    THUMB_R,
    THUMB_W,
    AppleSlider,
)

BASE_RING_R = THUMB_R * 0.75  # 比圓鈕小一點：圓鈕停在基準上時，圈畫在圓鈕裡面
# 至少六顆圓鈕寬：再窄，白色圓鈕幾乎蓋滿整條軌道，看起來像開關而不是滑桿（使用者回報）
MIN_TRACK_WIDTH = int(THUMB_W * 6)


class StepTrack(AppleSlider):
    def __init__(self, ctx: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(ctx, parent)
        self.setObjectName("InspectSlider")
        self.setProperty("qcsRole", "step-track")
        self.setMinimumWidth(MIN_TRACK_WIDTH)
        self._head = SpringValue(ctx, 0.0, response=0.22, parent=self)
        self._head.changed.connect(lambda _v: self.update())
        self.valueChanged.connect(lambda v: self._head.retarget(float(v)))
        self.rangeChanged.connect(lambda *_a: self._head.jump(float(self.value())))
        self._base: int | None = None

    def set_base(self, step: int | None) -> None:
        """固定基準模式的基準步驟（畫一個空心圈）；None＝不畫。"""
        if step != self._base:
            self._base = step
            self.update()

    def base(self) -> int | None:
        return self._base

    def base_ring_color_key(self) -> str:
        """基準圈壓在圓鈕上時用它自己的對比色；移開時用面板文字色。"""
        if self._base is None:
            return "color.text"
        gap = abs(self._x_of(self._base) - self._x_of(self.head()))
        if gap < THUMB_W / 2 * self.thumb_scale():
            return "slider.thumb.on" if self.isEnabled() else "color.accent"
        return "color.text"

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._base is None or not self.minimum() <= self._base <= self.maximum():
            return
        t = tokens_of(self._ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else DISABLED_OPACITY)
        p.setPen(QPen(QColor(t[self.base_ring_color_key()]), 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(self._x_of(self._base), self.height() / 2), BASE_RING_R, BASE_RING_R)
        p.end()

    def head(self) -> float:
        """圓鈕現在畫在第幾步（彈簧途中是小數）。"""
        return self._head.value

    # ── 幾何（保留原本的名字，測試與別處在用）──
    def _span(self) -> tuple[float, float]:
        return self.track_span()

    def _x_of(self, step: float) -> float:
        count = self.maximum() - self.minimum()
        if count <= 0:
            return self.track_span()[0]
        return self.x_of_fraction((step - self.minimum()) / count)

    def _step_at(self, x: float) -> int:
        return self.value_at(x)

    # ── 蘋果滑桿的掛鉤 ──
    def display_fraction(self) -> float:
        count = self.maximum() - self.minimum()
        return (self._head.value - self.minimum()) / count if count > 0 else 0.0

    def mark_fractions(self) -> list[tuple[float, bool]]:
        count = self.maximum() - self.minimum()
        if count <= 0:
            return []
        left, right = self.track_span()
        gap = (right - left) / count
        stride = max(1, round(MARK_GAP_MIN / gap)) if gap < MARK_GAP_MIN else 1
        return [(i / count, i % stride == 0) for i in range(count + 1)]
