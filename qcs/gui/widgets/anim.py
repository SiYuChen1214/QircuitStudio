"""互動元件共用的小工具：設計權杖、彈簧動畫值。

這一批元件（開關、長按確認、進行中指示、進度環、刻度滑桿…）都畫在自己的 paintEvent 裡：
- 顏色一律讀設計權杖（`tokens_of`），不寫死；
- 動畫用 `app/spring.py` 的 Spring1D，並且尊重「動態」設定（appearance.motion）：
  開＝彈簧；減少＝去掉裝飾性的動畫（行為不變，只是直接到位）；關＝直接到位。
  GUI 測試預設動態是「關」，所以每個元件在「關」的時候也要完全可用。
- 計時器只在還有東西在動的時候才跑，到位就停（不會永遠 60 Hz 空轉）。
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from types import MappingProxyType
from typing import Any

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Signal

from qcs.app.spring import Spring1D
from qcs.app.style.tokens import build_tokens

TICK_MS = 16  # 約 60 Hz


@lru_cache(maxsize=1)
def _default_tokens() -> Mapping[str, Any]:
    """預設的深色權杖，唯讀、只算一次。圖表外框等元件用 `space(None, …)` 量間距，開一次主視窗會問 75 次，
    每次都從頭推一整套配色要多花 0.3 秒。"""
    return MappingProxyType(build_tokens("dark"))


def tokens_of(ctx: Any) -> Mapping[str, Any]:
    """目前的設計權杖。沒有主題引擎（單獨測試某個元件）就用預設的深色權杖。"""
    theme = ctx.services.get("theme") if ctx is not None else None
    if theme is not None and getattr(theme, "tokens", None):
        return theme.tokens
    return _default_tokens()


def motion_profile(ctx: Any):
    """目前的動態規格（None＝關）。ctx 是 None 時當作關。"""
    if ctx is None:
        return None
    from qcs.gui.motion import profile

    return profile(ctx)


def animation_allowed(ctx: Any) -> bool:
    """動態設定是「開」才做裝飾性的動畫；減少與關都直接到位。"""
    prof = motion_profile(ctx)
    return prof is not None and prof.full


class SpringValue(QObject):
    """一個會彈到目標的數值（0～1 的位置、透明度、進度…）。

    retarget() 換目標，位置與速度都不動，所以可以隨時被打斷。動態不是「開」的時候直接到位。
    value 改變時送出 changed（元件在這個訊號裡 update()）。"""

    changed = Signal(float)

    def __init__(
        self,
        ctx: Any,
        value: float = 0.0,
        *,
        response: float = 0.28,
        damping: float = 1.0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._spring = Spring1D(value, damping=damping, response=response, eps=1e-3)
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)

    @property
    def value(self) -> float:
        return self._spring.value

    @property
    def target(self) -> float:
        return self._spring.target

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def jump(self, value: float) -> None:
        self._timer.stop()
        self._spring.jump(value)
        self._spring.retarget(value)
        self.changed.emit(self._spring.value)

    def retarget(self, target: float) -> None:
        if abs(target - self._spring.target) < 1e-12 and self._spring.settled:
            return
        self._spring.retarget(target)
        if not animation_allowed(self._ctx):
            self.jump(target)
            return
        if not self._timer.isActive():
            self._clock.start()
            self._timer.start()

    def _tick(self) -> None:
        # restart() 只有整數毫秒：每拍捨去零頭，動畫就會比設定的慢，更新率越高慢越多
        dt = self._clock.nsecsElapsed() * 1e-9
        self._clock.start()
        self._spring.step(min(dt, 0.1))
        self.changed.emit(self._spring.value)
        if self._spring.settled:
            self._timer.stop()
