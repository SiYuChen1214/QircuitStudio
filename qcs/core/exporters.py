"""匯出格式：把目前的電路轉成一段文字（Quirk JSON、TikZ…），存成檔案。

外掛用 `api.exporters.register(ExportFormat(...))` 加格式；系統會自動替它加一個命令
「匯出：<格式名稱>…」（在「檔案 → 匯出」選單與命令面板），按下去跳出存檔視窗。外掛只要寫
`build(model) -> str`，不用碰 Qt、檔案對話框或錯誤處理。

`build` 的合約：
- 收到 `CircuitModel`（唯讀；不要修改它）。要用 Qiskit 的電路請用 `to_qiskit(model)`。
- 回傳完整的檔案內容（文字）。存檔時一律用 UTF-8。
- 這個電路沒辦法轉成這個格式（例如用到了格式沒有的閘）：丟 `ValueError`，訊息要是白話
  （會直接顯示給使用者）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from qcs.core.messages import lmsg
from qcs.core.registry import Registry

if TYPE_CHECKING:
    from qcs.core.model.circuit import CircuitModel


@dataclass(frozen=True)
class ExportFormat:
    id: str
    title_key: str  # 格式名稱的字串鍵（顯示在命令名稱與存檔視窗）
    extension: str  # 副檔名，含點，例如 ".json"
    build: Callable[[CircuitModel], str]
    owner: str = "builtin"
    title_literal: str | None = None  # 外掛不想提供字串表時，直接給文字
    keywords: tuple[str, ...] = ()  # 命令面板的額外搜尋詞

    def __post_init__(self) -> None:
        if not self.extension.startswith(".") or len(self.extension) < 2:
            raise ValueError(lmsg("core.exporters.01", extension=self.extension))


EXPORTERS: Registry[ExportFormat] = Registry("kind.exporter")


def export_text(format_id: str, model: CircuitModel) -> str:
    """用已註冊的格式產生內容。找不到格式就丟白話的 ValueError。"""
    fmt = EXPORTERS.get(format_id)
    if fmt is None:
        raise ValueError(lmsg("core.exporters.02", format=format_id))
    return fmt.build(model)
