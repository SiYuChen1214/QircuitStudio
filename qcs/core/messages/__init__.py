"""程式裡「說明文字」的多語言：錯誤訊息、提醒、匯出的欄位名稱、圖表標籤、產生的程式碼註解。

和 `app.i18n`（介面的字串表）分開，因為 core 不能依賴 app，而且這些文字常常在沒有 `ctx` 的地方產生
（核心的函式丟出的 `ValueError`、背景行程裡）。用法：

    raise ValueError(lmsg("core.expr.07", name=name))

- 鍵的格式是 `<模組>.<編號>`（例如 `core.expr.07`），文字在這個資料夾的 `<語言代碼>.json`，
  用 `str.format` 的 `{參數}`；兩個語言檔的鍵與參數必須一致（tests/app/test_i18n_complete.py）。
- 語言是整個行程共用的：`set_language()` 由 `Catalog.load()` 呼叫（啟動時、依「介面語言」設定），
  並寫進環境變數 `QCS_LANGUAGE`，讓之後啟動的工作行程（spawn）也用同一種語言。
- **要在函式裡呼叫，不要在模組載入時呼叫**（那時語言還沒設定好）。
- 找不到鍵：退回預設語言；再找不到就回傳鍵本身（看得出缺字，不會當掉）。
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_LANGUAGE = "zh_TW"
ENV_VAR = "QCS_LANGUAGE"
_DIR = Path(__file__).parent
_cache: dict[str, dict[str, str]] = {}
_language: str | None = None


def available_languages() -> tuple[str, ...]:
    found = sorted(p.stem for p in _DIR.glob("*.json"))
    return tuple(sorted(found, key=lambda code: (code != DEFAULT_LANGUAGE, code)))


def _load(language: str) -> dict[str, str]:
    if language not in _cache:
        try:
            _cache[language] = json.loads((_DIR / f"{language}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.exception("讀不到訊息字串表：%s", language)
            _cache[language] = {}
    return _cache[language]


def language() -> str:
    """目前的語言：先看 set_language，再看環境變數（工作行程），最後是預設。"""
    global _language
    if _language is None:
        wanted = os.environ.get(ENV_VAR, DEFAULT_LANGUAGE)
        _language = wanted if wanted in available_languages() else DEFAULT_LANGUAGE
    return _language


def set_language(code: str) -> str:
    """切換語言（不認得就用預設）。回傳實際採用的語言。"""
    global _language
    _language = code if code in available_languages() else DEFAULT_LANGUAGE
    os.environ[ENV_VAR] = _language
    return _language


def lmsg(key: str, /, **params: Any) -> str:
    """依目前的語言取得文字，並代入參數。"""
    text = _load(language()).get(key)
    if text is None:
        text = _load(DEFAULT_LANGUAGE).get(key)
    if text is None:
        return key
    try:
        return text.format(**params) if params else text
    except (KeyError, IndexError, ValueError):
        log.warning("訊息 %s 的參數不齊全：%r", key, params)
        return text


def keys(lang: str = DEFAULT_LANGUAGE) -> set[str]:
    return set(_load(lang))
