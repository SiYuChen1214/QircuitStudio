"""極簡的事件（Signal）。

core 和 app 不能用 Qt 的 signal，所以自己做一個最簡單的。
重點是：**某個接收者出錯，不能讓發送者或其他接收者跟著壞掉**。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)


class Signal:
    def __init__(self) -> None:
        self._slots: list[Callable[..., Any]] = []

    def connect(self, slot: Callable[..., Any]) -> Callable[[], None]:
        """連接接收者，回傳一個「取消連接」的函式。"""
        self._slots.append(slot)

        def disconnect() -> None:
            if slot in self._slots:
                self._slots.remove(slot)

        return disconnect

    def emit(self, *args: Any) -> None:
        for slot in list(self._slots):  # 複製一份，接收者可以在處理中取消連接
            try:
                slot(*args)
            except Exception:
                log.exception("事件接收者發生錯誤：%r", slot)
