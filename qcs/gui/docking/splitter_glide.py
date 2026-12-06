"""分割器的滑動：「畫布最大化」「程式碼展開」這類改變面板高度的動作，不是直接跳到新的大小，
而是用彈簧慢慢長過去（面板的內容隨著版面重排，邊界平順移動）。

- 可以隨時被打斷：中途再按一次，從畫面上現在的大小接著走向新的目標；
- 動態設定不是「開」就直接設定（和以前一樣）；
- 計時器只在滑動時跑，到位就停；分割器被 QtAds 刪掉（重排版面）就收掉這次動畫，不會出錯。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QSplitter

from qcs.gui.widgets.anim import SpringValue, animation_allowed


class SplitterGlide:
    def __init__(self, ctx: Any, splitter: QSplitter) -> None:
        self._ctx = ctx
        self._splitter = splitter
        self._start: list[int] = []
        self._target: list[int] = []
        self._spring = SpringValue(ctx, 1.0, response=0.32)
        self._spring.changed.connect(self._apply)

    def gliding(self) -> bool:
        return self._spring.running

    def to(self, sizes: list[int]) -> None:
        """滑到 sizes（各區塊的高度或寬度）。"""
        try:
            current = list(self._splitter.sizes())
            if len(sizes) != len(current):
                return
            if not animation_allowed(self._ctx) or current == list(sizes):
                self._target = []  # 舊的動畫不能在 jump 時又被畫一次
                self._spring.jump(1.0)
                self._splitter.setSizes(list(sizes))
                return
            self._start, self._target = current, list(sizes)  # 從現在畫面上的大小出發
            self._spring.jump(0.0)
            self._spring.retarget(1.0)
        except RuntimeError:  # 分割器已被刪除
            self._target = []
            self._spring.jump(1.0)

    def _apply(self, t: float) -> None:
        if not self._target:
            return
        try:
            if len(self._start) != self._splitter.count():
                return
            blend = [round(a + (b - a) * t) for a, b in zip(self._start, self._target, strict=True)]
            if t >= 0.999:
                blend = list(self._target)
            self._splitter.setSizes(blend)
        except RuntimeError:  # 先清掉目標，jump 才不會再進來一次（無窮遞迴）
            self._target = []
            self._spring.jump(1.0)
