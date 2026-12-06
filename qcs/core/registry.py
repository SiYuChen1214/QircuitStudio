"""帶「擁有者」的註冊表（core 層版本）。

閘、範本等 core 的東西也要能被外掛註冊與移除，所以註冊表放在 core；
app 層的命令、面板、設定註冊表沿用同一個類別（見 qcs/app/registry.py）。
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from typing import Any, Generic, TypeVar

from qcs.core.events import Signal
from qcs.core.messages import lmsg

T = TypeVar("T")


class Registry(Generic[T]):
    """T 必須是有 `id` 與 `owner` 欄位的 dataclass。"""

    def __init__(self, kind: str) -> None:
        self.kind = (
            kind  # 錯誤訊息用的種類：訊息鍵（例如 kind.command），丟錯誤時才翻譯；不是鍵就原樣顯示
        )
        self._items: dict[str, T] = {}
        self.changed = Signal()

    def register(self, item: T) -> T:
        item_id: str = item.id  # type: ignore[attr-defined]
        if item_id in self._items:
            raise ValueError(lmsg("core.registry.01", kind=lmsg(self.kind), item_id=item_id))
        self._items[item_id] = item
        self.changed.emit()
        return item

    def get(self, item_id: str) -> T | None:
        return self._items.get(item_id)

    def __contains__(self, item_id: object) -> bool:
        return item_id in self._items

    def __iter__(self) -> Iterator[T]:
        return iter(list(self._items.values()))

    def __len__(self) -> int:
        return len(self._items)

    def unregister(self, item_id: str) -> bool:
        if self._items.pop(item_id, None) is None:
            return False
        self.changed.emit()
        return True

    def unregister_owner(self, owner: str) -> int:
        """移除某個擁有者註冊的全部項目，回傳移除的數量。"""
        gone = [k for k, v in self._items.items() if getattr(v, "owner", None) == owner]
        for key in gone:
            del self._items[key]
        if gone:
            self.changed.emit()
        return len(gone)

    def owned_by(self, owner: str) -> list[T]:
        return [v for v in self._items.values() if getattr(v, "owner", None) == owner]


def with_owner(item: Any, owner: str) -> Any:
    """複製一份並蓋上擁有者。外掛註冊時由系統蓋章，外掛不能冒充別人。"""
    return dataclasses.replace(item, owner=owner)
