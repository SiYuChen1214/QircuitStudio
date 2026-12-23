"""分割器的滑動：「畫布最大化」「程式碼展開」這類改變面板高度的動作，不是直接跳到新的大小，
而是用彈簧慢慢長過去（面板的內容隨著版面重排，邊界平順移動）。

- 可以隨時被打斷：中途再按一次，從畫面上現在的大小接著走向新的目標；
- 動態設定不是「開」就直接設定（和以前一樣）；
- 計時器只在滑動時跑，到位就停。彈簧掛在分割器底下：分割器被 QtAds 刪掉（重排版面）就一起消失；
- 滑動時在分割器上標記 GLIDING：圖表整張重畫一次約 50 毫秒，看到標記就等停下來再畫。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter
from shiboken6 import isValid

from qcs.gui.motion import GLIDING
from qcs.gui.widgets.anim import SpringValue, animation_allowed


class SplitterGlide:
    def __init__(self, ctx: Any, splitter: QSplitter) -> None:
        self._ctx = ctx
        self._splitter = splitter
        self._start: list[int] = []
        self._target: list[int] = []
        self._spring = SpringValue(ctx, 1.0, response=0.32, parent=splitter)
        self._spring.changed.connect(self._apply)

    def gliding(self) -> bool:
        return isValid(self._spring) and self._spring.running

    def to(self, sizes: list[int]) -> None:
        """滑到 sizes（各區塊的高度或寬度）。"""
        try:
            current = list(self._splitter.sizes())
            if len(sizes) != len(current):
                return
            if not animation_allowed(self._ctx) or current == list(sizes):
                self.stop()
                self._splitter.setSizes(list(sizes))
                return
            self._start, self._target = current, self._reachable(sizes)  # 從現在的大小出發
            self._splitter.setProperty(GLIDING, True)
            self._spring.jump(0.0)
            self._spring.retarget(1.0)
        except RuntimeError:  # 分割器已被刪除
            self.stop()

    def _reachable(self, sizes: list[int]) -> list[int]:
        """把目標換成到得了的大小：每一塊都有最小尺寸，不夠的由其他塊平均讓出來（和 QSplitter 一樣）。

        「畫布最大化」要的是 94%，但結果區有最小高度，矮的視窗只到得了六七成。照原本的目標走，
        邊界會在彈簧最快的時候撞上最小高度，突然停住。"""
        vertical = self._splitter.orientation() == Qt.Orientation.Vertical
        least = []
        for widget in map(self._splitter.widget, range(self._splitter.count())):
            fixed, hint = widget.minimumSize(), widget.minimumSizeHint()
            low = (fixed.height() or hint.height()) if vertical else (fixed.width() or hint.width())
            least.append(0 if widget.isHidden() else max(low, 0))
        out = [max(size, low) for size, low in zip(sizes, least, strict=True)]
        over = sum(out) - sum(sizes)
        while over > 0 and (room := [i for i, low in enumerate(least) if out[i] > low]):
            share = max(over // len(room), 1)
            for i in room:
                cut = min(share, out[i] - least[i], over)
                out[i] -= cut
                over -= cut
        return out

    def stop(self) -> None:
        """停在現在的大小。先清掉目標，jump 才不會又把舊的動畫畫一次。"""
        self._target = []
        if isValid(self._splitter):
            self._splitter.setProperty(GLIDING, False)
        if isValid(self._spring):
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
            if blend == self._target:
                self._splitter.setProperty(GLIDING, False)  # 到了：剩下的不到半個像素
            self._splitter.setSizes(blend)
        except RuntimeError:
            self.stop()
