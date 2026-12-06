"""介面縮放設定的讀取。獨立成很輕的模組：啟動時要在匯入重型套件之前就知道（QApplication 建立前）。"""

from __future__ import annotations

import json
from pathlib import Path


def read_ui_scale(settings_file: Path) -> int:
    """介面縮放（%）。要在建立 QApplication 之前就知道，所以直接讀設定檔，不經過 Settings。

    Qt 的縮放只能在啟動時決定，這也是這項設定「需要重新啟動」的原因。
    檔案不存在、壞掉或值不合法，一律當作 100%，不讓縮放設定擋住程式啟動。
    """
    try:
        value = json.loads(settings_file.read_text(encoding="utf-8"))["values"]["appearance.scale"]
    except (OSError, ValueError, KeyError, TypeError):
        return 100
    if isinstance(value, bool) or not isinstance(value, int) or not 75 <= value <= 200:
        return 100
    return value
