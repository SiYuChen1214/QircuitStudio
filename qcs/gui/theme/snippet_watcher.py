"""監看 `data\\snippets\\`：片段檔一存檔，300 ms 內重新載入並套用。

兩件事要小心：

1. 只監看資料夾抓不到「原地改內容」（資料夾本身沒變），所以資料夾與每個片段檔都要監看。
2. 很多編輯器存檔的方式是「寫暫存檔、刪掉原檔、改名」，被監看的原檔會就此消失，Qt 也不再追蹤它。
   所以每次重新載入之後，都要把路徑重新登記一次。

存檔常常連續觸發好幾次事件（寫入、改屬性…），所以用計時器去抖動：事件停下來 300 ms 才真的重新載入。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer

DEBOUNCE_MS = 300


class SnippetWatcher(QObject):
    def __init__(
        self,
        directory: Path,
        current_files: Callable[[], list[Path]],
        reload: Callable[[], None],
        *,
        debounce_ms: int = DEBOUNCE_MS,
    ) -> None:
        super().__init__()
        self._directory = directory
        self._current_files = current_files
        self._reload = reload
        self._watcher = QFileSystemWatcher(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._fire)
        self._watcher.directoryChanged.connect(self._changed)
        self._watcher.fileChanged.connect(self._changed)
        self.rewatch()

    def _changed(self, _path: str) -> None:
        self._timer.start()  # 重新計時：事件停下來才處理

    def _fire(self) -> None:
        try:
            self._reload()
        finally:
            self.rewatch()  # 檔案可能被取代或新增，路徑要重新登記

    def rewatch(self) -> None:
        wanted = {str(self._directory)} | {str(p) for p in self._current_files() if p.exists()}
        existing = set(self._watcher.files()) | set(self._watcher.directories())
        stale = [p for p in existing if p not in wanted]
        if stale:
            self._watcher.removePaths(stale)
        missing = [p for p in wanted if p not in existing]
        if missing and self._directory.is_dir():
            self._watcher.addPaths(missing)

    def stop(self) -> None:
        self._timer.stop()
        paths = self._watcher.files() + self._watcher.directories()
        if paths:
            self._watcher.removePaths(paths)
