"""步驟條：逐步檢視的步驟滑桿。蘋果形式的軌道（見 `apple_slider.py`），每一步（每個閘）一個圓點，
走過的部分用強調色填滿，目前這一步是一顆白色大圓鈕。

繼承 QSlider（objectName 照舊 "InspectSlider"）：range／value／valueChanged／方向鍵／Tab 焦點都照舊，
原本把它當 QSlider 用的程式與測試不用改。差別只有畫法與滑鼠：
- 點哪裡就跳到最近的一步，按住左右拖動可以一路掃過去（拖動中每走到新的一步就送 valueChanged，
  逐步檢視是即時預覽，不寫進文件，所以不用等放開）；按下去圓鈕立刻放大；
- 目前的位置用彈簧滑過去（動態設定不是「開」就直接到位）：播放時圓鈕是流動的，不是一格一格跳；
- 步數太多、圓點排不下（間距太小）就只畫其中幾個，不會糊成一條粗線。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QWidget

from qcs.gui.widgets.anim import SpringValue
from qcs.gui.widgets.apple_slider import MARK_GAP_MIN, AppleSlider


class StepTrack(AppleSlider):
    def __init__(self, ctx: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(ctx, parent)
        self.setObjectName("InspectSlider")
        self.setProperty("qcsRole", "step-track")
        self._head = SpringValue(ctx, 0.0, response=0.22, parent=self)
        self._head.changed.connect(lambda _v: self.update())
        self.valueChanged.connect(lambda v: self._head.retarget(float(v)))
        self.rangeChanged.connect(lambda *_a: self._head.jump(float(self.value())))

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
