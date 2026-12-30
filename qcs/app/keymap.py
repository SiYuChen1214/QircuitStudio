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


# Qt 認得的另一種寫法。錄製出來的一律是短的，手寫的設定檔和預設值兩種都有
_ALIASES = {
    "delete": "del",
    "escape": "esc",
    "insert": "ins",
    "page up": "pgup",
    "page down": "pgdown",
}


def key_id(keys: str) -> str:
    """同一個按鍵的不同寫法（Delete／Del、Shift+Ctrl+X／Ctrl+Shift+X）換成同一種，比對衝突用。"""
    chords = []
    for chord in keys.lower().split(", "):
        modifiers, _plus, key = chord[:-1].rpartition("+")  # 最後一個字可能就是加號（Ctrl++）
        key += chord[-1:]
        chords.append("+".join([*sorted(modifiers.split("+")), _ALIASES.get(key, key)]))
    return ", ".join(chords)


def keys_conflict(a: str, b: str) -> bool:
    """兩個快捷鍵是否衝突：完全相同，或其中一個是另一個的前綴（如 Ctrl+K 與 Ctrl+K, Ctrl+T）。"""
    if not a or not b:
        return False
    ca = key_id(a).split(", ")
    cb = key_id(b).split(", ")
    n = min(len(ca), len(cb))
    return n > 0 and ca[:n] == cb[:n]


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
        """回傳 {按鍵: [命令 id, …]}，列出相同或互為前綴（如 Ctrl+K 與 Ctrl+K, Ctrl+T）的衝突按鍵。"""
        entries: list[tuple[str, str, str]] = []  # (normalized_id, shown, cmd.id)
        for cmd in self.commands:
            for key in self.keys_for(cmd):
                if key:
                    entries.append((key_id(key), key, cmd.id))
        by_key: dict[str, tuple[str, list[str]]] = {}
        for norm, shown, cid in entries:
            _s, ids = by_key.setdefault(norm, (shown, []))
            if cid not in ids:
                ids.append(cid)
        # 補上前綴衝突：短鍵（前綴）與長鍵都算衝突，雙方命令都列在一起
        norms = list(by_key.keys())
        for i, a in enumerate(norms):
            for b in norms[i + 1 :]:
                if keys_conflict(a, b):
                    short_k, long_k = (a, b) if len(a) <= len(b) else (b, a)
                    for cid in by_key[long_k][1]:
                        if cid not in by_key[short_k][1]:
                            by_key[short_k][1].append(cid)
                    for cid in by_key[short_k][1]:
                        if cid not in by_key[long_k][1]:
                            by_key[long_k][1].append(cid)
        return {shown: ids for shown, ids in by_key.values() if len(ids) > 1}
