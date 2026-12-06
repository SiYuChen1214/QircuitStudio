from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_DIR = Path(__file__).parent
DEFAULT_LANGUAGE = "zh_TW"


class Catalog:
    """字串表。找不到鍵時回傳鍵本身（介面上看得出缺字，也不會當掉）。"""

    def __init__(
        self, language: str = DEFAULT_LANGUAGE, extra: dict[str, str] | None = None
    ) -> None:
        self.language = language
        self._strings: dict[str, str] = {}
        # 外掛加的字串；換語言時要留著。None＝每種語言都用；指定語言的只在那個語言時用（優先）
        self._extra: dict[str | None, dict[str, str]] = {}
        self.load(language)
        if extra:
            self.add(extra)

    def load(self, language: str) -> None:
        """載入語言檔。不認得的語言退回預設（不讓錯字的設定擋住程式啟動）。"""
        if language not in available_languages():
            log.warning("不認得的介面語言：%s，改用 %s", language, DEFAULT_LANGUAGE)
            language = DEFAULT_LANGUAGE
        path = _DIR / f"{language}.json"
        try:
            self._strings = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.exception("讀不到字串表：%s", path)
            self._strings = {}
        self.language = language
        self._apply_extra()

    def has(self, key: str) -> bool:
        return key in self._strings

    def keys(self) -> set[str]:
        return set(self._strings)

    def _apply_extra(self) -> None:
        self._strings.update(self._extra.get(None, {}))
        self._strings.update(self._extra.get(self.language, {}))

    def add(self, strings: dict[str, str], language: str | None = None) -> None:
        """外掛提供自己的字串。language 給了（例如 "en"）就只在介面是那個語言時使用，
        優先於沒指定語言的；沒給就每種語言都用（只提供一種語言的外掛，其他語言就看到那一種）。"""
        self._extra.setdefault(language, {}).update(strings)
        self._apply_extra()

    def tr(self, key: str, **params: Any) -> str:
        text = self._strings.get(key)
        if text is None:
            return key
        try:
            return text.format(**params) if params else text
        except (KeyError, IndexError):
            log.warning("字串 %s 的參數不齊全：%r", key, params)
            return text


def available_languages() -> tuple[str, ...]:
    """有語言檔的語言代碼（zh_TW 排第一）。"""
    found = sorted(p.stem for p in _DIR.glob("*.json"))
    return tuple(sorted(found, key=lambda code: (code != DEFAULT_LANGUAGE, code)))
