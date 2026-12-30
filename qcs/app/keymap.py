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


_MODIFIERS = frozenset({"ctrl", "alt", "shift", "meta", "num"})


def _split_chords(keys: str) -> tuple[str, ...]:
    """Qt 的連按可不加空白；逗號本身也能是鍵（Ctrl+,, Ctrl+T）。"""
    chords: list[str] = []
    start = 0
    for i, char in enumerate(keys):
        if char != ",":
            continue
        prefix = keys[start:i].strip().lower()
        if not prefix or (
            prefix.endswith("+") and all(p in _MODIFIERS for p in prefix[:-1].split("+"))
        ):
            continue  # 仍在等鍵名，這個逗號是鍵，不是分隔符
        chords.append(prefix)
        start = i + 1
    if keys[start:].strip():
        chords.append(keys[start:].strip().lower())
    return tuple(chords)


def _chord_ids(keys: str) -> tuple[str, ...]:
    chords = []
    for chord in _split_chords(keys):
        modifiers, _plus, key = chord[:-1].rpartition("+")  # 最後一個字可能就是加號（Ctrl++）
        key += chord[-1:]
        parts = sorted(p for p in modifiers.split("+") if p)
        chords.append("+".join([*parts, _ALIASES.get(key, key)]))
    return tuple(chords)


def key_id(keys: str) -> str:
    """同一個按鍵的不同寫法（Delete／Del、Shift+Ctrl+X／Ctrl+Shift+X）換成同一種。"""
    return ", ".join(_chord_ids(keys))


def keys_conflict(a: str, b: str) -> bool:
    """兩個快捷鍵是否衝突：完全相同，或其中一個是另一個的前綴（如 Ctrl+K 與 Ctrl+K, Ctrl+T）。"""
    if not a or not b:
        return False
    ca = _chord_ids(a)
    cb = _chord_ids(b)
    n = min(len(ca), len(cb))
    return n > 0 and ca[:n] == cb[:n]


class Keymap:
    def __init__(self, path: Path | None, commands: CommandRegistry) -> None:
        self.path = path
        self.commands = commands
        self.overrides: dict[str, list[str]] = {}
        self.changed = Signal()

    def load(self) -> list[str]:
        """載入快捷鍵並回傳錯誤（和 Settings.load 的介面一致）。"""
        if self.path is None or not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(lmsg("app.keymap.01"))
            self.overrides = {
                str(k): [str(x) for x in v] for k, v in data.items() if isinstance(v, list)
            }
        except (OSError, ValueError) as exc:
            warning = lmsg("app.keymap.02", exc=exc)
            log.warning("%s", warning)
            self.overrides = {}
            self.changed.emit()
            return [warning]
        self.changed.emit()
        return []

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
        by_key: dict[tuple[str, ...], tuple[str, list[str]]] = {}
        for cmd in self.commands:
            for key in self.keys_for(cmd):
                norm = _chord_ids(key)
                if not norm:
                    continue
                _s, ids = by_key.setdefault(norm, (key, []))
                if cmd.id not in ids:
                    ids.append(cmd.id)
        # 使用原始群組比對，不能把 A→B、A→C 的衝突傳遞成 B→C。
        clashes = {norm: list(ids) for norm, (_shown, ids) in by_key.items()}
        norms = list(by_key)
        for i, a in enumerate(norms):
            for b in norms[i + 1 :]:
                n = min(len(a), len(b))
                if a[:n] == b[:n]:
                    for src, dst in ((a, b), (b, a)):
                        for cid in by_key[src][1]:
                            if cid not in clashes[dst]:
                                clashes[dst].append(cid)
        return {
            shown: clashes[norm] for norm, (shown, _ids) in by_key.items() if len(clashes[norm]) > 1
        }
