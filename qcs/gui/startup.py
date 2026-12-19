"""啟動畫面顯示後，在主執行緒載入 Qiskit。只有 Aer 可與介面並行載入。"""

from __future__ import annotations

import threading
from types import ModuleType

from PySide6.QtCore import QThread


def load_qiskit() -> ModuleType:
    """讓原生模組的首次載入者存活到程式結束，包含離屏測試與截圖工具。"""
    from importlib import import_module

    # Qiskit 2.6.2 的 _accelerate 使用 mimalloc。首次載入的執行緒若提早結束，
    # 後續建立電路時可能發生 Windows 0xC0000005。見 microsoft/mimalloc#1287。
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Qiskit 必須在主執行緒初始化")
    return import_module("qiskit")


class AerLoader(QThread):
    """在 Qiskit 就緒後預載 Aer，失敗時由啟動畫面回報原因。"""

    def __init__(self) -> None:
        super().__init__()
        self.error: BaseException | None = None

    def run(self) -> None:
        from importlib import import_module

        try:
            import_module("qiskit_aer")
        except BaseException as exc:
            self.error = exc
