"""啟動時在背景載入 Qiskit。

import qiskit 要花 1～3 秒，放在背景執行緒，主視窗就能先出現，狀態列再顯示「已就緒」。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)


class QiskitLoader(QThread):
    ready = Signal(str, str)  # (qiskit 版本, aer 版本)
    failed = Signal(str)

    def run(self) -> None:
        try:
            import qiskit
            import qiskit_aer

            self.ready.emit(qiskit.__version__, qiskit_aer.__version__)
        except Exception as exc:
            log.exception("Qiskit 載入失敗")
            self.failed.emit(str(exc))
