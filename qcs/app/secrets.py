"""祕密值（API token 之類）的洗除：確保它不會出現在日誌、錯誤視窗、匯出的設定檔裡。

為什麼需要：token 只存在 Windows 認證管理員（鐵則 11），但出錯時，套件丟出來的例外訊息有可能把它
原封不動帶出來（例如「認證失敗：token xxx 無效」），再被寫進 `qcs.log` 或顯示在錯誤視窗的技術細節。
所以：

- 任何拿到祕密值的地方（外掛讀到 token 的那一刻）都要 `register(值)`；
- 日誌（`ScrubFilter`）、錯誤說明（`app.errors.explain`）、沒被接住的例外（excepthook）在輸出前一律
  `scrub(文字)`，把已登記的祕密值換成 `***`。

登記只存在記憶體（不寫檔）。太短的值（少於 6 個字）不登記，不然會把一般文字誤洗掉。
"""

from __future__ import annotations

import logging
import threading

MIN_LENGTH = 6
MASK = "***"

_lock = threading.Lock()
_secrets: set[str] = set()


def register(value: str | None) -> None:
    """登記一個祕密值（只在記憶體）。空的或太短的忽略。"""
    if value and len(value) >= MIN_LENGTH:
        with _lock:
            _secrets.add(value)


def clear() -> None:
    """忘掉所有登記的祕密值（測試用）。"""
    with _lock:
        _secrets.clear()


def scrub(text: str) -> str:
    """把已登記的祕密值換成 ***。先換長的，避免一個值包含另一個值時洗不乾淨。"""
    if not text:
        return text
    with _lock:
        values = sorted(_secrets, key=len, reverse=True)
    for value in values:
        if value in text:
            text = text.replace(value, MASK)
    return text


class ScrubFilter(logging.Filter):
    """掛在日誌的 handler 上：訊息與例外的 traceback 在寫出之前洗掉祕密值。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # 格式化失敗的訊息交給 logging 自己處理
            return True
        cleaned = scrub(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        if record.exc_info and not record.exc_text:
            # 先把例外格式化好並洗過；Formatter 看到 exc_text 就不會再格式化一次
            record.exc_text = scrub(logging.Formatter().formatException(record.exc_info))
        elif record.exc_text:
            record.exc_text = scrub(record.exc_text)
        return True
