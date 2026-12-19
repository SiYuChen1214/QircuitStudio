"""啟動時在背景查套件有沒有新版（查詢本身在 qcs/app/update_check.py）。

用「守護執行緒」而不是 QThread：網路最慢可能卡到逾時，使用者這時關掉程式，不能被一個還在等網路的
QThread 擋住（QThread 還在跑就被銷毀會直接當掉）。守護執行緒隨程式結束，結果用 Qt 訊號送回主執行緒。
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from qcs.app.update_check import PackageUpdate

log = logging.getLogger(__name__)

Finder = Callable[[], tuple[list[PackageUpdate], bool]]


class UpdateChecker(QObject):
    done = Signal(list, bool)  # (有新版的套件, 是否每個套件都查成功)

    def __init__(self, find: Finder, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._find = find
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._thread = threading.Thread(target=self._run, name="qcs-update-check", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            updates, complete = self._find()
        except Exception:  # 查版本絕不能影響使用者：任何錯誤都當作這次沒查成
            log.exception("檢查套件新版時發生錯誤")
            updates, complete = [], False
        with contextlib.suppress(RuntimeError):  # 視窗已經關了、物件已被銷毀：沒人要結果了
            self.done.emit(updates, complete)
