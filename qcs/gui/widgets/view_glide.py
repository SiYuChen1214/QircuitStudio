"""布洛赫球的視角平順轉回：按 ↺ 或選預設視角時，球轉過去、縮放拉回來，不是直接換成新視角。

- 方位角走最短的那一邊（350° → 10° 轉 20°，不是倒轉 340°）；
- 可以隨時被打斷：再按一次，從畫面上現在的視角接著走；使用者開始拖曳旋轉也應該呼叫 `cancel()`；
- 動態設定不是「開」就直接設定；計時器只在轉動時跑。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject

from qcs.gui.widgets.anim import SpringValue, animation_allowed


def shortest_azimuth(start: float, target: float) -> float:
    """從 start 轉到 target，走最短的方向：回傳等價於 target、但離 start 不超過 180° 的角度。"""
    return start + ((target - start + 180.0) % 360.0) - 180.0


class ViewGlide:
    def __init__(self, ctx: Any, figure_view: Any, parent: QObject | None = None) -> None:
        self._ctx = ctx
        self._fig = figure_view
        self._start: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
        self._target: tuple[float, float, float, float] | None = None
        self._spring = SpringValue(ctx, 1.0, response=0.34, parent=parent)
        self._spring.changed.connect(self._apply)

    def gliding(self) -> bool:
        return self._spring.running

    def cancel(self) -> None:
        """使用者自己動手轉了：停掉動畫，不要和手搶。"""
        self._target = None
        self._spring.jump(1.0)

    def to(self, elev: float, azim: float, roll: float = 0.0, zoom: float | None = None) -> None:
        """轉到 (elev, azim, roll)，縮放 zoom（None＝不動）。"""
        view = self._fig.current_view()
        goal_zoom = self._fig.zoom() if zoom is None else zoom
        if view is None or not animation_allowed(self._ctx):
            self._target = None
            self._spring.jump(1.0)
            self._fig.set_view(elev, azim, roll)
            if zoom is not None:
                self._fig.set_zoom(zoom)
            return
        cur_elev, cur_azim = view
        cur_roll = self._fig.current_roll()
        self._start = (cur_elev, cur_azim, cur_roll, self._fig.zoom())
        self._target = (
            elev,
            shortest_azimuth(cur_azim, azim),
            shortest_azimuth(cur_roll, roll),
            goal_zoom,
        )
        self._spring.jump(0.0)
        self._spring.retarget(1.0)

    def _apply(self, t: float) -> None:
        if self._target is None:
            return
        done = t >= 0.999
        goal = self._target
        values = (
            goal if done else tuple(a + (b - a) * t for a, b in zip(self._start, goal, strict=True))
        )
        elev, azim, roll, zoom = values
        try:
            self._fig.set_view(elev, azim % 360.0 if done else azim, roll)
            if abs(zoom - self._fig.zoom()) > 1e-6:
                self._fig.set_zoom(zoom)
        except RuntimeError:  # 圖被換掉或視窗關了
            self._target = None
            return
        if done:
            self._target = None
