"""刻度滑桿：滑桿上有一排刻度（例如角度的 π/4），拖到刻度附近會「卡」上去（吸附），吸住的那一下圓鈕輕輕彈一下。

給「要調一個數字、又常常想要某幾個特定值」的地方用：旋轉角度的參數（π/4、π/2…）、雜訊的機率（0.01、0.05…）。
畫法是蘋果的形式（見 `apple_slider.py`）：細軌道、白色大圓鈕、刻度是軌道上的小圓點、按下去圓鈕放大。

行為重點（為什麼這樣做）：
- 拖動中只送 `previewed`（讓旁邊的輸入框跟著變），放開才送 `committed`。參數的修改是一個可以 Undo 的編輯，
  拖一次如果每個像素都寫一筆，復原清單會被塞滿；所以要等放開才真的寫入。
- 鍵盤（方向鍵、Home／End）與滾輪每按一下就是一次完成的調整，直接送 `committed`。
- 吸附只影響「滑桿給出的值」；輸入框可以打任何值，滑桿會移到最近的位置，不會把使用者打的字改掉。
- 內部用 0～STEPS 的整數，對外是 `value_float()`／`set_value_float()`。
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QWidget

from qcs.gui.widgets.apple_slider import AppleSlider

STEPS = 2000  # 整數解析度
SNAP_FRACTION = 0.18  # 離刻度小於「刻度間距的這個比例」就吸附


class NotchSlider(AppleSlider):
    previewed = Signal(float)  # 拖動中
    committed = Signal(float)  # 放開、鍵盤、滾輪

    def __init__(
        self,
        ctx: Any = None,
        *,
        low: float = 0.0,
        high: float = 1.0,
        notch: float = 0.1,
        major_every: int = 1,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(ctx, parent)
        self.setObjectName("NotchSlider")
        self.setProperty("qcsRole", "notch-slider")
        self.setRange(0, STEPS)
        self.setSingleStep(1)
        self.setPageStep(STEPS // 20)
        self._low, self._high, self._notch, self._major = low, high, notch, max(1, major_every)
        self._dragging = False
        self._silent = False
        self._was_on_notch = False
        self.valueChanged.connect(self._on_int_changed)
        self._sync_steps()

    # ── 範圍與數值 ──
    def set_domain(self, low: float, high: float, notch: float, major_every: int | None = None):
        self._low, self._high, self._notch = low, high, notch
        if major_every is not None:
            self._major = max(1, major_every)
        self._sync_steps()
        self.update()

    def _sync_steps(self) -> None:
        """方向鍵一次移動一格刻度（原本一次只動 1/2000，按半天看不出來）。"""
        span = self._high - self._low
        if self._notch > 0 and span > 0:
            step = max(1, round(STEPS * self._notch / span))
            self.setSingleStep(step)
            self.setPageStep(step * max(self._major, 1))

    def domain(self) -> tuple[float, float, float]:
        return self._low, self._high, self._notch

    def _to_float(self, step: int) -> float:
        return self._low + (self._high - self._low) * step / STEPS

    def _to_step(self, value: float) -> int:
        span = self._high - self._low
        return round(max(0.0, min(1.0, (value - self._low) / span)) * STEPS) if span else 0

    def snapped(self, raw: float) -> float:
        """raw 附近有刻度就吸過去（離刻度小於間距的 SNAP_FRACTION），否則維持原值。"""
        if self._notch <= 0:
            return raw
        nearest = round((raw - self._low) / self._notch) * self._notch + self._low
        if abs(raw - nearest) <= self._notch * SNAP_FRACTION:
            return nearest
        return raw

    def value_float(self) -> float:
        return self.snapped(self._to_float(self.value()))

    def set_value_float(self, value: float) -> None:
        """程式設定（不送訊號、不吸附）：輸入框改了、文件變了，滑桿跟著移動。"""
        self._silent = True
        try:
            self.setValue(self._to_step(value))
        finally:
            self._silent = False
        self._was_on_notch = self.on_notch()  # 程式設定到刻度上不算「吸到」，不彈
        self.update()

    def on_notch(self) -> bool:
        if self._notch <= 0:
            return False
        v = self._to_float(self.value())
        nearest = round((v - self._low) / self._notch) * self._notch + self._low
        return abs(v - nearest) <= self._notch * SNAP_FRACTION

    def notch_values(self) -> list[float]:
        if self._notch <= 0:
            return []
        count = int(round((self._high - self._low) / self._notch))
        return [self._low + i * self._notch for i in range(count + 1)]

    def mark_fractions(self) -> list[tuple[float, bool]]:
        return [
            (self._to_step(value) / STEPS, i % self._major == 0)
            for i, value in enumerate(self.notch_values())
        ]

    # ── 訊號 ──
    def _on_int_changed(self, _step: int) -> None:
        if self._silent:
            return
        on = self.on_notch()
        if on and not self._was_on_notch:
            self.kick()  # 吸到刻度：圓鈕輕輕彈一下（相當於手機的觸覺回饋）
        self._was_on_notch = on
        value = self.value_float()
        if self._dragging:
            self.previewed.emit(value)
        else:
            self.committed.emit(value)  # 鍵盤、滾輪、程式以外的點擊

    # ── 滑鼠：點哪裡圓鈕就到哪裡，拖動中只預覽、放開才提交 ──
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            super().mousePressEvent(event)
            return
        self._dragging = True
        self._set_pressed(True)  # 按下去，圓鈕馬上放大
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.setValue(self.value_at(event.position().x()))
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self.setValue(self.value_at(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._set_pressed(False)
            value = self.value_float()
            self.set_value_float(value)  # 圓鈕停在吸附後的位置
            self.committed.emit(value)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        """拖到一半失去焦點（按了 Alt+Tab）：等於在這裡放開，畫面上的數值才會和實際的一致。"""
        if self._dragging:
            self._dragging = False
            self.committed.emit(self.value_float())
        super().focusOutEvent(event)


def angle_domain(value: float) -> tuple[float, float, float]:
    """角度（弧度）變數的滑桿範圍與刻度：預設 −2π～2π、每 π/4 一格；值超出就往外放大到 π 的整數倍。"""
    limit = max(2 * math.pi, math.ceil(abs(value) / math.pi) * math.pi)
    return -limit, limit, math.pi / 4
