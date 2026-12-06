"""快捷鍵：預設值來自各命令的 default_keys，使用者的覆寫存在 keymap.json。

第 3 階段會加上設定頁（搜尋、錄製、衝突提示）；這裡先做資料層，讓命令從第一天就能自訂快捷鍵。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from qcs.app.commands import Command, CommandRegistry
from qcs.app.settings import write_json
from qcs.core.events import Signal
from qcs.core.messages import lmsg

log = logging.getLogger(__name__)


class Keymap:
    def __init__(self, path: Path | None, commands: CommandRegistry) -> None:
        self.path = path
        self.commands = commands
        self.overrides: dict[str, list[str]] = {}
        self.changed = Signal()

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(lmsg("app.keymap.01"))
            self.overrides = {
                str(k): [str(x) for x in v] for k, v in data.items() if isinstance(v, list)
            }
        except (OSError, ValueError) as exc:
            log.warning("快捷鍵檔讀取失敗，使用預設值：%s", exc)
            self.overrides = {}
        self.changed.emit()

    def save(self) -> None:
        if self.path is not None:
            write_json(self.path, self.overrides)

    def replace(self, overrides: dict[str, list[str]]) -> None:
        """用這份取代全部的自訂快捷鍵（匯入設定檔用）。命令不存在的也保留（可能是還沒啟用的外掛）。"""
        self.overrides = {str(k): [str(x) for x in v] for k, v in overrides.items()}
        self.save()
        self.changed.emit()

    def keys_for(self, command: Command) -> tuple[str, ...]:
        if command.id in self.overrides:
            return tuple(self.overrides[command.id])
        return command.default_keys

    def set_keys(self, command_id: str, keys: list[str]) -> None:
        self.overrides[command_id] = keys
        self.changed.emit()

    def reset(self, command_id: str) -> None:
        self.overrides.pop(command_id, None)
        self.changed.emit()

    def reset_all(self) -> None:
        """全部恢復成各命令的預設快捷鍵。"""
        self.overrides = {}
        self.changed.emit()

    def conflicts(self) -> dict[str, list[str]]:
        """回傳 {按鍵: [命令 id, …]}，只列出被兩個以上命令使用的按鍵。"""
        by_key: dict[str, list[str]] = {}
        for cmd in self.commands:
            for key in self.keys_for(cmd):
                by_key.setdefault(key, []).append(cmd.id)
        return {k: v for k, v in by_key.items() if len(v) > 1}
