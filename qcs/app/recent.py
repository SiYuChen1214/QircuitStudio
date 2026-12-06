"""最近使用的項目（例如命令面板的最近命令）。

為什麼不放進 settings.json：這不是使用者設定，而且每執行一次命令就會變動。
如果放在設定檔裡，每次用命令面板都會觸發「設定存檔」，把記憶體裡的舊值寫回檔案，
使用者手動改過的設定（例如強調色）還沒「重新載入」就被蓋掉。獨立成一個檔案就沒有這個問題。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from qcs.app.settings import write_json

log = logging.getLogger(__name__)


class RecentList:
    def __init__(self, path: Path | None, maximum: int = 10) -> None:
        self.path = path
        self.maximum = maximum
        self.items: list[str] = []

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = [str(x) for x in data.get("items", [])][: self.maximum]
        except (OSError, ValueError, AttributeError):
            log.warning("最近使用清單讀取失敗，已清空")
            self.items = []

    def add(self, item: str) -> None:
        self.items = [item, *[x for x in self.items if x != item]][: self.maximum]
        if self.path is not None:
            try:
                write_json(self.path, {"items": self.items})
            except OSError:
                log.warning("最近使用清單存檔失敗", exc_info=True)

    def __contains__(self, item: object) -> bool:
        return item in self.items
