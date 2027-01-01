"""從版面拿掉項目。"""

from __future__ import annotations

import shiboken6
from PySide6.QtWidgets import QLayout, QWidget


def discard_item(layout: QLayout, index: int) -> QWidget | None:
    """拿掉第 index 個項目並刪除它；回傳裡面的元件（元件本身不刪）。

    `takeAt` 交回來的項目歸呼叫的人，PySide6 不會代為刪除：丟著不管，每重排一次就多留一份（issue #73）。
    項目是子版面時，子版面一起刪掉，要先把它裡面的東西清完。
    """
    item = layout.takeAt(index)
    if item is None:
        return None
    widget = item.widget()
    shiboken6.delete(item)
    return widget
