"""面板規格（Qt-free）。

PanelSpec 只描述「有這個面板」；真正的 QWidget 由 gui 層用 factory 建出來。
這樣外掛和內建功能都能用同一套方式註冊面板，而 app 層仍然不 import Qt。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from qcs.app.registry import Registry


@dataclass
class PanelSpec:
    id: str  # "gates.palette"
    title_key: str
    factory: Callable[[Any], Any]  # (AppContext) -> QWidget，由 gui 層呼叫
    default_area: Literal["left", "right", "bottom", "center", "top"] = "right"
    multi_instance: bool = False
    relative_to: str | None = None  # 預設版面中，相對於哪個面板放置（None＝相對於中央畫布）
    title_literal: str | None = None
    owner: str = "builtin"


class PanelRegistry(Registry[PanelSpec]):
    def __init__(self) -> None:
        super().__init__("kind.panel")
