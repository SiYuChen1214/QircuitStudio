"""設定：schema（SettingSpec）＋ JSON 讀寫。

設定視窗之後由 schema 自動產生，所以每一項設定都要有標題、tags，才搜尋得到。
"""

from __future__ import annotations

import json
import logging
import math
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qcs.app.registry import Registry
from qcs.core.events import Signal
from qcs.core.messages import lmsg

log = logging.getLogger(__name__)

SETTINGS_FORMAT_VERSION = 1
# 改過名稱的設定：{舊名稱: 新名稱}。載入時自動搬過去，使用者的選擇不會因為改版而消失。
# 舊的值若不合法於新設定，會走一般的「不合法就用預設值」流程。
LEGACY_KEYS: dict[str, str] = {"appearance.mode": "appearance.theme"}


@dataclass
class SettingSpec:
    id: str  # 設定的 key，例如 "appearance.accent"；欄位叫 id 是為了和註冊表一致
    type: str  # "str" | "int" | "float" | "bool" | "enum" | "color" | "list"
    default: Any
    title_key: str
    section: str
    description_key: str = ""
    tags: tuple[str, ...] = ()  # 搜尋用，例如 ("shots", "取樣", "次數")
    choices: tuple[Any, ...] | None = None
    minimum: float | None = None
    maximum: float | None = None
    validator: Callable[[Any], bool] | None = None
    requires_restart: bool = False
    advanced: bool = False
    # 不出現在設定視窗：由專屬的頁面管理（例如「已開啟的樣式片段」是檔名清單）
    hidden: bool = False
    # 專屬編輯頁的命令 id：設定視窗不放編輯器，改放「在 … 調整」按鈕（例如主題要看得到預覽）
    page: str = ""
    # 只對這台電腦有意義（例如上次匯出的資料夾）：不放進匯出的設定檔，免得帶著本機路徑到別人電腦
    local: bool = False
    owner: str = "builtin"


def _is_hex_color(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 7 or value[0] != "#":
        return False
    try:
        int(value[1:], 16)
    except ValueError:
        return False
    return True


def validate_value(spec: SettingSpec, value: Any) -> bool:
    """檢查值的型別與範圍。檔案是人手改的，一定要擋掉不合法的值。"""
    t = spec.type
    if t == "bool":
        ok = isinstance(value, bool)
    elif t == "int":
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif t == "float":
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif t == "str":
        ok = isinstance(value, str)
    elif t == "enum":
        ok = spec.choices is not None and value in spec.choices
    elif t == "color":
        ok = _is_hex_color(value)
    elif t == "list":
        ok = isinstance(value, list)
    else:
        ok = False
    if not ok:
        return False
    if t == "float":
        try:
            if not math.isfinite(value):
                return False
        except OverflowError:
            return False
    if t in ("int", "float"):
        if spec.minimum is not None and value < spec.minimum:
            return False
        if spec.maximum is not None and value > spec.maximum:
            return False
    return spec.validator(value) if spec.validator else True


class Settings:
    """設定的讀寫。

    - 檔案裡有不認得的 key（例如外掛尚未載入）會保留，下次存檔不會弄丟。
    - 檔案裡的值不合法，就退回預設值並記錄警告，不會讓程式當掉。
    """

    def __init__(self, path: Path | None, specs: Registry[SettingSpec] | None = None) -> None:
        self.path = path
        # 注意：空的註冊表長度為 0，會被當成 False，所以要明確比對 None
        self.specs: Registry[SettingSpec] = specs if specs is not None else Registry("kind.setting")
        self._values: dict[str, Any] = {}
        self._unknown: dict[str, Any] = {}
        self.changed = Signal()  # emit(key)

    # ── 讀寫值 ─────────────────────────────────────────
    def get(self, key: str) -> Any:
        spec = self.specs.get(key)
        if spec is None:
            raise KeyError(lmsg("app.settings.01", key=key))
        return self._values.get(key, spec.default)

    def validate(self, key: str, value: Any) -> None:
        spec = self.specs.get(key)
        if spec is None:
            raise KeyError(lmsg("app.settings.01", key=key))
        if not validate_value(spec, value):
            raise ValueError(lmsg("app.settings.02", key=key, value=value))

    def set(self, key: str, value: Any) -> None:
        self.validate(key, value)
        if self.get(key) == value:
            return
        self._values[key] = value
        self.changed.emit(key)

    def reset(self, key: str) -> None:
        if key in self._values:
            del self._values[key]
            self.changed.emit(key)

    # ── 檔案 ───────────────────────────────────────────
    def load(self) -> list[str]:
        """從檔案載入。回傳警告訊息清單（給介面顯示）。"""
        warnings: list[str] = []
        if self.path is None or not self.path.exists():
            return warnings
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(lmsg("app.keymap.01"))
            values = data.get("values", {})
            if not isinstance(values, dict):
                raise ValueError(lmsg("app.settings.03"))
        except (OSError, ValueError) as exc:
            msg = lmsg("app.settings.04", exc=exc)
            log.warning(msg)
            return [msg]

        return self.replace_values(values)

    def replace_values(self, values: dict[str, Any]) -> list[str]:
        """用這份值取代目前所有使用者設定的值（沒列出的回到預設）。載入檔案與匯入設定檔共用。

        不合法的值退回預設並回傳警告；不認得的 key（外掛還沒載入）保留，之後 adopt_unknown 撿回來。
        """
        warnings: list[str] = []
        # 舊版的設定名稱換成新的：新名稱還沒有值時，沿用舊值（例如 appearance.mode → appearance.theme）
        values = dict(values)
        for old_key, new_key in LEGACY_KEYS.items():
            if old_key in values:
                legacy = values.pop(old_key)
                values.setdefault(new_key, legacy)

        old = dict(self._values)
        self._values.clear()
        self._unknown.clear()
        for key, value in values.items():
            spec = self.specs.get(key)
            if spec is None:
                self._unknown[key] = value
            elif validate_value(spec, value):
                self._values[key] = value
            else:
                msg = lmsg("app.settings.05", key=key, value=value)
                log.warning(msg)
                warnings.append(msg)
        for key in set(old) | set(self._values):
            if old.get(key) != self._values.get(key):
                self.changed.emit(key)
        return warnings

    def export_values(self) -> dict[str, Any]:
        """使用者改過的設定值（含外掛還沒載入、先保留著的），給匯出設定檔用。"""
        merged = {**self._unknown, **self._values}
        return {k: v for k, v in merged.items() if not self._is_local(k)}

    def _is_local(self, key: str) -> bool:
        spec = self.specs.get(key)
        return bool(spec is not None and spec.local)

    def save(self) -> None:
        if self.path is None:
            return
        payload = {
            "format_version": SETTINGS_FORMAT_VERSION,
            "values": {**self._unknown, **self._values},
        }
        write_json(self.path, payload)

    def adopt_unknown(self) -> None:
        """外掛載入後才註冊的設定項：把先前保留的值撿回來。"""
        for key in list(self._unknown):
            spec = self.specs.get(key)
            if spec is not None:
                value = self._unknown.pop(key)
                if validate_value(spec, value):
                    self._values[key] = value
                    self.changed.emit(key)


def write_text(path: Path, text: str) -> None:
    """安全寫入文字檔：先寫暫存檔再取代，避免寫到一半當機而弄壞檔案。（UTF-8，不加 BOM）"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json(path: Path, payload: Any) -> None:
    """安全寫入 JSON（見 write_text）。設定、版面、外掛狀態、設定檔都共用這個函式。"""
    write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))
