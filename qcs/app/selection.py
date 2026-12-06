"""選取狀態（哪些閘被選中）。放在 app 層，命令的啟用條件才能不依賴 Qt。"""

from __future__ import annotations

from qcs.core.events import Signal


class Selection:
    def __init__(self) -> None:
        self.ids: set[int] = set()
        self.changed = Signal()

    def set(self, ids: set[int]) -> None:
        if ids != self.ids:
            self.ids = set(ids)
            self.changed.emit()

    def clear(self) -> None:
        self.set(set())

    def prune(self, existing: set[int]) -> None:
        """電路改變後，移除已經不存在的閘。"""
        self.set(self.ids & existing)
