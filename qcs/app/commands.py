"""命令註冊表。

介面上的每個動作都是一個有 ID 的 Command：選單、工具列、命令面板、快捷鍵
全部從這裡產生。**不允許出現不屬於命令的動作**。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from qcs.app.registry import Registry

if TYPE_CHECKING:
    from qcs.app.context import AppContext

log = logging.getLogger(__name__)


@dataclass
class CommandContext:
    app: AppContext


@dataclass
class Command:
    id: str  # "view.toggle_theme"
    title_key: str  # i18n 鍵
    category: str  # i18n 鍵，命令面板與選單分組用
    handler: Callable[[CommandContext], None]
    default_keys: tuple[str, ...] = ()  # 例如 ("Ctrl+P",)
    when: Callable[[CommandContext], bool] | None = None  # 啟用條件
    keywords: tuple[str, ...] = ()  # 額外搜尋詞（中英文同義詞）
    title_literal: str | None = None  # 外掛沒有字串表時，直接給文字
    in_menu: bool = True
    owner: str = "builtin"


class CommandRegistry(Registry[Command]):
    def __init__(self) -> None:
        super().__init__("kind.command")

    def is_enabled(self, command_id: str, ctx: CommandContext) -> bool:
        cmd = self.get(command_id)
        if cmd is None:
            return False
        if cmd.when is None:
            return True
        try:
            return bool(cmd.when(ctx))
        except Exception:
            log.exception("命令 %s 的 when 條件發生錯誤", command_id)
            return False

    def run(self, command_id: str, ctx: CommandContext) -> bool:
        """執行命令。命令出錯不會讓程式當掉，回傳是否成功。"""
        cmd = self.get(command_id)
        if cmd is None:
            log.warning("找不到命令：%s", command_id)
            return False
        if not self.is_enabled(command_id, ctx):
            return False
        try:
            cmd.handler(ctx)
        except Exception as exc:
            log.exception("命令 %s 執行失敗", command_id)
            ctx.app.report_error(command_id, exc)
            return False
        return True
